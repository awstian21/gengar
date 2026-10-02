# Fresh Small-Wallet Hunt — Strict Quantitative Audit

_Generated: 2026-04-27 ~06:00 UTC_
_Bankroll context: $148 USDC copy-trader, hunting for fresh wallet (<7 days old, <$1k size, high WR with real edge to copy 1:1)_

---

## TL;DR — Honest Verdict

**No fresh wallet meets the strict bar for inclusion in LEADERS this week.**

After auditing 21 truly fresh wallets (full activity history < 3000 events AND first event <= 7 days ago), the hunt produced:

- **0 wallets** with verifiable TRUE ROI > 15% on N >= 50 directional resolved trades after correcting for the audit_wallet.py methodology bug (see "Methodology correction" below).
- **1 marginal candidate** (`0xabaa42…`) — fresh today (5.2h activity), TRUE ROI +11%, WR 92% on N=91, but pattern strongly overlaps existing GENGAR-top1/4 leaders and has only 5 hours of data.
- **2 break-even active wallets** (`0x4e1322`, `0x6a95d1`) — TRUE ROI ~+2.5%, basically zero edge after fees/slippage.
- **All other candidates' "high WR/ROI" claims collapsed** when held-but-resolved-against losing positions were properly accounted for.

**Recommendation: do NOT add any fresh wallet to LEADERS this week. Shadow-watch `0xabaa42…` for 7 days; revisit when N >= 250 decisive trades are accumulated. Expected outcome: regression to ~5% ROI net, redundant with GENGAR top1/4.**

---

## Methodology correction — critical

`audit_wallet.py` (D:/claude/polybot/research/_raw/_high_roi_candidates/audit_wallet.py) classifies a cid as **"resolved"** when it has any REDEEM event (line 101) and computes WR over those resolved cids. This **misses two large loss buckets**:

1. **Pending positions held to expiry that resolved against them** — appear as `redeemed=0` "pending" but the underlying market already settled. The position is worthless ($0 currentValue), with cost basis still on the books. These are **silent losses** masquerading as open trades.
2. **Pending positions sold via SELL events at a loss** — `audit_wallet.py` adds `got_sell` to the redeemed bucket only when `redeemed > 0`. SELL-only-no-REDEEM cids end up classified as "pending" in the audit but are actually closed losers. Trader 0x9d897e: 313 such cids, $-299 in hidden losses.

**Corrected metric used here**: TRUE NET = (sum REDEEM USDC + sum SELL USDC + sum currentValue of open positions) − sum BUY USDC. Computed per wallet via independent /activity + /positions firehose pull (see `D:/claude/polybot/research/_raw/_fresh_hunt/`).

**Magnitude of distortion** observed:
| Wallet | audit_wallet ROI | TRUE NET ROI | Δ |
|---|---:|---:|---:|
| 0x9d897e | +107.2% | **-1.1%** | -108pts |
| 0xe9a8c9 | +29.1% | **-1.1%** | -30pts |
| 0x9152cc | +30.1% | **-39%** | -69pts |
| 0xdce37c | +65.6% | **negative** | regression |

This is the **largest systematic bias in the audit pipeline** found in this engagement. Recommend updating the LEADERS audit script.

---

## Summary table — all 21 truly-fresh candidates

`Total on-chain` = USDC (legacy + native PoS) + sum of /value PM positions (current).
`TRUE WR` = wins/(wins+losses) where decisive = REDEEM>0 OR SELL>0; held-to-zero counted as loss.
`TRUE NET ROI` = independent cashflow recompute (REDEEMs+SELLs+currentValue−BUYs)/BUYs.
`N_dec` = decisive cids (resolved + closed-via-sell) with non-zero spent.

