"""
AdaptiveEngine — Learning module that reads journal.jsonl and adjusts strategy parameters.

Reads D:/claude/polybot/logs/journal.jsonl on startup and every 10 minutes.
Calculates real win rates per market category and P&L by strategy.
Exposes adjusted parameters for other modules to consume.

Rules:
  - 0 wins and >3 losses: reduce kelly fraction by 50%
  - win_rate > 70%: increase kelly fraction by 20% (max 0.35)
  - Logs adjustment summary every hour
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# ── Constants ─────────────────────────────────────────────────────────────────
_JOURNAL_PATH      = Path("logs/journal.jsonl")
_REFRESH_INTERVAL  = 600   # re-read journal every 10 minutes
_LOG_INTERVAL      = 3600  # log adjustment summary every hour

# Kelly fraction defaults (mirrors copy_trader.py values)
_DEFAULT_KELLY     = 0.06
_KELLY_MIN         = 0.01
_KELLY_MAX         = 0.35

# Price range hard limits (per task constraints: never <0.60 or >0.95)
_PRICE_MIN_FLOOR   = 0.60
_PRICE_MAX_CEILING = 0.95

# Strategy defaults
_DEFAULT_MIN_PRICE = 0.65
_DEFAULT_MAX_PRICE = 0.92

# Win rate → kelly multiplier table (applied on top of the strategy's base fraction)
# Each tuple: (wr_min_inclusive, multiplier)
# Evaluated in order; first matching bucket wins.
# Rationale:
#   WR < 25%: below FLB break-even for $0.03-$0.09 entries → cut to 0.25x (protect capital)
#   WR 25-35%: weak edge → cut to 0.50x
#   WR 35-50%: uncertain edge → cut to 0.75x
#   WR 50-65%: neutral → keep at 1.00x
#   WR 65-80%: confirmed edge → boost 1.50x
#   WR  > 80%: strong edge → boost 2.00x (hard cap at KELLY_MAX)
_WR_KELLY_TABLE: list[tuple[float, float]] = [
    (0.80, 2.00),
    (0.65, 1.50),
    (0.50, 1.00),
    (0.35, 0.75),
    (0.25, 0.50),
    (0.00, 0.25),   # catch-all: any WR below 25%
]

# Minimum trades before adjustments kick in (raised from 4 → 10 for motor_c)
_MIN_TRADES_FOR_ADJUST = 10


@dataclass
class StrategyStats:
    wins:      int   = 0
    losses:    int   = 0
    pnl:       float = 0.0
    total_usdc: float = 0.0

    @property
    def n(self) -> int:
        return self.wins + self.losses

    @property
    def win_rate(self) -> float:
        if self.n == 0:
            return 0.0
        return self.wins / self.n

    @property
    def avg_pnl(self) -> float:
        if self.n == 0:
            return 0.0
        return self.pnl / self.n


@dataclass
class CategoryStats:
    wins:       int   = 0
    losses:     int   = 0
    pnl:        float = 0.0
    avg_entry:  float = 0.0
    entry_sum:  float = 0.0

    @property
    def n(self) -> int:
        return self.wins + self.losses

    @property
    def win_rate(self) -> float:
        if self.n == 0:
            return 0.0
        return self.wins / self.n

    @property
    def avg_entry_price(self) -> float:
        if self.n == 0:
            return 0.0
        return self.entry_sum / self.n


@dataclass
class AdaptedParams:
    """Parameters adjusted by AdaptiveEngine for a given strategy."""
    strategy:              str
    kelly_fraction:        float
    min_price:             float
    max_price:             float
    confidence:            float   # 0.0–1.0, based on win rate and sample size
    win_rate:              float
    n_trades:              int
    last_updated:          float   = field(default_factory=time.time)


class AdaptiveEngine:
    """
    Learning module that monitors journal.jsonl and adjusts trading parameters.

    Usage:
        from engine.modules.adaptive_engine import AdaptiveEngine

        ae = AdaptiveEngine()
        await ae.start()          # starts background refresh loop

        params = ae.get_params("swisstony")
        kelly  = params.kelly_fraction
        ...
    """

    def __init__(self, journal_path: Path = _JOURNAL_PATH):
        self._journal_path = journal_path
        self._last_read:   float = 0.0
        self._last_log:    float = 0.0

        # Per-strategy stats: strategy_name → StrategyStats
        self._strategy_stats: dict[str, StrategyStats] = defaultdict(StrategyStats)

        # Per-category stats: market_type → CategoryStats
        self._category_stats: dict[str, CategoryStats] = defaultdict(CategoryStats)

        # Adjusted params cache: strategy_name → AdaptedParams
        self._params_cache: dict[str, AdaptedParams] = {}

        # Kelly multiplier cache: strategy_name → float (0.25–2.0 scaling factor)
        self._kelly_mult_cache: dict[str, float] = {}

        # Adjusted price range (global, updated based on category performance)
        self._adjusted_min_price: float = _DEFAULT_MIN_PRICE
        self._adjusted_max_price: float = _DEFAULT_MAX_PRICE

        # Global stats
        self._total_pnl:    float = 0.0
        self._total_trades: int   = 0

        logging.info("[ADAPTIVE] AdaptiveEngine iniciado")

    # ── Public API ─────────────────────────────────────────────────────────────

    def get_params(self, strategy: str) -> AdaptedParams:
        """Get adjusted parameters for a strategy. Returns defaults if no data."""
        if strategy in self._params_cache:
            return self._params_cache[strategy]
        return AdaptedParams(
            strategy=strategy,
            kelly_fraction=_DEFAULT_KELLY,
            min_price=self._adjusted_min_price,
            max_price=self._adjusted_max_price,
            confidence=0.5,
            win_rate=0.0,
            n_trades=0,
        )

    @property
    def adjusted_min_price(self) -> float:
        return self._adjusted_min_price

    @property
    def adjusted_max_price(self) -> float:
        return self._adjusted_max_price

    def strategy_confidence(self, strategy: str) -> float:
        """Returns confidence score 0.0-1.0 for a strategy."""
        return self.get_params(strategy).confidence

    def adjusted_kelly_fraction(self, strategy: str) -> float:
        """Returns the kelly fraction adjusted by historical performance."""
        return self.get_params(strategy).kelly_fraction

    def kelly_multiplier(self, strategy: str) -> float:
        """
        Returns a scaling multiplier (0.25–2.0) for the strategy's kelly fraction,
        derived from rolling win rate. Returns 1.0 (no change) if insufficient data.

        Usage in Motor C:
            base_kf = 0.25   # Kondratyev 1/4 Kelly
            kf = base_kf * adaptive_engine.kelly_multiplier("motor_c")
            ok, stake, p_real, _ = should_enter(..., kelly_fraction=kf)
        """
        return self._kelly_mult_cache.get(strategy, 1.0)

    def get_category_stats(self, market_type: str) -> CategoryStats:
        """Returns raw stats for a market category."""
        return self._category_stats.get(market_type, CategoryStats())

    def get_strategy_stats(self, strategy: str) -> StrategyStats:
        """Returns raw stats for a strategy."""
        return self._strategy_stats.get(strategy, StrategyStats())

    def get_summary(self) -> dict:
        """Returns a JSON-serializable summary of all stats and adjustments."""
        return {
            "total_trades": self._total_trades,
            "total_pnl":    round(self._total_pnl, 2),
            "global_wr":    round(
                sum(s.wins for s in self._strategy_stats.values()) /
                max(1, self._total_trades), 3
            ),
            "adjusted_min_price": self._adjusted_min_price,
            "adjusted_max_price": self._adjusted_max_price,
            "strategies": {
                name: {
                    "wins":         s.wins,
                    "losses":       s.losses,
                    "win_rate":     round(s.win_rate, 3),
                    "pnl":          round(s.pnl, 2),
                    "avg_pnl":      round(s.avg_pnl, 3),
                    "kelly_adj":    round(self.adjusted_kelly_fraction(name), 4),
                    "confidence":   round(self.strategy_confidence(name), 3),
                }
                for name, s in self._strategy_stats.items()
            },
            "categories": {
                cat: {
                    "wins":          c.wins,
                    "losses":        c.losses,
                    "win_rate":      round(c.win_rate, 3),
                    "pnl":           round(c.pnl, 2),
                    "avg_entry":     round(c.avg_entry_price, 3),
                }
                for cat, c in self._category_stats.items()
            },
        }

    # ── Background task ────────────────────────────────────────────────────────

    async def start(self):
        """Start the background refresh loop. Run with asyncio.create_task()."""
        logging.info("[ADAPTIVE] Iniciando loop de aprendizaje (refresh cada 10 min)")
        await self._refresh()
        while True:
            await asyncio.sleep(_REFRESH_INTERVAL)
            await self._refresh()

    async def run(self):
        """Alias for start() — compatible with engine task runner."""
        await self.start()

    # ── Core logic ─────────────────────────────────────────────────────────────

    async def _refresh(self):
        """Re-read journal and recompute all adjustments."""
        try:
            trades = self._read_journal()
            self._compute_stats(trades)
            self._compute_adjustments()
            self._last_read = time.time()

            now = time.time()
            if now - self._last_log >= _LOG_INTERVAL:
                self._log_summary()
                self._last_log = now

        except Exception as e:
            logging.error(f"[ADAPTIVE] Error en refresh: {e}", exc_info=True)

    def _read_journal(self) -> list[dict]:
        """Read all trades from journal.jsonl. Returns empty list on error."""
        if not self._journal_path.exists():
            logging.debug(f"[ADAPTIVE] {self._journal_path} no encontrado")
            return []
        try:
            trades = []
            text = self._journal_path.read_text(encoding="utf-8")
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    trades.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            return trades
        except Exception as e:
            logging.warning(f"[ADAPTIVE] Error leyendo journal: {e}")
            return []

    def _compute_stats(self, trades: list[dict]):
        """Compute per-strategy and per-category stats from raw trades."""
        strategy_stats: dict[str, StrategyStats] = defaultdict(StrategyStats)
        category_stats: dict[str, CategoryStats] = defaultdict(CategoryStats)
        total_pnl = 0.0
        resolved_count = 0

        for t in trades:
            # Skip open/unresolved positions (pnl=null until market settles)
            if t.get("pnl") is None or t.get("won") is None:
                continue

            # Skip legacy exit_sell artifacts (old Motor C code wrote gross proceeds as pnl,
            # not net profit — these inflate WR and PnL incorrectly)
            if t.get("title", "") == "motor_c_exit_sell":
                continue

            leader      = t.get("leader", "unknown")
            mtype       = t.get("market_type", "other")
            pnl         = float(t.get("pnl") or 0.0)
            size_usdc   = float(t.get("size_usdc") or 0.0)
            entry_price = float(t.get("entry_price") or 0.0)
            # Derive won from pnl > 0 (reliable) — old journal entries used cheap_won
            # which was True even when the net result was a loss due to fees/partial fills
            won         = pnl > 0

            # Strategy stats
            s = strategy_stats[leader]
            if won:
                s.wins += 1
            else:
                s.losses += 1
            s.pnl        += pnl
            s.total_usdc += size_usdc

            # Category stats
            c = category_stats[mtype]
            if won:
                c.wins += 1
            else:
                c.losses += 1
            c.pnl       += pnl
            c.entry_sum += entry_price

            total_pnl += pnl
            resolved_count += 1

        self._strategy_stats = strategy_stats
        self._category_stats = category_stats
        self._total_pnl      = total_pnl
        self._total_trades   = resolved_count  # only resolved trades count

    def _compute_adjustments(self):
        """Apply adjustment rules to produce AdaptedParams for each strategy."""
        cache: dict[str, AdaptedParams] = {}

        # Adjust global price range from category stats
        self._adjust_global_price_range()

        mult_cache: dict[str, float] = {}

        for name, s in self._strategy_stats.items():
            # Default: no adjustment until enough data
            kelly = _DEFAULT_KELLY
            kelly_mult = 1.0

            if s.n >= _MIN_TRADES_FOR_ADJUST:
                wr = s.win_rate

                # WR table: find the multiplier for this win rate
                for wr_min, mult in _WR_KELLY_TABLE:
                    if wr >= wr_min:
                        kelly_mult = mult
                        break

                kelly = max(_KELLY_MIN, min(_KELLY_MAX, _DEFAULT_KELLY * kelly_mult))
                logging.debug(
                    f"[ADAPTIVE] {name}: WR={wr:.0%} ({s.wins}W/{s.losses}L) "
                    f"→ kelly_mult={kelly_mult:.2f}x kelly={kelly:.4f}"
                )

            mult_cache[name] = kelly_mult

            # Confidence: sigmoid-like based on sample size and win rate
            confidence = self._calc_confidence(s)

            cache[name] = AdaptedParams(
                strategy=name,
                kelly_fraction=max(_KELLY_MIN, min(_KELLY_MAX, kelly)),
                min_price=self._adjusted_min_price,
                max_price=self._adjusted_max_price,
                confidence=confidence,
                win_rate=s.win_rate,
                n_trades=s.n,
                last_updated=time.time(),
            )

        self._params_cache = cache
        self._kelly_mult_cache = mult_cache

    def _adjust_global_price_range(self):
        """
        Adjust the global min/max price range based on category performance.
        Only tightens or keeps current range — never violates hard limits.
        """
        # Use sports stats (dominant category) to validate price range
        sports = self._category_stats.get("sports")
        if sports is None or sports.n < 5:
            return

        # If sports WR is above 65% overall, keep current min_price
        # If category has avg entry below 0.65 with poor WR, consider raising floor
        avg_entry = sports.avg_entry_price
        wr        = sports.win_rate

        # Raise min_price if observed WR at lower entries is poor
        # (conservative: only raise to 0.65 if already at 0.60 default)
        if avg_entry < 0.65 and wr < 0.50 and sports.n >= 8:
            new_min = min(0.65, _DEFAULT_MIN_PRICE)
            self._adjusted_min_price = max(new_min, _PRICE_MIN_FLOOR)
        else:
            self._adjusted_min_price = max(_DEFAULT_MIN_PRICE, _PRICE_MIN_FLOOR)

        # Keep max price within ceiling
        self._adjusted_max_price = min(_DEFAULT_MAX_PRICE, _PRICE_MAX_CEILING)

    def _calc_confidence(self, s: StrategyStats) -> float:
        """
        Calculate confidence 0.0–1.0 for a strategy.
        Blend of sample size maturity and win rate performance.
        """
        if s.n == 0:
            return 0.5

        # Sample size factor: saturates at n=20
        size_factor = min(s.n / 20.0, 1.0)

        # Win rate factor: above 0.5 is positive, below is negative
        wr_factor = s.win_rate

        # Blend: 40% size, 60% WR
        confidence = 0.40 * size_factor + 0.60 * wr_factor
        return max(0.0, min(1.0, confidence))

    def _log_summary(self):
        """Log a human-readable summary of all adjustments."""
        summary = self.get_summary()
        logging.info(
            f"[ADAPTIVE] *** RESUMEN HORARIO ***\n"
            f"  Trades totales: {summary['total_trades']} | "
            f"PnL total: ${summary['total_pnl']:+.2f} | "
            f"WR global: {summary['global_wr']:.0%}\n"
            f"  Rango precios ajustado: [{summary['adjusted_min_price']:.2f}, "
            f"{summary['adjusted_max_price']:.2f}]"
        )
        for name, st in summary["strategies"].items():
            logging.info(
                f"  [{name}] WR={st['win_rate']:.0%} ({st['wins']}W/{st['losses']}L) "
                f"PnL=${st['pnl']:+.2f} avg=${st['avg_pnl']:+.3f} "
                f"kelly={st['kelly_adj']:.4f} conf={st['confidence']:.2f}"
            )
        for cat, cs in summary["categories"].items():
            logging.info(
                f"  [{cat}] WR={cs['win_rate']:.0%} "
                f"({cs['wins']}W/{cs['losses']}L) "
                f"PnL=${cs['pnl']:+.2f} avg_entry={cs['avg_entry']:.3f}"
            )


# ── Singleton for shared access ───────────────────────────────────────────────
_instance: Optional[AdaptiveEngine] = None


def get_adaptive_engine() -> AdaptiveEngine:
    """Get or create the global AdaptiveEngine singleton."""
    global _instance
    if _instance is None:
        _instance = AdaptiveEngine()
    return _instance
