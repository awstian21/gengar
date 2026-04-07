# AutoBTC Backtest v2 — Comprehensive Report
_Generated: 2026-04-07 02:12 UTC_

## Dataset Summary

- **binance_15m**: 3000 candles, 2026-03-06 → 2026-04-06
- **binance_5m**: 3000 candles, 2026-03-27 → 2026-04-06
- **bitstamp_15m**: 8640 candles, 2026-01-07 → 2026-04-07
- **bitstamp_5m**: 25920 candles, 2026-01-07 → 2026-04-07

## Strategy Definitions

| ID | Name | Description |
|----|------|-------------|
| A  | BB_STOCHRSI       | BB(20,2.25) + StochRSI <20/>80 — current baseline |
| B  | SMA5_05           | Price vs SMA5, ±0.5% threshold |
| C  | EMA5_05           | Price vs EMA5, ±0.5% |
| D  | TEMA21_05         | Price vs TEMA21, ±0.5% |
| E  | HMA14_05          | Price vs HMA14, ±0.5% |
| F  | VWAP_05           | Price vs daily VWAP, ±0.5% |
| G  | VWAP_03           | Price vs daily VWAP, ±0.3% |
| H  | BB_STOCHRSI_VOL   | BB+StochRSI + volume spike (>1.3x MA20) |
| I  | BB_STOCHRSI_VWAP  | BB+StochRSI AND correct side of VWAP |
| J  | SMA5_BB_UNION     | SMA5_05 OR BB_STOCHRSI (either fires) |
| K  | SMA5_EMA5_AGREE   | SMA5 AND EMA5 agree direction |
| L  | TRIPLE_AGREE      | SMA5 + EMA5 + VWAP all agree |
| M  | BB_LOOSE          | BB(20,2.0) + StochRSI (relaxed) |
| N  | BB_LOOSE_SMA5     | BB(20,2.0) OR SMA5_05 (max trades) |
| O  | ATR_FILTER        | BB_STOCHRSI, ATR filter 50-200 |

## Backtest Results — Binance 15m (entry@0.55, fee=2%)

| strategy           | n    | wins | losses | wr     | ev_per_trade | trades_per_day |
| ------------------ | ---- | ---- | ------ | ------ | ------------ | -------------- |
| L_TRIPLE_AGREE     | 87   | 55   | 32     | 0.6322 | 0.0712       | 2.78           |
| E_HMA14_05         | 179  | 107  | 72     | 0.5978 | 0.0368       | 5.73           |
| C_EMA5_05          | 114  | 68   | 46     | 0.5965 | 0.0355       | 3.65           |
| K_SMA5_EMA5_AGREE  | 109  | 65   | 44     | 0.5963 | 0.0353       | 3.49           |
| O_ATR_FILTER       | 52   | 31   | 21     | 0.5962 | 0.0352       | 1.66           |
| M_BB_LOOSE         | 240  | 142  | 98     | 0.5917 | 0.0307       | 7.68           |
| D_TEMA21_05        | 233  | 133  | 100    | 0.5708 | 0.0098       | 7.46           |
| A_BB_STOCHRSI      | 149  | 85   | 64     | 0.5705 | 0.0095       | 4.77           |
| I_BB_STOCHRSI_VWAP | 144  | 82   | 62     | 0.5694 | 0.0084       | 4.61           |
| N_BB_LOOSE_SMA5    | 338  | 192  | 146    | 0.568  | 0.007        | 10.82          |
| H_BB_STOCHRSI_VOL  | 111  | 62   | 49     | 0.5586 | -0.0024      | 3.55           |
| J_SMA5_BB_UNION    | 256  | 141  | 115    | 0.5508 | -0.0102      | 8.19           |
| B_SMA5_05          | 178  | 97   | 81     | 0.5449 | -0.0161      | 5.7            |
| F_VWAP_05          | 1193 | 639  | 554    | 0.5356 | -0.0254      | 38.19          |
| G_VWAP_03          | 1737 | 918  | 819    | 0.5285 | -0.0325      | 55.6           |

## Backtest Results — Binance 5m (entry@0.55, fee=2%)

| strategy           | n    | wins | losses | wr     | ev_per_trade | trades_per_day |
| ------------------ | ---- | ---- | ------ | ------ | ------------ | -------------- |
| C_EMA5_05          | 17   | 11   | 6      | 0.6471 | 0.0861       | 1.63           |
| L_TRIPLE_AGREE     | 17   | 11   | 6      | 0.6471 | 0.0861       | 1.63           |
| K_SMA5_EMA5_AGREE  | 17   | 11   | 6      | 0.6471 | 0.0861       | 1.63           |
| I_BB_STOCHRSI_VWAP | 113  | 66   | 47     | 0.5841 | 0.0231       | 10.85          |
| O_ATR_FILTER       | 100  | 58   | 42     | 0.58   | 0.019        | 9.6            |
| A_BB_STOCHRSI      | 128  | 73   | 55     | 0.5703 | 0.0093       | 12.29          |
| D_TEMA21_05        | 37   | 21   | 16     | 0.5676 | 0.0066       | 3.55           |
| J_SMA5_BB_UNION    | 145  | 81   | 64     | 0.5586 | -0.0024      | 13.92          |
| M_BB_LOOSE         | 238  | 132  | 106    | 0.5546 | -0.0064      | 22.86          |
| N_BB_LOOSE_SMA5    | 254  | 140  | 114    | 0.5512 | -0.0098      | 24.39          |
| F_VWAP_05          | 975  | 534  | 441    | 0.5477 | -0.0133      | 93.63          |
| G_VWAP_03          | 1543 | 815  | 728    | 0.5282 | -0.0328      | 148.18         |
| H_BB_STOCHRSI_VOL  | 91   | 48   | 43     | 0.5275 | -0.0335      | 8.74           |
| E_HMA14_05         | 37   | 19   | 18     | 0.5135 | -0.0475      | 3.55           |
| B_SMA5_05          | 36   | 18   | 18     | 0.5    | -0.061       | 3.46           |

