"""Fetch a reproducible recent BTC positioning/spot window for offline research.

Read-only public Binance endpoints. The output is local research data, ignored by
Git, and cannot recover expired options open-interest snapshots.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests


PERIOD_MS = 900_000
DAY_MS = 86_400_000
WINDOW_MS = 4 * DAY_MS
POSITION_URL = "https://fapi.binance.com/futures/data/topLongShortPositionRatio"
SPOT_URL = "https://api.binance.com/api/v3/klines"


def _pages(session: requests.Session, url: str, base_params: dict, start_ms: int, end_ms: int) -> list:
    rows: dict[int, object] = {}
    for window_start in range(start_ms, end_ms, WINDOW_MS):
        window_end = min(window_start + WINDOW_MS, end_ms)
        response = session.get(url, params={
            **base_params, "startTime": window_start,
            "endTime": window_end - 1, "limit": 500,
        }, timeout=20)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError(f"Unexpected public endpoint response: {url}")
        for row in payload:
            stamp = int(row["timestamp"] if isinstance(row, dict) else row[0])
            if start_ms <= stamp < end_ms:
                rows[stamp] = row
        time.sleep(0.15)
    return [rows[stamp] for stamp in sorted(rows)]


def fetch_window(days: int = 29, *, now_ms: int | None = None,
                 session: requests.Session | None = None) -> dict:
    if not 1 <= days <= 29:
        raise ValueError("days must be between 1 and 29")
    now_ms = now_ms or int(time.time() * 1000)
    end_ms = now_ms // PERIOD_MS * PERIOD_MS  # current forming bar excluded
    start_ms = end_ms - days * DAY_MS
    session = session or requests.Session()
    position = _pages(session, POSITION_URL, {
        "symbol": "BTCUSDT", "period": "15m",
    }, start_ms, end_ms)
    spot = _pages(session, SPOT_URL, {
        "symbol": "BTCUSDT", "interval": "15m",
    }, start_ms, end_ms)
    return {
        "metadata": {
            "source": "binance_public_usdm_top_position_and_spot",
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "start_ms": start_ms, "end_exclusive_ms": end_ms,
            "position_timestamp_convention": "15m period end",
            "spot_timestamp_convention": "15m candle open",
            "historical_backtest_lag": "use prior closed position period to allow publication latency",
        },
        "top_positions": position,
        "spot_klines": spot,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=29)
    parser.add_argument("--output", type=Path, default=Path("research/data/btc_positioning_29d.json"))
    args = parser.parse_args()
    result = fetch_window(args.days)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "top_position_periods": len(result["top_positions"]),
        "spot_candles": len(result["spot_klines"]),
        "first_position_ms": result["top_positions"][0]["timestamp"] if result["top_positions"] else None,
        "last_position_ms": result["top_positions"][-1]["timestamp"] if result["top_positions"] else None,
    }))


if __name__ == "__main__":
    main()
