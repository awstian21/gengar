# Bitstamp altcoin 15-minute history audit — 2026-10-09

## Dataset and integrity

The public Bitstamp OHLC API was paginated by `research/fetch_bitstamp_alt_full_history.py`. These are the complete intervals returned by Bitstamp for each USD pair as of the download, not a claim about every venue's listing history. Local compressed files are under `data/` and intentionally remain outside Git.

| Pair | First UTC candle | Last UTC candle | Candles | Missing 15m slots | Zero-volume candles |
| --- | --- | --- | ---: | ---: | ---: |
| ETH/USD | 2017-09-07 00:00 | 2026-10-09 06:30 | 318,651 | 0 | 690 (0.22%) |
| SOL/USD | 2022-08-18 12:00 | 2026-10-09 06:45 | 145,228 | 0 | 19,284 (13.28%) |
| XRP/USD | 2016-12-16 13:30 | 2026-10-09 06:45 | 344,038 | 0 | 7,794 (2.27%) |

The audit found no duplicate or unordered timestamps, unaligned timestamps, or invalid OHLC/negative-volume rows. Zero-volume bars can weaken inference about an executable spot trade, especially for early SOL history. Data-quality calculations and yearly counts are reproducible in `research/audit_bitstamp_alt_history.py` and `research/bitstamp_alt_history_audit_2026-10-09.json`.

## Fixed historical AutoBTC signal replay

We applied the profile reconstructed from commit `3487b3b`: SMA5 deviation ±0.4%, RSI(14) 30/70, ATR(14)/price at least 0.08%, and the 13:00 UTC exclusion. The signal uses closed candles through time *t* and scores the direction of the following 15-minute Bitstamp candle, from its open to its close. Flat next candles are excluded. This is a spot-price directional proxy. It has no Polymarket contract outcomes, bid/ask, fill probability, fees, or PnL.

| Pair | SMA5 signals | SMA5 direction correct | RSI signals | RSI direction correct |
| --- | ---: | ---: | ---: | ---: |
| ETH/USD | 69,364 | 54.95% | 63,048 | 54.63% |
| SOL/USD | 31,952 | 52.02% | 26,030 | 52.23% |
| XRP/USD | 89,185 | 53.79% | 60,648 | 54.48% |

Temporal variation matters. ETH SMA5 ranged from 51.59% in 2017 to 58.43% in 2023. SOL RSI was 46.94% in 2022 and 54.90% in 2026. XRP SMA5 was 49.30% in 2017 and 56.62% in 2020. These are descriptive yearly slices, not tuned regimes; adjacent signals overlap and are not independent trials.

## Resolved Polymarket contract cross-check

The local `research/resolved_markets.parquet` archive has resolved 15-minute Up/Down contracts in 2025–2026. `research/replay_alt_bitstamp_actual_markets.py` matches each contract start with the prior completed Bitstamp candle and scores the same fixed historical AutoBTC rules against the **contract's resolved outcome**.

| Pair | Matched settled contracts | SMA5 correct | RSI correct | Next Bitstamp candle agrees with contract outcome |
| --- | ---: | ---: | ---: | ---: |
| ETH | 13,742 | 1,248 / 2,286 (54.59%) | 1,475 / 2,755 (53.54%) | 13,387 / 13,719 (97.58%) |
| SOL | 9,462 | 1,030 / 2,032 (50.69%) | 999 / 1,915 (52.17%) | 9,091 / 9,447 (96.23%) |
| XRP | 9,477 | 1,030 / 1,910 (53.93%) | 970 / 1,899 (51.08%) | 9,144 / 9,472 (96.54%) |

The last column excludes flat next candles. The 2.42–3.77% spot/contract disagreement shows why the spot proxy cannot replace settled outcomes. Even the contract results remain directional only: the archive has no executable entry quote, fill, or fee at signal time. The 2026 ETH SMA5 cohort scored 268/449 (59.69%), but 2025 scored 980/1,837 (53.35%). This temporal difference argues for period-specific evaluation before considering any change to execution.

## Research use

- Preserve pair-specific and year-specific results. Pooling ETH, SOL and XRP into one AutoBTC win rate hides different behavior.
- Recheck SOL with a volume floor and separately measure its zero-volume periods before using this venue's history as an execution proxy.
- For actual prediction-market evaluation, keep the exact contract matching above and collect contemporaneous executable quotes. Do not infer Kelly size or profitability from directional hit rates.

Sources: `data/{ethusd,solusd,xrpusd}_15m_bitstamp_full.json.gz`; `research/resolved_markets.parquet`; `research/fetch_bitstamp_alt_full_history.py`; `research/audit_bitstamp_alt_history.py`; `research/replay_alt_bitstamp_actual_markets.py`; `research/HISTORICAL_AUTOBTC_PROFILE_REPLAY_2026-10-08.md`.
