# High-ROI Directional (Non-Crypto) Candidate Audit

**Date:** 2026-04-24
**Author:** polybot research agent (eager-hellman-18faa9 session)
**Goal:** Find ONE non-crypto-updown wallet with TRUE ROI > 60%, N >= 50 directional resolved trades, replicable size (avg <$25), recent activity, low concentration.
**Bankroll:** $148 USDC. Existing leaders cover crypto-updown.

---

## TL;DR — NO WALLET MEETS THE STRICT >60% CRITERION

After auditing 13 candidates discovered via two methods (active-traders firehose + non-crypto market-by-market trade scraping), **zero wallets pass all 8 strict criteria simultaneously**. Most "high-ROI" headline numbers collapse under proper cross-referencing because either:

1. The 3000-event /activity window misses older BUYs that fed today's REDEEMs (phantom income inflates ROI)
2. The wallet hedges YES+NO on the same cid (Lucky pattern), inflating WR while leaving net negative
3. Sample size is below 50 directional resolved trades
4. Avg ticket exceeds our $25 replicability cap

**Honest recommendation: do NOT add a non-crypto leader at this time.** The bankroll is small and our crypto-updown coverage (late_grammar, gengar_top3/4/5, rank97) is already validated. Adding noise would dilute edge.

If the user MUST add something, the closest near-pass candidate is **fakequant** (`0x1643038efde95846b92b008e2efedca553296ec8`) with **+35.7% TRUE ROI on the directional subset (N=205)** — see "Best near-pass" below. Recommended threshold to lower if proceeding: **30-40%**.

---

## Discovery methodology

### Why leaderboard endpoints are useless for this
- `lb-api.polymarket.com/profit?window=*&category=*` ignores both `window` and `category` parameters. All 20 combinations tested return the **same all-time PnL whale list** (Theo4 $22M, Fredi9999 $16M, etc.). KB note already documented this.
- These whales use $100-$10,000 ticket sizes — completely unreplicable in our $148 bankroll.

### Two discovery paths used

**Path A — Active-traders firehose (12 polls × ~10 min):**
- 965 unique recent trades, 545 distinct wallets
- Filter: avg ticket <=$30, >=2 non-crypto-updown buys, exclude existing 17 leaders
- Yielded 39 initial candidates

**Path B — Per-market trade scraping for high-volume non-crypto markets:**
- Scraped trades on top 30 non-crypto markets by 24h volume (FOMC, politics, sports, geopolitics)
- Yielded 75 specialist candidates with bpc<=4 (avoids obvious Lucky-style hedge bots)

Both paths fed into deep audits. 13 wallets received full /activity (3000-event paginated dump) cross-reference.

---

## Top 5 candidates evaluated (table)

| Rank | Wallet | Address (short) | Headline ROI | **TRUE ROI (clean)** | N (clean) | Avg $ | bpc | Hedge cids | Cat | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **fakequant** | `0x164303...96ec8` | +27.84% | **-13.1% all / +35.7% directional** | 406 / 205 | $5.69 | 1.97 | 49% | sports+other (50/50) | **Near-pass — only directional subset positive** |
| 2 | The-Defect | `0xac6a1c...22ed3` | +49.34% | +49.34% | **N=28** | $12.48 | 4.0 | n/a | politics+FOMC | Skip — N too small |
| 3 | Elias.Thornwell | `0xa66790...aceb3` | +621% (phantom) | **-36.9%** clean | 132 | $9.37 | 2.5 | 12% | politics | Skip — net loser when matched |
| 4 | AJSV | `0xad5353...eef24` | +2172% (phantom) | not computable* | n/a | $38.40 | 2.6 | n/a | FOMC+politics | Skip — phantom redeems > buy window |
| 5 | 0x39aaed18 | `0x39aaed...583c` | +16.86% | +16.86% | 296 | $48.75 | 3.8 | n/a | FOMC | Skip — ticket too big |

*AJSV: spent_resolved=$719 with $16,332 redeemed = BUYs are weeks old; need >3000-event window to verify.

