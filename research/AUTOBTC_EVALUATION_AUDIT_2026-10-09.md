# AutoBTC evaluation integrity audit — 2026-10-09

## Result

AutoBTC can now record forward BTC paper entries with a contemporaneous book quote, minimum share size, visible ask depth at the price cap, a market identifier, and a final closed-market outcome. The historical archive remains useful for directional research, but it cannot establish executable profit because it has no contemporaneous order books or fills.

The read-only reconciliation of the ten quote-captured BTC RSI paper positions found **10/10 outcome matches** against closed Gamma markets. These are **five wins and five losses**. Their recorded journal PnL was **-$6.4662**; correcting the omitted match fee on losses gives **-$7.4959 paper PnL**. None of those ten entries retained book depth, and none represents a real fill. The audit can be reproduced with `python -m research.audit_autobtc_paper_evidence` and writes `research/autobtc_paper_evidence_audit_2026-10-09.json` locally.

An additional legacy journal defect became visible when the new monitor settled old positions. On the Solana 2026-10-08 14:30 ET market, the archive records a **SMA5 Down loss** and an **RSI Up opening**, but no RSI closing row. Both shared a title, so the old title-only deduplicator suppressed the RSI close. The official closed market reports **Up** at 1 and **Down** at 0. The RSI paper outcome is therefore independently identifiable as a win; at its recorded $5.98 stake and 0.46 entry, the hypothetical net result is **+$6.7875** using the historical 0.072 fee assumption. It is excluded from the operational journal totals because that close was never recorded and no executable quote was captured. The deduplicator now distinguishes legacy title, signal, and direction so this collision cannot recur.

## Defects corrected

| Evaluation defect | Repair |
| --- | --- |
| A best ask of 0.95 or 0.05 closed a position before official resolution. | Require Gamma `closed=true`, exact 1/0 outcome prices, and an ID matching the held token or V2 position. Book prices no longer determine WIN/LOSS. |
| The journal omitted the outcome token and paired openings and closings only by title. Two positions sharing a title could lose a close row. | Persist token, market slug/ID/version and execution mode; deduplicate by token in the correct paper or pilot journal. |
| A failed close-journal write could silently remove a position and erase its evaluation result. | Keep the position and retry until the close row is written. Position snapshots now replace the file atomically. |
| Paper accepted a top-of-book price even when the proposed order was smaller than the book minimum or exceeded visible depth at its one-cent cap. | Capture both constraints from the book and skip those unfillable paper entries. Actual fill remains unverified. |
| The old reporting feed repaired fee-only winning rows but left old quote-captured paper losses without their match fee. | Recompute the old paper cohort with its recorded fee rate, preserving the source journal. New resolved rows retain their own recorded PnL. |
| Market discovery and resolution read V1 `clobTokenIds` only. | Select `clobTokenIds` for V1 and `positionIds` for V2, according to Gamma `version`. |
| BTC and altcoin historical scripts used a different RSI smoothing, included the current volume in its baseline, omitted closed-market and ATR checks, and could label a strategy `PROMOTE` at a fictitious fixed $0.55 entry. | Align indicators and gating more closely with AutoBTC, require a closed 1/0 market, use the current 7% crypto taker rate for illustrations, and label all fixed-price results `DIRECTIONAL ONLY`. Monte Carlo outputs are explicitly conditional on the hypothetical price and independent resampling. |

The corrected BTC directional replay reduced the BB+StochRSI sample from **861 to 539** after applying the current ATR/quiet-market gate and indicator definitions. Its directional win rate is **56.4%**; the illustrative payout at $0.55 is **-$0.006 per $1**. This is not an executable return. The full revised study is `research/AUTOBTC_ACTUAL_VALIDATION_2026-10-07.md`; macro and altcoin reports were regenerated with the same warning.

## What remains unmeasured

- Paper depth at capture is only visible liquidity; it cannot prove a FOK would fill after signing and network delay. Previous paper entries did not save depth at all.
- Historical settled-market datasets lack time-matched executable asks, depth, rejected orders, and real wallet debits. Fixed-price payout and bootstrap P(profit) cannot promote a live strategy.
- The exact-signal historical win-rate priors for BB+StochRSI, SMA5, and dual timeframe are not calibrated by entry price and regime. RSI solo has no assigned forecast.
- For any future real fills, reconcile actual spend, shares and redemption with account activity before calling net PnL realized.

Validation: **93 local tests passed** after the repairs; no orders, redemptions or transfers were sent. The BTC-only `DRY_RUN` process was restarted and confirmed active. Official references: [market identifiers and status](https://docs.polymarket.com/market-data/market-details), [order-book minimum share size](https://docs.polymarket.com/trading/place-orders), and [crypto taker fees](https://docs.polymarket.com/trading/fees).
