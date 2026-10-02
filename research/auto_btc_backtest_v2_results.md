# AutoBTC Backtest v2 — Comprehensive Report
_Generated: 2026-08-08 23:50 UTC_

## Dataset Summary

- **binance_15m**: 4000 candles, 2026-03-06 → 2026-08-08
- **binance_5m**: 4000 candles, 2026-03-27 → 2026-08-08
- **bitstamp_15m**: 8640 candles, 2026-05-11 → 2026-08-08
- **bitstamp_5m**: 25920 candles, 2026-05-10 → 2026-08-08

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

## Backtest Results — Binance 15m (entry@0.55, official crypto taker fee)

| strategy           | n    | wins | losses | wr     | ev_per_trade | trades_per_day |
| ------------------ | ---- | ---- | ------ | ------ | ------------ | -------------- |
| L_TRIPLE_AGREE     | 94   | 58   | 36     | 0.617  | 0.0497       | 0.6            |
| E_HMA14_05         | 209  | 121  | 88     | 0.5789 | 0.0116       | 1.34           |
| K_SMA5_EMA5_AGREE  | 121  | 70   | 51     | 0.5785 | 0.0112       | 0.78           |
| M_BB_LOOSE         | 327  | 187  | 140    | 0.5719 | 0.0045       | 2.1            |
| C_EMA5_05          | 129  | 73   | 56     | 0.5659 | -0.0014      | 0.83           |
| D_TEMA21_05        | 267  | 150  | 117    | 0.5618 | -0.0055      | 1.72           |
| I_BB_STOCHRSI_VWAP | 201  | 112  | 89     | 0.5572 | -0.0101      | 1.29           |
| A_BB_STOCHRSI      | 209  | 116  | 93     | 0.555  | -0.0123      | 1.34           |
| N_BB_LOOSE_SMA5    | 434  | 240  | 194    | 0.553  | -0.0143      | 2.79           |
| B_SMA5_05          | 199  | 107  | 92     | 0.5377 | -0.0296      | 1.28           |
| J_SMA5_BB_UNION    | 326  | 175  | 151    | 0.5368 | -0.0305      | 2.1            |
| F_VWAP_05          | 1453 | 775  | 678    | 0.5334 | -0.0339      | 9.34           |
| O_ATR_FILTER       | 98   | 52   | 46     | 0.5306 | -0.0367      | 0.63           |
| G_VWAP_03          | 2166 | 1141 | 1025   | 0.5268 | -0.0405      | 13.93          |
| H_BB_STOCHRSI_VOL  | 150  | 78   | 72     | 0.52   | -0.0473      | 0.96           |

## Backtest Results — Binance 5m (entry@0.55, official crypto taker fee)

| strategy           | n    | wins | losses | wr     | ev_per_trade | trades_per_day |
| ------------------ | ---- | ---- | ------ | ------ | ------------ | -------------- |
| L_TRIPLE_AGREE     | 17   | 11   | 6      | 0.6471 | 0.0797       | 0.13           |
| O_ATR_FILTER       | 111  | 62   | 49     | 0.5586 | -0.0088      | 0.82           |
| I_BB_STOCHRSI_VWAP | 140  | 78   | 62     | 0.5571 | -0.0102      | 1.04           |
| F_VWAP_05          | 1077 | 590  | 487    | 0.5478 | -0.0195      | 8.0            |
| M_BB_LOOSE         | 316  | 173  | 143    | 0.5475 | -0.0199      | 2.35           |
| N_BB_LOOSE_SMA5    | 333  | 181  | 152    | 0.5435 | -0.0238      | 2.47           |
| A_BB_STOCHRSI      | 164  | 89   | 75     | 0.5427 | -0.0246      | 1.22           |
| J_SMA5_BB_UNION    | 182  | 97   | 85     | 0.533  | -0.0344      | 1.35           |
| G_VWAP_03          | 1771 | 937  | 834    | 0.5291 | -0.0382      | 13.15          |
| K_SMA5_EMA5_AGREE  | 21   | 11   | 10     | 0.5238 | -0.0435      | 0.16           |
| H_BB_STOCHRSI_VOL  | 107  | 55   | 52     | 0.514  | -0.0533      | 0.79           |
| E_HMA14_05         | 47   | 24   | 23     | 0.5106 | -0.0567      | 0.35           |
| C_EMA5_05          | 24   | 12   | 12     | 0.5    | -0.0673      | 0.18           |
| D_TEMA21_05        | 62   | 30   | 32     | 0.4839 | -0.0835      | 0.46           |
| B_SMA5_05          | 40   | 18   | 22     | 0.45   | -0.1173      | 0.3            |

## Out-of-Sample: Bitstamp 15m (entry@0.55)

