# TAR resolved-market walk-forward backtest — 2026-10-21

## Verdict

This is a materially longer, independent settlement check, but it is **not an executable-PnL certification**: the recovered TAR has resolved outcomes and market metadata, not historical CLOB asks/bids, fills, cancellations or token price paths. No strategy is promoted to live from this report.

The calculation freezes the existing AutoBTC 15m thresholds (RSI 30/70, SMA5 deviation 0.4%, BB(20,2.25)+StochRSI 30/70+volume ratio >=0.75), takes the latest fully previous local candle, and scores the direction against the actual resolved Up/Down outcome in the TAR. Contracts are 15-minute timestamped slugs only; duplicates are removed by asset/end time.

## Coverage

- Resolved deduplicated 15m markets in TAR: **41,339**.
- Signal observations after strict candle alignment: **14,929**.
- TAR 15m schedule span: `2025-10-09T16:45:00+00:00` to `2026-02-03T22:15:00+00:00`.
- Signal-observation span after local OHLCV alignment: `2025-10-12T22:15:00+00:00` to `2026-02-03T22:15:00+00:00`.
- Entry price scenarios are assumptions. Fees use Polymarket's documented crypto taker formula/rate; maker fees, spread, queue position and failed FOK/FAK orders are not observable in the TAR.

## Full-sample settlement results

| Asset | Strategy | N | Win rate | 95% Wilson lower | ROI/stake @ 0.45 | @ 0.50 | @ 0.55 | @ 0.60 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| BTC | BB_STOCH_VOL | 614 | 58.1% | 54.2% | 25.4% | 12.8% | 2.6% | -5.9% |
| BTC | RSI14_30_70 | 2129 | 53.4% | 51.2% | 14.7% | 3.2% | -6.1% | -13.9% |
| BTC | SMA5_0P4 | 1022 | 55.8% | 52.7% | 20.1% | 8.1% | -1.7% | -9.8% |
| ETH | BB_STOCH_VOL | 1306 | 55.5% | 52.8% | 19.5% | 7.5% | -2.2% | -10.3% |
| ETH | RSI14_30_70 | 935 | 51.5% | 48.4% | 10.7% | -0.4% | -9.4% | -16.9% |
| ETH | SMA5_0P4 | 1977 | 54.8% | 52.6% | 18.0% | 6.2% | -3.5% | -11.4% |
| SOL | BB_STOCH_VOL | 872 | 53.2% | 49.9% | 14.4% | 2.9% | -6.4% | -14.1% |
| SOL | RSI14_30_70 | 783 | 49.3% | 45.8% | 5.7% | -4.9% | -13.5% | -20.6% |
| SOL | SMA5_0P4 | 2140 | 50.3% | 48.2% | 7.9% | -2.9% | -11.7% | -19.0% |
| XRP | BB_STOCH_VOL | 343 | 56.9% | 51.6% | 22.5% | 10.2% | 0.2% | -8.1% |
| XRP | RSI14_30_70 | 777 | 51.7% | 48.2% | 11.1% | -0.0% | -9.1% | -16.6% |
| XRP | SMA5_0P4 | 2031 | 53.8% | 51.6% | 15.6% | 4.0% | -5.4% | -13.2% |

`ROI/stake` means expected net return per $1 risked under a constant assumed entry price—not a return on deployed bankroll. The 0.50 column is the central sensitivity, not a reconstructed historical quote.

## Chronological walk-forward folds (0.50 assumed entry)

Each row is one independent chronological quarter of that strategy's signal stream. Parameters were not selected on these folds.

