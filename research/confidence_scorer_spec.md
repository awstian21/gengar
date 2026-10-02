# Confidence Scorer & Hold-On-Trend Spec

> **Status:** SPEC / not implemented
> **Created:** 2026-04-16
> **Context:** Discussion during paper-mode validation of LSE Motor A + planned Motor C
> **Purpose:** Design a confidence score gating HOLD-to-resolution vs DEFAULT take-profit

---

## Motivation

Both Motor A (LSE winner snipe) and Motor C (whipsaw loser buy) default to fixed exit rules:
- Motor A: hold to resolution, capture `$1.00 - entry`
- Motor C: sell at `entry * 4.0` on bounce

Both leave money on the table when trend is strongly in our favor:
- Motor A: if we bought UP at $0.70 and trend keeps UP, nothing gained beyond $1.00/token — but losses magnified if reversion
- Motor C: selling at $0.20 when true outcome is $1.00 leaves $0.80/token unrealized

Goal: detect in real time whether trend strongly favors the position, and dynamically shift exit strategy toward HOLD.

---

## Confidence score — 5 signals, range [0.0, 1.0]

### Signal 1 — Binance momentum in position direction (weight 0.30)

```python
velocity_60s  = (spot_now - spot_60s_ago)  / spot_now
velocity_300s = (spot_now - spot_300s_ago) / spot_now

if direction == "UP":
    v60  = max(0, min(1, velocity_60s  / 0.001))   # 0.1% → 1.0
    v300 = max(0, min(1, velocity_300s / 0.003))   # 0.3% → 1.0
elif direction == "DOWN":
    v60  = max(0, min(1, -velocity_60s  / 0.001))
    v300 = max(0, min(1, -velocity_300s / 0.003))

momentum_score = max(v60, v300) * 0.30
```

Rationale: microstructure literature puts 60s-momentum continuation prob at ~55-65%.
Thresholds are first-tanteo, calibrate against journal after N≥200.

### Signal 2 — Opposite side ask extremity (weight 0.25)

```python
opp_ask = get_clob_price(opposite_token, "buy")

if opp_ask < 0.05:
    opp_score = 0.25    # market 95%+ sure of our side
elif opp_ask < 0.10:
    opp_score = 0.15
elif opp_ask < 0.20:
    opp_score = 0.05
else:
    opp_score = 0.0
```

Rationale: if opposite side cotizes <$0.05, collective market has high conviction → trend likely complete.

### Signal 3 — Time-to-resolution (weight 0.20)

```python
if secs_to_end < 30:
    time_score = 0.20     # near resolution, reversal window closing
elif secs_to_end < 90:
    time_score = 0.10
else:
    time_score = 0.0
```

Rationale: closer to T-0, less opportunity for reversal. Theta works for the winner.

### Signal 4 — Unrealized P&L from entry (weight 0.15)

```python
pnl_pct = (current_ask - entry_price) / entry_price

if pnl_pct > 3.0:       # 4x+
    pnl_score = 0.15
elif pnl_pct > 1.0:     # 2x+
    pnl_score = 0.08
elif pnl_pct > 0:
    pnl_score = 0.03
else:
    pnl_score = 0.0     # never "faith hold" on a losing position
```

Rationale: momentum persistence — positions already running usually continue. Anti-FOMO guard built in (score zero for unprofitable positions prevents averaging down into losses).

### Signal 5 — Directional persistence (weight 0.10)

```python
# Last 5 spot observations at 5s intervals
spots = [px_t_minus_20, px_t_minus_15, px_t_minus_10, px_t_minus_5, px_now]
diffs = [spots[i+1] - spots[i] for i in range(4)]

if direction == "UP":
    positive = sum(1 for d in diffs if d > 0)
elif direction == "DOWN":
    positive = sum(1 for d in diffs if d < 0)

if positive == 4:
    persist_score = 0.10
elif positive >= 3:
    persist_score = 0.05
else:
    persist_score = 0.0
```

Rationale: uninterrupted trend = low immediate pullback probability.

---

## Total score → action tiers

