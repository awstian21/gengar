# GENGAR Filters Catalog

> **Purpose:** single source of truth for every numeric filter, threshold, and guardrail currently active in the trading engine. The self-improve skill uses this file to verify post-change regressions and to ground optimization proposals.
>
> **Convention:** every entry cites `file:line` and the value at the time the catalog was last synced. The audit always **re-reads the live code** before trusting a citation — if a line number drifted, update this file.
>
> **Last synced:** 2026-04-09 (commit 29845d4). If the current commit differs, verify citations before writing the audit.

---

## 1. Capital allocation (copy_trader.py)

**File:** `engine/modules/copy_trader.py`

| Key | Line | Value | Meaning |
|---|---|---|---|
| `CAPITAL_PLAN.base_budget` | 219 | `3.50` | $ per leader before milestone unlocks |
| `CAPITAL_PLAN.unlock_per_milestone` | 220 | `5.0` | Extra $ unlocked when a milestone is hit |
| `CAPITAL_PLAN.milestones` | 221 | `[200, 300, 500, 1000]` | Bankroll thresholds |
| `CAPITAL_PLAN.reserve_pct` | 222 | `0.10` | 10% kept as reserve on copy budget |
| `CAPITAL_RULES.hard_reserve_pct` | 228 | `0.10` | 10% absolute reserve of copy budget |
| `CAPITAL_RULES.max_deployed_pct` | 229 | `0.90` | Max 90% deployed simultaneously |
| `CAPITAL_RULES.per_trade_max_pct` | 230 | `0.05` | Max 5% per individual trade |
| `CAPITAL_RULES.stop_loss_balance` | 231 | `5.00` | Stop copy module if balance < $5 |
| `CAPITAL_RULES.max_open_positions` | 232 | `5` | Max open positions (global) |
| `CAPITAL_RULES.max_per_type` | 233 | `3` | Max per market type (sports/crypto/etc.) |
| `CAPITAL_RULES.max_per_leader` | 234 | `1` | Max per leader (no averaging down) |
| `CAPITAL_RULES.drawdown_pause` | 235 | `0.20` | Pause if session PnL < -20% of copy budget |

## 2. Copy trader price bands (copy_trader.py)

| Key | Line | Value | Meaning |
|---|---|---|---|
| `_MIN_COPY_PRICE` | 396 | `0.65` | Only copy if leader entered ≥ $0.65 |
| `_MAX_COPY_PRICE` | 397 | `0.92` | Do not copy near-resolved markets |
| `RISK.max_trade_usdc` | 240 | `2.00` | $2 max per copy trade |
| `RISK.min_price` | 241 | `0.55` | Hard lower bound (fallback) |
| `RISK.max_price` | 242 | `0.92` | Hard upper bound |
| `RISK.max_slippage` | 243 | `0.20` | 20% max slippage |
| `RISK.min_size` | 244 | `5.0` | Polymarket minimum contract size |
| `RISK.kelly_max_fraction` | 250 | `0.08` | Kelly cap for copy trader |
| `RISK.stop_loss_fraction` | 251 | `0.50` | SL at 50% of entry |
| `TAKER_FEE_RATE` | 258 | `0.02` | 2% fee assumption for EV math |
| `MIN_EV_USDC` | 259 | `-0.001` | Floor for EV acceptance |

## 3. Kelly engine (kelly_engine.py)

| Key | Line | Value | Meaning |
|---|---|---|---|
| `_LOCKUP_K_MIN` | 22 | `0.05` | Kelly multiplier floor (long-dated markets) |
| `_LOCKUP_K_MAX` | 23 | `0.50` | Kelly multiplier ceiling (same-day) |
| `_LOCKUP_HALF_DAYS` | 24 | `7.0` | Half-life of lockup penalty |
| `_LATENCY_HALF_MS` | 25 | `400.0` | p_fill halves every 400ms of latency |
| `_TAKER_FEE` | 26 | `0.0180` | Static fee used when v2 not invoked |
| `_MIN_KELLY_USDC` | 28 | `0.50` | Smallest executable stake |
| `taker_fee_v2.crypto` | 48 | `0.072` | CLOB v2 crypto feeRate (max 1.80% at p=0.5) |
| `taker_fee_v2.sports` | 49 | `0.030` | CLOB v2 sports feeRate |
| `taker_fee_v2.politics` | 50 | `0.040` | CLOB v2 politics feeRate |
| `taker_fee_v2.geopolitics` | 52 | `0.000` | Free category |

## 4. Latency arb (latency_arb.py)

