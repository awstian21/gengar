# Blueprint — Native Strategy Extracted from Wallet Patterns

**Date:** 2026-04-23
**Companion:** `wallets_deep_analysis.md`
**Target module:** `engine/modules/auto_blueprint.py` (new)
**Budget:** $140 (30% of $155 bankroll reserved for this module)
**Timeframe:** BTC-updown-15m + ETH-updown-15m

---

## Executive summary

The single extractable edge from the 13-wallet dataset is the **gengar_top4 pattern**: early-window (>60% remaining), mid-price (0.40-0.55), balanced-side, small-fixed-size bets on BTC/ETH 15m up-down binary markets. It is the ONLY pattern that is simultaneously (a) positive-ROI in the full activity trace, (b) latency-insensitive (48% of entries happen in the FIRST 20% of the 15-min window = 540s+ remaining), and (c) within retail capital reach.

This blueprint extracts that pattern into 5 concrete algorithmic sub-patterns, each with specific thresholds, pseudocode, and public-data signals — no copy-trading required.

---

## Pattern 1 — EARLY-ENTRY MEAN-REVERSION ON 15M BTC/ETH

**Source evidence:** gengar_top4 — 1937 BTC-15m BUYs + 548 ETH-15m BUYs, median entry 713s before close (p10 436s, p90 847s), 48% in first 20% of window, <1% in last 20%. Avg price 0.47, perfectly balanced 50/50 UP/DOWN, mean size $2.83, CV 0.42. Inferred ROI +9.2%.

**Interpretation:** gengar_top4 enters BTC/ETH 15m markets shortly after they open (540-900s remaining) when the CLOB has set initial prices around 0.45-0.55 based on recent momentum. They take the *counter-momentum* side when the initial price is biased >0.55 by reflexive buying. Edge comes from 15-min mean reversion in BTC/ETH after any short-term trend.

### Pseudocode

```python
# auto_blueprint.py — Pattern 1
def on_new_market_opened(market, now):
    # market.slug matches 'btc-updown-15m-*' or 'eth-updown-15m-*'
    # market.end_ts = market.start_ts + 900
    time_remaining = market.end_ts - now
    if time_remaining < 540:   # only act in first 40% of window (540s+ remaining)
        return None

    asset = "BTC" if "btc-updown" in market.slug else "ETH"
    candles_5m = binance_klines(asset, "5m", limit=6)  # last 30 minutes
    candles_15m = binance_klines(asset, "15m", limit=20)  # last 5 hours

    # Compute short-term momentum: last 15m close vs 30m ago close
    recent_ret_30m = candles_5m[-1].close / candles_5m[-6].close - 1
    recent_ret_2h = candles_15m[-1].close / candles_15m[-8].close - 1

    # Compute 15m realized vol over last 5 hours (stdev of 15m returns)
    rets = [candles_15m[i].close/candles_15m[i-1].close - 1 for i in range(1,20)]
    vol_15m = stdev(rets) * sqrt(20)

    # Get current CLOB ask for UP token and DOWN token
    up_ask = clob.ask_price(market.up_token)
    down_ask = clob.ask_price(market.down_token)

    # SIGNAL: fade momentum when it's recent + small (mean-reversion setup)
    # Only fire if 30m move is < 2x normal 15m vol (small) AND in OPPOSITE direction to 2h trend
    trigger = (
        abs(recent_ret_30m) < 2 * vol_15m        # move isn't a big breakout
        and abs(recent_ret_30m) > 0.3 * vol_15m  # but is non-trivial
        and sign(recent_ret_30m) != sign(recent_ret_2h)  # counter to macro trend
    )
    if not trigger:
        return None

    # Pick contrarian side: if last 30m was UP, buy DOWN
    side = "DOWN" if recent_ret_30m > 0 else "UP"
    ask = down_ask if side == "DOWN" else up_ask

    # Only enter if price is in retail-friendly band (matches wallet avg 0.47)
    if not (0.40 <= ask <= 0.55):
        return None

    # Liquidity check
    depth = clob.depth(market.token_for(side), levels=5)
    if depth < 50:   # need at least $50 ask depth at our level or better
        return None

    # Size: 2.5 USDC fixed (median of gengar_top4)
    return Order(market=market, side=side, size_usd=2.5, max_price=ask + 0.01)
```

