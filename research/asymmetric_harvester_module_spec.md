# AsymmetricHarvester — Consolidated Module Implementation Spec

> Created: 2026-04-16
> Companion to: motor_ac_strategy_deep_dive.md
> Status: IMPLEMENTATION-READY spec (a developer can build straight from this)

---

## 1. Why one module instead of two

Motor A and Motor C share 80% of infrastructure:

| Shared resource | Motor A | Motor C |
|---|---|---|
| Market discovery | ✓ | ✓ |
| Snapshot loop | ✓ | ✓ |
| Binance price cache | ✓ | ✓ |
| CLOB price fetcher | ✓ | ✓ |
| Orderbook depth cache | ✓ | ✓ |
| Budget coordination | ✓ | ✓ |
| Correlation guards | ✓ | ✓ |
| Journal writer | ✓ | ✓ |
| Kill switch | ✓ | ✓ |
| Dashboard emitter | ✓ | ✓ |

Only the ENTRY CRITERIA differ. Building as one module saves 200+ lines of duplication and — crucially — enables the cross-motor coordination from §5 of the deep-dive spec.

---

## 2. Module skeleton — `engine/modules/asymmetric_harvester.py`

```python
"""
AsymmetricHarvester — Motor A (LSE Winner) + Motor C (Whipsaw Loser).

Runs both harvesting strategies over a shared discovery + state pool.
Coordinates budget, correlation, and circuit breakers across both motors.
"""

from __future__ import annotations
import asyncio
import logging
import time
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import aiohttp

from core.config import CONFIG
from core.kill_switch import KillSwitch
from engine.modules.trade_journal import TradeJournal, JournalEntry

log = logging.getLogger("ASYM")

GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"
BINANCE   = "https://api.binance.com/api/v3/ticker/price"
BINANCE_K = "https://api.binance.com/api/v3/klines"

# -- Asset configuration --
ASSETS = {
    "BTC":  {"sym": "BTCUSDT",  "prefix": "btc-updown-",  "delta_pct": 0.0005},
    "ETH":  {"sym": "ETHUSDT",  "prefix": "eth-updown-",  "delta_pct": 0.0005},
    "SOL":  {"sym": "SOLUSDT",  "prefix": "sol-updown-",  "delta_pct": 0.0008},
    "XRP":  {"sym": "XRPUSDT",  "prefix": "xrp-updown-",  "delta_pct": 0.0006},
    "DOGE": {"sym": "DOGEUSDT", "prefix": "doge-updown-", "delta_pct": 0.0008},
    "BNB":  {"sym": "BNBUSDT",  "prefix": "bnb-updown-",  "delta_pct": 0.0005},
}

TF_DURATION = {"5m": 300, "15m": 900, "1h": 3600}

CORRELATION_CLUSTERS = {
    "crypto_major": {"BTC", "ETH"},
    "crypto_minor": {"SOL", "XRP", "DOGE", "BNB"},
}

# -- Motor A parameters --
MOTOR_A_ENABLED       = True
MOTOR_A_WINDOW_END_S  = 8           # latest entry: T-8s
MOTOR_A_WINDOW_START_S = 35         # earliest entry: T-35s
MOTOR_A_ASK_MIN       = 0.70        # buy zone lower bound
MOTOR_A_ASK_MAX       = 0.82        # buy zone upper bound
MOTOR_A_OPP_ASK_MAX   = 0.15        # opposite side ask must be <=
MOTOR_A_FRAC          = 0.60        # 60% of total budget
MOTOR_A_MAX_CONCURRENT = 3
MOTOR_A_WR_BUCKET     = 0.759       # historical WR for ask in [0.70, 0.80)

# -- Motor C parameters --
MOTOR_C_ENABLED       = True
MOTOR_C_WINDOW_START_S = 270         # earliest: T-270s (start of window)
MOTOR_C_WINDOW_END_S  = 120          # latest: T-120s
MOTOR_C_ASK_MIN       = 0.02
MOTOR_C_ASK_MAX       = 0.08
MOTOR_C_OPP_ASK_MIN   = 0.80
MOTOR_C_FRAC          = 0.40         # 40% of total budget
MOTOR_C_MAX_CONCURRENT = 10
MOTOR_C_WR_BUCKET     = 0.053       # average WR for ask in [0.02, 0.10)
MOTOR_C_TP1_MULT      = 2.0
MOTOR_C_TP2_MULT      = 4.0
MOTOR_C_TP1_FRAC      = 0.40         # 40% of tokens at TP1
MOTOR_C_TP2_FRAC      = 0.30         # 30% at TP2
MOTOR_C_HOLD_FRAC     = 0.30         # 30% lottery-hold

# -- Cross-motor parameters --
BUDGET_TOTAL          = 10.00        # user-configured total budget
PER_TRADE_MAX_PCT     = 0.04         # 4% of bankroll per trade
CLUSTER_COOLDOWN_S    = 600          # 10 min cooldown between cluster entries
SESSION_DD_TIER1      = 0.15         # reduce sizes 50%
SESSION_DD_TIER2      = 0.30         # disable Motor C
SESSION_DD_TIER3      = 0.50         # halt all 6h
SESSION_DD_TIER4      = 0.70         # halt until manual restart

# -- Polling parameters --
DISCOVER_INTERVAL_S   = 30
SNAPSHOT_INTERVAL_S   = 2
POSITION_POLL_S       = 5
```