```python
score = momentum_score + opp_score + time_score + pnl_score + persist_score

if score < 0.30:
    action = "DEFAULT"       # sell at pre-set TP, as originally planned
elif score < 0.55:
    action = "PARTIAL"       # sell 50% at TP1, hold 50% to resolution
elif score < 0.75:
    action = "RAISE_TP"      # bump TP to entry * 4.0, hold if price passes
else:
    action = "HOLD"          # cancel TP entirely, hold until resolution/stop
```

---

## Position management loop (pseudocode)

```python
async def _manage_position(self, t: TrackedMarket, trade: dict):
    trade["conf_history"] = []
    while not t.resolved and time.time() < t.end_ts - CANCEL_DEADLINE_S:
        await asyncio.sleep(5.0)
        conf = await self._hold_confidence(t, trade)
        ask_now = await get_clob_price(trade["token_bought"], "buy")
        trade["conf_history"].append({
            "ts": time.time(),
            "score": conf,
            "ask": ask_now,
            "spot": await get_binance_price(t.asset_symbol),
        })
        action = _classify(conf)
        if action == "DEFAULT":
            if ask_now >= trade["tp_price"]:
                await self._close(t, trade, "TP_DEFAULT")
                return
        elif action == "PARTIAL":
            if ask_now >= trade["tp_price"] and not trade.get("partial_done"):
                await self._partial_close(t, trade, 0.5, "TP_PARTIAL")
                trade["partial_done"] = True
        elif action == "RAISE_TP":
            trade["tp_price"] = max(trade["tp_price"], trade["entry_price"] * 4.0)
            if ask_now >= trade["tp_price"]:
                await self._close(t, trade, "TP_RAISED")
                return
        else:  # HOLD
            trade["tp_price"] = None
            log.info(f"[HOLD] {t.asset} conf={conf:.2f} holding to resolution")
    await self._harvest_at_resolution(t, trade)
```

---

## Validation protocol — THREE PHASES

### Phase 1 — Baseline stabilization (weeks 1-2 post baseline-fix)

- No confidence scorer yet.
- Motor A runs with fixed TP (entry -> $1.00 at resolution).
- Motor C runs with fixed TP (entry * 4.0).
- Journal logs `spot_trajectory` and `opposite_ask_trajectory` every 5s for every open position from day 1.
- Goal: collect at least 50 resolved trades with full trajectory data.

### Phase 2 — Shadow mode (after N=50)

- Add `_hold_confidence()` scorer.
- Scorer RUNS but does NOT affect execution.
- Every 5s, compute score and log to journal entry.
- Let Motor A/C exit as Phase 1.
- Post-hoc, for each trade, simulate counterfactual:
  - "If we had used scorer tier X, what P&L?"
  - Compare actual P&L vs simulated for each tier.

Success criterion: for tier `HOLD` (score ≥ 0.75), simulated WR > 75% AND simulated EV > DEFAULT EV + 3%.
Failure: if HOLD tier never triggers (score rarely ≥ 0.75), or if its WR < DEFAULT WR, redesign.

### Phase 3 — Selective activation (after N=200 with shadow data)

- For each tier (PARTIAL, RAISE, HOLD) that shadow-validated, activate it live.
- Start with PARTIAL only (least risky — just locks in half the profit).
- After another 50 trades with PARTIAL live, activate RAISE.
- After another 50 with RAISE live, activate HOLD.

At each activation gate:
- Journal new trades.
- If live EV < shadow EV by >5%, rollback tier activation.

---

## Risks and caveats

1. **Overfitting risk.** 5 signals × 4 action tiers = 20 parameters. With N<100 resolved trades, pesos are heuristic, not learned.

2. **Correlation between signals.** Momentum_60s and persistence_score both capture short-term price direction — may double-count. Consider PCA or just alternative weighting.

3. **Regime dependency.** Momentum signals are noise in choppy markets. Add a regime-gate (ATR bucket) if validation shows drift.

4. **Sweet-spot trap.** If most trades never exceed score 0.55, HOLD never activates. Monitor score distribution during shadow mode.

5. **Slippage on exit.** When HOLD triggers and market reverses suddenly, default exit to "best bid at T-30s" must handle thin book scenarios.

