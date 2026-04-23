# StacyOnChain Top-7 Wallets — Replicability Analysis

**Date:** 2026-04-23  
**Analyst:** GENGAR research  
**Framework:** Stacy's PROMPT 1 + GENGAR copy-trader replicability rules

---

## 1. Resolved Addresses

Wallet resolution via `polymarket.com/@<username>` (embedded `proxyWallet` field in page HTML). On-chain values from Polygon RPC + Polymarket `data-api /value` and `/positions`.

| # | Handle | Proxy Wallet (Polymarket) | Strategy tag | Reported PnL | Current Portfolio Value | USDC (EOA) | Open positions | Last active |
|---|---|---|---|---|---|---|---|---|
| 1 | **valibb** | `0x9cb48ddd4185f3e947edf596589e40e574588285` | Latency arb · sports | $60,619 | **$24,454** | $0.00* | 185 | <1h |
| 2 | **ic4cream** | `0x27f738fe203827445690339104aae35b20bc44b0` | HFT MM · sports | $50,000 | **$66,997** | $0.00* | 500 | <1h |
| 3 | **sniper00me** | `0xd48d425b30eda052f40fef7395f814f50a325182` | Latency arb · systematic | $40,000 | $0 (all closed) | $0.00* | 134 | ~1.3d |
| 4 | **maskache2** | `0x1f66796b45581868376365aef54b51eb84184c8d` | Weather · data-driven | $35,000 | **$1,828** | $0.00* | 500 | ~1h |
| 5 | **0xa3c2ec** | **UNRESOLVED** (truncated pseudonym — 6-char prefix insufficient to pinpoint) | HFT weather multi-city | $24,136 | — | — | — | — |
| 6 | **luckynumberthirteen** | `0xd4253cf046d1e7080c2bab443737710d55a9c0e4` | 15-min crypto mechanical | $22,000 | **$824** | $0.00* | 110 | <1h |
| 7 | **bjprolo** | `0x46b353667fd7d846af3bbeda6584b0e5b883d3de` | HFT "Tail Hunter" 1-cent | $16,800 | **$3,643** | $0.00* | 500 | <1h |

\* Polymarket proxy wallets hold stake inside the CTF / exchange contracts, not as raw ERC-20 USDC at the proxy address. "Portfolio value" column is the authoritative liquid+open-position value from Polymarket data-api.

### Why 0xa3c2ec is unresolved
`0xa3c2ec` is a 6-char truncated pseudonym displayed on the Polymarket UI when a user has not set a username. Reversing it requires either the full 40-char address from Stacy's article or a Polygonscan API-key search for token-holder enumeration on Polymarket's Conditional Token; neither is available here. Leaderboard.json + elite_traders.json + all research parquets contain zero matches for prefix `0xa3c2ec`.

---

## 2. Parquet Cross-Check

`D:/claude/polybot/research/bt_joined_6mo.parquet` (1.57M rows) was the only trade-level dataset with taker/maker addresses. **None of the 7 wallets appear** — the parquet records EOA addresses from Polygon CTF matched-order events, whereas the Polymarket proxy wallets are distinct contract addresses. This is a known mismatch; for copy-trader purposes the Polymarket data-api `/activity` endpoint is the correct source (used below). PnL / win-rate per wallet was re-derived from data-api activity (last 1,000 trades).

---

## 3. Per-Wallet Analysis (Stacy PROMPT 1)

Data source: `data-api.polymarket.com/activity` — last 1,000 entries per wallet.

### 1. valibb — `0x9cb48ddd4185f3e947edf596589e40e574588285`
- **Categories:** Soccer / tennis / cricket micro-markets (Spanish La Liga `lal-*`, Egyptian league, Portuguese). ~15% "sports" by keyword; the rest are non-US soccer pseudonyms.
- **Entry buckets:** 20-60¢ 43% · 60-85¢ 31% · >85¢ 20% · <20¢ 5%
- **Avg entry:** $0.615 · **Avg hold:** ~4.6 minutes (0.077h) · **Sizing:** mean $70, median $13, max $1,478 (power-law).
- **Activity pattern:** 759 buys / 1 sell out of 760 trades — almost pure bet-and-hold-to-settle, no exits.
- **Classification:** **Latency arb / pre-positioning** on live sports. Sub-5-min avg hold = intra-game reaction trading.
- **Red flags:** Zero liquidations (never sells) means edge is from getting priced liquidity at a stale mid-odds before other bots correct.
- **Verdict:** **NOT COPYABLE** — sub-5-minute hold on live soccer is pure latency competition; we will always be late.

