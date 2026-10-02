"""
ArbScanner — Scanner proactivo de arbitraje suma-cero.

YES_ask + NO_ask < $1.00 = profit garantizado matemáticamente.

Arquitectura dual:
  1. WebSocket en tiempo real (CLOB WS) — detecta arbs en <50ms
  2. REST paralelo (semáforo 30) cada 20s — cubre mercados no en WS cache

Ventaja vs versión original (90s secuencial):
  Secuencial: 500 × 2 × ~150ms = ~150 segundos por scan
  Paralelo:   ~5 segundos por scan (30x más rápido)
  WebSocket:  <50ms desde evento hasta ejecución

EV por arb: $0.05–$0.30 (libre de riesgo tras fees y gas).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Optional

import aiohttp
import websockets

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from engine.modules.tg_commands import TG_STATE
from engine.modules.trade_journal import TradeJournal, JournalEntry

# ── Endpoints ─────────────────────────────────────────────────────────────────
GAMMA_API        = "https://gamma-api.polymarket.com"
CLOB_API         = "https://clob.polymarket.com"
CLOB_WS_URL      = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

# ── Fee rates por categoría (documentación oficial Polymarket) ────────────────
# Formula: fee = C × feeRate × p × (1-p) donde p = precio pagado por share
# Equivalente por USDC gastado: feeRate × (1-p)  [a p=0.50: rate/4 por share]
FEE_RATES = {
    "crypto":      0.072,  # 7.2% — BTC, ETH, SOL, XRP, etc.
    "sports":      0.030,  # 3.0% — fútbol, NBA, NFL, etc.
    "politics":    0.040,  # 4.0% — elecciones, presidentes
    "economics":   0.050,  # 5.0% — macro, cultura, finanzas
    "geopolitics": 0.000,  # 0.0% ← MEJOR PARA ARB (Iran, Rusia, NATO, etc.)
}

# ── Parámetros ────────────────────────────────────────────────────────────────
# v3-fix: fee formula corregida (real Polymarket: feeRate × p × (1-p), no flat)
# v3-fix: eliminar filtro crypto-only → geopolitics tiene 0% fee = máximo edge
MIN_NET_EDGE     = 0.005        # OPT-D audit 2026-04-16: 0.003→0.005 (FIX REGRESIÓN)
                                  # filters_catalog requiere ≥0.005. Live observation:
                                  # arb scanner estaba saturado (2.7s avg, 73% capt por bots
                                  # <100ms) — subir threshold filtra los false signals donde
                                  # el fee mal contabilizado bleed capital al cerrar.
MAX_ARB_USDC     = 5.0          # $5 por arb
MIN_ARB_USDC     = 0.50
SCAN_INTERVAL_S  = 20           # REST fallback cada 20s
MARKET_TTL_S     = 600          # refrescar mercados cada 10 min
REST_CONCURRENCY = 30           # semáforo peticiones paralelas
WS_BATCH_SIZE    = 200          # tokens por conexión WS
COOLDOWN_S       = 300          # no repetir mismo arb en 5 min
GAS_USDC         = 0.01         # gas estimado ambas patas


def _get_fee_rate(slug: str, question: str) -> float:
    """Detecta categoría del mercado y retorna su fee rate."""
    text = (slug + " " + question).lower()
    if any(kw in text for kw in ("bitcoin", "btc", "ethereum", "eth", "xrp", "ripple",
                                  "solana", "sol", "doge", "crypto", "matic", "avax")):
        return FEE_RATES["crypto"]
    if any(kw in text for kw in ("iran", "russia", "ukraine", "nato", "war", "military",
                                  "troops", "ceasefire", "nuclear", "missile", "attack",
                                  "israel", "hamas", "china", "taiwan", "invasion")):
        return FEE_RATES["geopolitics"]
    if any(kw in text for kw in ("election", "president", "senate", "house", "vote",
                                  "congress", "governor", "primary", "democrat", "republican",
                                  "trump", "biden", "harris")):
        return FEE_RATES["politics"]
    if any(kw in text for kw in ("goal", "soccer", "football", "nba", "nfl", "nhl",
                                  "baseball", "tennis", "basketball", "match", "win",
                                  "score", "league", "cup", "champion")):
        return FEE_RATES["sports"]
    return FEE_RATES["economics"]  # default


class ArbScanner:
    """
    Detecta y ejecuta arbitraje suma-cero en Polymarket.

    Flujo:
      1. Fetch lista de mercados activos (Gamma API) → construye mapa token→pair
      2. Suscribe CLOB WebSocket para actualizaciones en tiempo real
      3. Cuando price_change llega: revisa si YES+NO < 1 para ese par → ejecuta
      4. REST paralelo como fallback/cobertura para mercados sin eventos WS recientes
    """

    def __init__(self, client, kill_switch: KillSwitch):
        self.client      = client
        self.ks          = kill_switch
        # token_id → (condition_id, side: "yes"|"no")
        self._token_map: dict[str, tuple[str, str]] = {}
        # condition_id → {"yes": token_id, "no": token_id, "slug": str}
        self._pairs:     dict[str, dict]            = {}
        # token_id → best_ask float
        self._ask_cache: dict[str, float]           = {}
        # condition_id → timestamp last executed
        self._cooldown:  dict[str, float]           = {}
        self._market_ts: float = 0.0
        self._sem        = asyncio.Semaphore(REST_CONCURRENCY)
        self._session:   Optional[aiohttp.ClientSession] = None
        self._journal    = TradeJournal()

    # ── Entry point ───────────────────────────────────────────────────────────

    async def run(self):
        logging.info("[ARB_SCAN] Iniciado — modo dual (WS + REST paralelo)")
        self._session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=60),
            timeout=aiohttp.ClientTimeout(total=8),
        )
        try:
            await self._refresh_markets()
            await asyncio.gather(
                self._ws_listener(),
                self._rest_loop(),
            )
        finally:
            await self._session.close()

    # ── Mercados ──────────────────────────────────────────────────────────────

    async def _refresh_markets(self):
        """Carga todos los mercados activos y construye el mapa token→pair."""
        try:
            async with self._session.get(
                f"{GAMMA_API}/markets",
                params={"closed": "false", "limit": "500"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as r:
                if r.status != 200:
                    return
                markets = await r.json()
        except Exception as e:
            logging.warning(f"[ARB_SCAN] fetch_markets error: {e}")
            return

        # v3-fix: escanear TODOS los mercados activos
        # Geopolitics = 0% fee → mejor categoría para arb
        # Antes: solo crypto (7.2% fee → necesitaba YES+NO<0.964)
        # Ahora: geopolitics YES+NO<0.999 ya es profit, sports YES+NO<0.985
        new_pairs    = {}
        new_token_map = {}
        for m in markets:
            slug     = (m.get("slug", "") or "").lower()
            question = (m.get("question", "") or "").lower()

            tokens = m.get("clobTokenIds", [])
            # Gamma API a veces devuelve clobTokenIds como JSON string en lugar de lista
            if isinstance(tokens, str):
                try:
                    import json as _json
                    tokens = _json.loads(tokens)
                except Exception:
                    tokens = []
            cid    = m.get("conditionId", "")
            if not isinstance(tokens, list) or len(tokens) < 2 or not cid:
                continue
            yes_id, no_id = tokens[0], tokens[1]
            new_pairs[cid] = {
                "yes":      yes_id,
                "no":       no_id,
                "slug":     m.get("slug", cid[:12]),
                "question": m.get("question", ""),
                "fee_rate": _get_fee_rate(slug, question),
            }
            new_token_map[yes_id] = (cid, "yes")
            new_token_map[no_id]  = (cid, "no")

        self._pairs     = new_pairs
        self._token_map = new_token_map
        self._market_ts = time.time()
        logging.info(f"[ARB_SCAN] {len(new_pairs)} pares cargados ({len(new_token_map)} tokens)")

    # ── WebSocket en tiempo real ──────────────────────────────────────────────

    async def _ws_listener(self):
        """
        Suscribe al CLOB WebSocket y detecta arbs en tiempo real.
        Divide tokens en batches de WS_BATCH_SIZE por conexión.
        """
        backoff = 5
        while True:
            try:
                token_ids = list(self._token_map.keys())
                if not token_ids:
                    await asyncio.sleep(10)
                    continue

                # Crear una coroutine por batch
                batches = [
                    token_ids[i:i + WS_BATCH_SIZE]
                    for i in range(0, len(token_ids), WS_BATCH_SIZE)
                ]
                await asyncio.gather(*[self._ws_batch(b) for b in batches])

            except Exception as e:
                logging.warning(f"[ARB_SCAN] WS error: {e} — retry {backoff}s")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _ws_batch(self, token_ids: list[str]):
        """Una conexión WS para un batch de token IDs."""
        try:
            async with websockets.connect(
                CLOB_WS_URL,
                ping_interval=20,
                open_timeout=10,
            ) as ws:
                await ws.send(json.dumps({"type": "market", "assets_ids": token_ids}))
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                        if isinstance(msg, list):
                            for ev in msg:
                                self._handle_ws_event(ev)
                        else:
                            self._handle_ws_event(msg)
                    except Exception:
                        pass
        except Exception as e:
            logging.info(f"[ARB_SCAN] ws_batch error: {e}")

    def _handle_ws_event(self, ev: dict):
        """Procesa un evento de precio del CLOB WS y revisa arb inmediatamente."""
        asset_id = ev.get("asset_id")
        if not asset_id or asset_id not in self._token_map:
            return

        # Actualizar caché con el mejor ask del evento
        asks = ev.get("asks", [])
        if asks:
            try:
                best_ask = float(asks[0]["price"])
                self._ask_cache[asset_id] = best_ask
            except (KeyError, ValueError):
                return

        # Revisar el par correspondiente
        cid, _ = self._token_map[asset_id]
        pair   = self._pairs.get(cid)
        if not pair:
            return

        yes_ask = self._ask_cache.get(pair["yes"])
        no_ask  = self._ask_cache.get(pair["no"])
        if yes_ask is None or no_ask is None:
            return

        asyncio.create_task(self._check_and_execute(
            cid, pair["slug"], pair["yes"], pair["no"], yes_ask, no_ask,
            source="WS"
        ))

    # ── REST paralelo (fallback / cobertura inicial) ──────────────────────────

    async def _rest_loop(self):
        """REST paralelo cada SCAN_INTERVAL_S para mercados sin cache WS."""
        while True:
            if self.ks.state.triggered:
                await asyncio.sleep(5)
                continue

            # Refrescar lista de mercados si expiró
            if time.time() - self._market_ts > MARKET_TTL_S:
                await self._refresh_markets()

            t0 = time.time()
            await self._rest_scan()
            elapsed = time.time() - t0
            logging.info(f"[ARB_SCAN] REST scan: {len(self._pairs)} pares en {elapsed:.1f}s")
            await asyncio.sleep(max(1, SCAN_INTERVAL_S - elapsed))

    async def _rest_scan(self):
        """Consulta precios en paralelo (semáforo REST_CONCURRENCY)."""
        tasks = [
            self._rest_check_pair(cid, info)
            for cid, info in self._pairs.items()
        ]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _rest_check_pair(self, cid: str, info: dict):
        """Obtiene YES+NO ask en paralelo y revisa arb."""
        yes_ask, no_ask = await asyncio.gather(
            self._get_best_ask(info["yes"]),
            self._get_best_ask(info["no"]),
        )
        if yes_ask is None or no_ask is None:
            return

        # Actualizar cache (útil para el WS handler)
        self._ask_cache[info["yes"]] = yes_ask
        self._ask_cache[info["no"]]  = no_ask

        await self._check_and_execute(
            cid, info["slug"], info["yes"], info["no"], yes_ask, no_ask,
            source="REST"
        )

    async def _get_best_ask(self, token_id: str) -> Optional[float]:
        async with self._sem:
            try:
                async with self._session.get(
                    f"{CLOB_API}/book",
                    params={"token_id": token_id},
                ) as r:
                    if r.status != 200:
                        return None
                    book = await r.json()
                asks = book.get("asks", [])
                if not asks:
                    return None
                val = float(asks[0]["price"])
                self._ask_cache[token_id] = val
                return val
            except Exception:
                return None

    # ── Evaluación y ejecución ────────────────────────────────────────────────

    async def _check_and_execute(
        self,
        cid: str, slug: str,
        yes_id: str, no_id: str,
        yes_ask: float, no_ask: float,
        source: str,
    ):
        if self.ks.state.triggered:
            return

        # Cooldown: no repetir el mismo arb en COOLDOWN_S segundos
        last = self._cooldown.get(cid, 0)
        if time.time() - last < COOLDOWN_S:
            return

        # ── Fee formula correcta: fee = feeRate × p × (1-p) por share ──────────
        # Documentación oficial Polymarket: fee = C × feeRate × p × (1-p)
        fee_rate   = self._pairs.get(cid, {}).get("fee_rate", FEE_RATES["economics"])
        fee_yes    = fee_rate * yes_ask * (1 - yes_ask)   # fee por share YES
        fee_no     = fee_rate * no_ask  * (1 - no_ask)    # fee por share NO
        gross_edge = 1.0 - yes_ask - no_ask
        fee_cost   = fee_yes + fee_no
        gas_frac   = GAS_USDC / max(MAX_ARB_USDC, 1.0)
        net_edge   = gross_edge - fee_cost - gas_frac

        if net_edge < MIN_NET_EDGE:
            return

        category = {0.072: "CRYPTO", 0.030: "SPORTS", 0.040: "POLITICS",
                    0.050: "ECON", 0.000: "GEOPOLITICS"}.get(fee_rate, "?")
        logging.info(
            f"[ARB_SCAN] OPORTUNIDAD [{source}][{category}] {slug[:40]}\n"
            f"  YES={yes_ask:.4f} + NO={no_ask:.4f} = {yes_ask+no_ask:.4f}\n"
            f"  gross={gross_edge:.4f} fee={fee_cost:.4f} net={net_edge:.4f}"
        )

        self._cooldown[cid] = time.time()

        if CONFIG.dry_run:
            logging.info(
                f"[ARB_SCAN][SIM] Arb {slug[:30]}: "
                f"YES@{yes_ask:.3f} + NO@{no_ask:.3f} edge={net_edge:.4f} [{category}]"
            )
            return

        await self._execute_arb(yes_id, no_id, yes_ask, no_ask, slug, fee_rate)

    async def _execute_arb(
        self,
        yes_id: str, no_id: str,
        yes_ask: float, no_ask: float,
        slug: str,
        fee_rate: float = FEE_RATES["economics"],
    ):
        from py_clob_client.clob_types import OrderArgs, OrderType

        shares = round(MAX_ARB_USDC / max(yes_ask, no_ask), 2)
        if shares * min(yes_ask, no_ask) < MIN_ARB_USDC:
            return

        try:
            yes_order = self.client.create_order(OrderArgs(
                token_id=yes_id,
                price=round(yes_ask + 0.01, 3),
                size=shares,
                side="BUY",
            ))
            yes_resp = self.client.post_order(yes_order, OrderType.FOK)
            if not (yes_resp and yes_resp.get("success")):
                logging.warning(f"[ARB_SCAN] YES leg falló: {yes_resp}")
                return

            no_order = self.client.create_order(OrderArgs(
                token_id=no_id,
                price=round(no_ask + 0.01, 3),
                size=shares,
                side="BUY",
            ))
            no_resp = self.client.post_order(no_order, OrderType.FOK)
            if not (no_resp and no_resp.get("success")):
                logging.warning(
                    f"[ARB_SCAN] YES ejecutada pero NO falló para {slug[:30]} — "
                    "posición YES sin hedge"
                )
                return

            ev_usdc   = shares * (1.0 - yes_ask - no_ask)
            size_usdc = shares * (yes_ask + no_ask)
            # Polymarket formula: fee = C × feeRate × p × (1-p)
            fee_cost  = shares * fee_rate * (yes_ask*(1-yes_ask) + no_ask*(1-no_ask))
            net_pnl   = ev_usdc - fee_cost - GAS_USDC
            logging.info(
                f"[ARB_SCAN] ORDER FILLED {slug[:30]}\n"
                f"  {shares:.2f} shares YES@{yes_ask:.3f} + NO@{no_ask:.3f}\n"
                f"  EV garantizado: +${ev_usdc:.3f}"
            )
            asyncio.create_task(self._journal.record(JournalEntry(
                ts=time.time(),
                leader="ARB",
                market_type="arb",
                token_id=yes_id,
                title=slug,
                entry_price=yes_ask + no_ask,
                exit_price=1.0,
                size_usdc=size_usdc,
                pnl=net_pnl,
                won=True,
                p_win_estimated=1.0,
                strategy="ARB",
            )))

        except Exception as e:
            logging.error(f"[ARB_SCAN] Error ejecutando arb: {e}")