| Wallet | First trade (UTC) | Days | On-chain $ | TRUE WR | Wilson 95% CI | TRUE NET ROI | N_dec | Avg $ | Verdict |
|---|---|---:|---:|---:|---|---:|---:|---:|---|
| 0xabaa421ad70c44c57214a8928bed124afecece33 | 2026-04-27 03:56 | 0.21 | $32 | 92.1% | 84.6–96.1% | **+11.0%** | 91 | $5.24 | **MARGINAL — shadow** |
| 0x4e1322e22e12f14d9a239f1909afe8042080b20b | 2026-04-23 10:33 | 3.93 | $2 | 91.2% | 88.6–93.3% | +2.5% | 558 | $3.06 | break-even, redundant w/ GENGAR top1 |
| 0x6a95d162c25f68045b853f170c2618b13dce3be6 | 2026-04-27 03:45 | 0.22 | $96 | 75.7% | 68.1–82.0% | +2.8% | 144 | $2.77 | break-even |
| 0xe9a8c9b92c18c91d5bded64ca39bc257abdd422a | 2026-04-26 08:48 | 1.01 | $6 | 100.0% | 96.6–100% | -1.1% | 109 | $2.38 | REJECT — loss-via-held |
| 0x9d897ef7adf09d2bc83a532817f3b0bd767518d0 | 2026-04-25 07:32 | 2.06 | $28 | 29.6% | 25.6–34.0% | -1.1% | 450 | $1.01 | REJECT — flat |
| 0x9152cc05745487aef6281255f659940fe18609a2 | 2026-04-23 08:17 | 4.03 | $187 | 81.1% | 73.9–86.7% | **-39%** | 143 | $19.85 | REJECT — $1.3k buried in held losers |
| 0xdce37c04416187e4ae4198a8d6825eff35ef2ec2 | 2026-04-24 14:18 | 2.78 | $367 | 94.4% | 74.2–99.0% | negative | 18 | $2.71 | REJECT — N too small + held losers |
| 0x35660d1103ef6f93c3aa6bb77ecec34d891f4155 | 2026-04-26 18:09 | 0.62 | $21 | 67.6% | 58.2–75.8% | -8.8% | 105 | $0.98 | REJECT |
| 0xa1c932919858d13a054dcf0cdd70363b1072062c | 2026-04-24 09:09 | 2.99 | $1 | 79.0% | 56.7–91.5% | -1.5% | 19 | $1.51 | REJECT — N too small |
| 0xb89c114969d2d66a27c8228903172410d3070852 | (audit run) | 0.49 | $605 | 45.5% | – | +22.8% | 33 | $3.36 | REJECT — bpc=20 hedge bot |
| 0xb128e3d6ba6860e105b885db53e03a43d2629916 | (audit run) | 2.68 | $179 | 66.7% | – | -62% | 15 | $2.25 | REJECT |
| 0x95787a43358070157e6d99b787bd7012d936650a | (audit run) | 0.84 | $40 | 57.0% | – | -0.6% | 142 | $0.93 | REJECT — 75% hedge ratio |
| 0xea44161fd846349561c218240142c9b31194cad8 | (audit run) | 5.86 | $52 | 25.0% | – | -12.5% | 4 | $21.06 | REJECT — N too small + losing |
| 0xe406c7670855aec86da2a1bf7fa98df62df04be5 | (audit run) | 6.6 | $88 | 44.6% | – | -5.3% | 56 | $4.16 | REJECT |
| 0x72d35fae135208502fa3aaac94b93f7816d2ddfe | (audit run) | 3.27 | $51 | 58.8% | – | -6.6% | 17 | $5.39 | REJECT |
| 0x454676567f88a47092081b3ca8796a0131c57354 | (audit run) | 2.0 | $181 | 0.0% | – | – | 0 | $18.42 | REJECT — no resolved |
| 0xc86ae8c2bcdceb7c4fdcd47b2f65c265f4fa56a4 | (audit run) | 0.02 | $435 | – | – | – | 0 | $1.05 | REJECT — too new + 21bpc hedge |
| 0x79d2ccfea6d36e8be642ef92851548110f8a4ac4 | (audit run) | 0.04 | $6 | – | – | – | 0 | $3.40 | REJECT — too new |
| 0x5de36dc904891721781980917fe6ef24d67b5b01 | (audit run) | 5.22 | $4 | – | – | – | 0 | $1.33 | REJECT — wallet drained |
| 0x1ece4ce989abf722b3a7ccb30935c47c4f02924e | (audit run) | 0.01 | $8 | – | – | – | 0 | $1.97 | REJECT — too new |

**Source data**: `D:/claude/polybot/research/_raw/_fresh_hunt/true_wr_audit.json`, `D:/claude/polybot/research/_raw/_fresh_hunt/truly_fresh_with_balance.json`, `D:/claude/polybot/research/_raw/_high_roi_candidates/audit_fresh_*` (per-wallet activity dumps).

