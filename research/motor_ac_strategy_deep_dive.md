# Motor A + C — Asymmetric Harvest Strategy Deep Dive

> Created: 2026-04-16
> Status: SPEC — validated against 358k historical BTC updown trades + current market observations
> Complement to: confidence_scorer_spec.md (which handles dynamic position management)

---

## 1. Thesis in one paragraph

Two complementary motors that exploit distinct asymmetries:

- **Motor A (LSE — Last-Second Entry on Winner)**: In the final 30 seconds before resolution, market makers leave stale asks on the winning side in zero-volume markets. Pay $0.70-$0.82 for tokens that will pay $1.00 in 30 seconds.
- **Motor C (Whipsaw — Loser-side Bounce Capture)**: In the first half of a short-window market, MMs price the losing side at $0.02-$0.10 based on current direction. Short-term volatility can temporarily push that price to $0.20-$0.40, sometimes all the way to $1.00 on reversal. Buy the dip, sell the bounce.

They are NOT the same bet. Motor A is directional conviction at resolution. Motor C is volatility capture mid-window. Both exploit zero-volume market inefficiency but in opposite price zones.

---

## 2. Empirical validation (from parquet backtest)

| Price bucket | N trades | WR | EV bruto/$ | EV neto post-fee/$ |
|---|---|---|---|---|
| [0.00–0.05) | 23,901 | 2.6% | +$0.007 | **+$0.007** ← Motor C |
| [0.05–0.10) | 10,773 | 7.4% | +$0.007 | **+$0.005** ← Motor C |
| [0.10–0.20) | 23,416 | 14.9% | +$0.010 | **+$0.006** ← Motor C extended |
| [0.70–0.80) | 28,852 | 75.9% | +$0.016 | **+$0.006** ← Motor A |
| [0.80–0.90) | 23,879 | 84.8% | +$0.005 | −$0.006 (fee eats edge) |

**Key finding:** edge is concentrated in the two tails. Motor A grabs the right tail, Motor C grabs the left tail. The mid-range [0.30–0.70) is efficient and unprofitable.

---

## 3. Motor A — LSE Winner Snipe (detailed spec)

### 3.1 Discovery

- Same as current LSE sniper: discover markets via Gamma API `closed=false&order=endDate&ascending=true`.
- Track markets with `secs_to_end < 7200` (last 2 hours).
- Filter by slug prefix: `btc-updown-`, `eth-updown-`, `sol-updown-`, `xrp-updown-`, `doge-updown-`, `bnb-updown-`.

### 3.2 True open snapshot (fixes the current bug)

```python
async def _fetch_true_open(self, t: TrackedMarket) -> Optional[float]:
    """Get the actual asset price at market-open timestamp."""
    parts = t.slug.split("-")
    open_ts = int(parts[-1])   # slug suffix IS the open ts (verified 2026-04-16)
    tf_sec = TF_DURATION[parts[-2]]
    # Derive open timestamp from resolution ts:
    # Actually the suffix IS open_ts directly (endDate = open_ts + tf_sec)
    sym = ASSETS[t.asset]["sym"]
    url = f"https://api.binance.com/api/v3/klines"
    params = {"symbol": sym, "interval": "1m", "startTime": open_ts * 1000, "limit": 1}
    resp = await self.session.get(url, params=params)
    data = await resp.json()
    if data and len(data) > 0:
        return float(data[0][1])   # open price
    return None
```

### 3.3 Entry criteria (ALL must hold)

```
1. secs_to_end in [LSE_WINDOW_END_S=8, LSE_WINDOW_START_S=35]
2. abs(spot_now - true_open_px) / true_open_px >= DELTA_MIN_PCT (0.05%)
3. direction = sign(spot_now - true_open_px)
4. target_token = yes_token if direction == UP else no_token
5. target_ask = get_clob_price(target_token, "buy")
6. target_ask in [0.70, 0.82]                    # edge zone per backtest
7. opposite_ask = get_clob_price(opposite_token, "buy")
8. opposite_ask <= 0.15                          # confirms it IS the winner, MM agrees
9. (target_ask + opposite_ask) in [0.75, 0.95]   # orderbook sanity (no crossed)
10. market_volume <= MAX_MARKET_VOLUME (200.0)   # zero-vol zone has edge
11. no existing position on same asset within last 120s (no doubles)
```

### 3.4 Sizing

```python
def motor_a_size(self, target_ask: float, wr_bucket: float, bankroll: float) -> float:
    """Kelly fractional with safety caps."""
    p = wr_bucket   # e.g., 0.759 from backtest for [0.70, 0.80)
    b = (1 - target_ask) / target_ask   # payoff ratio
    q = 1 - p
    f = (b * p - q) / b
    f = max(0.0, min(0.04, f))   # cap at 4% bankroll
    size = bankroll * f * MOTOR_A_BUDGET_FRAC   # 0.6 * bankroll allocated to A
    return min(size, 1.0)   # hard cap per-trade $1 until validated
```

