# AutoBTC macro-regime and Monte Carlo backtest - 2026-10-07

BTC-only research using captured, resolved Polymarket BTC 15-minute markets. No live orders.

The `macro_strict` variants retain a contrarian UP only when both completed 4h and daily labels are bull/range; they retain a contrarian DOWN only when both are bear/range. `macro_avoid_aligned_adverse` blocks only two-frame adverse trends; `macro_avoid_any_adverse` blocks either adverse frame. These are fixed hypotheses, not optimised thresholds.

OI is not scored historically because Binance's public OI endpoint only retains 30 days. Forward OI collection is separate.

| Variant | N | WR | Wilson low | EV / $1 | Final-fold EV | MC P(profit) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| sma5_base | 1076 | 55.1% | 52.1% | $-0.0304 | $+0.0676 | 13.9% | REJECT |
| sma5_macro_strict | 167 | 52.7% | 45.1% | $-0.0743 | $-0.0896 | 15.5% | REJECT |
| sma5_macro_avoid_aligned_adverse | 897 | 55.9% | 52.6% | $-0.0169 | $+0.0914 | 28.1% | REJECT |
| sma5_macro_avoid_any_adverse | 602 | 59.1% | 55.2% | $+0.0428 | $+0.1797 | 88.5% | REJECT |
| bb_stoch_base | 709 | 57.5% | 53.9% | $+0.0139 | $+0.0390 | 66.1% | REJECT |
| bb_stoch_macro_strict | 89 | 59.6% | 49.2% | $+0.0503 | $+0.1797 | 70.7% | REJECT |
| bb_stoch_macro_avoid_aligned_adverse | 632 | 57.6% | 53.7% | $+0.0148 | $+0.0431 | 67.3% | REJECT |
| bb_stoch_macro_avoid_any_adverse | 391 | 59.1% | 54.1% | $+0.0418 | $+0.1005 | 81.0% | REJECT |
| rsi_standalone_base | 899 | 53.6% | 50.3% | $-0.0576 | $+0.0173 | 2.7% | REJECT |
| rsi_standalone_macro_strict | 78 | 52.6% | 41.6% | $-0.0767 | $+0.0066 | 21.5% | REJECT |
| rsi_standalone_macro_avoid_aligned_adverse | 777 | 53.9% | 50.4% | $-0.0519 | $+0.0319 | 5.2% | REJECT |
| rsi_standalone_macro_avoid_any_adverse | 470 | 55.7% | 51.2% | $-0.0189 | $+0.1232 | 34.1% | REJECT |

## Monte Carlo interpretation

Each path resamples the realized per-trade net outcomes with replacement over the same number of trades. The 95th percentile maximum drawdown is measured in $1 entry units. It cannot remove the small-sample uncertainty represented by the Wilson bound.

- **sma5_base:** PnL p05/p50/p95 = $-81.77/$-32.68/$+16.41; P(loss)=86.1%; 95th-percentile max drawdown=$92.50.
- **sma5_macro_strict:** PnL p05/p50/p95 = $-32.41/$-12.41/$+7.59; P(loss)=84.5%; 95th-percentile max drawdown=$35.24.
- **sma5_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-60.61/$-15.15/$+28.48; P(loss)=71.9%; 95th-percentile max drawdown=$71.95.
- **sma5_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-10.60/$+25.77/$+62.13; P(loss)=11.5%; 95th-percentile max drawdown=$32.95.
- **bb_stoch_base:** PnL p05/p50/p95 = $-30.15/$+9.85/$+49.85; P(loss)=33.9%; 95th-percentile max drawdown=$46.43.
- **bb_stoch_macro_strict:** PnL p05/p50/p95 = $-10.07/$+4.48/$+19.03; P(loss)=29.3%; 95th-percentile max drawdown=$15.15.
- **bb_stoch_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-28.84/$+9.34/$+45.70; P(loss)=32.7%; 95th-percentile max drawdown=$43.62.
- **bb_stoch_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-12.76/$+16.33/$+45.42; P(loss)=19.0%; 95th-percentile max drawdown=$28.52.
- **rsi_standalone_base:** PnL p05/p50/p95 = $-97.22/$-51.76/$-8.13; P(loss)=97.3%; 95th-percentile max drawdown=$103.88.
- **rsi_standalone_macro_strict:** PnL p05/p50/p95 = $-18.71/$-5.98/$+6.75; P(loss)=78.5%; 95th-percentile max drawdown=$21.85.
- **rsi_standalone_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-82.17/$-40.36/$+1.46; P(loss)=94.8%; 95th-percentile max drawdown=$89.59.
- **rsi_standalone_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-41.59/$-8.86/$+23.86; P(loss)=66.0%; 95th-percentile max drawdown=$49.66.