### Plus 8 more audited (failed early)

| Wallet | True ROI clean | Why skip |
|---|---|---|
| Ooookey | -95.5% (N=2) / phantom $8.7K | Weather bot, 100% LOSING in window |
| BillBenter2026 | n/a | 30 BUYs/cid Lucky pattern, $20 avg, 60% hedge cids |
| swisstony | +54% (closed-pos cherry) | $17M whale, $105 avg ticket — unreplicable |
| Lavincey | n/a | All 36 redeems out of window |
| dsknadkasnkfjs | unreliable | 33 BUYs/cid hedge bot, all 88 cids hedged |
| BookWarrior | -73.9% (N=26) | Pure sports loser |
| vinsf | -0.9% / +48.8% directional (N=10) | Hedge trader, directional N too small |
| cortexfunding4 | n/a | All 0 in-window redeems |

---

## Best near-pass: fakequant (`0x1643038efde95846b92b008e2efedca553296ec8`)

### Strengths
- **N=406** clean buy↔resolution matches across 1,167 unique cids (huge sample)
- **N=205 directional** subset (single oi side) shows **+35.7% ROI / 96.1% WR**
- Avg ticket **$5.69** (median $4.36, p90 $12.46) — perfectly replicable
- Top-1 cid contribution **1.48%** — outstanding diversification
- Active <1 min before audit (live)
- 246 SELLs (mid-market exits) — sophisticated; NOT pure buy-and-hold like crypto bots
- 2304 BUYs in 3000-event window (~5 days coverage) — high frequency
- On-chain: $722 USDC + $7,894 PM value = **$8,616 wealth** (real skin in the game)
- Nonce=1 (clean proxy Safe)

### Weaknesses
- **49% of resolved cids are HEDGED** (oi=[0,1] both YES and NO). When all hedge cids included, true ROI is **-13.1%**. Only the directional half (oi=[0] OR [1]) is profitable.
- We cannot reliably distinguish a directional fakequant signal from a hedge leg in real-time without seeing both legs (which only occurs after the second leg is placed).
- Categories: 42% sports + 50% "other" (mostly sports spreads/totals/halftime markets) + 5% weather. No obvious moat.
- 27.84% headline ROI from per-cid net PnL is artificially inflated by ~$693 phantom redeems.

### Why directional-only filter is hard to apply live
Our copy bot sees BUYs in real-time. We cannot know in advance whether a BUY is the "first leg" of a future hedge or a directional bet. By the time the second leg lands (often <30s later), we'd already be in. A sophisticated filter would require:
- Wait 60s after each BUY to see if hedge leg appears, then skip cid
- Or only copy BUYs with `outcomeIndex` we haven't seen on this cid yet (hard with our current copy infra)

This is doable but requires copy_trader.py changes. Without it, we'd be copying both legs and getting -13% ROI (worse than simply paper-trading).

---

## Recommended action: **DO NOT ADD** a non-crypto leader

### Rationale
1. No candidate clears 60% true ROI threshold
2. Best candidate (fakequant +35.7% directional) requires hedge-leg filtering we don't have
3. Bankroll $148 already split across 5 crypto-updown leaders — diluting further hurts signal-to-noise
4. Crypto-updown is our only validated edge; expansion to politics/sports/weather requires its own validation cycle (per KB framework: 30-day shadow watch first)

### If user insists on adding (lower threshold to 30-40%)
The least-bad option is `fakequant` with these caveats:
- Budget: **$2-3** (paper-tier — we want metrics, not capital exposure)
- Daily KS: **$1.00** (33% of budget)
- Directional filter: **MUST add hedge-leg detection** to copy_trader before this leader goes live. Skip cid if same wallet already bought opposite outcomeIndex within 90 seconds.
- max_trade_usdc: $5
- price_range_override: (0.20, 0.80) — fakequant trades wide
- allowed_types_override: probably need a new "sports" / "other" type tag in copy_trader

