# AutoBTC macro-regime and Monte Carlo backtest - 2026-10-07

BTC-only research using captured, resolved Polymarket BTC 15-minute markets. No live orders.

The `macro_strict` variants retain a contrarian UP only when both completed 4h and daily labels are bull/range; they retain a contrarian DOWN only when both are bear/range. `macro_avoid_aligned_adverse` blocks only two-frame adverse trends; `macro_avoid_any_adverse` blocks either adverse frame. These are fixed hypotheses, not optimised thresholds.

OI is not scored historically because Binance's public OI endpoint only retains 30 days. Forward OI collection is separate.

| Variant | N | WR | Wilson low | EV / $1 | Final-fold EV | MC P(profit) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| sma5_base | 30 | 50.0% | 33.2% | $-0.1233 | $-0.3506 | 18.1% | REJECT |
| sma5_macro_strict | 2 | 0.0% | 0.0% | $-1.0324 | $-1.0324 | 0.0% | REJECT |
| sma5_macro_avoid_aligned_adverse | 22 | 45.5% | 26.9% | $-0.2060 | $-0.2532 | 14.0% | REJECT |
| sma5_macro_avoid_any_adverse | 18 | 50.0% | 29.0% | $-0.1233 | $-0.2532 | 23.7% | REJECT |
| bb_stoch_base | 29 | 51.7% | 34.4% | $-0.0920 | $-0.1233 | 28.5% | REJECT |
| bb_stoch_macro_strict | 2 | 50.0% | 9.5% | $-0.1233 | $-0.1233 | 25.0% | REJECT |
| bb_stoch_macro_avoid_aligned_adverse | 19 | 63.2% | 41.0% | $+0.1159 | $+0.2663 | 76.3% | REJECT |
| bb_stoch_macro_avoid_any_adverse | 13 | 61.5% | 35.5% | $+0.0865 | $+0.1797 | 61.8% | REJECT |
| rsi_standalone_base | 42 | 59.5% | 44.5% | $+0.0499 | $+0.1040 | 68.4% | REJECT |
| rsi_standalone_macro_strict | 0 | 0.0% | 0.0% | $+0.0000 | $+0.0000 | 0.0% | REJECT |
| rsi_standalone_macro_avoid_aligned_adverse | 35 | 57.1% | 40.9% | $+0.0066 | $-0.1233 | 57.2% | REJECT |
| rsi_standalone_macro_avoid_any_adverse | 24 | 62.5% | 42.7% | $+0.1040 | $+0.0585 | 73.7% | REJECT |

## Monte Carlo interpretation

Each path resamples the realized per-trade net outcomes with replacement over the same number of trades. The 95th percentile maximum drawdown is measured in $1 entry units. It cannot remove the small-sample uncertainty represented by the Wilson bound.

- **sma5_base:** PnL p05/p50/p95 = $-10.97/$-3.70/$+3.57; P(loss)=81.9%; 95th-percentile max drawdown=$13.08.
- **sma5_macro_strict:** PnL p05/p50/p95 = $-2.06/$-2.06/$-2.06; P(loss)=100.0%; 95th-percentile max drawdown=$1.03.
- **sma5_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-11.80/$-4.53/$+2.74; P(loss)=86.0%; 95th-percentile max drawdown=$12.10.
- **sma5_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-7.67/$-2.22/$+3.23; P(loss)=76.3%; 95th-percentile max drawdown=$9.25.
- **bb_stoch_base:** PnL p05/p50/p95 = $-9.94/$-2.67/$+4.61; P(loss)=71.5%; 95th-percentile max drawdown=$12.30.
- **bb_stoch_macro_strict:** PnL p05/p50/p95 = $-2.06/$-0.25/$+1.57; P(loss)=75.0%; 95th-percentile max drawdown=$1.03.
- **bb_stoch_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-5.07/$+2.20/$+7.66; P(loss)=23.7%; 95th-percentile max drawdown=$6.44.
- **bb_stoch_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-4.33/$+1.12/$+6.58; P(loss)=38.2%; 95th-percentile max drawdown=$5.66.
- **rsi_standalone_base:** PnL p05/p50/p95 = $-7.00/$+2.09/$+11.18; P(loss)=31.6%; 95th-percentile max drawdown=$10.82.
- **rsi_standalone_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-8.86/$+0.23/$+9.32; P(loss)=42.8%; 95th-percentile max drawdown=$10.97.
- **rsi_standalone_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-4.78/$+2.50/$+9.77; P(loss)=26.3%; 95th-percentile max drawdown=$7.38.