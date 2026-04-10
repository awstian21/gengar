"""
WeeklyCryptoTrader — Edge-based trading for weekly/daily crypto price prediction markets.

Strategy: fundamental price-vs-target edge.
  - "Will BTC be above $X on DATE?" → YES if BTC already significantly above X
  - "Will ETH dip to $X?" → NO if ETH far above X (requires 15%+ buffer)
  - "Will ETH be above $X on DATE?" → YES/NO based on current vs target

Markets: Polymarket weekly/daily price prediction markets (3-14 day horizon)
Data source: Binance REST API (spot price)
Budget: $15 USDC total, max $2.50/trade, max 4 open positions

Version: v1 (2026-04-07)
"""

import asyncio
import json
import logging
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

ML_PROB_THRESHOLD = 0.60   # combined signal: ML must agree >= 60% to trade

BUY = "BUY"

# ── Config ─────────────────────────────────────────────────────────────────────
BUDGET_USDC     = 15.0      # total budget for this module
MAX_TRADE_USDC  = 2.50      # max per single trade
MIN_EDGE_PCT    = 0.03      # minimum 3% edge before trading (BTC $66k trade = 3.6%)
SCAN_INTERVAL_S = 300       # scan every 5 minutes
MAX_OPEN_POS    = 4         # max concurrent positions from this module
FEE_RATE        = 0.018     # taker fee conservative estimate

GAMMA_API  = "https://gamma-api.polymarket.com"
CLOB_API   = "https://clob.polymarket.com"
BINANCE_API = "https://api.binance.com/api/v3/ticker/price"

# Ask price must be in this range to trade
ASK_MIN = 0.55
ASK_MAX = 0.92

# Minimum days to expiry to consider a market
MIN_DAYS_TO_EXPIRY  = 0.25   # 6 hours expressed as days
MAX_DAYS_TO_EXPIRY  = 14.0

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


