"""
fetch_btc_15m.py — Fetch 6 months of BTC/USDT 15m OHLCV from Binance.
Computes BB(20,2.25), StochRSI(14), RSI14, ATR14, vol_ma20, vol_ratio, VWAP.
Saves to research/btc_ohlcv_15m.parquet
"""
import sys
import io
import time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
import math
import requests
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timezone, timedelta

OUTPUT = Path(__file__).parent / "btc_ohlcv_15m.parquet"
SYMBOL = "BTCUSDT"
INTERVAL = "15m"
LIMIT = 1000  # Binance max per request
BASE_URL = "https://api.binance.com/api/v3/klines"

# 6 months back from today
END_TS = int(datetime.now(timezone.utc).timestamp() * 1000)
START_TS = int((datetime.now(timezone.utc) - timedelta(days=183)).timestamp() * 1000)


def fetch_klines(symbol: str, interval: str, start_ms: int, end_ms: int) -> list:
    all_rows = []
    cur = start_ms
    while cur < end_ms:
        params = {
            "symbol": symbol,
            "interval": interval,
            "startTime": cur,
            "endTime": end_ms,
            "limit": LIMIT,
        }
        resp = requests.get(BASE_URL, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        if not data:
            break
        all_rows.extend(data)
        last_ts = data[-1][0]
        if last_ts == cur:
            break
        cur = last_ts + 1
        # Respect rate limit
        time.sleep(0.2)
        print(f"  Fetched {len(all_rows):,} rows so far...", end="\r", flush=True)
    return all_rows


def calc_bb(closes: np.ndarray, period: int, std_dev: float):
    upper = np.full(len(closes), np.nan)
    lower = np.full(len(closes), np.nan)
    mid   = np.full(len(closes), np.nan)
    for i in range(period - 1, len(closes)):
        w = closes[i - period + 1: i + 1]
        sma = w.mean()
        std = w.std(ddof=0)
        mid[i]   = sma
        upper[i] = sma + std_dev * std
        lower[i] = sma - std_dev * std
    return upper, mid, lower


def calc_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    rsi = np.full(len(closes), np.nan)
    for i in range(period, len(closes)):
        window = closes[i - period: i + 1]
        deltas = np.diff(window)
        gains  = deltas[deltas > 0].sum() / period
        losses = -deltas[deltas < 0].sum() / period
        if losses == 0:
            rsi[i] = 100.0
        else:
            rs = gains / losses
            rsi[i] = 100.0 - (100.0 / (1.0 + rs))
    return rsi


def calc_stochrsi(closes: np.ndarray, rsi_period: int = 14,
                  stoch_period: int = 14, k_period: int = 3) -> np.ndarray:
    rsi_vals = calc_rsi(closes, rsi_period)
    k_arr = np.full(len(closes), np.nan)
    for i in range(rsi_period + stoch_period - 1, len(closes)):
        window = rsi_vals[i - stoch_period + 1: i + 1]
        if np.any(np.isnan(window)):
            continue
        lo = window.min()
        hi = window.max()
        if hi == lo:
            k_arr[i] = 50.0
        else:
            k_arr[i] = (rsi_vals[i] - lo) / (hi - lo) * 100.0
    # Smooth K with SMA(k_period)
    smoothed = np.full(len(closes), np.nan)
    for i in range(k_period - 1, len(closes)):
        window = k_arr[i - k_period + 1: i + 1]
        if not np.any(np.isnan(window)):
            smoothed[i] = window.mean()
    return smoothed


def calc_atr(high: np.ndarray, low: np.ndarray, close: np.ndarray,
             period: int = 14) -> np.ndarray:
    tr = np.maximum(high - low, np.maximum(
        np.abs(high - np.roll(close, 1)),
        np.abs(low  - np.roll(close, 1))
    ))
    tr[0] = high[0] - low[0]
    atr = np.full(len(close), np.nan)
    atr[period - 1] = tr[:period].mean()
    alpha = 1.0 / period
    for i in range(period, len(close)):
        atr[i] = atr[i - 1] * (1 - alpha) + tr[i] * alpha
    return atr


def calc_vwap_rolling(close: np.ndarray, volume: np.ndarray,
                      session_bars: int = 96) -> np.ndarray:
    """Rolling VWAP over last session_bars (96 bars = 24h at 15m)."""
    vwap = np.full(len(close), np.nan)
    for i in range(session_bars - 1, len(close)):
        c = close[i - session_bars + 1: i + 1]
        v = volume[i - session_bars + 1: i + 1]
        total_vol = v.sum()
        if total_vol > 0:
            vwap[i] = (c * v).sum() / total_vol
    return vwap


def main():
    if OUTPUT.exists():
        print(f"Parquet already exists: {OUTPUT} — skipping fetch.")
        df = pd.read_parquet(OUTPUT)
        print(f"Loaded {len(df):,} rows from existing parquet.")
        return

    print(f"Fetching {SYMBOL} {INTERVAL} from Binance...")
    print(f"  Range: {datetime.fromtimestamp(START_TS/1000, tz=timezone.utc).date()} to "
          f"{datetime.fromtimestamp(END_TS/1000, tz=timezone.utc).date()}")

    raw = fetch_klines(SYMBOL, INTERVAL, START_TS, END_TS)
    print(f"\n  Total rows fetched: {len(raw):,}")

    # Build DataFrame
    df = pd.DataFrame(raw, columns=[
        "ts", "open", "high", "low", "close", "volume",
        "close_time", "quote_vol", "n_trades",
        "taker_buy_base_vol", "taker_buy_quote_vol", "ignore"
    ])
    df["ts"]       = pd.to_datetime(df["ts"], unit="ms", utc=True)
    df["open"]     = df["open"].astype(float)
    df["high"]     = df["high"].astype(float)
    df["low"]      = df["low"].astype(float)
    df["close"]    = df["close"].astype(float)
    df["volume"]   = df["volume"].astype(float)
    df["n_trades"] = df["n_trades"].astype(int)
    df["taker_buy_base_vol"] = df["taker_buy_base_vol"].astype(float)
    df = df[["ts", "open", "high", "low", "close", "volume",
             "n_trades", "taker_buy_base_vol"]].copy()
    df = df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)

    closes = df["close"].values
    highs  = df["high"].values
    lows   = df["low"].values
    vols   = df["volume"].values

    print("Computing indicators...")

    # BB(20, 2.25)
    bb_upper, bb_mid, bb_lower = calc_bb(closes, 20, 2.25)
    df["bb_upper"] = bb_upper
    df["bb_mid"]   = bb_mid
    df["bb_lower"] = bb_lower

    # RSI14
    df["rsi14"] = calc_rsi(closes, 14)

    # StochRSI(14,14,3)
    df["stochrsi_k"] = calc_stochrsi(closes, 14, 14, 3)

    # ATR14
    df["atr14"] = calc_atr(highs, lows, closes, 14)

    # Volume MA20
    vol_ma = np.full(len(vols), np.nan)
    for i in range(19, len(vols)):
        vol_ma[i] = vols[i - 19: i].mean()  # excluding current bar
    df["vol_ma20"]  = vol_ma
    df["vol_ratio"] = np.where(vol_ma > 0, vols / vol_ma, np.nan)

    # VWAP (rolling 96 bars = 24h session)
    df["vwap"] = calc_vwap_rolling(closes, vols, session_bars=96)

    # Aggressor ratio
    tbuy = df["taker_buy_base_vol"].values
    df["aggr_ratio"] = np.where(vols > 0, tbuy / vols, 0.5)

    df.to_parquet(OUTPUT, index=False)
    print(f"Saved {len(df):,} rows to {OUTPUT}")
    print(f"  Date range: {df['ts'].min()} → {df['ts'].max()}")
    print(f"  Columns: {list(df.columns)}")


if __name__ == "__main__":
    main()
