"""Fetch public Bitfinex BTC/USD 15-minute candles for long-history research.

The output is normalized to the existing session-analysis schema.  It is
research data only: no credentials, order APIs, or trading actions are used.
"""
from __future__ import annotations

import argparse
import gzip
import json
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API = "https://api-pub.bitfinex.com/v2/candles/trade:15m:tBTCUSD/hist"
EARLIEST_MS = 1364773500000  # First public 15m BTC/USD candle: 2013-03-31 23:45 UTC.
INTERVAL_MS = 15 * 60 * 1000
PAGE_SIZE = 10_000


def fetch_page(start_ms: int) -> list[list]:
    query = urlencode({"start": start_ms, "limit": PAGE_SIZE, "sort": 1})
    req = Request(
        f"{API}?{query}",
        headers={"User-Agent": "gengar-research/1.0", "Accept": "application/json"},
    )
    for attempt in range(5):
        try:
            with urlopen(req, timeout=45) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if isinstance(payload, list):
                return payload
            raise RuntimeError(f"Unexpected Bitfinex response: {payload!r}")
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2**attempt)
    return []


def normalize(row: list) -> dict:
    # Bitfinex candle order is MTS, OPEN, CLOSE, HIGH, LOW, VOLUME.
    return {
        "timestamp": int(row[0]) // 1000,
        "open": float(row[1]),
        "close": float(row[2]),
        "high": float(row[3]),
        "low": float(row[4]),
        "volume": float(row[5]),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("data/btcusd_15m_bitfinex_full.json.gz"))
    parser.add_argument("--start-ms", type=int, default=EARLIEST_MS)
    args = parser.parse_args()

    rows: list[list] = []
    cursor = args.start_ms
    while True:
        page = fetch_page(cursor)
        if not page:
            break
        rows.extend(page)
        last_open = int(page[-1][0])
        next_cursor = last_open + INTERVAL_MS
        if next_cursor <= cursor or len(page) < PAGE_SIZE:
            break
        cursor = next_cursor
        print(f"fetched={len(rows)} start={rows[0][0]} end={last_open}", flush=True)
        time.sleep(0.35)

    dedup = {int(row[0]): normalize(row) for row in rows}
    ordered = [dedup[key] for key in sorted(dedup)]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, "wt", encoding="utf-8") as handle:
        json.dump(ordered, handle)
    print(json.dumps({
        "rows": len(ordered),
        "start": ordered[0]["timestamp"] if ordered else None,
        "end": ordered[-1]["timestamp"] if ordered else None,
        "out": str(args.out),
    }))


if __name__ == "__main__":
    main()
