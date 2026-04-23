"""
VaticSniper — Arbitrage de apertura de ventana usando Vatic API.

Edge:
  Cuando abre una nueva ventana de 5-min/15-min en Polymarket, el CLOB tarda
  2-8 segundos en reflejar el nuevo precio de referencia (Chainlink opening).
  Vatic entrega ese precio VÍA WEBSOCKET en el instante exacto en que abre.

  Simultáneamente hacemos un fetch rápido a Binance para saber dónde está
  el precio AHORA vs el precio de apertura (Chainlink). Si Binance ya se movió
  0.12%+ desde la apertura, el token UP/DOWN correcto está "barato" en el CLOB.

Ventajas sobre latency_arb.py:
  1. Precio Chainlink EXACTO (no proxy Binance) — la misma fuente que usa Polymarket
  2. Señal INSTANTÁNEA via WebSocket (no polling cada 30s)
  3. Token IDs PRE-CACHEADOS via Vatic timestamps+tokenId (sin búsqueda Gamma)
  4. Una sola lógica para 4 activos × 2 intervalos = 8 streams simultáneos

Vatic API: https://api.vatic.trading (sin auth para precios/mercados, 120 req/60s)
  WSS:      wss://api.vatic.trading/ws
  Activo:   GET /api/v1/targets/active?asset=btc&types=5min
  Stamps:   GET /api/v1/markets/timestamps?asset=btc&intervals=5min&date=2026-04-16
  TokenID:  GET /api/v1/markets/tokenId?slug=...&outcome=Up (o Down)

Modo: BACKTEST_MODE=True → [SIM] logs (no trades reales), False → LIVE.
Budget: VATIC_BUDGET (separado de latency_arb) — $15 por defecto.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional

import aiohttp
import websockets
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from engine.modules.trade_journal import TradeJournal, JournalEntry

# ── Vatic endpoints ────────────────────────────────────────────────────────────
VATIC_WSS  = "wss://api.vatic.trading/ws"
VATIC_REST = "https://api.vatic.trading/api/v1"
CLOB_REST  = "https://clob.polymarket.com"
BINANCE    = "https://api.binance.com/api/v3/ticker/price"

# ── Assets & Intervals monitoreados ───────────────────────────────────────────
# Todos los assets que Vatic soporta con Polymarket token IDs verificados 2026-04-16
WATCH_ASSETS    = ["btc", "sol", "eth", "xrp", "hype", "doge", "bnb"]
WATCH_INTERVALS = ["5min", "15min", "1hour"]  # añadido 1hour: menos eficiencia de MM, más oportunidad

# Mapa asset → Binance symbol
_BINANCE_SYMBOL = {
    "btc":  "BTCUSDT",
    "sol":  "SOLUSDT",
    "eth":  "ETHUSDT",
    "xrp":  "XRPUSDT",
    "hype": "HYPEUSDT",
    "doge": "DOGEUSDT",
    "bnb":  "BNBUSDT",
}

# ── Parámetros de trading ──────────────────────────────────────────────────────
BACKTEST_MODE   = True      # 2026-04-23: forzado a paper por usuario (sin track live, solo backtest)
VATIC_BUDGET    = 15.0      # Budget total (separado de latency_arb)
MAX_STAKE       = 4.0       # Máximo por trade
MIN_STAKE       = 1.00      # Mínimo por trade
FEE_RATE        = 0.072     # Crypto taker fee (Polymarket abril 2025, mercados crypto)
# formula real: fee = stake × feeRate × p × (1-p)
MIN_MOVE_PCT    = 0.0003    # OPT-E 2026-04-16: 0.0012→0.0003 (live gaps = 0.003-0.046%, calibración)
# MAX_ENTRY_AGE_S por intervalo: 1h CLOB tarda mucho más en repricearse que 5min
MAX_ENTRY_AGE_BY_INTERVAL = {
    "5min":   8.0,    # MM reprice en <2s — ventana muy corta
    "15min":  15.0,   # algo más tiempo
    "1hour":  45.0,   # CLOB 1h tarda 15-40s en ajustarse — MAYOR OPORTUNIDAD en mercados calmos
}
MAX_ENTRY_AGE_S = 8.0       # fallback para intervalos no listados
MIN_NET_EDGE    = 0.005     # OPT-E 2026-04-16: 0.018→0.005 (colectar SIM data para calibrar K_FAIR)
MIN_CLOB_ASK    = 0.36      # No entrar si CLOB ya subió demasiado (mercado ya se movió)
MAX_CLOB_ASK    = 0.65      # OPT-E 2026-04-16: 0.58→0.65 (ampliar rango de entrada)
# EV del modelo: p_fair = 0.50 + k × move_pct
# k=15 → 0.12% move → p_fair=0.518; 0.30% → 0.545; 0.50% → 0.575
# k=30 → 0.04% move → p_fair=0.512 (EV=+0.6% vs fee=0.018 → positivo con N>30 SIM)
K_FAIR          = 30.0      # OPT-E 2026-04-16: 15.0→30.0 (hipótesis: señal más fuerte por unidad)

# ── Consecutive-window bias tracker (para mercados calmos) ──────────────────
# Si N ventanas consecutivas resuelven en la misma dirección, buscar reversion
# en la siguiente ventana (mean-reversion en low-vol)
_window_results: dict[str, list[str]] = {}   # asset → ["DOWN","DOWN","UP",...]
REVERSION_THRESHOLD = 5   # tras 5 consecutivas en misma dirección → buscar fade

# ── Pre-fetch de token IDs ──────────────────────────────────────────────────────
PREFETCH_AHEAD_MIN = 70     # pre-cachear próximos 70 minutos de ventanas
PREFETCH_INTERVAL_S = 3300  # re-fetch cada 55 minutos

TAG = "[VATIC]"


@dataclass
class WindowEvent:
    """Evento de apertura de ventana recibido del Vatic WebSocket."""
    asset:         str
    market_type:   str    # "5min" | "15min"
    window_start:  int    # unix timestamp del inicio
    opening_price: float  # Chainlink price en el momento exacto de apertura
    received_at:   float = field(default_factory=time.time)


@dataclass
class TokenPair:
    """Par de token IDs YES/NO para un mercado de Polymarket."""
    yes_token: str
    no_token:  str
    slug:      str


class VaticSniper:
    """
    Arbitrage engine usando Vatic WebSocket para señales de apertura de ventana.

    Comparamos el precio actual de Binance vs el precio de apertura de Chainlink
    (Vatic) para detectar si el token UP o DOWN está "barato" en el CLOB durante
    los primeros 2-8 segundos del nuevo período de mercado.

    Lifecycle:
      run()
        → _vatic_ws_loop()    : recibe window_open eventos
        → _on_window_open()   : evalúa señal y ejecuta si hay edge
        → _prefetch_loop()    : pre-cachea token IDs para las próximas ventanas
        → _monitor_loop()     : cierra posiciones cuando resuelven (±$0.95)
    """

    def __init__(self, client: ClobClient, kill_switch: KillSwitch) -> None:
        self.client = client
        self.ks     = kill_switch

        self._budget_spent: float = 0.0
        self._pnl:          float = 0.0
        self._positions:    dict[str, dict] = {}
        self._entered:      set[str] = set()   # dedup por token_id

        # Cache de token IDs: [asset][interval][window_start_ts] → TokenPair
        self._token_cache: dict = defaultdict(lambda: defaultdict(dict))

        # Historial de precios de apertura: [asset][window_start_ts] → float
        self._opening_prices: dict = defaultdict(dict)

        self._journal  = TradeJournal()
        self._session: Optional[aiohttp.ClientSession] = None

        mode = "BACKTEST" if BACKTEST_MODE else "LIVE"
        logging.info(
            f"{TAG} Iniciado — modo={mode} | budget=${VATIC_BUDGET} | "
            f"assets={WATCH_ASSETS} | intervals={WATCH_INTERVALS} | "
            f"min_move={MIN_MOVE_PCT:.2%} | min_edge={MIN_NET_EDGE:.2%} | "
            f"max_entry={MAX_ENTRY_AGE_S}s"
        )

    # ── Entry point ────────────────────────────────────────────────────────────

    async def run(self) -> None:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10)
        ) as session:
            self._session = session
            logging.info(f"{TAG} run() iniciado")

            # Pre-fetch inicial antes de abrir el WebSocket
            await self._prefetch_all()

            await asyncio.gather(
                self._vatic_ws_loop(),
                self._prefetch_loop(),
                self._monitor_loop(),
            )

    # ── Vatic WebSocket ────────────────────────────────────────────────────────

    async def _vatic_ws_loop(self) -> None:
        backoff = 1.0
        while True:
            try:
                await self._vatic_ws_connect()
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.warning(
                    f"{TAG} WebSocket desconectado: {e} — reintentando en {backoff:.0f}s"
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _vatic_ws_connect(self) -> None:
        async with websockets.connect(
            VATIC_WSS, ping_interval=25, ping_timeout=15
        ) as ws:
            # Suscribirse a todos los assets e intervalos
            for asset in WATCH_ASSETS:
                await ws.send(json.dumps({
                    "type":        "subscribe",
                    "asset":       asset,
                    "marketTypes": WATCH_INTERVALS,
                }))

            logging.info(
                f"{TAG} WebSocket conectado — suscrito a "
                f"{WATCH_ASSETS} × {WATCH_INTERVALS}"
            )

            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue

                event = msg.get("event", "")

                if event == "connected":
                    logging.info(
                        f"{TAG} Vatic connected — "
                        f"assets={msg.get('supportedAssets')} "
                        f"types={msg.get('supportedMarketTypes')}"
                    )

                elif event == "subscribed":
                    logging.debug(
                        f"{TAG} subscribed {msg.get('asset')} "
                        f"{msg.get('marketTypes')}"
                    )

                elif event == "window_open":
                    asset    = msg.get("asset", "")
                    mtype    = msg.get("marketType", "")
                    w_start  = int(msg.get("windowStart", 0))
                    price    = msg.get("price")
                    snapshot = msg.get("snapshot", False)

                    if not (price and asset and mtype):
                        continue

                    price = float(price)
                    self._opening_prices[asset][w_start] = price

                    tag_snap = "[SNAP] " if snapshot else ""
                    logging.info(
                        f"{TAG} {tag_snap}WINDOW_OPEN {asset.upper()} "
                        f"{mtype} @ ${price:,.2f}"
                    )

                    # No tradear snapshots — ya llevan algunos segundos corriendo
                    if not snapshot:
                        asyncio.create_task(
                            self._on_window_open(WindowEvent(
                                asset         = asset,
                                market_type   = mtype,
                                window_start  = w_start,
                                opening_price = price,
                            ))
                        )

                elif event == "window_open_error":
                    logging.warning(
                        f"{TAG} window_open_error {msg.get('asset')} "
                        f"{msg.get('marketType')}: {msg.get('error')}"
                    )

    # ── Lógica de señal y ejecución ────────────────────────────────────────────

    async def _on_window_open(self, ev: WindowEvent) -> None:
        """
        Ejecutado inmediatamente cuando Vatic señala nueva ventana.

        Pasos:
          1. Esperar 2.0s (CLOB tarda 2-5s en actualizar).
          2. Fetch precio actual de Binance (indicador adelantado).
          3. Calcular gap: (binance_now - chainlink_open) / chainlink_open.
          4. Si gap > MIN_MOVE_PCT → hay edge potencial.
          5. Obtener token IDs del cache (pre-fetched) o live fallback.
          6. Verificar CLOB ask → calcular edge neto.
          7. Ejecutar FOK si edge > MIN_NET_EDGE.
        """
        if self.ks.state.triggered:
            return
        if self._budget_spent >= VATIC_BUDGET - MIN_STAKE:
            logging.debug(f"{TAG} Budget agotado (${self._budget_spent:.2f} / ${VATIC_BUDGET}) — skip")
            return

        # FIX 2026-04-16: era 2.0s — el CLOB reprice en <2s (testado: ask=$0.99 a los 2.5s)
        # Con 0.3s llegamos ANTES de que los market-makers actualicen sus quotes
        await asyncio.sleep(0.3)

        # Verificar que no se fue demasiado tiempo (por intervalo: 1h tiene más margen)
        max_age = MAX_ENTRY_AGE_BY_INTERVAL.get(ev.market_type, MAX_ENTRY_AGE_S)
        elapsed = time.time() - ev.received_at
        if elapsed > max_age:
            logging.debug(f"{TAG} {ev.asset} {ev.market_type} elapsed={elapsed:.1f}s > {max_age}s — demasiado tarde")
            return

        # Fetch precio actual de Binance
        binance_price = await self._get_binance_price(ev.asset)
        if binance_price is None:
            logging.debug(f"{TAG} Sin precio Binance para {ev.asset} — skip")
            return

        # Gap entre precio actual (Binance) y precio de apertura (Chainlink)
        # Positivo → Binance ya está ARRIBA del precio de referencia → UP favorecido
        # Negativo → Binance ya está ABAJO del precio de referencia → DOWN favorecido
        move_pct  = (binance_price - ev.opening_price) / ev.opening_price
        abs_move  = abs(move_pct)
        direction = "UP" if move_pct > 0 else "DOWN"

        # ── Consecutive bias check (mercados calmos): si N ventanas seguidas
        # resuelven en la misma dirección, loguear para awareness.
        # Solo INFO cuando se detecta patrón, no en cada señal.
        hist = _window_results.get(ev.asset, [])
        if len(hist) >= REVERSION_THRESHOLD and len(set(hist[-REVERSION_THRESHOLD:])) == 1:
            prev_dir = hist[-1]
            logging.info(
                f"{TAG} BIAS_ALERT {ev.asset.upper()}: {REVERSION_THRESHOLD} ventanas "
                f"consecutivas {prev_dir} — mercado calmo/trending, nueva señal={direction}"
            )

        # Señal: solo loguear a INFO para 1h (más relevante) o cuando hay gap significativo
        if ev.market_type == "1hour" or abs_move >= 0.0005:
            logging.info(
                f"{TAG} Signal {ev.asset.upper()} {ev.market_type} | "
                f"chainlink=${ev.opening_price:,.2f} binance=${binance_price:,.2f} "
                f"gap={move_pct:+.3%} → {direction} | elapsed={elapsed:.1f}s"
            )
        else:
            logging.debug(
                f"{TAG} Signal {ev.asset.upper()} {ev.market_type} | "
                f"gap={move_pct:+.3%} → {direction} | elapsed={elapsed:.1f}s"
            )

        if abs_move < MIN_MOVE_PCT:
            logging.debug(
                f"{TAG} {ev.asset} gap={abs_move:.3%} < {MIN_MOVE_PCT:.3%} mínimo — skip"
            )
            return

        # Obtener token IDs para esta ventana
        pair = (
            self._token_cache.get(ev.asset, {})
                             .get(ev.market_type, {})
                             .get(ev.window_start)
        )
        if pair is None:
            # Fallback: fetch en tiempo real (más lento pero funciona)
            pair = await self._fetch_token_pair_live(
                ev.asset, ev.market_type, ev.window_start
            )
        if pair is None:
            logging.info(
                f"{TAG} Sin token pair para {ev.asset} {ev.market_type} "
                f"w={ev.window_start} — skip"
            )
            return

        # Seleccionar el token correcto según dirección
        target_token = pair.yes_token if direction == "UP" else pair.no_token

        if target_token in self._entered:
            logging.debug(f"{TAG} Token {target_token[:12]}... ya ingresado — skip")
            return

        # Verificar tiempo de nuevo (el fallback fetch puede tomar 2-3s extra)
        elapsed = time.time() - ev.received_at
        if elapsed > max_age:
            logging.debug(f"{TAG} {ev.asset} elapsed={elapsed:.1f}s después de token fetch — skip")
            return

        # Precio actual en el CLOB
        clob_ask = await self._get_clob_ask(target_token)
        if clob_ask is None:
            logging.debug(f"{TAG} Sin ask en CLOB para {target_token[:12]}... — skip")
            return

        # Rango de precio aceptable
        # Si ask < 0.36 o > 0.65 → mercado ya repriceado por market-makers → no hay edge
        if not (MIN_CLOB_ASK <= clob_ask <= MAX_CLOB_ASK):
            # DEBUG: estos mensajes son filtros normales, no errores — en log INFO saturan
            logging.debug(
                f"{TAG} {ev.asset} {direction} ask={clob_ask:.3f} fuera de "
                f"[{MIN_CLOB_ASK},{MAX_CLOB_ASK}] — MM repriceó antes (no edge)"
            )
            # Registrar dirección para tracker de bias consecutivo
            _window_results.setdefault(ev.asset, []).append(direction)
            if len(_window_results[ev.asset]) > 10:
                _window_results[ev.asset] = _window_results[ev.asset][-10:]
            return

        # Precio justo estimado: p_fair = 0.50 + K × |gap|
        # Modelo simple: cada 0.1% de movimiento Binance vs Chainlink ≈ K/1000 de ventaja
        p_fair = max(MIN_CLOB_ASK, min(MAX_CLOB_ASK, 0.50 + K_FAIR * abs_move))

        # Edge bruto y neto (fee = stake × feeRate × p × (1-p))
        gross_edge = p_fair - clob_ask
        # Usamos la formulación por unidad (no por stake total)
        fee_per_unit = FEE_RATE * clob_ask * (1 - clob_ask)
        net_edge     = gross_edge - fee_per_unit

        logging.info(
            f"{TAG} {ev.asset.upper()} {ev.market_type} {direction} | "
            f"ask={clob_ask:.3f} fair={p_fair:.3f} "
            f"gross={gross_edge:.3f} fee={fee_per_unit:.4f} net={net_edge:.3f}"
        )

        if net_edge < MIN_NET_EDGE:
            logging.debug(
                f"{TAG} net_edge={net_edge:.3f} < {MIN_NET_EDGE} mínimo — skip"
            )
            return

        # Sizing: Kelly fraccionado
        # f* = (p_fair × (1-clob_ask) - (1-p_fair) × clob_ask) / (1-clob_ask)
        # Simplificado: f = (p_fair - clob_ask) / (1 - clob_ask)
        kelly_f  = max(0.0, (p_fair - clob_ask) / (1 - clob_ask))
        quarter_k = kelly_f * 0.25
        budget   = VATIC_BUDGET - self._budget_spent
        stake    = round(min(MAX_STAKE, max(MIN_STAKE, quarter_k * budget)), 2)
        stake    = min(stake, budget)

        if stake < MIN_STAKE:
            logging.debug(f"{TAG} stake=${stake:.2f} < ${MIN_STAKE} mínimo — skip")
            return

        await self._execute(
            ev        = ev,
            direction = direction,
            pair      = pair,
            token_id  = target_token,
            clob_ask  = clob_ask,
            p_fair    = p_fair,
            net_edge  = net_edge,
            stake     = stake,
            binance_px= binance_price,
            move_pct  = move_pct,
        )

    # ── Ejecución ──────────────────────────────────────────────────────────────

    async def _execute(
        self,
        ev:        WindowEvent,
        direction: str,
        pair:      TokenPair,
        token_id:  str,
        clob_ask:  float,
        p_fair:    float,
        net_edge:  float,
        stake:     float,
        binance_px: float,
        move_pct:  float,
    ) -> None:
        # Poner bid ligeramente encima del ask para garantizar fill (FOK)
        bid_price = round(min(clob_ask + 0.002, 0.99), 3)
        shares    = round(stake / bid_price, 2)
        if shares < 1.0:
            logging.debug(f"{TAG} shares={shares:.2f} < 1.0 — skip")
            return

        mode_tag = "[SIM]" if (BACKTEST_MODE or CONFIG.dry_run) else "[LIVE]"
        ev_bruto = stake * (1.0 / clob_ask - 1.0)    # EV si ganamos
        logging.info(
            f"{TAG} {mode_tag} {ev.asset.upper()} {ev.market_type} {direction} | "
            f"chainlink=${ev.opening_price:,.2f} binance=${binance_px:,.2f} "
            f"gap={move_pct:+.3%} | ask={clob_ask:.3f} fair={p_fair:.3f} "
            f"net_edge={net_edge:.3f} | stake=${stake:.2f} shares={shares} "
            f"EV_bruto=+${ev_bruto:.3f}"
        )

        if not (BACKTEST_MODE or CONFIG.dry_run):
            try:
                loop  = asyncio.get_event_loop()
                order = await loop.run_in_executor(
                    None,
                    lambda: self.client.create_order(
                        OrderArgs(
                            token_id = token_id,
                            price    = bid_price,
                            size     = shares,
                            side     = "BUY",
                        ),
                        options=PartialCreateOrderOptions(tick_size="0.01"),
                    ),
                )
                resp = await loop.run_in_executor(
                    None,
                    lambda: self.client.post_order(order, OrderType.FOK),
                )
                if not resp.get("success"):
                    err = resp.get("errorMsg") or resp.get("error") or "unknown"
                    logging.warning(f"{TAG} FOK rechazado: {err}")
                    return
                oid = resp.get("orderID", "")[:10]
                logging.info(f"{TAG} ORDER FILLED [{oid}]")
            except Exception as e:
                logging.error(f"{TAG} Orden error: {e}", exc_info=True)
                return

        # Book-keeping
        self._budget_spent += stake
        self._entered.add(token_id)

        pos = {
            "asset":         ev.asset,
            "market_type":   ev.market_type,
            "direction":     direction,
            "token_id":      token_id,
            "slug":          pair.slug,
            "entry_price":   clob_ask,
            "stake":         stake,
            "shares":        shares,
            "opening_price": ev.opening_price,
            "binance_px":    binance_px,
            "net_edge":      net_edge,
            "opened_at":     time.time(),
        }
        self._positions[token_id] = pos

        # Exponer en TG_STATE para /positions
        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE["open_positions"][token_id] = {
                "asset":           f"{ev.asset.upper()} {ev.market_type} {direction}",
                "size_usdc":       stake,
                "entry_price":     clob_ask,
                "live_price":      clob_ask,
                "strategy":        "VATIC",
                "market_type":     "crypto_5m",
                "p_win_estimated": p_fair,
                "_open_ts":        time.time(),
            }
        except Exception:
            pass

        # Event bus
        try:
            from engine.modules.event_bus import bus
            await bus.publish("TRADE_OPENED", {
                "token_id":    token_id,
                "asset":       f"{ev.asset} {ev.market_type} {direction}",
                "direction":   "BUY",
                "size_usdc":   stake,
                "entry_price": clob_ask,
                "ev_net":      net_edge,
                "strategy":    "VATIC",
            })
        except Exception:
            pass

    # ── Monitor de posiciones ──────────────────────────────────────────────────

    async def _monitor_loop(self) -> None:
        """Cierra posiciones que resolvieron a ≥$0.95 (WIN) o ≤$0.05 (LOSS)."""
        while True:
            await asyncio.sleep(20)
            for token_id, pos in list(self._positions.items()):
                try:
                    ask = await self._get_clob_ask(token_id)
                    if ask is None:
                        continue

                    # Actualizar precio en TG_STATE
                    try:
                        from engine.modules.tg_commands import TG_STATE
                        if token_id in TG_STATE.get("open_positions", {}):
                            TG_STATE["open_positions"][token_id]["live_price"] = ask
                    except Exception:
                        pass

                    if ask >= 0.95:
                        await self._close_position(token_id, ask, won=True)
                    elif ask <= 0.05:
                        await self._close_position(token_id, ask, won=False)
                except Exception as e:
                    logging.debug(f"{TAG} monitor error: {e}")

    async def _close_position(self, token_id: str, exit_price: float, won: bool) -> None:
        pos = self._positions.pop(token_id, None)
        if pos is None:
            return

        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE.get("open_positions", {}).pop(token_id, None)
            if won:
                TG_STATE["wins"] = TG_STATE.get("wins", 0) + 1
            else:
                TG_STATE["losses"] = TG_STATE.get("losses", 0) + 1
        except Exception:
            pass

        stake  = pos["stake"]
        shares = pos["shares"]
        entry  = pos["entry_price"]

        # P&L: ganamos shares × $1 si WIN (payout completo), perdemos stake si LOSS
        if won:
            fee = stake * FEE_RATE * entry * (1 - entry)   # formula real
            pnl = shares * (1.0 - entry) - fee
        else:
            pnl = -stake

        self._pnl += pnl
        result = "WIN" if won else "LOSS"
        sign   = "+" if pnl >= 0 else ""
        logging.info(
            f"{TAG} [{result}] {pos['asset'].upper()} {pos['market_type']} "
            f"{pos['direction']} | entry={entry:.3f} exit={exit_price:.3f} "
            f"P&L={sign}${pnl:.3f} | total_pnl={sign}${self._pnl:.2f}"
        )

        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE["pnl_session"] = TG_STATE.get("pnl_session", 0.0) + pnl
        except Exception:
            pass

        await self._journal.record(JournalEntry(
            ts              = time.time(),
            leader          = "VATIC",
            market_type     = "crypto_updown",
            token_id        = token_id,
            title           = f"{pos['asset'].upper()} {pos['market_type']} {pos['direction']}",
            entry_price     = entry,
            exit_price      = exit_price,
            size_usdc       = stake,
            pnl             = round(pnl, 4),
            won             = won,
            p_win_estimated = pos.get("net_edge", 0.0) + entry,
            strategy        = "VATIC",
        ))

    # ── Pre-fetch de token IDs ─────────────────────────────────────────────────

    async def _prefetch_loop(self) -> None:
        """Re-fetcha token IDs para las próximas ventanas cada 55 minutos."""
        while True:
            await asyncio.sleep(PREFETCH_INTERVAL_S)
            try:
                await self._prefetch_all()
            except Exception as e:
                logging.warning(f"{TAG} prefetch error: {e}")

    async def _prefetch_all(self) -> None:
        """Cachea token IDs para los próximos PREFETCH_AHEAD_MIN minutos.

        Nota de seguridad: los requests se distribuyen con jitter aleatorio
        para que Vatic no pueda correlacionar exactamente cuándo planeamos
        operar basándose en el timing de nuestras consultas de pre-fetch.
        """
        import random
        now      = datetime.now(timezone.utc)
        today    = now.strftime("%Y-%m-%d")
        tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")

        total = 0
        for asset in WATCH_ASSETS:
            for interval in WATCH_INTERVALS:
                for date in [today, tomorrow]:
                    n = await self._prefetch_asset(asset, interval, date)
                    total += n
                    # Jitter: entre 0.4s y 1.2s para no revelar patrón de timing
                    await asyncio.sleep(0.4 + random.random() * 0.8)

        logging.info(f"{TAG} Prefetch completo: {total} token pairs cacheados")

    async def _prefetch_asset(self, asset: str, interval: str, date: str) -> int:
        """Fetcha y cachea token IDs para un asset/interval/day."""
        if self._session is None:
            return 0

        url = f"{VATIC_REST}/markets/timestamps"
        try:
            async with self._session.get(
                url,
                params={"asset": asset, "intervals": interval, "date": date},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return 0
                data = await r.json()
        except Exception as e:
            logging.debug(f"{TAG} timestamps {asset} {interval} {date}: {e}")
            return 0

        windows = (
            data.get("data", {})
                .get(interval, {})
                .get("chronological_order", [])
        )

        now_ts = time.time()
        count  = 0

        for win in windows:
            slug      = win.get("slug") or win.get("market_slug", "")
            start_iso = (
                win.get("windowStartIso")
                or win.get("start_iso")
                or win.get("open_iso", "")
            )
            if not slug or not start_iso:
                continue

            try:
                start_ts = int(
                    datetime.fromisoformat(start_iso.replace("Z", "+00:00")).timestamp()
                )
            except Exception:
                continue

            # Solo ventanas próximas
            if start_ts < now_ts - 300:
                continue
            if start_ts > now_ts + PREFETCH_AHEAD_MIN * 60:
                continue

            # Ya cacheado?
            if start_ts in self._token_cache.get(asset, {}).get(interval, {}):
                count += 1
                continue

            pair = await self._resolve_token_ids(slug)
            if pair:
                self._token_cache[asset][interval][start_ts] = pair
                count += 1
                logging.debug(
                    f"{TAG} cached {asset} {interval} "
                    f"t={start_ts} slug={slug[:45]}"
                )
            # Jitter para no revelar timing exacto de estrategia a Vatic
            await asyncio.sleep(0.3 + __import__('random').random() * 0.4)

        return count

    async def _resolve_token_ids(self, slug: str) -> Optional[TokenPair]:
        """Resuelve Up/Down token IDs de un slug vía Vatic tokenId endpoint.

        FIX 2026-04-16: Vatic usa outcome='Up'/'Down', NO 'Yes'/'No'.
        Anteriormente retornaba 404 en todos los requests → 0 token pairs cacheados.
        """
        if self._session is None:
            return None

        url    = f"{VATIC_REST}/markets/tokenId"
        yes_id = no_id = None

        for outcome in ("Up", "Down"):   # FIX: era ("Yes", "No") — Vatic usa Up/Down
            try:
                async with self._session.get(
                    url,
                    params={"slug": slug, "outcome": outcome},
                    timeout=aiohttp.ClientTimeout(total=6),
                ) as r:
                    if r.status == 404:
                        return None   # mercado no existe en Polymarket
                    if r.status != 200:
                        logging.debug(f"{TAG} tokenId {slug} {outcome}: status={r.status}")
                        return None
                    data = await r.json()
                token_id = data.get("tokenId", "")
                if not token_id:
                    return None
                if outcome == "Up":
                    yes_id = token_id   # "Up" → YES (token que paga si sube)
                else:
                    no_id = token_id    # "Down" → NO (token que paga si baja)
            except Exception as e:
                logging.debug(f"{TAG} tokenId {slug} {outcome}: {e}")
                return None
            await asyncio.sleep(0.2)

        if yes_id and no_id:
            return TokenPair(yes_token=yes_id, no_token=no_id, slug=slug)
        return None

    async def _fetch_token_pair_live(
        self, asset: str, interval: str, window_start: int
    ) -> Optional[TokenPair]:
        """
        Fallback cuando el token pair no está en caché.
        Busca el slug de la ventana exacta vía Vatic timestamps.
        """
        if self._session is None:
            return None

        w_dt = datetime.fromtimestamp(window_start, tz=timezone.utc)
        date = w_dt.strftime("%Y-%m-%d")

        url = f"{VATIC_REST}/markets/timestamps"
        try:
            async with self._session.get(
                url,
                params={"asset": asset, "intervals": interval, "date": date},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
        except Exception:
            return None

        for win in (
            data.get("data", {})
                .get(interval, {})
                .get("chronological_order", [])
        ):
            start_iso = (
                win.get("windowStartIso")
                or win.get("start_iso")
                or win.get("open_iso", "")
            )
            slug = win.get("slug") or win.get("market_slug", "")
            if not start_iso or not slug:
                continue
            try:
                ts = int(
                    datetime.fromisoformat(start_iso.replace("Z", "+00:00")).timestamp()
                )
            except Exception:
                continue
            if ts == window_start:
                pair = await self._resolve_token_ids(slug)
                if pair:
                    self._token_cache[asset][interval][window_start] = pair
                return pair

        return None

    # ── Helpers de precios ─────────────────────────────────────────────────────

    async def _get_binance_price(self, asset: str) -> Optional[float]:
        """Precio actual de Binance (indicador adelantado vs Chainlink)."""
        symbol = _BINANCE_SYMBOL.get(asset)
        if not symbol or self._session is None:
            return None
        try:
            async with self._session.get(
                BINANCE,
                params={"symbol": symbol},
                timeout=aiohttp.ClientTimeout(total=4),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            return float(data["price"])
        except Exception as e:
            logging.debug(f"{TAG} Binance price error {asset}: {e}")
            return None

    async def _get_clob_ask(self, token_id: str) -> Optional[float]:
        """Mejor ask actual en el CLOB de Polymarket."""
        if self._session is None:
            return None
        try:
            async with self._session.get(
                f"{CLOB_REST}/book",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=4),
            ) as r:
                if r.status != 200:
                    return None
                book = await r.json()
            asks = book.get("asks", [])
            return float(asks[0]["price"]) if asks else None
        except Exception:
            return None
