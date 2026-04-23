"""
DailyBTC — BB+StochRSI 15m signals on Polymarket daily BTC price prediction markets.

Strategy: empirical edge from 6-month backtest on AutoBTC BB+StochRSI signals
  applied to "Will BTC be above $X on DATE?" daily resolution markets.

  DOWN signal (overbought, upper BB): Buy NO on "above strike" markets
    where strike = current + 0.5-5%. WR 66-93% depending on threshold.

  UP signal (oversold, lower BB): Buy YES on "above strike" markets
    where strike = current - 0.5-5%. WR 57-88% depending on threshold.

  DOWN is prioritized (Z=3.9 vs Z=0.7 at 24h horizon).

Asset: BTC-only
Data: Binance REST API (BTCUSDT 15m klines)
Markets: Gamma API daily BTC price prediction (1-2 day resolution)
Budget: $30 USDC (separate from AutoBTC and WeeklyCrypto)

Version: v1 (2026-04-15)
"""

import asyncio
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional

import aiohttp
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

from core.config import CONFIG
from engine.modules.shared_budget import get_global_budget
from engine.modules.strategy_brain import interpolate_brain_wr, BTC_DAILY_SIGNAL_PRIORITY

# TG_STATE integration: push positions so /positions shows DailyBTC trades
try:
    from engine.modules.tg_commands import TG_STATE as _TG_STATE
    _TG_OK = True
except Exception:
    _TG_OK = False
    _TG_STATE: dict = {"open_positions": {}}

_gb = get_global_budget(180.0)

BUY = "BUY"

# ── Empirically validated WR (from 6-month backtest) ─────────────────────────
# WR = probability BTC price behaves as predicted within time window
_BRAIN = {
    "DOWN": {
        # WR that BTC stays BELOW (entry * (1+threshold)) within N hours
        # threshold -> {hours: wr}
        0.005: {8: 0.740, 12: 0.709, 24: 0.661, 48: 0.614},
        0.010: {8: 0.837, 12: 0.813, 24: 0.743, 48: 0.673},
        0.015: {8: 0.912, 12: 0.898, 24: 0.819, 48: 0.725},
        0.020: {8: 0.935, 12: 0.932, 24: 0.860, 48: 0.795},
        0.030: {8: 0.973, 12: 0.968, 24: 0.926, 48: 0.855},
    },
    "UP": {
        # WR that BTC stays ABOVE (entry * (1-threshold)) within N hours
        # threshold -> {hours: wr}
        0.005: {8: 0.659, 12: 0.622, 24: 0.573, 48: 0.571},
        0.010: {8: 0.764, 12: 0.721, 24: 0.664, 48: 0.610},
        0.015: {8: 0.829, 12: 0.803, 24: 0.728, 48: 0.668},
        0.020: {8: 0.899, 12: 0.862, 24: 0.795, 48: 0.716},
        0.030: {8: 0.972, 12: 0.934, 24: 0.884, 48: 0.785},
    },
}

# Signal priority multiplier (DOWN is statistically stronger)
_SIGNAL_PRIORITY = {"DOWN": 1.0, "UP": 0.85}

# ── Configuration ─────────────────────────────────────────────────────────────
BUDGET_USDC    = 30.0       # separate from AutoBTC and WeeklyCrypto
MAX_OPEN_POS   = 4
STAKE_MIN      = 3.00
STAKE_MAX      = 10.00
MIN_EV_USDC    = 0.15       # slightly higher bar than WeeklyCrypto ($0.10)
FEE_RATE       = 0.072      # Polymarket taker fee
POLL_INTERVAL  = 300        # 5 min

# PAPER LOCK 2026-04-19: hardcoded True. TIER 2 sin historial live (0 trades en journal).
# Para activar live: cambiar este valor a False directamente en codigo (NUNCA usar env var).
# Requiere: >=5 trades paper confirmados + revision manual antes de pasar a False.
_DAILY_BTC_PAPER_LOCKED = False  # 2026-04-23 15:xx: usuario activa LIVE con budget $10 de reserva | DOWN signal Z=3.9 (UP Z=0.7)

# Market price filter (borrowed from WeeklyCrypto learnings)
ASK_MIN = 0.35
ASK_MAX = 0.80

# Market window filter
MAX_DAYS = 2.0    # only 1-2 day markets (daily resolution)
MIN_HOURS = 6     # at least 6 hours remaining

# TA signal parameters (identical to AutoBTC production)
BB_PERIOD            = 20
BB_STD               = 2.25
STOCHRSI_RSI_PERIOD  = 14
STOCHRSI_STOCH_PERIOD = 14
STOCHRSI_K_PERIOD    = 3
STOCHRSI_D_PERIOD    = 3
STOCHRSI_OVERSOLD    = 30
STOCHRSI_OVERBOUGHT  = 70
ATR_PERIOD           = 14
ATR_MIN_PCT          = 0.0008
CANDLES_NEEDED       = 37   # v1.1: was 30 — StochRSI needs RSI_p+STOCH_p+K_p+2=33 closes after drop-last

# BTC daily vol assumption (same as WeeklyCrypto)
BTC_DAILY_VOL = 0.025

