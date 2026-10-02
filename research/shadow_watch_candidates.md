# Shadow-Watch Candidates — 3 Polymarket April 2026 Leaderboard Wallets

**Date:** 2026-04-24
**Author:** polybot research agent
**Data sources:** `data-api.polymarket.com/{closed-positions,activity,value,positions}`, Polygon RPC (`polygon-bor-rpc.publicnode.com`), raw dumps in `D:/claude/polybot/research/_raw/{updownupdown,joethemeteor,cyphercapital}/`
**Scripts:** `_shadow_fetch.py`, `_shadow_analyze.py`, `_shadow_deep.py`
**Machine-readable results:** `_shadow_wallet_stats.json`
**Methodology:** Mirrors `wallets_deep_analysis.md` — cross-reference BUY events (`side=BUY`) with REDEEM events and mid-market SELL events by `conditionId` across up to 3000-event activity windows, rather than trusting `/closed-positions` (cherry-picked top-50).

---

## TL;DR — HEADLINE FINDING

**All 3 wallets show genuinely positive cross-referenced ROI, BUT every one of them is dominated by 1–3 monster trades on a single narrative cluster ("US x Iran ceasefire" or a specific Paris/Taipei weather resolution).** None are high-frequency grinders like the gengar Camp A wallets. Two of the three (UpDownUpDown, CypherCapital) are on the **same 3 conditionIds** (Iran ceasefire March 31 / April 7 / April 15) meaning their "edges" are highly correlated and not independent signals.

Below, "Claimed" = `realizedPnl / totalBought` from `/closed-positions` top-50. "True" = net cashflow across full 3000-event activity (BUYs vs REDEEMs+SELLs).

| Wallet | Claimed ROI | **True ROI (all cids)** | **True WR resolved** | Total bought | Net PnL | Dominant market |
|---|---|---|---|---|---|---|
| updownupdown | +89.9% (50 rows) | **+420.8%** | 18.7% (14/75) | $87,170 | +$366,801 | US-Iran ceasefire longshots |
| joethemeteor | +54.2% (50 rows) | **+54.4%** | 16.3% (34/208) | $31,467 | +$17,114 | Paris/city daily weather longshots |
| cyphercapital | +56.0% (4 rows) | **+471.0%** | 100% (4/4) | $86,071 | +$405,370 | US-Iran ceasefire (same 3 cids) |

All three are **longshot hunters**, not grinders: 58–61% of their BUYs are at price < 0.05, and the winning positions that drive total PnL were bought at avg 0.03–0.17. This is the OPPOSITE of the gengar Camp A pattern ($1–$6 tickets on 0.35–0.50 mid-range binaries).

### Why the "Claimed ROI" understates reality here (unlike gengar)

- The gengar wallets' "Claimed ROI" from `/closed-positions` OVERSTATED reality (100% WR cherry-pick → actually break-even).
- These 3 wallets' `/closed-positions` endpoint **understates** reality, because longshot hunters have many tiny losses that zero out and a few monster wins that dominate. The endpoint returned the top-50 closed positions by $ sold, which is a different truncation than gengar's experience.
- **Neither source is trustworthy in isolation** — you must cross-reference BUY vs REDEEM by conditionId to get truth.

### Position concentration — the red flag

| Wallet | Top-1 PnL contribution | Top-3 | Top-5 | Winners / Losers / Pending (cids) |
|---|---|---|---|---|
| updownupdown | **93%** (US-Iran ceasefire Apr 7, $347K pnl) | 108% | 110% | 18 W / 2 L / 142 pending |
| joethemeteor | **94%** (Paris temp 19°C Apr 16, $39K pnl) | 150% | 156% | 57 W / 90 L / 219 pending |
| cyphercapital | **48%** (Iran Apr 15, $195K pnl) | **100%** | 100% | 4 W / 0 L / 0 pending |

For each wallet, the top-1 conditionId alone is responsible for most of the gross PnL. This is classic **one-bet fortune** rather than repeatable edge.