### If user wants to expand discovery
Try these next:
- **Pull /activity beyond 3000 events** by saving incrementally over multiple days
- **Inspect tournament-specific cohorts** (e.g., NBA playoffs prop traders) via per-event leaderboards (gamma /events/{slug})
- **Check Polymarket "rewards" leaderboard** — but most are LP/maker rewards, not directional skill
- **Scrape on-chain settlement events** for resolved markets, joining buyer wallets to redemption events directly via Polygonscan (requires paid API key)

---

## Caveats

### 3000-event activity window is the bottleneck
For high-volume traders (>1000 BUYs/day), the 3000-event window covers <3 days. Their _resolved_ cids reference BUYs that are 7-30 days old, so we see only the REDEEM (income) without the BUY (expense). This artificially inflates ROI. The opposite is true for SELL/loss tickets: they show as "spent in window" without matching old-loss closure. Net: 3000-event audits **systematically over-state** ROI for active traders and **under-state** for slower wallets.

The way to fix this is to incrementally append /activity dumps over multiple days, building a lifetime database. That's a 30+ day project, not a 30-min one.

### Hedge pattern dominates
Of the 13 wallets audited, **9 show hedge patterns** (oi=[0,1] on most cids). This is structural for sports/politics markets: liquid lines with binary YES/NO, easy to arb the spread. Lucky-pattern is the dominant strategy among non-crypto active traders — it's NOT a copyable directional signal. KB lesson re-confirmed.

### Insider risk for politics/FOMC
The few wallets with believable directional FOMC edges (39aaed18, AJSV, valeglez) have wallet sizes $20K-$360K and ticket sizes $30-$80. Small retail copies of insider Fed-decision trades face same edge-decay risk as JoeTheMeteorologist (oracle manipulation, regulatory risk).

### Oracle/regime risk
Politics markets (esp. FOMC, election outcomes) have headline-resolution risk. A single unexpected Fed surprise could blow up months of accumulated edge. JTM's weather sub-book had +643% ROI but Joe is currently SHADOW-watch only because of the Paris CDG hair-dryer manipulation incident.

### Sample window bias
The 7-min trades firehose poll mostly captures **currently active** wallets in **currently liquid** markets. It under-samples specialists who trade illiquid niche markets and disappear between sessions. A weather/CPI specialist who traded 40 markets last month but is quiet today won't show in our discovery.

---

## Raw data location

- `D:/claude/polybot/research/_raw/_high_roi_candidates/all_trades_raw.json` — 965 trades from firehose
- `D:/claude/polybot/research/_raw/_high_roi_candidates/lb_*.json` — 20 leaderboard snapshots (all identical whale list)
- `D:/claude/polybot/research/_raw/_high_roi_candidates/specialists_initial.json` — 39 candidates from path A
- `D:/claude/polybot/research/_raw/_high_roi_candidates/specialists_v2.json` — 75 candidates from path B
- `D:/claude/polybot/research/_raw/_high_roi_candidates/audit_<alias>/activity.json` + `summary.json` + `by_cid.json` — per-wallet deep audits (13 wallets)
- `D:/claude/polybot/research/_raw/_high_roi_candidates/audit_wallet.py` — reusable audit script
- `D:/claude/polybot/research/_raw/_high_roi_candidates/find_specialists.py` + `find_weather_politics.py` — discovery scripts

## Update to KB recommended

Add to `WALLET_ANALYSIS_KNOWLEDGE_BASE.md`:

> **2026-04-24: non-crypto-updown leader search returned NO new leader.** 13 candidates audited (fakequant, elias, ajsv, thedefect, ooookey, billbenter, swisstony, lavincey, dsknadkasnkfjs, vinsf, cortexfunding4, bookwarrior, 39aaed18, valeglez). Best directional candidate is fakequant (+35.7% on N=205 directional, but 49% of cids are hedged — needs leg-filter logic before live copying). Pure crypto-updown remains our only validated edge; defer non-crypto expansion until either (a) we build hedge-leg-filtering or (b) we accept 30-40% ROI threshold and shadow-watch a candidate for 30 days.