---

## 3. Core data classes

```python
@dataclass
class TrackedMarket:
    """One market being monitored (not necessarily traded)."""
    asset: str
    slug: str
    condition_id: str
    end_ts: float
    open_ts: float           # derived from slug
    timeframe: str           # "5m" | "15m" | "1h"
    yes_token: str
    no_token: str
    true_open_px: Optional[float] = None
    snapshot_ts: Optional[float] = None
    market_volume: float = 0.0
    last_ask_check_ts: float = 0.0
    # Motor A state
    motor_a_fired: bool = False
    # Motor C state  
    motor_c_fired: bool = False
    # Active position ref (if any)
    open_position_id: Optional[str] = None


@dataclass
class ActivePosition:
    """A placed order that's live or filled."""
    position_id: str
    motor: str                    # "A" | "C"
    market: TrackedMarket
    direction: str                # "UP" | "DOWN" (Motor A) or "WINNER"/"LOSER" labels (Motor C)
    token_bought: str
    tokens: float
    entry_ask: float
    opp_ask_at_entry: float
    entry_ts: float
    stake_usdc: float
    tp1_order_id: Optional[str] = None
    tp2_order_id: Optional[str] = None
    tp1_filled: bool = False
    tp2_filled: bool = False
    remaining_tokens: float = 0.0    # after TP fills
    exit_reason: Optional[str] = None
    exit_price: Optional[float] = None
    realized_pnl: float = 0.0
    conf_history: list = field(default_factory=list)


@dataclass
class SessionStats:
    """Accumulated session metrics."""
    motor_a_trades: int = 0
    motor_a_wins: int = 0
    motor_a_pnl: float = 0.0
    motor_c_trades: int = 0
    motor_c_wins: int = 0
    motor_c_pnl: float = 0.0
    total_pnl: float = 0.0
    dd_tier: int = 0  # 0=normal, 1/2/3/4=escalating
    last_cluster_entry: dict = field(default_factory=dict)  # cluster_name -> ts
```

---

## 4. Class structure