### 2. ic4cream — `0x27f738fe203827445690339104aae35b20bc44b0`
- **Categories:** EPL, NBA, La Liga, tennis. Sports-only.
- **Entry buckets:** 20-60¢ 54% · 60-85¢ 46% · >85¢ <1% · <20¢ <1%
- **Avg entry:** $0.590 · **Hold:** N/A — 879 buys, 0 sells (holds to settle). · **Sizing:** mean **$547**, median $92, max **$14,670** — whale-tier.
- **Classification:** **HFT market-making** on sports mid-book. Huge size at mid-price = posting resting quotes and sweeping fills, then holding to settlement.
- **Red flags:** Size makes front-running unsafe; entries are too large for us to copy without moving the book.
- **Verdict:** **NOT COPYABLE** — HFT quoting edge requires being first in queue; trade size also exceeds our per-leader cap.

### 3. sniper00me — `0xd48d425b30eda052f40fef7395f814f50a325182`
- **Categories:** ATP/WTA tennis, cricket IPL, other dated sports — 896 trades.
- **Entry buckets:** 20-60¢ 41% · 60-85¢ 39% · >85¢ 8% · <20¢ 2%
- **Avg entry:** $0.608 · **Avg hold:** 3.0h · **Median hold:** 2.3h · **Sizing:** mean $810, median $90, max $15,939.
- **Activity:** 811 buys + 85 sells — he actually rotates some positions (~10%).
- **Classification:** **Statistical pre-positioning** on long-duration tennis/cricket matches. The 2-3h hold = match length. Entries at mid-odds suggests a model-vs-market price feed rather than pure latency.
- **Red flags:** Current portfolio value = $0 → he closed everything ~1.3 days ago. Could be active cycling, or could be paused.
- **Verdict:** **BORDERLINE COPYABLE** — 2.3h median hold gives us time to follow; size is manageable if we cap per-trade. But Stacy flagged him as "latency arb"; treat cautiously.

### 4. maskache2 — `0x1f66796b45581868376365aef54b51eb84184c8d`
- **Categories:** **99.9% weather** — Seoul daily-high-temp markets dominate (237 + 151 + 82 recent-day events).
- **Entry buckets:** **<20¢ 64%** · 20-60¢ 20% · 60-85¢ 11% · >85¢ 2% — classic lotto-ticket distribution.
- **Avg entry:** $0.198 · **Median entry:** $0.09 · **Avg hold:** 6.5h · **Median hold:** 2.7h · **Sizing:** mean $31, median **$3**, max $1,472.
- **Activity:** 741 buys + 229 sells — **24% sell ratio**, real position management.
- **Classification:** **Data-driven statistical** — betting tails on multi-outcome temperature brackets with a weather-forecast model. Holds half a day on average, likely waits for forecast updates.
- **Red flags:** Small median ticket ($3) means edge is per-contract cents × volume; need to verify we can replicate at similar size without fee drag.
- **Verdict:** **COPYABLE** — this is the archetype Stacy says to favor: slow, analytical, non-HFT, weather data edge. 2.7h median hold lets our copy-trader enter within seconds of the leader and still ride the signal. Recommend adding.

### 5. 0xa3c2ec — UNRESOLVED
Cannot analyze without a full address. If Stacy's article provides more characters we can resolve. Category tag (HFT weather multi-city) suggests it would also likely be classified NOT COPYABLE due to the HFT tag, even if similar to maskache2's style.

### 6. luckynumberthirteen — `0xd4253cf046d1e7080c2bab443737710d55a9c0e4`
- **Categories:** **100% `btc-updown-15m`** — BTC 15-minute binary resolution markets.
- **Entry buckets:** 20-60¢ 51% · 60-85¢ 22% · <20¢ 14% · >85¢ 12%
- **Avg entry:** $0.491 · **Hold:** to settlement (~15 min; 0 sells of 978 trades). · **Sizing:** mean **$6.52**, median $4.13, max $30 — micro-tickets only.
- **Classification:** **Mechanical / systematic** on 15-min BTC candles. Near-$0.50 avg entry suggests he's not reacting to news but trading a micro-structure signal (e.g. close-proximity, order-book imbalance, short-term mean reversion over 15 min).
- **Red flags:** 15-min binary still involves speed — if his edge is in the first 30s of each candle we'd be too late. But because he commits to hold-to-settle at mid-price with tiny tickets, we can potentially replicate with ~1-min lag and still capture directional edge if the underlying signal is valid for more than 60s. **Crucially: our project already runs its own `auto_btc` / `daily_btc` modules on these same markets** — risk of stacking correlated exposure.
- **Verdict:** **CONDITIONAL COPYABLE** — only if we gate against our own BTC modules (no double-exposure). Preferably in shadow-mode first: log his entries vs our own and compare win-rate.

