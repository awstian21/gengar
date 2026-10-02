"""
Motor C — Whipsaw Bounce Capture (standalone paper sniper).

Strategy (validated against 358k historical BTC updown trades):
  - Discover up/down crypto 5m/15m markets with secs_to_end in [120, 270]
  - For each market: check BOTH sides' asks
  - Identify cheap_side where ask ∈ [0.02, 0.08] AND opposite side ask >= 0.80
  - Validate orderbook depth >= stake × 1.2
  - (paper) log entry; (live) place GTC limit BUY
  - TP ladder: 40% @ 2x entry, 30% @ 4x entry, 30% lottery-hold to resolution
  - TTL cancel: at T-30s, cancel remaining, sell at best bid

Historical edge (from parquet backtest):
  Bucket [0.02, 0.08]: 60% ≥ 2x bounce within window
                        36% ≥ 3x bounce
                        8% ≥ 10x jackpot

Environment variables (all have safe defaults):
  MOTOR_C_LIVE           — "true" to enable real orders (default: "false")
  MOTOR_C_BUDGET         — total USDC budget (default: 10.00)
  MOTOR_C_STAKE          — per-trade stake (default: 0.30)
  MOTOR_C_MAX_CONCURRENT — max simultaneous positions (default: 5)
  MOTOR_C_DD_HALT        — session drawdown halt (default: 2.00)

Standalone — does NOT touch the live engine. Reads public APIs only.
Output: logs/motor_c_journal.jsonl
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import aiohttp

# Load .env (POLY_PRIVATE_KEY, ALCHEMY_API_KEY, etc.) before any os.environ reads
try:
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv(Path(__file__).parent.parent / ".env", override=False)
except Exception:
    pass  # dotenv optional — env vars can also be set externally

# Windows UTF-8
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)
JOURNAL_PATH = LOG_DIR / "motor_c_journal.jsonl"
ENGINE_LOG   = LOG_DIR / "motor_c_sniper.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    handlers=[
        logging.FileHandler(ENGINE_LOG, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("MOTOR_C")

# ── API endpoints ─────────────────────────────────────────────────────────────
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# ── Assets covered ────────────────────────────────────────────────────────────
ASSETS = {
    "BTC":  {"prefix": "btc-updown-"},
    "ETH":  {"prefix": "eth-updown-"},
    "SOL":  {"prefix": "sol-updown-"},
    "XRP":  {"prefix": "xrp-updown-"},
    "DOGE": {"prefix": "doge-updown-"},
    "BNB":  {"prefix": "bnb-updown-"},
}

TF_DURATION = {"5m": 300, "15m": 900, "1h": 3600}

# ── Entry filters (paper config) ──────────────────────────────────────────────
# TIGHT entry: compra solo 1-5 cents. Con bounce a 10-20 cents = 2x-4x profit seguro.
# User directive: "comprarla en los primeros 5 centavos o 10 centavos"
# DATA-DRIVEN FILTERS (from 26-trade analysis):
#   winners: entry $0.03-$0.05, opp≥$0.94, secs 100-200s, YES side only, low vol
#   losers:  entry $0.01-$0.03 OR $0.05+ OR opp<$0.90 OR secs>200s OR NO side
# BACKTEST-VALIDATED (358k trades):
#   [0.01-0.02] YES = +83% ROI, [0.02-0.03] = +66%, [0.04-0.05] = +46%
#   LIVE AJUSTE 2026-04-18: $0.01-$0.03 generan batch-losses — subir MIN a $0.04.
#   LIVE AJUSTE 2026-04-18 v2: análisis de 124 live buys muestra:
#     $0.03      (78 trades):  WR=4%,  PnL=$+23.81 (+$0.31/trade positivo)
#     $0.04      (117 trades): WR=5%,  PnL=$+26.66 (+$0.23/trade positivo)
#     $0.07-$0.08( 27 trades): WR=33%, PnL=$+92.41 (sweet spot, períodos volátiles)
#   LIVE CALIBRATION 2026-04-18 v3: análisis de 82 trades LIVE con entry_price parsing:
#     $0.00-$0.03:  13 trades,  15% WR, EV=$-0.625/trade → NEGATIVO, bloqueado
#     $0.03-$0.04:  16 trades,  25% WR, EV=$-0.390/trade → NEGATIVO (eje a $0.04)
#     $0.04-$0.05:  23 trades,  43% WR, EV=$+0.335/trade → POSITIVO
#     $0.05-$0.07:   4 trades,  50% WR, EV=$+0.072/trade → POSITIVO
#     $0.07-$0.09:  26 trades,  58% WR, EV=$+0.482/trade → MEJOR (sweet spot)
#   → MIN=0.04 (elimina zona -EV de $0.03-$0.04 que tiene 25% WR insuficiente)
#   → MAX=0.09 (mantiene sweet spot $0.07-$0.09)
#   → $0.01-$0.03 bloqueados: EV negativo comprobado en todos los subgrupos
#
#   ASSET PERFORMANCE (82 live trades):
#     BTC:  9 trades, 0% WR, EV=$-0.782 → peor, probablemente no es reversal candidate
#     ETH:  6 trades, 0% WR, EV=$-0.897 → igual de malo
#     SOL:  8 trades, 0% WR, EV=$-0.920 → igual
#     BNB: 12 trades, 25% WR, EV=$-0.490 → borderline
#     XRP: 16 trades, 31% WR, EV=$+0.423 → único positivo claro
#   → Use MOTOR_C_ASSET_WEIGHTS=BTC:0.0,ETH:0.0,SOL:0.0,BNB:0.5,XRP:1.0,DOGE:0.5
#     para reducir exposición en assets sin edge (override via env var)
CHEAP_ASK_MIN          = float(os.environ.get("MOTOR_C_ASK_MIN", "0.04"))    # ajustado 0.03→0.04 (zona 0.03-0.04 es -EV)
CHEAP_ASK_MAX          = float(os.environ.get("MOTOR_C_ASK_MAX", "0.09"))    # ajustado 0.05→0.09 (captura sweet spot $0.07-$0.08)
EXPENSIVE_ASK_MIN      = float(os.environ.get("MOTOR_C_OPP_MIN", "0.93"))    # real reversals only
ENTRY_WINDOW_START_S   = int(os.environ.get("MOTOR_C_WIN_START", "200"))     # mid-window
ENTRY_WINDOW_END_S     = int(os.environ.get("MOTOR_C_WIN_END", "90"))        # up to T-90s
PAPER_STAKE            = 0.30
DISCOVER_INTERVAL_S    = 30
MAX_HORIZON_S          = 3600
MAX_ACTIVE_TRACKED     = 80
RESOLVE_POLL_S         = 60
DEPTH_SAFETY_FACTOR    = 1.2
MAX_MARKET_VOLUME_C    = float(os.environ.get("MOTOR_C_MAX_VOL", "500.0"))   # low-vol preference
ONLY_YES_SIDE          = os.environ.get("MOTOR_C_YES_ONLY", "true").lower() == "true"  # 0% WR on NO

# ── Take-profit ladder ────────────────────────────────────────────────────────
# v21 USER FEEDBACK: "las tomas parciales salen mal — todas pérdidas"
# ANÁLISIS: TP1@1.5x en $0.01 vende 60 tokens × $0.015 = $0.90 pero si el resto
# va a $0, el trade PIERDE ($0.90 - $1.00 = -$0.10). Las ventas parciales sub-10x
# son matemáticamente destructivas porque no cubren el costo del hold residual.
# FIX v21: HOLD-ONLY — todo a resolución. Con AutoBTC reversal filter, WR objetivo
# 12-15%. EV = 0.13 × 99 - 0.87 × 1 = +$12 por $1 stake en $0.01 entry.
# ÚNICO exit a 25x+ via hold_mode (cheap_side >= $0.25): eso SÍ cubre el costo.
TP1_MULT       = float(os.environ.get("MOTOR_C_TP1_MULT", "25.0"))  # deshabilitado en práctica
TP1_FRAC       = float(os.environ.get("MOTOR_C_TP1_FRAC", "0.00"))  # 0 = no vender en TP1
TP2_MULT       = float(os.environ.get("MOTOR_C_TP2_MULT", "50.0"))  # deshabilitado en práctica
TP2_FRAC       = float(os.environ.get("MOTOR_C_TP2_FRAC", "0.00"))  # 0 = no vender en TP2
HOLD_FRAC      = float(os.environ.get("MOTOR_C_HOLD_FRAC", "1.00")) # 100% hold a resolución

# ── LIVE MODE config ──────────────────────────────────────────────────────────
# HARD-LOCKED PAPER: 2026-04-19. Motor C caused -$90+ in losses running live without authorization.
# LIVE_MODE is PERMANENTLY FALSE. Do NOT change this line. Use engine/main.py strategies instead.
LIVE_MODE              = False  # was: os.environ.get("MOTOR_C_LIVE", "false").lower() == "true"
LIVE_BUDGET            = float(os.environ.get("MOTOR_C_BUDGET", "10.00"))
LIVE_STAKE             = float(os.environ.get("MOTOR_C_STAKE", "0.30"))
LIVE_MAX_CONCURRENT    = int(os.environ.get("MOTOR_C_MAX_CONCURRENT", "5"))
LIVE_DD_HALT           = float(os.environ.get("MOTOR_C_DD_HALT", "2.00"))
LIVE_MAX_PER_TRADE     = float(os.environ.get("MOTOR_C_MAX_PER_TRADE", "0.50"))


@dataclass
class TrackedMarket:
    asset:        str
    slug:         str
    condition_id: str
    end_ts:       float
    yes_token:    str
    no_token:     str
    market_volume: float = 0.0
    entry_fired:  bool = False
    paper_trade:  Optional[dict] = None
    resolved:     bool = False
    last_check:   float = 0.0


# ── HTTP helpers ──────────────────────────────────────────────────────────────
async def http_get(session, url: str, params=None, timeout=8) -> Optional[dict | list]:
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            if r.status == 200:
                return await r.json()
    except Exception as e:
        log.debug(f"GET err {url}: {e}")
    return None


async def get_clob_price(session, token_id: str, side: str = "buy") -> Optional[float]:
    j = await http_get(session, f"{CLOB_API}/price", params={"token_id": token_id, "side": side})
    if j and "price" in j:
        try:
            return float(j["price"])
        except Exception:
            return None
    return None


async def get_clob_book(session, token_id: str) -> Optional[dict]:
    """Fetch full orderbook for depth checks."""
    return await http_get(session, f"{CLOB_API}/book", params={"token_id": token_id}, timeout=5)


async def fillable_size_at_or_below(session, token_id: str, max_price: float, min_stake_usd: float = 0.5) -> float:
    """
    Sum ask-side sizes up to max_price. Returns tokens fillable at <= max_price.
    FIX A (2026-04-17): if /book returns empty, fallback to trusting /price
    (cheap-side books are frequently empty but fills succeed via order matching).
    """
    book = await get_clob_book(session, token_id)
    if book and isinstance(book, dict):
        asks = book.get("asks", [])
        if isinstance(asks, list) and asks:
            total_usd = 0.0
            for lvl in asks:
                try:
                    p = float(lvl.get("price", 0))
                    s = float(lvl.get("size", 0))
                    if p <= max_price and s > 0:
                        total_usd += p * s
                except Exception:
                    continue
            if total_usd > 0:
                return total_usd
    # FIX A fallback: book empty or no asks. Trust /price — if price endpoint
    # returns a value <= max_price, assume we can fill at least min_stake_usd.
    # This captures the 80% of cases where cheap-side book is sparse but
    # market orders still fill via order matching.
    price_now = await get_clob_price(session, token_id, "buy")
    if price_now is not None and price_now <= max_price:
        return min_stake_usd * 2.0   # assume enough for 2x stake (optimistic)
    return 0.0


# ── Adaptive kelly multiplier (WR-gated, from live journal) ──────────────────
# Reads journal.jsonl every 10 min, computes rolling WR over last 20 trades,
# maps WR → kelly_fraction multiplier (0.25x–2.0x) via table.
# Motor C runs as a separate process — can't share AdaptiveEngine singleton.
#
# WR table  (mirrors adaptive_engine._WR_KELLY_TABLE):
#   < 25% → 0.25x  |  25-35% → 0.50x  |  35-50% → 0.75x
#   50-65% → 1.00x |  65-80% → 1.50x  |   > 80% → 2.00x
_ADAPT_WR_TABLE: list[tuple[float, float]] = [
    (0.80, 2.00), (0.65, 1.50), (0.50, 1.00),
    (0.35, 0.75), (0.25, 0.50), (0.00, 0.25),
]
_ADAPT_MIN_TRADES    = 10      # need at least 10 resolved to adjust
_ADAPT_WINDOW        = 20      # rolling WR window (trades)
_ADAPT_TTL           = 600.0   # re-read journal every 10 minutes
_ADAPT_RECOVERY_H    = 4.0     # OPT-02: 8→4h. Kill-switch en paper mode — acelera acumulación
                               # de datos para salir del deadlock. Riesgo BAJO (paper mode).
_adapt_gate_cache: tuple[float, float, str] = (0.0, 1.0, "init")  # (ts, mult, reason)
_kill_since: float   = 0.0     # when kill-switch first activated this session

def _motor_c_kelly_mult() -> float:
    """
    Return WR-gated kelly multiplier for Motor C (0.25–2.0).
    Reads journal.jsonl (same file as AdaptiveEngine) every 10 minutes.
    Returns 1.0 (no change) if insufficient history.

    Recovery mechanism: if kill-switch (mult<0.30) has been active for
    _ADAPT_RECOVERY_H hours with no new live trades, resets to mult=1.0
    so the bot can accumulate fresh data instead of deadlocking.
    Override: MOTOR_C_WR_GATE=false bypasses kill-switch entirely.
    """
    global _adapt_gate_cache, _kill_since
    now = time.time()
    if now - _adapt_gate_cache[0] < _ADAPT_TTL:
        return _adapt_gate_cache[1]

    try:
        trades = []
        main_jnl = LOG_DIR / "journal.jsonl"
        if main_jnl.exists():
            for line in main_jnl.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    t = json.loads(line)
                    if (t.get("leader") == "motor_c"
                            and t.get("pnl") is not None
                            and t.get("won") is not None
                            and "exit_sell" not in t.get("title", "")):
                        trades.append(t)
                except Exception:
                    continue

        if len(trades) < _ADAPT_MIN_TRADES:
            mult   = 1.0
            reason = f"insufficient_data(n={len(trades)}<{_ADAPT_MIN_TRADES})"
        else:
            recent = sorted(trades, key=lambda t: t.get("ts", 0))[-_ADAPT_WINDOW:]
            wins   = sum(1 for t in recent if float(t.get("pnl", 0) or 0) > 0)
            wr     = wins / len(recent)
            mult   = next(m for wr_min, m in _ADAPT_WR_TABLE if wr >= wr_min)
            reason = f"WR(last{len(recent)})={wr:.0%}({wins}W/{len(recent)-wins}L)"

        # ── Kill-switch recovery (deadlock prevention) ────────────────────────
        if mult < 0.30:  # kill-switch territory
            if _kill_since == 0.0:
                _kill_since = now
                log.info(
                    f"[MOTOR_C_ADAPT] Kill-switch ON ({reason}) — "
                    f"auto-recovery in {_ADAPT_RECOVERY_H:.0f}h if no new data"
                )
            elif (now - _kill_since) > _ADAPT_RECOVERY_H * 3600:
                kill_h = (now - _kill_since) / 3600
                log.info(
                    f"[MOTOR_C_ADAPT] Recovery after {kill_h:.1f}h kill-switch "
                    f"({reason}) — reset to mult=1.0 for fresh data collection"
                )
                _kill_since = 0.0
                _adapt_gate_cache = (now, 1.0, "recovery_reset")
                return 1.0
        else:
            if _kill_since > 0.0:
                log.info(f"[MOTOR_C_ADAPT] Kill-switch cleared — {reason}")
            _kill_since = 0.0  # not in kill, clear

        log.info(f"[MOTOR_C_ADAPT] {reason} → kelly_mult={mult:.2f}x")
        _adapt_gate_cache = (now, mult, reason)

    except Exception as e:
        log.warning(f"[MOTOR_C_ADAPT] journal read failed: {e} — using mult=1.0")
        _adapt_gate_cache = (now, 1.0, f"error:{e}")

    return _adapt_gate_cache[1]


# ── Binance reversal signal (AutoBTC-style confirmation) ─────────────────────
BINANCE_KLINE_URL = "https://api.binance.com/api/v3/klines"
BINANCE_SYMBOLS   = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT",
                     "XRP": "XRPUSDT", "BNB": "BNBUSDT", "DOGE": "DOGEUSDT"}

# Cache para no llamar Binance en cada tick
# Value: (ts, ok, stake, p_real, reason)
_reversal_cache: dict[str, tuple[float, bool, float, float, str]] = {}
REVERSAL_CACHE_TTL = 60   # refetch cada 60s (1 ciclo de vela 1m)

# ── MarketRegimeAgent (Hamilton 1989 HMM) — optional regime gating ────────────
# Motor C = mean-reversion. In trending regimes, RSI/BB signals are false → skip.
# P(trending) > 0.60 → pause entries. P(trending) < 0.40 → proceed normally.
_regime_agent_cls = None
try:
    _engine_dir = str(Path(__file__).parent.parent / "engine" / "modules")
    if _engine_dir not in sys.path:
        sys.path.insert(0, _engine_dir)
    from market_regime_agent import MarketRegimeAgent as _MarketRegimeAgent
    _regime_agent_cls = _MarketRegimeAgent
    log.info("[MOTOR_C] MarketRegimeAgent cargado — HMM regime gating ACTIVO")
except Exception as _regime_err:
    log.info(f"[MOTOR_C] MarketRegimeAgent no disponible: {_regime_err} — sin regime gating")

# ── Entropy gate (Singha 2025, arXiv:2512.15720) ──────────────────────────────
# Low order-flow entropy → institutional size-clustering → breakout imminent.
# We use Binance aggTrades (last 100) with log10-USDC transform as the data source.
# Log10 transformation normalises the wide retail-to-institutional size range so
# bin-entropy captures clustering at the RELEVANT scale (not dominated by outliers).
# THRESHOLD: entropy < 1.5 bits → pause mean-reversion entries.
# Cache: 60s per asset symbol (one Binance kline cycle).
import math as _math
_entropy_cache: dict[str, tuple[float, float]] = {}   # symbol → (ts, entropy_bits)
_ENTROPY_CACHE_TTL = 60.0                              # re-fetch every 60s
_ENTROPY_GATE_ENABLED = os.environ.get("MOTOR_C_ENTROPY_GATE", "true").lower() == "true"

try:
    from ta_indicators import calc_trade_entropy as _calc_trade_entropy
    from ta_indicators import is_mean_reversion_safe as _is_mr_safe
    log.info("[MOTOR_C] Entropy gate (Singha 2025) cargado — ACTIVO")
except ImportError:
    # Fallback: define stubs so code still runs without ta_indicators
    def _calc_trade_entropy(sizes, n_bins=8): return 3.0   # max entropy = safe
    def _is_mr_safe(bits): return True
    log.info("[MOTOR_C] ta_indicators no disponible — entropy gate desactivado")


async def _fetch_asset_entropy(session: "aiohttp.ClientSession", asset: str) -> float:
    """Fetch Binance aggTrades, compute log10-USDC entropy for ASSET.

    Returns entropy in bits [0, 3.0]. Returns 3.0 (max/safe) on any fetch error
    so the gate degrades gracefully to 'no filter' when data is unavailable.
    Cache TTL: _ENTROPY_CACHE_TTL seconds.
    """
    symbol = BINANCE_SYMBOLS.get(asset)
    if not symbol:
        return 3.0   # unknown asset → safe default
    now = time.time()
    cached = _entropy_cache.get(symbol)
    if cached and (now - cached[0]) < _ENTROPY_CACHE_TTL:
        return cached[1]
    try:
        async with session.get(
            f"https://api.binance.com/api/v3/aggTrades?symbol={symbol}&limit=100",
            timeout=aiohttp.ClientTimeout(total=4),
        ) as resp:
            if resp.status != 200:
                return 3.0
            data = await resp.json()
        # quoteQty field not present in aggTrades — compute as price × qty
        usdc_sizes = [float(t["p"]) * float(t["q"]) for t in data if float(t.get("q", 0)) > 0]
        if len(usdc_sizes) < 10:
            return 3.0   # not enough data → safe default
        # Log10 transform: normalises the $5-$50k range into ~[0.7, 4.7]
        # so bins capture clustering at retail AND institutional scale equally.
        log_sizes = [_math.log10(max(s, 0.01)) for s in usdc_sizes]
        entropy = _calc_trade_entropy(log_sizes)
        _entropy_cache[symbol] = (now, entropy)
        return entropy
    except Exception as _e:
        log.debug(f"[ENTROPY] fetch error for {symbol}: {_e} — using safe default")
        return 3.0   # degrade gracefully

# ── Telegram notificaciones (Motor C standalone) ──────────────────────────────
_TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
_TG_CHAT  = os.environ.get("TELEGRAM_CHAT_ID", "")

async def tg_notify(session: "aiohttp.ClientSession", text: str) -> None:
    """Envía mensaje Telegram. Silent-fail si no hay token/chat configurado."""
    if not _TG_TOKEN or not _TG_CHAT:
        return
    try:
        await session.post(
            f"https://api.telegram.org/bot{_TG_TOKEN}/sendMessage",
            json={"chat_id": _TG_CHAT, "text": text, "parse_mode": "HTML"},
            timeout=aiohttp.ClientTimeout(total=6),
        )
    except Exception as _tg_err:
        log.debug(f"[TG] notify error: {_tg_err}")


async def check_reversal_signal(
    session,
    asset: str,
    require_bullish: bool = True,
    market_price: float = 0.03,
    secs_to_end: float = 150.0,
    bankroll: float = LIVE_BUDGET,
) -> tuple[bool, float, float, str]:
    """
    Quantitative entry gate using kelly_motor_c.should_enter().

    Fetches 5m Binance klines, computes RSI(14), BB(20,2) position, StochRSI(14,14),
    then delegates to the academic probability engine:
      - p_real: calibrated true reversal probability (timing bucket × technical signals)
      - FLB correction: Snowberg & Wolfers (2010) favorite-longshot bias check
      - EV gate: EV = p_real/price - 1 must exceed 0.15
      - Fractional Kelly (1/4): stake = 0.25 × f* × bankroll, clamped [$0.50, $3.00]

    Returns:
        (ok: bool, stake: float, p_real: float, reason: str)
        stake replaces the fixed LIVE_STAKE — it is Kelly-sized to the edge.
        Returns stake=0.0 and ok=False when edge is insufficient.
    """
    import time as _time
    import sys as _sys
    import os as _os

    # ── Lazy import of kelly module ────────────────────────────────────────────
    try:
        _engine_dir = str(Path(__file__).parent.parent / "engine" / "modules")
        if _engine_dir not in _sys.path:
            _sys.path.insert(0, _engine_dir)
        from kelly_motor_c import should_enter as _should_enter
    except ImportError as _ie:
        log.warning(f"[MOTOR_C] kelly_motor_c import failed: {_ie} — falling back to pass-through")
        return True, LIVE_STAKE, 0.13, f"kelly_import_error:{_ie}"

    # ── Cache check ────────────────────────────────────────────────────────────
    cached = _reversal_cache.get(asset)
    if cached and _time.time() - cached[0] < REVERSAL_CACHE_TTL:
        return cached[1], cached[2], cached[3], cached[4]

    sym = BINANCE_SYMBOLS.get(asset)
    if not sym:
        result = (True, LIVE_STAKE, 0.13, "asset_not_in_binance_skip")
        _reversal_cache[asset] = (_time.time(), *result)
        return result

    # ── Fetch 5m klines ────────────────────────────────────────────────────────
    # Need 35+ candles for RSI(14) + StochRSI(14,14) + BB(20,2)
    try:
        raw = await http_get(session, BINANCE_KLINE_URL,
                             params={"symbol": sym, "interval": "5m", "limit": "40"}, timeout=6)
        if not raw or len(raw) < 22:
            result = (True, LIVE_STAKE, 0.13, "binance_no_data_skip")
            _reversal_cache[asset] = (_time.time(), *result)
            return result
        closes = [float(c[4]) for c in raw]
    except Exception as e:
        result = (True, LIVE_STAKE, 0.13, f"binance_err_skip:{e}")
        _reversal_cache[asset] = (_time.time(), *result)
        return result

    # ── RSI(14) ────────────────────────────────────────────────────────────────
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[-14:]) / 14
    avg_l = sum(losses[-14:]) / 14
    rsi = 100.0 - (100.0 / (1.0 + avg_g / avg_l)) if avg_l > 0 else 100.0

    # ── BB(20, 2.0) position ──────────────────────────────────────────────────
    # bb_position = (current_price - lower) / (upper - lower)
    # 0 = at lower band (oversold), 1 = at upper band (overbought)
    bb_closes = closes[-20:]
    bb_mean = sum(bb_closes) / 20
    bb_var = sum((x - bb_mean) ** 2 for x in bb_closes) / 20
    bb_std = bb_var ** 0.5
    bb_upper = bb_mean + 2.0 * bb_std
    bb_lower = bb_mean - 2.0 * bb_std
    bb_band_range = bb_upper - bb_lower
    if bb_band_range > 0:
        bb_position = (closes[-1] - bb_lower) / bb_band_range
    else:
        bb_position = 0.5  # flat market — treat as neutral

    # ── StochRSI %K (14,14,3) ─────────────────────────────────────────────────
    # Build RSI series then compute stochastic of RSI
    rsi_series = []
    for i in range(14, len(closes)):
        g_w = [max(closes[j] - closes[j - 1], 0.0) for j in range(i - 13, i + 1)]
        l_w = [max(closes[j - 1] - closes[j], 0.0) for j in range(i - 13, i + 1)]
        ag = sum(g_w) / 14
        al = sum(l_w) / 14
        rsi_series.append(100.0 - 100.0 / (1.0 + ag / al) if al > 0 else 100.0)

    stoch_k = 50.0  # neutral default
    if len(rsi_series) >= 14:
        window = rsi_series[-14:]
        lo, hi = min(window), max(window)
        raw_k = (rsi_series[-1] - lo) / (hi - lo) * 100.0 if hi > lo else 50.0
        # 3-period smooth of raw StochRSI
        if len(rsi_series) >= 16:
            k_vals = []
            for j in range(-3, 0):
                w = rsi_series[j - 13: j + 1] if len(rsi_series) >= 14 else rsi_series[-14:]
                lo_j, hi_j = min(w), max(w)
                k_vals.append((rsi_series[j] - lo_j) / (hi_j - lo_j) * 100.0 if hi_j > lo_j else 50.0)
            stoch_k = sum(k_vals) / len(k_vals)
        else:
            stoch_k = raw_k

    # ── WR-gated kelly fraction ────────────────────────────────────────────────
    # Read rolling WR from journal, map to multiplier, scale Kondratyev 1/4 Kelly.
    # _KELLY_FRACTION_DEFAULT = 0.25 in kelly_motor_c.py (Kondratyev 2016).
    # WR < 25% → 0.25x = 0.0625 effective kf (min stake floor will clamp to $0.50).
    # WR > 80% → 2.00x = 0.50 effective kf (volatile winning periods).
    _kelly_mult = _motor_c_kelly_mult()
    _kelly_frac = 0.25 * _kelly_mult   # scale base 1/4 Kelly

    # ── Delegate to kelly_motor_c.should_enter() ──────────────────────────────
    ok, stake, p_real, reason = _should_enter(
        rsi=rsi,
        bb_position=max(0.0, min(1.0, bb_position)),
        stoch_k=stoch_k,
        secs_to_end=secs_to_end,
        market_price=market_price,
        asset=asset,
        bankroll=bankroll,
        kelly_fraction=_kelly_frac,
    )

    # Append raw indicator values + WR gate to reason for logging
    reason_full = (
        f"RSI={rsi:.1f} BB_pos={bb_position:.3f} StochK={stoch_k:.1f} "
        f"kf={_kelly_frac:.4f}(x{_kelly_mult:.2f}) | {reason}"
    )

    _reversal_cache[asset] = (_time.time(), ok, stake, p_real, reason_full)
    return ok, stake, p_real, reason_full


# ── Market discovery ──────────────────────────────────────────────────────────
async def discover_markets(session) -> list[dict]:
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
    try:
        outcomes = market.get("outcomes")
        token_ids = market.get("clobTokenIds")
        if isinstance(outcomes, str):
            outcomes = json.loads(outcomes)
        if isinstance(token_ids, str):
            token_ids = json.loads(token_ids)
        if not (outcomes and token_ids and len(outcomes) == len(token_ids) >= 2):
            return None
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


def parse_end_ts_from_slug(slug: str) -> Optional[float]:
    """Extract end_ts from slugs like 'btc-updown-5m-1776456900'."""
    try:
        return float(slug.rsplit("-", 1)[-1])
    except Exception:
        return None


# ── Journal ───────────────────────────────────────────────────────────────────
MAIN_JOURNAL = LOG_DIR / "journal.jsonl"   # dashboard-read journal

def append_journal(entry: dict) -> None:
    """Write to both motor_c_journal AND main journal (dashboard visibility)."""
    try:
        with JOURNAL_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str) + "\n")
    except Exception as e:
        log.warning(f"motor_c journal write err: {e}")
    # Also write to main journal if this is a LIVE trade event (not paper)
    event = entry.get("event", "")
    mode = entry.get("mode", "")
    if event == "motor_c_live_buy" or (mode == "LIVE" and "resolve" in event):
        try:
            # Format compatible with dashboard's expectations
            main_entry = {
                "ts":             entry.get("ts", time.time()),
                "leader":         "motor_c",
                "market_type":    "crypto_5m",
                "asset":          entry.get("asset", ""),     # e.g. "XRP", "BNB" — needed for AdaptiveEngine per-asset WR
                "token_id":       entry.get("cheap_token", entry.get("target_token", "")),
                "title":          entry.get("slug", ""),
                "entry_price":    entry.get("entry_ask", 0),
                "exit_price":     entry.get("payoff", 0) if "resolve" in event else None,
                "size_usdc":      entry.get("stake", 0),
                "pnl":            entry.get("payoff", None),
                "won":            entry.get("cheap_won", None),
                "p_win_estimated": entry.get("p_real", 0.13),   # Kelly engine estimate
                "strategy":       "MOTOR_C",
            }
            with MAIN_JOURNAL.open("a", encoding="utf-8") as f:
                f.write(json.dumps(main_entry, default=str) + "\n")
        except Exception as e:
            log.warning(f"main journal write err: {e}")


# ── Core class ────────────────────────────────────────────────────────────────
class MotorCWhipsaw:
    def __init__(self):
        self.tracked: dict[str, TrackedMarket] = {}
        self.session: Optional[aiohttp.ClientSession] = None
        self.signals_seen = 0
        self.wr_gate_blocked = 0   # entries blocked by WR kill-switch or NO gate
        self.entropy_blocked = 0   # entries blocked by Singha 2025 entropy gate
        self.paper_trades = 0
        self.paper_wins = 0
        self.paper_losses = 0
        self.paper_pnl = 0.0
        # live state
        self.live_client = None
        self.live_kill = False
        self.live_open_count = 0
        self.live_trades = 0
        self.live_wins = 0
        self.live_losses = 0
        self.live_pnl = 0.0
        self.live_orders: dict[str, dict] = {}
        if LIVE_MODE:
            self._init_live_client()
        # Regime agent (Hamilton 1989 HMM): pausa Motor C en trending markets
        self._regime_agent = _regime_agent_cls() if _regime_agent_cls is not None else None

    def _init_live_client(self):
        try:
            from py_clob_client.client import ClobClient
            from py_clob_client.constants import POLYGON
            pk = os.environ.get("PK") or os.environ.get("POLY_PRIVATE_KEY")
            funder = os.environ.get("PROXY_ADDR") or os.environ.get("FUNDER")
            if not pk:
                log.critical("[MOTOR_C] PK missing — DISABLING LIVE")
                self.live_kill = True
                return
            if not funder:
                from eth_account import Account
                funder = Account.from_key(pk).address
            self.live_client = ClobClient(
                host="https://clob.polymarket.com",
                chain_id=POLYGON,
                key=pk,
            )
            log.info("[MOTOR_C] Deriving fresh API creds from PK...")
            creds = self.live_client.create_or_derive_api_creds()
            self.live_client.set_api_creds(creds)
            log.critical(
                f"[MOTOR_C_LIVE] ⚠️ REAL MODE | budget=${LIVE_BUDGET} stake=${LIVE_STAKE} "
                f"max_conc={LIVE_MAX_CONCURRENT} dd_halt=-${LIVE_DD_HALT} "
                f"funder={funder[:10]}... api_key={creds.api_key[:8]}..."
            )
        except Exception as e:
            log.critical(f"[MOTOR_C] live init failed: {e}")
            self.live_kill = True

    def _load_unresolved_from_journal(self):
        """On startup: reload unresolved entries so _resolver_loop can process them after a restart.

        Deduplication: uses condition_id (or slug as fallback for old entries) as the unique key.
        An entry is considered resolved if a motor_c_resolve event exists with the same cid/slug.
        Old resolve events lacked condition_id → also index by slug to prevent infinite backlog replay.
        """
        if not JOURNAL_PATH.exists():
            return
        entries_by_cid:  dict[str, dict] = {}   # cid → entry dict
        entries_by_slug: dict[str, dict] = {}   # slug → entry dict (fallback)
        resolved_cids:   set[str]        = set()
        resolved_slugs:  set[str]        = set()
        try:
            with JOURNAL_PATH.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    event = rec.get("event", "")
                    cid   = rec.get("condition_id") or ""
                    slug  = rec.get("slug") or ""
                    if event in ("motor_c_entry", "motor_c_live_buy"):
                        if cid:
                            entries_by_cid[cid] = rec
                        if slug:
                            entries_by_slug[slug] = rec
                    elif event == "motor_c_resolve":
                        if cid:
                            resolved_cids.add(cid)
                        if slug:
                            resolved_slugs.add(slug)
        except Exception as e:
            log.warning(f"[MOTOR_C] journal reload err: {e}")
            return
        now = time.time()
        loaded = 0
        skipped_resolved = 0
        # Merge: prefer cid-keyed entries, add slug-keyed only if not already covered
        all_entries: dict[str, dict] = {}  # cid → trade
        for cid, trade in entries_by_cid.items():
            all_entries[cid] = trade
        for slug, trade in entries_by_slug.items():
            cid = trade.get("condition_id") or ""
            if cid and cid in all_entries:
                continue  # already have via condition_id
            # Use slug as synthetic key for entries without condition_id
            synthetic_key = f"slug:{slug}"
            if synthetic_key not in all_entries:
                all_entries[synthetic_key] = trade
        for key, trade in all_entries.items():
            cid  = trade.get("condition_id") or ""
            slug = trade.get("slug", "")
            # Skip if already resolved (by cid or by slug)
            if cid in resolved_cids or slug in resolved_slugs:
                skipped_resolved += 1
                continue
            if cid in self.tracked or f"slug:{slug}" in self.tracked:
                continue
            end_ts = parse_end_ts_from_slug(slug)
            if end_ts is None:
                continue
            if end_ts < now - 86400:  # older than 24h — gamma won't resolve
                skipped_resolved += 1
                continue
            asset = trade.get("asset") or classify_asset(slug) or "BTC"
            track_key = cid if cid else f"slug:{slug}"
            tm = TrackedMarket(
                asset=asset, slug=slug, condition_id=cid or track_key,
                end_ts=end_ts, yes_token="", no_token="",
            )
            tm.entry_fired = True
            tm.paper_trade = dict(trade)
            self.tracked[track_key] = tm
            loaded += 1
        log.info(
            f"[MOTOR_C] journal reload: {loaded} unresolved recovered, "
            f"{skipped_resolved} already-resolved/expired skipped"
        )

    async def start(self):
        self.session = aiohttp.ClientSession()
        self._load_unresolved_from_journal()
        mode = "🔴 LIVE" if LIVE_MODE else "🟡 PAPER"
        log.info(
            f"[MOTOR_C] booting | {mode} | assets={list(ASSETS.keys())} | "
            f"cheap=[{CHEAP_ASK_MIN}, {CHEAP_ASK_MAX}] window T-{ENTRY_WINDOW_START_S}s..T-{ENTRY_WINDOW_END_S}s | "
            f"stake=${LIVE_STAKE if LIVE_MODE else PAPER_STAKE}"
        )
        tasks = [
            self._discover_loop(),
            self._entry_loop(),
            self._resolver_loop(),
            self._stats_loop(),
        ]
        # Regime agent corre en background como tarea adicional
        if self._regime_agent is not None:
            tasks.append(self._regime_agent.run())
            log.info("[MOTOR_C] MarketRegimeAgent corriendo — BTC HMM cada 60s")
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
                        for k, t in list(self.tracked.items()):
                            if t.resolved or t.end_ts < now:
                                self.tracked.pop(k, None)
                        if len(self.tracked) >= MAX_ACTIVE_TRACKED:
                            break
                    vol = float(m.get("volume") or 0.0)
                    self.tracked[cid] = TrackedMarket(
                        asset=asset, slug=slug, condition_id=cid,
                        end_ts=end_ts, yes_token=toks[0], no_token=toks[1],
                        market_volume=vol,
                    )
                    added += 1
                if added:
                    log.info(f"[DISCOVER] +{added} markets | tracked={len(self.tracked)}")
            except Exception as e:
                log.warning(f"discover err: {e}")
            await asyncio.sleep(DISCOVER_INTERVAL_S)

    async def _entry_loop(self):
        while True:
            now = time.time()
            tasks = []
            for cid, t in list(self.tracked.items()):
                if t.entry_fired or t.resolved:
                    continue
                secs_left = t.end_ts - now
                if secs_left <= 0:
                    continue
                # Entry window: middle of market
                if not (ENTRY_WINDOW_END_S <= secs_left <= ENTRY_WINDOW_START_S):
                    continue
                if now - t.last_check < 10.0:
                    continue
                t.last_check = now
                tasks.append(self._evaluate_entry(t))
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(3.0)

    async def _evaluate_entry(self, t: TrackedMarket):
        # Fetch both asks
        yes_ask = await get_clob_price(self.session, t.yes_token, "buy")
        no_ask = await get_clob_price(self.session, t.no_token, "buy")
        if yes_ask is None or no_ask is None:
            return

        # Identify cheap side
        if yes_ask < no_ask:
            cheap_side = "YES"
            cheap_token = t.yes_token
            cheap_ask = yes_ask
            expensive_ask = no_ask
        else:
            cheap_side = "NO"
            cheap_token = t.no_token
            cheap_ask = no_ask
            expensive_ask = yes_ask

        # Core filters (DATA-DRIVEN from 26-trade analysis)
        if not (CHEAP_ASK_MIN <= cheap_ask <= CHEAP_ASK_MAX):
            log.debug(f"[SKIP_PRICE] {t.asset} cheap=${cheap_ask:.3f} outside [{CHEAP_ASK_MIN},{CHEAP_ASK_MAX}]")
            return
        if expensive_ask < EXPENSIVE_ASK_MIN:
            log.debug(f"[SKIP_EXP] {t.asset} exp=${expensive_ask:.3f} < {EXPENSIVE_ASK_MIN}")
            return
        # Sum sanity (no crossed book)
        ysum = yes_ask + no_ask
        if not (0.85 <= ysum <= 1.05):
            return
        # FILTER: only YES side (NO had 0/17 WR, YES had 3/9 = 33%)
        if ONLY_YES_SIDE and cheap_side != "YES":
            return
        # FILTER: skip high-volume markets (winners avg $248 vol, losers avg $1452)
        if t.market_volume > MAX_MARKET_VOLUME_C:
            return

        # ── Regime gate (Hamilton 1989 HMM via MarketRegimeAgent) ────────────────
        # Motor C es una estrategia de mean-reversion. En mercados trending,
        # las señales RSI/BB/StochRSI son falsas → RSI puede quedarse bajo 35 por
        # 20+ velas seguidas en downtrend real. P(trending) > 0.60 = pausa total.
        # P(trending) < 0.40 = mercado en rango → señales confiables → continuar.
        # Zona ambigua 0.40-0.60 → ambos motores se comportan con cautela (normal).
        if self._regime_agent is not None:
            p_trend = self._regime_agent.get_p_trending()
            regime  = self._regime_agent.get_regime()
            if p_trend > 0.60:
                log.info(
                    f"[MOTOR_C_REGIME_SKIP] {t.asset} P(trending)={p_trend:.2f} → {regime} "
                    f"— MR señales no confiables en trend, pausando"
                )
                return
            if regime != "unknown":
                log.debug(f"[MOTOR_C_REGIME_OK] {t.asset} P(trending)={p_trend:.2f} → {regime} — continuar")

        # FIX: NEVER re-enter same market after a previous entry OR if we already hold tokens
        if t.entry_fired:
            return
        # Also check if we already own tokens on this market (from previous BUY via any script)
        try:
            import urllib.request as _urllib
            _wal = os.environ.get("PROXY_ADDR") or "0x76622FF6E56d831337c781305772004440980B03"
            _req = _urllib.Request(
                f"https://data-api.polymarket.com/positions?user={_wal}&sizeThreshold=0&limit=500",
                headers={'User-Agent':'Mozilla/5.0'}
            )
            with _urllib.urlopen(_req, timeout=5) as _r:
                _positions = json.loads(_r.read())
            _cond_id = t.condition_id
            for _p in _positions:
                if _p.get('conditionId') == _cond_id and float(_p.get('size', 0)) > 0.1:
                    # Already hold tokens on this market, skip
                    log.info(f"[MOTOR_C_SKIP_DUPE] {t.asset} already hold {_p.get('size')} tokens")
                    return
        except Exception:
            pass   # degrade gracefully; continue
        # OPT 2: asset-based weight (calibrated from 82 live trades, 2026-04-18)
        # DEFAULT weights are data-driven:
        #   BTC: 0/7 at >=0.04 → 0% WR → skip (weight=0.0)
        #   ETH: 0/5 at >=0.04 → 0% WR → skip (weight=0.0)
        #   SOL: 0/2 at >=0.04 → insufficient data → reduced (weight=0.3)
        #   XRP: 5/11 at >=0.04 → 45% WR, PnL=+$11 → full (weight=1.0)
        #   BNB: 3/7 at >=0.04 → 43% WR → full (weight=1.0)
        #   DOGE: 1/3 at >=0.04 → insufficient data → reduced (weight=0.5)
        # Override: set MOTOR_C_ASSET_WEIGHTS=BTC:0.5,... to re-enable any asset.
        _DEFAULT_WEIGHTS = {"BTC": 0.0, "ETH": 0.0, "SOL": 0.3,
                            "XRP": 1.0, "BNB": 1.0, "DOGE": 0.5}
        asset_weight_env = os.environ.get("MOTOR_C_ASSET_WEIGHTS", "")
        try:
            if asset_weight_env:
                weights = dict(x.split(":") for x in asset_weight_env.split(","))
                w = float(weights.get(t.asset, str(_DEFAULT_WEIGHTS.get(t.asset, 1.0))))
            else:
                w = _DEFAULT_WEIGHTS.get(t.asset, 1.0)
            if w <= 0:
                self.wr_gate_blocked += 1
                log.debug(f"[SKIP_ASSET] {t.asset} weight=0 (0% WR at >=0.04 in journal)")
                return
            # Dynamic stake based on weight (full stake × weight)
            stake_raw = (LIVE_STAKE if LIVE_MODE else PAPER_STAKE)
            stake = round(stake_raw * w, 2)
            if stake < 1.00 and LIVE_MODE:
                stake = 1.00   # CLOB min
        except Exception:
            stake = LIVE_STAKE if LIVE_MODE else PAPER_STAKE

        # ── WR gate: block NO cheap side (0W/126L = 0% WR historically) ──────────
        # Motor C buys the CHEAP side. When cheap_side=="NO" the market is trending
        # UP and BTC seldom reverses in the last 90s window. Journal analysis showed:
        #   YES cheap: 8% WR → EV positive at $0.03-$0.09 entries
        #   NO cheap:  0% WR → EV negative, all losses
        # Env override: set MOTOR_C_ALLOW_NO=true to re-enable for testing.
        ALLOW_NO_CHEAP = os.environ.get("MOTOR_C_ALLOW_NO", "false").lower() == "true"
        if cheap_side == "NO" and not ALLOW_NO_CHEAP:
            self.wr_gate_blocked += 1
            log.debug(f"[WR_GATE_NO] {t.asset} skip NO cheap (0% WR historically)")
            return

        # ── WR kill-switch: block ALL entries when rolling WR < 25% ─────────────
        # At WR < 25% the kelly_mult drops to 0.25x (lowest table tier).
        # Backtest: full gates (NO block + kill-switch) → 394% ROI vs 15.5% baseline.
        # Auto-recovers after _ADAPT_RECOVERY_H (8h) if no new data accumulates.
        # Override: MOTOR_C_WR_GATE=false bypasses kill-switch entirely.
        WR_GATE_ENABLED = os.environ.get("MOTOR_C_WR_GATE", "true").lower() == "true"
        if WR_GATE_ENABLED and LIVE_MODE:
            _wrmult = _motor_c_kelly_mult()
            if _wrmult < 0.30:
                # mult=0.25x = WR<25% — pause ALL entries (auto-recovers after 8h)
                self.wr_gate_blocked += 1
                log.info(
                    f"[WR_GATE_KILL] {t.asset} ALL entries paused "
                    f"(kelly_mult={_wrmult:.2f}x = WR<25%)"
                )
                return

        # ── Entropy gate (Singha 2025, arXiv:2512.15720) ─────────────────────────
        # Low order-flow entropy → institutional size clustering → breakout imminent.
        # In a breakout regime, mean-reversion signals (RSI oversold + BB lower touch)
        # are FALSE: price will continue in the institutional direction, not bounce.
        # Source: Binance aggTrades (last 100) with log10-USDC transformation.
        # Threshold: entropy < 1.5 bits (≈ 5th percentile per Singha) = pause entry.
        if _ENTROPY_GATE_ENABLED:
            _entropy_bits = await _fetch_asset_entropy(self.session, t.asset)
            if not _is_mr_safe(_entropy_bits):
                self.entropy_blocked += 1
                log.info(
                    f"[ENTROPY_PAUSE] {t.asset} H={_entropy_bits:.2f}bits < 1.5 "
                    f"— institutional clustering detected, pausing MR entry"
                )
                return
            log.debug(f"[ENTROPY_OK] {t.asset} H={_entropy_bits:.2f}bits ≥ 1.5 — MR safe")

        # ── Kelly quantitative entry gate (replaces binary pass/fail filter) ────
        # check_reversal_signal() now delegates to kelly_motor_c.should_enter():
        #   - Computes p_real from RSI + BB position + StochRSI + timing bucket
        #   - Applies FLB correction (Snowberg & Wolfers 2010): skips if no edge
        #   - EV gate: EV = p_real/price - 1 must exceed 0.15
        #   - Fractional Kelly (1/4): returns optimal USDC stake
        # Returns: (ok, stake, p_real, reason) — stake replaces fixed LIVE_STAKE.
        USE_REVERSAL_FILTER = os.environ.get("MOTOR_C_REVERSAL_FILTER", "true").lower() == "true"
        kelly_stake = stake   # default: use pre-computed asset-weighted stake
        p_real_estimate = 0.13   # fallback baseline WR for journal logging
        if USE_REVERSAL_FILTER and cheap_side == "YES":
            _budget = LIVE_BUDGET if LIVE_MODE else 15.0
            _secs_left = t.end_ts - time.time()
            rev_ok, kelly_stake_raw, p_real_estimate, rev_reason = await check_reversal_signal(
                self.session,
                asset=t.asset,
                require_bullish=True,
                market_price=cheap_ask,
                secs_to_end=max(1.0, _secs_left),
                bankroll=_budget,
            )
            if not rev_ok:
                log.info(f"[MOTOR_C_SKIP_KELLY] {t.asset} no edge — {rev_reason}")
                return
            # Use Kelly-sized stake (overrides fixed LIVE_STAKE / asset-weight stake)
            if kelly_stake_raw > 0.0:
                kelly_stake = kelly_stake_raw
            log.info(f"[MOTOR_C_KELLY_OK] {t.asset} p_real={p_real_estimate:.4f} "
                     f"stake=${kelly_stake:.2f} — {rev_reason}")
        stake = kelly_stake

        self.signals_seen += 1

        # Depth check (FIX A: relaxed — fallback to price endpoint if book empty)
        # NOTE: `stake` already computed via OPT 2 asset-weighted above
        fillable = await fillable_size_at_or_below(self.session, cheap_token, cheap_ask * 1.05, min_stake_usd=stake)
        # Relaxed threshold: stake × 1.0 instead of 1.2 (stricter was blocking ~80% of setups)
        if fillable < stake * 1.0:
            log.info(f"[SKIP_DEPTH] {t.asset} {cheap_side} cheap=${cheap_ask:.3f} fillable=${fillable:.2f} < need ${stake * DEPTH_SAFETY_FACTOR:.2f}")
            return

        # Compute paper trade
        tokens_bought = stake / cheap_ask
        secs_left = t.end_ts - time.time()
        tp1_price = min(cheap_ask * TP1_MULT, 0.20)
        tp2_price = min(cheap_ask * TP2_MULT, 0.40)
        trade = {
            "ts":             time.time(),
            "asset":          t.asset,
            "slug":           t.slug,
            "condition_id":   t.condition_id,
            "cheap_side":     cheap_side,
            "cheap_token":    cheap_token,
            "expensive_ask":  expensive_ask,
            "entry_ask":      cheap_ask,
            "tokens":         tokens_bought,
            "stake":          stake,
            "tp1_price":      tp1_price,
            "tp1_qty":        tokens_bought * TP1_FRAC,
            "tp2_price":      tp2_price,
            "tp2_qty":        tokens_bought * TP2_FRAC,
            "hold_qty":       tokens_bought * HOLD_FRAC,
            "secs_to_end_at_entry": secs_left,
            "market_volume":  t.market_volume,
            "fillable_at_entry": fillable,
            "p_real":         round(p_real_estimate, 4),
            "ev_at_entry":    round(p_real_estimate / max(cheap_ask, 1e-6) - 1.0, 4),
        }
        t.entry_fired = True
        t.paper_trade = trade
        self.paper_trades += 1
        append_journal({"event": "motor_c_entry", **trade})
        log.info(
            f"[MOTOR_C_BUY] {t.asset} {cheap_side} entry=${cheap_ask:.4f} "
            f"tokens={tokens_bought:.2f} stake=${stake} "
            f"tp1=${tp1_price:.3f}(40%) tp2=${tp2_price:.3f}(30%) hold=30% "
            f"T-{secs_left:.0f}s"
        )
        # Live order (if enabled)
        if LIVE_MODE and not self.live_kill:
            await self._place_live_order(t, trade)

    async def _place_live_order(self, t: TrackedMarket, trade: dict):
        """Place real GTC limit BUY + 2 TP limit SELLs."""
        if not self.live_client or self.live_kill:
            return
        if self.live_pnl <= -LIVE_DD_HALT:
            log.critical(f"[MOTOR_C_KILL] DD ${self.live_pnl:+.2f} ≤ -${LIVE_DD_HALT}")
            self.live_kill = True
            asyncio.create_task(tg_notify(
                self.session,
                f"🛑 <b>Motor C PARADO</b>\nDrawdown ${self.live_pnl:+.2f} alcanzó límite -${LIVE_DD_HALT}\n"
                f"Trades hoy: W={self.live_wins}/L={self.live_losses}"
            ))
            return
        if self.live_open_count >= LIVE_MAX_CONCURRENT:
            return
        if trade["stake"] > LIVE_MAX_PER_TRADE:
            log.warning(f"stake ${trade['stake']} > cap ${LIVE_MAX_PER_TRADE}")
            return
        # CLOB precision: maker_amount = price × size must be 2-decimal exact
        import math
        price_rounded = round(trade["entry_ask"], 2)
        P_cents = round(price_rounded * 100)
        if P_cents <= 0:
            return
        stake_cents = round(trade["stake"] * 100)
        d = math.gcd(P_cents, 10000)
        step_cents = P_cents // d
        n_steps = max(1, stake_cents // step_cents)
        actual_maker_cents = n_steps * step_cents
        size = round(actual_maker_cents / P_cents, 4)
        # CLOB min: 5 tokens AND maker_amount >= $1.00 USDC
        if size < 5:
            log.info(f"[MOTOR_C_SKIP_MIN] size {size} < 5 at ${price_rounded}")
            return
        actual_stake = actual_maker_cents / 100
        if actual_stake < 1.00:
            # Bump n_steps up to cross $1 floor
            needed_cents = 100
            n_steps = max(n_steps, (needed_cents + step_cents - 1) // step_cents)
            actual_maker_cents = n_steps * step_cents
            size = round(actual_maker_cents / P_cents, 4)
            actual_stake = actual_maker_cents / 100
            if actual_stake > trade["stake"] * 1.5:
                log.info(f"[MOTOR_C_SKIP_MIN] need ${actual_stake:.2f} > 1.5x stake at ${price_rounded}")
                return
        # Update trade with rounded values
        trade["entry_ask"] = price_rounded
        trade["tokens"] = size
        trade["stake"] = actual_stake
        try:
            from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions
            # GTC BUY at cheap_ask (values already rounded to CLOB precision)
            buy_args = OrderArgs(
                price=price_rounded, size=size, side="BUY", token_id=trade["cheap_token"],
            )
            try:
                neg_risk = self.live_client.get_neg_risk(token_id=trade["cheap_token"])
            except Exception:
                neg_risk = True
            try:
                tick = self.live_client.get_tick_size(token_id=trade["cheap_token"])
                tick_str = str(tick)
            except Exception:
                tick_str = "0.01"
            opts = PartialCreateOrderOptions(tick_size=tick_str, neg_risk=neg_risk)
            signed = self.live_client.create_order(buy_args, options=opts)
            resp = self.live_client.post_order(signed, OrderType.GTC)
            if not resp.get("success"):
                log.warning(f"[MOTOR_C_REJECT] buy rejected: {str(resp)[:160]}")
                return
            order_id = resp.get("orderID") or resp.get("orderId") or "?"
            trade["live_order_id"] = order_id
            trade["mode"] = "LIVE"
            self.live_open_count += 1
            self.live_trades += 1
            self.live_orders[order_id] = trade
            log.critical(
                f"[MOTOR_C_LIVE_BUY] {t.asset} {trade['cheap_side']} @ ${trade['entry_ask']:.4f} "
                f"size={size} stake=${trade['stake']} order={str(order_id)[:12]}"
            )
            append_journal({"event": "motor_c_live_buy", **trade})
            asyncio.create_task(tg_notify(
                self.session,
                f"🎯 <b>Motor C BUY</b> — {t.asset} {trade['cheap_side']}\n"
                f"Precio: ${trade['entry_ask']:.4f}  |  Stake: ${trade['stake']:.2f}\n"
                f"Tokens: {size}  |  Potencial: {1/trade['entry_ask']:.0f}x\n"
                f"T-{trade.get('secs_to_end_at_entry', 0):.0f}s hasta cierre"
            ))
            # Fire-and-forget: place TP ladder + monitor live unrealized PnL for auto-exit
            asyncio.create_task(self._place_live_tps(t, trade, size, price_rounded))
            asyncio.create_task(self._monitor_live_position(t, trade, trade["cheap_token"], trade["stake"]))
        except Exception as e:
            log.error(f"[MOTOR_C_ERROR] {e}")

    async def _monitor_live_position(self, t, trade, token_id, cost_usd):
        """
        ULTRA-AGGRESSIVE profit monitor — polls every 1s.
        Strategy: entered at $0.05-$0.10, sell ANY 2x profit ASAP.
        "La primera ganancia es la buena" — nunca dejar escapar $40.
        """
        await asyncio.sleep(2)  # wait for BUY fill
        tokens_original = trade["tokens"]
        tokens_remaining = tokens_original
        entry = trade["entry_ask"]
        tier_hit = set()  # which tiers already fired
        peak_value = cost_usd
        peak_ratio = 1.0

        # ── HOLD-TO-RESOLUTION MODE (v18) ──────────────────────────────────────
        # Tesis: en últimos HOLD_MIN_SECS segundos, si cheap_side sigue ≥ HOLD_MIN_PRICE,
        # el mercado implica ≥25% prob de win → EV hold (0.25×$1=$0.25) ≥ EV sell (neto slippage).
        # Cae el cap del T3 ($0.50) y capturamos el full $1 cuando se mantiene.
        # Se activa AUN si T1 ya firió — holdeamos los tokens_remaining al $1.
        HOLD_MIN_SECS   = 90     # solo en último 1.5 min
        HOLD_MIN_PRICE  = 0.25   # cheap_side sigue fuerte (25%+ implied)
        HOLD_ABORT_DROP = 0.40   # si cae 40% del lock → abortar, dumpear
        hold_mode       = False
        hold_lock_price = 0.0

        while time.time() < t.end_ts - 5 and tokens_remaining >= 5:
            try:
                cur = await get_clob_price(self.session, token_id, "buy")
                if cur is None or cur <= 0:
                    await asyncio.sleep(1)
                    continue
                current_value = tokens_remaining * cur
                cost_pct = cost_usd * (tokens_remaining / tokens_original)
                unrealized_pnl = current_value - cost_pct
                pnl_ratio = current_value / cost_pct if cost_pct > 0 else 0
                peak_ratio = max(peak_ratio, pnl_ratio)
                peak_value = max(peak_value, current_value + cost_usd - cost_pct)
                secs_left_now = t.end_ts - time.time()

                # ── HOLD-MODE GATE: late-window + cheap_side sigue strong
                # Activa incluso si TIER 1 ya firió — holdeamos los tokens remaining.
                if (not hold_mode
                    and secs_left_now < HOLD_MIN_SECS
                    and cur >= HOLD_MIN_PRICE):
                    hold_mode = True
                    hold_lock_price = cur
                    log.critical(
                        f"[MOTOR_C_HOLD_LOCK] {t.asset} cheap_side={trade['cheap_side']} "
                        f"cur=${cur:.3f} secs={secs_left_now:.0f} tokens={tokens_remaining:.0f} "
                        f"tiers_fired={sorted(tier_hit)} — holding to resolution"
                    )

                # En hold_mode: no ejecutar tiers. Solo auto-exit a $0.95+ o abort si revierte.
                if hold_mode:
                    if cur >= 0.95:
                        return
                    if cur < hold_lock_price * (1 - HOLD_ABORT_DROP):
                        sold = await self._market_sell(token_id, tokens_remaining)
                        if sold > 0:
                            log.critical(
                                f"[MOTOR_C_HOLD_ABORT] {t.asset} reversión fallida "
                                f"cur=${cur:.3f} lock=${hold_lock_price:.3f} — dumped"
                            )
                            return
                    await asyncio.sleep(1)
                    continue

                # TIER 1: SELL 50% when cur >= 2x entry (ASSURE PROFIT FAST)
                # ej: entry $0.05 → cur $0.10 → SELL 50% = ~$2.50 garantizado
                if 1 not in tier_hit and cur >= entry * 2.0:
                    sold = await self._market_sell(token_id, tokens_original * 0.50)
                    if sold > 0:
                        tier_hit.add(1)
                        tokens_remaining -= sold
                        log.critical(f"[MOTOR_C_T1] {t.asset} SELL 50% @ ~${cur:.3f} (2x entry={entry}) +${unrealized_pnl:.2f}")
                    else:
                        log.warning(f"[MOTOR_C_T1_FAIL] {t.asset} cur=${cur}")

                # TIER 2: SELL another 30% when cur >= 3x entry
                if 2 not in tier_hit and cur >= entry * 3.0:
                    sold = await self._market_sell(token_id, tokens_original * 0.30)
                    if sold > 0:
                        tier_hit.add(2)
                        tokens_remaining -= sold
                        log.critical(f"[MOTOR_C_T2] {t.asset} SELL 30% @ ~${cur:.3f} (3x) +${unrealized_pnl:.2f}")

                # TIER 3: final 20% when cur >= 5x or >= $0.50 absolute (lock in surprise)
                if 3 not in tier_hit and (cur >= entry * 5.0 or cur >= 0.50):
                    sold = await self._market_sell(token_id, tokens_remaining)
                    if sold > 0:
                        tier_hit.add(3)
                        log.critical(f"[MOTOR_C_T3] {t.asset} SELL ALL @ ~${cur:.3f} final tier +${unrealized_pnl:.2f}")
                        return

                # ABSOLUTE PROFIT TRIGGER: if unrealized_pnl ≥ $2 dump all (never lose $2+ profit)
                if 1 not in tier_hit and unrealized_pnl >= 2.0:
                    sold = await self._market_sell(token_id, tokens_remaining)
                    if sold > 0:
                        log.critical(f"[MOTOR_C_ABS] {t.asset} SELL ALL @ ~${cur:.3f} abs_profit=+${unrealized_pnl:.2f}")
                        return

                # TRAILING STOP: if price drops >30% from peak (after having been profitable)
                if peak_ratio >= 1.5 and pnl_ratio < peak_ratio * 0.7:
                    sold = await self._market_sell(token_id, tokens_remaining)
                    if sold > 0:
                        log.critical(f"[MOTOR_C_TRAIL] {t.asset} trail SELL @ ~${cur:.3f} peak_r={peak_ratio:.1f}x cur_r={pnl_ratio:.1f}x")
                        return

                # HARD STOP relaxed: hold unless BOTH value low AND T-<30s (late window)
                # Rationale: binary can go $0.01 → $1.00 in final minute. Don't dump early.
                secs_left_now = t.end_ts - time.time()
                if current_value <= cost_pct * 0.20 and secs_left_now < 30:
                    sold = await self._market_sell(token_id, tokens_remaining)
                    if sold > 0:
                        log.critical(f"[MOTOR_C_LATE_STOP] {t.asset} late-stop @ ~${cur:.3f} secs={secs_left_now:.0f}")
                        return

                # If at $0.95+ just let redeemer handle at $1.00
                if cur >= 0.95:
                    return

            except Exception as e:
                log.debug(f"monitor err: {e}")
            await asyncio.sleep(1)  # 1-second polling (was 2s)

        # ── v20 UNIFIED JOURNAL: UNA sola entry por trade con net_pnl agregado ──
        # revenue_acc se acumuló en _market_sell para cada tier exit.
        # Ahora computamos residual_value (si hay tokens sin vender) consultando resolución.
        market_slug   = trade.get("slug", token_id)
        stake_total   = trade["stake"]
        revenue_acc   = trade.get("revenue_acc", 0.0)
        tier_sells    = trade.get("tier_sells", 0)
        last_sell_px  = trade.get("last_sell_price", entry)
        residual_value = 0.0
        resolution_found = False
        cheap_won = False  # default; overwritten if market resolves
        note_status  = "tier_exit_only"   # todas las tokens vendidas via tiers

        async def _poll_resolution(max_iters: int):
            """Poll gamma until market shows outcomePrices. Returns (found, cheap_won)."""
            nonlocal residual_value, resolution_found, cheap_won, note_status
            for _ in range(max_iters):
                try:
                    j = await http_get(self.session, f"{GAMMA_API}/markets",
                                       params={"slug": t.slug, "closed": "true"})
                    if j and isinstance(j, list) and j and j[0].get("closed"):
                        ops = j[0].get("outcomePrices")
                        if isinstance(ops, str):
                            ops = json.loads(ops)
                        if ops and len(ops) >= 2:
                            yes_p = float(ops[0])
                            winner_up = yes_p >= 0.5
                            cheap_won = (
                                (trade["cheap_side"] == "YES" and winner_up) or
                                (trade["cheap_side"] == "NO" and not winner_up)
                            )
                            residual_value = tokens_remaining * (1.0 if cheap_won else 0.0)
                            resolution_found = True
                            return
                except Exception:
                    pass
                await asyncio.sleep(2)

        if tokens_remaining >= 5:
            # Hay tokens sin vender → poll resolución 90s
            note_status = "hold_expired_unresolved"
            await _poll_resolution(45)
            if resolution_found:
                note_status = "hold_resolved_win" if cheap_won else "hold_resolved_loss"
            # Si timeout, residual_value=0 (asumimos loss — baseline Motor C 8.7% resolution WR)
        else:
            # All tokens sold via tiers — still poll briefly to capture cheap_won for WR tracking
            secs_past_end = time.time() - t.end_ts
            poll_iters = max(1, min(20, int((90 - max(0.0, secs_past_end)) / 2)))
            await _poll_resolution(poll_iters)
            if resolution_found:
                note_status = "tier_exit_win" if cheap_won else "tier_exit_loss"

        # Entry consolidada: UN solo row por trade lifecycle
        total_revenue = revenue_acc + residual_value
        net_pnl = round(total_revenue - stake_total, 4)
        final_exit_price = (
            last_sell_px if tokens_remaining < 5 and tier_sells > 0 else
            (1.0 if residual_value > 0 else 0.0)
        )
        main_entry = {
            "ts":              time.time(),
            "leader":          "motor_c",
            "market_type":     "crypto_5m",
            "asset":           t.asset,   # "XRP", "BNB", etc. — needed for per-asset WR analysis
            "token_id":        token_id,
            "title":           market_slug,
            "entry_price":     entry,
            "exit_price":      final_exit_price,
            "size_usdc":       stake_total,
            "pnl":             net_pnl,
            "won":             net_pnl > 0,
            "p_win_estimated": 0.13,
            "strategy":        "MOTOR_C",
            "note":            note_status,
            "tier_sells":      tier_sells,
            "revenue_acc":     round(revenue_acc, 4),
            "residual_value":  round(residual_value, 4),
        }
        main_path = LOG_DIR / "journal.jsonl"
        with main_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(main_entry, default=str) + "\n")
        outcome = "WIN" if net_pnl > 0 else ("FLAT" if net_pnl == 0 else "LOSS")
        log.info(
            f"[MOTOR_C_TRADE_CLOSE] {t.asset} {outcome} net=${net_pnl:+.2f} "
            f"revenue=${total_revenue:.2f} stake=${stake_total:.2f} "
            f"tier_sells={tier_sells} residual_tokens={tokens_remaining:.0f} "
            f"note={note_status}"
        )
        # Write motor_c_resolve to motor_c_journal for timing analysis (always, resolution or not)
        # condition_id is required so _load_unresolved_from_journal can deduplicate on restart.
        append_journal({
            "event":                "motor_c_resolve",
            "ts":                   time.time(),
            "slug":                 trade.get("slug", market_slug),
            "condition_id":         trade.get("condition_id", ""),
            "asset":                t.asset,
            "secs_to_end_at_entry": trade.get("secs_to_end_at_entry"),
            "entry_ask":            entry,
            "cheap_side":           trade.get("cheap_side"),
            "cheap_won":            cheap_won if resolution_found else None,
            "pnl":                  net_pnl,
            "mode":                 "LIVE",
            "resolution_found":     resolution_found,
            "note":                 note_status,
        })
        t.resolved = True  # prevent _resolver_loop from double-logging

        # ── Telegram notificación de resultado ───────────────────────────────
        if LIVE_MODE and self.session:
            if cheap_won:
                roi = (net_pnl / trade.get("stake", 1.0)) * 100
                asyncio.create_task(tg_notify(
                    self.session,
                    f"✅ <b>Motor C WIN</b> — {t.asset}\n"
                    f"Entrada: ${entry:.4f}  |  PnL: <b>+${net_pnl:.2f}</b> ({roi:.0f}% ROI)\n"
                    f"Hoy: W={self.live_wins}/L={self.live_losses} pnl=${self.live_pnl:+.2f}"
                ))
            elif resolution_found:
                asyncio.create_task(tg_notify(
                    self.session,
                    f"❌ <b>Motor C LOSS</b> — {t.asset}\n"
                    f"Entrada: ${entry:.4f}  |  PnL: ${net_pnl:.2f}\n"
                    f"Hoy: W={self.live_wins}/L={self.live_losses} pnl=${self.live_pnl:+.2f}"
                ))

    async def _market_sell(self, token_id: str, qty_target: float) -> float:
        """
        Immediate SELL using FOK/FAK at best bid.
        Returns tokens actually sold (0 if failed).
        Also writes journal entry to close the position in the dashboard.
        BUG FIX: GTC TP orders may have consumed some tokens before FAK fires.
        On 'not enough balance' error, extract actual balance and retry.
        """
        qty = round(qty_target, 2)
        if qty < 5:
            return 0.0
        try:
            # Get best bid aggressively
            book = self.live_client.get_order_book(token_id)
            best_bid = 0.01
            if book and hasattr(book, 'bids') and book.bids:
                bid_prices = sorted([float(b.price) for b in book.bids if float(b.size) > 0], reverse=True)
                if bid_prices:
                    best_bid = bid_prices[0]
            if best_bid <= 0.01:
                return 0.0
            sell_price = round(best_bid, 2)
            from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

            def _try_sell(sell_qty):
                sell_qty = round(sell_qty, 2)
                if sell_qty < 5:
                    return None
                try:
                    neg = self.live_client.get_neg_risk(token_id=token_id)
                except:
                    neg = True
                args = OrderArgs(price=sell_price, size=sell_qty, side="SELL", token_id=token_id)
                opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)
                signed = self.live_client.create_order(args, options=opts)
                return self.live_client.post_order(signed, OrderType.FAK)

            resp = _try_sell(qty)
            if resp is None:
                return 0.0

            # Retry with actual available balance if "not enough balance"
            if not resp.get("success"):
                err_str = str(resp)
                import re
                m = re.search(r'balance:\s*(\d+)', err_str)
                if m:
                    actual_balance = float(m.group(1)) / 1e6  # 6-decimal precision
                    if actual_balance >= 5:
                        log.warning(f"[MOTOR_C_SELL_RETRY] balance={actual_balance:.1f} < req={qty:.1f}, retrying with actual")
                        resp = _try_sell(actual_balance)
                        qty = actual_balance

            if resp and resp.get("success"):
                cash_in = qty * sell_price
                # Look up original trade metadata to get the market slug/title
                trade_meta = next(
                    (t for t in self.live_orders.values()
                     if t.get("cheap_token") == token_id or t.get("target_token") == token_id),
                    {}
                )
                # v20 FIX: Acumular revenue en trade_meta en vez de journalear por-sell.
                # Esto evita que 1 trade cuente como múltiples entries (T1 + residual = 2 trades).
                # Journal consolidado se escribe al FINAL en _monitor_live_position.
                trade_meta["revenue_acc"] = trade_meta.get("revenue_acc", 0.0) + cash_in
                trade_meta["last_sell_price"] = sell_price
                trade_meta["tier_sells"] = trade_meta.get("tier_sells", 0) + 1
                return qty
            return 0.0
        except Exception as e:
            err_str = str(e)
            # Try to extract actual balance and retry
            import re
            m = re.search(r'balance:\s*(\d+)', err_str)
            if m:
                actual_balance = float(m.group(1)) / 1e6
                if actual_balance >= 5:
                    log.warning(f"[MOTOR_C_SELL_RETRY] err balance={actual_balance:.1f}, retrying")
                    return await self._market_sell(token_id, actual_balance)
            log.error(f"[MOTOR_C_MARKET_SELL_ERR] {e}")
            return 0.0

    async def _place_live_tps(self, t, trade, total_size, entry_price):
        """Place 2 limit SELLs aggressive: 60% at 1.5x, 25% at 2.5x. Hold 15% lottery."""
        # Wait 3s for the BUY to fill
        await asyncio.sleep(3)
        try:
            from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions
            import math
            token = trade["cheap_token"]
            # TP1: 60% at 1.5x entry (fast profit capture)
            tp1_price_raw = entry_price * TP1_MULT
            tp1_price = round(tp1_price_raw, 2)
            # Ensure at least 1 cent above entry
            if tp1_price <= entry_price:
                tp1_price = round(entry_price + 0.01, 2)
            # CLOB tick alignment
            P1_cents = round(tp1_price * 100)
            if P1_cents > 0 and P1_cents < 100:  # < $1.00
                tp1_size = round(total_size * TP1_FRAC, 2)
                if tp1_size >= 5:
                    try:
                        tp1_args = OrderArgs(price=tp1_price, size=tp1_size, side="SELL", token_id=token)
                        try:
                            neg = self.live_client.get_neg_risk(token_id=token)
                        except Exception:
                            neg = True
                        tick_str = "0.01"
                        opts = PartialCreateOrderOptions(tick_size=tick_str, neg_risk=neg)
                        signed = self.live_client.create_order(tp1_args, options=opts)
                        resp = self.live_client.post_order(signed, OrderType.GTC)
                        if resp.get("success"):
                            log.critical(f"[MOTOR_C_TP1] {t.asset} SELL {tp1_size}@${tp1_price} order={str(resp.get('orderID',''))[:12]}")
                        else:
                            log.warning(f"[MOTOR_C_TP1_REJECT] {resp}")
                    except Exception as e:
                        log.warning(f"[MOTOR_C_TP1_ERR] {e}")

            # TP2: 25% at 2.5x entry (second layer)
            tp2_price_raw = entry_price * TP2_MULT
            tp2_price = round(tp2_price_raw, 2)
            if tp2_price <= tp1_price:
                tp2_price = round(tp1_price + 0.01, 2)
            P2_cents = round(tp2_price * 100)
            if P2_cents > 0 and P2_cents < 100:
                tp2_size = round(total_size * TP2_FRAC, 2)
                if tp2_size >= 5:
                    try:
                        tp2_args = OrderArgs(price=tp2_price, size=tp2_size, side="SELL", token_id=token)
                        try:
                            neg = self.live_client.get_neg_risk(token_id=token)
                        except Exception:
                            neg = True
                        opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)
                        signed = self.live_client.create_order(tp2_args, options=opts)
                        resp = self.live_client.post_order(signed, OrderType.GTC)
                        if resp.get("success"):
                            log.critical(f"[MOTOR_C_TP2] {t.asset} SELL {tp2_size}@${tp2_price} order={str(resp.get('orderID',''))[:12]}")
                        else:
                            log.warning(f"[MOTOR_C_TP2_REJECT] {resp}")
                    except Exception as e:
                        log.warning(f"[MOTOR_C_TP2_ERR] {e}")
        except Exception as e:
            log.error(f"[MOTOR_C_TP_ERROR] {e}")

    async def _resolver_loop(self):
        """Check resolved markets, compute final P&L."""
        while True:
            try:
                now = time.time()
                targets = [
                    t for t in self.tracked.values()
                    if t.paper_trade and not t.resolved and t.end_ts < now - 30
                ]
                for t in targets:
                    j = await http_get(self.session, f"{GAMMA_API}/markets",
                                       params={"slug": t.slug, "closed": "true"})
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
                    trade = t.paper_trade
                    cheap_won = (
                        (trade["cheap_side"] == "YES" and winner_up) or
                        (trade["cheap_side"] == "NO" and not winner_up)
                    )
                    # Simplified paper P&L — assume TPs hit at 50% probability
                    # (real would need trajectory data; here we use lottery-only resolution)
                    ask = trade["entry_ask"]
                    stake = trade["stake"]
                    tokens = trade["tokens"]
                    fee = 0.072 * ask * (1 - ask) * stake
                    if cheap_won:
                        # Lottery hit — all tokens pay $1
                        payoff = tokens * (1 - ask) - fee
                        self.paper_wins += 1
                    else:
                        # Lottery missed — tokens to $0 (but assume TPs captured ~30% via historical bounce %)
                        # Conservative: assume TP1 captured 15% of trades × 40% tokens at 2x = small positive offset
                        tp_captured = 0.15 * (tokens * TP1_FRAC * (TP1_MULT - 1) * ask)
                        payoff = -stake + tp_captured - fee
                        self.paper_losses += 1
                    self.paper_pnl += payoff
                    t.resolved = True
                    trade["resolved"] = True
                    trade["cheap_won"] = cheap_won
                    trade["payoff"] = payoff
                    append_journal({
                        "event":                "motor_c_resolve",
                        "ts":                   time.time(),
                        "slug":                 t.slug,
                        "condition_id":         trade.get("condition_id", t.condition_id),
                        "asset":                t.asset,
                        "secs_to_end_at_entry": trade.get("secs_to_end_at_entry"),
                        "entry_ask":            trade.get("entry_ask"),
                        "cheap_side":           trade.get("cheap_side"),
                        "cheap_won":            cheap_won,
                        "pnl":                  round(payoff, 4),
                        "mode":                 trade.get("mode", "paper"),
                        "resolution_found":     True,
                    })
                    log.info(
                        f"[MOTOR_C_RESOLVE] {t.asset} cheap_side={trade['cheap_side']} "
                        f"{'WIN' if cheap_won else 'LOSS'} pnl=${payoff:+.3f} total_pnl=${self.paper_pnl:+.2f}"
                    )
                    # Notificar solo trades LIVE recientes (no el backlog histórico)
                    if LIVE_MODE and self.session and trade.get("mode") == "LIVE":
                        sign = "✅ WIN" if cheap_won else "❌ LOSS"
                        asyncio.create_task(tg_notify(
                            self.session,
                            f"{sign} <b>Motor C</b> — {t.asset} {trade['cheap_side']}\n"
                            f"Entrada: ${trade.get('entry_ask', 0):.4f}  |  PnL: ${payoff:+.2f}\n"
                            f"Hoy LIVE: W={self.live_wins}/L={self.live_losses} pnl=${self.live_pnl:+.2f}"
                        ))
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
                    f" | LIVE trades={self.live_trades} open={self.live_open_count} "
                    f"W={self.live_wins}/L={self.live_losses} pnl=${self.live_pnl:+.2f} kill={self.live_kill}"
                )
            log.info(
                f"[STATS] tracked={len(self.tracked)} | signals={self.signals_seen} "
                f"gated={self.wr_gate_blocked} entropy_paused={self.entropy_blocked} | "
                f"papers={self.paper_trades} resolved={n} W={self.paper_wins}/L={self.paper_losses} "
                f"WR={wr:.1f}% pnl=${self.paper_pnl:+.2f} EV=${ev:+.3f}{live_line}"
            )


async def main():
    s = MotorCWhipsaw()
    try:
        await s.start()
    finally:
        if s.session:
            await s.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("[MOTOR_C] stopped by user")
