"""
fetch_orderbook_proxy.py — Fetch current Binance order book snapshots + compute historical proxies.

For each asset:
  - Fetch live order book depth (20 levels) from Binance spot
  - Compute bid_ask_imbalance, spread_pct, bid_depth_10, ask_depth_10
  - Save snapshot to research/orderbook_snapshot.json

Historical order book proxy (since Binance doesn't provide historical OB):
  - Uses n_trades per 15m candle as order book activity proxy
  - Uses (high - low) / close as intra-candle spread proxy
  - These are already in the micro parquet and base parquet
"""

import sys
import json
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BINANCE_DEPTH = "https://api.binance.com/api/v3/depth"

ASSETS = ["SOLUSDT", "ETHUSDT", "XRPUSDT"]


def fetch_order_book(symbol: str, limit: int = 20) -> dict:
    """Fetch current order book snapshot from Binance."""
    print(f"\n[OB] Fetching {symbol} order book (depth={limit})...")
    try:
        resp = requests.get(BINANCE_DEPTH, params={"symbol": symbol, "limit": limit}, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"  ERROR: {e}")
        return {}

    bids = [(float(p), float(q)) for p, q in data["bids"]]  # (price, qty)
    asks = [(float(p), float(q)) for p, q in data["asks"]]

    if not bids or not asks:
        return {}

    best_bid = bids[0][0]
    best_ask = asks[0][0]
    mid_price = (best_bid + best_ask) / 2

    # Top 5 volume
    bid_vol_top5 = sum(q for _, q in bids[:5])
    ask_vol_top5 = sum(q for _, q in asks[:5])
    total_vol_top5 = bid_vol_top5 + ask_vol_top5

    bid_ask_imbalance = (bid_vol_top5 - ask_vol_top5) / total_vol_top5 if total_vol_top5 > 0 else 0.0
    spread_pct = (best_ask - best_bid) / best_ask

    # Depth within 1% of best bid/ask
    bid_depth_1pct = sum(q for p, q in bids if p >= best_bid * 0.99)
    ask_depth_1pct = sum(q for p, q in asks if p <= best_ask * 1.01)

    result = {
        "symbol":             symbol,
        "timestamp_utc":      datetime.now(timezone.utc).isoformat(),
        "best_bid":           best_bid,
        "best_ask":           best_ask,
        "mid_price":          mid_price,
        "spread_pct":         spread_pct,
        "bid_vol_top5":       bid_vol_top5,
        "ask_vol_top5":       ask_vol_top5,
        "bid_ask_imbalance":  bid_ask_imbalance,
        "bid_depth_1pct":     bid_depth_1pct,
        "ask_depth_1pct":     ask_depth_1pct,
        "depth_levels":       limit,
        "bids_raw":           bids[:10],
        "asks_raw":           asks[:10],
    }

    print(f"  {symbol}: bid={best_bid:.4f} ask={best_ask:.4f} spread={spread_pct*100:.4f}%")
    print(f"  bid_ask_imbalance={bid_ask_imbalance:+.4f} (>0=buy pressure, <0=sell pressure)")
    print(f"  bid_depth_1%={bid_depth_1pct:.1f} | ask_depth_1%={ask_depth_1pct:.1f}")
    interpretation = "NEUTRAL"
    if bid_ask_imbalance > 0.1:
        interpretation = "BUY PRESSURE — bids dominate"
    elif bid_ask_imbalance < -0.1:
        interpretation = "SELL PRESSURE — asks dominate"
    print(f"  Signal: {interpretation}")

    return result


