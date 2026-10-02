# TradFi Daily v2

## Objective

Make Gold, WTI and supported US equity daily Up/Down strategies observable and
executable in paper mode without changing the live AutoBTC pilot.

## Architecture

- `core/tradfi_market_catalog.py` owns market discovery and contract parsing.
- Signal modules keep ownership of their data source, threshold and sizing.
- Discovery tries deterministic daily slugs first, then Gamma `public-search`.
- Only active, accepting, binary Up/Down contracts for the requested ET date
  are eligible. Weekly, monthly and strike contracts are not substitutes.
- Contract metadata carries token IDs, tick size, liquidity and end time.
- Execution remains paper-locked. A later promotion requires at least 30
  resolved paper observations per model and a separate approval.

## Data Flow

1. Build the ET trading date with `America/New_York`.
2. Pre-discover the daily contract and parse its Gamma metadata.
3. Subscribe both token IDs to the shared CLOB book cache.
4. Generate the model signal from its existing source.
5. Validate price, spread, depth, tick size and remaining time.
6. Record the hypothetical order and eventual resolution in a model journal.

## Safety

- Gold and Oil retain `_PAPER_LOCKED=True`.
- Stocks retains `STOCKS_LOG_ONLY=True`.
- No daily contract means no trade; no fallback to weekly/strike products.
- Dynamic tick size replaces hardcoded tick assumptions.
- CLOB REST remains fallback when the WebSocket cache is cold.

## Validation

- Unit tests cover slug generation, daily-contract selection, date rejection,
  outcome/token mapping and dynamic tick parsing.
- Existing project tests must remain green.
- Public Gamma checks verify current Gold, WTI and stock contract discovery.