```python
class AsymmetricHarvester:
    def __init__(self, client, kill_switch: KillSwitch, log_hub=None,
                 budget_total: float = BUDGET_TOTAL,
                 live_mode: bool = False,
                 journal: Optional[TradeJournal] = None):
        self.client = client
        self.kill = kill_switch
        self.log_hub = log_hub
        self.budget_total = budget_total
        self.live_mode = live_mode
        self.journal = journal
        
        # State
        self.tracked: dict[str, TrackedMarket] = {}
        self.positions: dict[str, ActivePosition] = {}
        self.stats = SessionStats()
        
        # Caches
        self._binance_cache: dict[str, tuple[float, float]] = {}  # sym -> (ts, price)
        self._orderbook_cache: dict[str, tuple[float, dict]] = {}  # token_id -> (ts, book)
        
        # HTTP session
        self.session: Optional[aiohttp.ClientSession] = None

    # ---------- Lifecycle ----------
    async def run(self):
        """Main entry point — schedules all sub-loops."""
        self.session = aiohttp.ClientSession()
        log.info(
            f"[ASYM] booting | live={self.live_mode} | budget=${self.budget_total:.2f} "
            f"| motor_a={MOTOR_A_ENABLED} motor_c={MOTOR_C_ENABLED}"
        )
        await asyncio.gather(
            self._discover_loop(),
            self._snapshot_loop(),
            self._motor_a_loop(),
            self._motor_c_loop(),
            self._position_manager_loop(),
            self._resolver_loop(),
            self._stats_loop(),
        )

    # ---------- Market discovery ----------
    async def _discover_loop(self): ...
    async def _snapshot_loop(self): ...    # fetches true_open_px per market
    
    # ---------- Entry evaluation (motor-specific) ----------
    async def _motor_a_loop(self): ...
    async def _motor_c_loop(self): ...
    async def _evaluate_motor_a(self, t: TrackedMarket) -> bool: ...
    async def _evaluate_motor_c(self, t: TrackedMarket) -> bool: ...
    
    # ---------- Shared guards ----------
    def _can_enter(self, motor: str, asset: str) -> tuple[bool, str]: ...
    def _kelly_size(self, motor: str, ask: float) -> float: ...
    
    # ---------- Order placement ----------
    async def _place_entry(self, t, motor, token, ask, stake) -> Optional[ActivePosition]: ...
    async def _place_take_profit(self, pos: ActivePosition): ...
    async def _cancel_orders(self, pos: ActivePosition): ...
    
    # ---------- Position management ----------
    async def _position_manager_loop(self): ...
    async def _check_stop_loss(self, pos: ActivePosition) -> bool: ...
    async def _check_ttl(self, pos: ActivePosition) -> bool: ...
    
    # ---------- Resolution handling ----------
    async def _resolver_loop(self): ...
    async def _harvest_resolution(self, pos: ActivePosition, outcome: dict): ...
    
    # ---------- Observability ----------
    async def _stats_loop(self): ...
    def _emit_dashboard_update(self, pos: ActivePosition, event: str): ...
```

---

## 5. Kelly sizing by price bucket — real numbers

### 5.1 The formula

```
f_kelly = (b × p - q) / b

where:
  p = WR (probability of winning, from historical bucket)
  q = 1 - p
  b = payoff ratio = (1 - ask) / ask
  f_kelly = fraction of bankroll to risk
```

### 5.2 Motor A Kelly table (ask ∈ [0.70, 0.82])

Using empirical WR from parquet backtest per sub-bucket:

| Ask | WR (empirical) | b = (1-ask)/ask | f_kelly | f_clamped (max 4%) | $5 bank → stake |
|---|---|---|---|---|---|
| 0.70 | 74.0% | 0.429 | 39.4% | **4.00%** | $0.20 |
| 0.72 | 75.5% | 0.389 | 38.8% | **4.00%** | $0.20 |
| 0.74 | 76.5% | 0.351 | 38.2% | **4.00%** | $0.20 |
| 0.76 | 77.2% | 0.316 | 37.0% | **4.00%** | $0.20 |
| 0.78 | 78.8% | 0.282 | 36.9% | **4.00%** | $0.20 |
| 0.80 | 84.8% | 0.250 | **24.4%** | **4.00%** | $0.20 |
| 0.82 | 85.3% | 0.220 | 17.4% | **4.00%** | $0.20 |

**Observation:** raw Kelly wants 15-40% of bankroll per trade — too aggressive. Our cap of 4% keeps us conservative. At $10 budget total × 0.6 Motor A frac = $6 Motor A bank × 4% = **$0.24 per Motor A trade**.

But 4% cap is applied to TOTAL bankroll ($382), not motor allocation. So Motor A trades can be up to $382 × 0.04 = $15.28. The REAL limit is the per-motor budget of $6 divided across MAX_CONCURRENT=3 positions = **$2 per Motor A position max**.

**Practical Motor A stake:** `min($2, bankroll_motor_a_free)` — subject to Kelly floor for EV.

### 5.3 Motor C Kelly table (ask ∈ [0.02, 0.08])

Kelly for lottery-style bets needs careful treatment. Raw Kelly produces massive fractions because payoff is 10-50x. But variance is huge.

| Ask | WR (empirical) | b = (1-ask)/ask | f_kelly (raw) | f_fraction_kelly (1/4) | $4 bank → stake |
|---|---|---|---|---|---|
| 0.02 | 2.6% | 49.0 | **1.60%** | 0.40% | $0.016 |
| 0.03 | 3.5% | 32.3 | **0.51%** | 0.13% | $0.005 |
| 0.04 | 4.5% | 24.0 | **0.00%** | 0.00% | $0.000 |
| 0.05 | 5.5% | 19.0 | **0.47%** | 0.12% | $0.005 |
| 0.06 | 6.5% | 15.7 | **0.42%** | 0.11% | $0.004 |
| 0.07 | 7.4% | 13.3 | **0.41%** | 0.10% | $0.004 |
| 0.08 | 8.3% | 11.5 | **0.34%** | 0.09% | $0.003 |

