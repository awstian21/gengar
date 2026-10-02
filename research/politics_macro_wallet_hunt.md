# Politics + Macro/Economics Wallet Hunt — STRICT AUDIT

**Date:** 2026-04-27
**Author:** polybot research agent (eager-hellman-18faa9 session)
**Bankroll:** $148 USDC. Existing leaders cover crypto-updown only.
**Goal:** Add 1-3 NON-crypto-updown leaders specializing in **POLITICS** and/or **MACRO/ECONOMICS**.
**Threshold (lowered from 60%):** TRUE ROI directional > 30% on N >= 30 directional resolved trades, avg ticket <= $25, no hedge bot, recent activity, on-chain skin >= $500.

---

## TL;DR — HONEST VERDICT

> **NO wallet meets the >30% TRUE ROI directional threshold for politics or macro/economics at our size tier.**

After auditing **23 NEW candidates** (16 from broad politics+macro discovery + 5 macro-specialist + 1 macro outlier + 1 high-N politics) — none passed. The pattern from prior `sector_specialists_v3.md` and `high_roi_directional_candidate.md` reports holds:

1. **Macro/economics** — markets are scarce (only 21 closed macro markets in 10K market dump). Specialists mostly hold open positions; resolved samples too small or net negative. `pm_macro_4` (0xcd5de41) had N=451 resolved but ROI **-6.0%**.
2. **Politics** — the few wallets with high N show either catastrophic losses (`pm_pol_1` -98.2%, `pm_pol_3` -96.7%) or flat ROI (`pm_pol_5` +6.3%). No directional edge.
3. **Geopolitics (Iran/Israel)** — most wallets are scalpers/MMs (e.g. `pm_geo_8` exits via SELL within minutes-hours, not via REDEEM) or hedged.

**Recommendation: do NOT add a politics or macro/economics leader.** Stick with the validated crypto-updown stack. The closest near-pass (`pm_macro_1` headline 51%) collapses to **macro -25.6% / politics +4.3%** when split by clean category.

If user MUST add something, the least-bad option is **pm_pol_5** (`0x4f1bad13ef34a4dfbbf167a29c7ce2723677bc10`) as a **paper-only shadow** with $1 budget — N=526 resolved is large, all categories barely positive, but **fails on-chain skin ($98 vs $500 required)** and ROI (+3-25% across categories) is below threshold.

---

## Discovery methodology

### Phase 1 — broad politics + macro + geopolitics scan
- Pulled 7,500 closed markets via `gamma-api/markets?closed=true&order=endDate&ascending=false`
- Filter: vol >= $5K, slug matches POLITICS_KEYWORDS / MACRO_KEYWORDS / GEOPOLITICS_KEYWORDS
- Yielded **710 target markets** (heavily weighted toward Iran/Israel due to recent geopolitical news)
- Sampled trades on top **200 by volume** via `data-api/data/trades?market=<cid>`
- Aggregated per-wallet, excluded **75 already-audited wallets** (16 LEADERS + 60 v3-audited wallets + the late_grammar leader)
- **937 candidates** met preliminary filter (n>=5 buys, n_markets>=3, avg<=$25)

### Phase 2 — macro-only focused scan
- Filtered the 10,000-market dump for strict MACRO_KEYWORDS only (FOMC, CPI, Fed, jobs, GDP, inflation, treasury, etc.)
- **21 macro-only markets** found (very thin space)
- Pulled trades from top 60 → **109 NEW macro-specialist candidates**

### Phase 3 — deep audit
- **16 candidates from broad scan + 6 macro-specialists + 1 high-N outlier = 23 deep audits**
- Each: full `/activity` 3000-event paginated dump, BUY↔REDEEM↔SELL cross-reference per cid
- Re-categorized each cid by slug to compute per-category ROI (politics-only, macro-only, geopolitics-only, other)
- Phantom-redeem check (REDEEMs with no matching BUY in window)
- On-chain check: USDC balance + PM /value + Polygon nonce

