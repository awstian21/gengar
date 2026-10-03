"""Fetch the complete public Binance BTCUSDT 15-minute kline history."""
from __future__ import annotations

import argparse
import gzip
import json
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API = "https://api.binance.com/api/v3/klines"
START_MS = 1502942400000  # Binance BTCUSDT listing-era start, 2017-08-17.


def fetch_page(start_ms: int, limit: int = 1000) -> list[list]:
    query = urlencode({"symbol": "BTCUSDT", "interval": "15m", "startTime": start_ms, "limit": limit})
    req = Request(f"{API}?{query}", headers={"User-Agent": "gengar-research/1.0"})
    for attempt in range(5):
        try:
            with urlopen(req, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if isinstance(payload, list):
                return payload
            raise RuntimeError(payload)
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
    return []


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("data/btcusdt_15m_binance_full.json.gz"))
    parser.add_argument("--start-ms", type=int, default=START_MS)
    args = parser.parse_args()
    rows: list[list] = []
    cursor = args.start_ms
    while True:
        page = fetch_page(cursor)
        if not page:
            break
        rows.extend(page)
        last_open = int(page[-1][0])
        next_cursor = last_open + 15 * 60 * 1000
        if next_cursor <= cursor or len(page) < 1000:
            break
        cursor = next_cursor
        if len(rows) % 10000 == 0:
            print(f"fetched={len(rows)} start={rows[0][0]} end={last_open}", flush=True)
        time.sleep(0.12)
    dedup = {int(row[0]): row for row in rows}
    ordered = [dedup[key] for key in sorted(dedup)]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, "wt", encoding="utf-8") as handle:
        json.dump(ordered, handle)
    print(json.dumps({"rows": len(ordered), "start_ms": ordered[0][0] if ordered else None, "end_ms": ordered[-1][0] if ordered else None, "out": str(args.out)}))


if __name__ == "__main__":
    main()