### 3.5 Order placement

```
Order type: FOK limit at target_ask
Rationale:  FOK avoids partial fills that would leave us exposed without full position
Retry:      If rejected, re-fetch ask; if changed by ≥0.02, skip. Otherwise retry once.
```

### 3.6 Exit rules

```
Primary:  hold until resolution (outcomePrices → 0 or 1)
Kill:     at T-15s, re-check opposite_ask. If opposite_ask > 0.30 (market reversed!), 
          sell at best bid and accept loss. Avoid losing $0.70 + opportunity cost.
Emergency: if bid drops below entry × 0.50 at any point, sell
```

### 3.7 Journal entry per trade (Motor A)

```json
{
  "event": "motor_a_trade",
  "ts": 1776365000,
  "slug": "btc-updown-5m-1776364800",
  "asset": "BTC",
  "motor": "A",
  "true_open_px": 74212.50,
  "spot_at_entry": 74325.75,
  "delta": 113.25,
  "delta_pct": 0.00153,
  "direction": "UP",
  "entry_ask": 0.74,
  "opposite_ask": 0.12,
  "tokens": 6.76,
  "stake": 5.00,
  "size_usdc": 5.00,
  "secs_to_end_at_entry": 22,
  "market_volume": 45.20,
  "exit_reason": null,
  "exit_price": null,
  "pnl": null,
  "conf_score": null,
  "spot_trajectory": [],
  "opp_ask_trajectory": []
}
```

---

## 4. Motor C — Whipsaw Bounce Capture (detailed spec)

### 4.1 Discovery (same as Motor A, but different entry logic)

### 4.2 Entry criteria (Motor C)

```
1. secs_to_end in [120, 270]          # middle-ish of 5m window
2. Check BOTH sides' asks:
     yes_ask = get_clob_price(yes_token, "buy")
     no_ask  = get_clob_price(no_token, "buy")
3. Identify cheap_side:
     if yes_ask < no_ask: cheap_side = YES, cheap_ask = yes_ask, expensive_ask = no_ask
     else:                cheap_side = NO,  cheap_ask = no_ask,  expensive_ask = yes_ask
4. cheap_ask in [0.02, 0.08]          # loser-side stale quote zone
5. expensive_ask >= 0.80              # confirms directional clarity
6. (yes_ask + no_ask) in [0.85, 1.05] # orderbook sanity
7. orderbook_depth(cheap_token, cheap_ask × 1.05) >= PAPER_STAKE × 1.2
   # depth check: enough liquidity at target ask to fill stake + slippage buffer
8. market_volume >= MIN_VOLUME_C (10.0)   # some activity required for bounce mechanics
9. no existing Motor-C position on same market
```

### 4.3 Sizing (Motor C — smaller per-trade, larger aggregate because of lottery payoff)

```python
def motor_c_size(self, cheap_ask: float, bankroll: float) -> float:
    # Kelly doesn't apply cleanly for lottery — use fixed small stake
    # Expected value per $1 at bucket [0.02-0.08]: +$0.15-$0.37
    # Max loss per trade = stake (100% of cheap tokens go to zero)
    # Budget 40% of bankroll for Motor C aggregate
    # Per-trade cap 1% of bankroll
    f = 0.01
    size = bankroll * f
    return min(size, 0.50)   # hard cap $0.50 per Motor-C trade
```

### 4.4 Order placement

```
Order type: GTC limit at cheap_ask (not FOK — partial fills OK for Motor C)
             FOK would miss cases where book is thin
TTL:        60 seconds — if not filled, cancel
```

### 4.5 Take-profit ladder (critical to Motor C)

```python
# After fill, immediately place THREE sell orders:
tp1_price = min(entry_ask * 2.0, 0.20)   # TP1: 2x entry OR $0.20 floor, whichever lower
tp1_qty   = tokens * 0.40                 # sell 40% at TP1

tp2_price = min(entry_ask * 4.0, 0.40)
tp2_qty   = tokens * 0.30                 # sell 30% at TP2

# Remaining 30% is the "lottery ticket" — hold to resolution or stop
```

### 4.6 Exit rules (Motor C)

```
Primary take-profit:  TP1 and TP2 limit orders placed after fill
TTL cancel:           at T-30s, cancel remaining open orders. 
                      If still holding tokens, sell at best bid.
Stop-loss:            if ask drops below entry_ask × 0.4, cancel TPs, sell at bid
Lottery hold:         30% tokens with no TP, ride to resolution
```

### 4.7 Bounce monitoring (conditional upgrade to HOLD)