Scripts: `D:/claude/polybot/research/_raw/_politics_macro_hunt/{discover.py, batch_audit.py, deep_check.py, macro_focused.py, macro_audit.py}`. Audit summaries: `audit_summaries.json` + per-wallet `audit_pm_*/`.

---

## Summary table — All 23 audited candidates

| Wallet (alias) | Address | n_buys | N_resolved | Spent | PnL | TRUE ROI directional | Avg $ | Hedge ratio | top1% | Recent (d) | On-chain $ | VERDICT |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **pm_macro_1** | 0xd6c2222a... | 1443 | 205 | $2,547 | +$1,299 | **+51.0% headline / macro-only -25.6%** | $12.83 | 12.2% | 6.5% | 0.0d | $10,709 | **REJECT — headline driven by phantom redeems ($1,162); macro split is -25.6%, politics +4.3%** |
| **pm_geo_8** | 0xca8f0374... | 374 | 150 | $426 | +$380 | **+89.1% headline** | $1.61 | 0.0% | 4.0% | 5.1d | $952 | **REJECT — market-maker pattern (1bps spreads, 5x more SELL than BUY); not copy-tradeable directional signal** |
| pm_geo_1 | 0x10b28927... | 1690 | 1196 | $76,704 | +$12,251 | +16.0% | $47.74 | 0.2% | 2.5% | 0.0d | $3,664 | REJECT — ticket size $47.74 fails replicability |
| pm_pol_5 | 0x4f1bad13... | 1252 | 526 | $4,303 | +$273 | +6.3% / pol +3.0%, macro +25.6% (N=11) | $3.75 | 28.9% | 4.6% | 0.7d | **$98** | REJECT — on-chain skin <$500; ROI below threshold |
| pm_geo_5 | 0xed457c7e... | 1838 | 152 | $6,538 | +$961 | +14.7% headline / geo -3.5%, pol -0.0%, macro -43% | $5.33 | 32.9% | 21.4% | 0.1d | $1,522 | REJECT — Iran-trade book is net negative; headline is phantom-driven |
| pm_pol_1 | 0x090af6fd... | 2104 | 73 | $2,130 | -$2,091 | **-98.2%** | $24.71 | 0.0% | 21.3% | 2.6d | n/a | REJECT — catastrophic loser |
| pm_pol_2 | 0xe000e1dd... | 1859 | 24 | $3,781 | +$1,283 | +33.9% | $7.70 | **70.8%** | 22.1% | 2.7d | n/a | REJECT — N<30, hedge ratio 70.8% (Lucky-pattern) |
| pm_pol_3 | 0x55173bc7... | 2559 | 55 | $9,839 | -$9,514 | **-96.7%** | $29.69 | 0.0% | 17.0% | 1.4d | n/a | REJECT — catastrophic loser |
| pm_pol_4 | 0x7ab6ac0f... | 1467 | 0 | $0 | $0 | n/a | $3.19 | 100% | 0.0% | 0.0d | n/a | REJECT — 0 resolved, all-pending bot |
| pm_geo_2 | 0x27abdfc9... | 1776 | 15 | $2 | +$37 | +1712% (PHANTOM) | $20.91 | 0.0% | 81.3% | 0.0d | n/a | REJECT — phantom redeems on $2 spent |
| pm_geo_3 | 0x428208cf... | 1560 | 42 | $1,272 | -$277 | -21.8% | $1.95 | 54.8% | 42.5% | 0.1d | n/a | REJECT — net loss + hedge bot |
| pm_geo_4 | 0xd904216f... | 1601 | 108 | $2,214 | +$38 | +1.7% | $2.05 | 41.7% | 10.7% | 0.1d | n/a | REJECT — flat + hedge ratio 41.7% |
| pm_geo_6 | 0xee6712ea... | 2120 | 0 | $0 | $0 | n/a | $1.01 | 0% | 0.0% | 0.0d | n/a | REJECT — 0 resolved (all open) |
| pm_geo_7 | 0x238fe1b4... | 1532 | 7 | $0 | +$9 | n/a phantom | $1.15 | 128% | 32.6% | 0.0d | n/a | REJECT — N<30, phantom |
| pm_geo_9 | 0x4ffe49ba... | 1518 | 4 | $1 | +$29 | +5365% (PHANTOM, N=4) | $4.69 | 175% | 87.2% | 0.0d | n/a | REJECT — phantom |
| pm_geo_10 | 0x268d5cdc... | 152 | 109 | $1,188 | -$688 | **-57.9%** | $7.96 | 0.9% | 11.7% | 4.6d | n/a | REJECT — catastrophic loser |
| pm_macro_2 | 0x645a9173... | 2958 | 0 | $0 | $0 | n/a | $1.03 | 0% | 0.0% | 0.1d | n/a | REJECT — 0 resolved (all open positions) |
| pm_macro_3 | 0x6c2a50ee... | 1086 | 138 | $4,982 | +$63 | +1.3% | $7.33 | 16.7% | n/a | 0.6d | n/a | REJECT — flat |
| pm_macro_4 | 0xcd5de413... | 550 | 451 | $3,818 | -$230 | **-6.0%** | $7.26 | 0.9% | n/a | 3.7d | n/a | REJECT — net loser, large N confirms it |
| pm_macro_5 | 0x9f873c0b... | 83 | 18 | $1,195 | -$554 | **-46.4%** | $22.10 | 0% | n/a | 0.6d | n/a | REJECT — catastrophic |
| pm_macro_6 | 0x75c05a7a... | 390 | 242 | $4,372 | -$17 | -0.4% | $12.13 | 6.2% | n/a | 0.1d | n/a | REJECT — flat |
| pm_macro_7 | 0x68146921... | 1538 | 44 | $35,604 | +$29,020 | +81.5% headline / **politics-only -46.7%** | $48.31 | 0% | 15.9% | 0.0d | $69,910 | REJECT — sports specialist (87% sports BUYs); politics subset is -46.7%; ticket too big |