| strategy           | n    | wins | losses | wr     | ev_per_trade | trades_per_day |
| ------------------ | ---- | ---- | ------ | ------ | ------------ | -------------- |
| L_TRIPLE_AGREE     | 182  | 103  | 79     | 0.5659 | -0.0014      | 2.02           |
| M_BB_LOOSE         | 772  | 431  | 341    | 0.5583 | -0.009       | 8.58           |
| I_BB_STOCHRSI_VWAP | 438  | 240  | 198    | 0.5479 | -0.0194      | 4.87           |
| A_BB_STOCHRSI      | 452  | 247  | 205    | 0.5465 | -0.0209      | 5.02           |
| N_BB_LOOSE_SMA5    | 970  | 529  | 441    | 0.5454 | -0.022       | 10.78          |
| K_SMA5_EMA5_AGREE  | 212  | 114  | 98     | 0.5377 | -0.0296      | 2.36           |
| O_ATR_FILTER       | 307  | 165  | 142    | 0.5375 | -0.0299      | 3.41           |
| E_HMA14_05         | 385  | 206  | 179    | 0.5351 | -0.0323      | 4.28           |
| J_SMA5_BB_UNION    | 683  | 365  | 318    | 0.5344 | -0.0329      | 7.59           |
| C_EMA5_05          | 216  | 115  | 101    | 0.5324 | -0.0349      | 2.4            |
| F_VWAP_05          | 2723 | 1447 | 1276   | 0.5314 | -0.0359      | 30.26          |
| B_SMA5_05          | 372  | 197  | 175    | 0.5296 | -0.0378      | 4.13           |
| G_VWAP_03          | 4251 | 2234 | 2017   | 0.5255 | -0.0418      | 47.24          |
| H_BB_STOCHRSI_VOL  | 318  | 166  | 152    | 0.522  | -0.0453      | 3.53           |
| D_TEMA21_05        | 462  | 235  | 227    | 0.5087 | -0.0587      | 5.13           |

## ATR Range Optimization (BB+StochRSI, Binance 15m)

| atr_range | n   | wr     | ev_055  | trades_day |
| --------- | --- | ------ | ------- | ---------- |
| 50-150    | 63  | 0.4921 | -0.0753 | 0.41       |
| 80-300    | 158 | 0.5443 | -0.023  | 1.02       |
| 100-400   | 167 | 0.5509 | -0.0164 | 1.07       |
| 50-500    | 197 | 0.5431 | -0.0242 | 1.27       |
| No filter | 209 | 0.555  | -0.0123 | 1.34       |

## Dual-Timeframe Analysis (Binance BB+StochRSI)

| Mode       | WR      | N trades |
|------------|---------|----------|
| 15m only   | 55.5%  | 209 |
| 5m only    | 54.3%  | 164 |
| Dual TF    | 47.1%  | 17 |

Dual TF = 15m signal confirmed by 5m signal in same direction within same 15m window.

## EV Simulation Table (Binance 15m, stake=$3 per trade)

```
Strategy               |    @0.50 |    @0.55 |    @0.60 |  Trades/d |  Est$/d@$3
--------------------------------------------------------------------------------
L_TRIPLE_AGREE         |   +$0.30 |   +$0.15 |   +$0.00 |       0.6 |     +$0.09
E_HMA14_05             |   +$0.18 |   +$0.03 |   -$0.11 |       1.3 |     +$0.05
K_SMA5_EMA5_AGREE      |   +$0.18 |   +$0.03 |   -$0.11 |       0.8 |     +$0.03
M_BB_LOOSE             |   +$0.16 |   +$0.01 |   -$0.13 |       2.1 |     +$0.03
C_EMA5_05              |   +$0.15 |   -$0.00 |   -$0.15 |       0.8 |      -$0.0
```

## Entry Price EV Sensitivity (Top 3 strategies, Binance 15m)

| strategy          | 0.45   | 0.5    | 0.55   | 0.6     | 0.65    |
| ----------------- | ------ | ------ | ------ | ------- | ------- |
| E_HMA14_05        | 0.1116 | 0.0614 | 0.0116 | -0.0379 | -0.087  |
| K_SMA5_EMA5_AGREE | 0.1112 | 0.061  | 0.0112 | -0.0383 | -0.0874 |
| L_TRIPLE_AGREE    | 0.1497 | 0.0995 | 0.0497 | 0.0002  | -0.0489 |

## Key Findings

1. Signal logic uses `.shift(1)` — no lookahead bias.
2. Outcome = next candle direction (close[t+1] vs close[t]).
3. EV formula: `wr * (1-entry) - (1-wr) * entry - 0.07 * entry * (1-entry)`.
4. Bitstamp data is out-of-sample validation (different exchange).
5. Dual-TF confirmation filters for higher-conviction entries.
