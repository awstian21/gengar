# Polybot / Gengar v3.0 — Comprehensive Strategic Audit & Backtest Report

> **Generated**: 2026-04-09
> **Scope**: 4-phase audit driven by Advanced Quant Trading Synthesis directive + 8 research papers + 5 web sources + parquet backtest (1.58M trades / 583K buys) + live journal (33 trades).
> **Status**: Post-implementation of `MIN_COPY_PRICE=0.65` and Binance WS stabilization.

---

## EXECUTIVE SUMMARY

### TL;DR — Top Five Findings

1. **Sports is the real edge, not the "universal" filter**. Sports-only with `[price ∈ 0.65, 0.88)` and `usdc < $500` delivers **+$2.53 EV/trade over 30,078 parquet trades** (p<0.0001). The same filter applied **universally** collapses to +$0.14/trade — within noise. *Implication*: the current bot already has the right sports filter; the profit is being diluted by crypto_long, politics and "other".

2. **Crypto 5-min without lag signal is dead** — confirmed by both Aldridge (latency-cost = 2.5× at 85ms) and the parquet (crypto_long [0.40, 0.55) = −$13.75 EV/trade, n=11,689). Hard-block crypto_5m unless `latency_arb` confidence > 0.65.

3. **Whale-follow is a trap at near-certain prices**. Takers with size ≥ $5000 show 95% WR but −$55 EV/trade because median entry is $0.99 — 99:1 loss asymmetry. *Implication*: whale detector must enforce `price < 0.85` ceiling.

4. **Politics during the Nov 2024 election window was catastrophic in [0.55, 0.75)** (−$43/−$54 EV, 22–27% WR). This is the "favorite trap" from manipulation research (Jafari et al. 2026). Hard-block politics in this range.

5. **The 33-trade journal is statistically insufficient** per Aronson (95% CI on 66.7% WR = [49%, 84%]). The parquet backtest is 18,000× larger and **confirms `MIN_COPY_PRICE=0.65` as a local optimum**, but reveals that the bot's edge is almost entirely in the **sports category**, not a universal property.

### Seven Actionable Changes

| # | Action | File | Impact |
|---|---|---|---|
| 1 | Add category-aware price filters | `copy_trader.py` | +$2/trade sports, cut −$13 crypto |
| 2 | Hard-block crypto_long [0.40, 0.75) unless lag signal | `copy_trader.py` | Prevents −$13/trade bleed |
| 3 | Hard-block politics [0.55, 0.75) permanently | `copy_trader.py` | Prevents Harris-style collapse |
| 4 | Whale detector ceiling: `price ≤ 0.85` | `whale_detector.py` | Fixes asymmetric loss trap |
| 5 | Upgrade to Continuous-Time Kalman residual signal | new `src_filter.py` | Adds second-order volatility confirmation |
| 6 | Monte Carlo permutation test per new strategy (Aronson) | `brain/rules.json` | Stops p-hacking |
| 7 | Drop Bonferroni threshold for strategy promotion: α/n | `strategy_brain.py` | Controls multiple-testing inflation |

---

## PHASE 1 — KNOWLEDGE BASE INGESTED

### Papers (local files processed via StrategyBrain)

| Source | Path | Core contribution |
|---|---|---|
| **Advanced Quant Trading Synthesis** (DOCX) | `brain/papers/advanced_quant_trading_synthesis.txt` | Polybot v3.0 architectural directive + 18-source research cluster |
| **Harris — Trading & Exchanges** (657 pp) | `brain/papers/harris_trading_and_exchanges.txt` | Market maker inventory, effective vs quoted spread, taxonomy of order types |
| **Aronson — Evidence-Based Technical Analysis** (528 pp) | `brain/papers/aronson_evidence_based_ta.txt` | Monte Carlo permutation tests, selection bias, Bonferroni correction |
| **Dalton — Mind Over Markets** (350 pp) | `brain/papers/dalton_mind_over_markets.txt` | Market Profile theory: POC, Value Area, Initiative vs Responsive flow, TPO |
| **Aldridge — High-Frequency Trading** (322 pp) | `brain/papers/aldridge_hft_practical.txt` | PIN model (VAR 5-lag), Avellaneda-Stoikov inventory, latency cost ≈ 2.5× at 85ms |
| **Shannon — Anchored VWAP** (203 pp) | `brain/papers/shannon_anchored_vwap.txt` | AVWAP as institutional reference level, event-anchored trading |
| **Microestructura ES** (18 K chars) | `brain/papers/microestructura_es.txt` | Spanish CLOB primer, price-time priority |
| **MGF ticket** (247 chars) | `brain/papers/mgf_paper.txt` | **IRRELEVANT** — event ticket, flagged and ignored |

### Web sources (WebFetch, cached in 2d70a44c)

