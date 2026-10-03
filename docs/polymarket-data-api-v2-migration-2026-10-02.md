# Polymarket Data API v2 migration

Source: https://docs.polymarket.com/migrate/data-api-v1-to-v2

## Deadline and verified contract

Data API v1 retires on 2026-10-24. Both versions use
`https://data-api.polymarket.com`; v2 routes add `/v2`.

A read-only probe against the configured account returned HTTP 200 for both
`/positions` and `/v2/positions`. The v2 response has the documented
`{ "data": ..., "pagination": ... }` envelope. The account had no open
positions, so production code must use a recorded fixture before assuming all
position-row fields have been converted correctly.

| v1 behavior | v2 behavior |
| --- | --- |
| Bare JSON array/object | payload inside `data` |
| `limit` / `offset` | opaque `pagination.next_cursor` |
| camelCase fields | snake_case fields |
| `/positions` plus dedicated closed/redeem routes | `/v2/positions` with `status` |
| `market` filter | `condition` filter (max 20 ids) |

The important direct mappings are `/positions` -> `/v2/positions`,
`/activity` -> `/v2/activity`, `/trades` -> `/v2/trades`, `/value` ->
`/v2/value`, and `/closed-positions` -> `/v2/positions?status=CLOSED`.
`/v1/accounting/snapshot` remains on v1.

## Gengar impact

### Critical before the retirement date

1. `core/live_bankroll.py`: consumes `/positions` and `currentValue`.
2. `scripts/check_capital.py`: same capital calculation and `curPrice`.
3. `dashboard/server.py`: price refresh, position view and take-profit lookup.
4. `dashboard/frontend/app/api/positions/route.ts` and
   `dashboard/frontend/app/api/wallet-value/route.ts`.

### Operational next

Copy observers, trader analysis, redeem/take-profit scripts and intelligence
modules use v1 `positions`, `activity` or `trades`. Migrate their shared
fetching code before enabling any of them.

### Historical research

Wallet research scripts can stay unchanged as historical artifacts, but must
not be used for fresh collections after retirement.

## Implementation order

1. Add one `core/polymarket_data_api.py` read-only adapter. It must unwrap
   `data`, expose a cursor iterator, and normalize only documented field aliases
   while migration is in progress.
2. Migrate capital and dashboard routes to that adapter. Add fixtures for an
   empty response, an open position and a redeemable position.
3. Migrate copy/observer routes and cursor pagination. Never translate a v1
   `offset` loop mechanically.
4. Run v1/v2 shadow reads while v1 is still live; compare normalized position
   values, activity ids and pagination completion.
5. Switch runtime paths to v2 only after the shadow check passes. Keep
   `/v1/accounting/snapshot` unchanged.

No strategy, order, transaction or credential behavior changes in this audit.
