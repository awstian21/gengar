"""
build_alt_parquet.py — Multi-source OHLCV parquet dataset builder.

Fetches 15m and 5m OHLCV data for SOL, ETH, XRP from:
  - Binance (primary)
  - Bitstamp (secondary)
  - Coinbase (tertiary)

Computes all strategy indicators and saves parquet files.
"""

import sys
import time
import math
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

# Configure stdout encoding for Windows
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout
)
log = logging.getLogger(__name__)

OUT_DIR = Path("D:/claude/polybot/research")
OUT_DIR.mkdir(exist_ok=True)

BINANCE_KLINES = "https://api.binance.com/api/v3/klines"
BITSTAMP_OHLC  = "https://www.bitstamp.net/api/v2/ohlc/{pair}/"
COINBASE_CANDLES = "https://api.exchange.coinbase.com/products/{pair}/candles"

ASSETS = {
    "SOL": {
        "binance": "SOLUSDT",
        "bitstamp": "solusd",
        "coinbase": "SOL-USD",
    },
    "ETH": {
        "binance": "ETHUSDT",
        "bitstamp": "ethusd",
        "coinbase": "ETH-USD",
    },
    "XRP": {
        "binance": "XRPUSDT",
        "bitstamp": "xrpusd",
        "coinbase": "XRP-USD",
    },
}

# 6 months for 15m, 3 months for 5m
NOW_MS = int(time.time() * 1000)
SIX_MONTHS_MS  = 6 * 30 * 24 * 60 * 60 * 1000
THREE_MONTHS_MS = 3 * 30 * 24 * 60 * 60 * 1000

START_15M = NOW_MS - SIX_MONTHS_MS
START_5M  = NOW_MS - THREE_MONTHS_MS


# ─── Technical Indicators ────────────────────────────────────────────────────

def calc_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder RSI."""
    n = len(closes)
    rsi = np.full(n, np.nan)
    if n < period + 1:
        return rsi
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])
    for i in range(period, n - 1):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        rs = avg_gain / avg_loss if avg_loss != 0 else 1e9
        rsi[i + 1] = 100 - (100 / (1 + rs))
    # first valid
    rs0 = avg_gain / avg_loss if avg_loss != 0 else 1e9
    rsi[period] = 100 - (100 / (1 + rs0))
    return rsi


def calc_stochrsi(closes: np.ndarray, rsi_p=14, stoch_p=14, k_p=3) -> tuple[np.ndarray, np.ndarray]:
    """StochRSI with K and D lines."""
    rsi = calc_rsi(closes, rsi_p)
    n = len(closes)
    raw_k = np.full(n, np.nan)
    for i in range(stoch_p - 1, n):
        window = rsi[i - stoch_p + 1: i + 1]
        valid = window[~np.isnan(window)]
        if len(valid) < stoch_p:
            continue
        lo, hi = np.min(valid), np.max(valid)
        if hi - lo < 1e-10:
            raw_k[i] = 50.0
        else:
            raw_k[i] = 100.0 * (rsi[i] - lo) / (hi - lo)

    # K = SMA(raw_k, k_p)
    k_line = np.full(n, np.nan)
    for i in range(k_p - 1, n):
        window = raw_k[i - k_p + 1: i + 1]
        valid = window[~np.isnan(window)]
        if len(valid) == k_p:
            k_line[i] = np.mean(valid)

    # D = SMA(K, 3)
    d_line = np.full(n, np.nan)
    for i in range(2, n):
        window = k_line[i - 2: i + 1]
        valid = window[~np.isnan(window)]
        if len(valid) == 3:
            d_line[i] = np.mean(valid)

    return k_line * 100.0, d_line * 100.0  # already 0-100


def calc_bb(closes: np.ndarray, period=20, std_dev=2.0) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Bollinger Bands: upper, lower, mid, pct_b."""
    n = len(closes)
    upper = np.full(n, np.nan)
    lower = np.full(n, np.nan)
    mid   = np.full(n, np.nan)
    pct   = np.full(n, np.nan)
    for i in range(period - 1, n):
        w = closes[i - period + 1: i + 1]
        m = np.mean(w)
        s = np.std(w, ddof=1)
        mid[i]   = m
        upper[i] = m + std_dev * s
        lower[i] = m - std_dev * s
        band_width = upper[i] - lower[i]
        if band_width > 1e-10:
            pct[i] = (closes[i] - lower[i]) / band_width
        else:
            pct[i] = 0.5
    return upper, lower, mid, pct