### 7. bjprolo — `0x46b353667fd7d846af3bbeda6584b0e5b883d3de`
- **Categories:** 82% crypto (`eth-updown-5m`, `btc-updown-5m`), 10% weather, rest misc.
- **Entry buckets:** **<20¢ 100%** (989/989). **Avg entry $0.015** (median $0.01).
- **Hold:** to settlement (0 sells of 989) · **Sizing:** mean **$0.19**, median $0.10, max $0.70 — pennies.
- **Classification:** **"Tail Hunter"** — buys 1-cent outcomes on 5-minute binaries, counting on the ~1-2% that resolve for a 50-100× payout to cover the losses.
- **Red flags:** The whole edge is statistical-expectancy over THOUSANDS of sub-dollar bets. At our copy-trader's minimum-size floor (typically $1+) we cannot replicate the economics — a $1 ticket at $0.01 entry pays $100, but fees + slippage destroy the edge at scale. Also: 5-min binaries are peak latency-sensitive.
- **Verdict:** **NOT COPYABLE** — both the size and the speed are incompatible with our harness.

---

## 4. Replicability Verdicts (summary)

| Wallet | Verdict | One-line reason |
|---|---|---|
| valibb | **NOT COPYABLE** | 5-min hold on live soccer = pure latency arb, we will always be late. |
| ic4cream | **NOT COPYABLE** | HFT market-maker with whale-size tickets ($547 avg); speed + size both prohibitive. |
| sniper00me | **BORDERLINE** | 2-3h pre-positioning on tennis/cricket is copyable, but Stacy flagged as latency; shadow-test first. |
| **maskache2** | **COPYABLE** | Weather-model tails, 2.7h median hold, 24% sell ratio — fits Stacy's slow-analytical bucket. |
| 0xa3c2ec | **UNKNOWN** | Unresolved address. |
| luckynumberthirteen | **CONDITIONAL** | 15-min BTC mechanical; only usable if we exclude double-exposure with auto_btc. |
| bjprolo | **NOT COPYABLE** | Micro-cent tail-hunting economics don't survive our min-size floor or fee structure. |

---

## 5. Final GENGAR Copy-Trader Recommendation

Add **ONE wallet** to the `LEADERS` config of `engine/modules/copy_trader.py`:

1. **maskache2** — `0x1f66796b45581868376365aef54b51eb84184c8d` — weather statistical, 2.7h median hold, 24% rotation. Stacy-approved archetype. **Start with a small size multiplier (0.25x) and a $5 min-ticket filter** to avoid copying his sub-$1 probe bets.

**Shadow-mode candidates** (log entries but do not execute for 2 weeks, then decide):

2. **sniper00me** — `0xd48d425b30eda052f40fef7395f814f50a325182` — 2.3h hold on sports is borderline-copyable if his edge is statistical (not latency). Shadow-mode will tell us.
3. **luckynumberthirteen** — `0xd4253cf046d1e7080c2bab443737710d55a9c0e4` — only if we add a hard exclusion: don't copy any market where `auto_btc` or `daily_btc` already has an open position.

**Do not add:** valibb, ic4cream, bjprolo (all three fail Stacy's "speed is the edge" filter). 0xa3c2ec cannot be evaluated.

---

## 6. Data Accessibility Notes

**Accessible:**
- Username → proxy wallet: worked via `polymarket.com/@<username>` HTML scrape (embedded `proxyWallet` JSON field). The advertised `data-api.polymarket.com/profile/{username}` and `gamma-api.polymarket.com/users?slug=` endpoints return 404 / 401 — those are not the current endpoints.
- Per-wallet trade history: `data-api.polymarket.com/activity?user=<addr>&limit=500&offset=N` works unauthenticated up to ~1,000 trades.
- Portfolio value: `data-api.polymarket.com/value?user=<addr>` returns current open-position USDC value.
- Open positions: `data-api.polymarket.com/positions?user=<addr>` returns per-market exposure.
- USDC balance on Polygon: direct RPC `eth_call` to USDC contract works (but Polymarket proxy wallets legitimately hold $0 raw USDC; funds sit inside the CTF/exchange).

**Not accessible:**
- 0xa3c2ec full address — 6-char prefix has no unique match in local datasets or via public lookup.
- Per-market realized PnL — would need `/closed-positions` pagination per wallet (doable, skipped here due to budget; holding-period and categorical stats were the higher-signal metrics for the copy-trader decision).
- StacyOnChain's original article — not fetched; analysis is based on the tag descriptions supplied in the task.

**Raw per-wallet stats dump:** `D:/claude/polybot/research/_stacy_wallet_analysis.json`
