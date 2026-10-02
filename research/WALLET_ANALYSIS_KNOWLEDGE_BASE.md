# Wallet Analysis — Knowledge Base
_Updated: 2026-04-24 (session: eager-hellman-18faa9 — predictive 5m/15m search + CRITICAL methodology fix)_
_Purpose: Persistent learnings so next analysis doesn't redo prior work._

## 🚨🚨🚨 2026-04-24 — CRITICAL METHODOLOGY FIX

**The audit script (`audit_wallet.py`, `phase2_analyze.py`) systematically MIS-CLASSIFIES losing 5m/15m trades as PENDING.**

Bug location: `resolved = redeemed > 0 OR last_buy_ts > 7 days old`

For 5m/15m crypto-updown markets:
- Resolution happens within 5-15 minutes
- Losing trade has `redeemed = 0` AND `last_buy < 7d ago`
- Result: classified as PENDING, EXCLUDED from resolved set
- Effect: ROI and WR are systematically INFLATED (only winners counted)

**Fix**: parse slug `<asset>-updown-<window>-<start_ts>` → `end_ts = start_ts + window`. Resolved if `now - end_ts > 60s`. Implemented in `research/_raw/_predictive_5m15m/recompute_audit.py`.

### Re-audit results with fix (CRITICAL — current LEADERS likely all losers)

| Wallet | Previous claimed ROI | TRUE ROI (fixed) | TRUE WR | Hedge % | Action needed |
|---|---|---|---|---|---|
| late_grammar | +41.6% | **-32.7%** | 39.3% | 95.4% | **DEACTIVATE — hedge bot** |
| gengar_top4 | +9.2% / +17.4% | **-0.96%** | 47.4% | 49% | **DEACTIVATE** |
| gengar_top3 | +18.3% / +28.5% | **-7.6%** | 34.1% | 41.6% | **DEACTIVATE** |
| gengar_top1/2/5/6/7 | various | NOT YET RE-AUDITED | — | — | re-audit ASAP |
| rank97 | +6.0% (sports/other, no slug parser) | NOT AFFECTED by 5m/15m bug | — | — | safe |

This bug likely explains the persistent capital bleed across copy_trader (per commit `141d680: hard caps to prevent capital bleed`).

**Recommended immediate action**: stop copying all 5m/15m-leader wallets until each is re-audited with `recompute_audit.py`.

Full report: `research/predictive_5m15m_candidates.md`

---

## 🆕 2026-04-24 — Predictive 5m/15m search results (NO WINNER)

10 candidates discovered via per-market scrape (`per_market_scrape.py`) on 60 recent crypto-updown markets, deep-audited.
After methodology fix, NONE meets +20% TRUE ROI threshold. Best is `india` at +3.3% directional ROI but ticket size $32 (above $20 cap).

Already audited (DO NOT RE-AUDIT):
- `0x59277134cc2a099bf5667a33e40fa1d0daa5666b` (alpha) — +0.4% ROI, 39.5% hedge — REJECT
- `0x6e1963dcbf5b375bd4aa121f84845b96ef585841` (bravo) — **+1.8% ROI, 0% hedge** — best pure-directional but break-even
- `0x95cefeb2068dafa57c350c7a31cdd9ce48ec7259` (charlie) — +1.6% ROI — break-even
- `0x2bd99d2d44bfce8ec99caa597754e4a028b52c1d` (delta) — -2.8% — REJECT
- `0xeaf86a9f6e15942e1e09118457a09f2d22c2d3eb` (foxtrot) — +2.5% / Dir -0.6% — REJECT
- `0x25403b96ca76087b9d0192ef6a5e27b53f20d68f` (golf) — -2.5% — REJECT
- `0xb7e01450ed9e9f7d036c2e4cd0d9055c38bbab2f` (hotel) — -1.4% — REJECT
- `0xc8029cb52743628837a1c46eb0b37c728d676241` (india) — +2.7% / Dir +3.3% but $32 avg ticket — REJECT (size)
- `0x617051f55dadfd5c5b6603d31412756a668bda27` (juliet) — -2.9% — REJECT
- `0x617051f55dadfd5c5b6603d31412756a668bda27` (echo missing—was 0xe086 actually) — see audit_echo

---

## 🆕 2026-04-24 — Added late_grammar as Tier S winner — REVERTED, see methodology fix

