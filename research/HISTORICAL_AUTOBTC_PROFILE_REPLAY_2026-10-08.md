# Historical AutoBTC profile replay

## What was reconstructed

The implementation was taken from commit `3487b3b`, the version behind the
April AutoBTC journal.  This is a fixed reconstruction, not a parameter search:

- SMA(5) mean-reversion: enter Up below `-0.4%` and Down above `+0.4%`.
- RSI(14) mean-reversion: Up below 30 and Down above 70.
- Require 15-minute ATR/price of at least `0.08%`.
- Exclude 13:00 UTC.
- The code path for SMA5 and standalone RSI asks for a **15-minute** contract.

The journal uses labels such as `SMA5_15M` on a few 5-minute titles.  That is a
data-recording inconsistency, so those entries are not used to redefine the
code's intended contract horizon.

## Evidence in the April operational journal

The non-reconstructed legacy window from 7–21 April contains 21 resolved
records: 17 wins and 4 losses, for **+$45.73** recorded PnL.  Fourteen of these
resolved rows retain a transaction id; the remaining seven are settlement rows
recorded by the older journal format.  By signal:

| Signal | Resolved | Wins | Recorded PnL |
| --- | ---: | ---: | ---: |
| BTC SMA5 | 10 | 8 | +$19.87 |
| BTC RSI | 4 | 4 | +$12.74 |
| ETH SMA5 | 6 | 4 | +$8.42 |
| ETH RSI | 1 | 1 | +$4.70 |

This is evidence that the bot had a profitable historical run.  It is a small
cohort and should not be treated as a standalone estimate of production EV.

## Independent partial replay

The local data includes 178 resolved BTC 15-minute Polymarket contracts and
matching Binance 15-minute candles for 177 of them.  Applying the fixed rules
at each contract start, using completed candles only, produced:

| Signal | Contracts | Wins | Hit rate | 95% Wilson lower bound |
| --- | ---: | ---: | ---: | ---: |
| SMA5 | 87 | 62 | 71.26% | 60.89% |
| RSI | 88 | 58 | 65.91% | 55.51% |

This directional replay explains why the April profile looked stronger than the
later generic 15-minute proxy: it uses the original price signal, ATR gate, and
time exclusion.  It does **not** establish PnL because the archive has final
market outcomes but no historical executable bid/ask, fill probability, or
queue position.

## What remains different from a live claim

- The local 15-minute candle archive ends before many later April journal
  entries, so this is a partial replay.
- Historical entry prices ranged from 0.50 to 0.69; using a frozen 0.55 price
  in a replay would be a different strategy.
- Fees, spreads, and order fills need contemporaneous order-book data before
  calculating Kelly size or net expected value.

The reproducible script is
`research/reconstruct_historical_autobtc_profile.py` and writes
`research/historical_autobtc_profile_replay_2026-10-08.json`.