---

## Top 3 detailed audits

### #1 — pm_macro_1 (0xd6c2222ae00d99e97acd234f49ef164ab23ba53d) — REJECT

**Headline numbers (deceptive)**: 51.0% ROI on N=205 resolved cids, $12.83 avg ticket, 12.2% hedge ratio, active 0d.

**Inputs verified**:
- Fetched 3000 events via `data-api.polymarket.com/activity?user=...&limit=500&offset=N` (paginated to 6 pages)
- 1443 BUYs, 1411 SELLs, 173 REDEEMs over ~7d window
- 725 buys in last 7d (very active, 100+ buys/day)
- on-chain: PM value $10,701, USDC $0, nonce=0 (clean Safe)

**Phantom-redeem audit (this is the killer)**:
- 70 cids have REDEEM with no matching BUY in 3000-event window
- **Phantom redeem total: $1,162**
- Clean cids (BUY + REDEEM both in window): only **$1,318 redeemed on $1,488 spent** = -11.4% true REDEEM ROI
- Headline +51% comes from $1,162 of REDEEMs whose BUY was outside the window

**Per-category clean breakdown** (cids with non-zero spend, resolved):
| Category | N cids | Spent | PnL | ROI | WR |
|---|---:|---:|---:|---:|---:|
| geopolitics (Iran) | 61 | $5,574 | +$604 | +10.8% | 55.7% |
| **macro** | 12 | $1,885 | -$482 | **-25.6%** | 41.7% |
| politics | 47 | $5,667 | +$247 | +4.3% | 44.7% |
| other | 92 | $4,100 | -$952 | -23.2% | 46.7% |

**Formula applied**: `TRUE ROI = (sum REDEEM_value + sum SELL_value - sum BUY_cost) / sum BUY_cost` per category, only over cids with both BUY and resolution in window.