- Wallet: `0x7347d3291b321d2ee8d43d24aff244e7fb8c3d35` ("Late-Grammar")
- TRUE ROI **+41.6%** on N=487 resolved cids (PnL +$7,705 on $18,505 spent)
- WR 70.6%, top-1 cid concentration 3.4%, $33K on-chain
- Replaces gengar_top7 in LEADERS config
- Discovery method: `data-api.polymarket.com/trades` firehose poll over 7min,
  aggregated by `proxyWallet`, filtered for crypto-updown BUYs N>=10, then deep-audited
  the top 8 via `/activity` 3000-event paginated dump.
- Full report: `research/new_wallet_candidate.md`
- Raw data: `research/_raw/_candidates/late_grammar/`

### Lesson learned: lb-api.polymarket.com leaderboard endpoints
- `lb-api.polymarket.com/profit?window=*` only accepts `window=All` (other values 400-error).
- `period=` parameter is silently ignored — always returns all-time PnL.
- Top wallets returned are $1M-$22M whales (Theo4, HorizonSplendidView) — not replicable.
- For retail-sized candidates, use `/trades` firehose aggregation instead.

### REDEEM event schema gotcha
- REDEEM events have `outcomeIndex: 999` (placeholder, not real outcome).
- Cannot match BUY (cid, oi) ↔ REDEEM (cid, oi) directly.
- Use **net PnL by cid** (sum redeemed_usdc – sum spent_usdc per conditionId) as the
  reliable metric. WR by cid: `pnl > 0`.


---

## 🎯 TL;DR — If you're reading this to analyze a wallet

1. **DO NOT trust `/closed-positions?limit=500`** — survivorship-biased (only top ~50 winners with realizedPnl>0 and curPrice=1)
2. **DO cross-reference `/activity` BUY events with market resolution** via gamma or CLOB final prices
3. **For hedge traders** (Lucky-pattern), match by **(conditionId, outcomeIndex)**, not just conditionId
4. **Small N (<30) gives false patterns** — a 2-trade bucket with 100% WR is almost certainly noise
5. **Check per-wallet recommendation table below before proposing copy**

---

## 📁 Data sources — reliability tier

| Endpoint | Trust? | Notes |
|---|---|---|
| `data-api.polymarket.com/activity?user=X&limit=500&offset=N` | ✅ | Paginates to 3000 events max. Unfiltered BUY + REDEEM + etc. |
| `data-api.polymarket.com/trades` | ✅ | Only TRADE events, simpler filter |
| `data-api.polymarket.com/positions` | ⚠️ | Current holdings only, lags resolution by hours |
| `data-api.polymarket.com/closed-positions` | ❌ | **Survivorship bias** — returns only top ~50 winners |
| `data-api.polymarket.com/value` | ✅ | Current USDC value on chain |
| `gamma-api.polymarket.com/markets?condition_ids=cid` | ✅ | Query ONE cid per request (batch via comma-separated often fails) |
| `gamma-api.polymarket.com/markets?limit=500&order=endDate&ascending=true` | ✅ | **Required `order=endDate&ascending=true`** to get near-term markets (without order, defaults to createdAt which skips newly-created crypto-updown markets) |
| `clob.polymarket.com/book?token_id=X` | ⚠️ | Rate-limited — max ~10-20 queries/min reliably |
| Polygon on-chain (via Web3) | ✅ | Slowest but most truthful for REDEEM verification |

---

## 🧪 Proven methodology

### Full-activity cross-reference (the gold standard)

```python
# 1. Fetch full activity (paginated, max 3000 events)
events = []
for offset in range(0, 3000, 500):
    r = requests.get(f"https://data-api.polymarket.com/activity",
                     params={"user": WALLET, "limit": 500, "offset": offset})
    events.extend(r.json() or [])
    if len(r.json()) < 500: break

# 2. Separate BUYs and REDEEMs
buys    = [e for e in events if e.get('type')=='TRADE' and e.get('side')=='BUY']
redeems = [e for e in events if e.get('type')=='REDEEM']

# 3. For each BUY, find matching resolution via gamma outcomePrices
# KEY: match by (conditionId, outcomeIndex) — NOT just conditionId (hedge traders!)
# Query gamma ONE cid at a time (batch fails for many cids)

# 4. Bucket resolved BUYs by entry price
# 5. Compute WR per bucket + overall ROI
```

### Alternative when gamma is flaky: REDEEM-side match

If gamma times out:
- A REDEEM event exists ONLY for the WINNING side of a resolved market
- A BUY whose (cid, outcomeIndex) appears in a REDEEM → WIN
- A BUY whose (cid, outcomeIndex) has NO matching REDEEM + market is closed → LOSS
- Needs outcomeIndex on REDEEMs — verify field exists in schema

### Scripts available in `research/`