---

## Top 3 candidates — full audit

### 1. 0xabaa421ad70c44c57214a8928bed124afecece33 — MARGINAL (shadow only)

#### Inputs verified
- First /activity event: **2026-04-27 03:56 UTC** (≈5h ago when audited) — `truly_fresh_with_balance.json`
- N_activity_events: 339, BUYs=241, SELLs=2, REDEEMs=96 — `audit_fresh_0xabaa42/activity.json`
- On-chain: USDC native + legacy ≈ $0, PM positions /value = **$32.38** — `truly_fresh_with_balance.json` line for this wallet
- Live positions check: 1 position with currentValue=$27.66 vs initialValue=$49.25 (44% drawdown on open position)
- Cashflow recompute: BUYs=$1361, REDEEMs=$1489, SELLs=$22 → realized **+$150 / +11.0% ROI**
- N_decisive=91 cids, W=82, L=7, push=2 → **TRUE WR=92.1%** (Wilson 95% CI 84.6–96.1%)

#### Statistical analysis
- Under H0 (no edge, fair coin): probability of 82W/7L by chance = `binom.cdf(7, 89, 0.5)` ≈ 4×10⁻¹⁵. Strong rejection of null.
- BUT: under H1 ("late-favorite skim" hypothesis, where buying YES at p=0.78 should win 78% of the time given an efficient book): expected wins ≈ 89×0.78 = 69, observed 82 → z ≈ +3.2. Still meaningfully outperforming the book.
- Variance of ROI per trade is HUGE for late-favorite scalp (median entry 0.79 → win = +$0.21/share, lose = −$0.79/share). Sample SD on 91 trades ≈ ±$1.20/trade. Implied ROI 95% CI: roughly **+3% to +20%** — wide.

#### Structural edge analysis
- Markets: **241/241 BUYs in crypto-updown 5m markets** (BTC: 86 + 43 + 17 = 146; ETH: 60 + 12 = 72; SOL: 6; XRP: 6; misc: 11)
- Outcome distribution: Up 118 / Down 117 / No 6 → **balanced 50/50, NOT directional bias** — model-driven by short-term price-action signal
- Entry price: median 0.79, avg 0.76; 32% at >=0.85 — buys near-resolution favorites
- Avg ticket $5.24, median $4.92 — replicable for our $148 bankroll (2-3% per trade)
- Frequency: 241 BUYs in 5.2h = 46/hr — high-frequency active scalper
- **Pattern matches GENGAR top1 / top4 family**: short-window crypto-updown direction reads. We may already be capturing this signal via existing leaders (gengar_top4 ROI +9.2% verified, gengar_top1 ROI -17%).

#### Risk vectors
1. **N=91 in 5h is statistical infancy.** True edge SD on N=91: a 92% WR with binomial variance allows 95% CI down to 84.6%. If true WR = 84.6% (CI lower bound), ROI drops from +11% to roughly +1%.
2. **Pending position is in drawdown** (-44% from cost). If it expires worthless → another -$22 to TRUE NET → ROI drops to +9.4%.
3. **Strategy correlation with existing LEADERS**: copying this wallet alongside gengar_top4 may double-count signals → over-concentration in BTC-updown. No incremental edge.
4. **Operational latency**: he enters at p≈0.79 in last seconds of 5m windows. Our copy bot needs sub-second latency to replicate; if we lag 5-10s the favorable price disappears → adverse fill at p=0.92, killing ROI.
5. **Fresh = no track record across regime changes**: this wallet has only seen the past 5h of crypto market. ROI=+11% in this one specific 5h window may be regime-dependent.

#### Verdict
**MARGINAL — shadow-only**

- Action: subscribe `proxyWallet` to firehose poll, log all signals for 7 days (until ~2026-05-04). At N >= 300 decisive trades, recompute TRUE NET ROI. Decision criteria for promotion:
  - TRUE NET ROI >= 8% on N >= 300 → add at $2 budget, $0.50 max trade
  - TRUE NET ROI 3–7% → keep shadow
  - TRUE NET ROI < 3% → reject