## Out-of-Sample: Bitstamp 15m (entry@0.55)

| strategy           | n    | wins | losses | wr     | ev_per_trade | trades_per_day |
| ------------------ | ---- | ---- | ------ | ------ | ------------ | -------------- |
| H_BB_STOCHRSI_VOL  | 352  | 202  | 150    | 0.5739 | 0.0129       | 3.91           |
| A_BB_STOCHRSI      | 448  | 255  | 193    | 0.5692 | 0.0082       | 4.98           |
| I_BB_STOCHRSI_VWAP | 433  | 245  | 188    | 0.5658 | 0.0048       | 4.81           |
| M_BB_LOOSE         | 740  | 411  | 329    | 0.5554 | -0.0056      | 8.22           |
| N_BB_LOOSE_SMA5    | 1156 | 622  | 534    | 0.5381 | -0.0229      | 12.85          |
| O_ATR_FILTER       | 142  | 76   | 66     | 0.5352 | -0.0258      | 1.58           |
| E_HMA14_05         | 793  | 423  | 370    | 0.5334 | -0.0276      | 8.81           |
| D_TEMA21_05        | 960  | 512  | 448    | 0.5333 | -0.0277      | 10.67          |
| J_SMA5_BB_UNION    | 936  | 497  | 439    | 0.531  | -0.03        | 10.4           |
| F_VWAP_05          | 3669 | 1947 | 1722   | 0.5307 | -0.0303      | 40.77          |
| G_VWAP_03          | 5123 | 2684 | 2439   | 0.5239 | -0.0371      | 56.93          |
| B_SMA5_05          | 717  | 375  | 342    | 0.523  | -0.038       | 7.97           |
| K_SMA5_EMA5_AGREE  | 467  | 244  | 223    | 0.5225 | -0.0385      | 5.19           |
| C_EMA5_05          | 485  | 252  | 233    | 0.5196 | -0.0414      | 5.39           |
| L_TRIPLE_AGREE     | 384  | 199  | 185    | 0.5182 | -0.0428      | 4.27           |

## ATR Range Optimization (BB+StochRSI, Binance 15m)

| atr_range | n   | wr     | ev_055  | trades_day |
| --------- | --- | ------ | ------- | ---------- |
| 50-150    | 24  | 0.5417 | -0.0193 | 0.77       |
| 80-300    | 121 | 0.562  | 0.001   | 3.87       |
| 100-400   | 137 | 0.5693 | 0.0083  | 4.39       |
| 50-500    | 148 | 0.5676 | 0.0066  | 4.74       |
| No filter | 149 | 0.5705 | 0.0095  | 4.77       |

## Dual-Timeframe Analysis (Binance BB+StochRSI)

| Mode       | WR      | N trades |
|------------|---------|----------|
| 15m only   | 57.0%  | 149 |
| 5m only    | 57.0%  | 128 |
| Dual TF    | 50.0%  | 14 |

Dual TF = 15m signal confirmed by 5m signal in same direction within same 15m window.

## EV Simulation Table (Binance 15m, stake=$3 per trade)

```
Strategy               |    @0.50 |    @0.55 |    @0.60 |  Trades/d |  Est$/d@$3
--------------------------------------------------------------------------------
L_TRIPLE_AGREE         |   +$0.37 |   +$0.21 |   +$0.06 |       2.8 |     +$0.59
E_HMA14_05             |   +$0.26 |   +$0.11 |   -$0.04 |       5.7 |     +$0.63
C_EMA5_05              |   +$0.26 |   +$0.11 |   -$0.05 |       3.6 |     +$0.39
K_SMA5_EMA5_AGREE      |   +$0.26 |   +$0.11 |   -$0.05 |       3.5 |     +$0.37
O_ATR_FILTER           |   +$0.26 |   +$0.11 |   -$0.05 |       1.7 |     +$0.18
```

## Entry Price EV Sensitivity (Top 3 strategies, Binance 15m)

| strategy       | 0.45   | 0.5    | 0.55   | 0.6     | 0.65    |
| -------------- | ------ | ------ | ------ | ------- | ------- |
| C_EMA5_05      | 0.1375 | 0.0865 | 0.0355 | -0.0155 | -0.0665 |
| E_HMA14_05     | 0.1388 | 0.0878 | 0.0368 | -0.0142 | -0.0652 |
| L_TRIPLE_AGREE | 0.1732 | 0.1222 | 0.0712 | 0.0202  | -0.0308 |

## Key Findings

1. Signal logic uses `.shift(1)` — no lookahead bias.
2. Outcome = next candle direction (close[t+1] vs close[t]).
3. EV formula: `wr * (1-entry) - (1-wr) * entry - fee * entry` (fee=2%).
4. Bitstamp data is out-of-sample validation (different exchange).
5. Dual-TF confirmation filters for higher-conviction entries.