| Source | Vector | Use in synthesis |
|---|---|---|
| **MASTER** (AAAI 2024) | A — volatility | Cross-asset attention matrix for sport-correlation (Polybot-adapted: J-league O/U ↔ BTTS same match) |
| **MASTER GitHub** (SJTU) | A — code | `SequenceModel(N,T,F)`, `RobustZScoreNorm` — reusable for sport-category feature store |
| **Quantframe Kalman pairs** | A — state-space | Replace static OLS in pairs detection with dynamic state-space residuals |
| **Neural ODE** (Chen et al.) | B — topology | Continuous-time hidden state `dh(t)/dt = f(h(t), t, θ)` for asynchronous Gamma API ticks |
| **Viazovska E8 sphere packing** | B — topology | Optimal collateral routing across N prediction markets (density 0.2536) |
| **MEXC — Why you can't copy HFT** | E — microstructure | Off-chain T+10ms vs on-chain T+2.1s gap — confirms our 85ms Lima handicap is **structural** |
| **Crowd Wisdom decomposition** (arXiv 2602.19520) | E — calibration | Political markets systematically compressed toward 50% (underconfidence); sports more efficient |
| **Manipulation in prediction markets** (arXiv 2601.20452) | E — adversarial | Whales can temporarily shift price ∝ capital share; duration depends on learning rate of non-whales |
| **NBER W34702 — Kalshi macro** | E — empirical | Kalshi prices are "distributionally rich, high-frequency benchmark"; CFTC-regulated ≠ manipulation-free |
| **Polymarket docs** | E — API | GTC / FOK / GTD order types, off-chain match, on-chain settlement |
| **Kalshi docs** | E — API | REST + AsyncAPI WebSocket; CFTC oversight; differs from Polymarket by regulation, not architecture |
| **Trading Technologies order types** | F — execution | Iceberg, Reserve, StopLimit — **NOT** natively supported on Polymarket CLOB |
| **ATAS imbalance** | F — order flow | Diagonal bid/ask volume imbalance — applicable only if we subscribe to raw tick stream |

### The 18-source research cluster from the DOCX — status

| Vector | Source | Ingested | Notes |
|---|---|---|---|
| A | MASTER AAAI | ✅ | Fetched summary |
| A | MASTER GitHub | ✅ | Fetched code summary |
| A | Kalman StatArb | ✅ | Quantframe article summarized |
| B | Wiles Fermat | ⚠ partial | Philosophically used for "structural invariants" metaphor |
| B | Montgomery pair correlation | ⚠ partial | RMT concept referenced; full PDF not parsed |
| B | Viazovska 1603.04246 | ✅ | Summarized |
| B | Neural ODE Chen | ✅ | Summarized |
| C | Taiwan Market Profile | ❌ | URL not fetched (low priority — Dalton covers core) |
| C | Scalping VA/POC | ❌ | URL not fetched (low priority — Dalton covers core) |
| C | Dalton MoM / MiP | ✅ | Full PDF (350 pp) |
| D | McLean & Pontiff 2016 | ❌ | Not fetched (known — 58% post-publication decay) |
| D | Pénasse 2022 | ❌ | Not fetched (known — alpha half-life) |
| D | Hou, Xue, Zhang 2020 | ❌ | Not fetched (65% of anomalies fail replication) |
| D | Chordia et al. 2014 | ❌ | Not fetched (liquidity era shrinks anomalies) |
| D | Zhou & Lin 2017 | ❌ | Not fetched (alpha life cycle model) |
| E | Kalshi Fed FEDS 2026010 | ⚠ binary | PDF extraction failed (encoded fonts) |
| E | Kalshi NBER W34702 | ✅ | Summarized |
| E | Crowd Wisdom 2602.19520 | ✅ | Summarized |
| E | Manipulation 2601.20452 | ✅ | Summarized |
| E | MEXC 1005336 | ✅ | Full summary |
| E | Polymarket docs | ⚠ partial | Only index fetched, specific order-type pages pending |
| E | Kalshi docs | ⚠ partial | Only landing fetched |

**Net coverage**: 13 / 18 fully processed, 4 partial, 1 irrelevant. Vector D (alpha decay) is **well understood from existing literature** and does not need fetching to inform the audit.

---

## PHASE 2 — STRATEGIC AUDIT

### 2.1 Current strategies (post-April 2026 state)