6. **Cascading failure in HOLD tier.** If we rely on HOLD and it goes wrong, losses are magnified 2-5x vs DEFAULT. Hard stop: session drawdown > 15% of budget forces all tiers to DEFAULT.

---

## Parameter summary (first-tanteo, NOT calibrated)

| Parameter | Value | Source |
|---|---|---|
| Weight momentum | 0.30 | heuristic |
| Weight opp_ask | 0.25 | heuristic |
| Weight time | 0.20 | heuristic |
| Weight pnl | 0.15 | heuristic |
| Weight persistence | 0.10 | heuristic |
| Velocity thresh 60s | 0.001 (0.1%) | BTC 60s ATR approx |
| Velocity thresh 300s | 0.003 (0.3%) | BTC 5min ATR approx |
| DEFAULT tier upper | 0.30 | arbitrary |
| PARTIAL tier upper | 0.55 | arbitrary |
| RAISE tier upper | 0.75 | arbitrary |
| HOLD tier lower | 0.75 | arbitrary |
| Management poll interval | 5s | balance latency vs fees |
| Cancel deadline | T-30s | exit before resolve settlement |

All parameters SHOULD be tuned after N≥200 shadow trades via grid search + walk-forward validation.

---

## Integration points with existing codebase

| File | Change | Type |
|---|---|---|
| `scripts/lse_paper_sniper.py` | Add `_hold_confidence()` method | new method |
| `scripts/lse_paper_sniper.py` | Add `_manage_position()` loop | new method |
| `scripts/lse_paper_sniper.py` | Add `_partial_close()` helper | new method |
| `scripts/lse_paper_sniper.py` | Schedule `_manage_position()` as task after paper_buy | modify `_evaluate()` |
| `logs/lse_paper_journal.jsonl` | Journal entries gain `conf_history` array | schema change (additive) |
| `logs/lse_paper_journal.jsonl` | Exit events gain `exit_reason` enum ["TP_DEFAULT","TP_PARTIAL","TP_RAISED","HOLD_RESOLVE","STOP"] | schema change (additive) |

---

## Example journal entry (with scorer active)

```json
{
  "event": "paper_resolve",
  "asset": "BTC",
  "entry_price": 0.72,
  "exit_price": 1.00,
  "exit_reason": "HOLD_RESOLVE",
  "max_conf_score": 0.82,
  "final_conf_score": 0.78,
  "conf_history": [
    {"ts": 1776400000, "score": 0.35, "ask": 0.73, "spot": 74200},
    {"ts": 1776400005, "score": 0.48, "ask": 0.76, "spot": 74245},
    {"ts": 1776400010, "score": 0.61, "ask": 0.81, "spot": 74290},
    {"ts": 1776400015, "score": 0.75, "ask": 0.88, "spot": 74335},
    {"ts": 1776400020, "score": 0.82, "ask": 0.92, "spot": 74380}
  ],
  "would_tp_at": 0.85,
  "would_tp_pnl": 0.18,
  "actual_pnl": 0.28,
  "hold_edge": 0.10
}
```

`hold_edge` is the post-hoc benefit of HOLD vs DEFAULT — if positive, scorer worked.

---

## Open questions (to resolve during Phase 1-2)

1. Should the 5 weights be learned per-asset (BTC, ETH, SOL have different volatility profiles)?
2. Should regime (trending/choppy/vol-bucket) gate the weights or be a 6th signal?
3. Is 5-second poll interval appropriate or should it be 2s? (cost: more API calls; benefit: faster reaction)
4. Should PARTIAL percentage be dynamic (e.g., 30% at score 0.30, 50% at 0.45)?
5. Does HOLD need its own stop-loss (exit if ask drops back below entry even though trend was favorable)?

---

## Not in scope for this spec

- Execution of real orders (handled by separate live-mode scaffold)
- Cross-motor confidence sharing (Motor A's signals affecting Motor C sizing)
- Machine-learned confidence (logistic regression, random forest) — Phase 4 work
- Multi-asset correlation adjustments (crypto basket treatment)

---

**Next action:** hold this spec until Motor A stabilizes post baseline-fix with N≥50 trades. Revisit for Phase 2 shadow activation.