- **Do NOT copy this week.** Existing GENGAR top4 already captures this strategy class (and is one of our two confirmed +EV LEADERS); adding a second redundant scalper increases correlation risk without adding edge.

---

### 2. 0x4e1322e22e12f14d9a239f1909afe8042080b20b — REJECT (redundant + low ROI)

#### Inputs verified
- First /activity event: **2026-04-23 10:33 UTC** (3.93 days ago) — `truly_fresh_with_balance.json`
- N_activity_events: 2140, BUYs=1184 in 94.6h span (≈12.5/hr), SELLs=89, REDEEMs=857 — `audit_fresh_0x4e1322/activity.json`
- On-chain: USDC ≈ $0, PM positions = $2.49 (essentially drained — converts winnings to USDC frequently)
- Cashflow recompute: BUYs=$3623, REDEEMs=$3564, SELLs=$150 → **+$91 / +2.5% ROI**
- N_decisive=558, W=508, L=49, push=1 → TRUE WR 91.2% (Wilson 95% CI 88.6–93.3%)

#### Statistical analysis
- Under H0 (fair coin): probability of 508W/49L = effectively zero. Real signal.
- Under H1 (book efficiency at avg entry p=0.83): expected ~462 wins, observed 508 → z ≈ +3.6. Outperforms book by ~4%.
- ROI 95% CI from N=558 trades: **+1.2% to +3.8%** — narrow, robust, but tiny edge.

#### Structural edge analysis
- 1146/1184 BUYs in crypto-updown 5m (BTC dominant); 564 "other" (mostly mislabeled crypto-updown by my regex)
- Median entry **0.90** — extreme late-favorite scalping (buy YES at 0.90 to win $0.10/share)
- Outcome split Up 650 / Down 497 → slight Up bias (55%) — mild momentum-following behavior
- Frequency 12.5 BUYs/hour over 4 days — sustained, not bursty
- **This is the canonical 0.90+ late-favorite skim**: very high WR, very low ROI per trade, requires extreme execution speed.

#### Risk vectors
1. **2.5% ROI net of fees is below our slippage budget.** Polymarket gas + bid/ask spread for $3 trades ≈ 1-2% all-in. Net edge to copy ≈ 0.5-1.5% — likely zero after our latency penalty.
2. **Pattern overlap with gengar_top1**: gengar_top1 ROI verified -17.4% (DEACTIVATED at $0.01 budget). The strategy class itself (buy 0.85-0.95 favorites in last 30s) is currently UNDERPERFORMING in our copy environment.
3. Over $3.6k of capital churn in 4 days for $91 net — Sharpe is poor, not a good size-up candidate.

#### Verdict
**REJECT** — strategy class already deactivated in LEADERS via gengar_top1 audit. Adding this would replicate a known losing copy.

---

### 3. 0x6a95d162c25f68045b853f170c2618b13dce3be6 — REJECT (break-even, fresh today)

#### Inputs verified
- First /activity: **2026-04-27 03:45 UTC** (5.4h ago)
- N_activity: 1717, BUYs=1151, SELLs=216, REDEEMs=350 — `audit_fresh_0x6a95d1/activity.json`
- On-chain: USDC ≈ $0, PM positions $63.68
- Live positions: 5 active, $28.49 currentValue vs $66.25 initialValue (-57% drawdown on open)
- Cashflow: BUYs=$3261, REDEEMs=$2790, SELLs=$531, current_pos=$31 → **+$92 / +2.8% ROI**
- N_decisive=144, W=109, L=35 → TRUE WR 75.7% (Wilson 95% CI 68.1–82.0%)

#### Structural analysis
- 1036 crypto-updown 5m + 113 crypto-other (BTC, ETH, SOL); 5m=775, 15m=261
- Median entry 0.65, avg 0.64 — **mid-favorite zone** (not extreme like 0x4e1322)
- Avg ticket $2.77 — replicable
- Frequency 213 BUYs/hr over 5h — extremely high frequency, near-bot

#### Risk vectors
1. **TRUE ROI 2.8% with N=144** — Wilson CI on WR translates to ROI 95% CI roughly **-2% to +6%**. Lower bound is negative. Cannot reject zero-edge null at 95% confidence.
2. Open positions in -57% drawdown — current bias to losing entries.
3. Same pattern overlap as 0xabaa42 / GENGAR top4. Marginal incremental edge.

