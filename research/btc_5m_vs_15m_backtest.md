# BTC 5m vs 15m AutoBTC Backtest
_Generated: 2026-04-07 09:25 UTC_

## Data Sources
- **15m markets**: 178 resolved (Polymarket gamma API)
- **5m markets**: 2707 resolved (Polymarket gamma API)
- **OHLCV**: Bitstamp 5m (25,920 candles) and 15m (8,640 candles), 90 days

## 15m Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| O_ATR_FILTER | 37 | 27 | 73.0% | +0.1687 | 0.4 |
| D_TEMA21_05 | 96 | 70 | 72.9% | +0.1682 | 1.1 |
| B_SMA5_05 | 90 | 65 | 72.2% | +0.1612 | 1.0 |
| L_TRIPLE_AGREE | 64 | 46 | 71.9% | +0.1577 | 0.7 |
| K_SMA5_EMA5_AGREE | 71 | 51 | 71.8% | +0.1573 | 0.8 |
| H_BB_STOCHRSI_VOL | 94 | 67 | 71.3% | +0.1518 | 1.0 |
| C_EMA5_05 | 72 | 51 | 70.8% | +0.1473 | 0.8 |
| E_HMA14_05 | 58 | 41 | 70.7% | +0.1459 | 0.6 |
| I_BB_STOCHRSI_VWAP | 117 | 81 | 69.2% | +0.1313 | 1.3 |
| A_BB_STOCHRSI | 120 | 83 | 69.2% | +0.1307 | 1.3 |

## 5m Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| H_BB_STOCHRSI_VOL | 106 | 60 | 56.6% | +0.0050 | 1.2 |
| I_BB_STOCHRSI_VWAP | 112 | 63 | 56.2% | +0.0015 | 1.2 |
| A_BB_STOCHRSI | 132 | 72 | 54.5% | -0.0155 | 1.5 |
| L_TRIPLE_AGREE | 35 | 19 | 54.3% | -0.0181 | 0.4 |
| J_SMA5_BB_UNION | 163 | 87 | 53.4% | -0.0273 | 1.8 |
| O_ATR_FILTER | 100 | 53 | 53.0% | -0.0310 | 1.1 |
| D_TEMA21_05 | 94 | 49 | 52.1% | -0.0397 | 1.0 |
| G_VWAP_03 | 1843 | 954 | 51.8% | -0.0434 | 20.5 |
| F_VWAP_05 | 1361 | 701 | 51.5% | -0.0459 | 15.1 |
| B_SMA5_05 | 71 | 36 | 50.7% | -0.0540 | 0.8 |

## 15m_nextcandle Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| H_BB_STOCHRSI_VOL | 352 | 202 | 57.4% | +0.0129 | 3.9 |
| A_BB_STOCHRSI | 448 | 255 | 56.9% | +0.0082 | 5.0 |
| I_BB_STOCHRSI_VWAP | 433 | 245 | 56.6% | +0.0048 | 4.8 |
| M_BB_LOOSE | 827 | 461 | 55.7% | -0.0036 | 9.2 |
| O_ATR_FILTER | 159 | 87 | 54.7% | -0.0138 | 1.8 |
| N_BB_LOOSE_SMA5 | 1209 | 654 | 54.1% | -0.0201 | 13.4 |
| E_HMA14_05 | 793 | 423 | 53.3% | -0.0276 | 8.8 |
| D_TEMA21_05 | 960 | 512 | 53.3% | -0.0277 | 10.7 |
| J_SMA5_BB_UNION | 936 | 497 | 53.1% | -0.0300 | 10.4 |
| F_VWAP_05 | 3669 | 1947 | 53.1% | -0.0303 | 40.8 |

## 5m_nextcandle Results (entry@0.55)

| strategy | n | wins | wr | ev_per_trade | trades_per_day |
|----------|---|------|-----|--------------|----------------|
| I_BB_STOCHRSI_VWAP | 1034 | 569 | 55.0% | -0.0107 | 11.5 |
| L_TRIPLE_AGREE | 298 | 163 | 54.7% | -0.0140 | 3.3 |
| B_SMA5_05 | 649 | 353 | 54.4% | -0.0171 | 7.2 |
| O_ATR_FILTER | 891 | 482 | 54.1% | -0.0200 | 9.9 |
| N_BB_LOOSE_SMA5 | 2696 | 1456 | 54.0% | -0.0209 | 30.0 |
| E_HMA14_05 | 663 | 358 | 54.0% | -0.0210 | 7.4 |
| A_BB_STOCHRSI | 1228 | 663 | 54.0% | -0.0211 | 13.6 |
| M_BB_LOOSE | 2390 | 1290 | 54.0% | -0.0213 | 26.6 |
| K_SMA5_EMA5_AGREE | 393 | 212 | 53.9% | -0.0216 | 4.4 |
| C_EMA5_05 | 401 | 216 | 53.9% | -0.0223 | 4.5 |