**Observation:** raw Kelly says $0.02 bets deserve 1.6% of bank ($0.064 on $4 Motor C bank). Using 1/4 Kelly (conservative for high-variance), $0.016-$0.005.

**But:** Motor C edge is +$0.007/token AT $0.02 ask. With $0.016 stake → 0.8 tokens → expected value ≈ $0.006 per trade. Fees + gas = $0.004. Net EV ≈ $0.002 per trade. Very marginal.

**Better Motor C sizing approach — fixed stake with aggregate cap:**
```python
MOTOR_C_FIXED_STAKE = 0.30     # $0.30 per Motor C trade
MOTOR_C_AGGREGATE_MAX = 4.00   # max $4 outstanding across all Motor C positions
```

At $0.30 stake per trade, $0.02 ask buys 15 tokens. Expected payoff on win = 15 × $0.98 = $14.70. Loss = $0.30. EV = 0.026 × $14.70 − 0.974 × $0.30 = $0.382 − $0.292 = **+$0.090 per trade**.

Over 20 trades/day → +$1.80/day expected from Motor C. Annualized: +$650 on $4 rotating capital. That's **162x annual return** (with high variance, of course).

### 5.4 Implementation of _kelly_size()

```python
def _kelly_size(self, motor: str, ask: float) -> float:
    """Return stake in USDC for given motor and ask price."""
    if motor == "A":
        # Use Kelly fraction but cap conservatively
        p = self._wr_bucket_motor_a(ask)   # lookup WR bucket
        if p <= ask:
            return 0.0   # no edge
        b = (1.0 - ask) / ask
        f_raw = (b * p - (1 - p)) / b
        f_clamped = min(0.04, max(0.0, f_raw))
        motor_a_bank = self.budget_total * MOTOR_A_FRAC
        # Size capped by motor bank and per-trade cap
        size = min(motor_a_bank * f_clamped, 2.0, motor_a_bank * 0.33)
        # 0.33 ensures at least 3 concurrent positions possible
        return round(size, 2)
    
    elif motor == "C":
        # Fixed stake for lottery-style; don't let Kelly blow up
        return 0.30   # $0.30 per Motor C entry
    
    return 0.0


def _wr_bucket_motor_a(self, ask: float) -> float:
    """Empirical WR from parquet backtest."""
    if ask < 0.72:  return 0.740
    if ask < 0.74:  return 0.755
    if ask < 0.76:  return 0.765
    if ask < 0.78:  return 0.772
    if ask < 0.80:  return 0.788
    if ask < 0.82:  return 0.848
    return 0.848
```

### 5.5 Drawdown-adjusted sizing

```python
def _apply_dd_multiplier(self, base_size: float) -> float:
    """Scale down based on session drawdown tier."""
    dd_pct = -self.stats.total_pnl / self.budget_total if self.stats.total_pnl < 0 else 0
    
    if dd_pct >= SESSION_DD_TIER4:
        return 0.0   # halt
    if dd_pct >= SESSION_DD_TIER3:
        return 0.0   # halt 6h
    if dd_pct >= SESSION_DD_TIER2:
        return base_size if self._current_motor == "A" else 0.0   # no C
    if dd_pct >= SESSION_DD_TIER1:
        return base_size * 0.5   # reduce all by 50%
    return base_size
```

---

## 6. The `_can_enter()` guard — all correlation + DD rules