#### Verdict
**REJECT** — too noisy, too fresh, redundant.

---

## What about the other "100% WR" wallets?

`0xe9a8c9b9` had W=109/L=0 (clean 100% WR with no SELL events to hide losses) over N=109 in 24 hours. Wilson CI on WR was 96.6–100%. **However**: TRUE NET ROI = -1.1% because of $84 cost-basis stuck in held-to-zero positions (5m markets that resolved AGAINST his side; he never sold the losing ticket — it just went to zero on resolution and was never REDEEMed).

This is the **single most important lesson** from this hunt: a 100% WR claim from `audit_wallet.py` summary is **trivially achievable by holding losers to zero** — those cids stay marked as "pending" forever and never enter the WR denominator. Always cross-check with currentValue of open positions.

Patched logic for `audit_wallet.py` is recommended: change the "resolved" criterion from `redeemed > 0 OR last_ts older than 7d` to `redeemed > 0 OR got_sell > 0 OR currentValue == 0 (from /positions)`. Or just always use the cashflow-only metric.

---

## Honest verdict / recommendation

**Do not add any fresh wallet to LEADERS this week.** The fresh-wallet ecosystem this week consists of:

1. **5m-crypto-updown scalpers** (0xabaa42, 0x4e1322, 0x6a95d1) — strategy class already represented in LEADERS via gengar_top1/3/4. Best fresh candidate (0xabaa42) shows +11% ROI on 5h sample which collapses to ROI 95% CI [+3%, +20%] under standard binomial — wide and almost certainly will regress.

2. **Hold-loser-to-zero "100% WR" wallets** (0xe9a8c9, 0xdce37c, 0x9152cc, etc.) — pseudo-pattern. Real ROI ranges from -1% to -39%. These are NOT skilled traders; they're traders whose audit summary inflates WR because they never explicitly close losing positions. Any copy strategy applied to these would lose money commensurately with the held-loss cost basis.

3. **Hedge bots / market-makers** (0x95787a43, 0xb89c11) — high bpc / hedge ratio means they hold both sides simultaneously. Not copyable.

**Action items**:
1. Subscribe `0xabaa421ad70c44c57214a8928bed124afecece33` to the firehose shadow-watch via Telegram alerts (no copy fills). Document signal volume, fill price slippage if we DID copy, and TRUE ROI at N=300.
2. **Patch `audit_wallet.py`**: add a `currentValue` query and adjust the resolved-cid classifier per the methodology correction above. Re-audit existing LEADERS (especially gengar_top1, gengar_top4) to confirm published true ROIs are not similarly inflated.
3. **Wait 2–4 weeks** before next fresh-wallet hunt. The current week's fresh cohort is dominated by short-window scalpers all chasing the same crypto-5m signal that gengar_top1/4 already exploit. Without fundamentally new strategy patterns appearing, the marginal edge from adding a 5th similar scalper is near zero (and the correlated drawdown risk is real).

---

## Files generated

- `D:/claude/polybot/research/_raw/_fresh_hunt/discover.py` — initial firehose discovery
- `D:/claude/polybot/research/_raw/_fresh_hunt/discover_v2.py` — paginated activity-age verification
- `D:/claude/polybot/research/_raw/_fresh_hunt/filter_truly_fresh.py` — on-chain balance filter
- `D:/claude/polybot/research/_raw/_fresh_hunt/full_audit.py` — orchestrator (USDC + audit_wallet runs)
- `D:/claude/polybot/research/_raw/_fresh_hunt/inspect_top.py` — structural analysis (categories, prices, time)
- `D:/claude/polybot/research/_raw/_fresh_hunt/true_wr.py` — corrected TRUE WR/ROI per cashflow
- `D:/claude/polybot/research/_raw/_fresh_hunt/trades_raw.json` — 2000-trade firehose snapshot
- `D:/claude/polybot/research/_raw/_fresh_hunt/truly_fresh_with_balance.json` — 21 truly-fresh wallets w/ balances
- `D:/claude/polybot/research/_raw/_fresh_hunt/true_wr_audit.json` — corrected per-wallet WR/ROI
- `D:/claude/polybot/research/_raw/_high_roi_candidates/audit_fresh_*/` — per-wallet raw activity dumps (19 wallets)
