# Polymarket CLOB V1 → V2 Migration Plan
**Cut-over date: April 28, 2026**

---

## Modules in `engine/modules/` that import `py_clob_client`

| # | Module | ClobClient | OrderArgs | PartialCreateOrderOptions | MarketOrderArgs | AssetType/Balance |
|---|--------|:----------:|:---------:|:-------------------------:|:---------------:|:-----------------:|
| 1 | `arb_scanner.py` | — | inline (L386) | — | — | — |
| 2 | `auto_btc.py` | top-level | top-level | top-level | — | — |
| 3 | `auto_eth.py` | top-level | top-level | top-level | — | — |
| 4 | `auto_gold.py` | top-level | top-level | top-level | — | — |
| 5 | `auto_oil.py` | top-level | top-level | top-level | — | — |
| 6 | `auto_sol.py` | top-level | top-level | top-level | — | — |
| 7 | `auto_stocks.py` | top-level | top-level | top-level | — | — |
| 8 | `auto_xrp.py` | top-level | top-level | top-level | — | — |
| 9 | `bracket_sniper.py` | — | inline (L636) | — | — | — |
| 10 | `btc_copy_trader.py` | top-level | top-level | — | — | — |
| 11 | `copy_trader.py` | top-level | top-level | — | — | inline (L2443) |
| 12 | `daily_btc.py` | top-level | top-level | top-level | — | — |
| 13 | `elite_copy_trader.py` | top-level | top-level | — | — | inline (L1597) |
| 14 | `haunter/haunter.py` | top-level | top-level | — | — | — |
| 15 | `latency_arb.py` | top-level | top-level | — | — | — |
| 16 | `market_maker.py` | top-level | top-level | — | **yes** | inline (L340) |
| 17 | `pattern_trader.py` | top-level | top-level | — | — | — |
| 18 | `vatic_sniper.py` | top-level | top-level | top-level | — | — |
| 19 | `weekly_crypto_trader.py` | top-level | top-level | top-level | — | — |
| 20 | `whale_detector.py` | inline (L193) | inline (L629) | — | — | — |
| 21 | `ws_broadcaster.py` | inline (L604) | inline (L667) | inline (L667) | — | — |

**Plus non-module files that also import V1:**
- `engine/main.py` — ClobClient top-level
- `core/live_bankroll.py` — ClobClient + AssetType/BalanceAllowanceParams (inline)
- `dashboard/server.py` — py_clob_client (confirm usage)
- `scripts/` — check_capital, redeem_all, sync_clob_balance, fire_sale_tp, lse_paper_sniper, motor_b/c, take_profit_now, urgent_take_profit

**Total engine/modules files requiring migration: 21**

---

## Per-module checklist

### All 21 modules — constructor change
- [ ] Replace `ClobClient(host, key=pk, chain_id=137)` → use `get_clob_client(host, pk, 137)` from `core.clob_factory`
- [ ] Remove top-level `from py_clob_client.client import ClobClient`

### All 21 modules — OrderArgs change
- [ ] Replace `from py_clob_client.clob_types import OrderArgs` → use `make_order_args(...)` from `core.clob_factory`
- [ ] **No field changes needed**: none of the modules pass `fee_rate_bps`, `nonce`, or `taker` in their `OrderArgs(...)` calls (confirmed by grep). The V2 `OrderArgsV2` drops those fields silently — zero code change inside the call sites once the factory is wired.

### Modules using `PartialCreateOrderOptions` (8 modules)
- [ ] Replace `from py_clob_client.clob_types import PartialCreateOrderOptions` → use `make_create_order_options(tick_size)` from `core.clob_factory`
Affects: `auto_btc`, `auto_eth`, `auto_gold`, `auto_oil`, `auto_sol`, `auto_stocks`, `auto_xrp`, `daily_btc`, `vatic_sniper`, `weekly_crypto_trader`, `ws_broadcaster`

### `market_maker.py` — MarketOrderArgs (extra work)
- [ ] `MarketOrderArgs` is renamed to `MarketOrderArgsV2` in V2 SDK; V2 package re-exports `MarketOrderArgs = MarketOrderArgsV2`.
- [ ] Import from `py_clob_client_v2.clob_types` — same field names, no breaking changes detected.
- [ ] Add a `make_market_order_args()` helper to `clob_factory.py` if needed.

### Modules using `AssetType` / `BalanceAllowanceParams` (inline imports)
- [ ] `copy_trader.py` L2443, `elite_copy_trader.py` L1597, `market_maker.py` L340, `core/live_bankroll.py`
- [ ] Both classes exist unchanged in `py_clob_client_v2.clob_types` — change only the package prefix.

### Fee accounting
- [ ] V2 no longer accepts `fee_rate_bps` in the order struct — fees are applied by the protocol at match time.
- [ ] Audit any P&L / fee estimation logic that reads `order.feeRateBps` from filled-order responses and update field names to match V2 response schema (likely `fee_details.fee_rate`).
- [ ] Modules to audit: `copy_trader`, `elite_copy_trader`, `market_maker`, `trade_journal`.

---

## Cut-over plan — April 28, 2026

### T-5 days (today, April 23)
- [x] Install `py_clob_client_v2==1.0.0` in venv
- [x] Create `core/clob_factory.py` (Version adapter, CLOB_VERSION env flag)
- [x] Create `tools/test_clob_v2.py` (smoke test against https://clob-v2.polymarket.com)
- [ ] Run smoke test, confirm `derive_api_key` + `get_markets` work

### T-3 days (April 25)
- [ ] Wire all 21 engine modules to use `clob_factory` helpers (replace imports one module at a time)
- [ ] Wire `engine/main.py`, `core/live_bankroll.py`, `dashboard/server.py`, `scripts/`
- [ ] Run full engine in dry-run with `CLOB_VERSION=v2 CLOB_HOST=https://clob-v2.polymarket.com`

### T-1 day (April 27)
- [ ] Run smoke test + dry-run overnight against V2 endpoint
- [ ] Confirm order placement (limit order, no fill) works via V2 client
- [ ] Confirm `get_balance_allowance` / `AssetType` calls work

### Cut-over (April 28, 00:01 UTC)
- [ ] Set `CLOB_VERSION=v2` in production `.env`
- [ ] Set `CLOB_HOST=https://clob-v2.polymarket.com` (update `core/config.py` CLOB_HOST default)
- [ ] Restart engine, tail logs for first 30 minutes
- [ ] Rollback path: set `CLOB_VERSION=v1` + restore old host — engine reverts instantly, no code change needed

---

## Known blockers / risks

1. **`MarketOrderArgs` in `market_maker.py`**: verify V2 SDK `MarketOrderArgsV2` `amount` / `price` semantics unchanged — could affect FOK market-order sizing.
2. **Fee response schema**: V2 filled-order responses may change field names for fee data. Check `trade_journal.py` and any PnL accounting before cut-over.
3. **`derive_api_key` nonce**: V2 may use a different nonce scheme. Smoke test will confirm.
4. **Inline lazy imports** (`arb_scanner`, `bracket_sniper`, `whale_detector`, `ws_broadcaster`): these are inside functions/conditionals — easy to miss in a bulk search-and-replace. Each must be changed at its call site, not at module top-level.
