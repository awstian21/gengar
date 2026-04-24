"""
AutoBlueprint — Native strategy extracted from elite wallet pattern analysis.

Source: research/blueprint_native_strategy.md + research/wallets_deep_analysis.md
Creado: 2026-04-24

Extracted from gengar_top4 pattern (the ONLY latency-insensitive + positive-ROI
wallet per post-survivorship audit). Key properties:
  • 15m BTC/ETH updown markets only (NOT 5m — fee drag kills edge)
  • Early entry: 540-870s TTR (first 40% of window)
  • Mid-price band: [0.40, 0.55]
  • Mean-reversion signal (fade 30m momentum contra 2h macro)
  • Balanced-side rolling 100-trade window (57% cap per side)
  • Liquidity guard (depth >= $50 at target price + 1¢)
  • Volatility regime: vol_5m_1h / vol_1h_1w in [0.25, 3.5]
  • UTC hours excluidas: 4,5,6,7,8,9,10 (low-liquidity)
  • Fixed ticket $2.50

PAPER-ONLY por orden del usuario 2026-04-24. Hardcoded: _BLUEPRINT_PAPER_LOCKED = True.
Para pasar a LIVE requiere:
  1. Backtest pass contra bt_joined_6mo.parquet con >= +5% net ROI después fees
  2. 7 días paper trading con >= 50 signals loggeadas
  3. Usuario autoriza cambio explícito de _BLUEPRINT_PAPER_LOCKED a False

Expected (paper): ~400 signals/mes, target WR 60-65%, +$57/mes net post-fees sobre $140.
"""
from __future__ import annotations
import asyncio
import json
import logging
import math
import os
import time
import statistics
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiohttp

# ── PAPER LOCK ─────────────────────────────────────────────────────────────────
# Hardcoded True. NO usar env var. Para pasar a live editar esta línea
# directamente tras cumplir requisitos en docstring arriba.
_BLUEPRINT_PAPER_LOCKED = True

# ── Endpoints ──────────────────────────────────────────────────────────────────
BINANCE_KLINES   = "https://api.binance.com/api/v3/klines"
GAMMA_API        = "https://gamma-api.polymarket.com"
CLOB_API         = "https://clob.polymarket.com"

# ── Config (tunables por usuario) ──────────────────────────────────────────────
TICKET_USD         = 2.50          # fixed ticket (median gengar_top4)
MAX_CONCURRENT     = 4
DAILY_BUDGET_USD   = 30.0          # kill-switch diaria
MAX_DAILY_LOSS_USD = 12.0          # hard stop

# Pattern 1 — entry thresholds
PRICE_MIN, PRICE_MAX       = 0.40, 0.55
TTR_MIN_S, TTR_MAX_S       = 540, 870   # time-to-resolve band (15m window = 900s total)

# Pattern 2 — latency gate
LATE_WINDOW_PCT            = 0.25       # stop trading in final 25% of window
ABSOLUTE_CUTOFF_S          = 60         # hard stop last 60s

# Pattern 3 — volatility regime
VOL_RATIO_MIN, VOL_RATIO_MAX = 0.25, 3.5
EXCLUDED_HOURS_UTC           = {4, 5, 6, 7, 8, 9, 10}

# Pattern 4 — directional balance
BALANCE_WINDOW             = 100
BALANCE_CAP_PCT            = 0.57       # max % either side over rolling 100 trades

# Pattern 5 — liquidity depth
MIN_DEPTH_USD              = 50.0       # must fill $TICKET_USD within +1¢
MAX_AVG_SLIP               = 0.005      # avg fill ≤ 0.5¢ over target

# Poll cadence
DISCOVERY_POLL_S           = 30          # scan for new btc/eth-updown-15m markets
EVALUATION_COOLDOWN_S      = 300         # don't re-evaluate same market more than every 5min

