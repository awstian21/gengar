# BTC Session Regime Study Protocol

## Purpose

Adapt the INTC extreme and time-of-day methodology to BTC without transferring INTC findings as if they were BTC facts. The output is a conditional forward-distribution study for AutoBTC and future Perps strategies.

## Event chain

`baseline -> regime -> session -> extension -> candidate extreme -> continuation test -> confirmation -> forward path -> decision`

Every observation must be timestamped at the latest closed candle. No feature may use future candles, future session high/low, or the final outcome.

## Session map

Use UTC buckets so the study is reproducible across daylight-saving changes:

- Asia: 00:00-07:59
- Europe: 08:00-12:59
- US: 13:00-20:59
- late/transition: 21:00-23:59
- overlap buckets: Asia-Europe 08:00-09:59 and Europe-US 13:00-14:59

Also report rolling 15-minute and 60-minute buckets, weekday, month, and event windows. A session label is context, not a trade trigger.

## Causal features

For each closed 1m and 15m bar record: return, realized volatility, ATR and ATR percentage, EMA20/EMA50 slope, Bollinger width, VWAP distance and acceptance/rejection, relative volume by same UTC bucket, range efficiency, gap from session anchor, extension from SMA20/50/200, prior high/low distance, Polymarket best bid/ask, spread, depth and price-change age. Funding, basis, open interest and mark/index divergence are context for Perps only.

## Regime labels

Initial labels are hypotheses and remain shadow-only:

- `range`: low efficiency, limited EMA slope, moderate realized volatility;
- `expansion_up` / `expansion_down`: high efficiency and volatility with directional slope and participation;
- `trend_up` / `trend_down`: persistent slope and accepted VWAP-side structure;
- `hazard`: volatility or spread/depth outside the executable envelope;
- `unknown`: insufficient data.

Calibrate thresholds inside each training fold. Never tune them on the final holdout.

## Extreme and confirmation definitions

An extreme is a new session high/low or an extension above a fixed ATR-normalized percentile. It becomes a candidate event only after the bar closes. Confirmation fields are failed continuation, VWAP rejection or reclaim, lower/high structure break, relative volume change, and time since extreme.

Record both cases: extreme followed by continuation and extreme followed by reversal. An early high is a prior, never an automatic exit or short signal.

## Forward outcomes

For every candidate event calculate forward returns and path at 5, 15, 30 and 60 minutes; probability of a new extreme; time-to-event; MAE; MFE; close location; spread and simulated fill cost. For a strategy, report EV net of fees, slippage and depth, not win rate alone.

## Validation

Use chronological train/validation/test splits and rolling walk-forward windows. Freeze features, labels and thresholds before each holdout. Report base rate, conditional probability, lift, false-positive rate, confidence intervals, sample size and stability by session and regime. The final holdout is never used to select a strategy.

## Promotion gate

A session or regime rule remains research-only unless it has at least 100 independent OOS observations per claimed regime, positive net EV, PF above 1.15, a positive lower 95% bootstrap interval for the relevant return/EV measure, and nonnegative performance in at least 3 of 4 walk-forward windows. Then it moves to shadow, then paper. No automatic live promotion.

## Outputs

1. Versioned event ledger with source and receive timestamps, contract/token, book state, regime, signal, decision, simulated/actual fill, outcome and error code.
2. Session matrix with conditional distributions and MAE/MFE.
3. Hypothesis card containing one rule, one causal feature set, one frozen evaluation window and one promotion decision.
4. Obsidian daily note summarizing evidence, rejected hypotheses, infrastructure errors and next experiment.

JEV may summarize the ledger and suggest hypotheses once per cycle or day. It remains outside the order hot path and cannot change AutoBTC parameters.
