"""
BracketSniper — Detecta wallets que compran 3+ tokens distintos del mismo mercado
en <60s ("bracket bots") y registra el token 'overweight' (el que recibió más USDC).

PAPER MODE — Solo observación. Cero trades reales hasta tener muestra significativa.

Mercados objetivo (paper research):
  - POLÍTICA: elecciones multi-candidato (5-32 outcomes) — mejor caso de uso
    Ej: "Who wins Iowa?" con Biden/Trump/DeSantis/Haley = 4 tokens por conditionId
  - DEPORTES: torneos (copa del mundo, NBA playoffs) con 4-32 equipos por grupo
    Ej: "Who wins the 2026 World Cup?" = 32 tokens, bracket bot compra 5 favoritos
  - CLIMA/WEATHER: "What will the high temp be?" con rangos de temperatura

Por qué MIN_OUTCOMES era 5 y nunca disparó:
  - Polymarket es ~90% binary (YES/NO = 2 tokens por conditionId)
  - Solo mercados de elecciones/torneos tienen ≥3 tokens
  - Reducido a 3 para capturar datos reales y validar el patrón

Fase 2 (real): cuando tengamos ≥50 bursts documentados con WR paper > 65%.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

import aiohttp
import websockets

from core.config import CONFIG
from core.event_bus import bus
from engine.modules.risk_manager import KillSwitch
from engine.modules.trade_journal import TradeJournal, JournalEntry, classify_market

# ── Constantes ────────────────────────────────────────────────────────────────
BURST_WINDOW_S       = 60.0
MIN_OUTCOMES         = 3       # reducido 5→3: la mayoría de mercados multi-outcome tienen 3-6 tokens
MIN_BURST_USDC       = 50.0    # reducido 100→50: capturar bracket bots de menor tamaño también
MIN_PRICE            = 0.10    # ampliado: torneos — outsiders a 0.10 también son interesantes
MAX_PRICE            = 0.78
OVERWEIGHT_MIN_RATIO = 0.20    # el token favorito debe tener ≥20% del USDC del burst

# Paper budget (nunca se usa en PAPER_MODE, solo referencial)
BRACKET_TOTAL_BUDGET = float(os.environ.get("BRACKET_TOTAL_BUDGET", "0.0"))   # $0 — paper
BRACKET_MAX_TRADE    = float(os.environ.get("BRACKET_MAX_TRADE", "1.00"))
BACKTEST_MODE        = True   # SIEMPRE paper hasta ≥50 bursts documentados con WR>65%

# Mercados objetivo para paper research (por market_type de classify_market)
PAPER_TARGET_TYPES   = {"politics", "sports"}   # clima también OK pero menos señales
# Mínimo de tokens en el conditionId para considerar multi-outcome real
MIN_MARKET_OUTCOMES  = 3   # politics: 3-8 candidatos | sports: 4-32 equipos

COOLDOWN_S           = 300
MARKET_REFRESH_S     = 3600   # cada hora — solo paper, no necesitamos datos tan frescos
CLEANUP_INTERVAL_S   = 600
EVENT_TTL_S          = 180

# Synthetic scanner — genera logs de simulación analizando libros de órdenes
# de mercados multi-outcome sin depender de eventos on-chain en tiempo real.
SYNTHETIC_SCAN_S     = 600    # cada 10 min en BACKTEST_MODE

# Gamma API
_GAMMA_MARKETS_URL = "https://gamma-api.polymarket.com/markets?closed=false&limit=500"
# CLOB para precio actual
_CLOB_API          = "https://clob.polymarket.com"
# CTF Exchange en Polygon — valor real de whale_detector.py
_CTF_EXCHANGE      = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
# OrderFilled signature — valor real de whale_detector.py
_ORDER_FILLED      = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"
_USDC_ASSET_ID     = 0

_PUBLICNODE_WSS    = "wss://polygon-bor-rpc.publicnode.com"

# Log de backtest
_BACKTEST_LOG = Path(__file__).parent.parent.parent / "logs" / "bracket_sniper_backtest.jsonl"


def _derive_wss() -> str:
    """Derive WSS from RPC URL — supports Alchemy + Ankr Premium."""
    from core.config import derive_polygon_wss
    return derive_polygon_wss()


# ── Dataclasses ───────────────────────────────────────────────────────────────

@dataclass
class BracketEvent:
    token_id:  str
    usdc_paid: float
    price:     float
    ts:        float
    tx_hash:   str = ""


@dataclass
class BracketPattern:
    wallet:           str
    tokens:           list
    usdc_per_token:   dict
    burst_window_s:   float
    detected_at:      float
    overweight_token: str
    overweight_usdc:  float
    overweight_price: float
    overweight_ratio: float
    total_usdc:       float
    condition_id:     str = ""
    game:             str = ""


# ── Clase principal ───────────────────────────────────────────────────────────

class BracketSniper:
    """
    Detecta bracket bots en Polymarket y registra el token 'overweight'.
    Fase 1: BACKTEST_MODE=True — solo logging, cero trades reales.
    """

    def __init__(self, client, kill_switch: KillSwitch, log_hub=None):
        self.client = client
        self.ks     = kill_switch

        self._budget_spent  = 0.0
        self._budget_total  = BRACKET_TOTAL_BUDGET
        self._wallet_events: dict[str, deque] = defaultdict(lambda: deque(maxlen=50))
        self._token_to_cid:  dict[str, str]   = {}
        self._cid_to_tokens: dict[str, set]   = {}
        self._cid_to_title:  dict[str, str]   = {}
        self._market_ts      = 0.0
        self._cooldown:      dict[str, float] = {}
        self._seen_hashes:   set[str]         = set()
        self._journal        = TradeJournal()
        self._log_hub        = log_hub

        self._alch_wss          = _derive_wss()
        self._use_alchemy       = bool(self._alch_wss)
        self._alchemy_retry_at: float = 0.0

        _BACKTEST_LOG.parent.mkdir(parents=True, exist_ok=True)

        mode = "BACKTEST" if BACKTEST_MODE else "LIVE"
        logging.info(
            f"[BRACKET] Iniciado — modo {mode} | Budget=${self._budget_total:.2f} | "
            f"MinOutcomes={MIN_OUTCOMES} | BurstWindow={BURST_WINDOW_S}s"
        )

    # ── Entry point ───────────────────────────────────────────────────────────

    async def run(self):
        tasks = [
            self._refresh_markets_loop(),
            self._cleanup_loop(),
        ]

        # If SharedLogHub provided, skip own WSS — hub feeds _handle_log
        if self._log_hub is not None:
            self._log_hub.register(self._handle_log)
            logging.info("[BRACKET] Usando SharedLogHub (sin WSS propio)")
        else:
            tasks.append(self._subscribe_loop())

        # Synthetic scanner: en BACKTEST_MODE genera logs de simulación analizando
        # libros de órdenes de mercados multi-outcome sin necesitar eventos on-chain.
        if BACKTEST_MODE:
            tasks.append(self._synthetic_scan_loop())
            logging.info(
                f"[BRACKET] Synthetic scanner ACTIVADO — análisis de orderbooks "
                f"cada {SYNTHETIC_SCAN_S}s para generar datos de simulación"
            )

        await asyncio.gather(*tasks)

    # ── Mercados ──────────────────────────────────────────────────────────────

    async def _refresh_markets_loop(self):
        await self._refresh_markets()
        while True:
            await asyncio.sleep(MARKET_REFRESH_S)
            await self._refresh_markets()

    async def _refresh_markets(self):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    _GAMMA_MARKETS_URL,
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as r:
                    if r.status != 200:
                        logging.warning(f"[BRACKET] Gamma API status={r.status}")
                        return
                    markets = await r.json()
        except Exception as e:
            logging.warning(f"[BRACKET] _refresh_markets error: {e}")
            return

        new_token_to_cid: dict[str, str]  = {}
        new_cid_to_tokens: dict[str, set] = {}
        new_cid_to_title: dict[str, str]  = {}

        multi_outcome_count = 0
        for m in markets:
            cid    = m.get("conditionId", "")
            tokens = m.get("clobTokenIds", [])
            if isinstance(tokens, str):
                try:
                    tokens = json.loads(tokens)
                except Exception:
                    tokens = []
            if not isinstance(tokens, list) or len(tokens) < MIN_MARKET_OUTCOMES or not cid:
                continue  # skip binary (YES/NO) markets — bracket bots need 3+ outcomes

            title  = m.get("question", m.get("slug", cid[:12]))
            mtype  = classify_market(title)

            # Paper research: solo política y deportes multi-outcome
            # (elecciones con 3+ candidatos, torneos con 4+ equipos)
            if mtype not in PAPER_TARGET_TYPES:
                continue

            for token in tokens:
                new_token_to_cid[token] = cid
            new_cid_to_tokens[cid]  = set(tokens)
            new_cid_to_title[cid]   = title
            multi_outcome_count += 1

        self._token_to_cid  = new_token_to_cid
        self._cid_to_tokens = new_cid_to_tokens
        self._cid_to_title  = new_cid_to_title
        self._market_ts     = time.time()
        logging.info(
            f"[BRACKET] Markets cargados [PAPER politics+sports]: "
            f"{multi_outcome_count} multi-outcome ({MIN_MARKET_OUTCOMES}+ tokens), "
            f"{len(new_token_to_cid)} tokens indexados"
        )

    # ── WebSocket ─────────────────────────────────────────────────────────────

    async def _subscribe_loop(self):
        backoff = 1.0
        while True:
            if not self._use_alchemy and self._alch_wss and time.time() >= self._alchemy_retry_at:
                logging.info("[BRACKET] Reintentando Alchemy WSS...")
                self._use_alchemy = True

            wss_url = self._alch_wss if self._use_alchemy else _PUBLICNODE_WSS
            try:
                await self._subscribe(wss_url)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if "429" in err_str and self._use_alchemy:
                    logging.warning("[BRACKET] Alchemy 429 → PublicNode fallback (reintento en 5 min)")
                    self._use_alchemy      = False
                    self._alchemy_retry_at = time.time() + 300
                    backoff = 1.0
                else:
                    rpc = "Alchemy" if self._use_alchemy else "PublicNode"
                    logging.warning(f"[BRACKET] Reconectando en {min(backoff, 30):.0f}s [{rpc}] — {e}")
                await asyncio.sleep(min(backoff, 30))
                backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str):
        async with websockets.connect(wss_url, ping_interval=20, ping_timeout=10) as ws:
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id":      1,
                "method":  "eth_subscribe",
                "params":  ["logs", {
                    "address": _CTF_EXCHANGE,
                    "topics":  [_ORDER_FILLED],
                }],
            }))
            raw  = await asyncio.wait_for(ws.recv(), timeout=5)
            resp = json.loads(raw)
            sub_id = resp.get("result", "?")
            logging.info(f"[BRACKET] Suscrito a OrderFilled (sub={sub_id[:8] if len(sub_id) >= 8 else sub_id}...)")

            async for raw_msg in ws:
                try:
                    msg = json.loads(raw_msg)
                    if msg.get("method") != "eth_subscription":
                        continue
                    if msg["params"].get("subscription") != sub_id:
                        continue
                    log = msg["params"]["result"]
                    asyncio.create_task(self._handle_log(log))
                except Exception as e:
                    logging.debug(f"[BRACKET] Parse error: {e}")

    # ── Decodificación de log ─────────────────────────────────────────────────

    async def _handle_log(self, log: dict):
        tx_hash = log.get("transactionHash", "")
        if tx_hash in self._seen_hashes:
            return
        self._seen_hashes.add(tx_hash)
        if len(self._seen_hashes) > 20_000:
            self._seen_hashes.clear()

        data   = log.get("data", "0x")
        topics = log.get("topics", [])
        if len(topics) < 1:
            return

        try:
            raw = bytes.fromhex(data.lstrip("0x"))
            if len(raw) < 128:
                return

            maker_asset_id = int.from_bytes(raw[0:32],   "big")
            taker_asset_id = int.from_bytes(raw[32:64],  "big")
            maker_amount   = int.from_bytes(raw[64:96],  "big")
            taker_amount   = int.from_bytes(raw[96:128], "big")

            # BUY: maker pagó USDC (asset_id == 0), recibió CTF shares
            if not (maker_asset_id == _USDC_ASSET_ID and taker_asset_id != _USDC_ASSET_ID):
                return
            if taker_amount == 0:
                return

            price     = maker_amount / taker_amount   # USDC per share (raw units)
            usdc_paid = maker_amount / 1e6            # USDC reales (6 decimales)
            token_id  = str(taker_asset_id)

        except Exception:
            return

        if usdc_paid <= 0 or price <= 0:
            return

        # Extraer maker address de topics[1] (últimos 40 chars = 20 bytes)
        if len(topics) < 2:
            return
        maker_raw = topics[1]
        maker_address = "0x" + maker_raw[-40:].lower()

        event = BracketEvent(
            token_id  = token_id,
            usdc_paid = usdc_paid,
            price     = price,
            ts        = time.time(),
            tx_hash   = tx_hash,
        )
        self._wallet_events[maker_address].append(event)
        await self._try_detect(maker_address)

    # ── Detección de patrón ───────────────────────────────────────────────────

    async def _try_detect(self, wallet: str):
        # Si los mercados aún no cargaron, esperar
        if not self._token_to_cid:
            return

        now      = time.time()
        recientes = [e for e in self._wallet_events[wallet] if now - e.ts <= BURST_WINDOW_S]

        tokens_en_burst = {e.token_id for e in recientes}
        if len(tokens_en_burst) < MIN_OUTCOMES:
            return

        total_usdc = sum(e.usdc_paid for e in recientes)
        if total_usdc < MIN_BURST_USDC:
            return

        # Todos los tokens deben pertenecer al mismo conditionId
        cids = {self._token_to_cid.get(t) for t in tokens_en_burst}
        cids.discard(None)
        if len(cids) != 1:
            return
        cid = cids.pop()

        # Calcular USDC por token y hallar overweight
        usdc_por_token: dict[str, float] = defaultdict(float)
        for e in recientes:
            usdc_por_token[e.token_id] += e.usdc_paid

        overweight_token = max(usdc_por_token, key=usdc_por_token.__getitem__)
        overweight_usdc  = usdc_por_token[overweight_token]
        uniform          = total_usdc / len(usdc_por_token)
        ratio            = (overweight_usdc - uniform) / uniform if uniform > 0 else 0.0

        if ratio < OVERWEIGHT_MIN_RATIO:
            return

        # Precio del overweight (último evento para ese token)
        overweight_price: Optional[float] = None
        for e in reversed(recientes):
            if e.token_id == overweight_token:
                overweight_price = e.price
                break
        if overweight_price is None:
            return

        # Clasificar tipo de mercado
        title = self._cid_to_title.get(cid, cid[:12])
        game  = classify_market(title)

        pattern = BracketPattern(
            wallet           = wallet,
            tokens           = list(usdc_por_token.keys()),
            usdc_per_token   = dict(usdc_por_token),
            burst_window_s   = BURST_WINDOW_S,
            detected_at      = now,
            overweight_token = overweight_token,
            overweight_usdc  = overweight_usdc,
            overweight_price = overweight_price,
            overweight_ratio = ratio,
            total_usdc       = total_usdc,
            condition_id     = cid,
            game             = game,
        )
        await self._process_pattern(pattern)

    # ── Proceso del patrón ────────────────────────────────────────────────────

    async def _process_pattern(self, pattern: BracketPattern):
        token_id = pattern.overweight_token
        now      = time.time()

        # Cooldown por token
        last_cooldown = self._cooldown.get(token_id, 0.0)
        if now - last_cooldown < COOLDOWN_S:
            logging.debug(f"[BRACKET] {token_id[:12]}... en cooldown — skip")
            return

        # Obtener precio actual del CLOB
        ask_now = await self._get_current_ask(token_id)

        # Evaluar condiciones de entrada
        would_buy  = False
        skip_reason = ""

        if ask_now is None:
            skip_reason = "no_ask"
        elif not (MIN_PRICE <= ask_now <= MAX_PRICE):
            skip_reason = f"price_out_of_range ask={ask_now:.3f}"
        elif abs(ask_now - pattern.overweight_price) > 0.05:
            skip_reason = (
                f"slippage_exceeded ask={ask_now:.3f} "
                f"detected={pattern.overweight_price:.3f}"
            )
        elif self.ks.state.triggered:
            skip_reason = "kill_switch"
        elif self._budget_spent + BRACKET_MAX_TRADE > self._budget_total:
            skip_reason = "budget_exhausted"
        else:
            would_buy = True

        logging.info(
            f"[BRACKET] BURST_DETECTED wallet={pattern.wallet[:10]}... "
            f"tokens={len(pattern.tokens)} total=${pattern.total_usdc:.0f} "
            f"overweight={token_id[:12]}... ratio={pattern.overweight_ratio:.2f} "
            f"price={pattern.overweight_price:.3f} cid={pattern.condition_id[:10]}... "
            f"{{'would_buy': {would_buy}, 'skip_reason': '{skip_reason}'}}"
        )

        self._log_backtest_entry(pattern, ask_now, would_buy, skip_reason)

        if BACKTEST_MODE:
            # Fase 1: solo logging
            # Log potential losing-side cut opportunities (for analysis)
            if ask_now is not None and ask_now < 0.20:
                logging.info(
                    f"[BRACKET_CUT] LOSER detected: {token_id[:12]}... "
                    f"price={ask_now:.3f} < 0.20 — "
                    f"EV(hold)={ask_now*0.04:.4f} vs EV(sell)={ask_now*0.98:.4f} "
                    f"sell is {(ask_now*0.98)/(ask_now*0.04 + 1e-9):.1f}x better"
                )
            return

        # Fase 2+ (activo cuando BRACKET_BACKTEST_MODE=false)
        if would_buy and ask_now is not None:
            await self._execute(token_id, ask_now, BRACKET_MAX_TRADE)

    # ── Synthetic scanner (BACKTEST_MODE) ────────────────────────────────────

    async def _synthetic_scan_loop(self):
        """
        Genera logs de simulación analizando la distribución de bid-depth
        en mercados multi-outcome sin requerir eventos on-chain en tiempo real.

        Cada SYNTHETIC_SCAN_S segundos examina los libros de órdenes de todos
        los mercados multi-outcome cargados. Si un token tiene ≥20% más bid-depth
        que la distribución uniforme, simula un BracketPattern y llama a
        _process_pattern() para generar el log de backtest.

        Propósito: poblar bracket_sniper_backtest.jsonl durante la fase paper
        para validar qué umbral de imbalance predice correctamente al ganador.
        """
        # Esperar a que los mercados se carguen antes del primer scan
        await asyncio.sleep(30)
        while True:
            if BACKTEST_MODE:
                try:
                    await self._synthetic_scan()
                except Exception as e:
                    logging.debug(f"[BRACKET] synthetic scan error: {e}")
            await asyncio.sleep(SYNTHETIC_SCAN_S)

    async def _synthetic_scan(self):
        """
        Analiza bid-depth de cada mercado multi-outcome buscando tokens overweight.
        Usa solo datos públicos del CLOB (sin eventos on-chain).
        """
        if not self._cid_to_tokens:
            logging.debug("[BRACKET] Synthetic scan — sin mercados cargados, skip")
            return

        now = time.time()
        markets_scanned = 0
        patterns_found  = 0

        for cid, tokens in list(self._cid_to_tokens.items()):
            token_list = list(tokens)
            if len(token_list) < MIN_MARKET_OUTCOMES:
                continue

            title = self._cid_to_title.get(cid, cid[:12])
            markets_scanned += 1

            # Obtener libro de órdenes para cada token
            token_depth: dict[str, float] = {}
            token_ask:   dict[str, float] = {}

            for token in token_list:
                book = await self._get_book(token)
                if not book:
                    continue

                asks = book.get("asks", [])
                bids = book.get("bids", [])

                if not asks:
                    continue
                best_ask = float(asks[0]["price"])
                if not (MIN_PRICE <= best_ask <= MAX_PRICE):
                    continue

                # Bid depth = suma de (price × size) en los 5 mejores niveles de bid
                depth = sum(
                    float(b.get("price", 0)) * float(b.get("size", 0))
                    for b in bids[:5]
                )
                token_depth[token] = depth
                token_ask[token]   = best_ask

            if len(token_depth) < MIN_OUTCOMES:
                continue

            total_depth = sum(token_depth.values())
            if total_depth < MIN_BURST_USDC:
                # Mercado con poca liquidez — ignorar
                continue

            overweight_token = max(token_depth, key=token_depth.__getitem__)
            overweight_depth  = token_depth[overweight_token]
            uniform           = total_depth / len(token_depth)
            ratio             = (overweight_depth - uniform) / (uniform or 1e-9)

            if ratio < OVERWEIGHT_MIN_RATIO:
                continue

            overweight_ask = token_ask.get(overweight_token, 0.0)
            if overweight_ask == 0:
                continue

            # Crear patrón sintético (fuente: orderbook, no on-chain)
            pattern = BracketPattern(
                wallet           = "SYNTHETIC_ORDERBOOK",
                tokens           = list(token_depth.keys()),
                usdc_per_token   = {t: round(d, 2) for t, d in token_depth.items()},
                burst_window_s   = SYNTHETIC_SCAN_S,
                detected_at      = now,
                overweight_token = overweight_token,
                overweight_usdc  = overweight_depth,
                overweight_price = overweight_ask,
                overweight_ratio = ratio,
                total_usdc       = total_depth,
                condition_id     = cid,
                game             = classify_market(title),
            )
            await self._process_pattern(pattern)
            patterns_found += 1

        logging.info(
            f"[BRACKET] Synthetic scan completo: {markets_scanned} mercados analizados, "
            f"{patterns_found} imbalances detectados"
        )

    async def _get_book(self, token_id: str) -> Optional[dict]:
        """Obtiene libro de órdenes completo del CLOB para un token."""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{_CLOB_API}/book",
                    params={"token_id": token_id},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as r:
                    if r.status != 200:
                        return None
                    return await r.json()
        except Exception as e:
            logging.debug(f"[BRACKET] _get_book error token={token_id[:12]}...: {e}")
            return None

    # ── CLOB ask ─────────────────────────────────────────────────────────────

    async def _get_current_ask(self, token_id: str) -> Optional[float]:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{_CLOB_API}/book",
                    params={"token_id": token_id},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as r:
                    if r.status != 200:
                        return None
                    book = await r.json()
            asks = book.get("asks", [])
            if not asks:
                return None
            return float(asks[0]["price"])
        except Exception as e:
            logging.debug(f"[BRACKET] _get_current_ask error token={token_id[:12]}...: {e}")
            return None

    # ── Ejecución (Fase 2+, no activa en Fase 1) ──────────────────────────────

    async def _execute(self, token_id: str, ask_now: float, size_usdc: float):
        from py_clob_client.clob_types import OrderArgs, OrderType
        now = time.time()
        try:
            shares = size_usdc / ask_now
            order  = self.client.create_order(OrderArgs(
                token_id = token_id,
                price    = round(ask_now + 0.01, 3),
                size     = round(shares, 2),
                side     = "BUY",
            ))
            resp = self.client.post_order(order, OrderType.FOK)
            if resp and resp.get("success"):
                self._cooldown[token_id] = now
                self._budget_spent += size_usdc
                logging.info(
                    f"[BRACKET] ORDER FILLED ${size_usdc:.2f} @ {ask_now:.3f} "
                    f"token={token_id[:12]}..."
                )
            else:
                logging.debug(f"[BRACKET] FOK no ejecutado: {resp}")
        except Exception as e:
            logging.warning(f"[BRACKET] Error ejecutando orden: {e}")

    # ── Backtest log ──────────────────────────────────────────────────────────

    def _log_backtest_entry(
        self,
        pattern: BracketPattern,
        ask_now: Optional[float],
        would_buy: bool,
        skip_reason: str = "",
    ):
        title     = self._cid_to_title.get(pattern.condition_id, pattern.game)
        mtype     = classify_market(title)
        n_outcomes = len(self._cid_to_tokens.get(pattern.condition_id, set()))
        entry = {
            **asdict(pattern),
            "ask_now":     ask_now,
            "would_buy":   would_buy,
            "skip_reason": skip_reason,
            "log_ts":      time.time(),
            "mode":        "PAPER",
            "market_type": mtype,
            "n_outcomes":  n_outcomes,   # cuántos tokens tiene el mercado (3=elección, 32=mundial)
            "title":       title[:60],
        }
        try:
            with _BACKTEST_LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            logging.warning(f"[BRACKET] No se pudo escribir backtest log: {e}")

    # ── Limpieza periódica ────────────────────────────────────────────────────

    async def _cleanup_loop(self):
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL_S)
            now = time.time()
            purged_wallets = 0
            for wallet in list(self._wallet_events.keys()):
                dq = self._wallet_events[wallet]
                # Eliminar eventos viejos
                fresh = deque(
                    (e for e in dq if now - e.ts <= EVENT_TTL_S),
                    maxlen=50,
                )
                if fresh:
                    self._wallet_events[wallet] = fresh
                else:
                    del self._wallet_events[wallet]
                    purged_wallets += 1

            # Rotar seen_hashes si es muy grande
            if len(self._seen_hashes) > 20_000:
                self._seen_hashes.clear()

            logging.debug(
                f"[BRACKET] Cleanup: wallets purgadas={purged_wallets} "
                f"wallets_activas={len(self._wallet_events)} "
                f"hashes={len(self._seen_hashes)}"
            )
