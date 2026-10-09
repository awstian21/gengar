# AutoBTC pricing and spend repair — 2026-10-09

The AutoBTC execution path used `stake * (win_probability - entry_price) - fee` for EV even though a USDC stake buys `stake / entry_price` binary shares. It also recorded a losing fill as exactly `-stake`, omitting the taker fee paid at match time. The official current crypto taker rate is 0.07, while the path used 0.072.

The corrected pre-fee-notional ROI is `win_probability / entry_price - 1 - fee_rate * (1 - entry_price)`. A $1 buy at 0.50 with a 60% win probability and a 0.07 fee rate has a modeled ROI of 16.5%. The breakeven probability at 0.50 is 51.75%. The realized loss on a $2 pre-fee buy at 0.50 is $2.07 after the match fee.

The official SDK's market buy `amount` is a pre-fee notional. The AutoBTC adapter now also passes `max_spend` as an estimated all-in cap. On accepted fills, it reads returned `making_amount` and `taking_amount` so the journal records the actual pre-fee notional, share quantity, and average price. The original cap stays reserved until settlement. The SDK documents `max_spend` as an **estimate** based on recently resolved fee rates, so actual wallet debits still need reconciliation against exchange activity.

At the time of this pricing repair, AutoBTC incorrectly applied the historical BB+StochRSI `0.712` win rate to standalone RSI. That attribution was subsequently corrected: only the exact BB+StochRSI BTC signal receives `0.712`; RSI solo has no modeled probability or EV in paper and is rejected for real-money execution. The historical SMA5 `0.762` and dual-timeframe `0.889` figures also remain uncalibrated for current prices. This repair improves arithmetic and spend accounting; it does not demonstrate a profitable strategy.

The ten existing BTC quote-captured paper settlements all had `regime=unknown`. AutoBTC fetched only 30 15-minute bars while its regime classifier requires SMA50. The 15-minute request now asks for 51 bars (50 closed plus one forming), so future journal rows can carry a measured regime. Historical rows remain unchanged.

Validation: `python -m pytest tests -q` → 78 passed before the 51-bar fetch adjustment; the targeted test suite was repeated afterward. No orders were submitted as part of this repair.

Primary sources: https://docs.polymarket.com/trading/fees and https://docs.polymarket.com/trading/place-orders . Local evidence: `engine/modules/auto_btc.py`, `core/auto_btc_pricing.py`, `core/auto_btc_reporting.py`, and `core/polymarket_execution.py`.