---

## Verdict Summary

| Wallet | Address | Verdict | Reason |
|---|---|---|---|
| UpDownUpDown | `0xd5196bdf50199e195c58a6aff2114cc0e455932c` | **SHADOW-WATCH** | Longshot specialist with on-chain $378K balance; single Iran trade drove 93% of PnL. Log signals; do not copy. |
| JoeTheMeteorologist | `0x1838cca016850ac7185a9b149fe7d0bd2d6629b4` | **SHADOW-WATCH (weather only)** | Weather +643% ROI looks real; sports sub-book is -76%. Shadow the weather bets, ignore sports. Weather markets may be manipulation-prone (see Paris hair-dryer scandal April 2026). |
| CypherCapital | `0xffa6b3c90514d7b861c87d7e51cc35fff34530fe` | **IGNORE** | 4 total trades resolved, all on the same Iran-ceasefire theme as UpDownUpDown. Sample size too small; correlated signal. Wallet is now $0 balance — holder cashed out. |

**None of the three pass criteria to ADD as copy-leader.** All fail on at least one of: ticket size (avg $35–$202, far above $50 target for $155 bankroll), sample size (CypherCapital: 4 bets), or concentration (single-narrative risk).

---

## Per-wallet cards

### UpDownUpDown — SHADOW-WATCH
- **Address:** `0xd5196bdf50199e195c58a6aff2114cc0e455932c`
- **Wallet type:** Proxy Safe (nonce=1). On-chain USDC legacy balance: **$378,530**. This holder actively uses the proxy and keeps substantial dry powder.
- **Leaderboard claim:** $362K PnL / $1.19M vol = +30.4% (politics monthly, April 2026)
- **Claimed (closed-positions top-50):** +89.9% ROI on $626K
- **TRUE cross-ref:** +420.8% ROI on $87K bought, net +$366,801 across 170 cids entered
- **TRUE WR (resolved only):** 18.7% (14 won / 75 resolved, 95 unresolved cids still pending)
- **Activity window:** 2026-03-01 to 2026-04-24, 2501 BUYs, 320 SELLs (they do take mid-market profits), 152 REDEEMs
- **Ticket size:** mean $35, median ~$5, p90 $66, max much larger (single $3,644 lot on one Iran cid)
- **Entry price:** avg 0.076 — **a longshot hunter.** 61% of buys at < $0.05, 81% at < $0.10.
- **Category mix:** "crypto_other" 48% (means BTC/oil price targets), "geopolitical" 27% (Iran mostly), "other" 15%, "sports" 6%. NOT crypto-updown despite the username.
- **Dominant narrative:** `us-x-iran` slug family = $19K bought, **$377K profit** from 3 cids:
  - WIN: "US x Iran ceasefire by April 7?" avg 0.032, n=208 buys, pnl **+$347,279** on $6,853 bought (51× return)
  - WIN: "US x Iran ceasefire by April 15?" avg 0.117, n=94 buys, pnl **+$50,621** on $4,768 bought (11× return)
  - LOSS: "US x Iran ceasefire extended by April 22?" avg 0.153, pnl **-$3,644**
  - LOSS: "US x Iran ceasefire by March 31?" avg 0.031, pnl **-$2,368**
- **Secondary narratives:**
  - Crude oil price targets ($15K bought, +$5–6K pnl)
  - BTC price targets on specific days ($4.9K on "above-$68k", small positive)
  - UAE/another country strike Iran (-$12K combined losses)
  - "Will Mojtaba Khamenei become Supreme Leader" $9K bought, unresolved
