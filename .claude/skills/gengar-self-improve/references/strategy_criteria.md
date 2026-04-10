# GENGAR Strategy Criteria

> **Purpose:** defines what "edge" means in GENGAR, how every proposal is evaluated, and the non-negotiable system criteria any new or modified strategy must satisfy. This is the philosophical spine of the audit — the filters catalog is the numeric spine.

---

## 1. What is edge in GENGAR

Edge is **positive expected value per trade, net of fees, net of slippage, net of opportunity cost of locked capital, measured over ≥20 trades**. Nothing else counts.

Formal definition:
```
EV_trade = p_win × (payout_if_win − 1) − (1 − p_win) × 1 − fee − slippage − lockup_penalty

Where:
  payout_if_win  = 1 / entry_price   (Polymarket pays $1 per winning contract)
  fee            = taker_fee_v2(entry_price, category)  (see kelly_engine.py)
  slippage       = actual fill price − desired price
  lockup_penalty = k × (days_to_resolution / bankroll_turnover_days)
```

A strategy has **proven edge** when:
1. ≥20 real trades recorded in `logs/journal.jsonl`
2. Mean EV per trade > $0.00 after all four cost terms
3. Sharpe ratio ≥ 1.0 over those 20 trades (volatility-adjusted)
4. Max drawdown < 30% of strategy allocation

A strategy has **hypothetical edge** when:
- Backtest on ≥1000 trades (research/) shows positive EV
- No live data yet
- Must be paper-traded in the engine with `dry_run=True` before live promotion

**Anything else is a guess.** Guesses do not get capital.

---

## 2. The four-layer decision stack

Every trade proposal in GENGAR passes through four layers in order. The audit checks that every strategy respects all four.

### Layer 1 — Hard invariants (filters_catalog)
- Price in band
- Size within per_trade_max_pct
- Open positions under cap
- Daily loss under max_daily_loss_usdc
- Kill switch not triggered
- Bankroll above stop_loss_balance

**Failure at this layer = skip without log spam.**

### Layer 2 — EV sanity
- EV_trade > MIN_EV_USDC
- p_win estimate has a named source (market depth, backtest range, lag signal, whale signal)
- Fee is the correct v2 fee for the category
- Lockup penalty applied if days_to_resolution > 3

**Failure at this layer = log and skip with rationale.**

### Layer 3 — Correlation and overlap
- Do not open a second position correlated with an existing one (e.g. O/U and BTTS on the same match)
- Do not have two positions from the same leader (`max_per_leader = 1`)
- Do not have more than `max_per_type` in the same category
- Do not reuse capital locked in a pending GTC order

**Failure at this layer = log and skip.**

### Layer 4 — Kelly sizing
- Compute Kelly fraction with `compute_kelly()`
- Cap at `kelly_max_fraction` for the strategy
- Cap at `per_trade_max_pct × bankroll`
- Cap at strategy allocation remaining
- Apply consecutive-loss decay for the leader (if applicable)

**Failure at this layer = size clamped down, not skipped.**

---

## 3. Market-type criteria

Different market types have different edge structures. A new strategy must state explicitly which types it targets and respect their idiosyncratic constraints.

### sports
- Best category by historical WR for our copiers (61% on backtest, 60% live)
- Price band with real edge: **$0.40 – $0.90**
- Correlated markets hazard: O/U × BTTS × Draw often traded by the same leader in the same match. Pick one.
- J-League, K-League, lower European leagues: highest edge for our leaders
- NHL/NBA: historical net-negative, ban unless WR rolling > 40%

### crypto_5m
- Near-random base (43% WR)
- Only positive EV path: **latency arb** (CEX→oracle lag with `gap_min_s ≤ lag ≤ gap_max_s`)
- Without a lag signal: **skip absolutely**
- Never copy a leader into a 5-min crypto market without a lag confirmation

### politics / geopolitics
- Long resolution times → heavy lockup penalty
- Only enter if days_to_resolution × k_rate is offset by edge > 3%
- geopolitics category has `taker_fee_v2 = 0` → free fees → lowers threshold