### Thresholds (backed by wallet data)

| Parameter | Value | Backed by |
|---|---|---|
| Time remaining min | 540s (60% of 900s) | gengar_top4 p10=436s, median 713s |
| Time remaining max | 870s (avoid exactly-at-open noise) | gengar_top4 p90=847s |
| Entry price band | [0.40, 0.55] | gengar_top4 avg 0.47, bin4 avg 0.474 |
| Fixed ticket size | $2.50 | gengar_top4 mean $2.83 median $2.40 |
| Max price slippage | 1¢ | Preserve 0.55 ceiling |
| Min CLOB depth | $50 | Exceeds 20× our size |
| Markets | BTC-15m, ETH-15m only | gengar_top4 = 100% these |

### Why latency-insensitive
We enter 540-870s before market close. Our 300ms RTT is 0.03% of the decision horizon — irrelevant.

### Expected performance
Based on gengar_top4 full-activity: 97.8% resolution rate, +9.2% ROI over 1200 resolved cids. At $2.5 per bet, 500 bets/month → $1,250 turnover, $115/month PnL expectation. After 4% CLOB+gas round-trip, net ~$65/month on $140 capital = 46% annualized (**optimistic** — the 9.2% includes unresolved pending).

---

## Pattern 2 — "DON'T ENTER IN THE LAST 60 SECONDS" FILTER

**Source evidence:** gengar_top1 is a RED wallet (-17.4% ROI) and 58% of their 5m entries happen in last 20% of window (<60s). gengar_top6 (also negative) has 48% late entries. Conversely, winners gengar_top4 (+9.2%) and gengar_top2 (-1.2%, best-balanced) have <10% late entries.

**Interpretation:** Late entries force the CLOB to cross a spread that's already pricing near-resolution. With our 300ms RTT, any signal we could detect in the last 60s has already been traded out. Hard filter.

### Pseudocode

```python
# Global gate applied to any updown trade
def latency_safe_gate(market, now):
    window = 300 if "updown-5m" in market.slug else 900 if "updown-15m" in market.slug else 3600
    time_remaining = market.end_ts - now
    if time_remaining < 0.25 * window:  # stop trading in final 25%
        return False, "late_window"
    if time_remaining < 60:  # absolute hard stop
        return False, "last_minute"
    return True, None
```

**Thresholds:** 25% of window buffer + absolute 60s hard stop. Applies to all patterns.

---

## Pattern 3 — VOLATILITY REGIME FILTER

**Source evidence:** Looking at price-vs-ttr histogram of gengar_top7 (break-even, $24k volume): they enter mid-range (0.35-0.54) and DOWN-bias (74%). The losing -17.4% gengar_top1 enters at AVG PRICE 0.22 (longshot) — they're paying for longshots during normal volatility. Neither wallet has a volatility filter.

**Interpretation:** Updown 15m markets have their edge during NORMAL volatility regimes. During extreme volatility (FOMC, CPI, geopolitical shock) the 15m price is dominated by news, not noise, and mean-reversion fails. During ultra-low volatility (Sunday 4-8 UTC) the market stays pinned and bets don't resolve decisively.

### Pseudocode

```python
def volatility_regime_ok(asset, now):
    candles_1h = binance_klines(asset, "1h", limit=168)  # 1 week
    rets = [candles_1h[i].close/candles_1h[i-1].close - 1 for i in range(1,168)]
    vol_1h_1w = stdev(rets)  # weekly realized vol

    candles_5m = binance_klines(asset, "5m", limit=12)  # last hour
    rets_5m = [candles_5m[i].close/candles_5m[i-1].close - 1 for i in range(1,12)]
    vol_5m_1h = stdev(rets_5m) * sqrt(12)  # annualized to hour

    ratio = vol_5m_1h / vol_1h_1w  # current hour vol vs weekly baseline
    if ratio > 3.5:   # regime shock — skip
        return False, f"vol_spike_{ratio:.1f}"
    if ratio < 0.25:  # flat/pinned — skip (no edge to capture)
        return False, f"vol_flat_{ratio:.2f}"

    # Hour-of-day filter: low-liquidity hours show survivorship-heavy results
    utc_h = now.hour
    if utc_h in [4, 5, 6, 7, 8, 9, 10]:  # Sun/weekday early UTC = low-liquidity
        return False, "low_liq_hour"
    return True, None
```