| Asset | Strategy | Fold | N | Win rate | ROI/stake |
|---|---|---:|---:|---:|---:|
| BTC | BB_STOCH_VOL | 1 | 154 | 55.8% | 8.2% |
| BTC | BB_STOCH_VOL | 2 | 154 | 53.9% | 4.3% |
| BTC | BB_STOCH_VOL | 3 | 153 | 64.7% | 25.9% |
| BTC | BB_STOCH_VOL | 4 | 153 | 58.2% | 12.8% |
| BTC | RSI14_30_70 | 1 | 533 | 49.0% | -5.6% |
| BTC | RSI14_30_70 | 2 | 532 | 50.6% | -2.4% |
| BTC | RSI14_30_70 | 3 | 532 | 56.6% | 9.7% |
| BTC | RSI14_30_70 | 4 | 532 | 57.3% | 11.2% |
| BTC | SMA5_0P4 | 1 | 256 | 53.5% | 3.5% |
| BTC | SMA5_0P4 | 2 | 256 | 51.6% | -0.4% |
| BTC | SMA5_0P4 | 3 | 255 | 57.6% | 11.8% |
| BTC | SMA5_0P4 | 4 | 255 | 60.4% | 17.3% |
| ETH | BB_STOCH_VOL | 1 | 327 | 55.0% | 6.6% |
| ETH | BB_STOCH_VOL | 2 | 327 | 49.9% | -3.8% |
| ETH | BB_STOCH_VOL | 3 | 326 | 58.0% | 12.4% |
| ETH | BB_STOCH_VOL | 4 | 326 | 59.2% | 14.9% |
| ETH | RSI14_30_70 | 1 | 234 | 47.9% | -7.8% |
| ETH | RSI14_30_70 | 2 | 234 | 45.7% | -12.0% |
| ETH | RSI14_30_70 | 3 | 234 | 56.0% | 8.5% |
| ETH | RSI14_30_70 | 4 | 233 | 56.6% | 9.8% |
| ETH | SMA5_0P4 | 1 | 495 | 52.3% | 1.1% |
| ETH | SMA5_0P4 | 2 | 494 | 50.4% | -2.7% |
| ETH | SMA5_0P4 | 3 | 494 | 58.7% | 13.9% |
| ETH | SMA5_0P4 | 4 | 494 | 57.9% | 12.3% |
| SOL | BB_STOCH_VOL | 1 | 218 | 50.9% | -1.7% |
| SOL | BB_STOCH_VOL | 2 | 218 | 49.1% | -5.3% |
| SOL | BB_STOCH_VOL | 3 | 218 | 52.8% | 2.0% |
| SOL | BB_STOCH_VOL | 4 | 218 | 60.1% | 16.7% |
| SOL | RSI14_30_70 | 1 | 196 | 48.5% | -6.6% |
| SOL | RSI14_30_70 | 2 | 196 | 45.9% | -11.7% |
| SOL | RSI14_30_70 | 3 | 196 | 52.5% | 1.6% |
| SOL | RSI14_30_70 | 4 | 195 | 50.3% | -3.0% |
| SOL | SMA5_0P4 | 1 | 535 | 50.3% | -2.9% |
| SOL | SMA5_0P4 | 2 | 535 | 49.5% | -4.4% |
| SOL | SMA5_0P4 | 3 | 535 | 52.1% | 0.8% |
| SOL | SMA5_0P4 | 4 | 535 | 49.2% | -5.2% |
| XRP | BB_STOCH_VOL | 1 | 86 | 61.6% | 19.8% |
| XRP | BB_STOCH_VOL | 2 | 86 | 52.3% | 1.1% |
| XRP | BB_STOCH_VOL | 3 | 86 | 53.5% | 3.5% |
| XRP | BB_STOCH_VOL | 4 | 85 | 60.0% | 16.5% |
| XRP | RSI14_30_70 | 1 | 195 | 51.3% | -0.9% |
| XRP | RSI14_30_70 | 2 | 194 | 44.9% | -13.8% |
| XRP | RSI14_30_70 | 3 | 194 | 53.6% | 3.7% |
| XRP | RSI14_30_70 | 4 | 194 | 57.2% | 10.9% |
| XRP | SMA5_0P4 | 1 | 508 | 51.8% | 0.0% |
| XRP | SMA5_0P4 | 2 | 508 | 54.1% | 4.8% |
| XRP | SMA5_0P4 | 3 | 508 | 52.9% | 2.4% |
| XRP | SMA5_0P4 | 4 | 507 | 56.2% | 8.9% |

## Monte Carlo: 100 future signals at 0.50 assumed entry

10,000 moving-block bootstrap paths, eight adjacent 15m contracts per block, seed 20261021. This resamples the observed outcome sequence to retain short serial dependence; it does not forecast liquidity or regime changes.

| Asset | Strategy | N observed | P5 net $/100 $1-stake trades | Median | P95 | P(net loss) |
|---|---|---:|---:|---:|---:|---:|
| BTC | BB_STOCH_VOL | 614 | -3.50 | 12.50 | 28.50 | 9.1% |
| BTC | RSI14_30_70 | 2129 | -13.50 | 2.50 | 20.50 | 35.4% |
| BTC | SMA5_0P4 | 1022 | -9.50 | 8.50 | 26.50 | 22.2% |
| ETH | BB_STOCH_VOL | 1306 | -9.50 | 7.50 | 24.50 | 22.3% |
| ETH | RSI14_30_70 | 935 | -17.50 | -1.50 | 16.50 | 50.3% |
| ETH | SMA5_0P4 | 1977 | -11.50 | 6.50 | 22.50 | 25.6% |
| SOL | BB_STOCH_VOL | 872 | -11.50 | 2.50 | 18.50 | 35.7% |
| SOL | RSI14_30_70 | 783 | -19.50 | -5.50 | 10.50 | 69.7% |
| SOL | SMA5_0P4 | 2140 | -17.50 | -3.50 | 12.50 | 59.0% |
| XRP | BB_STOCH_VOL | 343 | -5.50 | 10.50 | 26.50 | 13.3% |
| XRP | RSI14_30_70 | 777 | -15.50 | 0.50 | 16.50 | 47.3% |
| XRP | SMA5_0P4 | 2031 | -13.50 | 4.50 | 20.50 | 31.9% |

## Decision gate

A live candidate needs all of: sufficient independent market samples, positive *out-of-sample* results after observed quote/fill data and fees, stable walk-forward folds, and a lower confidence bound above its price-dependent break-even. This archive alone cannot supply the execution evidence. The appropriate next dataset is the token-level CLOB price history plus actual fills/order events keyed to these `market_id` values.

## Provenance

- Inputs: `research/_tar_extract/data/polymarket/markets/*.parquet` and `research/{btc,eth,sol,xrp}_ohlcv_15m.parquet`.
- Reproduce: `.\.venv-local311\Scripts\python.exe research\backtest_tar_walkforward.py`.
- Fee reference: Polymarket Help Center, [Trading fees](https://help.polymarket.com/en/articles/13364478-trading-fees).
- Overfitting reference: Bailey et al., [The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf).
