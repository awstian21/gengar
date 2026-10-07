# AutoBTC actual-market validation — 2026-10-07

Research only. Signals use completed candles before each market opens. Outcomes are locally captured resolved Polymarket BTC 15-minute markets.

Dual-TF requires the 15-minute BB+StochRSI direction and the final completed 5-minute BB+StochRSI direction to agree at market open.

The model uses a fixed $0.55 entry and the current 7.2% crypto fee. The resulting break-even win rate is 56.8%.

| Candidate | N | WR | Wilson low | EV per $1 | Final-fold EV | Verdict |
|---|---:|---:|---:|---:|---:|---|
| sma5_runtime | 1076 | 55.1% | 52.1% | $-0.0304 | $+0.0676 | REJECT |

### sma5_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 383 | 50.9% | 45.9% | $-0.1067 |
| 2 | 412 | 55.3% | 50.5% | $-0.0262 |
| 3 | 281 | 60.5% | 54.7% | $+0.0676 |

| bb_stoch_runtime | 709 | 57.5% | 53.9% | $+0.0139 | $+0.0390 | REJECT |

### bb_stoch_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 245 | 53.5% | 47.2% | $-0.0602 |
| 2 | 240 | 60.4% | 54.1% | $+0.0661 |
| 3 | 224 | 58.9% | 52.4% | $+0.0390 |

| donchian20_reversal | 46 | 60.9% | 46.5% | $+0.0743 | $-0.0407 | REJECT |

### donchian20_reversal: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 13 | 61.5% | 35.5% | $+0.0865 |
| 2 | 11 | 72.7% | 43.4% | $+0.2899 |
| 3 | 22 | 54.5% | 34.7% | $-0.0407 |

| dual_tf_runtime | 148 | 62.2% | 54.1% | $+0.0978 | $+0.1938 | REJECT |

### dual_tf_runtime: chronological folds

| Fold | N | WR | Wilson low | EV per $1 |
|---|---:|---:|---:|---:|
| 1 | 35 | 57.1% | 40.9% | $+0.0066 |
| 2 | 70 | 61.4% | 49.7% | $+0.0845 |
| 3 | 43 | 67.4% | 52.5% | $+0.1938 |