### other
- Default bucket for novelty markets
- Require ≥5 historical trades in journal before sizing above the base
- First 5 trades use `base_budget` only, no milestone unlock

---

## 4. Capital philosophy

### Preservation before aggression
- **Hard reserve is sacred.** 10% of copy budget never deploys.
- **Stop-loss balance is sacred.** If the copy budget falls below $5, copy_trader halts entirely until manual reset.
- **Drawdown pause is sacred.** If session PnL < -20% of copy budget, pause for the rest of the session.

### Concentration over diversification
- Max 5 open positions globally is a hard cap, not a target.
- Max 3 per type.
- Max 1 per leader (no averaging down ever).
- A concentrated book is auditable; a diversified book hides losses in noise.

### Kelly with guardrails
- Full Kelly is never used.
- `kelly_max_fraction` is strategy-specific, bounded at 0.10.
- Copy trader uses 0.08 because the category has mixed EV history.
- Latency arb can use higher fractions because per-trade variance is lower.

### Allocation by recent performance
- `_effective_budget(leader)` in copy_trader scales by rolling WR.
- Strategies without a journal history start at base and grow only with evidence.
- When a strategy's 15-trade rolling EV turns negative, its allocation halves.
- When it turns positive for 15+ trades, allocation doubles (capped at 2x base).

---

## 5. Edge discovery heuristics (for new strategy proposals)

Use these to generate Phase 4 proposals. All must compose with Layers 1-4 above.

### a) Information asymmetry
- Someone else knows something we can detect indirectly.
- Examples: whale takers, trader leaderboard elites, social sentiment spikes, insider-ish political betting patterns.
- **Test:** is there a public signal that moves the price, and can we act before the price incorporates it?

### b) Structural inefficiency
- The market has a structural reason to be mispriced.
- Examples: YES+NO < $1 (arb_scanner), liquidity injection on new market, resolution uncertainty decay, fee category mismatch.
- **Test:** does the math guarantee positive EV net of fees without needing any prediction?

### c) Latency
- We can act faster than the market's price-update loop.
- Examples: CEX→oracle lag, block propagation, orderbook staleness after a news event.
- **Test:** is our infrastructure actually faster than the median participant, and by how much?

### d) Behavioral
- Other participants systematically bet wrong.
- Examples: home team bias, favorite bias, recency bias, round-number bias.
- **Test:** is there enough historical data in research/ to prove the bias exists and is large enough to overcome fees?

### e) Correlation
- Two markets are priced as independent but are actually correlated (or vice versa).
- Examples: O/U + BTTS same match, BTC price markets at different timeframes, politician futures across platforms.
- **Test:** is the implied correlation < 0 when the true correlation is ≈ 1? That's a pairs trade.

---

## 6. Non-goals (explicit)

GENGAR deliberately does not pursue:
- Market making (no edge observed, capital intensive)
- Prediction models without a signal (ML without features → coin flip)
- Copying leaders outside the $0.55-$0.92 band (WR collapses)
- Averaging down (enforced by `max_per_leader = 1`)
- Martingale / anti-Kelly sizing
- Cross-platform arbitrage with bridge risk
- Direct options/perp trading (separate venue, separate audit)

---

## 7. The audit's edge-seeking mandate

When Phase 3 (optimization) and Phase 4 (new strategies) run, they must rank proposals by **expected EV uplift**, not by novelty or cleverness.

Ranking rubric (highest to lowest priority):
1. **Fixes a negative-EV strategy.** Turning −$0.10/trade into +$0.05/trade is a $0.15 uplift with known cost.
2. **Raises a proven positive-EV strategy's allocation.** Known edge + more capital = linear uplift.
3. **Composes two existing filters into a new composite edge.** Low infrastructure cost, known ingredients.
4. **New strategy with backtested edge.** Higher uncertainty, requires paper period.
5. **Novel hypothesis with no data.** Lowest rank. Only for R&D bucket (Haunter budget).

If the audit ever recommends #5 without exhausting #1-3 first, that is itself a finding: the skill is hunting novelty when it should be hunting yield.
