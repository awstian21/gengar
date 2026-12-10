# GENGAR OS | Quantitative Prediction Market Engine

**Institutional-grade trading system for Polymarket (Polygon).**

Gengar OS is a high-performance, mathematically rigorous execution engine designed to extract positive Expected Value (+EV) from decentralized prediction markets. Built on an async Python core with 10+ strategy modules, a second brain for learning, and a cyberpunk Next.js terminal dashboard.

> We don't trade on gut feelings. We trade on probability, Z-statistics, and the Kelly Criterion.

---

## System Architecture

```
                       GENGAR OS — High-Level Architecture

  +------------------+     +------------------+     +------------------+
  |  BRAIN (Python)  |     |  ENGINE (Python)  |     |  DASHBOARD       |
  |  strategy_brain  |     |  10+ async modules|     |  Next.js 14      |
  |  research_bot    |<--->|  copy_trader      |<--->|  Matrix UI       |
  |  knowledge.json  |     |  latency_arb      |     |  Gamification    |
  |  papers/         |     |  whale_detector   |     |  Real-time WS    |
  |  rules.json      |     |  arb_scanner      |     |  Trophy Room     |
  +------------------+     |  haunter          |     +------------------+
                           |  auto_btc         |
                           |  pattern_trader   |
                           |  elite_copy       |
                           |  kelly_engine     |
                           |  trade_journal    |
                           +--------+---------+
                                    |
  +------------------+     +--------+---------+     +------------------+
  |  CORE            |     |  BLOCKCHAIN       |     |  MONITORING      |
  |  config.py       |     |  Polygon WSS     |     |  Telegram Bot    |
  |  block_monitor   |     |  Alchemy RPC     |     |  WS Broadcaster  |
  |  live_bankroll   |     |  CTF Exchange    |     |  Engine Logs     |
  |  event_bus       |     |  CLOB API        |     |  Journal JSONL   |
  +------------------+     +------------------+     +------------------+
```

---

## Strategy Modules (engine/modules/)

### 1. copy_trader.py — Leader Copy Trading
**What it does:** Monitors 6 elite Polymarket traders via the Data API and on-chain events. When a leader buys, GENGAR evaluates the trade through 4 filter layers and replicates it if all pass.

**Key filters:**
- Price band: only copy when leader's entry is $0.65-$0.92 (backtest-validated)
- Per-trade max: 5% of copy budget ($2.00 cap)
- Max 1 position per leader (no averaging down)
- Max 5 open positions globally, max 3 per market type
- Drawdown pause at -20% session PnL
- Consecutive loss decay (reduces size after 3 losses in a row)
- Market type filter: crypto_5m requires lag signal confirmation

**Current win rate:** 65.4% (26 trades, journal.jsonl)
**Capital allocation:** $3.50 per leader, 10% hard reserve

### 2. latency_arb.py — CEX-Oracle Latency Arbitrage
**What it does:** Detects when Binance spot prices move before the Chainlink oracle updates on Polymarket's 5-minute crypto markets. Enters FOK orders during the lag window.

**How it works:**
1. Subscribes to Binance aggTrade WebSocket (BTC, ETH, SOL)
2. Subscribes to Polygon block headers via Alchemy WSS
3. When Binance moves >0.3% and Polymarket price hasn't updated (gap 1.5-10s), estimates p_true using calibrated sigma_per_min
4. If edge > taker_fee (2%), executes immediately

**Backtest:** 320,770 trades, WR 53.1%, EV +$0.072/trade in MID-range markets

### 3. whale_detector.py — Anonymous Whale Copier
**What it does:** Monitors ALL OrderFilled events on the CTF Exchange (not just known wallets). When any address buys ≥$20 in a single transaction at price $0.50-$0.90, GENGAR copies with up to $3.00.

**Edge thesis:** Large takers (>$10k) buying at >$0.75 have 98.9% WR historically. Even at $20 threshold, the information signal is strong.

### 4. arb_scanner.py — Zero-Sum Arbitrage
**What it does:** Scans all active Polymarket markets for YES_ask + NO_ask < $1.00 (guaranteed profit). Dual architecture: WebSocket for real-time detection (<50ms) + REST polling every 20s.

**Math:** Buy both sides, pay 2x2% fees + gas. If net edge > 1%, execute. Revenue: $0.05-$0.30 per arb, 1-3 per day. Zero risk.

### 5. auto_btc.py — BTC Bracket Sniper (EDGE TESTED)
**What it does:** Trades Bitcoin "Up or Down" 5-minute bracket markets using technical signals. Primary revenue source: 83% WR historically, $100 allocation (67% of total capital).

### 6. haunter/haunter.py — RSI/Stochastic + Lag Signal
**What it does:** Micro-timing entry using RSI, Stochastic K, and optional MemoryAgent lag confirmation. Targets BTC 5-min markets when RSI <35 (oversold) with volume spike >1.5x average.