**Risk vectors**:
- Phantom-redeem inflation accounts for entire headline ROI
- Macro subset (the requested specialty) is **net loser** (-25.6%)
- Politics subset is flat (+4.3%, N=47)
- Heavy SELL activity (1411 SELLs vs 1443 BUYs) suggests scalp-out-before-resolution pattern, not directional signal

**VERDICT: REJECT.** Wallet is a generalist scalper with NO macro edge. Macro and politics splits both fail >30% threshold.

**ACTION REQUIRED: NONE. Do not copy.**

---

### #2 — pm_geo_8 (0xca8f0374e3fc79b485499cc0b038d4f7e783d963) — REJECT (market maker)

**Headline numbers (deceptive)**: 89.1% ROI, 85.1% WR on N=150 resolved, $1.61 avg ticket, 0% hedge, top-1 cid only 4%.

**Inputs verified**:
- 3000 events, 374 BUYs, **2026 SELLs** (5.4x more sells than buys — red flag)
- 582 REDEEMs but **all are PHANTOM** ($0 matched against $9 in-window spend)
- Per-category clean breakdown all positive (politics +91%, macro +125%, geo +49%, other +63%)

**Per-trade microstructure inspection** (sample cids):
```
will-katie-porter-...:  BUY 0.097 size 200, then SELL 0.098 size 200    (~1bp spread)
will-bitcoin-reach-85k:  BUY 0.066 size 100, then SELL 0.080 size 100   (~14bp spread)
will-anthropic-best-ai:  SELL 0.070 size 100 (provided liquidity), then BUY 0.060 size 117 (refilled inventory), SELL 0.070 again
```
- BUY-to-SELL median delta: 638 minutes (10.6 hours), but **96 of 143 cids show same-day exit**
- Sells outnumber buys; pattern is "buy at bid, sell at ask" with inventory churn
- Top trades by spend are **NBA / NHL games** (sports) at $46-78 — sells exactly equal buys in dollar terms (pure round-trip)

**This is a MARKET MAKER, not a directional bettor.** The 89% "ROI" comes from spread capture across ~83 cids with nontrivial spend, **all SELL exits** ($0 redeemed). By the time we copy a BUY, the wallet has already sold (or is filling our buy with their sell-side inventory).

**Risk vectors**:
- Copy-trading an MM is structurally negative-EV: we eat the wrong side of their spread
- Real categories of activity span sports/crypto/politics/tech — not a politics specialist
- on-chain skin only $952 (low capital floor; can rotate to other strategies anytime)

**VERDICT: REJECT.** Wallet is a low-spread market maker, not copy-tradeable. Exits via SELL not REDEEM.

**ACTION REQUIRED: NONE. Do not copy. Add to "MM/scalper — DO NOT COPY" list in KB.**

---

### #3 — pm_pol_5 (0x4f1bad13ef34a4dfbbf167a29c7ce2723677bc10) — REJECT (closest borderline pass)

**Numbers**: 6.3% ROI on N=526 resolved (largest clean sample), $3.75 avg ticket, 28.9% hedge ratio, top-1 cid 4.6%, active 0.7d.

**Inputs verified**:
- 3000 events: 1252 BUYs, 1449 SELLs, 281 REDEEMs
- Phantom redeems: 21 cids = $55 (small, mostly clean)
- Clean redeemed: $1,089 on $2,158 spent
- on-chain: PM $98, USDC $0, nonce=0

**Per-category clean breakdown**:
| Category | N cids | Spent | PnL | ROI | WR |
|---|---:|---:|---:|---:|---:|
| **macro** | 11 | $54 | +$14 | +25.6% | 60% |
| politics | 87 | $741 | +$22 | +3.0% | 53.5% |
| geopolitics | 138 | $1,697 | +$80 | +4.7% | 63.2% |
| other | 238 | $1,959 | +$203 | +10.3% | 61.8% |