class WeeklyCryptoTrader:
    """
    Trades weekly/daily crypto price prediction markets on Polymarket.
    Uses fundamental price-vs-target edge, not technical indicators.

    Constructor: __init__(self, client: ClobClient, bankroll: float)
    """

    def __init__(self, client: ClobClient, bankroll: float):
        self.client   = client
        self.bankroll = bankroll

        self._deployed_usdc: float = 0.0
        self._open_positions: dict[str, dict] = {}   # token_id -> pos info
        self._traded_markets: set[str] = set()        # dedup by question string

        self._session: Optional[aiohttp.ClientSession] = None
        self._ml = _get_ml_predictor() if _ML_AVAILABLE else None

        logging.info(
            f"[WEEKLY_CRYPTO] Iniciado v1 | Budget=${BUDGET_USDC} "
            f"| MaxTrade=${MAX_TRADE_USDC} | MinEdge={MIN_EDGE_PCT*100:.0f}% "
            f"| MaxPos={MAX_OPEN_POS}"
        )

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
        """Fetch current BTC and ETH spot prices from Binance."""
        session = await self._get_session()
        try:
            prices: dict[str, float] = {}
            for asset, symbol in [("BTC", "BTCUSDT"), ("ETH", "ETHUSDT")]:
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
        Scan Gamma API for active crypto price prediction markets.
        Returns list of candidate dicts with parsed metadata.
        """
        session = await self._get_session()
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
                    logging.warning(
                        f"[WEEKLY_CRYPTO] Gamma API HTTP {r.status}"
                    )
                    return []
                markets = await r.json()
        except Exception as e:
            logging.warning(f"[WEEKLY_CRYPTO] _find_markets fetch error: {e}")
            return []

        now_ts = time.time()
        candidates: list[dict] = []

        for m in markets:
            question = (m.get("question") or m.get("title") or "").strip()
            if not question:
                continue

            # Pattern match
            classification = _classify_question(question)
            if classification is None:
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
                continue

            days_remaining = (end_ts - now_ts) / 86400.0
            if days_remaining < MIN_DAYS_TO_EXPIRY:
                continue  # expiring too soon (< 6h)
            if days_remaining > MAX_DAYS_TO_EXPIRY:
                continue  # too far out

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
                continue

            candidates.append({
                "question":         question,
                "asset":            asset,
                "market_type":      market_type,
                "target_price":     target_price,
                "token_id_yes":     tokens[0],
                "token_id_no":      tokens[1],
                "end_ts":           end_ts,
                "days_remaining":   days_remaining,
                "volume":           float(m.get("volume") or 0),
                "gamma_price_yes":  gamma_price_yes,  # fallback if CLOB orderbook is empty
            })

        logging.info(
            f"[WEEKLY_CRYPTO] _find_markets: {len(candidates)} candidatos "
            f"de {len(markets)} mercados"
        )
        return candidates

    # ── Edge calculation ──────────────────────────────────────────────────────

    def _calc_edge(
        self,
        asset: str,
        market_type: str,
        target_price: float,
        current_price: float,
    ) -> tuple[Optional[str], float]:
        """
        Returns (side, edge_pct) where side is "YES" or "NO".
        Returns (None, 0.0) if edge is below MIN_EDGE_PCT.

        side: which token to BUY.
        edge_pct: fraction (0.0 - 1.0), e.g. 0.036 = 3.6% edge.
        """
        if target_price <= 0 or current_price <= 0:
            return (None, 0.0)

        ratio = current_price / target_price   # >1 means current above target

        if market_type == "above_x":
            # "Will ASSET be above $X on DATE?"
            if ratio >= 1.0 + MIN_EDGE_PCT:
                # Current is 4%+ above target → YES is very likely → BUY YES
                edge = ratio - 1.0
                return ("YES", edge)
            elif ratio <= 1.0 - MIN_EDGE_PCT:
                # Current is 4%+ below target → NO is likely → BUY NO
                edge = 1.0 - ratio
                return ("NO", edge)
            else:
                return (None, 0.0)

        elif market_type in ("dip_to_x", "below_x"):
            # "Will ETH dip to $X?" or "Will ASSET be below $X?"
            # Current far above target → very unlikely to dip → BUY NO
            # Use 15% buffer for dip markets (more conservative)
            dip_buffer = 0.15 if market_type == "dip_to_x" else MIN_EDGE_PCT
            if ratio >= 1.0 + dip_buffer:
                # Edge is discounted by 0.5 for dip markets (higher uncertainty)
                edge = (ratio - 1.0) * 0.5
                if edge >= MIN_EDGE_PCT:
                    return ("NO", edge)
            elif ratio <= 1.0 - MIN_EDGE_PCT:
                # Already below target → YES is likely
                edge = 1.0 - ratio
                return ("YES", edge)
            return (None, 0.0)

        elif market_type == "reach_x":
            # "Will ASSET reach $X?" — treat same as above_x
            if ratio >= 1.0 + MIN_EDGE_PCT:
                # Already above target → YES very likely
                edge = ratio - 1.0
                return ("YES", edge)
            elif ratio <= 1.0 - MIN_EDGE_PCT:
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
        question:       str,
        asset:          str,
        market_type:    str,
        target_price:   float,
        current_price:  float,
        side:           str,   # "YES" or "NO"
        edge:           float,
        token_id_yes:   str,
        token_id_no:    str,
        days_remaining: float,
        gamma_price_yes: Optional[float] = None,  # Gamma fallback price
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

        # Size calculation
        trade_usdc = min(MAX_TRADE_USDC, budget_remaining)
        size = round(trade_usdc / ask, 2)
        actual_usdc = round(size * ask, 4)

        if size < 0.01:
            logging.warning(
                f"[WEEKLY_CRYPTO] SKIP '{question[:50]}' — "
                f"size demasiado pequeno ({size})"
            )
            return False

        # Log decision
        logging.info(
            f"[WEEKLY_CRYPTO] {asset}=${current_price:,.0f} "
            f"| target=${target_price:,.0f} | edge={edge*100:.1f}% "
            f"| market='{question[:50]}' {side}@{ask:.3f}"
        )

        # DRY RUN path
        if CONFIG.dry_run:
            logging.info(
                f"[WEEKLY_CRYPTO] >> [DRY RUN] TRADE {side} ${actual_usdc:.2f} "
                f"@ {ask:.3f} | {asset} | {question[:50]}"
            )
            self._deployed_usdc += actual_usdc
            self._traded_markets.add(question)
            self._open_positions[token_id] = {
                "question":    question,
                "asset":       asset,
                "side":        side,
                "entry_price": ask,
                "usdc":        actual_usdc,
                "size":        size,
                "ts":          time.time(),
                "order_id":    "DRY_RUN",
            }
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

        # Update state
        self._deployed_usdc += actual_usdc
        self._traded_markets.add(question)
        self._open_positions[token_id] = {
            "question":    question,
            "asset":       asset,
            "side":        side,
            "entry_price": ask,
            "usdc":        actual_usdc,
            "size":        size,
            "ts":          time.time(),
            "order_id":    order_id,
        }

        return True

    # ── Main scan-and-trade loop ──────────────────────────────────────────────

    async def _scan_and_trade(self) -> None:
        """Single scan iteration: fetch prices, find markets, evaluate and trade."""

        # Fetch current crypto prices
        prices = await self._get_prices()
        if prices is None:
            logging.warning("[WEEKLY_CRYPTO] _scan_and_trade: no se pudo obtener precios")
            return

        btc = prices["BTC"]
        eth = prices["ETH"]
        logging.info(
            f"[WEEKLY_CRYPTO] scan | BTC=${btc:,.0f} ETH=${eth:,.0f} "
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
        n_markets   = len(markets)
        n_edge      = 0
        n_ml        = 0
        n_executed  = 0
        skip_reasons: list[str] = []

        for market in markets:
            question    = market["question"]
            asset       = market["asset"]
            market_type = market["market_type"]
            target      = market["target_price"]
            days_rem    = market["days_remaining"]

            # Dedup: skip already traded questions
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

            current = btc if asset == "BTC" else eth

            # Calculate edge
            side, edge = self._calc_edge(asset, market_type, target, current)

            if side is None:
                skip_reasons.append(
                    f"edge_insuf({asset} ${current:,.0f} vs ${target:,.0f} "
                    f"{edge*100:.1f}%<{MIN_EDGE_PCT*100:.0f}%)"
                )
                logging.info(
                    f"[WEEKLY_CRYPTO] {asset}=${current:,.0f} "
                    f"| target=${target:,.0f} | edge={edge*100:.1f}% "
                    f"| market='{question[:55]}' "
                    f"| skip: edge insuficiente (min {MIN_EDGE_PCT*100:.0f}%)"
                )
                continue

            n_edge += 1

            # ML filter: combined signal when predictor is ready
            # HIGH_CONFIDENCE bypass: edge >= 20% = fundamental dominance, ML may be
            # undertrained on small journal → skip ML gate and trust edge directly.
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
                # ML not ready AND edge < 20% — insufficient confidence, skip
                skip_reasons.append(f"ml_no_ready edge<{HIGH_CONFIDENCE_EDGE:.0%} '{question[:35]}'")
                logging.info(
                    f"[WEEKLY_CRYPTO] SKIP ML not ready and edge {edge:.1%} "
                    f"< {HIGH_CONFIDENCE_EDGE:.0%} '{question[:50]}'"
                )
                continue

            n_ml += 1

            # Log the opportunity found
            ml_tag = f" ml={ml_prob:.2f}" if ml_prob is not None else ""
            logging.info(
                f"[WEEKLY_CRYPTO] {asset}=${current:,.0f} "
                f"| target=${target:,.0f} | edge={edge*100:.1f}%{ml_tag} "
                f"| market='{question[:55]}' {side}"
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
            # Log first 5 rejection reasons to understand why nothing traded
            reasons_preview = " | ".join(skip_reasons[:5])
            if len(skip_reasons) > 5:
                reasons_preview += f" | ... (+{len(skip_reasons)-5} más)"
            logging.info(f"[WEEKLY_CRYPTO] Razones skip: {reasons_preview}")
        if trades_this_scan > 0:
            logging.info(
                f"[WEEKLY_CRYPTO] scan completo — {trades_this_scan} trades | "
                f"deployed=${self._deployed_usdc:.2f}/{BUDGET_USDC}"
            )