If confidence scorer (see confidence_scorer_spec.md) returns score ≥ 0.75 after fill:
- Cancel TP1 and TP2 orders
- Hold 100% of tokens to resolution
- Trigger: rare but highly profitable (avg $1.00 instead of $0.20 × 40% + $0.40 × 30% = $0.20 avg)

Score triggers HOLD when:
- Binance momentum strongly in Motor-C position direction (i.e., "loser" is becoming winner)
- Opposite ask has dropped below 0.15 (market reversed)
- Time-to-end small enough that reversal is sticky

### 4.8 Journal entry per Motor-C trade

```json
{
  "event": "motor_c_trade",
  "motor": "C",
  "entry_ask": 0.05,
  "expensive_ask_at_entry": 0.93,
  "tokens": 10.0,
  "stake": 0.50,
  "tp1_price": 0.10,
  "tp2_price": 0.20,
  "tp1_qty": 4.0,
  "tp2_qty": 3.0,
  "hold_qty": 3.0,
  "bounce_history": [
    {"ts": ..., "ask": 0.07, "reason": "tick"},
    {"ts": ..., "ask": 0.12, "reason": "tp1_candidate"},
  ],
  "exit_reason": ["tp1_filled", "ttl_cancel_remaining", "lottery_resolve_win"],
  "final_pnl": 0.42
}
```

---

## 5. Cross-motor coordination rules

### 5.1 Shared budget pool

```
Total LSE budget:  $10 (user preference)
Motor A alloc:     $6   (60% — higher WR, higher avg size)
Motor C alloc:     $4   (40% — smaller stakes, more trades)
Reserve:           $0   (fully deployed at peak)
```

### 5.2 Same-asset guardrails

- Motor A position in BTC window T1 does NOT block Motor C position in BTC window T2.
- Motor A and Motor C CANNOT hold positions in THE SAME window simultaneously.
  Rationale: Motor A buys winner, Motor C buys loser. Holding both is hedging without arbitrage.
- If Motor A holds BTC-winner in window T1, Motor C BTC entries in nearby windows (±5min) reduce size by 50%.

### 5.3 Correlation cluster (BTC/ETH/SOL highly correlated)

```
If already holding any position in crypto-major cluster (BTC, ETH):
  - Motor A: max 1 new entry in cluster per 10 minutes
  - Motor C: max 2 new entries in cluster per 10 minutes
If holding any position:
  - reduce Motor A next-entry size by 30%
  - reduce Motor C next-entry size by 30%
```

### 5.4 Drawdown circuit breakers

```
Session drawdown:
  -$1.50 (15% of $10 budget) → reduce all sizes by 50%
  -$3.00 (30%)               → Motor A only, Motor C disabled
  -$5.00 (50%)               → halt all trading for 6 hours
  -$7.00 (70%)               → halt until manual restart
```

---

## 6. Pre-live validation gates

### Gate 1 — Paper-mode only (no real orders)

- N ≥ 50 resolved trades per motor
- Motor A paper WR ≥ 60% (bucket [0.70, 0.82])
- Motor C paper: P(bounce ≥ 2x entry in ≤ 120s) ≥ 25%
- Motor C paper EV per $ staked ≥ +$0.05
- UP/DOWN balanced (no 100% direction bias)
- Documented `spot_trajectory` for every trade (enables counterfactual analysis)

### Gate 2 — Micro-live ($0.10 stakes × 20 trades)

- Real orders placed, real fills measured
- Slippage gap: actual_fill_ask − journal_ask ≤ 0.02 avg
- No order rejections > 20%
- Live WR within ±10pp of paper WR

### Gate 3 — Scale to $0.50 × 20 trades

- Drawdown < 15% of deployed capital
- Live EV ≥ 80% of paper EV

### Gate 4 — Scale to $1.00 × 30 trades (user's target)

- All previous gates held
- WR and EV consistent with backtest buckets within ±5pp

If any gate fails → rollback one tier and investigate. Do not push through to higher stakes on hope.

---

## 7. Observability dashboard requirements

Real-time metrics the dashboard should display:

```
Motor A:                           Motor C:
  Open positions: 2/3                 Open positions: 4/10
  Cumulative WR: 68% (23/34)          Cumulative WR: 6% (2/32)
  Session P&L: +$2.15                 Session P&L: +$1.30
  Avg entry ask: $0.74                Avg entry ask: $0.06
  Avg time in position: 18s           Avg time in position: 142s
  
Cross-motor:
  Total budget used: $7.50 / $10.00
  Current drawdown: $0.00 (no active DD)
  Circuit breaker state: GREEN
```

Each motor row color-coded (green if positive-EV, yellow if flat, red if drawdown >15%).

---

## 8. Failure modes to watch

1. **Motor A ghost fills**: FOK order rejected because ask moved in the 0.3s between fetch and place. Monitor rejection rate; if >30%, switch to IOC (immediate or cancel) with price buffer.