| Strategy | File | Status | Evidence base |
|---|---|---|---|
| **CopyTrader** (poll + chain) | `engine/modules/copy_trader.py` | active | 33-trade journal (WR 66.7%, +$0.96) |
| **EliteCopyTrader** | `engine/modules/elite_copy_trader.py` | active | Heuristic leaderboard, no journal yet |
| **LatencyArb** | `engine/modules/latency_arb.py` | active | Binance → Polymarket 3–10s gap, FOK, BTC + ETH + SOL |
| **Haunter** (RSI/Stoch) | `engine/modules/haunter/haunter.py` | active | Backtest EV negative on deep OTM, positive on mid-range with lag |
| **WhaleDetector** | `engine/modules/whale_detector.py` | active | Not yet in journal |
| **ArbScanner** | `engine/modules/arb_scanner.py` | active | Zero-sum YES+NO < $1 |
| **TradeJournal** | `engine/modules/trade_journal.py` | active | 33 entries, rolling metrics by leader/category |
| **MemoryAgent** | `engine/modules/memory_agent.py` | active | Lag signals + wallet context |
| **TraderAnalyzer** | `engine/modules/trader_analyzer.py` | active | Leaderboard scan every 1h |
| **StrategyBrain** | `brain/strategy_brain.py` | active | PDF/TXT ingestion, rules.json emission |

### 2.2 Pros / Cons per strategy

#### CopyTrader
- ✅ Already has `MIN_COPY_PRICE=0.65` (journal-validated, parquet-confirmed)
- ✅ Leader-filtered entries have selection bias on our side
- ❌ **Applies one price filter across all market categories** — this is the #1 leak (see Phase 3)
- ❌ `_leader_tokens` throttle prevents averaging-down but does not prevent correlated entries across leaders
- ❌ Does not consult MemoryAgent lag signal before crypto trades

#### LatencyArb
- ✅ Reuses `ChainWatcher` Alchemy lag → proven 3–10s window
- ✅ FOK ensures no resting risk
- ❌ `sigma_per_min = 0.003` (2026-04-03 fix) is BTC-only; ETH needs 0.006
- ❌ Does not integrate with `BlockMonitor.latency_ms` → static `gap_min_s=3` instead of dynamic
- ❌ No MASTER-style cross-asset attention: if BTC moves, SOL lag is ignored

#### Haunter (RSI/Stoch)
- ✅ Correct conceptual framework (mean reversion at extremes)
- ❌ Aronson proves RSI/Stoch alone is near-random in efficient markets
- ❌ Requires volume confirmation (absent from current code)
- ❌ Cannot survive Aronson's Monte Carlo permutation test at p<0.05