- **Time pattern:** 79% of volume in March 2026 (pre-ceasefire), 21% April. Trades frequently (83 buys/day average in active window).
- **Holding period:** multi-day to multi-week (geopolitical cids), VERY different from gengar 5m/15m cycle.
- **Pattern classification:** **News-reactive longshot hunter.** Probably reading Iran/Middle East news flow and dollar-cost-averaging into tail outcomes at 2–15 cents.
- **Shadow-watch viability:** YES — their tail-win pattern is replicable in theory, but requires:
  1. Identifying the correct narrative hook in real time (hard, requires human judgment or LLM news-digest)
  2. Budget to survive 18% WR drawdowns — on $155 bankroll a 30-bet losing streak (p~0.85^30 = 0.8% but Kelly says it happens) wipes us out
  3. Accepting that 93% of realized PnL came from ONE cid that may not recur

### JoeTheMeteorologist — SHADOW-WATCH (weather only, with caveats)
- **Address:** `0x1838cca016850ac7185a9b149fe7d0bd2d6629b4`
- **Wallet type:** Proxy Safe (nonce=1). On-chain USDC legacy: **$8,937**.
- **Leaderboard claim:** $30K PnL / $441K vol = +6.9% (weather monthly, April 2026)
- **Claimed (closed-positions top-50):** +54.2% ROI on $252K
- **TRUE cross-ref:** +54.4% ROI on $31.5K bought, net +$17,114 across 234 cids entered
- **TRUE WR (resolved only):** 16.3% (34 won / 208 resolved, 26 cids pending)
- **Activity window:** 2026-04 only (2200 BUYs, 349 SELLs, 323 REDEEMs) — month-long frenzy
- **Ticket size:** mean $14, p90 $13, max much higher on cricket losers. Mostly $1–$15 range typical for weather longshots.
- **Entry price:** avg 0.161 — longshot hunter, 72% of buys at < $0.10
- **Category split (critical!):**
  - **weather:** 181 cids, $6,344 bought, **+$40,823 pnl (+643% ROI)** — massive edge
  - **sports (cricket):** 37 cids, $24,913 bought, **-$18,918 pnl (-76% ROI)** — they're BURNING money on cricket
  - weather drives nearly all positive PnL; sports is a leaking bucket
- **Top weather wins:**
  - Paris temp 19°C Apr 16: avg 0.013, pnl **+$38,867** on $26 bought (1500× return on 2 bets)
  - Taipei 33°C Apr 22: +$1,404
  - Amsterdam 12°C Apr 20: +$1,031
- **Top sports losses:**
  - Pakistan Super League toss matches, IPL toss matches, T20 Cyprus vs Croatia — all at 0.70–0.90 (favorite side, losing as favorite). **Classic vig-bleeder in sports.**
- **Pattern classification:** **Weather longshot specialist with a sports tilt problem.** The weather edge is real but extremely tail-driven (1 Paris trade = 93% of top-10 PnL). Probably using a weather-forecast API to spot local anomalies, or riding the wave of the Paris hair-dryer manipulation scandal (news from April 2026 shows manipulators spiked CDG airport sensor temps to win $34K). **Could be a victim or a co-participant in that scheme.**
- **Concerning:** Polymarket moved Paris resolution source from CDG to Le Bourget on April 19. If this wallet's edge depends on the CDG sensor, it evaporates post-April-19. Only 7 active days post-19 show — too early to tell.
- **Shadow-watch viability:** YES for weather, NO for sports. If we shadow-watch, route only weather buys (slug contains `highest-temperature` or `lowest-temperature` or `temperature-in`) and IGNORE cricket slugs.