def compute_historical_ob_proxy(symbol_short: str) -> dict:
    """
    Compute historical order book proxy metrics from parquet + micro parquet.
    These serve as proxies since Binance doesn't provide historical OB data.
    """
    print(f"\n[OB proxy] Computing historical OB proxy for {symbol_short.upper()}...")

    try:
        base = pd.read_parquet(f"research/{symbol_short}_ohlcv_15m.parquet")
        micro = pd.read_parquet(f"research/{symbol_short}_micro_15m.parquet")
        base = base[base["source"] == "binance"].copy()

        # Merge
        base["ts_floor"] = pd.to_datetime(base["ts"]).dt.floor("15min")
        micro["ts_floor"] = pd.to_datetime(micro["ts"]).dt.floor("15min")
        merged = pd.merge(base, micro[["ts_floor", "n_trades", "aggr_ratio"]], on="ts_floor", how="left")

        # Historical proxy metrics
        merged["spread_proxy"]    = (merged["high"] - merged["low"]) / merged["close"]
        merged["activity_pct"]    = merged["n_trades"].rank(pct=True)

        stats = {
            "symbol":            symbol_short.upper(),
            "n_candles":         len(merged),
            "spread_proxy_mean": merged["spread_proxy"].mean(),
            "spread_proxy_std":  merged["spread_proxy"].std(),
            "n_trades_mean":     merged["n_trades"].mean(),
            "n_trades_p40":      merged["n_trades"].quantile(0.40),
            "n_trades_p60":      merged["n_trades"].quantile(0.60),
            "n_trades_p80":      merged["n_trades"].quantile(0.80),
            "aggr_ratio_mean":   merged["aggr_ratio"].mean(),
            "high_activity_pct": (merged["activity_pct"] >= 0.40).mean(),
        }

        print(f"  n_trades p40={stats['n_trades_p40']:.0f} p60={stats['n_trades_p60']:.0f} p80={stats['n_trades_p80']:.0f}")
        print(f"  spread_proxy mean={stats['spread_proxy_mean']:.4f} std={stats['spread_proxy_std']:.4f}")
        print(f"  High activity candles (>p40): {stats['high_activity_pct']:.1%}")
        return stats

    except Exception as e:
        print(f"  ERROR computing OB proxy: {e}")
        return {"symbol": symbol_short.upper(), "error": str(e)}


def main():
    print("=" * 60)
    print("FETCH ORDER BOOK SNAPSHOTS + HISTORICAL PROXY")
    print("=" * 60)

    snapshot = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "live_snapshots": {},
        "historical_proxy": {},
        "notes": [
            "Binance does NOT provide historical order book data.",
            "Live snapshots are current-moment only (useful for real-time signal validation).",
            "Historical proxy uses n_trades and (high-low)/close as OB activity proxies.",
            "bid_ask_imbalance > 0 = buy pressure (bids > asks in top 5 levels)",
            "bid_ask_imbalance < 0 = sell pressure (asks > bids in top 5 levels)",
        ]
    }

    # Fetch live snapshots
    for symbol in ASSETS:
        ob = fetch_order_book(symbol, limit=20)
        if ob:
            snapshot["live_snapshots"][symbol] = ob

    # Compute historical proxies
    for sym in ["sol", "eth", "xrp"]:
        proxy = compute_historical_ob_proxy(sym)
        snapshot["historical_proxy"][sym.upper()] = proxy

    # Save snapshot
    out_path = "research/orderbook_snapshot.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)

    print(f"\n[SAVED] {out_path}")
    print("\n=== SUMMARY ===")
    for sym, ob in snapshot["live_snapshots"].items():
        imb = ob.get("bid_ask_imbalance", 0)
        spread = ob.get("spread_pct", 0)
        signal = "BUY_BIAS" if imb > 0.05 else ("SELL_BIAS" if imb < -0.05 else "NEUTRAL")
        print(f"  {sym}: spread={spread*100:.4f}%  imbalance={imb:+.4f}  signal={signal}")

    print("\nHistorical OB proxy n_trades percentiles:")
    for sym, proxy in snapshot["historical_proxy"].items():
        if "n_trades_p40" in proxy:
            print(f"  {sym}: p40={proxy['n_trades_p40']:.0f}, p60={proxy['n_trades_p60']:.0f}, p80={proxy['n_trades_p80']:.0f}")


if __name__ == "__main__":
    main()
