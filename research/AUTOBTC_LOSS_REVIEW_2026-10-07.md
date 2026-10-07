# AutoBTC loss review — 2026-10-07

## Scope

This review covers the three resolved losing trades of the real BTC-only pilot on 7 October 2026. It uses the persisted live journal and contemporaneous runtime logs. It does not infer any unrecorded fill or price data.

## Evidence

| Market window (ET) | Direction / signal | Entry | RSI14 | ATR / price | Volume ratio | Result | What the runtime allowed |
|---|---:|---:|---:|---:|---:|---:|---|
| 05:30–05:45 | UP / `RSI_15M_BTC` | $0.55 | 25.9 | 0.16% | 2.29x | -$1.00 | RSI standalone only |
| 10:45–11:00 | UP / `RSI_15M_BTC` | $0.53 | 16.6 | 0.31% | 0.68x | -$1.00 | RSI standalone; volume was below the BB filter threshold |
| 11:15–11:30 | UP / `RSI_15M_BTC` | $0.62 | 25.3 | 0.32% | 1.15x | -$1.00 | RSI standalone; high-volatility continuation |

The two winning RSI trades in the same live series had entries at $0.45 and $0.48 with ATR/price of 0.17% and 0.19%, respectively. That is only two cases, so it is evidence for a hypothesis, not a rule.

## What should have been better

1. **No RSI-only live entry.** RSI below 30 is an oversold condition, not proof of a reversal. All three losses entered long while the decline could continue. The first loss also bypassed the strategy's own volume confirmation.
2. **Do not label EV as positive from stale win rates.** The execution path used a fixed 71.2% win probability for RSI. The actual-market validation rejects the historical premise, so the displayed positive EV was not decision-grade.
3. **Treat high volatility as a separate regime.** The two later losses had ATR/price above 0.30%, materially higher than the two wins. This supports testing a high-volatility block or a separate momentum model, but not deploying either from five trades.
4. **Price discipline needs testing.** All losses paid $0.53–$0.62; both wins paid $0.45–$0.48. A provisional $0.50 maximum would have excluded all three losses and kept both wins, but that is too small a sample to promote. It is a walk-forward test candidate only.

## Current protection

The active live-pilot code already restricts live execution to the BB+StochRSI 15m path. RSI-only, SMA5 and 5m paths are research/paper paths. The pilot itself remains paused because BB+StochRSI also failed the recent actual-resolved-market validation.

## Required validation before a restart

Use only BTC 15m Polymarket markets and chronological folds. Compare these fixed candidate gates against a no-trade baseline:

- BB+StochRSI with 5m confirmation;
- entry price at or below $0.50;
- ATR/price below 0.30%;
- no RSI-only trades.

A candidate must pass the final chronological fold after fees and have a Wilson lower confidence bound above its fee-adjusted break-even rate. The live process must remain stopped unless a candidate passes.
