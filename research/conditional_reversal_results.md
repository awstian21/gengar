# Conditional Reversal Analysis — Polymarket
_Generated: 2026-04-06 20:20_
- Sampled files: 1025 / 68646
- Raw rows: 6,040,000
- Known-outcome tokens: 29,090 (YES: 14544, NO: 14546)
- Elapsed: 30.1s

---
## Analysis A — "Currently at price X" conditional reversal
Late price = median of last 25% of trades (by block number)

| Late Price Bucket | n | YES n | NO n | YES % | NO % | EV(hold) |
|---|---|---|---|---|---|---|
| 0.50-0.60 | 175 | 123 | 52 | 70.3% | 29.7% | 0.7029 |
| 0.60-0.70 | 178 | 141 | 37 | 79.2% | 20.8% | 0.7921 |
| 0.70-0.80 | 234 | 209 | 25 | 89.3% | 10.7% | 0.8932 |
| 0.80-0.85 | 174 | 169 | 5 | 97.1% | 2.9% | 0.9713 |
| 0.85-0.90 | 252 | 248 | 4 | 98.4% | 1.6% | 0.9841 |
| 0.90-0.95 | 716 | 713 | 3 | 99.6% | 0.4% | 0.9958 |
| 0.95-0.99 | 4262 | 4260 | 2 | 100.0% | 0.0% | 0.9995 |

---
## Analysis B — Peak-then-drop trailing stop signal
Tokens that touched max_price >= 0.80. drop_from_peak = max_price - post_peak_late_price.

| Drop from Peak | n | YES n | NO n | YES % | NO % |
|---|---|---|---|---|---|
| 0.00-0.05 | 14527 | 14527 | 0 | 100.0% | 0.0% |
| 0.05-0.10 | 13 | 13 | 0 | 100.0% | 0.0% |
| 0.10-0.15 | 4 | 3 | 1 | 75.0% | 25.0% |
| 0.20-0.30 | 1 | 0 | 1 | 0.0% | 100.0% |
| >0.30 | 658 | 1 | 657 | 0.2% | 99.8% |

**Interpretation:** Higher drop_from_peak → higher probability the market resolves NO (trailing stop signal).

---
## Analysis C — Bracket EV simulation (min<0.30, max>=0.85)
- n = 1210 (YES: 1051, NO: 159)
- YES% = 86.9%  |  NO% = 13.1%
- Average entry price (median first 3 trades): 0.335
- EV(hold to resolution): 0.8686  (profit vs entry: +0.5336)
- EV(TP at 0.85):         0.8500  (profit vs entry: +0.5150)
- **Recommendation at 0.85: HOLD**