# ── API endpoints ─────────────────────────────────────────────────────────────
BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"
GAMMA_API          = "https://gamma-api.polymarket.com"
CLOB_API           = "https://clob.polymarket.com"

# ── State file ────────────────────────────────────────────────────────────────
_STATE_FILE = "logs/daily_btc_state.json"

# ── Market question regex ──────────────────────────────────────────────────────
_RE_BITCOIN_ABOVE = re.compile(
    r'will (?:the price of )?(?:bitcoin|btc) be above \$([0-9,]+(?:\.[0-9]+)?)',
    re.I,
)
# "between $X and $Y" markets — fallback when "above" markets not available
# Strategy: buy NO when range is far from current price (BTC won't land in range)
_RE_BITCOIN_BETWEEN = re.compile(
    r'will (?:the price of )?(?:bitcoin|btc) be between \$([0-9,]+(?:\.[0-9]+)?) and \$([0-9,]+(?:\.[0-9]+)?)',
    re.I,
)
_RE_DOLLAR = re.compile(r'\$([0-9,]+(?:\.[0-9]+)?)')

# "Between" market config — buy NO on range far from current price
# Only when range center is >=12% from current (high-confidence NO)
BETWEEN_MIN_DIST_PCT = 0.12    # range center must be >=12% from current BTC
BETWEEN_ASK_MAX_NO   = 0.98    # allow high NO prices (market near-certain)
BETWEEN_STAKE_MAX    = 8.00    # smaller stake since payout ratio is low
BETWEEN_MIN_EV       = 0.05    # lower EV bar for near-certain trades

# ── Anti-spam cooldown ────────────────────────────────────────────────────────
_SIGNAL_COOLDOWN_S = 1800   # 30 min between trades using same signal direction


def _brain_lookup(signal: str, threshold: float, hours: float) -> float:
    """
    Interpolate WR from _BRAIN for given signal, threshold, and hours.
    Uses bilinear interpolation between the two nearest threshold and hours keys.
    """
    brain = _BRAIN.get(signal, {})
    if not brain:
        return 0.5

    thresholds = sorted(brain.keys())
    hours_keys = sorted(next(iter(brain.values())).keys())

    # Clamp to table bounds
    threshold = max(thresholds[0], min(thresholds[-1], threshold))
    hours = max(hours_keys[0], min(hours_keys[-1], hours))

    # Surrounding threshold keys
    t_lo = max((t for t in thresholds if t <= threshold), default=thresholds[0])
    t_hi = min((t for t in thresholds if t >= threshold), default=thresholds[-1])

    # Surrounding hours keys
    h_lo = max((h for h in hours_keys if h <= hours), default=hours_keys[0])
    h_hi = min((h for h in hours_keys if h >= hours), default=hours_keys[-1])

    def _get(t: float, h: float) -> float:
        return brain[t][h]

    # Bilinear interpolation
    if t_lo == t_hi:
        wr_lo = _get(t_lo, h_lo)
        wr_hi = _get(t_lo, h_hi)
    else:
        t_frac = (threshold - t_lo) / (t_hi - t_lo)
        wr_lo = _get(t_lo, h_lo) + t_frac * (_get(t_hi, h_lo) - _get(t_lo, h_lo))
        wr_hi = _get(t_lo, h_hi) + t_frac * (_get(t_hi, h_hi) - _get(t_lo, h_hi))

    if h_lo == h_hi:
        return wr_lo

    h_frac = (hours - h_lo) / (h_hi - h_lo)
    return wr_lo + h_frac * (wr_hi - wr_lo)


def _combined_prob(
    signal: str,
    current_price: float,
    strike: float,
    hours_remaining: float,
) -> float:
    """
    Combined probability from:
    1. TA historical WR at the threshold (empirical brain)
    2. Log-normal fundamental probability (WeeklyCrypto approach)

    Weight: 0.65 * P_TA + 0.35 * P_lognormal
    """
    threshold = abs(strike - current_price) / current_price

    # P_TA from brain (interpolate)
    p_ta = _brain_lookup(signal, threshold, hours_remaining)

    # P_lognormal — same formula as WeeklyCrypto
    sigma = BTC_DAILY_VOL
    T = max(hours_remaining / 24.0, 1e-6)
    log_ratio = math.log(current_price / strike)
    sigma_T = sigma * math.sqrt(T)
    d2 = (log_ratio - 0.5 * sigma ** 2 * T) / sigma_T
    p_lognormal_yes = 0.5 * (1.0 + math.erf(d2 / math.sqrt(2)))

    if signal == "DOWN":
        # Buy NO on "above $strike" — want BTC to stay below strike
        p_no_lognormal = 1.0 - p_lognormal_yes
        p_combined = 0.65 * p_ta + 0.35 * p_no_lognormal
    else:
        # UP: buy YES on "above $strike" where strike < current
        p_combined = 0.65 * p_ta + 0.35 * p_lognormal_yes

    return p_combined * _SIGNAL_PRIORITY[signal]


