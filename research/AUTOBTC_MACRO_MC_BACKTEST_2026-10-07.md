# AutoBTC macro-regime and Monte Carlo directional study — revised 2026-10-09

BTC-only directional research using captured, resolved Polymarket BTC 15-minute markets. The $0.55 entry and 7% crypto taker fee illustrate PnL; no historical executable quotes or fills are available. No live orders.
Universe: 13,749 resolved contracts from 2025-09-13 through 2026-02-03; both the legacy and renamed 15-minute BTC Up/Down slug families are included.

The `macro_strict` variants retain a contrarian UP only when both completed 4h and daily labels are bull/range; they retain a contrarian DOWN only when both are bear/range. `macro_avoid_aligned_adverse` blocks only two-frame adverse trends; `macro_avoid_any_adverse` blocks either adverse frame. These are fixed hypotheses, not optimised thresholds.

OI is not scored historically because Binance's public OI endpoint only retains 30 days. Forward OI collection is separate.

| Variant | N | WR | Wilson low | Illustrative PnL / $1 | Final-fold illustrative PnL | Bootstrap P(profit) | Status |
|---|---:|---:|---:|---:|---:|---:|---|
| sma5_base | 1146 | 55.1% | 52.3% | $-0.0288 | $+0.0956 | 13.6% | DIRECTIONAL ONLY |
| sma5_macro_strict | 176 | 53.4% | 46.0% | $-0.0604 | $+0.0211 | 20.1% | DIRECTIONAL ONLY |
| sma5_macro_avoid_aligned_adverse | 961 | 55.8% | 52.6% | $-0.0174 | $+0.1171 | 27.0% | DIRECTIONAL ONLY |
| sma5_macro_avoid_any_adverse | 638 | 59.6% | 55.7% | $+0.0514 | $+0.2141 | 93.3% | DIRECTIONAL ONLY |
| bb_stoch_base | 539 | 56.4% | 52.2% | $-0.0060 | $+0.1124 | 44.6% | DIRECTIONAL ONLY |
| bb_stoch_macro_strict | 69 | 55.1% | 43.4% | $-0.0302 | $+0.5594 | 36.1% | DIRECTIONAL ONLY |
| bb_stoch_macro_avoid_aligned_adverse | 469 | 56.7% | 52.2% | $-0.0003 | $+0.1290 | 48.3% | DIRECTIONAL ONLY |
| bb_stoch_macro_avoid_any_adverse | 281 | 61.6% | 55.8% | $+0.0879 | $+0.3135 | 94.9% | DIRECTIONAL ONLY |
| rsi_standalone_base | 2679 | 53.4% | 51.5% | $-0.0610 | $+0.0178 | 0.0% | DIRECTIONAL ONLY |
| rsi_standalone_macro_strict | 285 | 53.0% | 47.2% | $-0.0682 | $+0.0857 | 10.7% | DIRECTIONAL ONLY |
| rsi_standalone_macro_avoid_aligned_adverse | 2404 | 53.9% | 51.9% | $-0.0513 | $+0.0303 | 0.3% | DIRECTIONAL ONLY |
| rsi_standalone_macro_avoid_any_adverse | 1608 | 54.1% | 51.7% | $-0.0478 | $+0.0648 | 1.7% | DIRECTIONAL ONLY |

## Monte Carlo interpretation

Each path independently resamples hypothetical per-trade payouts at the fixed entry price. It ignores clustering, correlated positions and fill uncertainty. P(profit) is conditional on those assumptions, not a future trading probability. The 95th percentile maximum drawdown is measured in $1 entry units.

- **sma5_base:** PnL p05/p50/p95 = $-83.92/$-33.01/$+17.90; P(loss)=86.4%; 95th-percentile max drawdown=$94.80.
- **sma5_macro_strict:** PnL p05/p50/p95 = $-30.63/$-10.63/$+9.37; P(loss)=79.9%; 95th-percentile max drawdown=$34.64.
- **sma5_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-62.18/$-16.73/$+28.73; P(loss)=73.0%; 95th-percentile max drawdown=$74.99.
- **sma5_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-3.55/$+32.81/$+69.18; P(loss)=6.7%; 95th-percentile max drawdown=$30.93.
- **bb_stoch_base:** PnL p05/p50/p95 = $-37.80/$-3.25/$+31.29; P(loss)=55.4%; 95th-percentile max drawdown=$48.72.
- **bb_stoch_macro_strict:** PnL p05/p50/p95 = $-14.81/$-2.08/$+10.64; P(loss)=63.9%; 95th-percentile max drawdown=$17.52.
- **bb_stoch_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-32.86/$-0.14/$+30.77; P(loss)=51.7%; 95th-percentile max drawdown=$43.23.
- **bb_stoch_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-0.76/$+24.69/$+48.33; P(loss)=5.1%; 95th-percentile max drawdown=$19.12.
- **rsi_standalone_base:** PnL p05/p50/p95 = $-239.75/$-163.39/$-87.02; P(loss)=100.0%; 95th-percentile max drawdown=$248.83.
- **rsi_standalone_macro_strict:** PnL p05/p50/p95 = $-44.89/$-19.43/$+6.02; P(loss)=89.3%; 95th-percentile max drawdown=$49.31.
- **rsi_standalone_macro_avoid_aligned_adverse:** PnL p05/p50/p95 = $-196.09/$-123.36/$-50.64; P(loss)=99.7%; 95th-percentile max drawdown=$206.93.
- **rsi_standalone_macro_avoid_any_adverse:** PnL p05/p50/p95 = $-136.83/$-76.83/$-16.83; P(loss)=98.3%; 95th-percentile max drawdown=$146.47.