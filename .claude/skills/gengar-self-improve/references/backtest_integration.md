# Backtest Integration Guide

> **Purpose:** how the self-improve skill runs and interprets parquet backtests to validate every optimization suggestion. Every proposal in Phase 3 and Phase 4 MUST cite a backtest result before being presented to the user.

---

## Available parquet data

| File | Contents | Rows (approx) | Period |
|------|----------|---------------|--------|
| `research/sample_spread.parquet` | All trades with spread data | ~5M+ | 6 months |
| `research/bt_joined_6mo.parquet` | Joined trades+resolution data | ~5M+ | 6 months |
| `research/resolved_markets.parquet` | Resolved market metadata | ~50k+ | 6 months |
| `research/sample_recent_buys.parquet` | Recent buy-side trades | ~500k+ | 3 months |
| `research/sample_resolved_buys.parquet` | Buys on resolved markets | ~1M+ | 6 months |
| `research/btc_trades_batch_000.parquet` | BTC 5-min trades batch 0 | ~2M+ | 6 months |
| `research/btc_trades_batch_001.parquet` | BTC 5-min trades batch 1 | ~2M+ | 6 months |
| `research/btc_updown_raw_trades.parquet` | BTC up/down raw trades | ~1M+ | 6 months |

## Schema (sample_spread.parquet)

Key columns:
- `token_id` — unique market token identifier
- `taker` — wallet address of the buyer
- `price` — entry price (0.01 to 0.99)
- `usdc` — trade size in USDC
- `is_buy` — boolean, true if buy
- `block_number` — Polygon block number (proxy for timestamp)
- `timestamp` — if available, Unix timestamp

Derived in processing:
- `res` — resolution: 'YES' (price hit 0.995+), 'NO' (price hit 0.005-), 'U' (unresolved)
- `won` — boolean, true if resolution = YES for buy trades

## Backtest framework (research/backtest_math/)

```python
# Structured backtest using the framework:
from research.backtest_math.data_loader import load_data
from research.backtest_math.engine import run_backtest
from research.backtest_math.metrics import compute_metrics

# Or direct pandas for quick validation:
import pandas as pd
import numpy as np

df = pd.read_parquet('D:/claude/polybot/research/sample_spread.parquet')
```

## How to validate a proposal

### Step 1: Define the filter

```python
# Example: validate raising MIN_COPY_PRICE from 0.65 to 0.68
# on top-6 leader trades with resolved outcomes

# Load and prep
df = pd.read_parquet('D:/claude/polybot/research/sample_spread.parquet')
ts = df.groupby('token_id').agg(
    mx=('price','max'), mn=('price','min'),
    n=('price','count'), lb=('block_number','max')
).reset_index()

def classify(r):
    if r['mx'] >= 0.995: return 'YES'
    elif r['mn'] <= 0.005 and r['n'] >= 10: return 'NO'
    return 'U'

ts['res'] = ts.apply(classify, axis=1)
buys = df[df['is_buy']].merge(ts[['token_id','res','lb']], on='token_id')
res = buys[buys['res'].isin(['YES','NO'])].copy()
res['won'] = (res['res'] == 'YES')

# Filter to large takers (proxy for leaders)
W = res[res['usdc'] >= 20].copy()
top = W.groupby('taker').size().sort_values(ascending=False).head(6).index.tolist()
L = W[W['taker'].isin(top)]
```

### Step 2: Compare current vs proposed

```python
TRADE_SIZE = 3.50  # USDC per trade
FEE_RATE = 0.02

# Current filter
current = L[(L['price'] >= 0.65) & (L['price'] <= 0.92)]
n_curr = len(current)
wr_curr = current['won'].mean()
pnl_curr = np.where(current['won'],
    TRADE_SIZE * (1 - current['price']) / current['price'] - TRADE_SIZE * FEE_RATE,
    -TRADE_SIZE)
ev_curr = pnl_curr.mean()

# Proposed filter
proposed = L[(L['price'] >= 0.68) & (L['price'] <= 0.92)]
n_prop = len(proposed)
wr_prop = proposed['won'].mean()
pnl_prop = np.where(proposed['won'],
    TRADE_SIZE * (1 - proposed['price']) / proposed['price'] - TRADE_SIZE * FEE_RATE,
    -TRADE_SIZE)
ev_prop = pnl_prop.mean()

print(f"Current: N={n_curr} WR={wr_curr:.1%} EV=${ev_curr:.3f}")
print(f"Proposed: N={n_prop} WR={wr_prop:.1%} EV=${ev_prop:.3f}")
print(f"Uplift: EV {ev_prop - ev_curr:+.3f}/trade")
```

### Step 3: Assess confidence

| N trades | Confidence level | Action |
|----------|-----------------|--------|
| N > 1000 | HIGH | Propose with full conviction |
| 100 < N < 1000 | MEDIUM | Propose with caveat |
| 50 < N < 100 | LOW | Propose as experimental only |
| N < 50 | INSUFFICIENT | Do NOT propose. Note as "needs more data" |

### Step 4: Compute Sharpe ratio

```python
sharpe = pnl_arr.mean() / pnl_arr.std() * np.sqrt(252)  # annualized
# Sharpe > 1.0 = good, > 2.0 = excellent, < 0.5 = marginal
```

## Cross-referencing with brain/knowledge.json

After running the backtest, compare results with the brain's calibrations:

```python
import json

with open('D:/claude/polybot/brain/knowledge.json') as f:
    brain = json.load(f)

# Compare backtest p_win vs brain's calibrated p_win
for bucket, cal in brain['p_win_calibrations'].items():
    bt_wr = ...  # from your backtest filter
    brain_wr = cal['p_win']
    if abs(bt_wr - brain_wr) > 0.05:
        print(f"DRIFT: {bucket} brain={brain_wr:.3f} backtest={bt_wr:.3f}")
```

If the brain's calibrations and the backtest disagree by > 5 percentage points, note this as a calibration drift finding. The backtest (larger N) takes precedence, but the journal (real trades) gets the final word.

## Existing backtest scripts to reference

| Script | What it tests | Key finding |
|--------|--------------|-------------|
| `bt_edge_validation.py` | Copy filter price bands | [0.55, 0.92] is current; [0.50, 0.94] maintains WR |
| `bt_monte_carlo_aronson.py` | Monte Carlo statistical significance | Validates edge is real, not luck |
| `bt_parquet_deep.py` | Deep analysis of all parquet data | Win rates by category |
| `bt_sports_strategy_v4.py` | Sports strategy backtest | Sports-specific edge |
| `bt_swisstony_analysis.py` | Leader-specific analysis | swisstony WR by price band |
| `bt_realistic.py` | Realistic P&L simulation | Accounts for fees, slippage, timing |
| `bt_altcoin_fast.py` | Altcoin strategy viability | SOL/ETH edge assessment |
| `bt_hyperliquid_perps.py` | Perps hedge strategy | Cross-venue analysis |

## Rules for the audit

1. **Every Phase 3 optimization MUST include a backtest validation block** showing N, WR, EV before and after the proposed change.
2. **Every Phase 4 new strategy MUST include a backtest simulation** of the entry/exit rules applied to parquet data.
3. **If the backtest contradicts the proposal, drop the proposal.** Data beats intuition.
4. **If parquet data is unavailable for a specific filter, say so.** Do not fake it.
5. **Always print the exact pandas filter used** so the user can reproduce.
