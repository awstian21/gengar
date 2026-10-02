# BTC 5m vs 15m AutoBTC Backtest
_Generated: 2026-08-08 17:14 UTC_

## Data Sources
- **15m markets**: 178 resolved (Polymarket gamma API)
- **5m markets**: 2707 resolved (Polymarket gamma API)
- **OHLCV**: Bitstamp 5m (25,920 candles) and 15m (8,640 candles), 90 days

## 15m Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| O_ATR_FILTER | 37 | 27 | 73.0% | +0.1624 | 0.4 |
| D_TEMA21_05 | 96 | 70 | 72.9% | +0.1618 | 1.1 |
| B_SMA5_05 | 90 | 65 | 72.2% | +0.1549 | 1.0 |
| L_TRIPLE_AGREE | 64 | 46 | 71.9% | +0.1514 | 0.7 |
| K_SMA5_EMA5_AGREE | 71 | 51 | 71.8% | +0.1510 | 0.8 |
| H_BB_STOCHRSI_VOL | 94 | 67 | 71.3% | +0.1454 | 1.0 |
| C_EMA5_05 | 72 | 51 | 70.8% | +0.1410 | 0.8 |
| E_HMA14_05 | 58 | 41 | 70.7% | +0.1396 | 0.6 |
| I_BB_STOCHRSI_VWAP | 117 | 81 | 69.2% | +0.1250 | 1.3 |
| A_BB_STOCHRSI | 120 | 83 | 69.2% | +0.1243 | 1.3 |

## 5m Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| H_BB_STOCHRSI_VOL | 106 | 60 | 56.6% | -0.0013 | 1.2 |
| I_BB_STOCHRSI_VWAP | 112 | 63 | 56.2% | -0.0048 | 1.2 |
| A_BB_STOCHRSI | 132 | 72 | 54.5% | -0.0219 | 1.5 |
| L_TRIPLE_AGREE | 35 | 19 | 54.3% | -0.0245 | 0.4 |
| J_SMA5_BB_UNION | 163 | 87 | 53.4% | -0.0336 | 1.8 |
| O_ATR_FILTER | 100 | 53 | 53.0% | -0.0373 | 1.1 |
| D_TEMA21_05 | 94 | 49 | 52.1% | -0.0460 | 1.0 |
| G_VWAP_03 | 1843 | 954 | 51.8% | -0.0497 | 20.5 |
| F_VWAP_05 | 1361 | 701 | 51.5% | -0.0523 | 15.1 |
| B_SMA5_05 | 71 | 36 | 50.7% | -0.0603 | 0.8 |

## 15m_nextcandle Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| H_BB_STOCHRSI_VOL | 352 | 202 | 57.4% | +0.0065 | 3.9 |
| A_BB_STOCHRSI | 448 | 255 | 56.9% | +0.0019 | 5.0 |
| I_BB_STOCHRSI_VWAP | 433 | 245 | 56.6% | -0.0015 | 4.8 |
| M_BB_LOOSE | 827 | 461 | 55.7% | -0.0099 | 9.2 |
| O_ATR_FILTER | 159 | 87 | 54.7% | -0.0202 | 1.8 |
| N_BB_LOOSE_SMA5 | 1209 | 654 | 54.1% | -0.0264 | 13.4 |
| E_HMA14_05 | 793 | 423 | 53.3% | -0.0339 | 8.8 |
| D_TEMA21_05 | 960 | 512 | 53.3% | -0.0340 | 10.7 |
| J_SMA5_BB_UNION | 936 | 497 | 53.1% | -0.0363 | 10.4 |
| F_VWAP_05 | 3669 | 1947 | 53.1% | -0.0367 | 40.8 |

## 5m_nextcandle Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| I_BB_STOCHRSI_VWAP | 1034 | 569 | 55.0% | -0.0170 | 11.5 |
| L_TRIPLE_AGREE | 298 | 163 | 54.7% | -0.0203 | 3.3 |
| B_SMA5_05 | 649 | 353 | 54.4% | -0.0234 | 7.2 |
| O_ATR_FILTER | 891 | 482 | 54.1% | -0.0264 | 9.9 |
| N_BB_LOOSE_SMA5 | 2696 | 1456 | 54.0% | -0.0273 | 30.0 |
| A_BB_STOCHRSI | 1228 | 663 | 54.0% | -0.0274 | 13.6 |
| E_HMA14_05 | 663 | 358 | 54.0% | -0.0274 | 7.4 |
| M_BB_LOOSE | 2390 | 1290 | 54.0% | -0.0276 | 26.6 |
| K_SMA5_EMA5_AGREE | 393 | 212 | 53.9% | -0.0279 | 4.4 |
| J_SMA5_BB_UNION | 1632 | 879 | 53.9% | -0.0287 | 18.1 |
