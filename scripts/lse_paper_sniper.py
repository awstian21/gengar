"""
LSE Paper Sniper (Motor A) — Last-Second Entry, paper-mode.

Strategy A from the asymmetric-harvesting plan:
  - Discovers active <asset>-updown-{5m,15m,1h} markets on Polymarket.
  - At T-30s..T-10s before resolution, fetches Binance spot AND CLOB ask.
  - If |spot - snapshot_open| > THRESHOLD AND CLOB ask of winning side <= MAX_ENTRY:
      logs a PAPER trade (no order placed).
  - After resolution, classifies win/loss and computes EV.

Standalone — does NOT touch the live engine. Reads public APIs only.
Output: logs/lse_paper_journal.jsonl

Assets covered: BTC, ETH, SOL, XRP, DOGE, BNB, HYPE.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

import aiohttp

# ── Windows / encoding ────────────────────────────────────────────────────────
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)
_VARIANT = os.environ.get("LSE_VARIANT_TAG", "")
_SUFFIX = f"_{_VARIANT}" if _VARIANT else ""
JOURNAL_PATH = LOG_DIR / f"lse_paper_journal{_SUFFIX}.jsonl"
ENGINE_LOG   = LOG_DIR / f"lse_paper_sniper{_SUFFIX}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    handlers=[
        logging.FileHandler(ENGINE_LOG, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("LSE_PAPER")

# ── Config ────────────────────────────────────────────────────────────────────
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"
BINANCE   = "https://api.binance.com/api/v3/ticker/price"

# Polymarket slug format: {asset}-updown-{5m|15m|1h}-{resolution_ts}
# delta_pct = % move required to trigger LSE (0.05% = ~half typical 5min move)
# HYPE excluded — no HYPEUSDT on Binance Spot (would need Bybit/Hyperliquid feed)
ASSETS = {
    "BTC":  {"sym": "BTCUSDT",  "delta_pct": 0.0005, "prefix": "btc-updown-"},
    "ETH":  {"sym": "ETHUSDT",  "delta_pct": 0.0005, "prefix": "eth-updown-"},
    "SOL":  {"sym": "SOLUSDT",  "delta_pct": 0.0008, "prefix": "sol-updown-"},
    "XRP":  {"sym": "XRPUSDT",  "delta_pct": 0.0006, "prefix": "xrp-updown-"},
    "DOGE": {"sym": "DOGEUSDT", "delta_pct": 0.0008, "prefix": "doge-updown-"},
    "BNB":  {"sym": "BNBUSDT",  "delta_pct": 0.0005, "prefix": "bnb-updown-"},
}

# Duration in seconds per timeframe suffix in slug
TF_DURATION = {"5m": 300, "15m": 900, "1h": 3600, "1hour": 3600, "1d": 86400, "1day": 86400}

# Filters (conservative paper-mode defaults, overridable via env)
MAX_CLOB_ASK         = float(os.environ.get("LSE_MAX_CLOB_ASK", "0.78"))
MIN_CLOB_ASK         = float(os.environ.get("LSE_MIN_CLOB_ASK", "0.40"))
LSE_WINDOW_START_S   = int(os.environ.get("LSE_WINDOW_START_S", "35"))   # start watching at T-Xs
LSE_WINDOW_END_S     = int(os.environ.get("LSE_WINDOW_END_S", "8"))      # last attempt at T-Ys
MAX_MARKET_VOLUME    = 200.0   # zero-volume sweet spot (more lag from MMs)
PAPER_STAKE          = 5.00    # would-stake per trade, USDC
DISCOVER_INTERVAL_S  = 30      # rescan markets every 30s
MAX_HORIZON_S        = 7200    # only track markets resolving within next 2h
MAX_ACTIVE_TRACKED   = 80
RESOLVE_POLL_S       = 60      # check resolved outcomes every 60s

# ── LIVE MODE config ─────────────────────────────────────────────────────────
# PAPER LOCK 2026-04-19: hardcoded False. Motor C nos costó -$90 por env-var override.
# Para activar live: cambiar este valor a True directamente en código (NUNCA usar env var).
LIVE_MODE              = False  # was: os.environ.get("LSE_LIVE", "false").lower() == "true"
LIVE_BUDGET            = float(os.environ.get("LSE_BUDGET", "10.00"))
LIVE_STAKE             = float(os.environ.get("LSE_STAKE", "0.50"))
LIVE_MAX_CONCURRENT    = int(os.environ.get("LSE_MAX_CONCURRENT", "2"))
LIVE_DRAWDOWN_HALT     = float(os.environ.get("LSE_DD_HALT", "2.00"))
LIVE_MIN_ASK           = float(os.environ.get("LSE_MIN_ASK", "0.70"))
LIVE_MAX_ASK           = float(os.environ.get("LSE_MAX_ASK", "0.82"))
LIVE_MAX_PER_TRADE     = float(os.environ.get("LSE_MAX_PER_TRADE", "1.00"))
# When live, tighten paper filter to live filter for consistency
if LIVE_MODE:
    MIN_CLOB_ASK = LIVE_MIN_ASK
    MAX_CLOB_ASK = LIVE_MAX_ASK


@dataclass
class TrackedMarket:
    asset:        str
    slug:         str
    condition_id: str
    end_ts:       float
    yes_token:    str            # token that pays $1 if asset went UP
    no_token:     str
    snapshot_px:  Optional[float] = None
    snapshot_ts:  Optional[float] = None
    market_volume: float = 0.0
    paper_trade:  Optional[dict] = None    # populated if trigger fired
    resolved:     bool = False
    last_check:   float = 0.0


# ── HTTP helpers ──────────────────────────────────────────────────────────────
async def http_get(session: aiohttp.ClientSession, url: str, params=None, timeout=8) -> Optional[dict | list]:
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            if r.status == 200:
                return await r.json()
            log.debug(f"HTTP {r.status} {url} {params}")
    except Exception as e:
        log.debug(f"GET err {url}: {e}")
    return None


async def get_binance_price(session, symbol: str) -> Optional[float]:
    j = await http_get(session, BINANCE, params={"symbol": symbol})
    if j and "price" in j:
        try:
            return float(j["price"])
        except Exception:
            return None
    return None


async def get_clob_price(session, token_id: str, side: str = "buy") -> Optional[float]:
    """Fetch best price from CLOB for a token. side='buy' returns ask (what we'd pay)."""
    j = await http_get(session, f"{CLOB_API}/price", params={"token_id": token_id, "side": side})
    if j and "price" in j:
        try:
            return float(j["price"])
        except Exception:
            return None
    return None


# ── Market discovery ──────────────────────────────────────────────────────────
async def discover_markets(session) -> list[dict]:
    """Pull open up/down markets sorted by endDate ascending so imminent ones come first."""
    all_mkts = []
    for offset in range(0, 5000, 500):
        j = await http_get(session, f"{GAMMA_API}/markets", params={
            "closed":    "false",
            "order":     "endDate",
            "ascending": "true",
            "limit":     500,
            "offset":    offset,
        }, timeout=15)
        if not j:
            break
        all_mkts.extend(j)
        if len(j) < 500:
            break
    return all_mkts


def classify_asset(slug: str) -> Optional[str]:
    s = slug.lower()
    for asset, cfg in ASSETS.items():
        if s.startswith(cfg["prefix"]):
            return asset
    return None


def parse_tokens(market: dict) -> Optional[tuple[str, str]]:
    """Return (yes_token, no_token) where yes = Up direction."""
    try:
        outcomes = market.get("outcomes")
        token_ids = market.get("clobTokenIds")
        if isinstance(outcomes, str):
            outcomes = json.loads(outcomes)
        if isinstance(token_ids, str):
            token_ids = json.loads(token_ids)
        if not (outcomes and token_ids and len(outcomes) == len(token_ids) >= 2):
            return None
        # Find Up/Yes index
        yes_idx = no_idx = None
        for i, o in enumerate(outcomes):
            ol = str(o).lower()
            if ol in ("up", "yes"):
                yes_idx = i
            elif ol in ("down", "no"):
                no_idx = i
        if yes_idx is None or no_idx is None:
            return None
        return (str(token_ids[yes_idx]), str(token_ids[no_idx]))
    except Exception:
        return None


def parse_end_ts(market: dict) -> Optional[float]:
    end = market.get("endDate") or market.get("end_date_iso") or market.get("endDateIso")
    if not end:
        return None
    try:
        from datetime import datetime
        if end.endswith("Z"):
            end = end[:-1] + "+00:00"
        return datetime.fromisoformat(end).timestamp()
    except Exception:
        return None


# ── Journal ───────────────────────────────────────────────────────────────────
def append_journal(entry: dict) -> None:
    try:
        with JOURNAL_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")
    except Exception as e:
        log.warning(f"journal write err: {e}")


# ── Core loops ────────────────────────────────────────────────────────────────
class LSEPaperSniper:
    def __init__(self):
        self.tracked: dict[str, TrackedMarket] = {}     # condition_id → TrackedMarket
        self.session: Optional[aiohttp.ClientSession] = None
        self.signals_seen   = 0
        self.paper_trades   = 0
        self.paper_wins     = 0
        self.paper_losses   = 0
        self.paper_pnl      = 0.0
        # ── LIVE MODE state ─────
        self.live_client = None
        self.live_kill = False
        self.live_open_count = 0
        self.live_trades = 0
        self.live_wins = 0
        self.live_losses = 0
        self.live_pnl = 0.0
        self.live_orders: dict[str, dict] = {}     # order_id → trade meta
        if LIVE_MODE:
            self._init_live_client()

    def _init_live_client(self):
        """Initialize py_clob_client for real order placement.
        Auto-derives API creds from PK if env creds are missing/invalid.
        """
        try:
            from py_clob_client.client import ClobClient
            from py_clob_client.clob_types import ApiCreds
            from py_clob_client.constants import POLYGON
            pk = os.environ.get("PK") or os.environ.get("POLY_PRIVATE_KEY")
            funder = os.environ.get("PROXY_ADDR") or os.environ.get("FUNDER")
            if not pk:
                log.critical("[LSE_LIVE] PK/POLY_PRIVATE_KEY missing — DISABLING LIVE")
                self.live_kill = True
                return
            if not funder:
                from eth_account import Account
                funder = Account.from_key(pk).address

            # Init client WITHOUT signature_type (matches main engine pattern)
            self.live_client = ClobClient(
                host="https://clob.polymarket.com",
                chain_id=POLYGON,
                key=pk,
            )
            log.info("[LSE_LIVE] Deriving fresh API creds from PK...")
            creds = self.live_client.create_or_derive_api_creds()
            self.live_client.set_api_creds(creds)
            log.info(f"[LSE_LIVE] Fresh creds api_key={creds.api_key[:8]}...")
            log.critical(
                f"[LSE_LIVE] ⚠️ REAL MONEY MODE ACTIVE\n"
                f"  budget=${LIVE_BUDGET} stake=${LIVE_STAKE} max_concurrent={LIVE_MAX_CONCURRENT}\n"
                f"  dd_halt=-${LIVE_DRAWDOWN_HALT} filter ask=[{LIVE_MIN_ASK},{LIVE_MAX_ASK}]\n"
                f"  funder={funder[:10]}... api_key={creds.api_key[:8]}..."
            )
        except Exception as e:
            log.critical(f"[LSE_LIVE] Init failed → DISABLING LIVE: {e}")
            self.live_kill = True

    async def _place_live_order(self, t: "TrackedMarket", direction: str, target_token: str, ask: float) -> Optional[dict]:
        """Place a real FOK limit BUY. Returns trade dict on success, None on reject/filter."""
        if not self.live_client or self.live_kill:
            return None
        # Drawdown halt
        if self.live_pnl <= -LIVE_DRAWDOWN_HALT:
            log.critical(f"[LSE_KILL] session DD ${self.live_pnl:+.2f} ≤ -${LIVE_DRAWDOWN_HALT} — permanent halt")
            self.live_kill = True
            return None
        # Concurrent limit
        if self.live_open_count >= LIVE_MAX_CONCURRENT:
            return None
        # Double-check price filter
        if not (LIVE_MIN_ASK <= ask <= LIVE_MAX_ASK):
            return None
        # Per-trade cap
        if LIVE_STAKE > LIVE_MAX_PER_TRADE:
            log.warning(f"[LSE_KILL] stake {LIVE_STAKE} > cap {LIVE_MAX_PER_TRADE}")
            return None
        # CLOB precision: price 2-decimal, maker_amount = price × size must be 2-decimal exact.
        # Compute size so that (P_cents × size_as_ratio) gives integer cents.
        import math
        price_rounded = round(ask, 2)
        P_cents = round(price_rounded * 100)
        if P_cents <= 0:
            return None
        stake_cents = round(LIVE_STAKE * 100)
        d = math.gcd(P_cents, 10000)
        step_cents = P_cents // d
        n_steps = max(1, stake_cents // step_cents)
        actual_maker_cents = n_steps * step_cents
        stake_floor = actual_maker_cents / 100
        size = round(actual_maker_cents / P_cents, 4)
        # CLOB min: 5 tokens AND maker_amount >= $1.00 USDC
        if size < 5:
            log.info(f"[LIVE_SKIP] size {size} < 5 min at ask ${price_rounded}")
            return None
        actual_stake = actual_maker_cents / 100
        if actual_stake < 1.00:
            needed_cents = 100
            n_steps = max(n_steps, (needed_cents + step_cents - 1) // step_cents)
            actual_maker_cents = n_steps * step_cents
            size = round(actual_maker_cents / P_cents, 4)
            actual_stake = actual_maker_cents / 100
            if actual_stake > LIVE_STAKE * 1.5:
                log.info(f"[LIVE_SKIP] need ${actual_stake:.2f} > 1.5x stake")
                return None
        ask = price_rounded
        try:
            from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions
            order_args = OrderArgs(
                price=ask,
                size=size,
                side="BUY",
                token_id=target_token,
            )
            # Detect neg_risk for this token (crypto up/down markets use neg_risk)
            try:
                neg_risk = self.live_client.get_neg_risk(token_id=target_token)
            except Exception:
                neg_risk = True   # crypto up/down is neg_risk by default
            # Detect tick size
            try:
                tick = self.live_client.get_tick_size(token_id=target_token)
                tick_str = str(tick)
            except Exception:
                tick_str = "0.01"
            opts = PartialCreateOrderOptions(tick_size=tick_str, neg_risk=neg_risk)
            signed = self.live_client.create_order(order_args, options=opts)
            resp = self.live_client.post_order(signed, OrderType.FOK)
            success = bool(resp.get("success"))
            order_id = resp.get("orderID") or resp.get("orderId") or "?"
            if not success:
                log.warning(f"[LIVE_REJECT] {t.asset} ask={ask:.3f} resp={str(resp)[:160]}")
                return None
            self.live_open_count += 1
            self.live_trades += 1
            trade = {
                "ts":           time.time(),
                "asset":        t.asset,
                "slug":         t.slug,
                "condition_id": t.condition_id,
                "direction":    direction,
                "target_token": target_token,
                "ask":          ask,
                "tokens":       size,
                "stake":        LIVE_STAKE,
                "order_id":     order_id,
                "secs_to_end":  t.end_ts - time.time(),
                "mode":         "LIVE",
            }
            self.live_orders[order_id] = trade
            log.critical(
                f"[LIVE_BUY] {t.asset} {direction} | ask=${ask:.3f} tokens={size} stake=${LIVE_STAKE} "
                f"order={str(order_id)[:12]} T-{trade['secs_to_end']:.0f}s open={self.live_open_count}"
            )
            append_journal({"event": "live_buy", **trade})
            return trade
        except Exception as e:
            log.error(f"[LIVE_ERROR] {t.asset} ask={ask:.3f}: {e}")
            return None

    async def _resolve_live_orders(self):
        """Periodically check live orders' markets and settle P&L."""
        while True:
            try:
                now = time.time()
                for order_id, trade in list(self.live_orders.items()):
                    if trade.get("resolved"):
                        continue
                    if trade["ts"] + (trade["secs_to_end"] + 30) > now:
                        continue
                    j = await http_get(
                        self.session, f"{GAMMA_API}/markets",
                        params={"slug": trade["slug"], "closed": "true"},
                    )
                    if not j or not isinstance(j, list) or not j:
                        continue
                    m = j[0]
                    if not m.get("closed"):
                        continue
                    ops = m.get("outcomePrices")
                    if isinstance(ops, str):
                        try:
                            ops = json.loads(ops)
                        except Exception:
                            continue
                    if not ops or len(ops) < 2:
                        continue
                    yes_p = float(ops[0])
                    winner_up = yes_p >= 0.5
                    pred_up = trade["direction"] == "UP"
                    won = (pred_up == winner_up)
                    ask = trade["ask"]
                    tokens = trade["tokens"]
                    stake = trade["stake"]
                    fee = 0.072 * ask * (1 - ask) * stake
                    payoff = (tokens * (1 - ask) - fee) if won else (-stake - fee)
                    if won:
                        self.live_wins += 1
                    else:
                        self.live_losses += 1
                    self.live_pnl += payoff
                    self.live_open_count = max(0, self.live_open_count - 1)
                    trade["resolved"] = True
                    trade["pnl"] = payoff
                    trade["winner"] = "UP" if winner_up else "DOWN"
                    trade["won"] = won
                    append_journal({"event": "live_resolve", **trade})
                    log.critical(
                        f"[LIVE_RESOLVE] {trade['asset']} pred={trade['direction']} "
                        f"winner={'UP' if winner_up else 'DOWN'} {'WIN' if won else 'LOSS'} "
                        f"net=${payoff:+.3f} session_pnl=${self.live_pnl:+.2f}"
                    )
                    if self.live_pnl <= -LIVE_DRAWDOWN_HALT:
                        log.critical(f"[LSE_KILL] DD limit hit — halting")
                        self.live_kill = True
            except Exception as e:
                log.warning(f"live resolver err: {e}")
            await asyncio.sleep(30)

    async def start(self):
        self.session = aiohttp.ClientSession()
        mode = "🔴 LIVE" if LIVE_MODE else "🟡 PAPER"
        log.info(
            f"[LSE_PAPER] booting | {mode} | assets={list(ASSETS.keys())} | "
            f"window T-{LSE_WINDOW_START_S}s..T-{LSE_WINDOW_END_S}s | "
            f"paper_stake=${PAPER_STAKE} live_stake=${LIVE_STAKE}"
        )
        tasks = [
            self._discover_loop(),
            self._tracker_loop(),
            self._resolver_loop(),
            self._stats_loop(),
        ]
        if LIVE_MODE:
            tasks.append(self._resolve_live_orders())
        await asyncio.gather(*tasks)

    async def _discover_loop(self):
        while True:
            try:
                mkts = await discover_markets(self.session)
                added = 0
                now = time.time()
                for m in mkts:
                    slug = m.get("slug") or ""
                    asset = classify_asset(slug)
                    if not asset:
                        continue
                    cid = m.get("conditionId")
                    if not cid or cid in self.tracked:
                        continue
                    end_ts = parse_end_ts(m)
                    if not end_ts:
                        continue
                    secs_left = end_ts - now
                    if secs_left <= 0 or secs_left > MAX_HORIZON_S:
                        continue
                    toks = parse_tokens(m)
                    if not toks:
                        continue
                    if len(self.tracked) >= MAX_ACTIVE_TRACKED:
                        # drop oldest resolved-but-not-cleaned
                        for k, t in list(self.tracked.items()):
                            if t.resolved or t.end_ts < now:
                                self.tracked.pop(k, None)
                        if len(self.tracked) >= MAX_ACTIVE_TRACKED:
                            break
                    vol = float(m.get("volume") or 0.0)
                    self.tracked[cid] = TrackedMarket(
                        asset=asset,
                        slug=slug,
                        condition_id=cid,
                        end_ts=end_ts,
                        yes_token=toks[0],
                        no_token=toks[1],
                        market_volume=vol,
                    )
                    added += 1
                if added:
                    log.info(f"[DISCOVER] +{added} markets | tracked={len(self.tracked)}")
            except Exception as e:
                log.warning(f"discover err: {e}")
            await asyncio.sleep(DISCOVER_INTERVAL_S)

    async def _tracker_loop(self):
        """For each tracked market, snapshot price at first sight, then check trigger near resolution."""
        while True:
            now = time.time()
            tasks = []
            for cid, t in list(self.tracked.items()):
                if t.resolved or t.paper_trade:
                    continue
                secs_left = t.end_ts - now
                if secs_left <= 0:
                    continue
                # Take open snapshot once when first seen (or as early as possible)
                if t.snapshot_px is None:
                    tasks.append(self._snapshot(t))
                    continue
                # Active LSE trigger window
                if LSE_WINDOW_END_S <= secs_left <= LSE_WINDOW_START_S:
                    if now - t.last_check >= 4.0:   # rate limit per market
                        t.last_check = now
                        tasks.append(self._evaluate(t))
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(2.0)

    async def _snapshot(self, t: TrackedMarket):
        """FIX: fetch TRUE window-open price from Binance 1m kline at slug timestamp."""
        sym = ASSETS[t.asset]["sym"]
        try:
            parts = t.slug.split("-")
            open_ts = int(parts[-1])   # slug suffix = open_ts (verified empirically)
        except Exception:
            open_ts = None

        open_px = None
        if open_ts:
            url = "https://api.binance.com/api/v3/klines"
            params = {"symbol": sym, "interval": "1m", "startTime": open_ts * 1000, "limit": 1}
            j = await http_get(self.session, url, params=params)
            if j and isinstance(j, list) and j:
                try:
                    open_px = float(j[0][1])   # kline[0] = [openTime, open, high, low, close, ...]
                except Exception:
                    open_px = None

        # Fallback to current spot if kline fetch failed (degraded but not broken)
        if open_px is None:
            open_px = await get_binance_price(self.session, sym)

        if open_px:
            t.snapshot_px = open_px
            t.snapshot_ts = time.time()
            source = "true_open" if open_ts else "spot_fallback"
            log.info(f"[SNAPSHOT] {t.asset} {t.slug} | {source}=${open_px:,.4f} | end_in={t.end_ts - time.time():.0f}s | vol=${t.market_volume:.1f}")

    async def _evaluate(self, t: TrackedMarket):
        sym = ASSETS[t.asset]["sym"]
        # FIX: use delta_pct (relative) instead of fixed delta (absolute)
        thresh = ASSETS[t.asset]["delta_pct"] * t.snapshot_px if t.snapshot_px else 0
        spot = await get_binance_price(self.session, sym)
        if not spot or t.snapshot_px is None or thresh == 0:
            return
        delta = spot - t.snapshot_px
        if abs(delta) < thresh:
            return
        # Direction prediction
        direction = "UP" if delta > 0 else "DOWN"
        target_token = t.yes_token if direction == "UP" else t.no_token
        ask = await get_clob_price(self.session, target_token, "buy")
        if ask is None:
            return
        self.signals_seen += 1
        # Apply entry filters
        if ask > MAX_CLOB_ASK or ask < MIN_CLOB_ASK:
            log.info(f"[SKIP_PRICE] {t.asset} {direction} delta={delta:+.4f} ask={ask:.3f} (out of [{MIN_CLOB_ASK},{MAX_CLOB_ASK}])")
            return
        if t.market_volume > MAX_MARKET_VOLUME:
            # Allow but tag — maybe still profitable, just less stale
            tag = "active_market"
        else:
            tag = "zero_volume"
        # Compute paper position
        tokens_bought = PAPER_STAKE / ask
        secs_left = t.end_ts - time.time()
        trade = {
            "ts":            time.time(),
            "asset":         t.asset,
            "slug":          t.slug,
            "condition_id":  t.condition_id,
            "direction":     direction,
            "snapshot_px":   t.snapshot_px,
            "spot_at_entry": spot,
            "delta":         delta,
            "delta_thresh":  thresh,
            "clob_ask":      ask,
            "tokens":        tokens_bought,
            "stake":         PAPER_STAKE,
            "secs_left":     secs_left,
            "vol_tag":       tag,
            "market_volume": t.market_volume,
            "yes_token":     t.yes_token,
            "no_token":      t.no_token,
        }
        t.paper_trade = trade
        self.paper_trades += 1
        append_journal({"event": "paper_buy", **trade})
        log.info(
            f"[PAPER_BUY] {t.asset} {direction} | delta={delta:+.4f} (thr={thresh}) | "
            f"ask=${ask:.3f} | tokens={tokens_bought:.2f} | T-{secs_left:.0f}s | {tag}"
        )

        # ── LIVE MODE: also try to place real order ──
        if LIVE_MODE and not self.live_kill:
            await self._place_live_order(t, direction, target_token, ask)

    async def _resolver_loop(self):
        """Periodically check resolved markets and tag wins/losses."""
        while True:
            try:
                now = time.time()
                resolve_targets = [
                    t for t in self.tracked.values()
                    if t.paper_trade and not t.resolved and t.end_ts < now - 30
                ]
                for t in resolve_targets:
                    j = await http_get(self.session, f"{GAMMA_API}/markets", params={"condition_ids": t.condition_id})
                    if not j or not isinstance(j, list) or not j:
                        continue
                    m = j[0]
                    if not m.get("closed"):
                        continue
                    out_prices = m.get("outcomePrices")
                    if isinstance(out_prices, str):
                        try:
                            out_prices = json.loads(out_prices)
                        except Exception:
                            out_prices = None
                    if not out_prices or len(out_prices) < 2:
                        continue
                    # Determine winner: outcome with price = 1
                    try:
                        yes_p = float(out_prices[0])
                        winner_up = yes_p >= 0.5
                    except Exception:
                        continue
                    pred_up = (t.paper_trade["direction"] == "UP")
                    won = (pred_up == winner_up)
                    payoff = (1.0 - t.paper_trade["clob_ask"]) * t.paper_trade["tokens"] if won else -t.paper_trade["stake"]
                    # apply CLOB v2 fee on profit only (taker_fee × p × (1-p) approx)
                    fee = 0.072 * t.paper_trade["clob_ask"] * (1 - t.paper_trade["clob_ask"]) * t.paper_trade["stake"]
                    net = payoff - fee
                    t.resolved = True
                    if won:
                        self.paper_wins += 1
                    else:
                        self.paper_losses += 1
                    self.paper_pnl += net
                    result = {
                        "event":  "paper_resolve",
                        "ts":     time.time(),
                        "slug":   t.slug,
                        "asset":  t.asset,
                        "won":    won,
                        "payoff_gross": payoff,
                        "fee":    fee,
                        "pnl":    net,
                        "winner": "UP" if winner_up else "DOWN",
                        "pred":   t.paper_trade["direction"],
                        "ask":    t.paper_trade["clob_ask"],
                    }
                    append_journal(result)
                    log.info(
                        f"[RESOLVE] {t.asset} pred={t.paper_trade['direction']} winner={'UP' if winner_up else 'DOWN'} | "
                        f"{'WIN' if won else 'LOSS'} | net=${net:+.3f}"
                    )
            except Exception as e:
                log.debug(f"resolver err: {e}")
            await asyncio.sleep(RESOLVE_POLL_S)

    async def _stats_loop(self):
        while True:
            await asyncio.sleep(120)
            n = self.paper_wins + self.paper_losses
            wr = (self.paper_wins / n * 100) if n else 0.0
            ev = (self.paper_pnl / n) if n else 0.0
            live_line = ""
            if LIVE_MODE:
                ln = self.live_wins + self.live_losses
                lwr = (self.live_wins / ln * 100) if ln else 0.0
                live_line = (
                    f" | LIVE: trades={self.live_trades} open={self.live_open_count} "
                    f"W={self.live_wins}/L={self.live_losses} WR={lwr:.1f}% "
                    f"pnl=${self.live_pnl:+.2f} kill={self.live_kill}"
                )
            log.info(
                f"[STATS] tracked={len(self.tracked)} | signals={self.signals_seen} | "
                f"papers={self.paper_trades} | resolved={n} W={self.paper_wins}/L={self.paper_losses} "
                f"WR={wr:.1f}% | total_pnl=${self.paper_pnl:+.2f} | EV/trade=${ev:+.3f}"
                f"{live_line}"
            )


async def main():
    s = LSEPaperSniper()
    try:
        await s.start()
    finally:
        if s.session:
            await s.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("[LSE_PAPER] stopped by user")
