# AutoBTC: perps positioning and BTC options max pain (9 Oct 2026)

## What was recovered

The older [BTC strategy v2 study](btc_strategy_v2.md) already tested an extreme long/short ratio with Bollinger signals. It found 15 directional wins in 24 signals (62.5%, reported p=0.15). That small, recent overlap is exploratory. Its fixed-payout EV was not based on executable Polymarket asks and current fees. The file named `liquidations_data.json` held taker buy/sell volume after the liquidation endpoint failed; it is not a liquidation map. None of these figures warrants increasing Kelly or claiming an established edge.

## Two separate paper features

1. **Perps crowding / possible long or short pain.** Read the last closed Binance USD-M 15-minute top-trader *position* share. Preserve top-trader *account* share, global account share, taker buy/sell volume and aggregate ADL risk as distinct observations. Mark >=60% long positions as crowded longs and <=40% as crowded shorts. These thresholds are exploratory. A downside squeeze of crowded longs or upside squeeze of crowded shorts is a hypothesis, not an observed liquidation level. Exact liquidation prices require entry-price and leverage distributions that these endpoints do not supply. Each feed carries its own period end, and a missing/stale feed remains unavailable.
2. **Options max pain.** Join Deribit BTC option instruments with open interest, then, *separately for each future expiry*, select the strike where total intrinsic call/put payout at settlement is minimal. Keep the nearest two expiries, OI in BTC, distance from the signal's BTC spot, and source fetch time. This is Deribit-specific options positioning, not a 15-minute price target or a liquidation map. Option OI is a snapshot, not a historical reconstruction.

AutoBTC now stores both contexts with BTC signals, paper positions, and resolution rows. Both `confidence_adjustment` fields remain `null`: the strategy, trade direction, Kelly size and execution guards are unchanged. The first live read-only snapshot returned complete closed Binance 15-minute positioning and two Deribit expiries. The first Binance request timed out at five seconds; a repeat with a 12-second timeout succeeded. No trade was sent during this probe.

## Validation needed before use in decisions

Pair each paper entry with its executable ask, spread, fee, outcome, top-down regime and OI context. Compare baseline against a predeclared crowding interaction and a *separate* expiry-aware options interaction on later out-of-sample signals. Do not use a feature if its source snapshot came after the decision time. Report sample sizes, net P&L, drawdown and uncertainty by regime. A filter or Kelly adjustment needs stable improvement after costs across later days, not just a higher in-sample win rate.

## Sources

- Local: `research/btc_strategy_v2.md`, `research/run_backtest_v2.py`, `research/liquidations_data.json`, `core/market_pain.py`, `engine/modules/auto_btc.py`.
- [Binance USD-M market data API](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data).
- [Deribit option book summaries](https://docs.deribit.com/api-reference/market-data/public-get_book_summary_by_currency.md) and [instruments](https://docs.deribit.com/api-reference/market-data/public-get_instruments.md).