def _calc_ev(p_win: float, ask: float, stake: float) -> float:
    """EV calculation (proven WeeklyCrypto formula)."""
    win_return = (1.0 / ask - 1.0) - FEE_RATE * (1.0 - ask)
    return stake * (p_win * win_return - (1.0 - p_win))


def _stake(p_win: float, ask: float) -> float:
    """Stake sizing by edge (p_win - ask)."""
    edge = p_win - ask
    if edge >= 0.20:
        return STAKE_MAX
    if edge >= 0.15:
        return 7.00
    if edge >= 0.10:
        return 5.00
    if edge >= 0.05:
        return STAKE_MIN
    return 0.0


class DailyBTC:
    """
    Trades Polymarket daily BTC price prediction markets using
    BB+StochRSI 15m signals validated in a 6-month backtest.

    DOWN signal -> Buy NO on "BTC above $strike" where strike > current price.
    UP signal   -> Buy YES on "BTC above $strike" where strike < current price.
    """

    def __init__(self, client: ClobClient, bankroll: float):
        self.client   = client
        self.bankroll = bankroll

        self._deployed_usdc: float = 0.0
        self._open_positions: dict[str, dict] = {}   # token_id -> pos dict
        self._traded_slugs: dict[str, float] = {}    # question slug -> timestamp (dedup)
        self._last_signal_ts: dict[str, float] = {}  # signal direction -> timestamp

        self._session: Optional[aiohttp.ClientSession] = None

        self._load_state()

        logging.info(
            f"[DAILY_BTC] Iniciado v1.1 | Budget=${BUDGET_USDC} "
            f"| MaxPos={MAX_OPEN_POS} | MinEV=${MIN_EV_USDC} "
            f"| DOWN+UP signals | daily markets 6-48h "
            f"| candles={CANDLES_NEEDED} (fix StochRSI)"
        )

    # ── State persistence ──────────────────────────────────────────────────────

    def _load_state(self) -> None:
        """Load persisted dedup state. Prune entries older than 48h."""
        try:
            with open(_STATE_FILE) as f:
                data = json.load(f)
            cutoff = time.time() - 172800  # 48h
            self._traded_slugs = {
                k: v for k, v in data.get("traded", {}).items()
                if v > cutoff
            }
            self._last_signal_ts = data.get("last_signal", {})
            logging.info(
                f"[DAILY_BTC] Estado cargado: "
                f"{len(self._traded_slugs)} slugs recientes"
            )
        except (FileNotFoundError, json.JSONDecodeError):
            self._traded_slugs = {}
            self._last_signal_ts = {}

    def _save_state(self) -> None:
        """Persist dedup state to disk."""
        try:
            os.makedirs("logs", exist_ok=True)
            existing_traded: dict[str, float] = {}
            try:
                with open(_STATE_FILE) as f:
                    existing_traded = json.load(f).get("traded", {})
            except Exception:
                pass
            for slug, ts in self._traded_slugs.items():
                existing_traded[slug] = existing_traded.get(slug, ts)
            with open(_STATE_FILE, "w") as f:
                json.dump(
                    {
                        "traded":      existing_traded,
                        "last_signal": self._last_signal_ts,
                        "updated":     time.time(),
                    },
                    f,
                    indent=2,
                )
        except Exception as e:
            logging.warning(f"[DAILY_BTC] save_state error: {e}")

    # ── HTTP session ───────────────────────────────────────────────────────────

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── TA indicators (copied exactly from auto_btc.py) ────────────────────────

    async def _fetch_candles(self, interval: str = "15m", limit: int = 32) -> list:
        """Fetch BTCUSDT klines from Binance."""
        session = await self._get_session()
        params = {
            "symbol":   "BTCUSDT",
            "interval": interval,
            "limit":    str(limit),
        }
        try:
            async with session.get(
                BINANCE_KLINES_URL,
                params=params,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    logging.warning(f"[DAILY_BTC] Binance klines HTTP {r.status}")
                    return []
                raw = await r.json()
            return [
                {
                    "ts":     int(row[0]),
                    "open":   float(row[1]),
                    "high":   float(row[2]),
                    "low":    float(row[3]),
                    "close":  float(row[4]),
                    "volume": float(row[5]),
                }
                for row in raw
            ]
        except Exception as e:
            logging.warning(f"[DAILY_BTC] _fetch_candles error: {e}")
            return []

    def _calc_bb(self, closes: list, period: int, std_dev: float) -> tuple:
        """Bollinger Bands. Returns (upper, middle, lower) for last candle."""
        if len(closes) < period:
            return (None, None, None)
        window   = closes[-period:]
        sma      = sum(window) / period
        variance = sum((x - sma) ** 2 for x in window) / period
        std      = math.sqrt(variance)
        return (sma + std_dev * std, sma, sma - std_dev * std)

    def _calc_rsi_series(self, closes: list, period: int) -> list:
        """RSI series for all available points."""
        if len(closes) < period + 1:
            return []
        rsi_values = []
        for i in range(period, len(closes)):
            window   = closes[i - period: i + 1]
            gains    = [max(window[j] - window[j - 1], 0.0) for j in range(1, len(window))]
            losses   = [max(window[j - 1] - window[j], 0.0) for j in range(1, len(window))]
            avg_gain = sum(gains) / period
            avg_loss = sum(losses) / period
            if avg_loss == 0:
                rsi_values.append(100.0)
            else:
                rs = avg_gain / avg_loss
                rsi_values.append(100.0 - (100.0 / (1.0 + rs)))
        return rsi_values

    def _calc_stochrsi(self, closes: list) -> Optional[float]:
        """StochRSI K line (0-100). Matches auto_btc.py exactly."""
        needed = STOCHRSI_RSI_PERIOD + STOCHRSI_STOCH_PERIOD + STOCHRSI_K_PERIOD + 2
        if len(closes) < needed:
            return None

        rsi_series = self._calc_rsi_series(closes, STOCHRSI_RSI_PERIOD)
        if len(rsi_series) < STOCHRSI_STOCH_PERIOD + STOCHRSI_K_PERIOD:
            return None

        stochrsi_vals = []
        for i in range(STOCHRSI_STOCH_PERIOD - 1, len(rsi_series)):
            window  = rsi_series[i - STOCHRSI_STOCH_PERIOD + 1: i + 1]
            rsi_min = min(window)
            rsi_max = max(window)
            denom   = rsi_max - rsi_min
            if denom == 0:
                stochrsi_vals.append(50.0)
            else:
                stochrsi_vals.append(100.0 * (rsi_series[i] - rsi_min) / denom)

        if len(stochrsi_vals) < STOCHRSI_K_PERIOD:
            return None

        k_window = stochrsi_vals[-STOCHRSI_K_PERIOD:]
        return sum(k_window) / STOCHRSI_K_PERIOD

    def _calc_atr(self, candles: list, period: int) -> Optional[float]:
        """Average True Range."""
        if len(candles) < period + 1:
            return None
        true_ranges = []
        for i in range(1, len(candles)):
            high       = candles[i]["high"]
            low        = candles[i]["low"]
            prev_close = candles[i - 1]["close"]
            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low - prev_close),
            )
            true_ranges.append(tr)
        recent = true_ranges[-period:]
        return sum(recent) / len(recent)

    # ── Signal generation ──────────────────────────────────────────────────────

    async def _get_ta_signal(self) -> Optional[tuple[str, float]]:
        """
        Fetch 15m candles and compute BB+StochRSI+ATR signal.
        Returns (signal, current_btc_price) or None if no signal fires.

        signal: "DOWN" (overbought/upper BB) or "UP" (oversold/lower BB)
        """
        candles = await self._fetch_candles(interval="15m", limit=CANDLES_NEEDED + 2)
        if len(candles) < CANDLES_NEEDED:
            logging.warning(
                f"[DAILY_BTC] Not enough candles: {len(candles)} < {CANDLES_NEEDED}"
            )
            return None

        # Use the second-to-last candle (closed), not the forming one
        signal_candles = candles[:-1]
        closes  = [c["close"] for c in signal_candles]
        current = closes[-1]

        bb_upper, _, bb_lower = self._calc_bb(closes, BB_PERIOD, BB_STD)
        stochrsi_k = self._calc_stochrsi(closes)
        atr = self._calc_atr(signal_candles, ATR_PERIOD)

        if bb_upper is None or stochrsi_k is None or atr is None:
            logging.info(
                f"[DAILY_BTC] indicators not ready | closes={len(closes)} "
                f"bb_ok={bb_upper is not None} srsi_ok={stochrsi_k is not None} atr_ok={atr is not None}"
            )
            return None

        atr_pct = atr / current if current > 0 else 0.0

        logging.info(
            f"[DAILY_BTC] indicators | BTC=${current:,.0f} "
            f"| BB_upper={bb_upper:,.0f} BB_lower={bb_lower:,.0f} "
            f"| StochRSI_K={stochrsi_k:.1f} | ATR_pct={atr_pct:.4f}"
        )

        if atr_pct < ATR_MIN_PCT:
            logging.info(f"[DAILY_BTC] no signal — ATR_pct={atr_pct:.4f} < {ATR_MIN_PCT} (quiet market)")
            return None

        if current >= bb_upper and stochrsi_k > STOCHRSI_OVERBOUGHT:
            return ("DOWN", current)

        if current <= bb_lower and stochrsi_k < STOCHRSI_OVERSOLD:
            return ("UP", current)

        return None

    # ── Market discovery ───────────────────────────────────────────────────────

    async def _find_market(
        self, signal: str, current_btc: float
    ) -> Optional[dict]:
        """
        Search Gamma API for a matching daily BTC price prediction market.

        For DOWN: find "bitcoin above $strike" where strike = current+0.5-5%
        For UP:   find "bitcoin above $strike" where strike = current-5% to -0.5%
        Returns dict with market metadata or None.
        """
        session = await self._get_session()
        now_ts = time.time()

        try:
            params = {
                "active":    "true",
                "limit":     "500",
                "closed":    "false",
                "order":     "volume",
                "ascending": "false",
            }
            async with session.get(
                f"{GAMMA_API}/markets",
                params=params,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as r:
                if r.status != 200:
                    logging.warning(f"[DAILY_BTC] Gamma API HTTP {r.status}")
                    return None
                markets = await r.json()
        except Exception as e:
            logging.warning(f"[DAILY_BTC] _find_market fetch error: {e}")
            return None

        best: Optional[dict] = None
        best_threshold = 0.0
        n_btc_title = 0   # diagnostic counters
        n_above_regex = 0
        n_between_regex = 0
        n_failed_time = 0
        n_failed_thresh = 0
        between_candidates: list[dict] = []

        def _parse_tokens(m: dict) -> list:
            tokens = m.get("clobTokenIds") or []
            if isinstance(tokens, str):
                try: tokens = json.loads(tokens)
                except Exception: tokens = []
            if len(tokens) < 2:
                tokens = m.get("clob_token_ids") or []
                if isinstance(tokens, str):
                    try: tokens = json.loads(tokens)
                    except Exception: tokens = []
            return tokens

        def _parse_end_ts(m: dict) -> float:
            end_str = (m.get("endDateIso") or m.get("end_date_iso") or m.get("endDate") or "")
            end_ts = 0.0
            if end_str:
                try:
                    end_ts = datetime.fromisoformat(str(end_str).replace("Z", "+00:00")).timestamp()
                except Exception:
                    end_ts = 0.0
            if not end_ts:
                try:
                    end_ts = float(m.get("end_date") or m.get("endDateTs") or 0)
                except Exception:
                    end_ts = 0.0
            return end_ts

        def _parse_gamma_yes(m: dict) -> Optional[float]:
            op = m.get("outcomePrices") or m.get("outcome_prices") or []
            if isinstance(op, str):
                try: op = json.loads(op)
                except Exception: op = []
            if op and len(op) >= 1:
                try: return float(op[0])
                except Exception: pass
            return None

        for m in markets:
            question = (m.get("question") or m.get("title") or "").strip()
            if not question:
                continue

            ql = question.lower()
            if "btc" not in ql and "bitcoin" not in ql:
                continue
            n_btc_title += 1

            slug = m.get("slug") or question.lower()

            # ── Path A: "bitcoin/btc above $X" markets ───────────────────────
            match_above = _RE_BITCOIN_ABOVE.search(question)
            if match_above:
                n_above_regex += 1
                try:
                    strike = float(match_above.group(1).replace(",", ""))
                except (ValueError, AttributeError):
                    continue
                if strike <= 0:
                    continue
                if slug in self._traded_slugs:
                    continue

                end_ts = _parse_end_ts(m)
                if not end_ts:
                    continue
                hours_remaining = (end_ts - now_ts) / 3600.0
                if hours_remaining < MIN_HOURS or hours_remaining > MAX_DAYS * 24:
                    n_failed_time += 1
                    continue

                threshold = (strike - current_btc) / current_btc
                if signal == "DOWN":
                    if not (0.005 <= threshold <= 0.05):
                        n_failed_thresh += 1
                        continue
                else:
                    if not (-0.05 <= threshold <= -0.005):
                        n_failed_thresh += 1
                        continue

                tokens = _parse_tokens(m)
                if len(tokens) < 2:
                    continue

                abs_threshold = abs(threshold)
                if abs_threshold > best_threshold:
                    best_threshold = abs_threshold
                    best = {
                        "question":       question,
                        "slug":           slug,
                        "strike":         strike,
                        "threshold":      threshold,
                        "abs_threshold":  abs_threshold,
                        "token_id_yes":   tokens[0],
                        "token_id_no":    tokens[1],
                        "end_ts":         end_ts,
                        "hours_remaining": hours_remaining,
                        "gamma_yes":      _parse_gamma_yes(m),
                        "volume":         float(m.get("volume") or 0),
                        "market_type":    "above",
                    }
                continue

            # ── Path B: "bitcoin/btc between $X and $Y" markets (fallback) ──
            # Strategy: buy NO when range center is >=12% from current BTC.
            # This is a near-certain trade (BTC very unlikely to move 12%+ in 3 days).
            match_between = _RE_BITCOIN_BETWEEN.search(question)
            if match_between:
                n_between_regex += 1
                try:
                    lo = float(match_between.group(1).replace(",", ""))
                    hi = float(match_between.group(2).replace(",", ""))
                except (ValueError, AttributeError):
                    continue
                if lo <= 0 or hi <= lo:
                    continue
                if slug in self._traded_slugs:
                    continue

                end_ts = _parse_end_ts(m)
                if not end_ts:
                    continue
                hours_remaining = (end_ts - now_ts) / 3600.0
                # "between" markets can have longer windows (up to 5 days) —
                # the longer the window, the harder to be wrong on a 12%+ gap
                if hours_remaining < MIN_HOURS or hours_remaining > 5 * 24:
                    n_failed_time += 1
                    continue

                center = (lo + hi) / 2.0
                dist = abs(current_btc - center) / current_btc
                if dist < BETWEEN_MIN_DIST_PCT:
                    continue  # range too close to current — risk too high

                tokens = _parse_tokens(m)
                if len(tokens) < 2:
                    continue

                between_candidates.append({
                    "question":        question,
                    "slug":            slug,
                    "range_lo":        lo,
                    "range_hi":        hi,
                    "range_center":    center,
                    "dist_pct":        dist,
                    "token_id_yes":    tokens[0],
                    "token_id_no":     tokens[1],
                    "end_ts":          end_ts,
                    "hours_remaining": hours_remaining,
                    "gamma_yes":       _parse_gamma_yes(m),
                    "volume":          float(m.get("volume") or 0),
                    "market_type":     "between",
                    # For compatibility with _cycle() downstream:
                    "strike":          center,
                    "threshold":       (center - current_btc) / current_btc,
                    "abs_threshold":   dist,
                })

        # ── Diagnostic log ────────────────────────────────────────────────────
        logging.info(
            f"[DAILY_BTC] scan: {len(markets)} total | {n_btc_title} BTC titles | "
            f"{n_above_regex} 'above' regex | {n_between_regex} 'between' regex | "
            f"time_filtered={n_failed_time} thresh_filtered={n_failed_thresh}"
        )

        # Use "above" result if found; fall back to best "between" candidate
        if best:
            logging.info(
                f"[DAILY_BTC] Market found (above): '{best['question'][:60]}' "
                f"| strike=${best['strike']:,.0f} ({best['threshold']*100:+.1f}%) "
                f"| {best['hours_remaining']:.1f}h remaining"
            )
        elif between_candidates:
            # Pick the "between" market farthest from current price — highest confidence NO
            between_candidates.sort(key=lambda x: -x["dist_pct"])
            best = between_candidates[0]
            logging.info(
                f"[DAILY_BTC] Market found (between/NO fallback): '{best['question'][:60]}' "
                f"| center=${best['range_center']:,.0f} (dist={best['dist_pct']*100:.1f}% from BTC) "
                f"| {best['hours_remaining']:.1f}h remaining"
            )
        else:
            logging.info(
                f"[DAILY_BTC] No market for {signal} signal (BTC=${current_btc:,.0f}) "
                f"— 0 'above' markets, {n_between_regex} 'between' too close to current price"
            )

        return best

    # ── CLOB order book ────────────────────────────────────────────────────────

    async def _get_ask(self, token_id: str) -> Optional[float]:
        """Return best ask from CLOB order book."""
        session = await self._get_session()
        try:
            async with session.get(
                f"{CLOB_API}/book",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=6),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            asks = sorted(
                data.get("asks", []),
                key=lambda x: float(x.get("price", 1.0)),
            )
            if asks:
                return float(asks[0]["price"])
        except Exception as e:
            logging.debug(f"[DAILY_BTC] _get_ask error: {e}")
        return None

    # ── Trade execution ────────────────────────────────────────────────────────

    async def _execute_trade(
        self,
        signal: str,
        current_btc: float,
        market: dict,
        p_combined: float,
        stake: float,
        ev: float,
        ask: float,
    ) -> bool:
        """Place the order and update internal state. Returns True on success."""
        # Budget check (module-level)
        budget_remaining = BUDGET_USDC - self._deployed_usdc
        if budget_remaining < STAKE_MIN:
            logging.info(
                f"[DAILY_BTC] SKIP — module budget exhausted "
                f"(remaining=${budget_remaining:.2f})"
            )
            return False

        # Max positions check
        if len(self._open_positions) >= MAX_OPEN_POS:
            logging.info(
                f"[DAILY_BTC] SKIP — max positions ({MAX_OPEN_POS}) reached"
            )
            return False

        stake = min(stake, budget_remaining)

        # DOWN: buy NO token; UP: buy YES token
        if signal == "DOWN":
            token_id = market["token_id_no"]
            side_label = "NO"
            ask_display = 1.0 - ask  # NO price = 1 - YES price
        else:
            token_id = market["token_id_yes"]
            side_label = "YES"
            ask_display = ask

        # Check already in position
        if token_id in self._open_positions:
            return False

        # GlobalBudget reserve
        trade_id = f"daily_btc_{token_id}_{int(time.time())}"
        reserved = await _gb.reserve(trade_id, stake, "DailyBTC")
        if not reserved:
            logging.info(
                f"[DAILY_BTC] SKIP — GlobalBudget blocked (cross-module cap)"
            )
            return False

        size = round(stake / ask_display, 2)
        actual_usdc = round(size * ask_display, 4)

        if size < 0.01:
            await _gb.release(trade_id)
            logging.warning(f"[DAILY_BTC] SKIP — size too small ({size})")
            return False

        strike = market["strike"]
        threshold_pct = market["threshold"] * 100
        p_ta = _brain_lookup(signal, market["abs_threshold"], market["hours_remaining"])
        p_lognorm = (p_combined / _SIGNAL_PRIORITY[signal] - 0.65 * p_ta) / 0.35

        logging.info(
            f"[DAILY_BTC] {signal} signal | BTC=${current_btc:,.0f} "
            f"| strike=${strike:,.0f} ({threshold_pct:+.1f}%) "
            f"| market=\"{market['slug'][:50]}\" "
            f"| YES={ask:.2f} -> {side_label}={ask_display:.2f} "
            f"| P_TA={p_ta*100:.1f}% P_lnorm={p_lognorm*100:.1f}% "
            f"P_combined={p_combined*100:.1f}% "
            f"| edge={((p_combined - ask_display)*100):+.1f}% "
            f"| stake=${stake:.2f} | EV=${ev:+.2f} CHECK"
        )

        # DRY RUN / PAPER path
        if CONFIG.dry_run or _DAILY_BTC_PAPER_LOCKED:
            logging.info(
                f"[DAILY_BTC] >> [DRY RUN] TRADE {side_label} ${actual_usdc:.2f} "
                f"@ {ask_display:.3f} | {market['question'][:60]}"
            )
            _ts = time.time()
            self._deployed_usdc += actual_usdc
            self._traded_slugs[market["slug"]] = _ts
            self._last_signal_ts[signal] = _ts
            self._open_positions[token_id] = {
                "question":    market["question"],
                "slug":        market["slug"],
                "signal":      signal,
                "side":        side_label,
                "strike":      strike,
                "entry_price": ask_display,
                "usdc":        actual_usdc,
                "size":        size,
                "ts":          _ts,
                "order_id":    "DRY_RUN",
                "p_combined":  p_combined,
                "ev":          ev,
                "trade_id":    trade_id,
            }
            # Push to shared TG_STATE for /positions command
            if _TG_OK:
                _TG_STATE["open_positions"][token_id] = {
                    "asset":           market["question"][:60],
                    "strategy":        "DAILY_BTC",
                    "side":            side_label,
                    "entry_price":     ask_display,
                    "live_price":      ask_display,
                    "size_usdc":       actual_usdc,
                    "market_type":     "crypto_5m",
                    "p_win_estimated": p_combined,
                    "_open_ts":        _ts,
                    "market_url":      "",
                    "leader":          f"{signal} signal",
                }
            self._save_state()
            return True

        # LIVE path
        try:
            loop = asyncio.get_event_loop()
            order = await loop.run_in_executor(
                None,
                lambda: self.client.create_order(
                    OrderArgs(
                        token_id=token_id,
                        price=round(ask_display + 0.001, 3),
                        size=size,
                        side=BUY,
                    ),
                    options=PartialCreateOrderOptions(tick_size="0.01"),
                ),
            )
            resp = await loop.run_in_executor(
                None,
                lambda: self.client.post_order(order, OrderType.GTC),
            )
        except Exception as e:
            await _gb.release(trade_id)
            logging.warning(
                f"[DAILY_BTC] CLOB error for '{market['question'][:40]}': {e}"
            )
            return False

        if not resp.get("success"):
            await _gb.release(trade_id)
            logging.warning(
                f"[DAILY_BTC] Order rejected '{market['question'][:40]}': "
                f"{resp.get('errorMsg')}"
            )
            return False

        order_id = resp.get("orderID", "")
        oid_short = order_id[:10] if order_id else "?"

        logging.info(
            f"[DAILY_BTC] ORDER FILLED {side_label} ${actual_usdc:.2f} "
            f"@ {ask_display:.3f} | strike=${strike:,.0f} "
            f"| {market['question'][:60]} [{oid_short}]"
        )

        _ts = time.time()
        self._deployed_usdc += actual_usdc
        self._traded_slugs[market["slug"]] = _ts
        self._last_signal_ts[signal] = _ts
        self._open_positions[token_id] = {
            "question":    market["question"],
            "slug":        market["slug"],
            "signal":      signal,
            "side":        side_label,
            "strike":      strike,
            "entry_price": ask_display,
            "usdc":        actual_usdc,
            "size":        size,
            "ts":          _ts,
            "order_id":    order_id,
            "p_combined":  p_combined,
            "ev":          ev,
            "trade_id":    trade_id,
        }
        # Push to shared TG_STATE for /positions command
        if _TG_OK:
            _TG_STATE["open_positions"][token_id] = {
                "asset":           market["question"][:60],
                "strategy":        "DAILY_BTC",
                "side":            side_label,
                "entry_price":     ask_display,
                "live_price":      ask_display,
                "size_usdc":       actual_usdc,
                "market_type":     "crypto_5m",
                "p_win_estimated": p_combined,
                "_open_ts":        _ts,
                "market_url":      "",
                "leader":          f"{signal} signal",
            }
        self._save_state()
        return True

    # ── Main cycle ─────────────────────────────────────────────────────────────

    async def _cycle(self) -> None:
        """Single scan-evaluate-trade cycle."""

        # 1. Get TA signal
        result = await self._get_ta_signal()
        if result is None:
            return
        signal, current_btc = result

        # 2. Anti-spam cooldown per signal direction
        last_ts = self._last_signal_ts.get(signal, 0.0)
        elapsed = time.time() - last_ts
        if elapsed < _SIGNAL_COOLDOWN_S:
            logging.debug(
                f"[DAILY_BTC] {signal} cooldown active "
                f"({_SIGNAL_COOLDOWN_S - elapsed:.0f}s remaining)"
            )
            return

        # 3. Module budget check
        budget_remaining = BUDGET_USDC - self._deployed_usdc
        if budget_remaining < STAKE_MIN:
            logging.info(
                f"[DAILY_BTC] Budget exhausted (remaining=${budget_remaining:.2f})"
            )
            return

        # 4. Find matching market
        market = await self._find_market(signal, current_btc)
        if market is None:
            return

        market_type = market.get("market_type", "above")

        # 5. Get live ask from CLOB and validate range
        yes_token = market["token_id_yes"]
        yes_ask = await self._get_ask(yes_token)
        if yes_ask is None and market["gamma_yes"] is not None:
            yes_ask = market["gamma_yes"]
        if yes_ask is None:
            logging.warning(
                f"[DAILY_BTC] SKIP — cannot get YES ask '{market['question'][:40]}'"
            )
            return

        # ── "between $X and $Y" fallback — always buy NO ─────────────────────
        if market_type == "between":
            # NO price = 1 - YES_ask. For far-from-current ranges, YES is cheap → NO is expensive
            ask_for_token = round(1.0 - yes_ask, 4)
            if ask_for_token > BETWEEN_ASK_MAX_NO:
                logging.info(
                    f"[DAILY_BTC] SKIP between/NO — ask={ask_for_token:.3f} > {BETWEEN_ASK_MAX_NO}"
                )
                return
            if ask_for_token < ASK_MIN:
                logging.info(
                    f"[DAILY_BTC] SKIP between/NO — ask={ask_for_token:.3f} < {ASK_MIN} (range not far enough)"
                )
                return

            # P_win = probability BTC does NOT land in range
            dist_pct = market["dist_pct"]
            # Empirical: if range center is 12% away from BTC in 3 days -> ~97% NO wins
            # Rough logistic: p_no = 0.95 + 0.02 * (dist_pct - 0.12) / 0.05
            p_win = min(0.99, 0.95 + 0.02 * (dist_pct - BETWEEN_MIN_DIST_PCT) / 0.05)

            # Stake proportional to distance (more distance = more certain)
            stake = min(BETWEEN_STAKE_MAX, STAKE_MIN + (dist_pct - BETWEEN_MIN_DIST_PCT) * 40)
            stake = max(STAKE_MIN, round(stake, 2))

            ev = _calc_ev(p_win, ask_for_token, stake)
            if ev < BETWEEN_MIN_EV:
                logging.info(
                    f"[DAILY_BTC] SKIP between/NO — EV=${ev:.3f} < ${BETWEEN_MIN_EV} "
                    f"| dist={dist_pct*100:.1f}% | '{market['question'][:50]}'"
                )
                return

            logging.info(
                f"[DAILY_BTC] BETWEEN/NO: dist={dist_pct*100:.1f}% | "
                f"p_win={p_win:.3f} | ask_NO={ask_for_token:.3f} | EV=${ev:.3f} | stake=${stake:.2f}"
            )

            # Reuse _execute_trade: signal="DOWN" (buy NO), override market fields
            market_adj = dict(market)
            market_adj["strike"] = market["range_center"]
            market_adj["threshold"] = market["threshold"]
            await self._execute_trade(
                signal="DOWN",  # buy NO token
                current_btc=current_btc,
                market=market_adj,
                p_combined=p_win,
                stake=stake,
                ev=ev,
                ask=yes_ask,
            )
            return

        # ── Standard "above $X" market path ──────────────────────────────────
        if signal == "DOWN":
            # Buy NO — price = 1 - YES_ask
            ask_for_token = 1.0 - yes_ask
            yes_price_display = yes_ask
        else:
            # UP: buy YES
            ask_for_token = yes_ask
            yes_price_display = yes_ask

        # 6. Validate ask range
        if not (ASK_MIN <= ask_for_token <= ASK_MAX):
            logging.info(
                f"[DAILY_BTC] SKIP — ask {ask_for_token:.3f} out of "
                f"[{ASK_MIN}, {ASK_MAX}] for {signal} on "
                f"'{market['question'][:40]}'"
            )
            return

        # 7. Calculate combined probability
        p_combined = _combined_prob(
            signal,
            current_btc,
            market["strike"],
            market["hours_remaining"],
        )

        # 8. Stake sizing
        stake = _stake(p_combined, ask_for_token)
        if stake == 0.0:
            logging.info(
                f"[DAILY_BTC] SKIP — edge too small "
                f"(p={p_combined:.3f}, ask={ask_for_token:.3f})"
            )
            return

        # 9. EV check
        ev = _calc_ev(p_combined, ask_for_token, stake)
        if ev < MIN_EV_USDC:
            logging.info(
                f"[DAILY_BTC] SKIP — EV=${ev:.3f} < ${MIN_EV_USDC} minimum "
                f"| {signal} | '{market['question'][:50]}'"
            )
            return

        # 10. Execute
        await self._execute_trade(
            signal=signal,
            current_btc=current_btc,
            market=market,
            p_combined=p_combined,
            stake=stake,
            ev=ev,
            ask=yes_price_display,
        )

    # ── Run loop ───────────────────────────────────────────────────────────────

    async def run(self) -> None:
        """Main loop: scan every POLL_INTERVAL seconds."""
        while True:
            try:
                await self._cycle()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"[DAILY_BTC] cycle error: {e}", exc_info=True)
            await asyncio.sleep(POLL_INTERVAL)