```python
def _can_enter(self, motor: str, asset: str) -> tuple[bool, str]:
    """Returns (allowed, reason_if_not)."""
    # 1. Kill switch check
    if self.kill.is_active():
        return False, "kill_switch_active"
    
    # 2. Drawdown tier check
    dd_pct = -self.stats.total_pnl / self.budget_total if self.stats.total_pnl < 0 else 0
    if dd_pct >= SESSION_DD_TIER4:
        return False, f"dd_halt tier={dd_pct:.1%}"
    if dd_pct >= SESSION_DD_TIER3:
        return False, f"dd_halt_6h tier={dd_pct:.1%}"
    if dd_pct >= SESSION_DD_TIER2 and motor == "C":
        return False, "dd_tier2_motor_c_disabled"
    
    # 3. Per-motor concurrent limit
    active_a = sum(1 for p in self.positions.values() if p.motor == "A" and p.exit_reason is None)
    active_c = sum(1 for p in self.positions.values() if p.motor == "C" and p.exit_reason is None)
    if motor == "A" and active_a >= MOTOR_A_MAX_CONCURRENT:
        return False, f"motor_a_max ({active_a})"
    if motor == "C" and active_c >= MOTOR_C_MAX_CONCURRENT:
        return False, f"motor_c_max ({active_c})"
    
    # 4. Per-motor budget check
    motor_bank = self.budget_total * (MOTOR_A_FRAC if motor == "A" else MOTOR_C_FRAC)
    deployed = sum(p.stake_usdc for p in self.positions.values() 
                   if p.motor == motor and p.exit_reason is None)
    if deployed >= motor_bank * 0.95:
        return False, f"motor_budget_full ({deployed:.2f}/{motor_bank:.2f})"
    
    # 5. Same-asset guardrails
    asset_positions = [p for p in self.positions.values() 
                       if p.market.asset == asset and p.exit_reason is None]
    
    if motor == "A":
        # Motor A cannot enter same window that Motor C holds
        for p in asset_positions:
            if p.motor == "C" and p.market.slug == self._current_slug:
                return False, "motor_c_holds_same_window"
    if motor == "C":
        # Motor C cannot enter same window that Motor A holds
        for p in asset_positions:
            if p.motor == "A" and p.market.slug == self._current_slug:
                return False, "motor_a_holds_same_window"
    
    # 6. Correlation cooldown
    cluster = self._asset_cluster(asset)
    if cluster:
        last_entry_ts = self.stats.last_cluster_entry.get(cluster, 0)
        cooldown_remaining = CLUSTER_COOLDOWN_S - (time.time() - last_entry_ts)
        if cooldown_remaining > 0:
            max_motor = MOTOR_A_MAX_CONCURRENT if motor == "A" else MOTOR_C_MAX_CONCURRENT
            cluster_active = sum(1 for p in self.positions.values() 
                                if self._asset_cluster(p.market.asset) == cluster
                                and p.motor == motor
                                and p.exit_reason is None)
            if cluster_active >= (max_motor // 2):
                return False, f"cluster_cooldown {cooldown_remaining:.0f}s"
    
    return True, "ok"
```

---

## 7. Order lifecycle state machine

```
Motor A:
  IDLE -> evaluate_trigger -> PLACING_ENTRY
                             |
                             v
                        [FOK placed]
                       /            \
                [rejected]          [filled]
                    |                  |
                    v                  v
                SKIP               HOLDING
                                       |
                        +--------------+--------------+
                        |              |              |
                        v              v              v
                    [T-15s]       [stop_loss]    [resolution]
                   kill_check      triggered      reached
                        |              |              |
                        v              v              v
                    EXIT_KILL      EXIT_STOP      EXIT_RESOLVE

Motor C:
  IDLE -> evaluate_trigger -> PLACING_ENTRY
                             |
                             v
                        [GTC placed, 60s TTL]
                       /            \
                [expired]          [filled]
                    |                  |
                    v                  v
                SKIP              PLACING_TPS
                                        |
                                        v
                                   [TP1 + TP2 placed]
                                        |
                         +------+-------+--------+-----+
                         |      |       |        |     |
                         v      v       v        v     v
                      TP1    TP2   both    stop   T-30s
                     FILL   FILL   filled   loss   cancel
                         \      \     /       \     /
                          v      v   v        v   v
                          PARTIAL_OUT    FULL_OUT    EXIT_TTL_RESIDUAL
                                               |
                                               v
                                          EXIT_RESOLVE
```

---

## 8. The single most dangerous bug to watch

### Motor C race condition

After fill, we want to place TP1 + TP2 limits. But between the fill event and our TP placement (network round-trip ~300ms), the ask can move. If ask goes from $0.05 → $0.35 while we're placing TPs, our TP1 at $0.10 is instantly stale.

### Mitigation

1. **Place TPs as soon as fill is confirmed** — no post-fill processing
2. **TP prices are absolute, not relative**, so momentum doesn't invalidate them
3. **On TP placement failure**, FIRST cancel any partial TPs, THEN place market-sell of remaining
4. **Never assume TPs are live** — always check order status before counting on them

