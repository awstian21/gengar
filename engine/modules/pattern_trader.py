"""
PatternTrader — autonomous trading engine learned from copy-trade history.

Operates INDEPENDENTLY from copy_trader. No leader signals required.
Scans Polymarket sports markets every 60s, scores them against patterns
derived from our 7-trade history (6W/1L), and places sized bets.

Key patterns encoded:
  - negRisk NO bets on J-League / South American football → 100% WR in sample
  - team_win markets → 100% WR in sample
  - BTTS → positive but smaller sample
  - O/U → only loss type (−$7.60 vs avg win +$2.84) → heavily penalized
  - Sweet spot entry: $0.40–$0.65 (best absolute P&L)
  - Crypto 5-min → never trade

Budget: $15 (separate from copy-trade budget)
Scan: every 60s via Gamma API
Journal: shared with copy_trader (same JSONL file)
Telegram: shared TG_STATE, same _tg() helper
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import aiohttp

from core.config import CONFIG
from engine.modules.tg_commands import TG_STATE, record_win, record_loss
from engine.modules.trade_journal import TradeJournal, JournalEntry
from engine.modules.risk_manager import KillSwitch
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
_GAMMA_API = "https://gamma-api.polymarket.com"
_CLOB_API  = "https://clob.polymarket.com"
_DATA_API  = "https://data-api.polymarket.com"

# ---------------------------------------------------------------------------
# Market type confidence scores — derived from our 7-trade win history
# ---------------------------------------------------------------------------
MARKET_SCORES: dict[str, float] = {
    "team_win_negrisk": 0.95,   # J-League NO bets — 100% WR, best abs P&L
    "team_win_regular": 0.85,   # Regular binary team win — 100% WR
    "btts":             0.75,   # Both Teams To Score — 100% WR (1 sample)
    "politics":         0.65,   # Politics — good but rare edge
    "over_under":       0.40,   # O/U — ONLY loss type; penalised hard
    "crypto_5m":        0.00,   # Never trade — excluded unconditionally
    "other":            0.30,   # Unknown market type — skip
}

# Fee rates por categoría (doc oficial Polymarket, april 2026)
# Formula real: fee = usdc × feeRate × (1-price)
# Claves incluyen los market_type internos de MARKET_SCORES para match directo.
_TAKER_FEES = {
    "crypto":             0.072,
    "crypto_5m":          0.072,
    "sports":             0.030,
    "team_win_negrisk":   0.030,   # sports (negRisk)
    "team_win_regular":   0.030,   # sports (regular binary)
    "btts":               0.030,   # sports (Both Teams To Score)
    "over_under":         0.030,   # sports (O/U)
    "politics":           0.040,
    "finance":            0.040,
    "tech":               0.040,
    "mentions":           0.040,
    "geopolitics":        0.000,
    "economics":          0.050,
    "culture":            0.050,
    "weather":            0.050,
    "other":              0.050,
}

def _taker_fee(market_type: str) -> float:
    return _TAKER_FEES.get((market_type or "other").lower(), 0.050)

# O/U absolute size cap regardless of bankroll (our worst performer)
_OU_MAX_USDC = 2.0

# Hard bankroll cap per single trade (4%)
_HARD_CAP_PCT = 0.04

# ---------------------------------------------------------------------------
# Keyword classifiers (extend from trade_journal patterns + observed data)
# ---------------------------------------------------------------------------
_NEGRISK_KW = (
    "j league", "j1 league", "j2 league", "j.league",
    "j-league", "jleague", "consadole", "tochigi",
    "sport boys", "liga 1", "liga1", "alianza", "universitario",
    "ldu", "fluminense", "fortaleza", "serie a brasil",  # but not O/U
    "conmebol", "copa do brasil",
)
_TEAM_WIN_KW = (
    "will ", "win on", "win their",
    "vs", "beat", "advance",
)
_OU_KW = (
    "over", "under", "o/u", "ou ", "goals over", "goals under",
    "total goals", "2.5", "1.5", "3.5", "0.5",
)
_BTTS_KW = (
    "both teams to score", "btts", "both teams score",
    "both sides score",
)
_POLITICS_KW = (
    "president", "election", " congress", "senate seat", "senate race",
    "senate election", " vote ", "democrat", "republican", "trump", "biden",
    "harris", "prime minister", "parliament", "forces enter", "invade",
    "sanctions", "nuclear deal", "ceasefire", "peace deal", " nato ", " iran ",
    "russia ukraine", "us forces", "tariff",
)
_ECON_KW = (
    "gdp", "inflation", "interest rate", "fed rate", "cpi", "ppi",
    "unemployment", "nonfarm", "payroll", "housing", "retail sales",
    "trade deficit", "balance of trade", "monetary", "fiscal",
    "recession", "growth rate", "q1", "q2", "q3", "q4", "quarterly",
    "annual", "y/y", "m/m", "basis points", "bps",
)
_CRYPTO_KW = (
    "bitcoin", "btc", "ethereum", "eth", "solana", "sol", "xrp",
    "ripple", "dogecoin", "doge", "cardano", "ada", "matic",
    "polygon", "crypto", "up or down", "updown", "5-min", "1-min",
    "5 min", "1 min",
)

# ---------------------------------------------------------------------------
# TradeSignal — internal data class representing a vetted opportunity
# ---------------------------------------------------------------------------
@dataclass
class TradeSignal:
    token_id:    str
    market_id:   str
    title:       str
    market_type: str        # key into MARKET_SCORES
    side:        str        # "YES" or "NO"
    price:       float      # current best ask
    is_neg_risk: bool
    slug:        str
    score:       float      # composite confidence [0, 1]
    spread:      float      # bid-ask spread as fraction
    closes_at:   float      # unix timestamp of market close
    size_usdc:   float      # proposed position size


# ---------------------------------------------------------------------------
# PatternTrader
# ---------------------------------------------------------------------------
class PatternTrader:
    """
    Autonomous market scanner that places trades without leader signals.

    Lifecycle:
      run() → every 60s → _scan_markets() → list[dict raw markets]
             → _evaluate_market() → Optional[TradeSignal]
             → _check_risk_rules()
             → _execute_trade()
    """

    SCAN_INTERVAL_S = 60
    BUDGET          = 30.0       # separate $30 pot (updated for $382 bankroll)
    MIN_SPREAD      = 0.01
    MAX_SPREAD      = 0.12       # v1.1: 0.05→0.12 — sports markets typical spread 5-15%
    MAX_HOURS_TO_CLOSE = 72.0    # v1.1: 24→72h — capturar partidos hasta 3 días adelante
    MIN_PRICE       = 0.30       # v1.1: 0.40→0.30 — rango más amplio
    MAX_PRICE       = 0.86       # hard ceiling regardless of type
    MIN_EV_USDC     = 0.04       # v1.1: 0.10→0.04 — umbral más bajo para simulación

    # Set to True to force simulation mode regardless of global CONFIG.dry_run
    BACKTEST_MODE = True   # 2026-04-23: forzado a paper por usuario (2 trades live, -$0.44, muestra ínfima)

    def __init__(self, client: ClobClient, kill_switch: KillSwitch) -> None:
        self.client = client
        self.ks     = kill_switch

        # Separate budget tracking
        self._spent:    float = 0.0
        self._pnl:      float = 0.0
        self._open_usdc: float = 0.0

        # Risk state
        self._consecutive_losses: int   = 0
        self._pause_until:        float = 0.0       # epoch seconds
        self._daily_loss:         float = 0.0
        self._daily_reset_day:    int   = -1
        self._types_lost_today:   set[str] = set()

        # De-dup: never re-enter a market we already have or tried today
        self._entered_tokens:  set[str] = set()
        self._open_positions:  dict[str, dict] = {}  # token_id → position info

        self._journal   = TradeJournal()
        self._session:  Optional[aiohttp.ClientSession] = None

        effective_dry = CONFIG.dry_run or self.BACKTEST_MODE
        logging.info(
            f"[PATTERN] PatternTrader inicializado — budget=${self.BUDGET:.2f} "
            f"dry_run={effective_dry} (backtest_mode={self.BACKTEST_MODE})"
        )

    # -------------------------------------------------------------------------
    # Public entry point
    # -------------------------------------------------------------------------
    async def run(self) -> None:
        """Main async loop — runs forever alongside copy_trader."""
        logging.info("[PATTERN] Loop iniciado")
        await _tg("[PATTERN] PatternTrader en linea — escaneando mercados deportivos")

        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=12)
        ) as session:
            self._session = session
            while True:
                try:
                    self._reset_daily_state()
                    await self._tick(session)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logging.error(f"[PATTERN] Error en tick: {exc}", exc_info=True)
                await asyncio.sleep(self.SCAN_INTERVAL_S)

    # -------------------------------------------------------------------------
    # Per-tick logic
    # -------------------------------------------------------------------------
    async def _tick(self, session: aiohttp.ClientSession) -> None:
        """One scan-evaluate-execute cycle."""
        # Global kill switch check
        if self.ks.state.triggered:
            logging.debug("[PATTERN] Kill switch activo — skip tick")
            return

        # Pause check (2 consecutive losses → 1h pause)
        if time.time() < self._pause_until:
            remaining = int(self._pause_until - time.time()) // 60
            logging.info(f"[PATTERN] Pausado por racha perdedora — {remaining}m restantes")
            return

        # Daily drawdown check (>15%)
        ok, reason = self._check_risk_rules()
        if not ok:
            logging.warning(f"[PATTERN] Regla de riesgo activa: {reason}")
            return

        # Budget exhausted?
        remaining_budget = self.BUDGET - self._spent
        if remaining_budget < 0.50:
            logging.info(f"[PATTERN] Budget agotado (gastado=${self._spent:.2f})")
            return

        # Scan for opportunities
        candidates = await self._scan_markets(session)
        if not candidates:
            logging.debug("[PATTERN] Sin oportunidades en este scan")
            return

        logging.info(f"[PATTERN] {len(candidates)} candidatos encontrados")

        for raw_market in candidates:
            signal = await self._evaluate_market(raw_market)
            if signal is None:
                continue

            # Risk rules re-checked with concrete signal
            ok, reason = self._check_risk_rules()
            if not ok:
                logging.info(f"[PATTERN] Saltando señal — {reason}")
                break

            # Never open same token twice
            if signal.token_id in self._entered_tokens:
                continue

            # O/U guard: never trade O/U if it already lost today
            if signal.market_type == "over_under" and "over_under" in self._types_lost_today:
                logging.info(f"[PATTERN] O/U perdio hoy — saltando {signal.title[:40]}")
                continue

            # Clamp size to remaining budget
            signal.size_usdc = min(signal.size_usdc, remaining_budget)
            if signal.size_usdc < 0.50:
                continue

            await self._execute_trade(signal, session)
            # Throttle: one trade per tick max (prevents over-concentration)
            break

    # -------------------------------------------------------------------------
    # Market Discovery
    # -------------------------------------------------------------------------
    async def _scan_markets(self, session: aiohttp.ClientSession) -> list[dict]:
        """
        Fetch active sports markets from Gamma API and return those that
        pass our initial price / timing / type filters.

        Uses date-range filter (now → now+48h) to get near-term markets across
        all categories. tag_slug=sports was returning GTA VI markets, not sports.

        Returns raw market dicts sorted by descending MARKET_SCORES for
        their classified type — highest confidence first.
        """
        from datetime import datetime, timezone, timedelta
        now = datetime.now(timezone.utc)
        end_max = (now + timedelta(hours=self.MAX_HOURS_TO_CLOSE)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        url = f"{_GAMMA_API}/markets"
        params = {
            "active":       "true",
            "closed":       "false",
            "limit":        "500",          # v1.1: 200→500 — más candidatos
            "end_date_min": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_date_max": end_max,
            "order":        "end_date_iso",
            "ascending":    "true",
        }
        try:
            async with session.get(url, params=params) as resp:
                if resp.status != 200:
                    logging.warning(f"[PATTERN] Gamma API status {resp.status}")
                    return []
                markets: list[dict] = await resp.json()
        except asyncio.TimeoutError:
            logging.warning("[PATTERN] Gamma timeout (12s)")
            return []
        except aiohttp.ClientError as exc:
            logging.warning(f"[PATTERN] Gamma client error: {type(exc).__name__}: {exc}")
            return []
        except Exception as exc:
            # Mensaje explícito aunque exc esté vacío
            logging.warning(f"[PATTERN] Error fetch Gamma: {type(exc).__name__}: {exc or '(no message)'}")
            return []

        qualified: list[tuple[float, dict]] = []

        for m in (markets or []):
            if not m.get("active") or m.get("closed"):
                continue

            title = m.get("question") or m.get("title") or ""
            if not title:
                continue

            # Time-to-close check — only same-day / next 24h
            hours_left = self._hours_to_close(m)
            if hours_left is None or hours_left > self.MAX_HOURS_TO_CLOSE:
                continue
            if hours_left <= 0:
                continue  # already closed / resolving

            # Classify market type
            mtype = self._classify_market(title, m.get("tags") or [])
            if mtype == "crypto_5m":
                continue  # siempre excluido
            # OPT-A (audit 2026-04-16): Blacklist explícito por backtest
            # over_under WR=5% N=79 — VENENO. btts WR=0% N=11. team_win_regular
            # con neg_risk=True ya rechazado en línea 382. Solo dejar pasar
            # team_win_negrisk (98.6% WR N=143), politics, otros con score>0.
            if mtype in ("over_under", "btts"):
                continue  # backtest validó EV negativo
            score = MARKET_SCORES.get(mtype, 0)
            if score == 0:
                continue  # no tradear tipos con score=0

            qualified.append((score, m))

        # Sort highest confidence first
        qualified.sort(key=lambda x: x[0], reverse=True)
        return [m for _, m in qualified]

    # -------------------------------------------------------------------------
    # Market Evaluation
    # -------------------------------------------------------------------------
    async def _evaluate_market(self, market: dict) -> Optional[TradeSignal]:
        """
        Deep evaluation of a single market.

        Returns TradeSignal if all criteria pass, None otherwise.
        """
        title    = market.get("question") or market.get("title") or ""
        mtype    = self._classify_market(title, market.get("tags") or [])
        neg_risk = bool(
            market.get("negRisk")
            or market.get("negativeRisk")
            or market.get("negative_risk")
        )

        # Refine mtype using negRisk flag
        if neg_risk and mtype == "team_win_regular":
            mtype = "team_win_negrisk"

        score = MARKET_SCORES.get(mtype, 0)
        if score == 0:
            return None

        # Determine which token to buy
        # For negRisk markets we prefer the NO side (our best performers)
        # For regular team_win / btts we buy YES
        # For politics we buy YES
        # For O/U we'll accept either but reduce size anyway
        tokens_raw = market.get("clobTokenIds") or "[]"
        if isinstance(tokens_raw, str):
            import json
            try:
                tokens_raw = json.loads(tokens_raw)
            except Exception:
                return None

        if len(tokens_raw) < 2:
            return None

        # Gamma convention: tokens[0]=YES, tokens[1]=NO
        yes_token = tokens_raw[0]
        no_token  = tokens_raw[1]

        # Choose side
        if neg_risk and mtype in ("team_win_negrisk",):
            # Our historical winners: buy NO on negRisk sports (undervalued team not winning)
            target_token = no_token
            side         = "NO"
        else:
            target_token = yes_token
            side         = "YES"

        if not target_token:
            return None

        # Already in this position?
        if target_token in self._entered_tokens:
            return None

        # Fetch live order book from CLOB
        book = await self._get_order_book(target_token)
        if book is None:
            return None

        best_ask = book.get("ask")
        best_bid = book.get("bid")

        # v1.1: solo requerir ask (muchos mercados sports no tienen bid)
        if best_ask is None:
            return None

        # Price range gate
        if not (self.MIN_PRICE <= best_ask <= self.MAX_PRICE):
            logging.debug(
                f"[PATTERN] {title[:40]} ask={best_ask:.3f} fuera de rango "
                f"[{self.MIN_PRICE},{self.MAX_PRICE}] — skip"
            )
            return None

        # Spread check — v1.1: solo si tenemos bid; si no hay bid, asumir spread aceptable
        if best_ask <= 0:
            return None
        if best_bid is not None:
            spread = (best_ask - best_bid) / best_ask
        else:
            spread = 0.0   # sin bid → no podemos calcular spread, aceptar por ahora

        if spread > self.MAX_SPREAD:
            logging.debug(
                f"[PATTERN] {title[:40]} spread={spread:.2%} > {self.MAX_SPREAD:.0%} — skip"
            )
            return None

        # Compute position size
        current_bankroll = self.BUDGET - self._spent + self._pnl
        size_usdc = self._compute_size(mtype, best_ask, max(current_bankroll, 1.0))

        if size_usdc < 0.50:
            logging.debug(
                f"[PATTERN] {title[:40]} size=${size_usdc:.2f} < $0.50 mínimo — skip"
            )
            return None

        # EV check: expected value net de taker fee (formula real Polymarket)
        # EV = usdc × (p_win/price - 1 - feeRate×(1-price))
        p_win_prior = self._estimate_p_win(mtype, best_ask, side)
        fee_rate    = _taker_fee(mtype)
        ev_net = size_usdc * (p_win_prior / best_ask - 1.0 - fee_rate * (1 - best_ask))
        if ev_net < self.MIN_EV_USDC:
            logging.debug(
                f"[PATTERN] {title[:40]} EV_net=${ev_net:.3f} < min=${self.MIN_EV_USDC} "
                f"(p_win={p_win_prior:.2f} ask={best_ask:.3f} fee={fee_rate:.1%} size=${size_usdc:.2f}) — skip"
            )
            return None

        return TradeSignal(
            token_id    = target_token,
            market_id   = market.get("id") or market.get("conditionId") or "",
            title       = title,
            market_type = mtype,
            side        = side,
            price       = best_ask,
            is_neg_risk = neg_risk,
            slug        = market.get("slug") or "",
            score       = score,
            spread      = spread,
            closes_at   = self._parse_close_time(market),
            size_usdc   = size_usdc,
        )

    # -------------------------------------------------------------------------
    # Trade Execution
    # -------------------------------------------------------------------------
    async def _execute_trade(
        self, signal: TradeSignal, session: aiohttp.ClientSession
    ) -> None:
        """
        Place a GTC limit order on CLOB slightly above mid to guarantee fill.
        Records in TG_STATE and TradeJournal.
        """
        # Add one tick above ask to improve fill probability
        bid_price = round(signal.price + 0.001, 3)
        # Convert USDC → shares
        shares = round(signal.size_usdc / bid_price, 2)
        if shares < 1.0:
            logging.debug(f"[PATTERN] Size demasiado pequena ({shares:.2f} shares) — skip")
            return

        _effective_dry = CONFIG.dry_run or self.BACKTEST_MODE
        mode_tag = "[SIM]" if _effective_dry else "[LIVE]"
        logging.info(
            f"[PATTERN] {mode_tag} {signal.title[:50]} | "
            f"type={signal.market_type} side={signal.side} "
            f"price=${signal.price:.3f} size=${signal.size_usdc:.2f} "
            f"score={signal.score:.2f} spread={signal.spread:.2%}"
        )

        if not _effective_dry:
            try:
                loop   = asyncio.get_event_loop()
                order  = OrderArgs(
                    token_id = signal.token_id,
                    price    = bid_price,
                    size     = shares,
                    side     = "BUY",
                )
                signed = await loop.run_in_executor(
                    None, lambda: self.client.create_order(order)
                )
                resp = await loop.run_in_executor(
                    None, lambda: self.client.post_order(signed, OrderType.GTC)
                )

                if not resp.get("success"):
                    err = resp.get("errorMsg") or resp.get("error") or "unknown"
                    logging.warning(f"[PATTERN] Orden rechazada: {err}")
                    return

                order_id = resp.get("orderID", "")[:12]
                logging.info(
                    f"[PATTERN] ORDER FILLED ${signal.size_usdc:.2f} @ {signal.price:.3f} "
                    f"{signal.title[:35]} [{order_id}]"
                )

            except Exception as exc:
                logging.error(f"[PATTERN] Error colocando orden: {exc}", exc_info=True)
                return
        else:
            logging.info("[PATTERN] DRY_RUN — orden simulada (no enviada)")

        # Book-keeping
        self._spent      += signal.size_usdc
        self._open_usdc  += signal.size_usdc
        self._entered_tokens.add(signal.token_id)

        pos_info = {
            "title":       signal.title,
            "market_type": signal.market_type,
            "side":        signal.side,
            "entry_price": signal.price,
            "live_price":  signal.price,
            "size_usdc":   signal.size_usdc,
            "shares":      shares,
            "is_neg_risk": signal.is_neg_risk,
            "opened_at":   time.time(),
            "score":       signal.score,
            "source":      "PATTERN",
        }
        self._open_positions[signal.token_id] = pos_info

        # Expose to TG_STATE so /positions command shows it
        TG_STATE["open_positions"][signal.token_id] = pos_info

        market_url = f"https://polymarket.com/event/{signal.slug}" if signal.slug else ""
        tg_msg = (
            f"[PATTERN] Trade abierto\n"
            f"  {signal.title[:60]}\n"
            f"  Tipo:   {signal.market_type} ({signal.side})\n"
            f"  Precio: ${signal.price:.3f}  Size: ${signal.size_usdc:.2f}\n"
            f"  Score:  {signal.score:.2f}  Spread: {signal.spread:.2%}\n"
            f"  EV:     +${signal.size_usdc*(1/signal.price - 1 - _taker_fee(signal.market_type)*(1-signal.price)):.2f} bruto\n"
            f"  Budget restante: ${self.BUDGET - self._spent:.2f}"
        )
        if market_url:
            tg_msg += f"\n  {market_url}"
        await _tg(tg_msg)

        # Start background monitor for this position
        asyncio.create_task(
            self._monitor_position(signal.token_id, signal, session)
        )

    # -------------------------------------------------------------------------
    # Position Monitor
    # -------------------------------------------------------------------------
    async def _monitor_position(
        self,
        token_id: str,
        signal:   TradeSignal,
        session:  aiohttp.ClientSession,
    ) -> None:
        """
        Polls the position price every 30s until it resolves (price ≥ 0.95
        = win, price ≤ 0.05 = loss) or market closes.
        """
        poll_s    = 30
        max_polls = int((signal.closes_at - time.time()) / poll_s) + 20
        max_polls = max(max_polls, 40)  # at least 20 min of monitoring

        for _ in range(max_polls):
            await asyncio.sleep(poll_s)

            if token_id not in self._open_positions:
                return  # cleaned up elsewhere

            book = await self._get_order_book(token_id)
            if book:
                live_price = book.get("mid") or book.get("ask") or signal.price
                if token_id in self._open_positions:
                    self._open_positions[token_id]["live_price"] = live_price
                if token_id in TG_STATE["open_positions"]:
                    TG_STATE["open_positions"][token_id]["live_price"] = live_price

                # Resolved as WIN
                if live_price >= 0.95:
                    await self._close_position(token_id, live_price, won=True)
                    return

                # Resolved as LOSS (price collapsed)
                if live_price <= 0.05:
                    await self._close_position(token_id, live_price, won=False)
                    return

            # Market past close time → force-close evaluation
            if time.time() > signal.closes_at + 300:
                # Try one last price check
                book = await self._get_order_book(token_id)
                lp   = (book or {}).get("mid") or signal.price
                won  = lp >= 0.50
                await self._close_position(token_id, lp, won=won)
                return

        logging.warning(f"[PATTERN] Monitor timeout para {signal.title[:40]}")

    async def _close_position(
        self, token_id: str, exit_price: float, won: bool
    ) -> None:
        """Record a closed position and update all shared state."""
        pos = self._open_positions.pop(token_id, None)
        TG_STATE["open_positions"].pop(token_id, None)

        if pos is None:
            return

        entry   = pos["entry_price"]
        shares  = pos["shares"]
        size    = pos["size_usdc"]
        title   = pos["title"]
        mtype   = pos["market_type"]

        pnl = shares * (exit_price - entry)  # net of entry cost implicitly
        # More precise: shares × exit_price - size (what we paid)
        gross_return = shares * exit_price
        pnl          = gross_return - size

        self._pnl       += pnl
        self._open_usdc  = max(0.0, self._open_usdc - size)

        # Update shared P&L counters
        TG_STATE["pnl_session"] = TG_STATE.get("pnl_session", 0.0) + pnl
        TG_STATE["daily_pnl"]   = TG_STATE.get("daily_pnl", 0.0)   + pnl

        if won:
            self._consecutive_losses = 0
            TG_STATE["wins"] = TG_STATE.get("wins", 0) + 1
            msg = record_win(title, pnl)
            logging.info(f"[PATTERN] WIN {title[:50]} P&L={pnl:+.2f}")
        else:
            self._consecutive_losses += 1
            self._daily_loss         += abs(pnl)
            self._types_lost_today.add(mtype)
            TG_STATE["losses"] = TG_STATE.get("losses", 0) + 1
            msg = record_loss(title, pnl)
            logging.info(f"[PATTERN] LOSS {title[:50]} P&L={pnl:+.2f}")

            # 2 consecutive losses → 1-hour pause
            if self._consecutive_losses >= 2:
                self._pause_until = time.time() + 3600
                await _tg(
                    f"[PATTERN] 2 perdidas consecutivas — "
                    f"pausa de 1 hora activada"
                )

        # Journal
        entry_obj = JournalEntry(
            ts              = time.time(),
            leader          = "PATTERN",
            market_type     = mtype,
            token_id        = token_id,
            title           = title,
            entry_price     = entry,
            exit_price      = exit_price,
            size_usdc       = size,
            pnl             = pnl,
            won             = won,
            p_win_estimated = MARKET_SCORES.get(mtype, 0.5),
            strategy        = "PATTERN",
        )
        await self._journal.record(entry_obj)

        # Telegram notification
        sign  = "+" if pnl >= 0 else ""
        emoji = "WIN" if won else "LOSS"
        tg_msg = (
            f"[PATTERN] {emoji}\n"
            f"  {title[:60]}\n"
            f"  Entrada ${entry:.3f} → Salida ${exit_price:.3f}\n"
            f"  P&L: {sign}${pnl:.2f}  |  Session P&L: {sign}${self._pnl:.2f}\n"
            f"  Budget restante: ${self.BUDGET - self._spent + self._pnl:.2f}"
        )
        await _tg(tg_msg)

    # -------------------------------------------------------------------------
    # Position Sizing — tiered Kelly with asymmetric risk
    # -------------------------------------------------------------------------
    def _compute_size(
        self, market_type: str, price: float, bankroll: float
    ) -> float:
        """
        Tiered Kelly sizing tuned to observed trade history.

        base_kelly = 0.25 (quarter Kelly — conservative for small sample size)
        type_multiplier from MARKET_SCORES
        price_mult degrades for expensive entries (less upside)
        hard cap: min(result, 4% bankroll)

        O/U special rule: never more than $2.00 regardless of formula.
        """
        type_mult = MARKET_SCORES.get(market_type, 0)
        if type_mult == 0:
            return 0.0

        # Price zone multiplier — best value in mid-range ($0.40–$0.60)
        # v1.1: añadido rango 0.30–0.40 (precio bajo = más upside pero más riesgo)
        if 0.30 <= price < 0.40:
            price_mult = 0.60   # v1.1: conservador para precios bajos
        elif 0.40 <= price <= 0.60:
            price_mult = 1.00   # full size — historical sweet spot
        elif 0.60 < price <= 0.75:
            price_mult = 0.75   # reduced — less upside headroom
        elif 0.75 < price <= 0.86:
            price_mult = 0.50   # half size — expensive, only high-conf types
        else:
            return 0.0          # above MAX_PRICE hard floor

        base_kelly = 0.25
        size = bankroll * base_kelly * type_mult * price_mult

        # Hard cap: 4% of current bankroll per trade
        hard_cap = bankroll * _HARD_CAP_PCT
        size = min(size, hard_cap)

        # O/U absolute ceiling — our only loss type, keep it small
        if market_type == "over_under":
            size = min(size, _OU_MAX_USDC)

        # Also cap by remaining budget exposure (never exceed 60% bankroll open)
        max_open_allowed = bankroll * 0.60
        if self._open_usdc >= max_open_allowed:
            return 0.0

        return round(max(size, 0.0), 2)

    # -------------------------------------------------------------------------
    # Market Classification
    # -------------------------------------------------------------------------
    def _classify_market(self, title: str, tags: list) -> str:
        """
        Classify a market into one of our scoring categories.

        Order of precedence: crypto → O/U → BTTS → politics → team_win
        (crypto and O/U must be rejected / penalised before anything else)
        """
        t = title.lower()

        # 1. Crypto — hard exclude first
        if any(k in t for k in _CRYPTO_KW):
            return "crypto_5m"

        # 2. Economics/finance — exclude before team_win (GDP "will X be Y" false positive)
        if any(k in t for k in _ECON_KW):
            return "other"

        # 3. O/U — check before team_win because titles can contain "win" too
        if any(k in t for k in _OU_KW):
            return "over_under"

        # 4. BTTS
        if any(k in t for k in _BTTS_KW):
            return "btts"

        # 5. Politics
        if any(k in t for k in _POLITICS_KW):
            return "politics"

        # 6. Team win — default for sports question markets
        # Gamma tag check first: if tags include 'soccer', 'football' etc.
        tag_names = [
            (t.get("slug") or t.get("label") or t if isinstance(t, str) else "").lower()
            for t in (tags or [])
        ]
        is_sports_tag = any(
            kw in tn
            for tn in tag_names
            for kw in ("soccer", "football", "sport", "nfl", "nba", "mlb")
        )

        if is_sports_tag or any(k in t for k in _TEAM_WIN_KW):
            return "team_win_regular"

        return "other"

    # -------------------------------------------------------------------------
    # Risk Rules
    # -------------------------------------------------------------------------
    def _check_risk_rules(self) -> tuple[bool, str]:
        """
        Returns (allowed: bool, reason: str).
        Must pass ALL rules before a trade is placed.
        """
        bankroll = self.BUDGET

        # 1. Daily drawdown stop (15%)
        drawdown_limit = bankroll * 0.15
        if self._daily_loss >= drawdown_limit:
            return False, f"Daily drawdown ${self._daily_loss:.2f} >= limit ${drawdown_limit:.2f}"

        # 2. Open exposure cap (60%)
        if self._open_usdc >= bankroll * 0.60:
            return False, f"Open exposure ${self._open_usdc:.2f} >= 60% of ${bankroll:.2f}"

        # 3. Budget exhausted
        remaining = bankroll - self._spent + self._pnl
        if remaining < 0.50:
            return False, f"Budget efectivo ${remaining:.2f} insuficiente"

        # 4. Kill switch
        if self.ks.state.triggered:
            return False, f"Kill switch activo: {self.ks.state.reason}"

        return True, ""

    # -------------------------------------------------------------------------
    # P-win estimation (simple prior from historical scores)
    # -------------------------------------------------------------------------
    def _estimate_p_win(
        self, market_type: str, price: float, side: str = "YES"
    ) -> float:
        """
        Rough p_win estimate from our market type score + price signal.

        With only 7 trades we blend the prior heavily with the market price.
        NO side on negRisk gets a 3% boost (market systematically underprices NO).
        """
        prior = MARKET_SCORES.get(market_type, 0.50)
        # Weight: 60% our prior, 40% market's implicit probability (price)
        p_est = 0.60 * prior + 0.40 * price

        if side == "NO":
            p_est *= 1.03  # NO tokens underpriced on negRisk (observed pattern)

        return max(0.15, min(0.95, p_est))

    # -------------------------------------------------------------------------
    # Daily state reset
    # -------------------------------------------------------------------------
    def _reset_daily_state(self) -> None:
        today = datetime.now(timezone.utc).day
        if today != self._daily_reset_day:
            self._daily_reset_day   = today
            self._daily_loss        = 0.0
            self._types_lost_today  = set()
            self._consecutive_losses = 0  # reset each day
            logging.info("[PATTERN] Estado diario reseteado")

    # -------------------------------------------------------------------------
    # Helpers — order book, close time
    # -------------------------------------------------------------------------
    async def _get_order_book(self, token_id: str) -> Optional[dict]:
        """
        Fetch best bid/ask for a token from CLOB REST.
        Returns {"bid": float, "ask": float, "mid": float} or None.
        """
        if self._session is None:
            return None
        url = f"{_CLOB_API}/book"
        try:
            async with self._session.get(
                url, params={"token_id": token_id}
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()

            bids = data.get("bids") or []
            asks = data.get("asks") or []

            best_bid = float(bids[0]["price"]) if bids else None
            best_ask = float(asks[0]["price"]) if asks else None

            if best_bid is None or best_ask is None:
                return None

            return {
                "bid": best_bid,
                "ask": best_ask,
                "mid": (best_bid + best_ask) / 2,
            }
        except Exception as exc:
            logging.debug(f"[PATTERN] get_order_book error: {exc}")
            return None

    def _hours_to_close(self, market: dict) -> Optional[float]:
        """Return hours until market closes, or None if unparseable."""
        ts = self._parse_close_time(market)
        if ts <= 0:
            return None
        diff = ts - time.time()
        return diff / 3600.0

    def _parse_close_time(self, market: dict) -> float:
        """
        Parse market end time from Gamma API fields.
        Returns epoch float, or 0 on failure.
        """
        for field in ("endDate", "end_date", "endDateIso", "closingTime"):
            raw = market.get(field)
            if not raw:
                continue
            try:
                if isinstance(raw, (int, float)):
                    return float(raw)
                # ISO string: "2025-04-04T14:00:00Z"
                raw = str(raw).replace("Z", "+00:00")
                dt  = datetime.fromisoformat(raw)
                return dt.timestamp()
            except Exception:
                continue
        return 0.0


# ---------------------------------------------------------------------------
# Telegram helper (mirrors copy_trader._tg but with no import cycle)
# ---------------------------------------------------------------------------
async def _tg(msg: str) -> None:
    """Send Telegram notification. Fire-and-forget."""
    if not CONFIG.telegram_token or not CONFIG.telegram_chat_id:
        return
    import aiohttp as _aiohttp
    url = f"https://api.telegram.org/bot{CONFIG.telegram_token}/sendMessage"
    try:
        async with _aiohttp.ClientSession() as s:
            await s.post(
                url,
                json={
                    "chat_id": CONFIG.telegram_chat_id,
                    "text":    msg,
                    "disable_web_page_preview": True,
                },
                timeout=_aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass
