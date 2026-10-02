"""
fetch_microstructure.py — Fetch Binance aggressor flow, open interest, and funding rate data.

For each asset (SOLUSDT, ETHUSDT, XRPUSDT):
  - Fetch 15m klines with taker_buy_base_volume (index 9)
  - Fetch OI history from Binance Futures (15m, up to 30 days)
  - Fetch funding rate history (8-hourly, merged to 15m by forward-fill)
  - Compute aggr_ratio, oi_change, funding_rate, n_trades
  - Save to research/<asset>_micro_15m.parquet
"""

import sys
import time
import json
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timezone

# Fix Windows encoding
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BINANCE_SPOT    = "https://api.binance.com/api/v3/klines"
BINANCE_FAPI_OI = "https://fapi.binance.com/futures/data/openInterestHist"
BINANCE_FAPI_FR = "https://fapi.binance.com/fapi/v1/fundingRate"

ASSETS = [
    {"symbol": "SOLUSDT",  "out": "research/sol_micro_15m.parquet"},
    {"symbol": "ETHUSDT",  "out": "research/eth_micro_15m.parquet"},
    {"symbol": "XRPUSDT",  "out": "research/xrp_micro_15m.parquet"},
]

# 6-month date range matching parquets
START_MS = int(datetime(2025, 10, 15, 6, 45, tzinfo=timezone.utc).timestamp() * 1000)
END_MS   = int(datetime(2026, 4, 13, 6, 45, tzinfo=timezone.utc).timestamp() * 1000)


def fetch_klines_with_taker(symbol: str) -> pd.DataFrame:
    """Fetch 15m klines from Binance spot with taker buy volumes."""
    print(f"  [klines] Fetching {symbol} spot klines with taker data...")
    rows = []
    start = START_MS
    limit = 1000

    while start < END_MS:
        params = {
            "symbol":    symbol,
            "interval":  "15m",
            "limit":     limit,
            "startTime": start,
            "endTime":   END_MS,
        }
        try:
            resp = requests.get(BINANCE_SPOT, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"    ERROR fetching klines: {e}")
            time.sleep(5)
            continue

        if not data:
            break

        for k in data:
            open_time      = int(k[0])
            volume         = float(k[5])
            n_trades       = int(k[8])
            tbuy_base_vol  = float(k[9])
            tbuy_quote_vol = float(k[10])

            aggr_ratio = tbuy_base_vol / volume if volume > 0 else 0.5

            rows.append({
                "ts_ms":     open_time,
                "volume":    volume,
                "n_trades":  n_trades,
                "tbuy_base": tbuy_base_vol,
                "aggr_ratio": aggr_ratio,
            })

        # Advance past last candle
        last_ts = int(data[-1][0])
        start = last_ts + 15 * 60 * 1000
        print(f"    ... fetched {len(rows)} rows so far (last ts: {datetime.fromtimestamp(last_ts/1000, tz=timezone.utc)})")

        if len(data) < limit:
            break
        time.sleep(0.2)

    df = pd.DataFrame(rows)
    if df.empty:
        print(f"    WARNING: No kline data returned for {symbol}")
        return df

    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True).dt.tz_localize(None)
    df = df.drop_duplicates("ts_ms").sort_values("ts").reset_index(drop=True)
    print(f"  [klines] {symbol}: {len(df)} candles fetched, aggr_ratio range [{df['aggr_ratio'].min():.3f}, {df['aggr_ratio'].max():.3f}]")
    return df


def fetch_oi_history(symbol: str) -> pd.DataFrame:
    """Fetch open interest history from Binance Futures (limited to 30 days)."""
    print(f"  [OI] Fetching {symbol} futures open interest history...")
    rows = []
    limit = 500  # max per request
    # OI hist is limited to 30 days on Binance Futures
    # Start from as far back as possible
    start = START_MS

    while start < END_MS:
        params = {
            "symbol":    symbol,
            "period":    "15m",
            "limit":     limit,
            "startTime": start,
            "endTime":   END_MS,
        }
        try:
            resp = requests.get(BINANCE_FAPI_OI, params=params, timeout=30)
            if resp.status_code == 400:
                # Usually means data not available for this range
                err = resp.json()
                print(f"    OI API 400: {err.get('msg', resp.text)}")
                break
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"    ERROR fetching OI: {e}")
            break

        if not data:
            break

        for item in data:
            rows.append({
                "ts_ms":         int(item["timestamp"]),
                "sum_oi":        float(item["sumOpenInterest"]),
                "sum_oi_value":  float(item["sumOpenInterestValue"]),
            })

        last_ts = int(data[-1]["timestamp"])
        start = last_ts + 15 * 60 * 1000
        if len(data) < limit:
            break
        time.sleep(0.3)

    if not rows:
        print(f"    WARNING: No OI data for {symbol} (limited to 30 days by Binance)")
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True).dt.tz_localize(None)
    df = df.drop_duplicates("ts_ms").sort_values("ts").reset_index(drop=True)

    # Compute OI change rate
    df["oi_change"] = df["sum_oi"].pct_change().fillna(0)
    df["oi_change"] = df["oi_change"].clip(-0.1, 0.1)  # Cap at ±10%

    print(f"  [OI] {symbol}: {len(df)} OI snapshots, range: {df['ts'].min()} -> {df['ts'].max()}")
    print(f"       OI change stats: mean={df['oi_change'].mean():.6f}, std={df['oi_change'].std():.6f}")
    return df[["ts", "ts_ms", "sum_oi", "oi_change"]]


def fetch_funding_rate(symbol: str) -> pd.DataFrame:
    """Fetch 8-hourly funding rate history from Binance Futures."""
    print(f"  [funding] Fetching {symbol} funding rate history...")
    rows = []
    start = START_MS
    limit = 1000

    while start < END_MS:
        params = {
            "symbol":    symbol,
            "startTime": start,
            "endTime":   END_MS,
            "limit":     limit,
        }
        try:
            resp = requests.get(BINANCE_FAPI_FR, params=params, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"    ERROR fetching funding rate: {e}")
            break

        if not data:
            break

        for item in data:
            rows.append({
                "ts_ms":        int(item["fundingTime"]),
                "funding_rate": float(item["fundingRate"]),
            })

        last_ts = int(data[-1]["fundingTime"])
        start = last_ts + 1
        if len(data) < limit:
            break
        time.sleep(0.2)

    if not rows:
        print(f"    WARNING: No funding rate data for {symbol}")
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True).dt.tz_localize(None)
    df = df.drop_duplicates("ts_ms").sort_values("ts").reset_index(drop=True)
    print(f"  [funding] {symbol}: {len(df)} funding rate records, range: {df['ts'].min()} -> {df['ts'].max()}")
    print(f"            funding stats: mean={df['funding_rate'].mean():.6f}, min={df['funding_rate'].min():.6f}, max={df['funding_rate'].max():.6f}")
    return df[["ts", "ts_ms", "funding_rate"]]


def build_micro_parquet(symbol: str, out_path: str):
    """Build merged microstructure parquet for one asset."""
    print(f"\n{'='*60}")
    print(f"Processing {symbol}...")

    # 1. Fetch klines (aggr_ratio + n_trades)
    df_klines = fetch_klines_with_taker(symbol)
    if df_klines.empty:
        print(f"  SKIPPING {symbol} — no kline data")
        return

    # 2. Fetch OI history
    df_oi = fetch_oi_history(symbol)

    # 3. Fetch funding rate
    df_fr = fetch_funding_rate(symbol)

    # 4. Build base dataframe from klines
    result = df_klines[["ts", "ts_ms", "aggr_ratio", "n_trades"]].copy()

    # 5. Merge OI (exact timestamp match, then forward fill)
    if not df_oi.empty:
        # Round both to 15m for alignment
        result_r = result.copy()
        result_r["ts_15m"] = result_r["ts"].dt.floor("15min")
        df_oi["ts_15m"] = df_oi["ts"].dt.floor("15min")
        merged_oi = pd.merge_asof(
            result_r.sort_values("ts_15m"),
            df_oi[["ts_15m", "sum_oi", "oi_change"]].sort_values("ts_15m"),
            on="ts_15m",
            direction="nearest",
            tolerance=pd.Timedelta("15min")
        )
        result = merged_oi.drop(columns=["ts_15m"])
    else:
        result["oi_change"] = np.nan
        result["sum_oi"] = np.nan
        print(f"  NOTE: OI data unavailable for {symbol} (Binance 30-day limit — using NaN)")

    # 6. Merge funding rate (8-hourly → forward-fill to 15m)
    if not df_fr.empty:
        # Create 15m time index for the full range
        ts_range = pd.date_range(
            start=result["ts"].min(),
            end=result["ts"].max(),
            freq="15min"
        )
        ts_df = pd.DataFrame({"ts": ts_range})

        # Merge funding rate: forward-fill from 8h to 15m candles
        df_fr_sorted = df_fr.sort_values("ts")
        merged_fr = pd.merge_asof(
            ts_df.sort_values("ts"),
            df_fr_sorted[["ts", "funding_rate"]],
            on="ts",
            direction="backward"
        )
        # Now merge into result
        result["ts_floor"] = result["ts"].dt.floor("15min")
        merged_fr["ts"] = merged_fr["ts"].dt.floor("15min")
        result = pd.merge(
            result,
            merged_fr.rename(columns={"ts": "ts_floor"}),
            on="ts_floor",
            how="left"
        )
        result = result.drop(columns=["ts_floor"])
    else:
        result["funding_rate"] = np.nan

    # 7. Clean and save
    # Keep only columns we need
    keep_cols = ["ts", "ts_ms", "aggr_ratio", "n_trades", "oi_change", "funding_rate"]
    if "sum_oi" in result.columns:
        keep_cols.append("sum_oi")
    result = result[keep_cols].copy()

    # Filter to date range
    result = result[
        (result["ts"] >= pd.Timestamp("2025-10-15 06:45:00")) &
        (result["ts"] <= pd.Timestamp("2026-04-13 06:45:00"))
    ].reset_index(drop=True)

    result.to_parquet(out_path, index=False)
    print(f"\n  SAVED: {out_path}")
    print(f"  Shape: {result.shape}")
    print(f"  Columns: {list(result.columns)}")
    print(f"  aggr_ratio coverage: {result['aggr_ratio'].notna().sum()} / {len(result)}")
    print(f"  oi_change coverage: {result['oi_change'].notna().sum()} / {len(result)}")
    print(f"  funding_rate coverage: {result['funding_rate'].notna().sum()} / {len(result)}")

    # Sample stats
    print(f"\n  aggr_ratio: mean={result['aggr_ratio'].mean():.4f}, std={result['aggr_ratio'].std():.4f}")
    print(f"  aggr_ratio > 0.55 (buyers): {(result['aggr_ratio'] > 0.55).mean():.1%}")
    print(f"  aggr_ratio < 0.45 (sellers): {(result['aggr_ratio'] < 0.45).mean():.1%}")

    if result['oi_change'].notna().any():
        print(f"  oi_change: mean={result['oi_change'].mean():.6f}, std={result['oi_change'].std():.6f}")

    if result['funding_rate'].notna().any():
        print(f"  funding_rate: mean={result['funding_rate'].mean():.6f}")
        print(f"  funding > 0.0001 (overbought): {(result['funding_rate'] > 0.0001).mean():.1%}")
        print(f"  funding < -0.0001 (oversold): {(result['funding_rate'] < -0.0001).mean():.1%}")


def main():
    print("=" * 60)
    print("FETCH MICROSTRUCTURE DATA")
    print("=" * 60)
    print(f"Date range: 2025-10-15 -> 2026-04-13")
    print(f"Assets: SOLUSDT, ETHUSDT, XRPUSDT")
    print()

    for asset in ASSETS:
        build_micro_parquet(asset["symbol"], asset["out"])

    print("\n" + "=" * 60)
    print("DONE — All microstructure parquets saved")
    print("=" * 60)


if __name__ == "__main__":
    main()
