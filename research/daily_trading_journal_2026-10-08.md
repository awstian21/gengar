# AutoBTC trading journal — 2026-10-08 (America/Lima)

## Scope and data quality

This journal covers the BTC-only paper runner after executable quote capture was
enabled.  It is a paper record: no order was sent.  The journal stores the
quoted best bid/ask, a one-cent execution buffer, the calculated crypto fee
rate, and the settled outcome.

Sources:

- `logs/auto_btc_journal.jsonl`
- `logs/autobtc_paper_quotes.stdout.log`
- `engine/modules/auto_btc.py`

## Entry hypothesis

The active hypothesis is short-term mean reversion: when RSI(14) is above 70
on the completed 15-minute BTC candle, buy the **Down** outcome of the active
BTC 15-minute Polymarket contract.  The execution model uses the current best
ask plus a one-cent FOK slippage buffer and prices the crypto fee at 7.2% of
the relevant payoff component.

The thesis is falsifiable: if the price remains directional after RSI enters
the overbought area, repeated Down entries lose despite a narrow book spread.

## Quote-captured paper results

| Time | Signal | Side | Best bid / ask | Entry cap | Outcome | Paper PnL |
| --- | --- | --- | ---: | ---: | --- | ---: |
| 15:35 | RSI 15m BTC | Down | 0.54 / 0.55 | 0.56 | Loss | -$5.95 |
| 16:17 | RSI 15m BTC | Down | 0.62 / 0.63 | 0.64 | Win | +$3.22 |
| 16:32 | RSI 15m BTC | Down | 0.45 / 0.46 | 0.47 | Loss | -$5.64 |
| 22:32 | RSI 15m BTC | Down | 0.66 / 0.67 | 0.68 | Loss | -$5.95 |
| 22:47 | RSI 15m BTC | Down | 0.45 / 0.46 | 0.47 | Loss | -$5.64 |
| 23:02 | RSI 15m BTC | Down | 0.34 / 0.35 | 0.36 | Loss | -$5.94 |
| 23:17 | RSI 15m BTC | Down | 0.45 / 0.46 | 0.47 | Win | +$6.14 |
| 23:32 | RSI 15m BTC | Down | 0.50 / 0.51 | 0.52 | Win | +$5.31 |

Resolved sample: **3 wins, 5 losses, -$14.44 net paper PnL**.  Every recorded
book spread was $0.01.  One additional Down entry at 23:47 remained open at
the close and is excluded from the result.

## Signals declined by the engine

Two RSI Down candidates were correctly rejected because their calculated EV
ROI was negative after the quoted entry price and fee:

| Time | Ask | Reason |
| --- | ---: | --- |
| 15:47 | 0.70 | EV ROI -0.96%, below the 0.375% minimum |
| 16:02 | 0.73 | EV ROI -3.74%, below the 0.375% minimum |

This is useful evidence: a narrow spread alone does not make a high-priced
binary contract attractive after fees.

## Interpretation of wins and losses

The three wins occurred at entry caps 0.47, 0.52, and 0.64.  The five losses
included low entry caps of 0.36 and 0.47 as well as high caps of 0.56 and 0.68.
Entry price by itself did not separate the outcomes in this small sample.

All eight settled entries took the same direction: Down after an overbought
RSI reading.  The losing cluster shows that an oscillator can remain elevated
while BTC continues upward.  It does not yet show whether the cause was a
trend regime, timing within the contract, or the underlying/oracle price gap;
those fields need further collection before claiming a causal filter.

## Lessons for discretionary trading

1. Treat overbought RSI as a condition to investigate, not proof of an
   immediate reversal.  In a persistent move, fading it repeatedly can create
   several correlated losses.
2. Start from the executable ask and fee, then assess the trade.  A strong
   chart idea at 0.70–0.73 had negative modeled EV and was correctly skipped.
3. Keep related trades grouped by market regime and direction.  Counting each
   as independent hides concentration risk when they are all the same
   mean-reversion bet.

## Reusable lessons for the perps research folder

1. Record both sides of the book and the execution cap on every simulated
   entry.  Backtests based on mid-price overstate a strategy's usable edge.
2. Add a regime feature to every mean-reversion candidate: at minimum, the
   distance and slope of a higher-timeframe moving average and an ATR-based
   trend-strength measure.  Evaluate it out of sample rather than tuning it on
   these eight results.
3. Attribute repeated losses to a *trade family* (same signal direction and
   regime) before adjusting size.  A perps strategy should cap aggregate
   exposure to one directional hypothesis, not merely cap individual trades.

## Next evidence to collect

The paper runner now appends bid, ask, spread, quote time, fee rate, signal,
and settlement outcome for BTC-only entries.  The next journal can test whether
losses cluster by higher-timeframe trend, entry price band, or time remaining
without assuming any conclusion in advance.