### CypherCapital — IGNORE
- **Address:** `0xffa6b3c90514d7b861c87d7e51cc35fff34530fe`
- **X:** @HarsAgarwal (from leaderboard HTML)
- **Wallet type:** Proxy Safe (nonce=1). On-chain USDC: **$0**. Holder withdrew everything after April cash-out.
- **Leaderboard claim:** $405K PnL / $1.45M vol = +28.0% (politics monthly, April 2026)
- **Claimed (closed-positions top-50):** +56.0% ROI on $724K (note: only 4 rows returned)
- **TRUE cross-ref:** +471.0% ROI on $86K bought, net +$405,370 across **only 4 cids**
- **TRUE WR:** 100% (4/4) — but the sample is tiny
- **Activity window:** 426 buys, 30 sells, 0 redeems in the activity feed… yet `/closed-positions` shows 4 resolved wins totaling $724K bought/$1.1M sold. Activity feed probably missing the older redemption events because of 3000-event cap truncation.
- **The 4 trades:**
  1. US-Iran ceasefire Apr 15: avg 0.170, 133 buys, bought $40,000, pnl **+$194,823** (4.9× return)
  2. US-Iran ceasefire Apr 7: avg 0.07, 254 buys, bought $30,700, pnl **+$176,096** (5.7× return)
  3. US-Iran ceasefire Apr 30: avg 0.315, 34 buys, bought $15,325, pnl **+$34,411**
  4. BTC Up/Down Apr 7 single market: tiny $46 stake, +$40
- **Category concentration:** 99% geopolitical (all Iran), 1% a single BTC updown bet
- **Avg ticket size:** mean **$202**, p90 $170, max higher — **way above our $155 bankroll can support.**
- **Pattern classification:** **Single-bet whale.** CypherCapital placed THREE bets on the same narrative cluster (Iran ceasefire) that UpDownUpDown also dominated. These are NOT independent signals — they are the same trade from different accounts or aligned traders.
- **Why IGNORE:**
  1. Correlated with UpDownUpDown (same 3 Iran ceasefire cids)
  2. Sample size = 4 trades. Statistically meaningless edge.
  3. Ticket size $200+ exceeds our Kelly allocation
  4. Wallet now $0 — trader may be done or rotated capital elsewhere; we won't get signals
  5. Narrative concentration — no diversification

---

## Criteria pass/fail table

| Criterion | UpDownUpDown | JoeTheMeteorologist | CypherCapital |
|---|---|---|---|
| 1. True ROI > 0% cross-referenced | ✅ +421% | ✅ +54% (weather only, +643% sub; sports -76%) | ✅ +471% (4 bets) |
| 2. Ticket replicable on $155 bankroll (mean <$50) | ⚠️ mean $35, p90 $66 — marginal | ✅ mean $14 (weather) | ❌ mean $202 |
| 3. Category overlap with our crypto-updown edge | ❌ geopolitical/commodity | ❌ weather/cricket | ❌ geopolitical |
| 4. Latency-tolerant (≥300ms RTT OK) | ✅ multi-day holds | ✅ multi-hour to day | ✅ multi-day |
| 5. Specialist or generalist | Generalist (5+ themes) | Specialist (weather ✓, sports ✗) | Specialist (Iran only) |
| 6. Resolution speed compatible with 5-15m cycle | ❌ days-to-weeks | ⚠️ hours-to-day | ❌ days-to-weeks |

**No wallet passes criterion 6** (our copy-trader loop is tuned for 5-15m crypto updown markets). To shadow-watch these we'd need a separate longshot-geopolitical or weather module, which does not currently exist in polybot.

---

## Red/Yellow/Green flags

| Wallet | Flag | Reason |
|---|---|---|
| UpDownUpDown | **YELLOW** | +421% real ROI, $378K bank, active. But 93% of PnL from 1 cid; unrepeatable; wrong market type for our stack. |
| JoeTheMeteorologist | **YELLOW-GREEN (weather only)** | Weather sub-book genuinely profitable; sports sub-book is cancer. Oracle risk (CDG-Le Bourget) unresolved. |
| CypherCapital | **RED** | Sample size 4, 100% correlated with UpDownUpDown, wallet drained. No edge to copy. |

---

## Phase 4 — Cross-wallet synthesis

### Shared anti-patterns with the gengar losers
- ALL 3 are single-narrative-dependent (just like rank146 = sports only)
- ALL 3 have WR < 20% on resolved — they rely on payoff, not hit rate
- BUT unlike rank146, their tail wins actually paid > losses → positive EV *so far*

