# AutoBTC legacy forecast attribution check — 2026-10-09

Ten BTC RSI 15-minute paper entries have a recorded executable ask, one-cent FOK cap, stake, fee rate, and paper settlement. `research/assess_autobtc_paper_calibration.py` recomputes each result from its recorded fee and entry cap without modifying the operational journal.

| Metric | Result |
| --- | ---: |
| Resolved quote-captured entries | 10 |
| Wins / losses | 5 / 5 |
| BB+StochRSI forecast mistakenly assigned to RSI solo by old code | 71.2% |
| Observed win rate | 50.0% |
| 95% Wilson interval | 23.66%–76.34% |
| Sum of old, invalid projected EV at entry caps | +$19.84 |
| Fee-corrected paper PnL | -$7.50 |
| Brier score, misapplied 71.2% forecast | 0.2949 |
| Brier score, entry cap as a simple probability benchmark | 0.2321 |

The 71.2% came from the historical **BB+StochRSI** strategy, not standalone RSI. The catch-all branch in AutoBTC incorrectly assigned it to these RSI entries; consequently +$19.84 was an invalid projection, not an expected profit for RSI. The Brier score is mean squared probability error, so lower is better. The entry cap is only a simple benchmark, not a fair-value oracle. The ten trades are clustered and all use the same RSI direction. Their 50% observed win rate is too imprecise to become a new forecast.

AutoBTC now maps historical probabilities to exact BTC signal names. Standalone RSI may still collect paper outcomes, with null win probability and null modeled EV. A real-money path rejects RSI until it has a signal-specific probability. The legacy BB+StochRSI, SMA5, and dual-timeframe figures are historical priors, not forward-calibrated forecasts.

No post-repair, regime-labeled BTC paper trade has settled yet. The active BTC-only `DRY_RUN` process continues recording candidates. The next useful comparison is by executable price, time remaining, and measured regime after a complete new paper entry/settlement cycle. We should freeze any probability rule before measuring its later outcomes; selecting the best slice of these ten would overfit.

Sources: `logs/auto_btc_journal.jsonl`; `research/assess_autobtc_paper_calibration.py`; `research/AUTOBTC_DRY_RUN_EXIT_STATUS_2026-10-09.md`.