| Script | Purpose |
|---|---|
| `phase1_fetch.py` | Fetch activity + positions + closed + value for a wallet |
| `phase2_analyze.py` | Cross-reference BUY ↔ REDEEM by cid, compute TRUE ROI |
| `phase2b_entry_timing.py` | Analyze time-to-resolution distribution |
| `phase2c_inferred_wr.py` | WR inference without explicit REDEEM matching |
| `phase3_onchain.py` | Polygon RPC: check USDC balance, MATIC, nonce, proxy vs EOA |

Raw data dumps: `research/_raw/<wallet>/{activity.json, closed.json, positions.json, value.json}`

---

## 📊 Per-wallet findings (canonical summary)

### Tier S — VALIDATED WINNERS (copy with confidence)

| Wallet | Address | TRUE ROI | Last Audit | Key Pattern |
|---|---|---|---|---|
| **late_grammar** ⭐ NEW | 0x7347d3291b321d2ee8d43d24aff244e7fb8c3d35 | **+41.6%** (N=487 res) | 2026-04-24 | 2510 BUYs, BTC 40% + ETH 45% + XRP 10%, **50/50 5m/15m**, balanced UP/DOWN 50.6%, $8.79 avg ticket. Top-1 cid = 3.4% (zero concentration). Proxy nonce=1, on-chain $33K USDC. **Replaces gengar_top7** |
| **gengar_top3** | 0xaf2ebcdfadc60f8c56549d2663ce05fc3d66dd28 | **+18.3%** / **+28.5%** (re-audit) | 2026-04-24 | 2745 BUYs, BTC-5m 100%, avg $0.34 entry. EOA (nonce=2594) — may have external signal |
| **gengar_top4** | 0x636a7413ab8cee5e5689c038aeb5abc432e41140 | **+9.2%** / **+17.4%** (re-audit) | 2026-04-24 | BTC-15m + ETH-15m (73/27), balanced UP/DOWN, early window entry (median 713s TTR). ⭐ **Best latency-insensitive wallet** — blueprint pattern source |
| **gengar_top5** | 0x0a67dce598eded48079fa02d3fa9745cd08988e2 | **+9.5%** / **+84.2%** (re-audit) | 2026-04-24 | 2511 BUYs, 99% BTC-5m, flat $1.10 sizing (CV 0.06). 58% WR on 222 resolved |
| **gengar_top7** | 0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7 | **-0.6%** / **+72.4%** (re-audit) → **DEACTIVATED 2026-04-25** (486 losing live signals; 74% DOWN bias failed in UP-trending market) | 2026-04-25 | Replaced by late_grammar |
| **rank97** | 0x5eeb2911bf927d7ded5fccf150293105ef7e01b2 | **+6.0%** | 2026-04-24 | 2789 BUYs, 64% "other" + 35% sports, $2.30 avg. Standalone balance $2,834 |

### Tier B — BORDERLINE / SMALL (monitor, don't scale)

| Wallet | Address | TRUE ROI | Last Audit | Notes |
|---|---|---|---|---|
| gengar_top1 | 0x2055b6a642839e86644d381c619aabc0afec1d9d | -17.4% / **+355%** (re-audit 137 resolved) | 2026-04-24 | Re-audit HUGE reversal — first audit wrong. **Verify independently before scaling** |
| gengar_top2 | 0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246 | -1.2% | 2026-04-24 | Near break-even, $2 budget intentional |
| gengar_top6 | 0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc | -1.3% / **+171%** (re-audit) | 2026-04-24 | Same pattern as GTOP1: drastic re-audit change. **Under-investigated** |

### Tier RED — HARD IGNORE (net losers)

| Wallet | Address | TRUE ROI | Last Audit | Why ignore |
|---|---|---|---|---|
| **Lucky** | 0xd4253cf046d1e7080c2bab443737710d55a9c0e4 | **-45.6%** (full activity, N=2835) | 2026-04-24 | **Hedge trader** — buys YES+NO same cid. "100% WR" is survivorship fiction. See Lucky-specific section below |
| rank89 | 0x9902cc1ffb582e079c902380b655fdc3afb534b3 | -16.0% (-$19K) | 2026-04-24 | Chases favorites, bleeds vig. Active EOA w/ 1778 MATIC — may use Polymarket as loss-leader |
| rank146 | 0x38807741f9f8a18dd257286e7539b3175be5ab7d | -39.2% (-$56K) | 2026-04-24 | **Actively destroying capital**. Polymarket leaderboard shows 98% WR — complete fabrication |
| rank435 | 0xe6a3e2f9af2bc666692a6da98009659ad8aa04be | -2.7% | 2026-04-24 | Sports 76%, favorite bias, burns edge |
| rank450 | 0x50e9c0d387c3889eb457d0d0071fcd258e055efe | -4.2% | 2026-04-24 | Sports + "other", bleeds slowly |

