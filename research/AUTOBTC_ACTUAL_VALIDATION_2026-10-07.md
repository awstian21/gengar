# AutoBTC actual-market validation — 2026-10-07

Research only. Signals use completed candles before each market opens. Outcomes are locally captured resolved Polymarket BTC 15-minute markets.

Dual-TF requires the 15-minute BB+StochRSI direction and the final completed 5-minute BB+StochRSI direction to agree at market open.

The model uses a fixed $0.55 entry and the current 7.2% crypto fee. The resulting break-even win rate is 56.8%.

| Candidate | N | WR | Wilson low | EV per $1 | Final-fold EV | Verdict |
|---|---:|---:|---:|---:|---:|---|
| sma5_runtime | 30 | 50.0% | 33.2% | $-0.1233 | $-0.3506 | REJECT |

### sma5_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 15 | 46.7% | 24.8% | $-0.1839 |
| 2 | 7 | 71.4% | 35.9% | $+0.2663 |
| 3 | 8 | 37.5% | 13.7% | $-0.3506 |

| bb_stoch_runtime | 29 | 51.7% | 34.4% | $-0.0920 | $-0.1233 | REJECT |

### bb_stoch_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 10 | 50.0% | 23.7% | $-0.1233 |
| 2 | 9 | 55.6% | 26.7% | $-0.0223 |
| 3 | 10 | 50.0% | 23.7% | $-0.1233 |

| donchian20_reversal | 2 | 0.0% | 0.0% | $-1.0324 | $-1.0324 | REJECT |

### donchian20_reversal: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 1 | 0.0% | 0.0% | $-1.0324 |
| 2 | 0 | 0.0% | 0.0% | $-1.0324 |
| 3 | 1 | 0.0% | 0.0% | $-1.0324 |

| dual_tf_runtime | 10 | 40.0% | 16.8% | $-0.3051 | $-0.4263 | REJECT |

### dual_tf_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 6 | 50.0% | 18.8% | $-0.1233 |
| 2 | 1 | 0.0% | 0.0% | $-1.0324 |
| 3 | 3 | 33.3% | 6.1% | $-0.4263 |