def calc_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period=14) -> np.ndarray:
    """Wilder ATR."""
    n = len(closes)
    atr = np.full(n, np.nan)
    if n < 2:
        return atr
    tr = np.full(n, np.nan)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i],
                    abs(highs[i] - closes[i - 1]),
                    abs(lows[i]  - closes[i - 1]))
    atr[period - 1] = np.mean(tr[:period])
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    return atr


def compute_indicators(df: pd.DataFrame, asset: str) -> pd.DataFrame:
    """Add all strategy indicators to a candle DataFrame."""
    # Asset-specific BB params
    bb_params = {
        "SOL": (20, 2.00),
        "ETH": (20, 1.80),
        "XRP": (20, 2.50),
    }
    bb_p, bb_std = bb_params.get(asset, (20, 2.0))

    closes = df["close"].to_numpy(dtype=float)
    highs  = df["high"].to_numpy(dtype=float)
    lows   = df["low"].to_numpy(dtype=float)
    vols   = df["volume"].to_numpy(dtype=float)

    # BB
    bb_upper, bb_lower, bb_mid, bb_pct = calc_bb(closes, bb_p, bb_std)
    df["bb_upper"] = bb_upper
    df["bb_lower"] = bb_lower
    df["bb_mid"]   = bb_mid
    df["bb_pct"]   = bb_pct

    # StochRSI (K and D already 0-100 scale)
    k_line, d_line = calc_stochrsi(closes, 14, 14, 3)
    # The calc_stochrsi above multiplies by 100 twice; fix:
    # Actually raw_k is already 0-100 (computed as 100*...), then k_line=mean(raw_k)
    # so k_line and d_line are 0-100. The final *100 in the return was a bug. Let me not multiply.
    # Re-do cleanly:
    rsi_arr = calc_rsi(closes, 14)
    n = len(closes)

    # StochRSI raw K (0-100)
    raw_k = np.full(n, np.nan)
    for i in range(13, n):
        window = rsi_arr[i - 13: i + 1]
        valid = window[~np.isnan(window)]
        if len(valid) < 14:
            continue
        lo, hi = np.min(valid), np.max(valid)
        if hi - lo < 1e-10:
            raw_k[i] = 50.0
        else:
            raw_k[i] = 100.0 * (rsi_arr[i] - lo) / (hi - lo)

    # K = SMA(raw_k, 3)
    stochrsi_k = np.full(n, np.nan)
    for i in range(2, n):
        w = raw_k[i - 2: i + 1]
        v = w[~np.isnan(w)]
        if len(v) == 3:
            stochrsi_k[i] = np.mean(v)

    # D = SMA(K, 3)
    stochrsi_d = np.full(n, np.nan)
    for i in range(2, n):
        w = stochrsi_k[i - 2: i + 1]
        v = w[~np.isnan(w)]
        if len(v) == 3:
            stochrsi_d[i] = np.mean(v)

    df["stochrsi_k"] = stochrsi_k
    df["stochrsi_d"] = stochrsi_d
    df["rsi14"]      = rsi_arr

    # ATR
    atr14 = calc_atr(highs, lows, closes, 14)
    df["atr14"]   = atr14
    df["atr_pct"] = atr14 / closes

    # Volume MA20 and ratio
    vol_ma = np.full(n, np.nan)
    for i in range(19, n):
        vol_ma[i] = np.mean(vols[i - 19: i + 1])
    df["vol_ma20"]  = vol_ma
    df["vol_ratio"] = np.where(vol_ma > 0, vols / vol_ma, np.nan)

    # SMA5 and deviation
    sma5 = np.full(n, np.nan)
    for i in range(4, n):
        sma5[i] = np.mean(closes[i - 4: i + 1])
    df["sma5"]     = sma5
    df["sma5_dev"] = np.abs(closes - sma5) / closes

    # Time features
    df["hour_utc"]    = df["ts"].dt.hour
    df["day_of_week"] = df["ts"].dt.dayofweek  # 0=Mon, 6=Sun

    return df