All categories positive (rare!) but **none exceed 30% threshold** at N >= 30. Macro has 25.6% but only 11 cids (below N>=30 minimum).

**Risk vectors**:
- on-chain skin **$98** — fails $500 floor (likely a rotating cycler)
- 28.9% hedge ratio means ~1 in 4 cids has both YES and NO bought
- Trades across many categories (politics, geo, sports, other) — not a focused specialist
- Top wins are dispersed; no recurring market type

**VERDICT: REJECT.** Closest to a "decent flat trader" in the audit set, but ROI and on-chain skin both fail criteria. Macro subset N=11 too small to validate the +25.6% datapoint.

**ACTION REQUIRED: NONE.** If user wants to shadow-watch one, this is the technically least-bad option but **paper-only with $1 budget** — full criteria are not met.

---

## Honest verdict

> **NO wallet meets the lowered (>30% TRUE ROI directional) threshold for politics or macro/economics at our $148 bankroll size tier, after auditing 23 fresh candidates across 3 discovery strategies.**

This is the **third independent agent attempt** to find non-crypto directional leaders (prior attempts: `high_roi_directional_candidate.md` 13 wallets, `sector_specialists_v3.md` 34 wallets). The cumulative evidence (now ~80 wallets audited across 3 sessions) confirms:

1. **Macro/economics markets are too few and too sparse** — 21 closed macro-only markets across 10K dump. Most "macro specialists" trade them once-per-event with low N.
2. **Politics is dominated by losers and scalpers** — high-N politics wallets are systematically negative (e.g. `pm_pol_1` -98%, `pm_pol_3` -97%, `pm_macro_4` -6% on N=451)
3. **Recent geopolitics (Iran/Israel) attracts hedgers and MMs** — most of our discovery sample was geopolitics; these wallets are either hedge-heavy or scalp-out via SELL
4. **Phantom-redeem inflation is universal** — every "high ROI" wallet I found collapsed under matched-window cross-reference
5. **The "30%+ politics specialist" we're hunting does not exist in publicly observable data at our size tier**

### Why this matters for budget

Adding a noise leader at $148 bankroll:
- Diverts capital from late_grammar (validated +41.6% at N=487)
- Adds compute / API quota cost
- Increases overall drawdown exposure during politics/macro events (FOMC, election surprises)

**Recommendation**: keep the bankroll concentrated on the validated crypto-updown stack. Revisit politics/macro hunt after one of:
- Multi-week firehose archive (escapes 3000-event window bias)
- Polygonscan paid API for full historical settlement events
- Lowering acceptance to 15-20% ROI on N=200+ AND running 30-day shadow watch first

---

## Recommended ticket caps for "if you must add something"

If user overrides this recommendation against my advice, the **least-bad single addition** would be:

### pm_pol_5 (0x4f1bad13ef34a4dfbbf167a29c7ce2723677bc10) — PAPER ONLY

```python
{
    "name":        "pm_pol_5_paper",
    "wallet":      "0x4f1bad13ef34a4dfbbf167a29c7ce2723677bc10",
    "only_asset":  None,
    "max_age_s":   180,
    "max_slippage": 0.20,
    "budget_override": 0.50,           # PAPER tier — we want signal not capital
    "max_trade_usdc": 0.50,            # mirror budget for single-shot caps
    "allowed_types_override":  {"other"},  # politics/geopolitics
    "allow_event_overlap":     True,
    "strategy_tag":            "SHADOW_WATCH",
    "max_concurrent_override": 1,
    "price_range_override":    (0.10, 0.85),
    "daily_loss_limit":        0.30,   # 60% of $0.50 — trips fast
    "poll_s_override":         2.0,
    # Filters required:
    # - SKIP if wallet's same-cid SELL within last 60s (avoid following exits)
    # - SKIP cid if wallet bought BOTH oi=0 and oi=1 within last 5min (hedge leg)
    # - SKIP if slug contains crypto/sports keywords (focus politics/macro/geo only)
    "category_filter":         ["politics","fed","cpi","fomc","powell","election","trump","iran","israel","ukraine","gdp","inflation"],
    "shadow_until_n_resolved": 30,     # promote to live $1.50 only after 30 resolved with >0% ROI
}
```

