# AutoBTC Operator Guide

This guide explains how each team member can run an independent AutoBTC instance. Do not share wallets, private keys, Builder credentials, Relayer keys, or Telegram tokens between operators.

## 1. Prerequisites

- Python 3.11 or newer.
- A Polymarket account and a dedicated EVM signer for this bot.
- A Polymarket Builder API key, secret, and passphrase.
- A Telegram bot and destination chat if trade notifications are required.
- USDC available to fund the operator's Polymarket Deposit Wallet.

## 2. Install the project

```powershell
git clone https://github.com/awstian21/gengar.git
cd gengar
git checkout recovery/polymarket-2026-10-02
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

## 3. Create and fund a dedicated Deposit Wallet

1. Create a separate EVM signer for the bot. Keep its private key outside the repository.
2. Create Builder credentials in Polymarket's Builder settings.
3. Create or connect the Deposit Wallet through the current Polymarket Unified SDK using that signer and the Builder credentials. Save the resulting Deposit Wallet address in `POLYMARKET_PILOT_DEPOSIT_WALLET_ADDRESS`.
4. Request bridge addresses for that Deposit Wallet from `POST https://bridge.polymarket.com/deposit`.
5. Check `GET https://bridge.polymarket.com/supported-assets` and send a supported asset on the matching chain to the returned bridge address. The bridge converts it to pUSD, the collateral used for trading.
6. Confirm the pUSD balance before enabling live mode.

Use the current official references for wallet creation and funding:

- [Wallets and Authentication](https://docs.polymarket.com/trading/wallets-auth)
- [Deposit via Bridge](https://docs.polymarket.com/trading/bridge/deposit)
- [Supported Assets](https://docs.polymarket.com/trading/bridge/supported-assets)

## 4. Configure `.env`

Fill the copied `.env` file using the variable descriptions in `.env.example`.

Important details:

- `POLYMARKET_PRIVATE_KEY` is the private key of the dedicated signer. It is not a Builder API key or a Relayer API key.
- `POLYMARKET_PILOT_DEPOSIT_WALLET_ADDRESS` must be the Deposit Wallet created for that signer.
- `POLY_SIGNATURE_TYPE=3` identifies the Deposit Wallet flow.
- Keep `DRY_RUN=true` until the balance, signer, and reports have been verified.
- `.env` is ignored by Git. Never place secrets in source files, commits, tickets, or chat messages.

## 5. Validate before live trading

```powershell
python -m pytest tests\test_live_pilot_limits.py tests\test_auto_btc_market_discovery.py tests\test_polymarket_execution.py -q
```

The operator should also verify the Deposit Wallet collateral with the project's SecureClient flow. The balance must be sufficient for the configured Kelly sizing and the target market's minimum order size.

## 6. Start AutoBTC

For a live instance:

```powershell
$env:DRY_RUN='false'
$env:LIVE_PILOT='true'
$env:LIVE_AUTOBTC_KELLY='true'
python -m engine.live_pilot
```

The strategy trades BTC prediction markets only. It evaluates every UTC session and uses fractional Kelly sizing from available collateral. It still requires every technical and market-quality filter to pass before submitting an order.

## 7. Monitor and reports

- Telegram sends notifications when a position opens and closes.
- `logs/auto_btc_status_live_pilot.json` contains the latest scan and gate outcome.
- `logs/auto_btc_positions_live_pilot.json` lists open positions.
- `logs/auto_btc_journal_live_pilot.jsonl` records trade history.
- The local WebSocket feed is available at `ws://localhost:8000/ws/stream`.

## 8. Stop the process

Use `Ctrl+C` in the terminal that launched AutoBTC. Do not terminate a process while a transaction is actively being submitted; wait for the result first.
