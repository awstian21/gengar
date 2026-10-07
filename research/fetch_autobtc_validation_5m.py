"""Fetch the bounded 5m BTCUSDT cache used by actual-market Dual-TF validation."""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

START = datetime(2025, 10, 23, tzinfo=timezone.utc)
END = datetime(2026, 1, 25, tzinfo=timezone.utc)
STEP_MS = 5 * 60 * 1000
OUT = Path(__file__).resolve().parent / "btcusdt_5m_actual_validation.json"


def main() -> None:
    cursor = int(START.timestamp() * 1000)
    end_ms = int(END.timestamp() * 1000)
    rows: list[list[object]] = []
    while cursor < end_ms:
        query = urllib.parse.urlencode({
            "symbol": "BTCUSDT", "interval": "5m", "startTime": cursor,
            "endTime": end_ms - 1, "limit": 1000,
        })
        with urllib.request.urlopen(
            "https://api.binance.com/api/v3/klines?" + query, timeout=20
        ) as response:
            batch = json.load(response)
        if not batch:
            break
        rows.extend(batch)
        cursor = int(batch[-1][0]) + STEP_MS
        time.sleep(0.08)
    OUT.write_text(json.dumps(rows), encoding="utf-8")
    print(f"wrote {len(rows)} candles to {OUT}")


if __name__ == "__main__":
    main()
