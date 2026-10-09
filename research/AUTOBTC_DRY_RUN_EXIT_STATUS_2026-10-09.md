# AutoBTC dry-run exit status — 2026-10-09

## Operational status

The BTC-only paper process is running with `DRY_RUN=true`, `LIVE_PILOT=false`, and `AUTO_BTC_ONLY=true`. Its status reports `mode=DRY_RUN`, `assets=["BTC"]`, and measured 15-minute regime labels after the 51-candle fetch repair. The current process has not created a new quote-captured, resolved BTC paper position since that repair. Two recent RSI Up candidates were rejected by the configured 0.35–0.75 entry-price band (quoted 0.79 and 0.32).

Pricing and spend mechanics were repaired in commit `9b7512a`; regime data capture was repaired in `7d9dcc6`. The full local test suite passed 78 tests before the final regime adjustment, and the focused suite passed 27 tests afterward. These checks establish local behavior with test clients. The paper process cannot prove a real fill or actual wallet debit.

## Available outcome evidence

Ten quote-captured BTC RSI 15-minute paper positions have resolved: 5 wins and 5 losses. The journal recorded -$6.4662 using the old convention that did not charge the taker fee to losses. Adding the fees recorded at each historical entry produces **-$7.4959** paper PnL. The original journal remains unchanged.

The old runner captured only 30 15-minute candles, so all ten entry rows have `regime=unknown`. `research/recover_autobtc_paper_regimes.py` retrieved public Binance candles and recomputed the regime using only candles closed before each entry:

| Reconstructed regime | Trades | Wins | Fee-corrected paper PnL |
| --- | ---: | ---: | ---: |
| Trend up | 7 | 4 | +$1.2783 |
| Volatile range | 3 | 1 | -$8.7742 |

All ten entries bought Down after an overbought RSI signal. These small, overlapping groups do not establish a causal regime rule or justify a blanket trend filter. The old EV/Kelly code mistakenly attributed the BB+StochRSI `0.712` historical win rate to RSI solo. The `+$19.84` projection calculated from it is invalid for RSI. The code now leaves RSI paper EV unestimated and rejects an RSI real-money order without a signal-specific probability.

## Exit decision

The operational dry-run checks are complete: the engine runs in paper mode, restricts itself to BTC, collects executable quotes and regime labels, applies a corrected fee-aware EV calculation, and records results. Strategy validation is **open** because the corrected, regime-labeled forward cohort has no resolved entry yet and the fixed win probabilities have not been calibrated against executable asks and actual contract outcomes. No arbitrary trade count or waiting period is implied; the user can choose the review window. The paper process continues to collect the needed observations.

Before interpreting any future run as demonstrated edge, evaluate each signal's realized net return and forecast calibration by executable price and regime, with outcomes later than the model-fit window. Reconcile actual exchange spend and shares separately if a real fill is ever authorized; `max_spend` is documented as an estimate.

Sources: `logs/auto_btc_journal.jsonl`, `logs/auto_btc_status.json`, `logs/autobtc_paper_edge.stdout.log`, `research/autobtc_paper_regime_recovery_2026-10-09.json`, and `research/AUTOBTC_EDGE_REPAIR_2026-10-09.md`.