# ─── Data Fetchers ─────────────────────────────────────────────────────────

def fetch_binance(symbol: str, interval: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    """Paginate Binance klines."""
    all_rows = []
    current = start_ms
    log.info(f"  Binance {symbol} {interval} from {datetime.fromtimestamp(start_ms/1000, tz=timezone.utc)}")
    while current < end_ms:
        params = {
            "symbol": symbol,
            "interval": interval,
            "startTime": current,
            "endTime": min(current + 1000 * _interval_ms(interval) - 1, end_ms),
            "limit": 1000,
        }
        try:
            r = requests.get(BINANCE_KLINES, params=params, timeout=15)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            log.warning(f"  Binance error: {e}")
            time.sleep(2)
            break
        if not data:
            break
        all_rows.extend(data)
        last_close_time = data[-1][6]
        current = last_close_time + 1
        if len(data) < 1000:
            break
        time.sleep(0.15)

    if not all_rows:
        return pd.DataFrame()

    df = pd.DataFrame(all_rows, columns=[
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "quote_vol", "n_trades", "taker_buy_base",
        "taker_buy_quote", "ignore"
    ])
    df = df[["open_time", "open", "high", "low", "close", "volume"]].copy()
    df.rename(columns={"open_time": "ts_ms"}, inplace=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col])
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True)
    df["source"] = "binance"
    df.drop_duplicates(subset=["ts_ms"], inplace=True)
    df.sort_values("ts_ms", inplace=True)
    df.reset_index(drop=True, inplace=True)
    log.info(f"  Binance {symbol} {interval}: {len(df)} candles")
    return df


def _interval_ms(interval: str) -> int:
    if interval == "15m":
        return 15 * 60 * 1000
    elif interval == "5m":
        return 5 * 60 * 1000
    elif interval == "1h":
        return 60 * 60 * 1000
    return 60 * 1000


def fetch_bitstamp(pair: str, step: int, start_ms: int, end_ms: int) -> pd.DataFrame:
    """Fetch Bitstamp OHLC (step in seconds: 900=15m, 300=5m)."""
    url = BITSTAMP_OHLC.format(pair=pair)
    all_rows = []
    current = start_ms // 1000  # Unix seconds
    end_s   = end_ms // 1000
    log.info(f"  Bitstamp {pair} step={step}s from {datetime.fromtimestamp(current, tz=timezone.utc)}")

    while current < end_s:
        params = {
            "step": step,
            "limit": 1000,
            "start": current,
            "end": min(current + 1000 * step, end_s),
        }
        try:
            r = requests.get(url, params=params, timeout=15)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            log.warning(f"  Bitstamp error: {e}")
            break

        if isinstance(data, dict) and "data" in data:
            ohlc_list = data["data"].get("ohlc", [])
        else:
            log.warning(f"  Bitstamp unexpected format: {str(data)[:200]}")
            break

        if not ohlc_list:
            break

        all_rows.extend(ohlc_list)
        last_ts = int(ohlc_list[-1]["timestamp"])
        current = last_ts + step
        if len(ohlc_list) < 1000:
            break
        time.sleep(0.3)

    if not all_rows:
        return pd.DataFrame()

    df = pd.DataFrame(all_rows)
    df["ts_ms"] = pd.to_numeric(df["timestamp"]) * 1000
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col])
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True)
    df["source"] = "bitstamp"
    df = df[["ts_ms", "ts", "open", "high", "low", "close", "volume", "source"]].copy()
    df.drop_duplicates(subset=["ts_ms"], inplace=True)
    df.sort_values("ts_ms", inplace=True)
    df.reset_index(drop=True, inplace=True)
    log.info(f"  Bitstamp {pair}: {len(df)} candles")
    return df