---

## 9. Observability — metrics to emit to dashboard

Per-position (on every state change):
```python
{
  "event": "asym_position_update",
  "position_id": pos.position_id,
  "motor": pos.motor,
  "asset": pos.market.asset,
  "slug": pos.market.slug,
  "token_bought": pos.token_bought,
  "entry_ask": pos.entry_ask,
  "current_ask": current_ask,        # NEW
  "opp_ask_at_entry": pos.opp_ask_at_entry,
  "stake": pos.stake_usdc,
  "tokens": pos.tokens,
  "tp1_price": pos.tp1_price,
  "tp1_filled": pos.tp1_filled,
  "tp2_price": pos.tp2_price,
  "tp2_filled": pos.tp2_filled,
  "unrealized_pnl": pos.tokens * (current_ask - pos.entry_ask),
  "secs_to_end": pos.market.end_ts - time.time(),
  "state": pos.state,                  # "holding" | "tp1_filled" | "closed"
  "conf_score": pos.conf_history[-1]["score"] if pos.conf_history else None,
}
```

Per-motor (every 60s):
```python
{
  "event": "asym_motor_stats",
  "motor": "A",
  "trades_today": stats.motor_a_trades,
  "wins_today": stats.motor_a_wins,
  "wr": stats.motor_a_wins / max(stats.motor_a_trades, 1),
  "pnl_today": stats.motor_a_pnl,
  "open_count": sum(1 for p in self.positions.values() if p.motor == "A" and p.exit_reason is None),
  "deployed_usdc": sum(p.stake_usdc for p in self.positions.values() if p.motor == "A" and p.exit_reason is None),
  "budget_remaining": budget_total * MOTOR_A_FRAC - deployed,
}
```

---

## 10. Test coverage (before live)

### Unit tests
- [ ] Kelly sizing returns 0 when p <= ask (no edge)
- [ ] Kelly clamp never exceeds 4% of budget
- [ ] Motor C fixed stake is always $0.30
- [ ] DD tier multipliers reduce size correctly
- [ ] Correlation cooldown blocks cluster entries

### Integration tests (against recorded traces)
- [ ] Given discovery JSON, extract correct markets
- [ ] Given Binance kline, derive true_open correctly
- [ ] Given CLOB book, compute ask correctly
- [ ] Given entry + fills, compute P&L correctly (with fees)

### End-to-end paper mode
- [ ] 24h paper run with shadow logging
- [ ] Journal has motor tagging, full trajectory
- [ ] Resolution events correctly update stats
- [ ] Dashboard receives all events without drops

### Pre-live checklist
- [ ] Gates 1-4 of validation (see deep_dive spec §6) passed
- [ ] Drawdown circuit breakers tested by forcing simulated losses
- [ ] Kill switch propagates correctly
- [ ] Stop-loss triggers in test harness
- [ ] Orderbook depth check works as expected

---

## 11. Estimated line count

```
Data classes:         120 lines
Main class init:       60 lines
Discovery loop:        90 lines
Snapshot loop:         50 lines
Motor A evaluate:     110 lines
Motor C evaluate:      90 lines
_can_enter guard:      80 lines
_kelly_size + helpers: 50 lines
_place_entry + FOK:    90 lines
_place_take_profit:    60 lines
_position_manager:    100 lines
_resolver_loop:        70 lines
_stats_loop:           40 lines
Dashboard emitters:    60 lines
Error handling:       100 lines
------------------------------
Total:              ~1170 lines
```

Reasonable for a production trading module. Compare to `auto_btc.py` (~1400 lines, single-strategy).

---

## 12. Roll-out plan

| Week | Action | Gate |
|---|---|---|
| 1 | Build module, paper mode | 50+ paper trades, WR within backtest bounds |
| 2 | Paper mode continues, add confidence scorer shadow | 200+ paper trades, confidence shadow data |
| 3 | Micro-live $0.10 × 20 trades | Slippage ≤2%, reject rate ≤20% |
| 4 | Scale to $0.50 × 20 trades | Live EV ≥80% of paper EV |
| 5 | Scale to $1.00 × 30 trades | All metrics within ±5pp of backtest |
| 6+ | Full $10 budget deployed | Monitor weekly, rebalance fractions if drift |

**Only advance gates when ALL criteria pass. Revert on any failure.**
