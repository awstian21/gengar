"""
WhaleDetector — Detecta compras grandes ($50+) en el CTF Exchange y las replica.

Edge: large takers (>$50 USDC) comprando a >$0.55 tienen WR ~98.9% (backtest).
No seguimos wallets predefinidas — seguimos el tamaño.

Alchemy WSS = máxima velocidad (~1s). PublicNode = fallback automático si Alchemy 429.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from datetime import datetime, timezone
from typing import Optional

import aiohttp
import websockets

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from engine.modules.tg_commands import TG_STATE
from engine.modules.trade_journal import TradeJournal, JournalEntry

_CTF_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
_ORDER_FILLED = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"
_USDC_ASSET_ID = 0

# ── Parámetros del detector ───────────────────────────────────────────────────
MIN_WHALE_USDC  = 15.0    # OPT-03: backtest WR=89.2% EV=$1.001 N=20567 (+20% signals)
MIN_PRICE       = 0.50    # widened range — $0.50 still has edge per backtest
MAX_PRICE       = 0.90    # near-certain cutoff
MAX_COPY_USDC   = 5.00    # max stake for mega whales
COOLDOWN_S      = 120     # segundos de cooldown por token después de copiar
GAMMA_API       = "https://gamma-api.polymarket.com"
CLOB_API        = "https://clob.polymarket.com"

# ── Fallback REST polling ─────────────────────────────────────────────────────
FALLBACK_POLL_INTERVAL_S    = 120   # cada 2 min si WSS silente
FALLBACK_SILENCE_THRESHOLD_S = 300  # activar REST si sin eventos en 5 min

# ── Hot token window ──────────────────────────────────────────────────────────
HOT_TOKEN_WINDOW_S  = 300   # 5 min
HOT_TOKEN_THRESHOLD = 2     # 2+ detecciones = hot
HOT_TOKEN_BOOST     = 2.00  # stake adicional para hot tokens

_PUBLICNODE_WSS = "wss://polygon-bor-rpc.publicnode.com"

def _derive_wss() -> str:
    """Derive WSS from RPC URL — supports Alchemy + Ankr Premium."""
    from core.config import derive_polygon_wss
    return derive_polygon_wss()


def price_impact_estimate(
    whale_usdc: float,
    current_ask: float,
    daily_volume_usdc: float = 50_000.0,
) -> float:
    """
    Sato-Kanazawa (2025, arXiv:2502.17906) square-root market impact law.

    Institutional investors fragment large orders (metaorders) to minimise
    market impact. Even fragmented, the aggregate price drift follows:

        ΔP ≈ λ × sign(order) × √(Q / V_daily)

    where:
        Q          = order size in USDC (whale's total buy)
        V_daily    = daily volume of the token in USDC
        λ          = market-impact coefficient ≈ 0.1 (calibrated from LOB data)
        sign(order)= +1 for buys (we only copy whale BUYS)

    The square-root form (Lillo-Mike-Farmer model) arises because institutional
    order flow is persistent and auto-correlated: each child order imbalances the
    book, and the next child must pay a slightly higher price. The aggregate drift
    is sub-linear in Q (square-root, not linear).

    Practical implication for GENGAR: by the time our WSS fires and we reach the
    CLOB, the whale has already sent the first child orders. We must estimate how
    much the ask has moved BEFORE our fill executes.

    Key insight from Sato-Kanazawa: returns below Q ≈ $50 have diminishing returns
    on impact prediction — noise dominates signal below that threshold. This
    justifies MIN_WHALE_USDC ≈ $50 as the minimum actionable whale size.

    Args:
        whale_usdc:        Total order size detected for this whale (USDC).
        current_ask:       Ask price at time of detection (e.g. 0.72).
        daily_volume_usdc: Estimated daily traded volume for this token (USDC).
                           Default 50,000 USDC is a conservative estimate for
                           mid-cap Polymarket crypto resolution markets.

    Returns:
        delta_p: Estimated upward price drift from whale impact (float ≥ 0).
                 Add to current_ask to get the expected fill price.

    Example:
        whale_usdc=500, current_ask=0.70, daily_volume=50000
        → ΔP = 0.1 × √(500/50000) = 0.1 × √(0.01) = 0.1 × 0.1 = 0.010
        → Expected fill price = 0.70 + 0.010 = 0.710

        whale_usdc=2000, current_ask=0.70
        → ΔP = 0.1 × √(2000/50000) = 0.1 × 0.2 = 0.020
        → Expected fill price = 0.720 — already close to MAX_PRICE=0.90?
          No, still fine. But at whale=$20000: ΔP=0.063 → fills at 0.763.
    """
    _LAMBDA = 0.1   # empirical LOB calibration (Sato-Kanazawa / Almgren-Chriss)
    if daily_volume_usdc <= 0:
        daily_volume_usdc = 50_000.0
    ratio = max(0.0, whale_usdc / daily_volume_usdc)
    delta_p = _LAMBDA * math.sqrt(ratio)
    # Cap at 0.20 absolute price units — above this the model is out-of-sample
    return min(delta_p, 0.20)


def _stake_for_whale(
    whale_usdc: float,
    current_price: float = 0.70,
    daily_volume_usdc: float = 50_000.0,
) -> float:
    """
    Impact-adjusted whale stake sizing (Sato-Kanazawa 2025).

    Replaces the naive tier-based sizing with a model that accounts for the
    post-impact fill price. A large whale moves the price upward before we can
    fill, reducing our effective headroom to MAX_PRICE.

    Algorithm:
        1. Estimate price impact ΔP from the square-root law.
        2. Compute post-impact fill price = current_price + ΔP.
        3. If post-impact price > MAX_PRICE → skip (no headroom left).
        4. Compute headroom fraction = (MAX_PRICE - post_price) / (MAX_PRICE - MIN_PRICE).
        5. Scale the tier-based stake by headroom fraction.

    This means a $500 whale at price=0.88 with MAX_PRICE=0.90 would get stake=0
    because the post-impact price would exceed our ceiling.

    Args:
        whale_usdc:        Whale order size in USDC.
        current_price:     Current ask price at detection time.
        daily_volume_usdc: Daily volume estimate for impact model.

    Returns:
        stake: USDC to stake on this copy trade. 0.0 = skip.
    """
    # 1. Compute impact and post-fill price
    impact = price_impact_estimate(whale_usdc, current_price, daily_volume_usdc)
    post_impact_price = current_price + impact

    # 2. Gate: skip if post-impact price exceeds ceiling
    if post_impact_price >= MAX_PRICE:
        return 0.0

    # 3. Headroom fraction — how much runway remains between fill price and ceiling
    price_range = MAX_PRICE - MIN_PRICE
    if price_range <= 0:
        return 0.0
    headroom = (MAX_PRICE - post_impact_price) / price_range
    headroom = max(0.0, min(1.0, headroom))

    # 4. Tier-based base stake (same tiers as before)
    if whale_usdc >= 500:
        base = 5.00   # mega whale
    elif whale_usdc >= 200:
        base = 3.00   # large whale
    elif whale_usdc >= 50:
        base = 2.50   # medium whale
    else:
        base = 1.50   # small whale ($15–$49)

    # 5. Scale by headroom (full stake when price is far from ceiling)
    #    Minimum 0.50 to keep above CLOB executable floor, else return 0
    scaled = round(base * headroom, 2)
    if scaled < 0.50:
        return 0.0
    return min(scaled, MAX_COPY_USDC)


class WhaleDetector:
    """
    Suscribe a TODOS los OrderFilled sin filtro por wallet.
    Cuando detecta una compra >= MIN_WHALE_USDC en rango [MIN_PRICE, MAX_PRICE],
    ejecuta una orden FOK de stake dinámico inmediatamente.
    """

    # Contador de clase para eventos del hub
    _events_received: int = 0

    def __init__(self, client, kill_switch: KillSwitch, log_hub=None):
        from py_clob_client.client import ClobClient
        self.client = client
        self.ks     = kill_switch
        self._budget_spent   = 0.0
        self._budget_total   = getattr(CONFIG, "whale_budget_usdc", MAX_COPY_USDC * 8)
        self._budget_day     = ""  # "YYYY-MM-DD" para reset diario
        self._cooldown: dict[str, float] = {}
        self._seen_hashes: set[str] = set()
        self._alch_wss       = _derive_wss()
        self._use_alchemy    = bool(self._alch_wss)
        self._alchemy_retry_at: float = 0.0
        self._journal        = TradeJournal()
        self._log_hub        = log_hub
        self._trades_executed: int = 0
        self._last_event_ts: float = time.time()  # para detectar silencio del hub
        self._hot_tokens: dict[str, list[float]] = {}  # token_id → timestamps

    # ─────────────────────────────────────────────────────────────────────────
    # Run
    # ─────────────────────────────────────────────────────────────────────────

    async def run(self):
        logging.info("[WHALE] Iniciado — detector de compras grandes")

        # If SharedLogHub provided, register and wait (hub feeds us logs)
        if self._log_hub is not None:
            self._log_hub.register(self._handle_log)
            logging.info("[WHALE] Usando SharedLogHub (sin WSS propio)")
            asyncio.create_task(self._status_loop())
            asyncio.create_task(self._fallback_loop())
            await asyncio.Event().wait()  # wait forever — hub calls _handle_log
            return

        backoff = 1.0
        while True:
            if not self._use_alchemy and self._alch_wss and time.time() >= self._alchemy_retry_at:
                logging.info("[WHALE] Reintentando premium WSS...")
                self._use_alchemy = True

            wss_url = self._alch_wss if self._use_alchemy else _PUBLICNODE_WSS
            try:
                await self._subscribe(wss_url)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if "429" in err_str and self._use_alchemy:
                    logging.warning("[WHALE] Premium 429 → PublicNode fallback (reintento en 5 min)")
                    self._use_alchemy   = False
                    self._alchemy_retry_at = time.time() + 300
                    backoff = 1.0
                else:
                    rpc = "Premium" if self._use_alchemy else "PublicNode"
                    logging.warning(f"[WHALE] Reconectando en {min(backoff,30):.0f}s [{rpc}] — {e}")
                await asyncio.sleep(min(backoff, 30))
                backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str):
        async with websockets.connect(wss_url, ping_interval=20, ping_timeout=10) as ws:
            # Suscripción sin filtro de wallet: escuchamos TODOS los OrderFilled
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id":      1,
                "method":  "eth_subscribe",
                "params":  ["logs", {
                    "address": _CTF_EXCHANGE,
                    "topics":  [_ORDER_FILLED],
                }],
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            resp = json.loads(raw)
            sub_id = resp.get("result", "?")
            logging.info(f"[WHALE] Suscrito a todos los OrderFilled (sub={sub_id[:8]}...)")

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
                    logging.info(f"[WHALE] Parse error: {e}")

    # ─────────────────────────────────────────────────────────────────────────
    # Background loops
    # ─────────────────────────────────────────────────────────────────────────

    async def _status_loop(self):
        """Log status every 10 minutes."""
        while True:
            await asyncio.sleep(600)
            logging.info(
                f"[WHALE] Status: events_received={WhaleDetector._events_received} "
                f"trades_executed={self._trades_executed} "
                f"budget_spent=${self._budget_spent:.2f}/{self._budget_total:.2f}"
            )

    async def _fallback_loop(self):
        """REST polling fallback if hub has been silent for FALLBACK_SILENCE_THRESHOLD_S."""
        while True:
            await asyncio.sleep(FALLBACK_POLL_INTERVAL_S)
            silence = time.time() - self._last_event_ts
            if silence >= FALLBACK_SILENCE_THRESHOLD_S:
                logging.info(
                    f"[WHALE] Hub silente {silence:.0f}s — activando REST fallback"
                )
                await self._rest_poll_recent_trades()

    # ─────────────────────────────────────────────────────────────────────────
    # REST fallback
    # ─────────────────────────────────────────────────────────────────────────

    async def _rest_poll_recent_trades(self):
        """Query CLOB trades REST endpoint for top-volume crypto markets."""
        try:
            async with aiohttp.ClientSession() as session:
                # Fetch top 10 crypto markets by volume from Gamma
                top_tokens: list[str] = []
                try:
                    async with session.get(
                        f"{GAMMA_API}/markets",
                        params={"tag": "crypto", "limit": 10, "order": "volume24hr", "ascending": "false"},
                        timeout=aiohttp.ClientTimeout(total=8),
                    ) as r:
                        if r.status == 200:
                            markets = await r.json()
                            for m in markets:
                                tokens = m.get("clobTokenIds") or []
                                if isinstance(tokens, list):
                                    top_tokens.extend(tokens[:1])
                                elif isinstance(tokens, str):
                                    try:
                                        parsed = json.loads(tokens)
                                        top_tokens.extend(parsed[:1])
                                    except Exception:
                                        pass
                except Exception as e:
                    logging.debug(f"[WHALE] Fallback gamma fetch: {e}")

                if not top_tokens:
                    return

                for token_id in top_tokens[:10]:
                    try:
                        async with session.get(
                            f"{CLOB_API}/trades",
                            params={"market": token_id, "limit": 50},
                            timeout=aiohttp.ClientTimeout(total=5),
                        ) as r:
                            if r.status != 200:
                                continue
                            trades = await r.json()

                        if not isinstance(trades, list):
                            trades = trades.get("data", []) if isinstance(trades, dict) else []

                        for trade in trades:
                            side = trade.get("side", "")
                            if side.upper() != "BUY":
                                continue
                            try:
                                price = float(trade.get("price", 0))
                                size  = float(trade.get("size", 0))
                                usdc_paid = price * size
                            except (TypeError, ValueError):
                                continue

                            if usdc_paid < MIN_WHALE_USDC:
                                continue
                            if not (MIN_PRICE <= price <= MAX_PRICE):
                                continue

                            # Check timestamp — only trades in last 5 min
                            ts_raw = trade.get("timestamp") or trade.get("matchTime") or ""
                            if ts_raw:
                                try:
                                    trade_ts = float(ts_raw)
                                    if (time.time() - trade_ts) > 300:
                                        continue
                                except (TypeError, ValueError):
                                    pass

                            logging.info(
                                f"[WHALE] REST fallback: compra ${usdc_paid:.0f} "
                                f"@ {price:.3f} token={token_id[:12]}..."
                            )
                            await self._try_copy(token_id, price, usdc_paid)
                            break  # one signal per market is enough

                    except Exception as e:
                        logging.debug(f"[WHALE] Fallback trade fetch {token_id[:12]}: {e}")

        except Exception as e:
            logging.debug(f"[WHALE] _rest_poll_recent_trades error: {e}")

    # ─────────────────────────────────────────────────────────────────────────
    # Hot token helpers
    # ─────────────────────────────────────────────────────────────────────────

    def _record_hot(self, token_id: str) -> tuple[bool, int, float]:
        """
        Record a detection for token_id. Purge stale entries.
        Returns (is_hot, count, boost).
        """
        now = time.time()
        stamps = self._hot_tokens.get(token_id, [])
        # Purge entries older than HOT_TOKEN_WINDOW_S
        stamps = [t for t in stamps if (now - t) < HOT_TOKEN_WINDOW_S]
        stamps.append(now)
        self._hot_tokens[token_id] = stamps

        # Also purge other tokens to avoid unbounded growth
        for tid in list(self._hot_tokens.keys()):
            if tid == token_id:
                continue
            self._hot_tokens[tid] = [
                t for t in self._hot_tokens[tid] if (now - t) < HOT_TOKEN_WINDOW_S
            ]
            if not self._hot_tokens[tid]:
                del self._hot_tokens[tid]

        n = len(stamps)
        is_hot = n >= HOT_TOKEN_THRESHOLD
        return is_hot, n, HOT_TOKEN_BOOST if is_hot else 0.0

    # ─────────────────────────────────────────────────────────────────────────
    # Handle log
    # ─────────────────────────────────────────────────────────────────────────

    async def _handle_log(self, log: dict):
        # Increment counter and update last-event timestamp
        WhaleDetector._events_received += 1
        self._last_event_ts = time.time()

        # Periodic log every 100 events
        if WhaleDetector._events_received % 100 == 0:
            logging.info(
                f"[WHALE] Hub activo — {WhaleDetector._events_received} eventos procesados"
            )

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

            maker_asset_id = int.from_bytes(raw[0:32],  "big")
            taker_asset_id = int.from_bytes(raw[32:64], "big")
            maker_amount   = int.from_bytes(raw[64:96], "big")
            taker_amount   = int.from_bytes(raw[96:128],"big")

            # BUY: maker pagó USDC, recibió CTF shares
            if not (maker_asset_id == _USDC_ASSET_ID and taker_asset_id != _USDC_ASSET_ID):
                return

            if taker_amount == 0:
                return

            price     = maker_amount / taker_amount   # USDC per share
            usdc_paid = maker_amount / 1e6            # USDC reales (6 decimales)
            token_id  = str(taker_asset_id)

        except Exception:
            return

        if usdc_paid < MIN_WHALE_USDC:
            return
        if not (MIN_PRICE <= price <= MAX_PRICE):
            return

        logging.info(
            f"[WHALE] Compra detectada ${usdc_paid:.0f} @ {price:.3f} "
            f"token={token_id[:12]}..."
        )
        await self._try_copy(token_id, price, usdc_paid)

    # ─────────────────────────────────────────────────────────────────────────
    # Try copy
    # ─────────────────────────────────────────────────────────────────────────

    async def _try_copy(self, token_id: str, whale_price: float, whale_usdc: float):
        if self.ks.state.triggered:
            return

        now = time.time()

        # Daily budget reset
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._budget_day:
            self._budget_day   = today
            self._budget_spent = 0.0
            logging.info("[WHALE] Budget diario reseteado")

        # Cooldown check
        if token_id in self._cooldown and (now - self._cooldown[token_id]) < COOLDOWN_S:
            return

        # No copiar si ya tenemos posición en este token
        if token_id in TG_STATE["open_positions"]:
            return

        # Hot token boost (recorded before CLOB fetch to track detection rate)
        is_hot, n_detections, boost = self._record_hot(token_id)

        # Verificar que el mercado existe y está activo via CLOB
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(
                    f"{CLOB_API}/book",
                    params={"token_id": token_id},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as r:
                    if r.status != 200:
                        return
                    book = await r.json()
                asks = book.get("asks", [])
                if not asks:
                    return
                best_ask = float(asks[0]["price"])
                # Precio debe ser similar al de la whale (slippage max 3%)
                if best_ask > whale_price * 1.03:
                    logging.info(
                        f"[WHALE] Precio movido: whale={whale_price:.3f} "
                        f"actual={best_ask:.3f} — skip"
                    )
                    return
                current_price = best_ask
            except Exception as e:
                logging.info(f"[WHALE] CLOB book error: {e}")
                return

        if not (MIN_PRICE <= current_price <= MAX_PRICE):
            return

        # Whale-scaled stake (impact-adjusted via Sato-Kanazawa 2025).
        # Use current_price (live CLOB ask) so impact model reflects actual entry.
        base_stake = _stake_for_whale(whale_usdc, current_price=current_price)
        if base_stake == 0.0:
            logging.info(
                f"[WHALE] SKIP (impact gate): whale ${whale_usdc:.0f} @ "
                f"{current_price:.3f} → post-impact price exceeds MAX_PRICE={MAX_PRICE}"
            )
            return

        stake = base_stake + boost
        if is_hot:
            logging.info(
                f"[WHALE] HOT TOKEN {token_id[:12]} — {n_detections} whales en 5min "
                f"→ stake boost ${stake:.2f}"
            )

        # Budget restante
        remaining = self._budget_total - self._budget_spent
        size = min(stake, remaining)
        if size < 0.50:
            logging.info("[WHALE] Budget agotado")
            return

        # Time-to-expiry filter: skip markets expiring in < 2h
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{GAMMA_API}/markets",
                    params={"clob_token_ids": token_id, "limit": 1},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as r:
                    if r.status == 200:
                        data = await r.json()
                        markets_list = data if isinstance(data, list) else data.get("markets", [])
                        if markets_list:
                            m = markets_list[0]
                            end_iso = m.get("endDateIso") or m.get("endDate") or ""
                            if end_iso:
                                from datetime import datetime as _dt
                                # Parse ISO — strip trailing Z / offset
                                end_iso_clean = end_iso.replace("Z", "+00:00")
                                try:
                                    end_ts = _dt.fromisoformat(end_iso_clean).timestamp()
                                    if (end_ts - time.time()) < 7200:
                                        logging.info(
                                            f"[WHALE] SKIP — mercado expira en <2h "
                                            f"token={token_id[:12]}"
                                        )
                                        return
                                except ValueError:
                                    pass  # graceful — continue
        except Exception:
            pass  # graceful — continue if Gamma unreachable

        # Ejecutar orden
        if CONFIG.dry_run:
            logging.info(
                f"[WHALE][SIM] COPIA whale ${whale_usdc:.0f} → "
                f"${size:.2f} @ {current_price:.3f} token={token_id[:12]}..."
            )
            self._cooldown[token_id] = now
            self._budget_spent += size
            self._trades_executed += 1
            TG_STATE["open_positions"][token_id] = {
                "asset":      f"WHALE:{token_id[:12]}",
                "entry_price": current_price,
                "live_price":  current_price,
                "size_usdc":   size,
                "strategy":    "WHALE",
                "_open_ts":    now,
                "market_type": "other",
            }
            asyncio.create_task(self._journal.record(JournalEntry(
                ts=now,
                leader="WHALE",
                market_type="other",
                token_id=token_id,
                title=f"WHALE:{token_id[:12]}",
                entry_price=current_price,
                exit_price=0.0,
                size_usdc=size,
                pnl=0.0,
                won=False,
                p_win_estimated=current_price,
                strategy="WHALE",
            )))
            return

        from py_clob_client.clob_types import OrderArgs, OrderType
        try:
            shares = size / current_price
            order  = self.client.create_order(OrderArgs(
                token_id  = token_id,
                price     = round(current_price + 0.01, 3),
                size      = round(shares, 2),
                side      = "BUY",
            ))
            resp = self.client.post_order(order, OrderType.FOK)
            if resp and resp.get("success"):
                self._cooldown[token_id] = now
                self._budget_spent += size
                self._trades_executed += 1
                logging.info(
                    f"[WHALE] ORDER FILLED whale ${whale_usdc:.0f} → "
                    f"${size:.2f} @ {current_price:.3f} token={token_id[:12]}..."
                )
                TG_STATE["open_positions"][token_id] = {
                    "asset":       f"WHALE:{token_id[:12]}",
                    "entry_price": current_price,
                    "live_price":  current_price,
                    "size_usdc":   size,
                    "strategy":    "WHALE",
                    "_open_ts":    now,
                    "market_type": "other",
                }
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=now,
                    leader="WHALE",
                    market_type="other",
                    token_id=token_id,
                    title=f"WHALE:{token_id[:12]}",
                    entry_price=current_price,
                    exit_price=0.0,
                    size_usdc=size,
                    pnl=0.0,
                    won=False,
                    p_win_estimated=current_price,
                    strategy="WHALE",
                )))
            else:
                logging.info(f"[WHALE] FOK no ejecutado: {resp}")
        except Exception as e:
            logging.warning(f"[WHALE] Error ejecutando orden: {e}")