# Asset → Binance symbol
ASSETS = {
    "btc": "BTCUSDT",
    "eth": "ETHUSDT",
}

JOURNAL_FILE = "logs/auto_blueprint_journal.jsonl"

log = logging.getLogger("AutoBlueprint")


class DirectionalBalancer:
    """Pattern 4 — rolling balance enforcement."""
    def __init__(self, window=BALANCE_WINDOW):
        self.recent_sides: deque = deque(maxlen=window)

    def allow(self, proposed_side: str) -> bool:
        if len(self.recent_sides) < 20:
            return True
        ups = sum(1 for s in self.recent_sides if s == "UP")
        total = len(self.recent_sides)
        ratio_up = ups / total
        if proposed_side == "UP" and ratio_up > BALANCE_CAP_PCT:
            return False
        if proposed_side == "DOWN" and (1 - ratio_up) > BALANCE_CAP_PCT:
            return False
        return True

    def record(self, side: str) -> None:
        self.recent_sides.append(side)


class AutoBlueprint:
    """
    Ejecuta el pattern extraído de gengar_top4 via señales públicas.
    PAPER ONLY hasta validación completa.
    """

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._balancer = DirectionalBalancer()
        self._last_eval: dict[str, float] = {}   # market_slug -> last ts evaluated
        self._deployed_today: float = 0.0
        self._loss_today: float = 0.0
        self._day: str = ""
        self._open_positions: dict = {}         # token_id -> entry info
        self._signal_count: int = 0
        self._fire_count: int = 0

        Path("logs").mkdir(exist_ok=True)

        mode = "PAPER" if _BLUEPRINT_PAPER_LOCKED else "LIVE"
        log.critical(
            f"[BLUEPRINT] Iniciado — modo={mode} | assets={list(ASSETS.keys())} | "
            f"ticket=${TICKET_USD} | max_concurrent={MAX_CONCURRENT} | "
            f"daily_budget=${DAILY_BUDGET_USD} | max_loss=${MAX_DAILY_LOSS_USD}"
        )
        if not _BLUEPRINT_PAPER_LOCKED:
            log.critical("[BLUEPRINT] ⚠⚠⚠ LIVE MODE — real orders will be placed ⚠⚠⚠")

    # ── Lifecycle ──────────────────────────────────────────────────────────────
    async def run(self) -> None:
        """Main loop: discover markets → evaluate patterns → paper-trade."""
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8, connect=3)
        ) as session:
            self._session = session
            log.info("[BLUEPRINT] run() started")
            while True:
                try:
                    await self._reset_daily_if_new_day()
                    if self._deployed_today >= DAILY_BUDGET_USD:
                        log.info(f"[BLUEPRINT] daily budget exhausted (${self._deployed_today:.2f}) — sleep 60s")
                        await asyncio.sleep(60)
                        continue
                    if self._loss_today >= MAX_DAILY_LOSS_USD:
                        log.warning(f"[BLUEPRINT] daily loss limit hit (${self._loss_today:.2f}) — pause until tomorrow")
                        await asyncio.sleep(300)
                        continue
                    await self._discovery_and_eval_loop()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    log.error(f"[BLUEPRINT] loop error: {e}", exc_info=True)
                await asyncio.sleep(DISCOVERY_POLL_S)

    async def _reset_daily_if_new_day(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._day:
            if self._day:
                log.info(f"[BLUEPRINT] Nuevo día {today} — reset daily counters "
                         f"(yday: deployed=${self._deployed_today:.2f} loss=${self._loss_today:.2f})")
            self._day = today
            self._deployed_today = 0.0
            self._loss_today = 0.0

    # ── Discovery ──────────────────────────────────────────────────────────────
    async def _discovery_and_eval_loop(self) -> None:
        """Fetch active btc/eth-updown-15m markets + evaluate each."""
        try:
            async with self._session.get(
                f"{GAMMA_API}/markets",
                params={"closed": "false", "active": "true", "limit": 500},
            ) as r:
                if r.status != 200:
                    return
                markets = await r.json()
        except Exception as e:
            log.debug(f"[BLUEPRINT] gamma fetch: {e}")
            return

        now_ts = time.time()
        evaluated = 0
        for m in markets or []:
            slug = (m.get("slug") or "").lower()
            # 15m BTC or ETH updown only
            if not any(f"{a}-updown-15m" in slug for a in ASSETS):
                continue
            # cooldown
            last = self._last_eval.get(slug, 0)
            if now_ts - last < EVALUATION_COOLDOWN_S:
                continue
            self._last_eval[slug] = now_ts

            asset = "btc" if "btc-updown" in slug else "eth"
            try:
                end_ts = self._parse_end_ts(m)
                if not end_ts: continue
                await self._evaluate_market(asset, m, slug, end_ts, now_ts)
                evaluated += 1
            except Exception as e:
                log.debug(f"[BLUEPRINT] eval {slug} err: {e}")

    def _parse_end_ts(self, market: dict) -> Optional[float]:
        """Extract resolution end timestamp from slug or endDate."""
        import re
        slug = market.get("slug", "") or ""
        m = re.search(r"-(\d{10})$", slug)
        if m:
            return float(m.group(1))
        end_str = market.get("endDate") or ""
        if end_str:
            try:
                return datetime.fromisoformat(end_str.replace("Z", "+00:00")).timestamp()
            except Exception:
                pass
        return None

    # ── Pattern evaluation ─────────────────────────────────────────────────────
    async def _evaluate_market(self, asset: str, market: dict, slug: str,
                                end_ts: float, now_ts: float) -> None:
        ttr = end_ts - now_ts

        # Pattern 2 — latency gate
        if ttr < ABSOLUTE_CUTOFF_S:
            return
        window_total = 900  # 15min
        if ttr < LATE_WINDOW_PCT * window_total:
            return
        if not (TTR_MIN_S <= ttr <= TTR_MAX_S):
            return

        # UTC hour filter (part of Pattern 3)
        utc_h = datetime.now(timezone.utc).hour
        if utc_h in EXCLUDED_HOURS_UTC:
            return

        # Pattern 3 — volatility regime
        ok_vol, reason = await self._volatility_regime_ok(asset)
        if not ok_vol:
            return

        # Pattern 1 — mean-reversion signal
        side, reason = await self._mean_reversion_signal(asset)
        if side is None:
            return
        self._signal_count += 1

        # Pattern 4 — balance check
        if not self._balancer.allow(side):
            log.debug(f"[BLUEPRINT] skip {slug} {side} — balance cap ({BALANCE_CAP_PCT:.0%})")
            return

        # Pattern 5 — liquidity depth
        tokens = market.get("clobTokenIds")
        if isinstance(tokens, str):
            try: tokens = json.loads(tokens)
            except Exception: tokens = []
        if not tokens or len(tokens) != 2:
            return
        outcomes = market.get("outcomes", "[]")
        if isinstance(outcomes, str):
            try: outcomes = json.loads(outcomes)
            except Exception: outcomes = []
        try:
            idx = [o.lower() for o in outcomes].index(side.lower())
        except ValueError:
            return
        target_token = tokens[idx]

        book = await self._fetch_book(target_token)
        if not book:
            return
        ask = book["ask"]
        if not (PRICE_MIN <= ask <= PRICE_MAX):
            return
        ok_liq, liq_reason = self._liquidity_ok(book, ask, TICKET_USD)
        if not ok_liq:
            log.debug(f"[BLUEPRINT] skip {slug} — {liq_reason}")
            return

        # All patterns passed → FIRE
        await self._fire_signal(asset, slug, side, ask, target_token, ttr, end_ts)

    async def _volatility_regime_ok(self, asset: str) -> tuple[bool, str]:
        symbol = ASSETS[asset]
        # 1h-1w realized vol
        hr = await self._binance_klines(symbol, "1h", 168)
        if not hr or len(hr) < 24:
            return False, "insufficient_1h_data"
        closes_1h = [float(k[4]) for k in hr]
        rets_1h = [(closes_1h[i]/closes_1h[i-1] - 1) for i in range(1, len(closes_1h))]
        vol_1h_1w = statistics.stdev(rets_1h) if len(rets_1h) > 1 else 0.0
        if vol_1h_1w == 0:
            return False, "zero_vol"

        # 5m last hour annualized
        min5 = await self._binance_klines(symbol, "5m", 12)
        if not min5 or len(min5) < 6:
            return False, "insufficient_5m"
        closes_5m = [float(k[4]) for k in min5]
        rets_5m = [(closes_5m[i]/closes_5m[i-1] - 1) for i in range(1, len(closes_5m))]
        vol_5m_1h = statistics.stdev(rets_5m) * math.sqrt(12) if len(rets_5m) > 1 else 0.0

        ratio = vol_5m_1h / vol_1h_1w
        if ratio > VOL_RATIO_MAX:
            return False, f"vol_spike_{ratio:.1f}"
        if ratio < VOL_RATIO_MIN:
            return False, f"vol_flat_{ratio:.2f}"
        return True, f"vol_ok_{ratio:.2f}"

    async def _mean_reversion_signal(self, asset: str) -> tuple[Optional[str], str]:
        symbol = ASSETS[asset]
        min5 = await self._binance_klines(symbol, "5m", 6)
        min15 = await self._binance_klines(symbol, "15m", 20)
        if not min5 or not min15 or len(min5) < 6 or len(min15) < 8:
            return None, "insufficient_data"
        closes5 = [float(k[4]) for k in min5]
        closes15 = [float(k[4]) for k in min15]
        ret_30m = closes5[-1] / closes5[-6] - 1
        ret_2h  = closes15[-1] / closes15[-8] - 1
        rets_15m = [(closes15[i]/closes15[i-1] - 1) for i in range(1, len(closes15))]
        vol_15m = statistics.stdev(rets_15m) * math.sqrt(len(rets_15m)) if len(rets_15m) > 1 else 0.0
        if vol_15m == 0:
            return None, "zero_vol_15m"
        # move is non-trivial but not a breakout, AND counter to macro trend
        abs_30m = abs(ret_30m)
        if abs_30m < 0.3 * vol_15m:
            return None, "move_too_small"
        if abs_30m > 2.0 * vol_15m:
            return None, "move_too_big"
        if (ret_30m > 0) == (ret_2h > 0):
            return None, "momentum_aligned"
        # Contrarian side
        side = "DOWN" if ret_30m > 0 else "UP"
        return side, f"fade_30m_{ret_30m:+.3%}"

    # ── Data fetchers ──────────────────────────────────────────────────────────
    async def _binance_klines(self, symbol: str, interval: str, limit: int) -> Optional[list]:
        try:
            async with self._session.get(
                BINANCE_KLINES,
                params={"symbol": symbol, "interval": interval, "limit": limit},
            ) as r:
                if r.status != 200: return None
                return await r.json()
        except Exception:
            return None

    async def _fetch_book(self, token_id: str) -> Optional[dict]:
        # Try WS cache first (Fase 2 instalado)
        try:
            from core.clob_book_cache import get_clob_book_cache
            cache = get_clob_book_cache()
            if cache.is_fresh(token_id, max_age_ms=5000):
                b = cache.get_book(token_id)
                if b: return b
            cache.subscribe([token_id])
        except Exception:
            pass
        # Fallback HTTP
        try:
            async with self._session.get(CLOB_API + "/book", params={"token_id": token_id}) as r:
                if r.status != 200: return None
                data = await r.json()
            asks = data.get("asks") or []
            bids = data.get("bids") or []
            if not asks: return None
            asks_sorted = sorted([(float(a["price"]), float(a["size"])) for a in asks])
            bids_sorted = sorted([(float(b["price"]), float(b["size"])) for b in bids], reverse=True)
            best_ask = asks_sorted[0][0]
            best_bid = bids_sorted[0][0] if bids_sorted else best_ask - 0.01
            depth = sum(p * s for p, s in asks_sorted[:3])
            return {"ask": best_ask, "bid": best_bid, "depth_usdc": depth,
                    "asks_raw": asks_sorted, "bids_raw": bids_sorted}
        except Exception:
            return None

    def _liquidity_ok(self, book: dict, target_price: float, size_usd: float) -> tuple[bool, str]:
        """Pattern 5 — can we fill size_usd at ≤ target + 1¢ with avg slip ≤ 0.5¢?"""
        asks = book.get("asks_raw") or []
        if not asks:
            return False, "no_asks"
        remaining_usd = size_usd
        cost = 0.0
        for price, sz_tokens in asks:
            if price > target_price + 0.01:
                break
            level_usd = price * sz_tokens
            fill = min(remaining_usd, level_usd)
            cost += fill
            remaining_usd -= fill
            if remaining_usd <= 0:
                break
        if remaining_usd > 0:
            return False, "insufficient_depth"
        total_filled = size_usd
        # avg price paid (approximation)
        tokens_acquired = 0.0
        remaining2 = size_usd
        for price, sz_tokens in asks:
            if price > target_price + 0.01:
                break
            level_usd = price * sz_tokens
            fill = min(remaining2, level_usd)
            tokens_acquired += fill / price
            remaining2 -= fill
            if remaining2 <= 0:
                break
        avg_price = size_usd / tokens_acquired if tokens_acquired else 999
        slip = avg_price - target_price
        if slip > MAX_AVG_SLIP:
            return False, f"slip_{slip:+.3f}"
        # additional depth guard
        min_depth = sum(p * s for p, s in asks[:3])
        if min_depth < MIN_DEPTH_USD:
            return False, f"depth_{min_depth:.0f}_lt_{MIN_DEPTH_USD:.0f}"
        return True, f"ok_slip_{slip:+.3f}"

    # ── Firing (PAPER or LIVE) ─────────────────────────────────────────────────
    async def _fire_signal(self, asset: str, slug: str, side: str,
                            target_price: float, token_id: str, ttr: float,
                            end_ts: float) -> None:
        """Emit signal. In PAPER mode, journal only. In LIVE, submit order."""
        self._fire_count += 1
        self._balancer.record(side)
        mode_tag = "[PAPER]" if _BLUEPRINT_PAPER_LOCKED else "[LIVE]"
        log.critical(
            f"[BLUEPRINT] {mode_tag} FIRE {asset.upper()}-15m {side} "
            f"@ ${target_price:.3f} size=${TICKET_USD} ttr={ttr:.0f}s "
            f"slug={slug[:40]} sig#{self._fire_count}/eval#{self._signal_count}"
        )
        # Journal the signal regardless of mode
        record = {
            "ts":          time.time(),
            "mode":        "paper" if _BLUEPRINT_PAPER_LOCKED else "live",
            "asset":       asset,
            "slug":        slug,
            "side":        side,
            "entry_price": target_price,
            "size_usdc":   TICKET_USD,
            "ttr_s":       ttr,
            "end_ts":      end_ts,
            "token_id":    token_id,
            "strategy":    "AUTO_BLUEPRINT",
            "signal_id":   self._fire_count,
        }
        with open(JOURNAL_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

        if _BLUEPRINT_PAPER_LOCKED:
            self._deployed_today += TICKET_USD  # track anyway for sanity
            return

        # LIVE path — NOT implemented yet. Require user explicit enable.
        log.error("[BLUEPRINT] LIVE mode reached but order submit NOT implemented. Returning.")
        return