### 7. elite_copy_trader.py — Leaderboard Elite Copier
**What it does:** Copies the top 50 traders from Polymarket's leaderboard with >60% WR and >100 trades. Filters same as copy_trader but uses a larger, rotating pool of leaders.

### 8. pattern_trader.py — Pattern-Based Sniper
**What it does:** Detects chart/price patterns (breakouts, consolidations) on market price histories and enters positions based on pattern completion.

### 9. weekly_crypto_trader.py — Weekly Crypto Strategy
**What it does:** Trades weekly Bitcoin/crypto markets with longer time horizons. Uses different technical indicators optimized for 7-day resolution.

### 10. btc_copy_trader.py — BTC-Specific Leader Copier
**What it does:** Specialized copy trader focused exclusively on Bitcoin markets, using BTC-specific leaders with proven edge in crypto.

### 11. bracket_sniper.py — Bracket Market Sniper
**What it does:** Monitors newly created bracket markets and enters when the initial pricing shows inefficiency vs. the underlying asset's realized volatility.

---

## Risk Management

### Kelly Engine (kelly_engine.py)
Every trade is sized using the Kelly Criterion with multiple guardrails:
```
f* = (p_fill * B - (1 - p_fill) * L) / B

Where:
  p_fill  = fill probability (from orderbook depth + RPC latency)
  B       = payout if win (1/price - 1)
  L       = loss if wrong (1.0)
  
  Adjusted by:
  - Lock-up penalty: k decays over days to resolution
  - p_fill: halves every 400ms of RPC latency
  - Category fee: CLOB v2 dynamic fees (crypto 0.072, sports 0.030, politics 0.040)
```

**Caps:** kelly_max_fraction = 0.08 (copy), configurable per module. Min executable: $0.50.

### Capital Rules
| Rule | Value | Purpose |
|------|-------|---------|
| Hard reserve | 10% | Never deployed |
| Max deployed | 90% | Prevents overexposure |
| Per-trade max | 5% of budget | Limits single-trade risk |
| Stop-loss balance | $5.00 | Halts module entirely |
| Max open positions | 5 | Concentration over diversification |
| Max per type | 3 | No single-category dominance |
| Max per leader | 1 | No averaging down |
| Drawdown pause | -20% session | Automatic cooldown |

### Trade Journal (trade_journal.py)
Every closed trade is persisted to `logs/journal.jsonl` with:
- Leader, market type, token ID, entry/exit price, size, PnL, won/lost
- Used for rolling win rate calculation, budget adjustment, and self-improvement auditing

---

## The Brain (brain/)

GENGAR has a "second brain" that learns from academic research and trade history:

### strategy_brain.py
- Reads `logs/journal.jsonl` (read-only, never touches the engine)
- Analyzes win rates by price bucket, market type, leader, day of week
- Calibrates p_win estimates using parquet backtest data + live journal
- Stores findings in `knowledge.json` and `rules.json`
- Ingests academic papers from `papers/` directory

### research_bot.py
- Searches arXiv for recent papers on prediction markets, crypto arbitrage, Kelly criterion, behavioral finance, orderbook dynamics, latency arbitrage
- Auto-ingests findings into `brain/papers/`
- Updates `knowledge.json` with research feed metadata
- Topics are aligned with GENGAR's active strategies

### knowledge.json
Calibrated data used by the engine:
```json
{
  "p_win_by_price": {
    "0.65-0.70": {"p_win": 0.7502, "n": 3002, "source": "parquet+journal"},
    "0.70-0.80": {"p_win": 0.8202, "n": 2008, "source": "parquet+journal"}
  },
  "market_type_wr": {"sports_win": 0.75, "crypto": 0.65},
  "signal_weights": {"dual_tf_confirmed": 1.5, "leader_disagreement_high": 1.3},
  "warning_patterns": [{"name": "draw_market_high_price", "severity": "block"}]
}
```

### Ingested Papers (28+)
Academic foundation includes: Kelly 1956 (optimal betting), Thorp 1969 (optimal gambling), Avellaneda-Stoikov 2008 (HFT LOB), De Prado 2018 (financial ML), Makarov-Schoar 2020 (crypto arbitrage), Wolfers-Zitzewitz 2004/2006 (prediction markets), and more.

---

## Self-Improvement Skill (.claude/skills/gengar-self-improve/)

GENGAR has a built-in audit and optimization system invoked by saying `review` or `/gengar-review`:

### 7-Phase Workflow
1. **Phase 0 — Research Feed:** research_bot.py searches for new papers, updates brain
2. **Phase 1 — Change Intake:** classifies recent git changes
3. **Phase 2 — Regression Check:** verifies 14+ filter invariants haven't broken
4. **Phase 3 — Edge Optimization:** per-strategy backtest-validated proposals
5. **Phase 4 — New Strategies:** 3 research-backed proposals with parquet validation
6. **Phase 5 — Security & Blind Spots:** 20-check audit across 4 severity buckets
7. **Phase 6 — Implementation:** asks permission, applies approved changes, verifies