| Key | Line | Value | Meaning |
|---|---|---|---|
| `ARB_CFG.gap_min_s` | 55 | `1.5` | Min lag CEX vs oracle to consider |
| `ARB_CFG.gap_max_s` | 56 | `10` | Max lag window |
| `ARB_CFG.taker_fee` | 57 | `0.020` | Fee assumption for lag arb |
| `_SIGMA_FALLBACK` | (search `_SIGMA_FALLBACK`) | `0.003` target | Fallback 5-min vol estimate |
| `ASSET_MAP` | 27 | `{btcusdt, ethusdt, solusdt}` | Assets monitored |

## 5. Whale detector (whale_detector.py)

| Key | Line | Value | Meaning |
|---|---|---|---|
| `MIN_WHALE_USDC` | 30 | `20.0` | Min single-tx to qualify as whale |
| `MIN_PRICE` | 31 | `0.50` | Entry price band lower bound |
| `MAX_PRICE` | 32 | `0.90` | Entry price band upper bound |
| `MAX_COPY_USDC` | 33 | `3.00` | Max size per whale copy |

## 6. Zero-sum arb scanner (arb_scanner.py)

| Key | Line (search constant) | Value | Meaning |
|---|---|---|---|
| `TAKER_FEE` | ~38 | `0.020` | 2% per leg |
| `MIN_NET_EDGE` | ~39 | `0.010` | 1% min net edge after 2×fee + gas |

## 7. Core config (core/config.py)

| Key | Line | Default | Meaning |
|---|---|---|---|
| `bankroll_usdc` | 40 | `50` | Fallback bankroll if live query fails |
| `kelly_fraction` | 41 | `0.25` | Global Kelly fraction cap |
| `max_daily_loss_usdc` | 42 | `10` | Daily loss circuit breaker |
| `dry_run` | 43 | `true` | Paper trading mode |
| `haunter_budget_usdc` | 44 | `5.0` | Haunter module budget |

---

## 8. Known-good invariants (regression checks)

The audit Phase 2 verifies these expressions evaluate to `True`:

```
0.015 ≤ copy_trader.TAKER_FEE_RATE ≤ 0.025
0.016 ≤ kelly_engine._TAKER_FEE    ≤ 0.020
arb_scanner.TAKER_FEE              == 0.020
0.55  ≤ copy_trader._MIN_COPY_PRICE ≤ 0.70
copy_trader._MAX_COPY_PRICE        ≤ 0.92
copy_trader.RISK.kelly_max_fraction ≤ 0.10
0 <   copy_trader.CAPITAL_RULES.per_trade_max_pct ≤ 0.05
copy_trader.CAPITAL_RULES.max_open_positions ≤ 8
0.15 ≤ copy_trader.CAPITAL_RULES.drawdown_pause ≤ 0.25
copy_trader.CAPITAL_RULES.stop_loss_balance > 0
whale_detector.MIN_WHALE_USDC ≥ 20.0
1.5  ≤ latency_arb.ARB_CFG.gap_min_s ≤ 4.0
latency_arb.ARB_CFG.taker_fee ∈ {0.018, 0.020}
arb_scanner.MIN_NET_EDGE ≥ 0.005
core.config.CONFIG.max_daily_loss_usdc > 0
core.config.CONFIG.kelly_fraction ≤ 0.30
```

A violation is **not automatically a bug** — it may be an intentional tuning change. But it **is** a finding that must appear in the audit with a rationale (either "this was an intentional tune based on X" or "this is a regression, revert to Y").

---

## 9. Market-type classification keywords (copy_trader / trade_journal)

**File:** `engine/modules/trade_journal.py`, `_CRYPTO_KW_EXACT`, `_CRYPTO_KW_TOKEN`, `_SPORTS_KW`, etc.

The audit does not enumerate every keyword — too many and they drift. Instead:
- Verify the keyword lists are still present and non-empty
- Verify at least one recent journal entry classified to each major type (sports, crypto_5m, politics, other)
- If any type has zero entries across the last 50 trades, note it as a coverage gap

---

## 10. How to use this catalog in an audit

1. Before Phase 2, **re-read** every cited file+line to confirm the value in the catalog matches reality.
2. If a line drifted (e.g. constant moved from line 228 to 231 because someone added 3 lines above), **update this catalog** before continuing.
3. Cite this catalog by key name in the audit report (e.g. "`CAPITAL_RULES.per_trade_max_pct` was lowered from 0.05 to 0.03 in commit abc1234 without rationale — finding OPT-03").
4. Treat any constant **not yet in this catalog** but present in `engine/modules/*.py` as a "newly discovered filter" and add it. The catalog is meant to grow.

---

## 11. Deliberate non-coverage

This catalog does **not** track:
- Per-leader configuration in `LEADERS` list (it changes too often; use `leaderboard.json` instead)
- Individual market IDs or token IDs (ephemeral)
- UI/dashboard thresholds (not capital risk)
- Backtest tuning parameters in `research/` (offline only)

If an audit uncovers a filter in one of these areas that materially affects capital risk, **promote it** to this catalog.