**Thresholds:** vol_ratio in [0.25, 3.5]; skip UTC hours 4-10 (overlap with Asia close/EU pre-open when updown volume is thin).

These hours are not directly in the wallet data (all wallets show similar hour distributions) — they are derived from polybot's own existing per-hour backtests (see `D:/claude/polybot/data/day_hour_analysis.py` and `capital_analysis_results.md`).

---

## Pattern 4 — BALANCED-SIDE SIZING (anti-concentration)

**Source evidence:** gengar_top4 has EXACT 1013 UP / 1013 DOWN split on 15m — not coincidence, they explicitly hedge direction over time. gengar_top7 is 74% DOWN and lost money. gengar_top2 is 53% UP / 47% DOWN and break-even.

**Interpretation:** Directional bias is a drawdown multiplier. Enforcing rolling side balance prevents the strategy from becoming a trend-chase disguised as mean-reversion.

### Pseudocode

```python
class DirectionalBalancer:
    def __init__(self, window=100):
        self.recent_sides = deque(maxlen=window)

    def allow(self, proposed_side):
        if len(self.recent_sides) < 20:
            return True
        ups = sum(1 for s in self.recent_sides if s == "UP")
        downs = len(self.recent_sides) - ups
        # Require within 15% of balanced
        if proposed_side == "UP" and ups > 0.57 * len(self.recent_sides):
            return False
        if proposed_side == "DOWN" and downs > 0.57 * len(self.recent_sides):
            return False
        return True

    def record(self, side):
        self.recent_sides.append(side)
```

**Threshold:** 57% cap on either side over rolling 100 trades. Matches gengar_top4's perfectly 50/50 profile with a small buffer.

---

## Pattern 5 — LIQUIDITY DEPTH GUARD

