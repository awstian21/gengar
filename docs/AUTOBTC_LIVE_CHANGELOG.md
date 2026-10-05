# AutoBTC: Live Trading Changes

## Wallet and collateral

- A dedicated Deposit Wallet was created for the bot. Its local signer loads the private key only from `POLYMARKET_PRIVATE_KEY`.
- Builder and Relayer credentials remain in use for authentication and gasless transactions; they do not replace the wallet signature.
- Collateral was converted to pUSD through Polymarket's official bridge. The trading wallet reports `$16.850295` in collateral.
- `.env` and local secret backups are ignored by Git. No private keys, API keys, or tokens are committed.

## AutoBTC execution

- The live process trades BTC only through the dedicated Deposit Wallet.
- The fixed pilot limits (`$1` per order, one position, and `$2` daily loss) were replaced with fractional-Kelly sizing based on available collateral.
- Deployable capital is calculated at startup as 85% of collateral. With `$16.850295`, the current deployment budget is `$14.32`.
- Signals retain the validated technical filters: BB/StochRSI, SMA5, RSI, ATR, volume, price, and liquidity.
- The 13:00 UTC exclusion was removed. AutoBTC now evaluates every UTC trading session.

## Reporting and monitoring

- Position opens and closes are sent to the configured Telegram chat through `@GengarxHaunter_bot`.
- Runtime status: `logs/auto_btc_status_live_pilot.json`.
- Open positions: `logs/auto_btc_positions_live_pilot.json`.
- Trading journal: `logs/auto_btc_journal_live_pilot.jsonl`.

## Current status

AutoBTC is running in live mode. It submits an order only after a signal passes every configured filter; no open trade does not indicate a process failure.