### What it audits:
- Every numeric filter and threshold (taker_fee, price bands, Kelly caps, etc.)
- Strategy performance vs journal and parquet data
- Security: secrets in code, HTTP endpoints, unsafe deserialization, log leaks
- Operational: kill switch coverage, PID lockfile, bankroll freshness
- Compromise indicators: unexpected git activity, balance gaps, unknown trades

---

## Dashboard (dashboard/frontend/)

**Live URL:** Deployed on Vercel

Cyberpunk Matrix-themed terminal dashboard built with Next.js 14 + Tailwind CSS.

### Features:
- **ASCII Header:** Full-width matrix rain animation with dual UTC/local clock, live WS status, mode badge (LIVE/SIM)
- **Stats Bar:** Balance, P&L, wins, losses, streak, open positions, XP level + rank
- **Positions Table:** Open/Closed tabs with real-time price updates from Polymarket Data API
- **Quant Charts:** Canvas-rendered price charts with matrix green volume bars and glow effects
- **Gamification Panel:** 42+ achievements across 4 categories (general, daily, weekly, monthly) with Xbox-style unlock toasts
- **Trophy Room:** Achievement gallery with rarity tiers (Common, Rare, Epic, Legendary)
- **Session Stats:** Real-time session metrics
- **Execution Radar:** Visual trade execution timeline

### Tech:
- Next.js 14 App Router
- React 18 with hooks
- Tailwind CSS with custom matrix palette
- Canvas 2D for charts and rain animations
- WebSocket for real-time engine telemetry
- localStorage persistence for gamification state

---

## Backtest Infrastructure (research/)

### Parquet Data
6+ months of historical Polymarket trade data:
- `sample_spread.parquet` — 5M+ trades with spread data
- `bt_joined_6mo.parquet` — 6-month joined trades + resolution
- `resolved_markets.parquet` — 50k+ resolved market metadata
- BTC-specific trade batches

### Backtest Scripts
- `bt_edge_validation.py` — validates copy filter price bands
- `bt_monte_carlo_aronson.py` — Monte Carlo significance testing
- `bt_sports_strategy_v4.py` — sports-specific strategy analysis
- `bt_realistic.py` — realistic P&L with fees, slippage, timing
- `bt_swisstony_analysis.py` — leader-specific deep dive
- `backtest_math/` — structured framework (data_loader, engine, metrics)

### Key Backtest Results
| Strategy | N trades | WR | EV/trade | Verdict |
|----------|---------|-----|----------|---------|
| Copy [0.55, 0.92] | 623 | 61.3% | -$0.364 | OTM destroys average |
| Latency Arb MID | 320,770 | 53.1% | +$0.072 | Proven edge |
| Large takers >$10k | ~50k | 98.9% | +$0.24 | Strong signal |
| Deep OTM <$0.15 | 2M+ | 2.2% | -$0.085 | Never trade |

---

## Current Performance

**Balance:** ~$170 USDC (on-chain)
**Journal:** 26 trades | 65.4% WR | PnL: +$0.59
**Strategy mix:** 60% auto_btc, 20% copy_trader, 10% elite_copy, 10% arb/whale

### Win Rate by Market Type
| Type | N | WR | PnL |
|------|---|-----|-----|
| Sports (team win) | 5 | 80% | +$11.46 |
| Sports (O/U) | 10 | 70% | -$1.49 |
| Sports (BTTS) | 4 | 50% | -$2.55 |
| Draw YES | 3 | 0% | -$13.07 |
| Draw NO | 1 | 100% | +$2.32 |

### Active Filters (after backtest optimization)
- Copy price: $0.65 - $0.92 only
- Draw max price: $0.68 (Sarpsborg lesson)
- Crypto 5-min: requires CEX lag signal
- Max 1 entry per leader per market
- Consecutive loss decay

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Engine | Python 3.10+, asyncio, aiohttp |
| Blockchain | web3.py, Polygon WSS (Alchemy) |
| Exchange | Polymarket CLOB API + py-clob-client |
| Data | pandas, numpy, parquet |
| Dashboard | Next.js 14, React 18, Tailwind CSS |
| Charts | HTML5 Canvas 2D |
| Monitoring | Telegram Bot API |
| Deployment | Vercel (dashboard), local (engine) |
| Research | arXiv API, strategy_brain.py |

---

## Quick Start

```bash
# 1. Clone
git clone https://github.com/awstian21/gengar.git
cd gengar

# 2. Setup engine
python -m venv venv && venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env  # fill in API keys

# 3. Run engine
python -m engine.main

# 4. Run dashboard
cd dashboard/frontend
npm install
npm run dev

# 5. Run brain analysis
python brain/strategy_brain.py

# 6. Search for research
python brain/research_bot.py --auto
```

---

## Disclaimer
This repository contains institutional-grade trading infrastructure. It interacts directly with smart contracts on the Polygon mainnet and manages real capital. Use at your own risk. System operators must understand Expected Value (EV), variance, and the Kelly Criterion before deploying.