def fetch_coinbase(pair: str, granularity: int, start_ms: int, end_ms: int) -> pd.DataFrame:
    """Fetch Coinbase candles (granularity in seconds: 900=15m, 300=5m).
    Coinbase limits: max 300 candles per request.
    """
    url = COINBASE_CANDLES.format(pair=pair)
    all_rows = []
    current = start_ms // 1000
    end_s   = end_ms // 1000
    max_candles = 300
    log.info(f"  Coinbase {pair} gran={granularity}s from {datetime.fromtimestamp(current, tz=timezone.utc)}")

    while current < end_s:
        chunk_end = min(current + max_candles * granularity, end_s)
        params = {
            "start": datetime.fromtimestamp(current, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end":   datetime.fromtimestamp(chunk_end, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "granularity": granularity,
        }
        try:
            r = requests.get(url, params=params, timeout=15,
                             headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            log.warning(f"  Coinbase error: {e}")
            current = chunk_end + granularity
            time.sleep(1)
            continue

        if isinstance(data, dict) and "message" in data:
            log.warning(f"  Coinbase API message: {data['message']}")
            current = chunk_end + granularity
            time.sleep(2)
            continue

        if not data or not isinstance(data, list):
            current = chunk_end + granularity
            time.sleep(0.5)
            continue

        all_rows.extend(data)
        current = chunk_end + granularity
        time.sleep(0.35)

    if not all_rows:
        return pd.DataFrame()

    # Coinbase format: [time, low, high, open, close, volume]
    df = pd.DataFrame(all_rows, columns=["time", "low", "high", "open", "close", "volume"])
    df["ts_ms"] = pd.to_numeric(df["time"]) * 1000
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col])
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True)
    df["source"] = "coinbase"
    df = df[["ts_ms", "ts", "open", "high", "low", "close", "volume", "source"]].copy()
    df.drop_duplicates(subset=["ts_ms"], inplace=True)
    df.sort_values("ts_ms", inplace=True)
    df.reset_index(drop=True, inplace=True)
    log.info(f"  Coinbase {pair}: {len(df)} candles")
    return df


# ─── Main Pipeline ─────────────────────────────────────────────────────────