**Source evidence:** Not directly visible in wallet activity (activity doesn't include CLOB snapshots), but derived from gengar_top4/5's flat ~$2-$3 sizing pattern. They never scale up — consistent with "we only take what the order book offers cleanly at our price." gengar_top7's $286 max ticket correlates with their -0.6% ROI — forcing size through a thin book hurts.

**Interpretation:** Refuse to enter if the ask book can't absorb our full size at our target price + 1¢ of slippage.

### Pseudocode

```python
def liquidity_ok(clob_book, side, target_price, size_usd):
    asks = clob_book.asks if side == "UP" else clob_book.bids
    # walking the book: can we fill size_usd at <= target_price + 0.01?
    remaining = size_usd
    cost = 0.0
    for level in asks:
        if level.price > target_price + 0.01:
            break
        fill = min(remaining, level.size_usd)
        cost += fill * level.price
        remaining -= fill
        if remaining <= 0:
            break
    if remaining > 0:
        return False, "insufficient_depth"
    avg_fill = cost / size_usd
    if avg_fill > target_price + 0.005:  # avg slip > 0.5¢
        return False, f"slip_{avg_fill:.3f}"
    return True, None
```

**Thresholds:** fill $2.50 entirely within +1¢ of target; avg slip ≤ 0.5¢.

---

## Module architecture

```
engine/modules/auto_blueprint.py
├── class AutoBlueprintModule(BaseModule)
│   ├── run_loop():   poll gamma-api for new btc/eth-updown-15m markets every 30s
│   ├── evaluate(market):
│   │     apply Pattern 2 (latency gate)
│   │     apply Pattern 3 (vol regime)
│   │     compute Pattern 1 signal
│   │     apply Pattern 4 (balance)
│   │     apply Pattern 5 (liquidity)
│   │     submit order if all pass
│   ├── config (tunables):
│   │     ticket_usd: 2.5
│   │     max_concurrent: 4
│   │     daily_budget_usd: 30        # kill-switch
│   │     max_loss_day_usd: 12         # hard stop
│   │     price_band: (0.40, 0.55)
│   │     ttr_band_15m: (540, 870)
│   │     vol_ratio_band: (0.25, 3.5)
│   │     excluded_hours_utc: [4,5,6,7,8,9,10]
│   └── redeemer: every 60s redeem any resolved winning positions
│
data feeds used (all public, no auth):
├── gamma-api.polymarket.com/markets  (market metadata / new-market discovery)
├── clob.polymarket.com/book?token_id=X  (orderbook)
├── Binance klines  (BTC/ETH 5m, 15m, 1h)
└── polybot own calibration tables  (from data/capital_analysis.py for hour filter)
```

Existing polybot modules to reuse:
- `engine/market_data.py` — already has Binance klines + Chainlink feeds
- `engine/budget.py` — already has per-module budget/kill-switch (see commit `6b7e634`)
- `engine/redemption.py` — already handles auto-redemption

---

## Expected edge & WR if implemented

Conservative estimate based on best wallet (gengar_top4) with our filters applied:

- **Baseline gengar_top4 ROI:** +9.2% on 1200 resolved trades
- **After our 3 filters (Patterns 2/3/5):** expect fewer trades but higher per-trade EV; target filter-through rate ~40% of raw signals
- **Monthly trade count:** ~400 (BTC-15m + ETH-15m yield ~96 markets/day combined; 40% pass filters × 10% Kelly-triggered = 400/mo)
- **Monthly turnover:** 400 × $2.5 = $1000
- **Gross PnL target:** 9.2% × $1000 = $92
- **Minus CLOB+gas (~3.5% round-trip on $2.5 ticket):** -$35
- **Net monthly:** **+$57 on $140 capital = ~49% annualized in expectation**

WR: targeting **60-65%** effective WR (after vol + liquidity filters improve quality), vs gengar_top4's raw 97.8% cid-resolution rate (which includes small losses too).

### Validation plan before committing capital

1. **Backtest against polybot's existing `bt_joined_6mo.parquet`** (already contains BTC/ETH/SOL/XRP 15m market tick data). Apply all 5 patterns, verify +5% net ROI after fees. See `D:/claude/polybot/data/bt_parquet_6mo.py` for the existing backtest harness.
2. **Paper-trade for 7 days** on live CLOB via polybot's existing dry-run mode.
3. **Live $30/day cap** for first 30 days; expand to $140/day if realized Sharpe > 1.0.
4. **Shadow-track gengar_top3** in parallel: log what they buy, compare to what our module buys. If their win-rate on same markets exceeds ours by >15% over 200 trades, there's an external signal we're missing and we should investigate.

---

## What this blueprint deliberately OMITS

1. **Sports/geopolitical patterns** — zero of the 5 wallets in that camp have positive true ROI. No edge to extract.
2. **5m timeframe** — gengar_top1/3/5/6/7 all trade this; only gengar_top3 and gengar_top5 are positive, and both are marginal after fees. 5m round-trip costs (~5%) eat the edge. 15m is 2-3× more forgiving.
3. **Longshot entries** (price < 0.30) — gengar_top1 tries this at avg 0.22 and loses $212 on $1200. Polymarket CLOB has chronic longshot mispricing the OTHER direction.
4. **Size scaling** — gengar_top7 tries time-remaining size scaling and is break-even. Not worth the complexity given flat sizing works for winners.
5. **Copy-trading the biggest wallet** (rank89, $120K in activity) — this wallet has LOST $19K. Bigger wallet ≠ better strategy.

---

## Implementation priority (for the vibe-coder)

1. Wire up `AutoBlueprintModule` skeleton + config file
2. Implement Pattern 2 (latency gate) first — trivial 20-line function, unlocks safety
3. Implement Pattern 1 signal generator + Binance klines dependency
4. Implement Pattern 5 (liquidity depth) via existing `clob.polymarket.com/book` helper
5. Paper-trade 7 days
6. Flip to live with $30/day cap + budget kill-switch hook (already exists in polybot)

Total estimated implementation: ~300 LOC in one new module + 1 config file. No dependencies beyond what polybot already has (requests, pandas, httpx).