### Tier SHADOW — Interesting but don't copy directly

| Wallet | Address | TRUE ROI | Notes |
|---|---|---|---|
| **UpDownUpDown** | 0xd5196bdf50199e195c58a6aff2114cc0e455932c | **+420.8%** (N=75, 14 resolved wins) | 🟡 Geopolitical longshot specialist. **93% of PnL from single US-Iran ceasefire trade**. Too concentrated to copy blindly. SHADOW-watch |
| **JoeTheMeteorologist** | 0x1838cca016850ac7185a9b149fe7d0bd2d6629b4 | **+54.4%** (N=208, 34 resolved wins) | 🟡 Weather specialist. Weather sub-book **+643% real ROI**; sports sub-book -76%. Oracle manipulation risk (Paris CDG hair-dryer Apr 2026, Le Bourget move Apr 19). SHADOW-weather-only |
| **CypherCapital** | 0xffa6b3c90514d7b861c87d7e51cc35fff34530fe | +471% (N=4 resolved only) | 🔴 Correlated with UpDownUpDown (same Iran cids). $202 avg ticket > our $155 bankroll. Wallet drained to $0. IGNORE |

---

## 🐙 Lucky-specific deep dive (important context)

**Wallet:** 0xd4253cf046d1e7080c2bab443737710d55a9c0e4 (alias "LuckyNumberThirteen", "Uncomfortable-Rat")