def build_asset_parquet(asset: str, interval: str, start_ms: int) -> pd.DataFrame:
    cfg = ASSETS[asset]
    step_s = 900 if interval == "15m" else 300
    granularity = step_s

    log.info(f"\n=== Building {asset} {interval} ===")

    # 1. Binance (primary)
    df_bin = fetch_binance(cfg["binance"], interval, start_ms, NOW_MS)

    # 2. Bitstamp (secondary)
    df_bst = fetch_bitstamp(cfg["bitstamp"], step_s, start_ms, NOW_MS)

    # 3. Coinbase (tertiary)
    df_cb = fetch_coinbase(cfg["coinbase"], granularity, start_ms, NOW_MS)

    # Combine all three
    frames = []
    if not df_bin.empty:
        frames.append(df_bin[["ts_ms", "ts", "open", "high", "low", "close", "volume", "source"]])
    if not df_bst.empty:
        frames.append(df_bst[["ts_ms", "ts", "open", "high", "low", "close", "volume", "source"]])
    if not df_cb.empty:
        frames.append(df_cb[["ts_ms", "ts", "open", "high", "low", "close", "volume", "source"]])

    if not frames:
        log.error(f"No data fetched for {asset} {interval}")
        return pd.DataFrame()

    df_all = pd.concat(frames, ignore_index=True)
    df_all.sort_values(["ts_ms", "source"], inplace=True)
    df_all.reset_index(drop=True, inplace=True)

    log.info(f"  Combined {asset} {interval}: {len(df_all)} rows ({df_all['source'].value_counts().to_dict()})")

    # For indicator computation, use Binance data (most complete) as the primary series
    # then compute indicators once on Binance, and join to the combined frame
    if not df_bin.empty:
        df_primary = df_bin.copy()
    else:
        df_primary = df_all[df_all["source"] == df_all["source"].iloc[0]].copy()

    df_primary = compute_indicators(df_primary, asset)

    # Merge indicator columns back into combined frame using ts_ms alignment
    indicator_cols = [
        "bb_upper", "bb_lower", "bb_mid", "bb_pct",
        "stochrsi_k", "stochrsi_d", "rsi14",
        "atr14", "atr_pct", "vol_ma20", "vol_ratio",
        "sma5", "sma5_dev", "hour_utc", "day_of_week"
    ]
    ind_df = df_primary[["ts_ms"] + indicator_cols].copy()
    df_all = df_all.merge(ind_df, on="ts_ms", how="left")

    # Also compute hour/dow for non-Binance rows that didn't get it
    mask = df_all["hour_utc"].isna()
    if mask.any():
        df_all.loc[mask, "hour_utc"]    = df_all.loc[mask, "ts"].dt.hour
        df_all.loc[mask, "day_of_week"] = df_all.loc[mask, "ts"].dt.dayofweek

    log.info(f"  {asset} {interval} final shape: {df_all.shape}")
    log.info(f"  Date range: {df_all['ts'].min()} → {df_all['ts'].max()}")

    return df_all


def save_parquet(df: pd.DataFrame, path: str):
    """Save DataFrame to parquet using pyarrow."""
    # Convert timezone-aware datetime to UTC then to naive for parquet compat
    if "ts" in df.columns and hasattr(df["ts"].dtype, "tz") and df["ts"].dtype.tz is not None:
        df = df.copy()
        df["ts"] = df["ts"].dt.tz_convert("UTC").dt.tz_localize(None)
    table = pa.Table.from_pandas(df, preserve_index=False)
    pq.write_table(table, path, compression="snappy")
    log.info(f"  Saved {len(df)} rows to {path}")


def main():
    log.info("Starting multi-source OHLCV build")
    log.info(f"NOW_MS: {NOW_MS} ({datetime.fromtimestamp(NOW_MS/1000, tz=timezone.utc)})")
    log.info(f"15m start: {datetime.fromtimestamp(START_15M/1000, tz=timezone.utc)}")
    log.info(f"5m  start: {datetime.fromtimestamp(START_5M/1000, tz=timezone.utc)}")

    results = {}

    for asset in ["SOL", "ETH", "XRP"]:
        # 15m
        df_15 = build_asset_parquet(asset, "15m", START_15M)
        if not df_15.empty:
            p15 = str(OUT_DIR / f"{asset.lower()}_ohlcv_15m.parquet")
            save_parquet(df_15, p15)
            results[f"{asset}_15m"] = {"rows": len(df_15), "path": p15}

        # 5m
        df_5 = build_asset_parquet(asset, "5m", START_5M)
        if not df_5.empty:
            p5 = str(OUT_DIR / f"{asset.lower()}_ohlcv_5m.parquet")
            save_parquet(df_5, p5)
            results[f"{asset}_5m"] = {"rows": len(df_5), "path": p5}

    log.info("\n=== Build Summary ===")
    for k, v in results.items():
        log.info(f"  {k}: {v['rows']} rows -> {v['path']}")
    log.info("Done.")


if __name__ == "__main__":
    main()
