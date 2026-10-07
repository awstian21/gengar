# AutoBTC actual-market validation — 2026-10-07

Research only. Signals use completed candles before each market opens. Outcomes are locally captured resolved Polymarket BTC 15-minute markets.
Universe: 13,749 resolved contracts from 2025-09-13 through 2026-02-03. It includes both `btc-up-or-down-15m-*` and the renamed `btc-updown-15m-*` slug families.

Dual-TF requires the 15-minute BB+StochRSI direction and the final completed 5-minute BB+StochRSI direction to agree at market open.

The model uses a fixed $0.55 entry and the current 7.2% crypto fee. The resulting break-even win rate is 56.8%.

| Candidate | N | WR | Wilson low | EV per $1 | Final-fold EV | Verdict |
|---|---:|---:|---:|---:|---:|---|
| sma5_runtime | 1146 | 55.1% | 52.3% | $-0.0297 | $+0.0947 | REJECT |

### sma5_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 269 | 50.6% | 44.6% | $-0.1132 |
| 2 | 535 | 53.1% | 48.8% | $-0.0672 |
| 3 | 342 | 62.0% | 56.7% | $+0.0947 |

| bb_stoch_runtime | 861 | 57.7% | 54.4% | $+0.0171 | $+0.0740 | REJECT |

### bb_stoch_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 289 | 55.4% | 49.6% | $-0.0258 |
| 2 | 291 | 57.0% | 51.3% | $+0.0048 |
| 3 | 281 | 60.9% | 55.0% | $+0.0740 |

| donchian20_reversal | 75 | 53.3% | 42.2% | $-0.0627 | $-0.0047 | REJECT |

### donchian20_reversal: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 36 | 41.7% | 27.1% | $-0.2748 |
| 2 | 16 | 75.0% | 50.5% | $+0.3312 |
| 3 | 23 | 56.5% | 36.8% | $-0.0047 |

| dual_tf_runtime | 148 | 62.2% | 54.1% | $+0.0978 | $+0.1704 | REJECT |

### dual_tf_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 7 | 71.4% | 35.9% | $+0.2663 |
| 2 | 76 | 57.9% | 46.7% | $+0.0202 |
| 3 | 65 | 66.2% | 54.0% | $+0.1704 |