### What Lucky is NOT
- NOT a directional trader (don't treat as copy-trade signal source)
- NOT a consistent winner (historical ROI -45.6% over N=2835 full-activity)
- NOT latency-sensitive (their strategy is structural, not HFT)

### What Lucky IS
- **Hedge / arbitrage trader**: buys BOTH YES and NO on same conditionId
- Places ~2938 BUYs across only ~40 unique cids → **avg ~73 buys per market** (constant position topping)
- Crypto updown 5m/15m markets exclusively (BTC/ETH/SOL/XRP)
- Ticket size: mean $6.4, p90 $15.6

### Why copying Lucky is tricky
When we see a Lucky BUY in the feed:
- If we copy their UP side at 0.40, we take directional risk they don't have (they also bought DOWN)
- Their "edge" comes from buying sum<1.00, arbitraging the spread — we can't replicate
- Our outcome is random 50/50 minus fees ≈ -3-7% EV per trade

### Historical audit results (N=2835 full activity, correct cross-ref)
```
True WR:      ~50% (after correct hedge de-duping)
True ROI:     -45.6%  ← the real number
Total PnL:    -$8,608 on $18,862 bought
```

### Our small sample (N=9 copy trades, 2026-04-23 to 24)
```
4W/5L = 44% WR
+$3.18 PnL (+20% ROI)
```
**This is noise above the true edge of -45%. Will revert to mean if we continue.**

### Lucky session analysis attempts (2026-04-24)
1. **N=9 journal trades bucket analysis**: suggested sweet spot 0.30-0.45 (but N too small)
2. **N=15 gamma cross-ref bucket analysis**: showed OPPOSITE pattern — losses at 0.20-0.50, wins at 0.60-0.95
3. **Conclusion**: both samples too small, don't over-fit. Historical -45.6% is the anchor

### Why we keep Lucky LIVE with $3 / KS $2
- Experimental — can we find a FILTERED subset where EV is positive?
- Budget small enough that worst case is -$3 realized
- KS $2/day stops a bad streak after 2 losses
- Poll_s_override=0.5s means we detect faster than most competitors
- N=30 milestone alert configured (`tools/lucky_milestone_alert.py`)

### If Lucky reaches N=30
- WR ≥55% + ROI ≥10% → ESCALAR budget $3→$6-8
- WR ≥48% + ROI ≥0% → MANTENER experimental
- WR <45% or ROI <-10% → **DESACTIVAR** (set budget to $0.01 = paper)
- Anything else → REVISAR MANUAL

---

## 🌡️ Weather / Politics / Other wallets (leaderboard queries)

### Leaderboard survivorship bias — how to check Polymarket leaderboards correctly

1. A leaderboard ROI % is computed from a **curated subset** of closed winning positions
2. To get the REAL number: fetch `/activity` (3000 events), subtract BUY $ from REDEEM $
3. Wallets with very small volume (<$10K) but huge claimed PnL (>$25K) = **leaderboard incentive/airdrop reward counted as PnL** — not real
4. Wallets with huge volume but thin %: market makers or pre-buyers of ETF events — not replicable retail

### Red-flag checks before any wallet addition
- [ ] On-chain `nonce=1`? → proxy Safe (good). `nonce>10`? → EOA with external activity (investigate)
- [ ] Average ticket size within our bankroll? Our max = ~$15/trade; wallets with $100+ ticket avg = not replicable
- [ ] Hedge pattern detection: if unique_cids < 0.1 × total_BUYs → hedge trader, treat carefully
- [ ] Category: crypto-updown is our validated edge. Sports/politics = new edge, requires separate validation
- [ ] Concentration: if top-1 cid = >50% of PnL → single-trade luck, not systematic edge

---

## 🧠 Meta-learnings from the session

### What worked
- `wallets_deep_analysis.md` + `blueprint_native_strategy.md` (from prior session) gave solid framework
- Phase 1-3 pipeline (fetch → analyze → on-chain verify) catches survivorship bias effectively
- Per-wallet config in copy_trader.py `LEADERS` (budget_override + KS + price_range_override) allows granular risk

### What failed
- **Agent-driven audit was sometimes WRONG** (GTOP1/5/6/7 initial audit claimed negative, re-audit found huge positive)
  - Lesson: cross-check agent work with manual direct computation
  - Use `sum(price*size of BUYs) vs sum(usdcSize of REDEEMs) by conditionId`
- **Multi-cid gamma batch query** fails silently for some cids
- **N=9 sample analysis** suggested 0.30-0.45 was Lucky's sweet spot; N=15 showed opposite pattern
  - Lesson: N<30 per bucket is NOISE, not signal. Don't overfit
- **CLOB /book mass queries** rate-limited after ~20 requests in quick succession
- **Prefetch loop bugs silent for weeks**: default gamma order returned only old markets, missed crypto-updown. Fix: `order=endDate&ascending=true`

### Time budget for wallet analysis
- Phase 1 (fetch): 5 min per wallet
- Phase 2 (cross-ref BUY/REDEEM): 15 min per wallet
- Phase 3 (on-chain): 5 min per wallet
- **Total: 25 min/wallet** for rigorous audit
- Cheap filter (leaderboard check + ticket size + category): 2 min/wallet before deciding to deep-audit

### Framework for NEW wallet evaluation (template)

```
1. Claim: "Wallet X has ROI +Y% in category Z"
2. Cheap filters:
   - Avg ticket replicable? (bankroll / X should be >= 30 trades allowed)
   - Category overlap with our validated edge?
   - Resolution speed compatible with 5m-15m cycle?
3. If passes cheap filters: full phase 1-3 audit
4. Decision matrix:
   - TRUE ROI >= +10% AND N_resolved >= 100 AND not concentrated (top-1 cid < 30%)
     → ADD as copy leader, small budget ($2-5), daily_loss_limit 30% of budget
   - TRUE ROI in [0, +10%] OR concentrated (top-1 cid >= 30%)
     → SHADOW-WATCH only (log but don't copy)
   - TRUE ROI < 0 OR leaderboard reward-inflated
     → IGNORE, do not revisit
5. If added: monitor for 30+ trades before scaling budget
```

---

## 🗂️ Files referenced from this knowledge base

- `research/wallets_deep_analysis.md` — The 13-wallet deep analysis (gengar_top1-7, lucky, rank89/97/146/435/450)
- `research/blueprint_native_strategy.md` — Pattern extraction from gengar_top4 for native strategy
- `research/shadow_watch_candidates.md` — UpDownUpDown, JoeTheMeteorologist, CypherCapital audit
- `research/_raw/<wallet>/` — Raw API dumps per wallet
- `research/phase1_fetch.py` / `phase2_analyze.py` / `phase3_onchain.py` — Reusable audit scripts
- `engine/modules/copy_trader.py::LEADERS` — Live config per leader
- `tools/lucky_milestone_alert.py` — N=30 alert for re-evaluation
- `core/clob_book_cache.py` — WS book cache (use for current-price checks)

---

## 📌 Checklist for "next analysis task"

When user asks "analyze wallet X":

1. [ ] Check this KB first — is wallet already analyzed?
2. [ ] Read `research/_raw/<wallet>/` if exists
3. [ ] Apply framework checklist above
4. [ ] Update this KB with findings
5. [ ] Cross-reference with existing LEADERS to avoid overlap
6. [ ] Never propose config change without N>=30 evidence

**Golden rule**: the user's bankroll is small. Every losing trade matters. Default to CONSERVATIVE (reject more than accept). Only copy what passes rigorous validation.
