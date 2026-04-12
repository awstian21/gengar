# backtest_math — Math-First Modular Backtesting Engine

Rapid "ping-pong" prototyping harness for Polymarket sub-agents.
Data-isolated, vectorised, Kelly-native.

---

## How to Add a New Agent in 3 Steps

**Step 1.** Create `agents/my_agent.py` with this skeleton:

```python
import sys
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from ..base_agent import SubAgent, register
from ..math_primitives import kelly_from_price, fractional_kelly

@register
class MyAgent(SubAgent):
    domain = "CRYPTO"          # or "SPORTS"
    name = "my_agent_v1"
    version = "0.1"
    required_features = ["price", "z_score"]

    def signal(self, X: np.ndarray) -> np.ndarray:
        # X columns for CRYPTO: price, log_return, realized_vol, rolling_mean, rolling_std, z_score
        z = X[:, 5]
        return np.tanh(z)      # must return values in [-1, 1]

    def size(self, signal, p_win, bankroll):
        f = kelly_from_price(p_win, p_win, cap=0.10)
        return np.abs(signal) * fractional_kelly(f, 0.25) * bankroll
```

**Step 2.** Add one import line in `agents/__init__.py`:

```python
from .my_agent import MyAgent
```

**Step 3.** Run it:

```bash
cd D:\claude\polybot\research\backtest_math
python run_backtest.py --domain CRYPTO --agent my_agent_v1
```

That's it. No engine code changes needed.

---

## File Map

```
backtest_math/
├── __init__.py           — package init, auto-imports agents
├── data_loader.py        — parquet loading, domain classification, feature extraction
├── math_primitives.py    — pure math: kernels, OU, Kelly, correlation, vol
├── base_agent.py         — SubAgent ABC + AGENT_REGISTRY + @register decorator
├── engine.py             — BacktestEngine: run() + walk_forward()
├── metrics.py            — BacktestResult + Sharpe/Sortino/MaxDD/Calmar
├── agents/
│   ├── __init__.py       — agent imports (add yours here)
│   ├── crypto_momentum.py — CRYPTO: OU mean-reversion on z-score
│   └── sports_kelly.py   — SPORTS: Gaussian kernel on price sweet-spot
└── run_backtest.py       — CLI entry point
```

## CLI Reference

```bash
# Single run
python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou

# Walk-forward CV (5 folds)
python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou --walk-forward --n-splits 5

# Sports agent
python run_backtest.py --domain SPORTS --agent sports_gaussian_kelly

# Custom bankroll + save PnL curve
python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou --bankroll 250 --save-csv pnl.csv

# Quick smoke test (first 10k rows)
python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou --limit 10000

# List all registered agents
python run_backtest.py --list-agents
```

## Data

Parquet files are loaded from (in order):
1. `D:\claude\polybot\data\*.parquet`
2. `D:\claude\polybot\research\*.parquet`   ← current location of btc_*.parquet
3. `C:\Users\W10\polybot_data\*.parquet`

Schema: `block_number, transaction_hash, maker_asset_id, taker_asset_id, maker_amount, taker_amount (micro-USDC), _fetched_at, _contract`

## Domain Separation

- **CRYPTO**: BTC binary markets (long asset token IDs, 77+ char decimals)
- **SPORTS**: other markets (future sports parquets with different ID formats)

Each agent declares its `domain` and only sees matching rows. Never mixed.

## Math Primitives Available

```python
from backtest_math.math_primitives import (
    gaussian_kernel,     # Gaussian kernel
    logistic,            # sigmoid
    softmax,             # softmax
    ou_process,          # OU path simulation
    ou_zscore,           # rolling OU z-score
    rolling_vol,         # log-return std
    garman_klass_vol,    # GK estimator
    kelly_fraction,      # f* = p - (1-p)/b
    fractional_kelly,    # 0.25 * f*
    kelly_from_price,    # convenience for binary markets
    sigmoid_bet_size,    # De Prado m(z) = 2*Phi(z) - 1
    correlation_matrix,  # Pearson correlation
    pca_components,      # PCA via SVD
    apply_ewm,           # EWM filter
)
```

## Example Output

```
========================================
  Backtest: sports_gaussian_kelly  [SPORTS]
========================================
  Trades       : 0
  Wins / Losses: 0 / 0
  Win Rate     : 0.00%
  Total PnL    : $0.0000
  Avg PnL/trade: $0.000000
  Sharpe       : 0.0000
  Sortino      : 0.0000
  Max Drawdown : 0.0000
  Calmar       : 0.0000
========================================
```

(SPORTS shows 0 trades because bundled parquets are BTC/CRYPTO. Run with `--domain CRYPTO` for live results.)

## Example Command

```bash
cd D:\claude\polybot\research\backtest_math
..\..\..\venv\Scripts\python.exe run_backtest.py --domain CRYPTO --agent crypto_momentum_ou --walk-forward --n-splits 3 --save-csv results.csv
```