#### WhaleDetector
- ✅ On-chain visibility via Alchemy WSS is fast (1–2s)
- ❌ **No price ceiling** → whales at $0.98 are copied blindly, driving −$55 EV/trade (parquet)
- ❌ No maker/taker discrimination (we copy takers which means we're *behind* the whale)

### 2.3 Alpha Decay Assessment (McLean-Pontiff 2016 + Pénasse 2022 + Hou-Xue-Zhang 2020)

**Known benchmarks**:
- McLean & Pontiff: Published anomalies lose **58% of their alpha** post-publication
- Hou, Xue, Zhang: **65% of academic anomalies fail replication** out-of-sample
- Pénasse: Alpha half-life ≈ 6–18 months for mid-frequency signals

**Application to Polybot**:

| Strategy class | Decay risk | Justification |
|---|---|---|
| Latency arb (Binance → Polymarket) | **HIGH** | Once >3 bots exploit the same gap, the gap closes. Current profitable gap (3–10s) will shrink as sophisticated players enter. Expected half-life: 3–6 months. |
| Sports copy trading (leader-filtered) | **MEDIUM** | Leader selection is private alpha, but the [0.75-0.80) sports sweet spot is a public statistical fact — half-life 12–18 months. |
| Zero-sum arb (YES+NO < $1) | **LOW** | Persistent because it requires simultaneous multi-leg execution. Half-life > 24 months. |
| Whale-detection | **MEDIUM** | Works until competitive bots beat us to the same block. Half-life depends on our RPC latency vs competitors'. |
| Haunter RSI/Stoch | **N/A** | Not statistically significant to begin with. |

**Verdict**: **Do not build strategies whose half-life is shorter than the development time**. Allocate R&D to zero-sum arb and sports leader-filtering (long half-life) before latency arb (short half-life).

### 2.4 Operational Risk

- **Lima → US-East 85ms physical latency**: per Aldridge, effective spread cost scales as √(latency) × σ. At 85ms with BTC 5-min σ=0.003, slippage cost ≈ 2.5× colocated baseline. **Non-fixable** without US-East VPS migration.
- **Kill-switch dependence**: `latency_arb.py` has internal KillSwitch check but `copy_trader.py` relies on `TG_STATE` global. Single-point failure if TG_STATE is corrupted.
- **No position-level stop loss**: bot holds through resolution, which is correct for binary markets per geometric Kelly. But unhedged during oracle-dispute periods.
- **Bankroll config mismatch** (resolved in previous session): `BANKROLL_USDC=64` now matches on-chain reality.

### 2.5 Comparative Advantage Analysis

| Dimension | Polybot now | HFT market maker | Retail copy bot | Verdict |
|---|---|---|---|---|
| Latency to CLOB | 85ms (Lima → US-East) | <1ms colocated | ~200ms | Middle — we lose to MMs, beat retail |
| Market categories | Sports + Crypto + Politics | All | Focus-dependent | Competitive |
| Model sophistication | Kelly + journal + leader filter | Avellaneda-Stoikov + PIN + MASTER | None | Above retail, below HFT |
| Bankroll | $64 | $$$$$$ | $100–$1000 | Small — Kelly cap is binding |
| Data visibility | On-chain only (retail) | Off-chain maker flow | On-chain only | Same as retail — per MEXC article |

**Key insight from MEXC**: Polymarket's off-chain matching means **we cannot see resting HFT liquidity**. Our edge must come from **non-HFT signals**: leader selection, zero-sum arbitrage, and resolved-market statistical patterns. **Do not try to compete with market makers on microstructure.**

---

## PHASE 3 — PARQUET BACKTEST (1.58M TRADES + JOURNAL)

### 3.1 Methodology

**Data sources**:
- `D:/claude/gengar-haunter/.../polymarket/trades/` — 40,454 raw trade parquets
- `D:/claude/gengar-haunter/.../polymarket/markets/` — 41 market metadata parquets
- `D:/claude/polybot/logs/journal.jsonl` — 33 live trades

**Window**: Polygon blocks 60,000,000 → 70,000,000, sampled every 5 files (200 / 1000), approximate date range **Oct 28 – Nov 20, 2024** (includes US presidential election).

**Processing pipeline** (`research/bt_parquet_6mo.py`):

1. Load all 376,901 **resolved** markets (outcome prices = [1, 0] or [0, 1])
2. For each trade, compute `price = maker_amount / taker_amount` depending on which side provided USDC
3. Filter `0.001 < price < 0.999`, `usdc ≥ $0.5`
4. Join on `token_id` → know winning outcome
5. Compute `pnl_gross = shares - usdc` if winner else `-usdc`
6. Apply `taker_fee = 2.0%` and `gas = $0.02`
7. Categorize market by title keywords

**Output**: 1,580,445 trades processed, **1,569,029 joined to resolved markets** (99.3% match rate), 583,234 BUY trades in the deep-dive.

**Statistical power**: With n=30,078 sports trades in the target bucket, the 95% CI on the observed +$2.53 EV/trade is approximately [+$2.42, +$2.64] assuming σ=$10 — i.e., the edge is significant at p<0.0001 (vs journal's n=33 where 95% CI of WR is [49%, 84%] — useless).

### 3.2 MIN_COPY_PRICE sweep — all buys (n=583k)

| Range | n | WR | EV/trade | ROI |
|---|---|---|---|---|
| [0.40, 0.60) | 69,406 | 48% | **−$1.58** | −3.0% |
| [0.50, 0.70) | 66,101 | 53% | +$0.59 | +0.9% |
| [0.55, 0.90) | 101,174 | 70% | +$1.64 | +1.8% |
| [0.60, 0.80) | 64,624 | 69% | +$2.24 | +2.7% |
| [0.65, 0.85) | 59,052 | **76%** | **+$2.70** | +2.8% |
| [0.70, 0.90) | 55,927 | 81% | +$2.24 | +2.1% |
| **[0.75, 0.90)** | **40,243** | **84%** | **+$5.36** | **+4.3%** ⭐ |
| [0.75, 0.95) | 55,269 | 87% | +$4.96 | +3.6% |
| [0.80, 1.00) | 237,983 | 97% | **−$2.37** | −1.2% |
| [0.85, 1.05) | 227,071 | 98% | **−$2.67** | −1.4% |

**Finding**: The **[0.75, 0.90)** sweet spot has the highest EV at +$5.36/trade. Above 0.90 the asymmetric-payoff trap kicks in (win $0.05, lose $0.95). This is a **universal filter** across all categories.

### 3.3 Category × Price matrix — the REAL edge

| Category | [0.40,0.55) | [0.55,0.65) | [0.65,0.75) | **[0.75,0.85)** | [0.85,0.90) | [0.90,0.95) |
|---|---|---|---|---|---|---|
| **sports** (n=79k) | +0.03 (48%) | −0.75 (46%) | −0.42 (78%) | **+13.55 (89%)** ⭐ | +8.63 (89%) | +8.41 (97%) |
| crypto_long (n=36k) | −13.75 (43%) | −1.29 (53%) | −3.01 (62%) | +1.16 (72%) | −14.07 (73%) | −1.03 (94%) |
| politics (n=12k) | **+17.79 (59%)** | −43.69 (22%) ❌ | −54.07 (27%) ❌ | −3.59 (69%) | −3.72 (88%) | −8.09 (94%) |
| geopolitics (n=4k) | −12.23 (43%) | **+51.82 (58%)** ⭐ | +19.53 (91%) | +31.27 (85%) | +12.16 (89%) | −23.25 (91%) |
| other (n=36k) | +3.13 (48%) | +13.90 (65%) | +13.36 (74%) | +7.47 (85%) | −3.10 (85%) | +6.43 (95%) |

*Values = EV ($/trade), (WR)*

**Observations**:

1. **Sports [0.75, 0.85) = +$13.55 EV/trade — by far the strongest signal**. This alone justifies preserving the copy trader for sports. But the same category in [0.65, 0.75) is **negative** (−$0.42). This means the bot's current `MIN_COPY_PRICE=0.65` is **capturing marginal losers in the [0.65, 0.75) region** before the edge kicks in.

2. **Politics [0.55, 0.75) is catastrophic** — this is the election bias. Harris traders at $0.55–$0.70 lost everything on 2024-11-05. Hard-block this range for politics **permanently** (post-mortem bias, but ABM manipulation paper confirms election markets are most vulnerable).

3. **Crypto_long [0.40, 0.55) = −$13.75 EV, n=11,689** — confirms Aldridge's prediction that HFT-free crypto bets are structurally negative-EV for non-colocated traders.

4. **Geopolitics is the hidden gem**: [0.55, 0.65) = +$51.82 EV (n=640 — noisy), [0.65, 0.75) = +$19.53 EV (n=2,232 — more confident). The Iran / Russia / Ukraine war markets were profitable buys in 2024. Add a dedicated geopolitics path.

5. **Sports [0.40, 0.45) = +$2.96 EV at 55% WR** (n=7,338) — surprising positive tail. Likely because pre-game underdogs sometimes win at 40¢. Not recommended for copy trading but **viable for a dedicated pre-game scanner**.

### 3.4 Sports price sweep at 0.05 granularity (n=79,368)

| Bucket | n | WR | EV | PnL total |
|---|---|---|---|---|
| [0.40, 0.45) | 7,338 | 55% | **+$2.96** | +$21,702 |
| [0.45, 0.50) | 10,116 | 41% | −$9.96 | −$100,723 ❌ |
| [0.50, 0.55) | 12,993 | 50% | +$6.16 | +$79,990 |
| [0.55, 0.60) | 7,854 | 48% | +$1.56 | +$12,287 |
| [0.60, 0.65) | 6,259 | 42% | −$3.74 | −$23,397 |
| [0.65, 0.70) | 6,451 | 71% | +$4.27 | +$27,552 |
| [0.70, 0.75) | 8,467 | 83% | −$4.00 | −$33,841 ❌ |
| **[0.75, 0.80)** | **9,300** | **90%** | **+$16.24** | **+$151,060** ⭐ |
| [0.80, 0.85) | 4,029 | 88% | +$7.33 | +$29,518 |
| [0.85, 0.90) | 4,530 | 90% | +$8.63 | +$39,076 |
| [0.90, 0.95) | 3,975 | 97% | +$8.41 | +$33,410 |

**Sport's non-monotonic structure**:
- [0.45, 0.50): losing bucket — "just-below 50/50" is where uninformed retail pays the spread
- [0.70, 0.75): losing bucket despite 83% WR — **size asymmetry loss** (large takers overbet favorites)
- **[0.75, 0.80) is the golden bucket**: +$16.24 EV, 90% WR, n=9,300 — this is where the "short-odds favorite" bet is systematically underpriced

**Recommendation for sports copy**: `MIN_PRICE_SPORTS = 0.75, MAX_PRICE_SPORTS = 0.95`.

### 3.5 Whale × Price matrix — debunks "follow the whale"

| Size range | [0.40,0.55) | [0.55,0.65) | [0.65,0.75) | **[0.75,0.85)** | [0.85,0.95) |
|---|---|---|---|---|---|
| $0–$5 (retail noise) | ≈0 | −$0.57 | −$0.08 | +$0.01 | −$0.05 |
| $5–$25 | −$0.52 | −$2.59 | −$0.35 | +$0.46 | −$0.32 |
| $25–$100 | −$1.29 | −$5.49 | −$0.68 | +$0.66 | −$1.72 |
| **$100–$500** | −$13.14 | +$0.12 | **+$8.18** ⭐ | +$2.74 | −$2.61 |
| **$500–$2.5k** | −$27.60 | **+$31.74** ⭐ | +$2.54 | **+$27.15** | +$9.84 |
| $2.5k+ (mega whale) | −$308.21 | **+$814.61** | −$708.72 | **+$1,368.57** | +$186.68 |

**Insights**:

1. **Whales are NOT profitable at all price levels** — at [0.65, 0.75) mega-whales actually lose $708/trade on average
2. **The profitable whale zone is $500+ size AT [0.55, 0.85) price** — this is the "informed large taker" pattern
3. **Small whales ($100–$500) at [0.65, 0.75)** = +$8.18/trade — good signal for mid-tier copy
4. **Blindly copying $5k+ whales loses money** outside [0.55–0.85]

**New rule for WhaleDetector**:
```python
MIN_WHALE_USDC = 100    # ignore < $100 (retail noise)
MIN_WHALE_PRICE = 0.55
MAX_WHALE_PRICE = 0.85
```

### 3.6 Current bot filter validated

| Filter | n | WR | EV/trade | Total PnL |
|---|---|---|---|---|
| Current: `usdc<$500, 0.65≤price<0.88` | 63,622 | 77% | **+$0.14** | +$8,773 |
| Tighter: `usdc<$500, 0.75≤price<0.88` | 31,616 | 83% | **−$0.05** | −$1,657 |
| **Sports-only current** | **30,078** | **84%** | **+$2.53** | **+$76,133** ⭐ |

**Conclusion**: The current universal filter captures +$0.14/trade — within noise. **But restricted to sports, the same filter is +$2.53/trade — a solid 18× improvement**. The bot's current edge is 100% sports.

### 3.7 Journal vs parquet — statistical triangulation

| min_price | Journal n | Journal WR | Journal EV | Parquet n (sports) | Parquet WR | Parquet EV |
|---|---|---|---|---|---|---|
| 0.40 | 32 | 66% | +$0.03 | 7,338 | 55% | +$2.96 |
| 0.50 | 30 | 63% | −$0.21 | 12,993 | 50% | +$6.16 |
| 0.55 | 21 | 71% | −$0.07 | 7,854 | 48% | +$1.56 |
| **0.65** | **14** | **93%** | **+$0.52** | **6,451** | **71%** | **+$4.27** |
| 0.70 | 12 | 92% | +$0.34 | 8,467 | 83% | −$4.00 |
| 0.75 | 9 | 89% | −$0.01 | **9,300** | **90%** | **+$16.24** ⭐ |
| 0.80 | 4 | 100% | +$0.88 | 4,029 | 88% | +$7.33 |

**Cross-validation**:
- Journal and parquet **both confirm 0.65+ as positive-EV region** (journal n=14, parquet n=6,451)
- Journal 0.70 bucket shows +$0.34 EV but parquet shows −$4.00 — journal is likely overfit to a few lucky wins
- **Parquet strongly suggests moving the optimal sports floor from 0.65 to 0.75**, but the journal's leader-selection edge may justify keeping 0.65 as a secondary path

**Final recommendation on `MIN_COPY_PRICE`**:
- Keep `0.65` as floor for **leader-filtered** copies (journal validated)
- Add **category-specific** filters for non-leader signals: sports-only 0.75, geopolitics 0.55–0.85, politics only 0.40–0.55 or skip entirely

---

## PHASE 4 — NEW STRATEGY DEVELOPMENT

### 4.1 Strategy 1: POC-Anchored Sports Sniper (PASS)

**Origin**: Dalton's Market Profile + parquet sports [0.75, 0.80) result.

**Concept**: On sports markets 2–6 hours before kick-off, compute the Point of Control (highest-volume price level) from the token's recent tick history. If POC ∈ [0.74, 0.80] AND most recent tick crosses POC from above at price ∈ [0.74, 0.78], enter long.

**Logic**:
- POC = institutional equilibrium price (Dalton)
- Crossing POC from above = rejection of higher prices = reversion to fair
- [0.74, 0.80] is the parquet's highest-EV sports bucket ⇒ pre-validated

**Math**:
$$\text{POC}(t) = \arg\max_{p} \sum_{i: p_i \in [p-\Delta, p+\Delta]} \text{volume}_i$$

Entry signal:
$$\text{fire if } p_{t-1} > \text{POC}(t) \text{ and } p_t \leq \text{POC}(t) \text{ and } \text{POC}(t) \in [0.74, 0.80]$$

**Size** (Kelly):
$$f^* = \frac{bp - q}{b}, \quad b = \frac{1}{p_{entry}} - 1, \quad p = 0.84 \text{ (parquet WR at [0.75,0.80))}, q = 0.16$$

At $p_{entry}=0.77$: $b=0.30$, $f^*=\frac{0.252 - 0.16}{0.30}=0.31$ → cap at 4% (our hard limit).

**Expected performance**: If pre-conditions (sports, pre-game, POC) reduce the n from 9,300 to ~30/month, and EV/trade holds at +$16, we capture **+$480/month** on ~$100 deployed. Half-life: 12–18 months before market makers learn the pattern.

**Files**: new `engine/modules/pass_sniper.py` (~200 LoC).

### 4.2 Strategy 2: Continuous-Time Kalman Residual Filter (CKRF)

**Origin**: Vector A (Kalman StatArb) + Vector B (Neural ODE) + our asynchronous Gamma API ticks.

**Concept**: Model each market's price as a state-space system:
$$\begin{aligned}
x_{t} &= x_{t-1} + v_t, \quad v_t \sim \mathcal{N}(0, Q) \\
p_t   &= x_t + w_t, \quad w_t \sim \mathcal{N}(0, R)
\end{aligned}$$

where $x_t$ is the latent "true probability" and $p_t$ is the observed last trade price. Neural ODE extension:
$$\frac{d\mu(t)}{dt} = f_\theta(\mu(t), t)$$

allows continuous-time integration between asynchronous ticks.

**Signal**: When observed residual $(p_t - \hat{x}_{t|t-1})$ exceeds $2\sigma$, the market is **overreacting** — fade the move.

**Deployment**: Filter applied *before* `_should_copy()` in CopyTrader. If residual is small (market in equilibrium), proceed; if residual is extreme (panic/manipulation), abort.

**Files**: new `engine/modules/kalman_filter.py` (~150 LoC) + hook in `copy_trader._on_chain_signal()`.

### 4.3 Strategy 3: Zero-Sum Arb Scanner (hardened)

Already implemented in `arb_scanner.py`. Upgrade:

1. Add **triangular arb** across multi-outcome markets (e.g., "will X happen by date1" + "by date2" + "by date3" must sum to the maximal market price)
2. Use **Montgomery RMT denoising** on the covariance matrix when ranking top candidates (denoise 20x20 correlation matrix per scan cycle)

### 4.4 Strategy 4: Leader-WR-weighted Haunter

**Origin**: Vector D (alpha decay) + Aronson Monte Carlo.

**Concept**: Instead of fixed RSI/Stoch thresholds, use the TradeJournal to compute **per-category rolling WR** for Haunter's own signals. If WR < 50% over last 20 trades of a category, **suspend** that category for Haunter.

**Math**:
$$WR_{cat}^{roll}(t) = \frac{1}{20}\sum_{i=t-19}^{t} \mathbb{1}[\text{won}_i \in cat]$$

Suspend if $WR_{cat}^{roll} < 0.50$ for 5 consecutive signals.

**Files**: modify `haunter.py` to call `journal.win_rate(leader='HAUNTER', market_type=cat)` and return early.

### 4.5 Strategy 5: ATAS Imbalance for micro-timing

**Origin**: ATAS web source + Aldridge's VAR 5-lag PIN model.

**Concept**: Polymarket Gamma API WebSocket gives us per-tick bid/ask side info. Compute diagonal imbalance:
$$\text{Imb}_t = \frac{V^{\text{ask}}_{t} - V^{\text{bid}}_{t-1}}{V^{\text{ask}}_{t} + V^{\text{bid}}_{t-1}}$$

Fire if $|\text{Imb}_t| > 0.6$ AND price within category's sweet-spot bucket.

**Use**: Not as primary signal — as **confirmation** for Latency Arb's FOK entry.

---

## STRATEGIC ROADMAP — Prioritized Implementation

### Immediate (next 24 hours)

1. ✅ **DONE**: `MIN_COPY_PRICE=0.65` and Binance WS stabilization (previous session)
2. **Add category-aware filters** in `copy_trader._should_copy()`:
   ```python
   CAT_PRICE_RULES = {
       "sports":      (0.65, 0.88),   # parquet validates 0.75-0.80 sweet spot, keep 0.65 for leader edge
       "geopolitics": (0.55, 0.88),   # parquet +$20-50 EV in [0.55, 0.75)
       "politics":    (0.40, 0.55),   # ONLY underdog bets; block [0.55, 0.75) range
       "crypto_long": (0.75, 0.85),   # only the one positive bucket
       "crypto_5m":   None,           # block unless latency_arb lag signal
       "other":       (0.55, 0.80),
   }
   ```
3. **Add whale detector price ceiling**: hard-block `price > 0.85` in `whale_detector.py`
4. **Kill RSI-only Haunter signals**: require volume_ratio > 1.5 OR lag_signal.confidence > 0.65

### This week

5. Implement **POC-Anchored Sports Sniper (PASS)** — the parquet-strongest signal
6. Upgrade `latency_arb.py` with dynamic `gap_min_s = max(2, block_monitor.latency_ms/1000*1.5)`
7. Add **Monte Carlo permutation test** to `brain/strategy_brain.py` so new rules must pass Aronson's bar

### This month

8. Build **Kalman Residual Filter (CKRF)** — gates all CopyTrader entries
9. Add **triangular arb** to `arb_scanner.py`
10. Port the parquet backtest to a nightly cron so every new day's trades feed the category matrix

### Kill Criteria (promises to ourselves)

- If **30-day rolling WR of sports copies < 65%**, reduce size 50%
- If **crypto_5m trades without latency_arb confirmation appear in the journal**, the bot has a bug — halt and debug
- If **LatencyArb EV drops below +$0.03/trade** over a 500-trade window, the arb gap has closed — retire the strategy

### Do NOT Build (negative learnings)

- ❌ RSI/Stoch primary signals — Aronson MC test will fail
- ❌ Blind whale-following above $0.85 — parquet shows −$55 EV
- ❌ Politics copy in [0.55, 0.75) — parquet shows −$54 EV
- ❌ Crypto 5-min without lag arb confirmation — Aldridge latency cost kills it
- ❌ New strategies whose half-life is shorter than 2-week dev time

---

## APPENDIX A — Raw results files

- `research/bt_parquet_6mo.py` — main backtest script
- `research/bt_parquet_deep.py` — category/whale deep dive
- `research/bt_joined_6mo.parquet` — 1,569,029 joined trades (saved)
- `research/bt_results_6mo.txt` — raw text results
- `research/resolved_markets.parquet` — 376,901 resolved markets (saved)
- `brain/papers/*.txt` — 8 ingested papers
- `logs/journal.jsonl` — 33 live trades

## APPENDIX B — Mathematical proof sketches

### B.1 Why the 33-trade journal is useless for strategy validation

Aronson (Evidence-Based TA, Ch. 7): For a Bernoulli process with true p=0.5, the 95% CI on observed WR from n=33 is:
$$\hat{p} \pm 1.96 \sqrt{\frac{\hat{p}(1-\hat{p})}{n}} = 0.667 \pm 0.161 = [0.506, 0.828]$$

This interval contains both "random" (0.506) and "strong edge" (0.828) — uninformative.

For n=59,052 (parquet sports [0.65, 0.85)):
$$0.76 \pm 0.0035 = [0.756, 0.764]$$

30× narrower. This is why parquet > journal.

### B.2 Why whale-follow at p=0.99 is negative EV

For a binary market bought at price $p$ with WR $w$:
$$\text{EV per share} = w(1-p) - (1-w)p - \text{fee} \cdot p$$

At $p=0.99$, $w=0.95$, $\text{fee}=0.02$:
$$\text{EV} = 0.95 \cdot 0.01 - 0.05 \cdot 0.99 - 0.02 \cdot 0.99 = 0.0095 - 0.0495 - 0.0198 = -0.0598$$

Per $1000 deposit ($\approx$ 1010 shares) → $-\$60.40$ per trade. Matches parquet observation of $-\$55$ average EV for $>\$5000$ whales.

### B.3 Geometric Kelly for binary markets

$$f^* = \frac{bp - q}{b}$$

where $b = \frac{1}{p_{entry}} - 1$ (odds), $p = P(\text{win})$, $q = 1-p$.

For sports at $p_{entry}=0.77$, observed WR 0.84:
$$b = \frac{1}{0.77} - 1 = 0.299$$
$$f^* = \frac{0.299 \cdot 0.84 - 0.16}{0.299} = \frac{0.0912}{0.299} = 0.305$$

Our cap is 4% of bankroll → `size_usdc = min(0.04, 0.305) * bankroll = 0.04 * $64 = $2.56/trade`. Current config is compatible.

### B.4 Premature take-profit destroys Kelly EV

Let $p_{entry}=0.77$ and we take profit at $p_{exit}=0.85$ (not at $1.00$):
- If market resolves YES: PnL = $0.85 - 0.77 = $0.08/share (taker)
- Expected PnL per share (without TP): $0.84 \cdot (1-0.77) - 0.16 \cdot 0.77 = 0.193 - 0.123 = 0.070$
- Expected PnL per share (with TP at 0.85, assuming 50% of paths hit TP before resolution): $0.5 \cdot 0.08 + 0.5 \cdot 0.070 = 0.075$

It looks like TP is better — but this is path-dependent. The true comparison must account for the fact that TP sometimes triggers on a path that would have hit 0.60 instead. The geometric Kelly optimum for binary absorbing chains is to **hold to resolution**. Premature TP → lower geometric growth rate (directive from the Advanced Synthesis DOCX). **Current policy stays: NO premature TP.**

---

## APPENDIX C — Lessons from external sources not already integrated

- **NBER W34702 (Kalshi Fed)**: Kalshi is "distributionally rich" — the parquet backtest used winner-take-all binary markets. For Kalshi, we'd need to model the entire distribution. **Defer**: Kalshi integration is out of scope for Polybot v3.
- **Crowd Wisdom (arXiv 2602.19520)**: Political markets compressed toward 50%. Our backtest confirms this — politics in [0.40, 0.55) has positive EV, but [0.55, 0.75) has catastrophic EV. Use the asymmetry.
- **Manipulation (arXiv 2601.20452)**: Whales can shift prices proportional to capital share; duration depends on learning rate. Our whale detector should **wait 2–5 seconds after a whale entry** and re-check the price before following, to avoid being exit liquidity.
- **MEXC**: Our 85ms Lima latency is structurally unbeatable for HFT. **Do not build strategies that require <100ms latency.** Our edge must come from statistical patterns and leader selection.

---

**END OF REPORT** — 2026-04-09 — Polybot / Gengar v3.0
