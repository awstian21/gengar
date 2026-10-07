# AutoBTC macro-regime and Monte Carlo backtest - 2026-10-07

BTC-only research using captured, resolved Polymarket BTC 15-minute markets. No live orders.
Universe: 13,749 resolved contracts from 2025-09-13 through 2026-02-03; both the legacy and renamed 15-minute BTC Up/Down slug families are included.

The `macro_strict` variants retain a contrarian UP only when both completed 4h and daily labels are bull/range; they retain a contrarian DOWN only when both are bear/range. `macro_avoid_aligned_adverse` blocks only two-frame adverse trends; `macro_avoid_any_adverse` blocks either adverse frame. These are fixed hypotheses, not optimised thresholds.

OI is not scored historically because Binance's public OI endpoint only retains 30 days. Forward OI collection is separate.

| Variant | N | WR | Wilson low | EV / $1 | Final-fold EV | MC P(profit) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| sma5_base | 1146 | 55.1% | 52.3% | $-0.0297 | $+0.0947 | 13.6% | REJECT |
| sma5_macro_strict | 176 | 53.4% | 46.0% | $-0.0613 | $+0.0202 | 20.1% | REJECT |
| sma5_macro_avoid_aligned_adverse | 961 | 55.8% | 52.6% | $-0.0183 | $+0.1162 | 27.0% | REJECT |
| sma5_macro_avoid_any_adverse | 638 | 59.6% | 55.7% | $+0.0505 | $+0.2132 | 92.1% | REJECT |
| bb_stoch_base | 861 | 57.7% | 54.4% | $+0.0171 | $+0.0740 | 72.1% | REJECT |
| bb_stoch_macro_strict | 104 | 58.7% | 49.0% | $+0.0340 | $+0.2452 | 61.9% | REJECT |
| bb_stoch_macro_avoid_aligned_adverse | 780 | 57.8% | 54.3% | $+0.0189 | $+0.0787 | 72.9% | REJECT |
| bb_stoch_macro_avoid_any_adverse | 476 | 59.5% | 55.0% | $+0.0486 | $+0.1348 | 88.0% | REJECT |
| rsi_standalone_base | 1102 | 53.9% | 51.0% | $-0.0524 | $+0.0412 | 2.9% | REJECT |
| rsi_standalone_macro_strict | 96 | 51.0% | 41.2% | $-0.1044 | $+0.1191 | 13.0% | REJECT |
| rsi_standalone_macro_avoid_aligned_adverse | 958 | 54.2% | 51.0% | $-0.0474 | $+0.0548 | 5.7% | REJECT |
| rsi_standalone_macro_avoid_any_adverse | 586 | 55.8% | 51.8% | $-0.0178 | $+0.1463 | 32.3% | REJECT |

## Monte Carlo interpretation

Each path resamples the realized per-trade net outcomes with replacement over the same number of trades. The 95th percentile maximum drawdown is measured in $1 entry units. It cannot remove the small-sample uncertainty represented by the Wilson bound.

- **sma5_base:** PnL p05/p50/p95 = $-84.95/$-34.04/$+16.87; P(loss)=86.4%; 95th-percentile max drawdown=$95.69.
- **sma5_macro_strict:** PnL p05/p50/p95 = $-30.79/$-10.79/$+9.21; P(loss)=79.9%; 95th-percentile max drawdown=$34.77.
- **sma5_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-63.05/$-17.59/$+27.86; P(loss)=73.0%; 95th-percentile max drawdown=$75.68.
- **sma5_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-4.13/$+32.24/$+68.60; P(loss)=7.9%; 95th-percentile max drawdown=$31.17.
- **bb_stoch_base:** PnL p05/p50/p95 = $-28.90/$+14.74/$+58.38; P(loss)=27.9%; 95th-percentile max drawdown=$48.47.
- **bb_stoch_macro_strict:** PnL p05/p50/p95 = $-11.01/$+3.54/$+18.08; P(loss)=38.1%; 95th-percentile max drawdown=$17.28.
- **bb_stoch_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-27.09/$+14.73/$+56.55; P(loss)=27.1%; 95th-percentile max drawdown=$45.76.
- **bb_stoch_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-9.60/$+23.12/$+54.03; P(loss)=12.0%; 95th-percentile max drawdown=$29.05.
- **rsi_standalone_base:** PnL p05/p50/p95 = $-106.80/$-57.70/$-8.61; P(loss)=97.1%; 95th-percentile max drawdown=$114.99.
- **rsi_standalone_macro_strict:** PnL p05/p50/p95 = $-24.56/$-10.02/$+4.53; P(loss)=87.0%; 95th-percentile max drawdown=$27.21.
- **rsi_standalone_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-90.86/$-45.40/$+0.05; P(loss)=94.3%; 95th-percentile max drawdown=$100.02.
- **rsi_standalone_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-46.80/$-10.44/$+25.92; P(loss)=67.7%; 95th-percentile max drawdown=$56.41.