### Shared patterns among ACTUAL winners
- Entry price bucket **< 0.15** for dominant wins (vs 0.35-0.50 for gengar winners)
- Multi-day holding periods (vs gengar 5-15min)
- Willingness to DCA into a position (UpDownUpDown n=208 buys on one cid, CypherCapital n=254 on one cid)

### Is this edge replicable?

The edge here is **"spot a political/weather narrative that the market is systematically mispricing in the 2-15 cent range, then size into it."** This requires:
- Real-time news intel (LLM-parsed feeds, Twitter/X, Reuters wire)
- Judgment about WHICH narratives are genuinely mispriced vs fairly priced
- Capital to survive 80%+ loss frequency and patience for weeks-long holds

Our crypto-updown 5m/15m architecture is the **opposite** paradigm — stat-driven, short-duration, price-in-the-middle. **Shadow-watching these 3 wallets would require building a new module (call it `narrative_longshot_watcher`) that tracks their BUYs and logs what narratives they're betting on — NOT a copy-trader that mirrors size.**

### Oracle manipulation warning (JoeTheMeteorologist)

The April 2026 Paris CDG sensor incident (two confirmed manipulation events on April 6 and 15 using heat sources to spike temp readings) puts weather markets under active investigation. If JoeTheMeteorologist's edge is partly informational (knowing about or participating in sensor gaming), then:
- (a) the edge may have been patched already (oracle moved Apr 19)
- (b) shadowing such a wallet could expose us to legal/ToS risk if Polymarket claws back winnings from known co-conspirators
- We should **NOT** automate copying weather trades without human review of each one.

---

## Final recommendation

- **Do NOT add any of these 3 to `copy_trader.py` LEADERS.** Ticket size and market-type mismatches are fundamental.
- **Optional — add UpDownUpDown and JoeTheMeteorologist (weather slugs only) to a new `narrative_longshot_watcher.py` module** that:
  - Polls their `/activity` every 5–10 min
  - Logs new BUYs at price < 0.20 to a dashboard (no trading action)
  - Over 30 days, measure realized edge on the NEXT new narrative (not the 2026-Apr Iran one)
  - If they show >2x bought on > 3 independent narratives, consider a capped $5/bet shadow copy
- **Completely ignore CypherCapital** — sample size and correlation disqualify them.
- **Continue to prioritize native crypto-updown 15m module** per existing blueprint. These 3 wallets do not invalidate that focus.

---

## Appendix A — Raw data files

- `D:/claude/polybot/research/_raw/updownupdown/{closed,activity,positions,value}.json`
- `D:/claude/polybot/research/_raw/joethemeteor/{closed,activity,positions,value}.json`
- `D:/claude/polybot/research/_raw/cyphercapital/{closed,activity,positions,value}.json`
- Stats JSON: `D:/claude/polybot/research/_shadow_wallet_stats.json`

## Appendix B — Known limitations

1. Activity endpoint caps at 3000 events; for UpDownUpDown (2501 buys + 320 sells + 152 redeems = 2973) we are at the cap — some early redemptions may be missed, which would make TRUE ROI even more positive (i.e. we may be underestimating their winnings).
2. For CypherCapital, `/closed-positions` shows 4 winners totaling $724K bought / ~$1.13M sold, but the 3000-event activity feed only sums to $86K bought — meaning the closed positions are mostly OUTSIDE the activity window. The wallet may have older trades we cannot see. Treat CypherCapital's "TRUE ROI" as a lower bound on the recent (2026-04) activity, and the leaderboard $1.45M volume as the real lifetime figure.
3. Pending cids (142 for UpDownUpDown, 219 for JoeTheMeteorologist) are excluded from WR. Since most pending buys are at price < 0.10, the base-case outcome is "expire worthless" and WR should be adjusted downward in production backtest.
4. Slug-based categorization may miss edge cases (e.g., a "Mamdani" market or a Newsom 2028 primary). Manual spot-check suggested categorization captured > 95% correctly.
5. Polygonscan not queried for full tx history; both active EOAs' full trade universe beyond Polymarket remains unverified.
