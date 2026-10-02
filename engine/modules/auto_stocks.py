"""
AutoStocks — Intraday Momentum para mercados de Acciones en Polymarket. v1.2

HALLAZGO CRÍTICO (backtest 2y, 2024-2026):
  Si una acción está +0.5% vs cierre previo a las 11AM ET → cierra UP con WR=92-95%**
  Este es el edge más alto encontrado en todo el sistema (Z=16-17**).

Estrategia:
  1. Monitorear precio de acciones (QQQ, NVDA, TSLA, AAPL...) via yfinance 1h
  2. Señal: precio_11AM / cierre_ayer - 1 → si >+0.5%, LONG; si <-0.5%, SHORT
  3. Entrar en Polymarket "NVDA Up or Down on [date]" antes que el mercado pricee el move
  4. WR promedio: 92.58% | Break-even Polymarket: 56.10%

Resultados backtest (CORRECT WR computation):
  NVDA: n=407 WR=92.38% Z=+17.10**  | TSLA: n=409 WR=92.91% Z=+17.36**
  NFLX: n=342 WR=94.74% Z=+16.55**  | AMZN: n=364 WR=93.13% Z=+16.46**
  COIN: n=438 WR=91.10% Z=+17.20**  | PLTR: n=398 WR=91.21% Z=+16.44**
  QQQ:  n=491 WR=95.52% Z=+17.20**  (11AM ET, 0.5% threshold vs prev close)

Activos Polymarket con mayor volumen (2026-04-13):
  NVDA $86K | TSLA $83K | QQQ $60K | AAPL $48K | COIN $44K
  MSFT $40K | PLTR $36K | META $34K | AMZN $33K | NFLX $32K

Datos: yfinance 1h (delay 15min — aceptable para señal 11AM)
NO DUPLICA: auto_btc (BTC), auto_eth (ETH), auto_sol (SOL), auto_xrp (XRP)

Versión: v1.1 (2026-04-16) — Fixes críticos:
  - ENTRY_WINDOW_START_UTC: 16→15 UTC (entrar a 11AM ET, no esperar hasta noon)
  - MAX_STAKE_PER_TRADE: $2→$5 | MAX_DAILY_BUDGET: $10→$30 (WR 92% justifica más)
  - tick_size: 0.01 (int) → "0.01" (string) — bug que rechazaba orders silenciosamente
  - Response check: status field → success field (match patrón otros módulos)
  - CLOB calls: bloqueantes → run_in_executor (evita bloquear event loop)
  - Market search: añadido filtro de end_date (solo mercados que resuelven hoy, <30h)
  - Market search: expandido a weekly stock markets ("close above/below") además de Up/Down
  - _get_token_price: midpoint → order book asks (más confiable)
  - Sell size: usa tamaño almacenado, no recalcula (fix stop-loss)
  - FOK en lugar de GTC: cleaner execution, match otros módulos
  - Diagnóstico: log claro cuando no hay mercados del tipo esperado
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import aiohttp

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
    _DATA_OK = True
except ImportError:
    _DATA_OK = False
    logging.warning("[STOCKS] yfinance/pandas/numpy no instalado — módulo deshabilitado")

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from core.tradfi_market_catalog import (
    ET, TradFiAssetSpec, discover_daily_contract, in_et_window,
    seconds_until_et_window,
)

TAG = "[STOCKS]"
BUY  = "BUY"
SELL = "SELL"

# ── API Endpoints ─────────────────────────────────────────────────────────────
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# ── Assets configurados ────────────────────────────────────────────────────────
# Cada activo: yfinance ticker, keywords para buscar en Polymarket, budget
STOCK_ASSETS = {
    "QQQ": {
        "yf_symbol":  "QQQ",
        "market_kw":  ["qqq"],
        "budget":     30.0,   # QQQ es el índice macro — mayor budget
        "wr_backtest": 0.9552,
        "description": "QQQ (NDX proxy)",
    },
    "NVDA": {
        "yf_symbol":  "NVDA",
        "market_kw":  ["nvda", "nvidia"],
        "budget":     25.0,
        "wr_backtest": 0.9238,
        "description": "NVIDIA",
    },
    "TSLA": {
        "yf_symbol":  "TSLA",
        "market_kw":  ["tsla", "tesla"],
        "budget":     25.0,
        "wr_backtest": 0.9291,
        "description": "Tesla",
    },
    "AAPL": {
        "yf_symbol":  "AAPL",
        "market_kw":  ["aapl", "apple"],
        "budget":     20.0,
        "wr_backtest": 0.9161,
        "description": "Apple",
    },
    "NFLX": {
        "yf_symbol":  "NFLX",
        "market_kw":  ["nflx", "netflix"],
        "budget":     20.0,
        "wr_backtest": 0.9474,
        "description": "Netflix",
    },
    "AMZN": {
        "yf_symbol":  "AMZN",
        "market_kw":  ["amzn", "amazon"],
        "budget":     20.0,
        "wr_backtest": 0.9313,
        "description": "Amazon",
    },
    "COIN": {
        "yf_symbol":  "COIN",
        "market_kw":  ["coin", "coinbase"],
        "budget":     15.0,
        "wr_backtest": 0.9110,
        "description": "Coinbase",
    },
    "PLTR": {
        "yf_symbol":  "PLTR",
        "market_kw":  ["pltr", "palantir"],
        "budget":     15.0,
        "wr_backtest": 0.9121,
        "description": "Palantir",
    },
    "GOOGL": {
        "yf_symbol":  "GOOGL",
        "market_kw":  ["googl", "google"],
        "budget":     15.0,
        "wr_backtest": 0.9200,   # estimated from NDX proxy
        "description": "Google",
    },
    "META": {
        "yf_symbol":  "META",
        "market_kw":  ["meta"],
        "budget":     15.0,
        "wr_backtest": 0.9200,   # estimated
        "description": "Meta",
    },
    "MSFT": {
        "yf_symbol":  "MSFT",
        "market_kw":  ["msft", "microsoft"],
        "budget":     15.0,
        "wr_backtest": 0.9200,   # estimated
        "description": "Microsoft",
    },
    "RKLB": {
        "yf_symbol":  "RKLB",
        "market_kw":  ["rklb", "rocket lab"],
        "budget":     10.0,
        "wr_backtest": 0.9100,   # estimated (more volatile)
        "description": "Rocket Lab",
    },
}

# ── Parámetros de señal ────────────────────────────────────────────────────────
# Validado en backtest 2y (2024-2026):
# Si retorno vs prev_close > SIGNAL_THRESHOLD a las SIGNAL_HOUR_ET → WR=92%+
SIGNAL_THRESHOLD = 0.005   # 0.5% vs cierre anterior → señal significativa
SIGNAL_FETCH_TIMEOUT_SECONDS = 8.0
TRADINGVIEW_SCAN_URL = "https://scanner.tradingview.com/america/scan"
SIGNAL_HOUR_ET   = 11      # 11AM ET (1.5h después del open = señal más sólida)

# Ventana de entrada (entre SIGNAL_HOUR_ET y END_HOUR_ET)
# v1.1: 16→15 UTC — entrar apenas la señal está disponible (11AM ET), no esperar hasta noon
# Entering at noon was LOSING 1 full hour of the best window (market still repricing at 11AM)
ENTRY_WINDOW_START_UTC = 15   # 11AM ET = 15:00 UTC (señal ya confirmada, mercado aún sin repricear)
ENTRY_WINDOW_END_UTC   = 19   # 3PM ET = 19:00 UTC (1h antes del close)

# Si precio UP token en Polymarket > MAX_ENTRY_PRICE → skip (ya priceado el move)
MAX_ENTRY_PRICE = 0.85   # EV positivo si WR=92% y pagamos < $0.85
MIN_ENTRY_PRICE = 0.42   # skip si DOWN ya está muy cerca de 0 (resuelto)

# ── Modo validacion (LOG_ONLY) ────────────────────────────────────────────────
# True  → loguea señales como si ejecutara, SIN tocar el CLOB (0 riesgo)
# False → trading real. Cambiar solo cuando ≥5 señales validadas in-sample.
# PAPER LOCK 2026-04-19: hardcoded True. TIER 2 sin historial live (0 trades en journal).
# Para activar live: cambiar este valor a False directamente en codigo (NUNCA usar env var).
# Requiere: >=5 trades paper confirmados + revision manual antes de pasar a False.
STOCKS_LOG_ONLY = True   # PAPER LOCKED — fue False hasta 2026-04-19

# ── Sizing ────────────────────────────────────────────────────────────────────
# Kelly: WR=92.5%, p=0.925, q=0.075, b=1 → f* = (p-q)/1 = 0.85 (demasiado agresivo)
# Usar Kelly fraccionado: 10% del Kelly = 8.5% de budget por trade
# v1.1: $2→$5 máx — WR=92% justifica más tamaño. Kelly a p=0.65: stake=~$4.3, cap en $5.
MAX_STAKE_PER_TRADE = 5.0   # v1.1: 2→5 — WR 92%+ justifica stake mayor
MIN_STAKE_PER_TRADE = 1.00  # v1.1: 0.50→1.00 — mínimo útil para el fee
KELLY_FRACTION      = 0.10  # 10% del Kelly teórico (conservador)

# ── Budget diario ─────────────────────────────────────────────────────────────
# v1.1: $10→$30 — módulo tiene $30 asignado en dashboard, alinear
MAX_DAILY_BUDGET    = 30.0  # v1.1: 10→30 — budget real del módulo

# ── Control de posiciones ─────────────────────────────────────────────────────
MAX_OPEN_POSITIONS = 4      # máximo 4 posiciones simultáneas
POLL_INTERVAL_S    = 1800   # re-evaluar cada 30 minutos
JOURNAL_PATH       = Path("logs/auto_stocks_journal.jsonl")

# ── Filtros adicionales ───────────────────────────────────────────────────────
# Solo operar en días de semana durante horario de mercado
US_MARKET_OPEN_UTC  = 13   # 9AM ET = 13:00 UTC (14:00 UTC en verano EDT)
US_MARKET_CLOSE_UTC = 21   # 5PM ET = 21:00 UTC (20:00 UTC en verano EDT)

# ── Calendario de riesgo macro ────────────────────────────────────────────────
# Fechas de alto riesgo: reducir stake_multiplier o bloquear activo específico
# Formato: "YYYY-MM-DD" → (stake_multiplier, skip_assets: set|None, reason)
RISK_CALENDAR: dict[str, tuple[float, set, str]] = {
    "2026-04-17": (0.70,  None,              "OPEX Abril — vol elevado, gamma unwind"),
    "2026-04-18": (0.00,  None,              "Good Friday — Mercados CERRADOS"),
    "2026-04-21": (0.40,  None,              "Iran ceasefire EXPIRA + Retail Sales — riesgo sistémico"),
    "2026-04-22": (1.00,  {"TSLA"},          "TSLA Q1 earnings after close — skip TSLA ese día"),
    "2026-04-24": (1.00,  {"GOOGL"},         "GOOGL Q1 earnings after close"),
    "2026-04-29": (0.80,  {"MSFT","META"},   "MSFT + META earnings after close + FOMC día 2"),
    "2026-04-30": (0.60,  {"AAPL","AMZN"},   "AAPL + AMZN earnings + PCE inflation — mega vol día"),
    "2026-05-01": (0.70,  None,              "FOMC decisión + press conference"),
    "2026-05-08": (0.65,  None,              "NFP Jobs Report — high vol before 8:30AM ET"),
    "2026-05-12": (0.65,  None,              "CPI Abril — dato macro crítico"),
    "2026-05-20": (0.60,  {"NVDA","QQQ"},    "NVDA earnings — evento más market-moving de temporada"),
    "2026-05-21": (0.70,  None,              "May OPEX + post-NVDA volatilidad"),
}
# Activos con earnings próximos (no operar el día del earnings):
# Regla: si hay earnings hoy para un activo, skip ese activo ese día

# ── Stop-loss ─────────────────────────────────────────────────────────────────
# backtest 80 parquet files: SL@0.30 mejora PnL +36% vs Hold
# Trailing stop eliminado: backtest confirmó -7.1% PnL (contraproducente)
STOCK_SL_PRICE       = 0.30   # exit si precio ≤ 0.30 (recupera ~57% del capital)
SL_MONITOR_INTERVAL_S = 60    # verificar precios cada 60s

# Skip si ya tenemos posición abierta en ese activo
_open_tokens: set[str] = set()

# ── Clase principal ───────────────────────────────────────────────────────────

class AutoStocksEngine:
    """
    Motor de trading de stocks en Polymarket.

    Estrategia: detecta intraday momentum a las 11AM ET y entra en los mercados
    Up/Down de stocks antes de que el precio refleje la alta probabilidad del move.

    WR esperado: 92-95% | EV esperado: +5-20% por trade según precio de entrada.
    """

    def __init__(self, client: ClobClient, kill_switch: KillSwitch):
        self._client     = client
        self._ks         = kill_switch
        self._session: Optional[aiohttp.ClientSession] = None
        self._open_pos: dict[str, dict] = {}   # {token_id: {asset, direction, stake, ts}}
        self._journal_path = JOURNAL_PATH
        self._journal_path.parent.mkdir(exist_ok=True)
        self._total_budget = sum(v["budget"] for v in STOCK_ASSETS.values())
        self._pnl = 0.0
        # Budget diario de prueba
        self._daily_spend  = 0.0
        self._day_reset    = datetime.now(timezone.utc).date()
        mode_str = "LOG_ONLY (validacion)" if STOCKS_LOG_ONLY else "LIVE"
        logging.info(
            f"{TAG} v1.2 iniciado | {len(STOCK_ASSETS)} activos | "
            f"window={ENTRY_WINDOW_START_UTC}-{ENTRY_WINDOW_END_UTC}UTC ({ENTRY_WINDOW_START_UTC-4}AM-{ENTRY_WINDOW_END_UTC-4}PM ET) | "
            f"max_daily=${MAX_DAILY_BUDGET:.0f} | max_stake=${MAX_STAKE_PER_TRADE:.2f} | "
            f"WR_backtest=92% | MODO={mode_str}"
        )

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── Loop principal ────────────────────────────────────────────────────────

    async def run(self):
        """Loop principal — evalúa señales cada POLL_INTERVAL_S segundos."""
        if not _DATA_OK:
            logging.error(f"{TAG} yfinance no disponible — módulo detenido")
            return

        logging.info(
            f"{TAG} iniciando loop | señal 11AM ET | threshold {SIGNAL_THRESHOLD*100:.1f}% | "
            f"SL@{STOCK_SL_PRICE}"
        )
        # Arrancar monitor de stop-loss en background
        asyncio.create_task(self._monitor_stop_loss())

        while True:
            try:
                if self._ks.state.triggered:
                    logging.warning(f"{TAG} kill switch activo — pausando")
                    await asyncio.sleep(300)
                    continue

                now_utc = datetime.now(timezone.utc)
                # Solo operar en horario de mercado (aprox)
                if not self._is_market_hours(now_utc):
                    wait = self._secs_to_next_market(now_utc)
                    logging.info(f"{TAG} fuera de horario — próximo mercado en {wait//3600}h{(wait%3600)//60}m")
                    await asyncio.sleep(min(wait, 3600))
                    continue

                # Evaluar señales para todos los activos
                await self._evaluate_all_assets(now_utc)

            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"{TAG} error en loop: {e}", exc_info=True)

            await asyncio.sleep(POLL_INTERVAL_S)

    def _is_market_hours(self, dt: datetime) -> bool:
        """True si estamos en horario de mercado US (lunes-viernes, 9AM-4PM ET aprox)."""
        return in_et_window(dt, SIGNAL_HOUR_ET, 15)

    def _secs_to_next_market(self, now: datetime) -> int:
        """Segundos hasta la próxima ventana de mercado."""
        return seconds_until_et_window(now, SIGNAL_HOUR_ET)

    # ── Evaluación de señales ─────────────────────────────────────────────────

    def _reset_daily_if_needed(self):
        """Reinicia el contador diario de gasto si es un nuevo día UTC."""
        today = datetime.now(timezone.utc).date()
        if today != self._day_reset:
            logging.info(f"{TAG} nuevo día — reiniciando daily_spend (era ${self._daily_spend:.2f})")
            self._daily_spend = 0.0
            self._day_reset   = today

    def _get_risk_params(self, today_str: str) -> tuple[float, set]:
        """
        Consulta el calendario de riesgo macro para el día actual.

        Returns:
            (stake_multiplier, skip_assets): multiplicador sobre el stake Kelly
            y conjunto de activos a omitir por earnings/evento específico.
            multiplier=0.0 significa "no operar hoy" (mercado cerrado o riesgo sistémico máximo).
        """
        if today_str in RISK_CALENDAR:
            mult, skip, reason = RISK_CALENDAR[today_str]
            if mult == 0.0:
                logging.warning(f"{TAG} 🚫 [{today_str}] BLOQUEADO — {reason}")
            elif mult < 1.0:
                skip_str = f", skip={skip}" if skip else ""
                logging.info(f"{TAG} ⚠️  [{today_str}] stake×{mult:.0%}{skip_str} — {reason}")
            return mult, skip or set()
        return 1.0, set()  # día normal

    async def _evaluate_all_assets(self, now_utc: datetime):
        """Evalúa señal para cada activo y entra si hay edge."""
        self._reset_daily_if_needed()

        # Consultar calendario de riesgo macro
        today_str = now_utc.strftime("%Y-%m-%d")
        risk_mult, skip_assets = self._get_risk_params(today_str)

        if risk_mult == 0.0:
            logging.info(f"{TAG} 🚫 día bloqueado por calendario de riesgo — no operar")
            return

        # Verificar si ya agotamos el budget diario
        if self._daily_spend >= MAX_DAILY_BUDGET:
            logging.info(f"{TAG} budget diario agotado (${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f}) — esperando mañana")
            return

        remaining = MAX_DAILY_BUDGET - self._daily_spend
        risk_info = f" [risk×{risk_mult:.0%}]" if risk_mult < 1.0 else ""
        logging.info(f"{TAG} evaluando activos | budget restante: ${remaining:.2f}/${MAX_DAILY_BUDGET:.0f}{risk_info}")

        signals = await self._get_signals_batch()

        for sym, cfg in STOCK_ASSETS.items():
            try:
                if len(self._open_pos) >= MAX_OPEN_POSITIONS:
                    logging.debug(f"{TAG} max posiciones abiertas ({MAX_OPEN_POSITIONS})")
                    break

                # Saltar activos bloqueados por earnings u evento específico
                if sym in skip_assets:
                    logging.info(f"{TAG} {sym} SKIP — bloqueado por calendario de riesgo ({today_str})")
                    continue

                signal_ret = signals.get(sym)

                if signal_ret is None:
                    continue

                direction = "UP" if signal_ret > 0 else "DOWN"
                pct = abs(signal_ret) * 100

                logging.debug(f"{TAG} {sym}: ret={signal_ret:+.3f} ({direction})")

                # Buscar mercado activo
                market = await self._find_stock_market(sym, cfg["market_kw"])
                if market is None:
                    # FIX 2026-04-24: Polymarket no siempre tiene Up/Down de stocks.
                    # Loggeamos la SEÑAL aun sin mercado para acumular data de validación.
                    # El WR 92% del backtest debería mantenerse — tracking esto cierra el loop.
                    logging.info(
                        f"{TAG} [SIGNAL-NO-MARKET] {sym} {direction} "
                        f"ret={signal_ret:+.2%} (Polymarket sin mercado stock hoy)"
                    )
                    self._log_journal(
                        sym, direction,
                        title=f"{sym} Up or Down {now_utc.strftime('%Y-%m-%d')}",
                        price=-1.0,      # marker: no Polymarket price
                        stake=0.0,       # no stake (no market)
                        event="signal_no_market",
                    )
                    continue

                token_id = market["token_yes"] if direction == "UP" else market["token_no"]

                # Skip si ya tenemos posición en este token
                if token_id in self._open_pos:
                    continue

                # Verificar precio del token
                price = await self._get_token_price(token_id)
                if price is None:
                    continue

                # Filtro de precio: evitar tokens ya priceados
                if price > MAX_ENTRY_PRICE:
                    logging.info(f"{TAG} {sym} {direction} SKIP — precio {price:.2f} > {MAX_ENTRY_PRICE:.2f} (ya priceado)")
                    continue
                if price < MIN_ENTRY_PRICE:
                    logging.info(f"{TAG} {sym} {direction} SKIP — precio {price:.2f} demasiado bajo")
                    continue

                # Calcular stake con Kelly + multiplicador de riesgo
                wr = cfg["wr_backtest"]
                stake = self._kelly_stake(cfg["budget"], wr, price)
                stake = round(stake * risk_mult, 2)  # aplicar multiplicador de riesgo macro
                if stake < MIN_STAKE_PER_TRADE:
                    if risk_mult < 1.0:
                        logging.debug(f"{TAG} {sym} stake reducido a ${stake:.2f} por risk_mult={risk_mult:.0%} — por debajo del mínimo")
                    continue

                # Verificar que no superamos el budget diario
                if self._daily_spend + stake > MAX_DAILY_BUDGET:
                    remaining_budget = MAX_DAILY_BUDGET - self._daily_spend
                    if remaining_budget < MIN_STAKE_PER_TRADE:
                        logging.info(f"{TAG} budget diario casi agotado (${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f}) — parando")
                        break
                    stake = remaining_budget  # usar lo que queda
                    logging.info(f"{TAG} {sym}: stake reducido a ${stake:.2f} (budget restante)")

                # Ejecutar trade
                logging.info(f"{TAG} SEÑAL {sym}: ret={signal_ret:+.2%} → {direction} | stake=${stake:.2f} | price={price:.3f}")
                await self._place_order(
                    sym, direction, token_id, price, stake, market["title"],
                    market.get("tick_size", "0.01"),
                )

            except Exception as e:
                logging.error(f"{TAG} error evaluando {sym}: {e}")

    async def _get_signals_batch(self) -> dict[str, Optional[float]]:
        """Fetch all stock moves in one TradingView scanner request."""
        tickers = [f"NASDAQ:{sym}" for sym in STOCK_ASSETS]
        body = {
            "symbols": {"tickers": tickers, "query": {"types": []}},
            "columns": ["close", "change"],
        }
        session = await self._get_session()
        try:
            async with session.post(
                TRADINGVIEW_SCAN_URL,
                json=body,
                timeout=aiohttp.ClientTimeout(total=SIGNAL_FETCH_TIMEOUT_SECONDS),
            ) as resp:
                if resp.status != 200:
                    logging.warning(f"{TAG} TradingView HTTP {resp.status}")
                    return {}
                payload = await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logging.warning(f"{TAG} TradingView DATA-TIMEOUT/error: {exc}")
            return {}

        signals: dict[str, Optional[float]] = {}
        for row in payload.get("data", []):
            try:
                sym = row["s"].split(":", 1)[1]
                current, change_pct = map(float, row["d"][:2])
                ret = change_pct / 100.0
                previous = current / (1.0 + ret)
                logging.info(
                    f"{TAG} {sym}: prev_close=${previous:.2f} | "
                    f"current=${current:.2f} | ret={ret:+.2%}"
                )
                signals[sym] = ret if abs(ret) >= SIGNAL_THRESHOLD else None
            except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
                continue
        return signals

    async def _get_signal_async(self, sym: str) -> Optional[float]:
        """Return the 11AM ET momentum signal from Yahoo's chart endpoint."""
        session = await self._get_session()
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
        params = {"range": "5d", "interval": "1h", "includePrePost": "false"}
        try:
            async with session.get(url, params=params) as resp:
                if resp.status != 200:
                    logging.warning(f"{TAG} {sym} Yahoo HTTP {resp.status}")
                    return None
                payload = await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logging.warning(f"{TAG} error Yahoo {sym}: {exc}")
            return None

        try:
            result = payload["chart"]["result"][0]
            timestamps = result["timestamp"]
            closes = result["indicators"]["quote"][0]["close"]
            bars = [
                (datetime.fromtimestamp(ts, timezone.utc).astimezone(ET), float(close))
                for ts, close in zip(timestamps, closes)
                if close is not None
            ]
            trading_days = sorted({stamp.date() for stamp, _ in bars})
            today = datetime.now(timezone.utc).astimezone(ET).date()
            previous_days = [day for day in trading_days if day < today]
            today_bars = [(stamp, close) for stamp, close in bars if stamp.date() == today]
            if not previous_days or not today_bars:
                return None
            prev_day = previous_days[-1]
            prev_close = [close for stamp, close in bars if stamp.date() == prev_day][-1]
            current_stamp, current_price = today_bars[-1]
            if current_stamp.hour < SIGNAL_HOUR_ET:
                return None
            ret = (current_price / prev_close) - 1
            logging.info(
                f"{TAG} {sym}: prev_close=${prev_close:.2f} | "
                f"current=${current_price:.2f} | ret={ret:+.2%}"
            )
            return ret if abs(ret) >= SIGNAL_THRESHOLD else None
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            logging.warning(f"{TAG} respuesta Yahoo invalida {sym}: {exc}")
            return None

    def _get_signal(self, sym: str) -> Optional[float]:
        """
        Descarga datos yfinance 1h y calcula retorno vs cierre anterior.

        Returns:
            float: retorno positivo = señal UP, negativo = señal DOWN
            None: sin señal (|ret| < SIGNAL_THRESHOLD o datos insuficientes)
        """
        try:
            # Download 5 días de datos 1h para tener el close de ayer
            df = yf.download(sym, period="5d", interval="1h",
                             auto_adjust=True, progress=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            if len(df) < 8:
                return None

            # Timezone ET
            if df.index.tz is None:
                df.index = df.index.tz_localize("UTC")
            df.index = df.index.tz_convert("America/New_York")
            df["date"]   = df.index.date
            df["hour"]   = df.index.hour

            today   = df.index[-1].date()
            trading_days = sorted(df["date"].unique())

            # Necesitamos al menos 2 días de trading
            if len(trading_days) < 2:
                return None

            # Close de ayer (día de trading previo a hoy)
            today_idx = trading_days.index(today) if today in trading_days else -1
            if today_idx < 1:
                return None
            prev_day = trading_days[today_idx - 1]

            # Close previo = último precio del día anterior
            prev_bars = df[df["date"] == prev_day]
            if len(prev_bars) == 0:
                return None
            prev_close = prev_bars["Close"].iloc[-1]

            # Precio actual (última barra disponible hoy)
            today_bars = df[df["date"] == today]
            if len(today_bars) == 0:
                return None
            current_price = today_bars["Close"].iloc[-1]
            current_hour  = today_bars.index[-1].hour

            # Solo señal si estamos en o después de la hora señal
            if current_hour < SIGNAL_HOUR_ET:
                logging.debug(f"{sym}: hora actual {current_hour} < señal {SIGNAL_HOUR_ET} — esperar")
                return None

            ret = (current_price / prev_close) - 1

            if abs(ret) < SIGNAL_THRESHOLD:
                logging.debug(f"{sym}: |ret|={abs(ret):.3f} < {SIGNAL_THRESHOLD:.3f} — sin señal")
                return None

            return ret

        except Exception as e:
            logging.warning(f"{TAG} error descargando {sym}: {e}")
            return None

    # ── Market search ─────────────────────────────────────────────────────────

    async def _find_stock_market(self, sym: str, keywords: list) -> Optional[dict]:
        """
        Busca mercado de stock en Polymarket.
        v1.1: Búsqueda en dos niveles:
          1. Mercados "Up or Down" diarios (resolución hoy, <30h)
          2. Mercados semanales "close above/below $X" (resolución <8 días)
        """
        session = await self._get_session()
        try:
            slug_prefixes = ("ndx", "qqq") if sym == "QQQ" else (sym.lower(),)
            spec = TradFiAssetSpec(sym, tuple(keywords), slug_prefixes)
            contract = await discover_daily_contract(
                session, spec, datetime.now(timezone.utc).astimezone(ET).date()
            )
            if contract:
                try:
                    from core.clob_book_cache import get_clob_book_cache
                    get_clob_book_cache().subscribe([contract.token_up, contract.token_down])
                except Exception:
                    pass
                end_ts = datetime.fromisoformat(
                    contract.end_date.replace("Z", "+00:00")
                ).timestamp()
                return {
                    "title": contract.title,
                    "token_yes": contract.token_up,
                    "token_no": contract.token_down,
                    "condition": "",
                    "market_type": "updown_daily",
                    "remaining_h": max(0.0, (end_ts - time.time()) / 3600),
                    "tick_size": contract.tick_size,
                    "liquidity": contract.liquidity,
                    "slug": contract.slug,
                }

            params = {"active": "true", "limit": "500", "closed": "false",
                      "order": "volume", "ascending": "false"}
            async with session.get(
                f"{GAMMA_API}/markets",
                params=params,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as r:
                if r.status != 200:
                    return None
                markets = await r.json()

            now_ts = time.time()
            n_kw_match = 0
            n_updown = 0
            n_weekly = 0

            def _parse_tokens_outcomes(m: dict) -> tuple[list, list]:
                tokens = m.get("clobTokenIds") or []
                if isinstance(tokens, str):
                    try: tokens = json.loads(tokens)
                    except Exception: tokens = []
                outcomes_raw = m.get("outcomes", "[]")
                if isinstance(outcomes_raw, str):
                    try: outcomes = json.loads(outcomes_raw)
                    except Exception: outcomes = []
                else:
                    outcomes = list(outcomes_raw) if outcomes_raw else []
                return tokens, outcomes

            def _parse_end_ts(m: dict) -> float:
                end_str = (m.get("endDateIso") or m.get("end_date_iso")
                           or m.get("endDate") or "")
                if end_str:
                    try:
                        return datetime.fromisoformat(
                            str(end_str).replace("Z", "+00:00")).timestamp()
                    except Exception:
                        pass
                try:
                    return float(m.get("end_date") or m.get("endDateTs") or 0)
                except Exception:
                    return 0.0

            for m in markets:
                title = (m.get("question") or m.get("title") or "").lower()

                if not any(kw in title for kw in keywords):
                    continue
                n_kw_match += 1

                tokens, outcomes = _parse_tokens_outcomes(m)
                if len(tokens) < 2:
                    continue

                end_ts = _parse_end_ts(m)
                if not end_ts:
                    continue
                remaining_h = (end_ts - now_ts) / 3600.0
                if remaining_h < 0.5:
                    continue  # ya expiró o casi

                up_first = True
                if outcomes and len(outcomes) >= 2:
                    first_out = str(outcomes[0]).lower()
                    up_first = ("up" in first_out or "yes" in first_out or "higher" in first_out)
                token_yes = tokens[0] if up_first else tokens[1]
                token_no  = tokens[1] if up_first else tokens[0]

                # ── Nivel 1: Up/Down diario (resolución hoy, <30h) ─────────
                if "up or down" in title:
                    n_updown += 1
                    if remaining_h > 30:
                        continue  # mercado semanal/mensual, no diario
                    logging.info(f"{TAG} {sym}: mercado Up/Down encontrado ({remaining_h:.1f}h) — {title[:60]}")
                    return {
                        "title":      m.get("question") or m.get("title", ""),
                        "token_yes":  token_yes,
                        "token_no":   token_no,
                        "condition":  m.get("conditionId", ""),
                        "market_type": "updown_daily",
                        "remaining_h": remaining_h,
                    }

                # ── Nivel 2: Weekly "close above/below $X" (fallback) ──────
                # Ejemplo: "Will TSLA close above $310 end of April?"
                has_weekly = any(kw in title for kw in
                    ["close above", "close below", "finish above", "finish below",
                     "end of", "week of", "hit (high)", "hit (low)", "above $", "below $"])
                if has_weekly and 1 <= remaining_h <= 8 * 24:
                    n_weekly += 1
                    logging.info(f"{TAG} {sym}: mercado semanal encontrado ({remaining_h:.1f}h) — {title[:60]}")
                    return {
                        "title":      m.get("question") or m.get("title", ""),
                        "token_yes":  token_yes,
                        "token_no":   token_no,
                        "condition":  m.get("conditionId", ""),
                        "market_type": "weekly",
                        "remaining_h": remaining_h,
                    }

            logging.info(
                f"{TAG} {sym}: sin mercados | kw_match={n_kw_match} "
                f"updown={n_updown} weekly={n_weekly} — Polymarket no tiene Up/Down de stocks hoy"
            )
            return None

        except Exception as e:
            logging.error(f"{TAG} error buscando mercado {sym}: {e}")
            return None

    # ── Pricing ───────────────────────────────────────────────────────────────

    async def _get_token_price(self, token_id: str) -> Optional[float]:
        """
        Consulta el precio ask del token en el CLOB.
        v1.1: usa order book (/book) en lugar de midpoint — más confiable y consistente
        con el resto de módulos del sistema.
        """
        session = await self._get_session()
        try:
            async with session.get(
                f"{CLOB_API}/book",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            asks = sorted(data.get("asks", []),
                          key=lambda x: float(x.get("price", 1.0)))
            if asks:
                return float(asks[0]["price"])
            # Fallback: midpoint si no hay asks
            async with session.get(
                f"{CLOB_API}/midpoint",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status == 200:
                    data = await r.json()
                    mid = data.get("mid")
                    if mid is not None:
                        return float(mid)
            return None
        except Exception as e:
            logging.debug(f"{TAG} error obteniendo precio {token_id[:10]}...: {e}")
            return None

    # ── Sizing ────────────────────────────────────────────────────────────────

    def _kelly_stake(self, budget: float, wr: float, price: float) -> float:
        """
        Kelly sizing para apuesta binaria Polymarket.

        b  = pago por unidad = (1 - price) / price  (aprox.)
        f* = (p*b - q) / b   (Kelly fraction)
        stake = min(f* * KELLY_FRACTION * budget, MAX_STAKE)
        """
        if price <= 0 or price >= 1:
            return 0.0
        q = 1 - wr
        b = (1 - price) / price   # pago por $1 apostado si ganamos
        if b <= 0:
            return 0.0
        kelly_f = (wr * b - q) / b
        if kelly_f <= 0:
            return 0.0
        raw_stake = kelly_f * KELLY_FRACTION * budget
        return min(max(raw_stake, 0.0), MAX_STAKE_PER_TRADE)

    # ── Order execution ───────────────────────────────────────────────────────

    async def _place_order(self, sym: str, direction: str, token_id: str,
                           price: float, stake: float, title: str,
                           tick_size: str = "0.01"):
        """
        Coloca orden FOK en Polymarket CLOB.
        v1.1 fixes:
          - tick_size como string "0.01" (era int 0.01 → rechazada silenciosamente)
          - Chequea resp.get("success") no resp.get("status") (match otros módulos)
          - run_in_executor para no bloquear event loop
          - FOK en lugar de GTC (cleaner, match otros módulos)
          - Guarda size en open_pos para stop-loss correcto
        """
        try:
            # Redondear price a 2 decimales (Polymarket exige tick=0.01)
            price = round(price, 2)
            size  = round(stake / price, 4)   # shares = USDC / price

            # ── Modo validacion: loguear señal sin ejecutar ───────────────────
            if STOCKS_LOG_ONLY:
                logging.info(
                    f"{TAG} [LOG_ONLY] SEÑAL {sym} {direction} | "
                    f"stake=${stake:.2f} @ {price:.3f} | title={title[:45]}"
                )
                self._log_journal(sym, direction, title, price, stake, "log_only")
                return

            logging.info(
                f"{TAG} >> TRADE {sym} {direction} | "
                f"stake=${stake:.2f} @ {price:.3f} | {title[:50]}"
            )

            loop = asyncio.get_event_loop()

            # create_order y post_order son síncronos → run_in_executor
            # v1.1: tick_size DEBE ser string "0.01", no float 0.01
            order_args = OrderArgs(
                price=price,
                size=size,
                side=BUY,
                token_id=token_id,
            )
            try:
                signed_order = await loop.run_in_executor(
                    None,
                    lambda: self._client.create_order(
                        order_args,
                        PartialCreateOrderOptions(tick_size=tick_size),
                    ),
                )
            except Exception as e:
                logging.warning(f"{TAG} {sym} create_order error: {e}")
                return

            try:
                # FOK: fill immediato o cancelar. Si no hay liquidez, la orden
                # no queda colgada en el libro. Mercados de stocks tienen liquidez ok.
                resp = await loop.run_in_executor(
                    None,
                    lambda: self._client.post_order(signed_order, OrderType.FOK),
                )
            except Exception as e:
                logging.warning(f"{TAG} {sym} post_order error: {e}")
                return

            # v1.1: chequear success field, no status field
            if not resp or not resp.get("success"):
                err = resp.get("errorMsg", "") if resp else "no response"
                logging.warning(f"{TAG} {sym} ORDER RECHAZADA: {err}")
                return

            order_id = resp.get("orderID", "?")[:10]
            self._open_pos[token_id] = {
                "sym":       sym,
                "direction": direction,
                "title":     title,
                "price":     price,
                "stake":     stake,
                "size":      size,   # v1.1: guardar size para stop-loss correcto
                "ts":        time.time(),
                "order_id":  order_id,
            }
            self._daily_spend += stake
            self._log_journal(sym, direction, title, price, stake, "entered")
            logging.info(
                f"{TAG} ORDER FILLED {sym} {direction} [{order_id}] | "
                f"stake=${stake:.2f} @ {price:.3f} | "
                f"daily=${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f}"
            )
            try:
                from engine.modules.tg_commands import TG_STATE
                wr_bt = STOCK_ASSETS.get(sym, {}).get("wr_backtest", 0.925)
                TG_STATE["open_positions"][token_id] = {
                    "asset":           title,
                    "size_usdc":       stake,
                    "entry_price":     price,
                    "live_price":      price,
                    "strategy":        "AUTO_STOCKS",
                    "side":            direction,
                    "market_type":     "stocks_intraday",
                    "p_win_estimated": wr_bt,
                    "_open_ts":        time.time(),
                }
            except Exception:
                pass

        except Exception as e:
            logging.error(f"{TAG} error en _place_order {sym}: {e}", exc_info=True)

    # ── Journal ───────────────────────────────────────────────────────────────

    def _log_journal(self, sym: str, direction: str, title: str,
                     price: float, stake: float, event: str):
        """Persiste trade en JSONL."""
        entry = {
            "ts":        time.time(),
            "sym":       sym,
            "direction": direction,
            "title":     title[:80],
            "price":     price,
            "stake":     stake,
            "event":     event,
        }
        try:
            with open(self._journal_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            logging.warning(f"{TAG} error escribiendo journal: {e}")

    # ── Stop-Loss Monitor ─────────────────────────────────────────────────────

    async def _sell_position(self, token_id: str, pos: dict, current_price: float) -> bool:
        """
        Vende una posición abierta via CLOB (SELL order FOK).
        v1.1 fixes:
          - usa pos["size"] almacenado (no recalcula desde stake/price)
          - tick_size="0.01" (string)
          - chequea success field
          - run_in_executor
        """
        sym   = pos.get("sym", "?")
        title = pos.get("title", "?")
        stake = pos.get("stake", 0.0)
        # v1.1: usar size guardado en open_pos, no recalcular
        size  = pos.get("size") or round(stake / max(pos.get("price", 1.0), 0.01), 4)
        try:
            current_price = round(max(current_price - 0.01, 0.02), 2)  # sell ligeramente abajo
            loop = asyncio.get_event_loop()
            order_args = OrderArgs(
                price=current_price,
                size=size,
                side=SELL,
                token_id=token_id,
            )
            signed_order = await loop.run_in_executor(
                None,
                lambda: self._client.create_order(
                    order_args,
                    PartialCreateOrderOptions(tick_size="0.01"),  # v1.1: string
                ),
            )
            resp = await loop.run_in_executor(
                None,
                lambda: self._client.post_order(signed_order, OrderType.FOK),
            )
            if resp and resp.get("success"):
                pnl = round(current_price * size - stake, 2)
                logging.info(
                    f"{TAG} [SELL] {sym} STOP_LOSS @ {current_price:.3f} "
                    f"stake=${stake:.2f} pnl=${pnl:+.2f} | {title[:35]}"
                )
                self._log_journal(sym, pos.get("direction", "?"), title,
                                  current_price, stake, "stop_loss")
                self._pnl += pnl
                return True
            else:
                err = resp.get("errorMsg", "?") if resp else "no response"
                logging.warning(f"{TAG} [SELL] {sym} rechazado: {err}")
                return False
        except Exception as e:
            logging.error(f"{TAG} error en _sell_position {sym}: {e}", exc_info=True)
            return False

    async def _monitor_stop_loss(self):
        """
        Loop de monitoreo de stop-loss: cada SL_MONITOR_INTERVAL_S segundos
        verifica el precio de cada posición abierta y sale si ≤ STOCK_SL_PRICE.
        backtest 80 parquet: SL@0.30 mejora PnL +36% vs Hold.
        """
        await asyncio.sleep(30)   # esperar que las primeras órdenes se llenen
        while True:
            try:
                if not self._open_pos:
                    await asyncio.sleep(SL_MONITOR_INTERVAL_S)
                    continue

                to_close: list[str] = []
                for token_id, pos in list(self._open_pos.items()):
                    if self._ks.state.triggered:
                        break
                    px = await self._get_token_price(token_id)
                    if px is None:
                        continue

                    # ── Resolución normal ──────────────────────────────────────
                    if px >= 0.95:
                        pnl = round((1.0 - pos["price"]) * (pos["stake"] / pos["price"]), 2)
                        logging.info(f"{TAG} [WIN] {pos['sym']} resuelto YES pnl=+${pnl:.2f}")
                        self._pnl += pnl
                        self._log_journal(pos["sym"], pos.get("direction", "?"),
                                          pos["title"], 1.0, pos["stake"], "resolved_win")
                        to_close.append(token_id)

                    elif px <= 0.05:
                        pnl = -pos["stake"]
                        logging.info(f"{TAG} [LOSS] {pos['sym']} resuelto NO pnl=${pnl:.2f}")
                        self._pnl += pnl
                        self._log_journal(pos["sym"], pos.get("direction", "?"),
                                          pos["title"], 0.0, pos["stake"], "resolved_loss")
                        to_close.append(token_id)

                    # ── Stop-Loss ──────────────────────────────────────────────
                    elif px <= STOCK_SL_PRICE:
                        logging.info(
                            f"{TAG} [SL] {pos['sym']} precio={px:.3f} ≤ {STOCK_SL_PRICE} "
                            f"(entrada={pos['price']:.3f}) — activando STOP_LOSS"
                        )
                        sold = await self._sell_position(token_id, pos, px)
                        if sold:
                            to_close.append(token_id)

                for tid in to_close:
                    self._open_pos.pop(tid, None)
                    try:
                        from engine.modules.tg_commands import TG_STATE
                        TG_STATE["open_positions"].pop(tid, None)
                    except Exception:
                        pass

            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"{TAG} error en _monitor_stop_loss: {e}", exc_info=True)

            await asyncio.sleep(SL_MONITOR_INTERVAL_S)

    def status(self) -> str:
        """String de estado para logs y Telegram."""
        open_count  = len(self._open_pos)
        assets_open = [v["sym"] for v in self._open_pos.values()]
        remaining   = MAX_DAILY_BUDGET - self._daily_spend
        return (
            f"{TAG} posiciones={open_count}/{MAX_OPEN_POSITIONS} "
            f"activos={assets_open} | "
            f"budget_hoy=${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f} "
            f"(restante=${remaining:.2f}) | pnl=${self._pnl:+.2f}"
        )


# ── Singleton para importar desde main.py ────────────────────────────────────
# (se instancia en main.py con client y kill_switch)

# ── CLI de prueba ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import logging as _log
    _log.basicConfig(level=_log.INFO, format="%(asctime)s %(message)s")

    async def demo():
        print("AutoStocks — Demo de señales")
        print("=" * 50)

        if not _DATA_OK:
            print("ERROR: yfinance no disponible")
            return

        # Simular get_signal para todos los activos
        import yfinance as _yf
        import pandas as _pd
        import numpy as _np

        # Instancia dummy para probar _get_signal
        class _Dummy:
            def _get_signal(self, sym):
                return AutoStocksEngine._get_signal(None, sym)

        now = datetime.now(timezone.utc)
        print(f"Hora actual UTC: {now.strftime('%Y-%m-%d %H:%M')} | ET: {now.hour - 4}h")
        print()
        print(f"{'Sym':<8} {'Ret vs PrevClose':>18} {'Señal':>8} {'Stake':>8}")
        print("-" * 50)

        # Crear engine dummy para probar
        class _MockKS:
            triggered = False

        # Probar señales sin CLOB (modo solo análisis)
        for sym, cfg in STOCK_ASSETS.items():
            try:
                import yfinance as yf
                import pandas as pd

                df = yf.download(sym, period="5d", interval="1h", auto_adjust=True, progress=False)
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.droplevel(1)
                if df.index.tz is None:
                    df.index = df.index.tz_localize("UTC")
                df.index = df.index.tz_convert("America/New_York")
                df["date"] = df.index.date
                df["hour"] = df.index.hour

                trading_days = sorted(df["date"].unique())
                if len(trading_days) < 2:
                    continue

                today = trading_days[-1]
                prev_day = trading_days[-2]
                prev_close = df[df["date"] == prev_day]["Close"].iloc[-1]
                today_df = df[df["date"] == today]
                if len(today_df) == 0:
                    continue
                current = today_df["Close"].iloc[-1]
                ret = (current / prev_close) - 1

                direction = "UP" if ret > SIGNAL_THRESHOLD else ("DOWN" if ret < -SIGNAL_THRESHOLD else "NEUTRAL")
                wr = cfg["wr_backtest"]

                # Estimate stake at price 0.60 (mid-range scenario)
                est_price = 0.60
                b = (1 - est_price) / est_price
                q = 1 - wr
                kelly_f = (wr * b - q) / b
                stake = min(kelly_f * KELLY_FRACTION * cfg["budget"], MAX_STAKE_PER_TRADE)

                signal_str = f"{'→ ' + direction if direction != 'NEUTRAL' else '  NEUTRAL'}"
                stake_str = f"${stake:.2f}" if direction != "NEUTRAL" else "-"
                print(f"{sym:<8} {ret*100:>+17.2f}%  {signal_str:>8} {stake_str:>8}")

            except Exception as e:
                print(f"{sym:<8} ERROR: {e}")

        print()
        print("NOTA: Señal efectiva requiere hora ET >= 11AM y mercado US abierto (L-V)")
        print(f"Break-even Polymarket: 56.10% | WR esperado: 91-95%")
        print(f"EV estimado si precio=0.65: ({0.925:.2%} × $1) - $0.65 - 0.02 = ${0.925*1 - 0.65 - 0.02:.3f} por $1 bet")

    asyncio.run(demo())