**Constraints / requirements before going live**:
1. **MUST add hedge-leg filter** to copy_trader.py — skip cid if same wallet bought opposite outcomeIndex within 5min
2. **MUST add SELL-following filter** — skip BUY signal if same wallet has SELL on same cid within last 60s (avoids MM exits)
3. **MUST add `category_filter` field** — copy_trader currently doesn't support per-leader slug filtering
4. **MUST add `shadow_until_n_resolved` field** — promote to live only after milestone met
5. **MUST add daily kill-switch dashboard alert** at $0.30 daily loss

**Estimated outcome at $0.50 budget** (3-month shadow):
- Expected PnL range: -$0.50 to +$0.40 (essentially break-even with high variance)
- Information value: confirms whether the +25.6% macro subset (N=11) holds at N=30+
- Risk: $0.50 capital + ~5 hours of dashboard attention per week

**Alternative: do nothing.** This is what I recommend.

---

## Formulas applied (reference)

```
TRUE ROI = (sum REDEEM_value + sum SELL_value - sum BUY_cost) / sum BUY_cost
  - Only over cids where both BUY (in 3000-event window) and resolution exist
  - Phantom-redeem cids (REDEEM with no in-window BUY) are EXCLUDED from numerator AND denominator

Hedge ratio = count(cids where wallet bought both oi=0 AND oi=1) / count(unique cids resolved)

Avg ticket = mean(price * size) over all directional BUYs

Per-category breakdown:
  - Re-categorize each cid's slug via keyword matching (POLITICS/MACRO/GEO/OTHER)
  - Sum spent + redeemed + sell per category
  - ROI per category = (red + sell - spent) / spent
```

---

## Raw data location

- `D:/claude/polybot/research/_raw/_politics_macro_hunt/discover.py` — broad scan (937 candidates)
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/macro_focused.py` — macro-only scan (109 candidates)
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/batch_audit.py` + `macro_audit.py` — runners
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/deep_check.py` — phantom + on-chain verifier
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/audit_pm_*` — 23 per-wallet dirs (each with `activity.json`, `summary.json`, `by_cid.json`)
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/audit_summaries.json` — combined summary
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/deep_pm_*.json` — phantom + per-cat breakdown for top candidates
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/candidates.json` — 937-wallet preliminary candidate list
- `D:/claude/polybot/research/_raw/_politics_macro_hunt/macro_candidates.json` — 109-wallet macro candidate list

---

## Recommended KB update

Add to `WALLET_ANALYSIS_KNOWLEDGE_BASE.md`:

> **2026-04-27 — politics/macro hunt at lowered 30% threshold returned NO new leader.** 23 fresh candidates audited (16 broad + 6 macro-specialist + 1 high-N outlier) using `_raw/_politics_macro_hunt/` pipeline. Macro market space is structurally thin (21 closed macro markets in 10K dump). Best near-pass `pm_macro_1` (0xd6c2222a) headline +51% collapses to **macro-only -25.6%, politics +4.3%** when split by clean category — phantom-redeem inflation accounts for entire headline. `pm_geo_8` (0xca8f0374) showed 89% headline but is a **market-maker pattern** (5x more SELL than BUY, 1bp spreads) — not copy-tradeable. Cumulative evidence (this audit + sector_specialists_v3 + high_roi_directional_candidate = ~80 wallets) confirms: at $148 bankroll size, no replicable politics/macro directional edge exists in publicly observable Polymarket trader data. Defer non-crypto-updown expansion until either (a) multi-week firehose archive built or (b) bankroll grows to $1K+ enabling whale-tier copying.
