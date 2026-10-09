# AutoBTC actual-market directional replay — revised 2026-10-09

Research only. Signals use completed candles before each market opens. Outcomes are locally captured closed Polymarket BTC 15-minute markets with final 1/0 prices.
Universe: 13,749 resolved contracts from 2025-09-13 through 2026-02-03. It includes both `btc-up-or-down-15m-*` and the renamed `btc-updown-15m-*` slug families.

Dual-TF requires the 15-minute BB+StochRSI direction and the final completed 5-minute BB+StochRSI direction to agree at market open.

The $0.55 entry is hypothetical; the 7% crypto taker fee is applied only to illustrate economics. No historical executable quotes, depth, or fills are available. None of these rows establishes tradable EV.

| Candidate | N | WR | Wilson low | Illustrative PnL per $1 | Final-fold illustrative PnL | Status |
|---|---:|---:|---:|---:|---:|---|
| sma5_runtime | 1146 | 55.1% | 52.3% | $-0.0288 | $+0.0956 | DIRECTIONAL ONLY |

### sma5_runtime: chronological folds

| Fold | N | WR | Wilson low | Illustrative PnL per $1 |
|---|---:|---:|---:|---:|
| 1 | 269 | 50.6% | 44.6% | $-0.1123 |
| 2 | 535 | 53.1% | 48.8% | $-0.0663 |
| 3 | 342 | 62.0% | 56.7% | $+0.0956 |

| bb_stoch_runtime | 539 | 56.4% | 52.2% | $-0.0060 | $+0.1124 | DIRECTIONAL ONLY |

### bb_stoch_runtime: chronological folds

| Fold | N | WR | Wilson low | Illustrative PnL per $1 |
|---|---:|---:|---:|---:|
| 1 | 159 | 55.3% | 47.6% | $-0.0252 |
| 2 | 229 | 52.8% | 46.4% | $-0.0708 |
| 3 | 151 | 62.9% | 55.0% | $+0.1124 |

| donchian20_reversal | 75 | 53.3% | 42.2% | $-0.0618 | $-0.0038 | DIRECTIONAL ONLY |

### donchian20_reversal: chronological folds

| Fold | N | WR | Wilson low | Illustrative PnL per $1 |
|---|---:|---:|---:|---:|
| 1 | 36 | 41.7% | 27.1% | $-0.2739 |
| 2 | 16 | 75.0% | 50.5% | $+0.3321 |
| 3 | 23 | 56.5% | 36.8% | $-0.0038 |

| dual_tf_runtime | 77 | 57.1% | 46.0% | $+0.0075 | $+0.2519 | DIRECTIONAL ONLY |

### dual_tf_runtime: chronological folds

| Fold | N | WR | Wilson low | Illustrative PnL per $1 |
|---|---:|---:|---:|---:|
| 1 | 3 | 66.7% | 20.8% | $+0.1806 |
| 2 | 57 | 52.6% | 39.9% | $-0.0746 |
| 3 | 17 | 70.6% | 46.9% | $+0.2519 |
