"""
WeeklyCryptoTrader — Edge-based trading for weekly/daily crypto price prediction markets.

Strategy: fundamental price-vs-target edge + log-normal probability + EV check.
  - "Will BTC be above $X on DATE?" → YES if BTC already significantly above X
  - "Will ETH dip to $X?" → NO if ETH far above X (requires 15%+ buffer)
  - "Will ETH be above $X on DATE?" → YES/NO based on current vs target

Markets: Polymarket weekly/daily price prediction markets (3-14 day horizon)
Data source: Binance REST API (spot price)
Budget: $20 USDC total, max $5.00/trade, max 4 open positions

Version: v2 (2026-04-13)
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
try:
    from engine.modules.ml_crypto_predictor import get_predictor as _get_ml_predictor
    _ML_AVAILABLE = True
except Exception:
    _ML_AVAILABLE = False

# TG_STATE integration: push positions so /positions shows WeeklyCrypto trades
try:
    from engine.modules.tg_commands import TG_STATE as _TG_STATE
    _TG_OK = True
except Exception:
    _TG_OK = False
    _TG_STATE: dict = {"open_positions": {}}

ML_PROB_THRESHOLD = 0.60   # combined signal: ML must agree >= 60% to trade

BUY = "BUY"

# ── Config ─────────────────────────────────────────────────────────────────────
BUDGET_USDC     = 80.0      # v2.1: 60→80 — único modelo con 100% WR live (15 trades)
MAX_TRADE_USDC  = 5.00      # max per single trade (tope máximo)
SCAN_INTERVAL_S = 300       # scan every 5 minutes
MAX_OPEN_POS    = 8         # v2.1: 4→8 — $80 budget con $1.50-$5 stake cabe 8 posiciones
FEE_RATE        = 0.072     # Crypto taker fee (doc oficial Polymarket: 7.2%)
MIN_EV_USDC     = 0.05      # v2.2: 0.10→0.05 — umbral anterior bloqueaba oportunidades con EV$0.01-0.09 (2026-04-21)

GAMMA_API   = "https://gamma-api.polymarket.com"
CLOB_API    = "https://clob.polymarket.com"
BINANCE_API = "https://api.binance.com/api/v3/ticker/price"

# Ask price must be in this range to trade
ASK_MIN = 0.40   # antes 0.55 — permitir mercados con más upside
ASK_MAX = 0.84   # antes 0.92 — a p>0.84, break-even WR>84%, muy difícil

# Minimum days to expiry to consider a market
MIN_DAYS_TO_EXPIRY = 0.25   # 6 hours expressed as days
MAX_DAYS_TO_EXPIRY = 31.0   # expanded from 14 → 31 to catch monthly events (~May 1 end date)

# Persistence file for dedup state (survives restarts)
_STATE_FILE = "logs/weekly_crypto_state.json"

# LIVE desde 2026-04-21. 4 paper trades previos: 4/4 WIN (ETH>$2300, XRP>$0.90, BTC>$74k x2).
# Usuario autorizó go-live explícitamente. MIN_EV=$0.05, MAX_TRADE=$5, BUDGET=$80, ASK_MAX=0.84.
_WEEKLY_CRYPTO_PAPER_LOCKED = False  # 2026-04-23 15:xx: usuario activa LIVE con budget $5 de reserva | min EV 7% filtro nativo

# Historical daily volatility per asset
_DAILY_VOL: dict[str, float] = {"BTC": 0.030, "ETH": 0.035, "SOL": 0.050, "XRP": 0.045}  # v2.2: calibrado a ATR histórico real (BTC 2.8-3.5%/día)

# Regex patterns for question parsing
_RE_DOLLAR_AMOUNT = re.compile(r'\$([0-9,]+(?:\.[0-9]+)?)')

# ── Market question patterns ──────────────────────────────────────────────────
# Each entry: (regex_pattern, asset, market_type)
# market_type: "above_x" | "dip_to_x" | "reach_x" | "below_x"
_MARKET_PATTERNS = [
    # "Will the price of Bitcoin be above $X on DATE?"
    (re.compile(r'will (?:the price of )?bitcoin be above \$', re.I), "BTC", "above_x"),
    # "Will Bitcoin be above $X on DATE?"
    (re.compile(r'will bitcoin be above \$', re.I), "BTC", "above_x"),
    # "Will BTC be above $X on DATE?"
    (re.compile(r'will btc be above \$', re.I), "BTC", "above_x"),
    # "Will the price of Ethereum be above $X on DATE?"
    (re.compile(r'will (?:the price of )?ethereum be above \$', re.I), "ETH", "above_x"),
    # "Will Ethereum be above $X on DATE?"
    (re.compile(r'will ethereum be above \$', re.I), "ETH", "above_x"),
    # "Will ETH be above $X on DATE?"
    (re.compile(r'will eth be above \$', re.I), "ETH", "above_x"),
    # "Will Ethereum dip to $X?"
    (re.compile(r'will ethereum dip to \$', re.I), "ETH", "dip_to_x"),
    # "Will ETH dip to $X?"
    (re.compile(r'will eth dip to \$', re.I), "ETH", "dip_to_x"),
    # "Will Ethereum reach $X?"
    (re.compile(r'will ethereum reach \$', re.I), "ETH", "reach_x"),
    # "Will ETH reach $X?"
    (re.compile(r'will eth reach \$', re.I), "ETH", "reach_x"),
    # "Will Bitcoin dip to $X?"
    (re.compile(r'will bitcoin dip to \$', re.I), "BTC", "dip_to_x"),
    # "Will BTC dip to $X?"
    (re.compile(r'will btc dip to \$', re.I), "BTC", "dip_to_x"),
    # "Will Bitcoin reach $X?"
    (re.compile(r'will bitcoin reach \$', re.I), "BTC", "reach_x"),
    # "Will BTC reach $X?"
    (re.compile(r'will btc reach \$', re.I), "BTC", "reach_x"),
    # "Will Ethereum drop below $X?"
    (re.compile(r'will ethereum (?:drop |fall )?below \$', re.I), "ETH", "below_x"),
    # "Will Bitcoin drop below $X?"
    (re.compile(r'will bitcoin (?:drop |fall )?below \$', re.I), "BTC", "below_x"),
    # "Will Bitcoin be below $X?"
    (re.compile(r'will (?:the price of )?bitcoin be below \$', re.I), "BTC", "below_x"),
    # "Will Ethereum be below $X?"
    (re.compile(r'will (?:the price of )?ethereum be below \$', re.I), "ETH", "below_x"),
    # SOL patterns
    (re.compile(r'will (?:the price of )?solana be above \$', re.I), "SOL", "above_x"),
    (re.compile(r'will sol be above \$', re.I), "SOL", "above_x"),
    (re.compile(r'will solana reach \$', re.I), "SOL", "reach_x"),
    (re.compile(r'will sol reach \$', re.I), "SOL", "reach_x"),
    (re.compile(r'will solana (?:drop |fall )?below \$', re.I), "SOL", "below_x"),
    (re.compile(r'will (?:the price of )?solana be below \$', re.I), "SOL", "below_x"),
    (re.compile(r'will solana dip to \$', re.I), "SOL", "dip_to_x"),
    (re.compile(r'will sol dip to \$', re.I), "SOL", "dip_to_x"),
    # XRP patterns — OPT-G 2026-04-16: añadido XRP (3 mercados activos en vol-500)
    (re.compile(r'will (?:the price of )?xrp be above \$', re.I), "XRP", "above_x"),
    (re.compile(r'will xrp be above \$', re.I), "XRP", "above_x"),
    (re.compile(r'will (?:the price of )?ripple be above \$', re.I), "XRP", "above_x"),
    (re.compile(r'will xrp reach \$', re.I), "XRP", "reach_x"),
    (re.compile(r'will xrp (?:drop |fall )?below \$', re.I), "XRP", "below_x"),
    (re.compile(r'will (?:the price of )?xrp be below \$', re.I), "XRP", "below_x"),
    (re.compile(r'will xrp dip to \$', re.I), "XRP", "dip_to_x"),
    # ── OPT-03 2026-04-19: short-ticker variants missing — causa no_pattern en 503/525 mkts ──
    # BTC short-ticker: "be below" y "drop/fall below"
    (re.compile(r'will btc (?:drop |fall )?below \$', re.I), "BTC", "below_x"),
    (re.compile(r'will btc be below \$', re.I), "BTC", "below_x"),
    # ETH short-ticker: "be below" y "drop/fall below"
    (re.compile(r'will eth (?:drop |fall )?below \$', re.I), "ETH", "below_x"),
    (re.compile(r'will eth be below \$', re.I), "ETH", "below_x"),
    # SOL short-ticker: "be below" y "drop/fall below"
    (re.compile(r'will sol (?:drop |fall )?below \$', re.I), "SOL", "below_x"),
    (re.compile(r'will sol be below \$', re.I), "SOL", "below_x"),
    # "hit" variants (sinónimo de reach) — comunes en Polymarket
    (re.compile(r'will (?:bitcoin|btc) hit \$', re.I), "BTC", "reach_x"),
    (re.compile(r'will (?:ethereum|eth) hit \$', re.I), "ETH", "reach_x"),
    (re.compile(r'will (?:solana|sol) hit \$', re.I), "SOL", "reach_x"),
    (re.compile(r'will (?:xrp|ripple) hit \$', re.I), "XRP", "reach_x"),
    # "exceed" / "surpass" variants
    (re.compile(r'will (?:bitcoin|btc) (?:exceed|surpass|break) \$', re.I), "BTC", "above_x"),
    (re.compile(r'will (?:ethereum|eth) (?:exceed|surpass|break) \$', re.I), "ETH", "above_x"),
    (re.compile(r'will (?:solana|sol) (?:exceed|surpass|break) \$', re.I), "SOL", "above_x"),
    (re.compile(r'will (?:xrp|ripple) (?:exceed|surpass|break) \$', re.I), "XRP", "above_x"),
    # "close above/below" variants
    (re.compile(r'will (?:bitcoin|btc) close (?:above|over) \$', re.I), "BTC", "above_x"),
    (re.compile(r'will (?:bitcoin|btc) close (?:below|under) \$', re.I), "BTC", "below_x"),
    (re.compile(r'will (?:ethereum|eth) close (?:above|over) \$', re.I), "ETH", "above_x"),
    (re.compile(r'will (?:ethereum|eth) close (?:below|under) \$', re.I), "ETH", "below_x"),
    (re.compile(r'will (?:solana|sol) close (?:above|over) \$', re.I), "SOL", "above_x"),
    (re.compile(r'will (?:xrp|ripple) close (?:above|over) \$', re.I), "XRP", "above_x"),
    # "end above/below" variants
    (re.compile(r'will (?:bitcoin|btc) end (?:above|over|at or above) \$', re.I), "BTC", "above_x"),
    (re.compile(r'will (?:bitcoin|btc) end (?:below|under) \$', re.I), "BTC", "below_x"),
    (re.compile(r'will (?:ethereum|eth) end (?:above|over) \$', re.I), "ETH", "above_x"),
    (re.compile(r'will (?:solana|sol) end (?:above|over) \$', re.I), "SOL", "above_x"),
]


def _parse_target_price(question: str) -> Optional[float]:
    """Extract the first dollar amount from a market question."""
    m = _RE_DOLLAR_AMOUNT.search(question)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _classify_question(question: str) -> Optional[tuple[str, str, float]]:
    """
    Returns (asset, market_type, target_price) or None if no pattern matches.
    market_type: "above_x" | "dip_to_x" | "reach_x" | "below_x"
    """
    for pattern, asset, mtype in _MARKET_PATTERNS:
        if pattern.search(question):
            target = _parse_target_price(question)
            if target is not None and target > 0:
                return (asset, mtype, target)
    return None


def _fundamental_prob(
    asset: str,
    market_type: str,
    current_price: float,
    target_price: float,
    days_remaining: float,
) -> float:
    """
    Estima P(resolución YES) usando distribución log-normal.
    Para market_type='above_x': P(S_T > X) = N(d2)
    donde d2 = (ln(S/X) - σ²T/2) / (σ√T)
    Asumimos μ=0 (drift neutro para predicción binaria).
    """
    sigma = _DAILY_VOL.get(asset, 0.025)
    if days_remaining <= 0 or target_price <= 0 or current_price <= 0:
        return 0.5

    T = max(days_remaining, 0.01)
    log_ratio = math.log(current_price / target_price)
    sigma_T = sigma * math.sqrt(T)

    # d2 = (ln(S/X) - σ²T/2) / (σ√T)
    d2 = (log_ratio - 0.5 * sigma**2 * T) / sigma_T

    # Aproximación N(d2) = 0.5 * (1 + erf(d2/√2))
    prob = 0.5 * (1.0 + math.erf(d2 / math.sqrt(2)))

    if market_type in ("above_x", "reach_x") and log_ratio > 0:
        return prob          # P(S_T > X) con S > X actualmente
    elif market_type in ("dip_to_x", "below_x") and log_ratio < 0:
        return prob          # P(S_T < X) con S < X actualmente
    elif market_type in ("dip_to_x", "below_x"):
        return 1.0 - prob   # P(S_T < X) con S > X actualmente
    else:
        return 1.0 - prob   # market_type="above_x" pero S < X


def _calc_ev(fundamental_prob: float, ask: float, stake: float) -> float:
    """EV = prob × (1/ask - 1) × (1 - fee) × stake - (1-prob) × stake"""
    # Formula real: fee = stake × feeRate × (1-ask)  →  win_return = 1/ask - 1 - feeRate×(1-ask)
    win_return = (1.0 / ask - 1.0) - FEE_RATE * (1.0 - ask)
    return stake * (fundamental_prob * win_return - (1.0 - fundamental_prob))


def _min_edge_for_days(days: float) -> float:
    """
    Más días = más incertidumbre = más edge requerido.
    Calibrado a backtest histórico (2026-04-15):
    - 8/9 señales bloqueadas resultaron ganadoras → umbrales eran demasiado conservadores.
    - BTC/ETH con 2-4% sobre target tienen ~65-75% prob log-normal de mantenerse.
    - Reducidos de 4/6/10% → 2/4/7%.
    """
    if days <= 1.0:
        return 0.02   # 2% basta para mercados de 1 día (sin cambio)
    if days <= 3.0:
        return 0.02   # bajado de 4% → 2% (BTC con 2% gap sobre 3d tiene ~65% prob)
    if days <= 7.0:
        return 0.04   # bajado de 6% → 4% (1 semana, sigma_T≈6%, 4% gap = 64% prob)
    return 0.07       # bajado de 10% → 7% (>1 semana, más riesgo)


def _stake_for_edge(fundamental_prob: float, ask: float) -> float:
    """Mayor probabilidad fundamental = mayor stake."""
    if fundamental_prob >= 0.95:
        return 5.00
    if fundamental_prob >= 0.90:
        return 3.50
    if fundamental_prob >= 0.85:
        return 2.50
    return 1.50


class WeeklyCryptoTrader:
    """
    Trades weekly/daily crypto price prediction markets on Polymarket.
    Uses fundamental price-vs-target edge + log-normal vol-adjusted probability
    + explicit EV check before execution.

    Constructor: __init__(self, client: ClobClient, bankroll: float)
    """

    def __init__(self, client: ClobClient, bankroll: float):
        self.client   = client
        self.bankroll = bankroll

        self._deployed_usdc: float = 0.0
        self._open_positions: dict[str, dict] = {}    # token_id -> pos info
        self._traded_markets: dict[str, float] = {}   # question -> timestamp

        self._session: Optional[aiohttp.ClientSession] = None
        self._ml = _get_ml_predictor() if _ML_AVAILABLE else None

        # Load persisted dedup state (survives restarts)
        self._load_state()

        logging.info(
            f"[WEEKLY_CRYPTO] Iniciado v2.1 | Budget=${BUDGET_USDC} "
            f"| MaxTrade=${MAX_TRADE_USDC} | MaxPos={MAX_OPEN_POS} "
            f"| MinEdge=adaptativo | EV>${MIN_EV_USDC} "
            f"| ML={'ON' if self._ml else 'OFF→fund_prob>=0.72'}"
        )

    # ── State persistence ─────────────────────────────────────────────────────

    def _load_state(self) -> None:
        """Cargar mercados ya tradiados del disco (sobrevive reinicios)."""
        try:
            with open(_STATE_FILE) as f:
                data = json.load(f)
            # Solo cargar trades de las últimas 24h (dedup activo solo 1 día)
            cutoff = time.time() - 86400
            self._traded_markets = {
                k: v for k, v in data.get("traded", {}).items()
                if v > cutoff
            }
            logging.info(
                f"[WEEKLY_CRYPTO] Estado cargado: "
                f"{len(self._traded_markets)} mercados recientes"
            )
        except (FileNotFoundError, json.JSONDecodeError):
            self._traded_markets = {}

    def _save_state(self) -> None:
        """Persistir mercados tradiados al disco."""
        try:
            os.makedirs("logs", exist_ok=True)
            existing: dict[str, float] = {}
            try:
                with open(_STATE_FILE) as f:
                    existing = json.load(f).get("traded", {})
            except Exception:
                pass
            now = time.time()
            for m, ts in self._traded_markets.items():
                existing[m] = existing.get(m, ts)
            with open(_STATE_FILE, "w") as f:
                json.dump({"traded": existing, "updated": now}, f, indent=2)
        except Exception as e:
            logging.warning(f"[WEEKLY_CRYPTO] save_state error: {e}")

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def run(self) -> None:
        """Main loop: scan and trade every SCAN_INTERVAL_S seconds."""
        # Start ML predictor in background (non-blocking; if it fails, trading continues)
        if self._ml is not None:
            asyncio.create_task(self._run_ml())

        while True:
            try:
                await self._scan_and_trade()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"[WEEKLY_CRYPTO] run() error: {e}", exc_info=True)
            await asyncio.sleep(SCAN_INTERVAL_S)

    async def _run_ml(self) -> None:
        """Background task: lifecycle for ML predictor."""
        try:
            await self._ml.run()
        except Exception as e:
            logging.warning(f"[WEEKLY_CRYPTO] ML predictor error: {e}")

    # ── HTTP session ──────────────────────────────────────────────────────────

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── Price feed ────────────────────────────────────────────────────────────

    async def _get_prices(self) -> Optional[dict[str, float]]:
        """Fetch current BTC, ETH, and SOL spot prices from Binance."""
        session = await self._get_session()
        try:
            prices: dict[str, float] = {}
            for asset, symbol in [("BTC", "BTCUSDT"), ("ETH", "ETHUSDT"), ("SOL", "SOLUSDT"), ("XRP", "XRPUSDT")]:  # OPT-G
                async with session.get(
                    BINANCE_API,
                    params={"symbol": symbol},
                    timeout=aiohttp.ClientTimeout(total=6),
                ) as r:
                    if r.status != 200:
                        logging.warning(
                            f"[WEEKLY_CRYPTO] Binance {symbol} HTTP {r.status}"
                        )
                        return None
                    data = await r.json()
                prices[asset] = float(data["price"])
            return prices
        except Exception as e:
            logging.warning(f"[WEEKLY_CRYPTO] _get_prices error: {e}")
            return None

    # ── Market scanning ───────────────────────────────────────────────────────

    async def _find_markets(self) -> list[dict]:
        """
        v4: Volume scan + events endpoint in parallel.
        NOTE: Gamma API ignores keyword params (question/search) — they return generic
        results unrelated to the query. Removed 23-request keyword loop.
        Instead: top-500 by volume + paginated events scan (400 events) covers all
        relevant markets including monthly/annual BTC/ETH/SOL price target events.
        """
        session = await self._get_session()

        vol_task    = self._fetch_markets_volume(session)
        events_task = self._fetch_btc_monthly_events(session)

        vol_results, evt_results = await asyncio.gather(
            vol_task, events_task, return_exceptions=True
        )

        # Merge and deduplicate by market id
        all_markets: dict[str, dict] = {}
        total_raw = 0
        for r in (vol_results, evt_results):
            if isinstance(r, list):
                total_raw += len(r)
                for m in r:
                    mid = m.get("id") or m.get("conditionId") or ""
                    if mid:
                        all_markets[mid] = m

        logging.info(
            f"[WEEKLY_CRYPTO] _find_markets: {total_raw} raw → "
            f"{len(all_markets)} unique (vol=500 + events=400)"
        )
        return self._filter_candidates(list(all_markets.values()))


    async def _fetch_markets_volume(self, session: aiohttp.ClientSession) -> list[dict]:
        """Fetch top markets by volume (existing behavior, kept as baseline)."""
        try:
            async with session.get(
                f"{GAMMA_API}/markets",
                params={"active": "true", "closed": "false", "limit": "500",
                        "order": "volume", "ascending": "false"},
                timeout=aiohttp.ClientTimeout(total=12),
            ) as r:
                if r.status == 200:
                    return await r.json()
                logging.warning(f"[WEEKLY_CRYPTO] _fetch_markets_volume HTTP {r.status}")
        except Exception as e:
            logging.warning(f"[WEEKLY_CRYPTO] _fetch_markets_volume error: {e}")
        return []

    async def _fetch_btc_monthly_events(self, session: aiohttp.ClientSession) -> list[dict]:
        """
        Find BTC/ETH/SOL price target events (negRisk groups) — monthly AND annual.
        Fetches events WITHOUT active/closed filter at the event level because annual
        event groups (e.g. 'What price will Bitcoin hit in 2026?') are not individually
        marked active even though their sub-markets are. Filter at the sub-market level.
        Paginates to 400 events (monthly April event is ~rank 213 by volume).
        """
        try:
            _CRYPTO_KEYWORDS = ("bitcoin", "btc", "ethereum", "eth", "solana", "sol", "xrp", "ripple")  # OPT-G
            all_events: list[dict] = []

            # Paginate: fetch up to 400 events ordered by volume
            # The April 2026 monthly event is at rank ~213, so page 2 is needed
            for offset in (0, 200):
                async with session.get(
                    f"{GAMMA_API}/events",
                    params={
                        "limit": "200",
                        "offset": str(offset),
                        "order": "volume",
                        "ascending": "false",
                    },
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as r:
                    if r.status != 200:
                        logging.debug(
                            f"[WEEKLY_CRYPTO] events page offset={offset} HTTP {r.status}"
                        )
                        break
                    page = await r.json()
                all_events.extend(page)
                if len(page) < 200:
                    break  # last page

            markets: list[dict] = []
            n_events_matched = 0
            for evt in all_events:
                title = (evt.get("title") or "").lower()
                if any(k in title for k in _CRYPTO_KEYWORDS):
                    n_events_matched += 1
                    for m in (evt.get("markets") or []):
                        # Only include sub-markets that are individually active
                        if m.get("active") and not m.get("closed"):
                            markets.append(m)

            logging.info(
                f"[WEEKLY_CRYPTO] events scan: {len(all_events)} events, "
                f"{n_events_matched} crypto → {len(markets)} active sub-markets"
            )
            return markets
        except Exception as e:
            logging.warning(f"[WEEKLY_CRYPTO] _fetch_btc_monthly_events error: {e}")
            return []

    def _filter_candidates(self, markets: list[dict]) -> list[dict]:
        """
        Parse and filter raw Gamma market dicts into typed candidate dicts.
        Applies: pattern match, token validation, date range, ASK range pre-filter.
        """
        now_ts = time.time()
        candidates: list[dict] = []

        n_no_question   = 0
        n_no_pattern    = 0
        n_no_tokens     = 0
        n_no_date       = 0
        n_days_range    = 0
        n_price_filter  = 0

        for m in markets:
            question = (m.get("question") or m.get("title") or "").strip()
            if not question:
                n_no_question += 1
                continue

            # Pattern match
            classification = _classify_question(question)
            if classification is None:
                n_no_pattern += 1
                continue

            asset, market_type, target_price = classification

            # Parse token IDs
            tokens = m.get("clobTokenIds") or []
            if isinstance(tokens, str):
                try:
                    tokens = json.loads(tokens)
                except Exception:
                    tokens = []
            if len(tokens) < 2:
                tokens = m.get("clob_token_ids") or []
                if isinstance(tokens, str):
                    try:
                        tokens = json.loads(tokens)
                    except Exception:
                        tokens = []
            if len(tokens) < 2:
                n_no_tokens += 1
                continue

            # Parse end date
            end_str = (
                m.get("endDateIso")
                or m.get("end_date_iso")
                or m.get("endDate")
                or ""
            )
            end_ts = 0.0
            if end_str:
                try:
                    end_ts = datetime.fromisoformat(
                        str(end_str).replace("Z", "+00:00")
                    ).timestamp()
                except Exception:
                    end_ts = 0.0
            if end_ts == 0.0:
                try:
                    end_ts = float(m.get("end_date") or m.get("endDateTs") or 0)
                except Exception:
                    end_ts = 0.0
            if end_ts == 0.0:
                n_no_date += 1
                continue

            days_remaining = (end_ts - now_ts) / 86400.0
            if days_remaining < MIN_DAYS_TO_EXPIRY or days_remaining > MAX_DAYS_TO_EXPIRY:
                n_days_range += 1
                continue

            # Parse outcomePrices from Gamma for pre-filtering and fallback
            outcome_prices = m.get("outcomePrices") or m.get("outcome_prices") or []
            if isinstance(outcome_prices, str):
                try:
                    outcome_prices = json.loads(outcome_prices)
                except Exception:
                    outcome_prices = []
            gamma_price_yes = None
            if outcome_prices and len(outcome_prices) >= 1:
                try:
                    gamma_price_yes = float(outcome_prices[0])
                except Exception:
                    pass

            # Pre-filter: if gamma price is already outside ASK range, skip early
            if gamma_price_yes is not None and not (ASK_MIN <= gamma_price_yes <= ASK_MAX):
                logging.debug(
                    f"[WEEKLY_CRYPTO] skip prefilter: '{question[:50]}' "
                    f"gamma_price={gamma_price_yes:.3f} outside [{ASK_MIN},{ASK_MAX}]"
                )
                n_price_filter += 1
                continue

            candidates.append({
                "question":        question,
                "asset":           asset,
                "market_type":     market_type,
                "target_price":    target_price,
                "token_id_yes":    tokens[0],
                "token_id_no":     tokens[1],
                "end_ts":          end_ts,
                "days_remaining":  days_remaining,
                "volume":          float(m.get("volume") or 0),
                "gamma_price_yes": gamma_price_yes,
            })

        logging.info(
            f"[WEEKLY_CRYPTO] _filter_candidates: {len(candidates)} candidatos "
            f"| descartados: no_question={n_no_question} no_pattern={n_no_pattern} "
            f"no_tokens={n_no_tokens} no_date={n_no_date} "
            f"days_range={n_days_range} price_filter={n_price_filter}"
        )
        return candidates

    # ── Edge calculation ──────────────────────────────────────────────────────

    def _calc_edge(
        self,
        asset: str,
        market_type: str,
        target_price: float,
        current_price: float,
        days_remaining: float = 7.0,
    ) -> tuple[Optional[str], float]:
        """
        Returns (side, edge_pct) where side is "YES" or "NO".
        Returns (None, 0.0) if edge is below adaptive minimum for days_remaining.

        side: which token to BUY.
        edge_pct: fraction (0.0 - 1.0), e.g. 0.036 = 3.6% edge.
        """
        if target_price <= 0 or current_price <= 0:
            return (None, 0.0)

        min_edge = _min_edge_for_days(days_remaining)
        ratio = current_price / target_price   # >1 means current above target

        # DUAL FILTER (2026-04-15 backtest fix):
        # Use fundamental_prob OR raw gap — whichever is more permissive.
        # Historical analysis showed 8/9 skipped trades were winners:
        # raw gap was blocking profitable trades where fundamental_prob ≥ 65%.
        fund_prob = _fundamental_prob(asset, market_type, current_price, target_price, days_remaining)
        PROB_FLOOR = 0.65   # trade if fundamental_prob ≥ 65% regardless of raw gap

        if market_type == "above_x":
            # "Will ASSET be above $X on DATE?"
            if ratio >= 1.0 + min_edge or (ratio > 1.0 and fund_prob >= PROB_FLOOR):
                # Current above target with enough gap OR with strong fundamental prob
                edge = max(ratio - 1.0, fund_prob - 0.50)
                return ("YES", edge)
            elif ratio <= 1.0 - min_edge:
                # Current is min_edge%+ below target → NO is likely → BUY NO
                edge = 1.0 - ratio
                return ("NO", edge)
            else:
                return (None, 0.0)

        elif market_type in ("dip_to_x", "below_x"):
            # "Will ETH dip to $X?" or "Will ASSET be below $X?"
            # Current far above target → very unlikely to dip → BUY NO
            # Use 15% buffer for dip markets (more conservative)
            dip_buffer = 0.15 if market_type == "dip_to_x" else min_edge
            if ratio >= 1.0 + dip_buffer:
                # Edge is discounted by 0.5 for dip markets (higher uncertainty)
                edge = (ratio - 1.0) * 0.5
                if edge >= min_edge:
                    return ("NO", edge)
            elif ratio <= 1.0 - min_edge:
                # Already below target → YES is likely
                edge = 1.0 - ratio
                return ("YES", edge)
            return (None, 0.0)

        elif market_type == "reach_x":
            # "Will ASSET reach $X?" — treat same as above_x
            if ratio >= 1.0 + min_edge:
                # Already above target → YES very likely
                edge = ratio - 1.0
                return ("YES", edge)
            elif ratio <= 1.0 - min_edge:
                # Well below target → NO more likely
                edge = 1.0 - ratio
                return ("NO", edge)
            return (None, 0.0)

        return (None, 0.0)

    # ── Order book ────────────────────────────────────────────────────────────

    async def _get_ask(self, token_id: str) -> Optional[float]:
        """Return best ask price for a token from CLOB order book."""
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
            logging.debug(f"[WEEKLY_CRYPTO] _get_ask error: {e}")
        return None

    # ── Trade execution ───────────────────────────────────────────────────────

    async def _execute_trade(
        self,
        question:         str,
        asset:            str,
        market_type:      str,
        target_price:     float,
        current_price:    float,
        side:             str,   # "YES" or "NO"
        edge:             float,
        token_id_yes:     str,
        token_id_no:      str,
        days_remaining:   float,
        fundamental_prob: float,
        gamma_price_yes:  Optional[float] = None,
    ) -> bool:
        """
        Execute a single trade. Returns True if order was placed successfully.
        """
        budget_remaining = BUDGET_USDC - self._deployed_usdc

        if budget_remaining < 0.50:
            logging.info(
                f"[WEEKLY_CRYPTO] SKIP '{question[:50]}' — "
                f"budget agotado (restante=${budget_remaining:.2f})"
            )
            return False

        if len(self._open_positions) >= MAX_OPEN_POS:
            logging.info(
                f"[WEEKLY_CRYPTO] SKIP '{question[:50]}' — "
                f"max {MAX_OPEN_POS} posiciones abiertas"
            )
            return False

        token_id = token_id_yes if side == "YES" else token_id_no

        # Check dedup by token_id too (session-level)
        if token_id in self._open_positions:
            return False

        # Fetch live ask price; fall back to Gamma price if CLOB orderbook is empty
        ask = await self._get_ask(token_id)
        if ask is None:
            gamma_fb = gamma_price_yes if side == "YES" else (
                (1.0 - gamma_price_yes) if gamma_price_yes is not None else None
            )
            if gamma_fb is not None and ASK_MIN <= gamma_fb <= ASK_MAX:
                logging.info(
                    f"[WEEKLY_CRYPTO] CLOB orderbook vacío — usando precio Gamma "
                    f"{gamma_fb:.3f} como fallback para '{question[:40]}'"
                )
                ask = gamma_fb
            else:
                logging.warning(
                    f"[WEEKLY_CRYPTO] SKIP '{question[:50]}' — "
                    f"no se pudo obtener ask price (CLOB vacío, Gamma={gamma_fb})"
                )
                return False

        # Validate ask range
        if not (ASK_MIN <= ask <= ASK_MAX):
            logging.info(
                f"[WEEKLY_CRYPTO] {asset}=${current_price:,.0f} "
                f"| target=${target_price:,.0f} | edge={edge*100:.1f}% "
                f"| market='{question[:50]}' {side}@{ask:.3f} "
                f"| skip: ask {ask:.3f} fuera de [{ASK_MIN},{ASK_MAX}]"
            )
            return False

        # Stake scaling by fundamental probability (capped to budget)
        trade_usdc = min(_stake_for_edge(fundamental_prob, ask), MAX_TRADE_USDC, budget_remaining)

        # EV check — reject if expected value too low
        ev = _calc_ev(fundamental_prob, ask, trade_usdc)
        if ev < MIN_EV_USDC:
            logging.info(
                f"[WEEKLY_CRYPTO] SKIP — EV=${ev:.3f} < ${MIN_EV_USDC} mínimo "
                f"| {asset} | '{question[:50]}'"
            )
            return False

        size = round(trade_usdc / ask, 2)
        actual_usdc = round(size * ask, 4)

        if size < 0.01:
            logging.warning(
                f"[WEEKLY_CRYPTO] SKIP '{question[:50]}' — "
                f"size demasiado pequeno ({size})"
            )
            return False

        # Break-even win rate for transparency
        break_even_wr = ask * 100

        # Rich decision log
        logging.info(
            f"[WEEKLY_CRYPTO] {asset}=${current_price:,.0f} "
            f"| target=${target_price:,.0f} | edge={edge*100:.1f}% "
            f"| fundamental_prob={fundamental_prob*100:.1f}% "
            f"| break-even={break_even_wr:.1f}% "
            f"| EV=${ev:.2f} | days={days_remaining:.1f} "
            f"| market='{question[:50]}' {side}@{ask:.3f}"
        )

        # DRY RUN / PAPER path
        if CONFIG.dry_run or _WEEKLY_CRYPTO_PAPER_LOCKED:
            logging.info(
                f"[WEEKLY_CRYPTO] >> [DRY RUN] TRADE {side} ${actual_usdc:.2f} "
                f"@ {ask:.3f} | {asset} | {question[:50]}"
            )
            self._deployed_usdc += actual_usdc
            self._traded_markets[question] = time.time()
            _ts = time.time()
            self._open_positions[token_id] = {
                "question":         question,
                "asset":            asset,
                "side":             side,
                "entry_price":      ask,
                "usdc":             actual_usdc,
                "size":             size,
                "ts":               _ts,
                "order_id":         "DRY_RUN",
                "fundamental_prob": fundamental_prob,
                "ev":               ev,
            }
            # Push to shared TG_STATE for /positions command
            if _TG_OK:
                _TG_STATE["open_positions"][token_id] = {
                    "asset":           question[:60],
                    "strategy":        "WEEKLY_CRYPTO",
                    "side":            "UP" if side == "YES" else "DOWN",
                    "entry_price":     ask,
                    "live_price":      ask,
                    "size_usdc":       actual_usdc,
                    "market_type":     market_type,
                    "p_win_estimated": fundamental_prob,
                    "_open_ts":        _ts,
                    "market_url":      "",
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
                        price=round(ask + 0.001, 3),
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
            logging.warning(f"[WEEKLY_CRYPTO] CLOB error para '{question[:40]}': {e}")
            return False

        if not resp.get("success"):
            logging.warning(
                f"[WEEKLY_CRYPTO] Orden rechazada '{question[:40]}': "
                f"{resp.get('errorMsg')}"
            )
            return False

        order_id = resp.get("orderID", "")
        oid_short = order_id[:10] if order_id else "?"

        logging.info(
            f"[WEEKLY_CRYPTO] ORDER FILLED {side} ${actual_usdc:.2f} "
            f"@ {ask:.3f} | {asset} | {question[:50]} [{oid_short}]"
        )

        # Update state and persist to disk
        _ts = time.time()
        self._deployed_usdc += actual_usdc
        self._traded_markets[question] = _ts
        self._open_positions[token_id] = {
            "question":         question,
            "asset":            asset,
            "side":             side,
            "entry_price":      ask,
            "usdc":             actual_usdc,
            "size":             size,
            "ts":               _ts,
            "order_id":         order_id,
            "fundamental_prob": fundamental_prob,
            "ev":               ev,
        }
        # Push to shared TG_STATE for /positions command
        if _TG_OK:
            _TG_STATE["open_positions"][token_id] = {
                "asset":           question[:60],
                "strategy":        "WEEKLY_CRYPTO",
                "side":            "UP" if side == "YES" else "DOWN",
                "entry_price":     ask,
                "live_price":      ask,
                "size_usdc":       actual_usdc,
                "market_type":     market_type,
                "p_win_estimated": fundamental_prob,
                "_open_ts":        _ts,
                "market_url":      "",
            }
        self._save_state()

        return True

    # ── Main scan-and-trade loop ──────────────────────────────────────────────

    def _cleanup_expired_positions(self) -> None:
        """
        v2.1: Remove resolved/expired positions from _open_positions and free budget.
        Without this, after MAX_OPEN_POS trades the module is permanently stuck.
        Uses end_ts (not persisted) so we check against current time for positions
        that have been open >24h — those are almost certainly resolved.
        Also removes from TG_STATE["open_positions"] so /positions stays clean.
        """
        now = time.time()
        to_remove: list[str] = []
        for token_id, pos in self._open_positions.items():
            age_hours = (now - pos.get("ts", now)) / 3600.0
            if age_hours > 26:   # 24h + 2h grace → position has expired/resolved
                to_remove.append(token_id)
                self._deployed_usdc = max(0.0, self._deployed_usdc - pos.get("usdc", 0.0))
                logging.info(
                    f"[WEEKLY_CRYPTO] position expired ({age_hours:.1f}h) "
                    f"— liberando ${pos.get('usdc', 0):.2f} "
                    f"'{pos.get('question', '')[:45]}'"
                )
        for tid in to_remove:
            del self._open_positions[tid]

    async def _scan_and_trade(self) -> None:
        """Single scan iteration: fetch prices, find markets, evaluate and trade."""

        # v2.1: Cleanup positions from previous cycles that have expired
        self._cleanup_expired_positions()

        # Fetch current crypto prices
        prices = await self._get_prices()
        if prices is None:
            logging.warning("[WEEKLY_CRYPTO] _scan_and_trade: no se pudo obtener precios")
            return

        btc = prices["BTC"]
        eth = prices["ETH"]
        sol = prices["SOL"]
        logging.info(
            f"[WEEKLY_CRYPTO] scan | BTC=${btc:,.0f} ETH=${eth:,.0f} SOL=${sol:,.2f} "
            f"| deployed=${self._deployed_usdc:.2f}/${BUDGET_USDC} "
            f"| pos={len(self._open_positions)}/{MAX_OPEN_POS}"
        )

        # Budget exhausted
        if self._deployed_usdc >= BUDGET_USDC - 0.50:
            logging.info("[WEEKLY_CRYPTO] Budget agotado — skip scan")
            return

        # Max positions reached
        if len(self._open_positions) >= MAX_OPEN_POS:
            logging.info("[WEEKLY_CRYPTO] Max posiciones alcanzadas — skip scan")
            return

        # Find candidate markets
        markets = await self._find_markets()
        if not markets:
            logging.info("[WEEKLY_CRYPTO] No hay mercados candidatos")
            return

        # Sort by volume descending (more liquid first)
        markets.sort(key=lambda m: m["volume"], reverse=True)

        trades_this_scan = 0
        n_markets  = len(markets)
        n_edge     = 0
        n_ml       = 0
        n_executed = 0
        skip_reasons: list[str] = []

        for market in markets:
            question    = market["question"]
            asset       = market["asset"]
            market_type = market["market_type"]
            target      = market["target_price"]
            days_rem    = market["days_remaining"]

            # Dedup: skip already traded questions (persisted across restarts)
            if question in self._traded_markets:
                skip_reasons.append(f"dedup: '{question[:40]}'")
                continue

            # Budget / position check
            if self._deployed_usdc >= BUDGET_USDC - 0.50:
                skip_reasons.append("budget_agotado")
                break
            if len(self._open_positions) >= MAX_OPEN_POS:
                skip_reasons.append("max_posiciones")
                break

            current = prices.get(asset)
            if current is None:
                logging.warning(f"[WEEKLY_CRYPTO] No price for asset '{asset}', skipping")
                continue

            # Calculate edge (adaptive minimum based on days remaining)
            side, edge = self._calc_edge(asset, market_type, target, current, days_rem)

            min_edge_display = _min_edge_for_days(days_rem)

            if side is None:
                skip_reasons.append(
                    f"edge_insuf({asset} ${current:,.0f} vs ${target:,.0f} "
                    f"{edge*100:.1f}%<{min_edge_display*100:.0f}%)"
                )
                logging.info(
                    f"[WEEKLY_CRYPTO] {asset}=${current:,.0f} "
                    f"| target=${target:,.0f} | edge={edge*100:.1f}% "
                    f"| market='{question[:55]}' "
                    f"| skip: edge insuficiente (min {min_edge_display*100:.0f}% para {days_rem:.1f}d)"
                )
                continue

            n_edge += 1

            # Compute vol-adjusted fundamental probability
            fund_prob = _fundamental_prob(asset, market_type, current, target, days_rem)

            # ML filter: combined signal when predictor is ready
            # HIGH_CONFIDENCE bypass: edge >= 20% = fundamental dominance
            HIGH_CONFIDENCE_EDGE = 0.20
            ml_prob: Optional[float] = None
            if edge >= HIGH_CONFIDENCE_EDGE:
                logging.info(
                    f"[WEEKLY_CRYPTO] ML bypass — edge {edge:.1%} >= {HIGH_CONFIDENCE_EDGE:.0%} "
                    f"(high-confidence fundamental) market='{question[:45]}'"
                )
            elif self._ml is not None and self._ml._ready:
                ml_features = {
                    "price_ratio":    current / target if target > 0 else 1.0,
                    "days_to_expiry": days_rem,
                    "ask_price":      0.5,          # placeholder; updated below from book
                    "rsi_14":         50.0,          # neutral; AutoBTC has live RSI
                    "bb_position":    0.5,
                    "vol_ratio":      1.0,
                    "market_volume":  market.get("volume", 100.0),
                }
                ml_prob = self._ml.predict_yes_probability(ml_features)
                # Align ML direction: if side=YES, we want high P(YES); if NO, low P(YES)
                ml_aligned = ml_prob if side == "YES" else (1.0 - ml_prob)
                logging.info(
                    f"[WEEKLY_CRYPTO] ML prob={ml_prob:.2f} edge={edge:.1%} "
                    f"aligned={ml_aligned:.2f} market='{question[:45]}'"
                )
                if ml_aligned < ML_PROB_THRESHOLD:
                    skip_reasons.append(
                        f"ml_bajo({ml_aligned:.2f}<{ML_PROB_THRESHOLD}) '{question[:35]}'"
                    )
                    logging.info(
                        f"[WEEKLY_CRYPTO] SKIP ML aligned prob {ml_aligned:.2f} "
                        f"< {ML_PROB_THRESHOLD} '{question[:50]}'"
                    )
                    continue
            else:
                # v2.1 FIX: ML not ready — use fundamental probability gate instead of hard skip.
                # Old behavior: skip ALL trades with edge < 20% when ML unavailable.
                # New behavior: require fund_prob >= 0.72 as quality gate (strict but fair).
                # This unblocks the 4-20% edge range which was silently killed before.
                FUND_PROB_NO_ML = 0.72
                if fund_prob < FUND_PROB_NO_ML:
                    skip_reasons.append(
                        f"ml_no_ready fund_prob={fund_prob:.2f}<{FUND_PROB_NO_ML} '{question[:35]}'"
                    )
                    logging.info(
                        f"[WEEKLY_CRYPTO] SKIP (ML no ready) fund_prob={fund_prob:.2f} "
                        f"< {FUND_PROB_NO_ML} '{question[:50]}'"
                    )
                    continue
                logging.info(
                    f"[WEEKLY_CRYPTO] Proceeding without ML: fund_prob={fund_prob:.2f} "
                    f">= {FUND_PROB_NO_ML} edge={edge:.1%} '{question[:45]}'"
                )

            n_ml += 1

            # Log the opportunity (EV will be computed in _execute_trade with live ask)
            ml_tag = f" ml={ml_prob:.2f}" if ml_prob is not None else ""
            logging.info(
                f"[WEEKLY_CRYPTO] {asset}=${current:,.0f} "
                f"| target=${target:,.0f} | edge={edge*100:.1f}%{ml_tag} "
                f"| fundamental_prob={fund_prob*100:.1f}% "
                f"| days={days_rem:.1f} | market='{question[:55]}' {side}"
            )

            # Execute
            success = await self._execute_trade(
                question=question,
                asset=asset,
                market_type=market_type,
                target_price=target,
                current_price=current,
                side=side,
                edge=edge,
                token_id_yes=market["token_id_yes"],
                token_id_no=market["token_id_no"],
                days_remaining=days_rem,
                fundamental_prob=fund_prob,
                gamma_price_yes=market.get("gamma_price_yes"),
            )

            if success:
                trades_this_scan += 1
                n_executed += 1
                # Small delay between orders
                await asyncio.sleep(1.5)
            else:
                skip_reasons.append(f"execute_rejected: '{question[:40]}'")

        # Detailed scan summary
        logging.info(
            f"[WEEKLY_CRYPTO] Scan: {n_markets} mercados encontrados | "
            f"{n_edge} con edge | {n_ml} pass ML | {n_executed} ejecutados"
        )
        if trades_this_scan == 0 and skip_reasons:
            reasons_preview = " | ".join(skip_reasons[:5])
            if len(skip_reasons) > 5:
                reasons_preview += f" | ... (+{len(skip_reasons)-5} más)"
            logging.info(f"[WEEKLY_CRYPTO] Razones skip: {reasons_preview}")
        if trades_this_scan > 0:
            logging.info(
                f"[WEEKLY_CRYPTO] scan completo — {trades_this_scan} trades | "
                f"deployed=${self._deployed_usdc:.2f}/{BUDGET_USDC}"
            )