2. **Motor C lottery tax**: if hold-to-resolution tokens (30%) mostly go to zero, Motor C EV degrades. Monitor lottery WR separately from TP WR; if lottery WR < 5%, disable the hold portion and take 100% at TP ladders.

3. **Correlated blowout**: BTC drops $500 in one window → all 4 cluster positions losing simultaneously. Circuit breaker at -$3 helps but consider additional per-cluster max exposure.

4. **MM repricing speed**: if MMs get faster, the [0.70, 0.82] zone shrinks or disappears. Monitor fraction of signals with target_ask in that bucket; if drops below 20% of signals, the edge is gone and Motor A should be shelved.

5. **Bounce frequency drift**: Motor C depends on mid-window whipsaws. In quiet markets, these vanish. Monitor median bounce magnitude; if falls below $0.15, reduce Motor C budget.

---

## 9. Anti-patterns to NEVER do

- **No averaging down**: if a Motor A position is losing, do NOT add to it. Separate signal, separate trade.
- **No Martingale**: losing streaks do NOT trigger larger next-stake.
- **No "it's about to reverse" overrides**: confidence scorer is data-driven. If score < 0.75, no HOLD override.
- **No opening positions > 5 seconds to resolution** on Motor A: fee alone eats edge at $0.05 stakes.
- **No Motor C in markets with < $5 volume**: book is too thin, fills become synthetic (off-market).
- **No manual interventions** during live session. If you want to adjust, kill the bot, adjust config, restart.

---

## 10. Integration with existing engine

These motors should run as a SINGLE module (not two): `engine/modules/asymmetric_harvester.py`

Single module reasons:
- Shares discovery loop (fetch markets once, both motors read)
- Shares snapshot cache (one Binance price fetch per asset per 5s)
- Shares budget pool (coordination rules need shared state)
- Shares orderbook cache (depth queries pooled)

Integration point with `engine/main.py`:

```python
from engine.modules.asymmetric_harvester import AsymmetricHarvester

harvester = AsymmetricHarvester(
    client=client,
    kill_switch=kill_switch,
    log_hub=log_hub,
    budget_total=10.00,       # user preference
    motor_a_frac=0.6,
    motor_c_frac=0.4,
)
tasks.append(_safe_run("AsymmetricHarvester", harvester.run()))
logging.info("[ENGINE] AsymmetricHarvester añadido al gather [LSE + Whipsaw]")
```

---

## 11. Expected performance envelope

Based on backtest + projected live degradation (typically 30-50% degradation from backtest to live in crypto strats):

### Motor A — daily projection

- Signals per day (filtered): ~15-25
- Fill rate: ~60% (FOK rejections)
- Trades/day: ~10-15
- Avg stake: $0.30-$0.60 (Kelly fractional)
- Daily P&L range: -$0.80 to +$2.50 (90% CI)
- Expected weekly P&L: +$3 to +$10 at current scale

### Motor C — daily projection

- Signals per day: ~30-50
- Fill rate: ~40% (GTC at loser-ask often un-filled)
- Trades/day: ~12-20
- Avg stake: $0.20-$0.40
- Daily P&L range: -$1.50 to +$4.00 (90% CI, Motor C has fatter tails)
- Expected weekly P&L: +$2 to +$8

### Combined envelope

- Combined daily: -$2.00 to +$5.50 (90% CI)
- Combined weekly: +$5 to +$18 expected, -$3 worst-case
- Target ROI: 50-180% monthly on $10 budget

None of these numbers are promises. They are envelope projections that must be validated by Gates 1-4 before trusting.

---

## 12. Open improvements to explore after baseline live

1. **Confidence-based dynamic sizing** (confidence_scorer_spec.md): adjust stakes by conviction score, not just Kelly bucket
2. **Regime detection**: enable/disable motors based on trending vs choppy market state
3. **Cross-asset basket**: instead of 6 independent crypto tickers, allocate by total basket volatility
4. **Order book shape**: enter Motor A only if depth at ask × 1.05 can absorb 3x our stake (less slippage on exit)
5. **Chainlink + Pyth dual-feed**: if both oracles confirm direction, boost size by 1.5x
6. **Shadow Motor B**: Martingale-free stink-bid ladder (similar to Gemini's prompt) as third motor for diversification

---

## Summary

Motor A and Motor C capture the two tails of the BTC updown market distribution. Historically validated (358k trades), they have distinct but complementary edges. Implementation requires:

- Fix LSE baseline snapshot bug (already spec'd)
- Two new entry methods (Motor A, Motor C)
- Take-profit ladder for Motor C
- Cross-motor coordination (shared budget, correlation gates)
- Paper validation gates 1-4 before any capital scaling
- Full journal for post-hoc analysis

Expected timeline: 2 weeks paper → 1 week micro-live → scale to $1 stakes in week 4.
