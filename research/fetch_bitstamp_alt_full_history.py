"""Download complete available Bitstamp 15-minute USD history for ETH, SOL and XRP.

Public market-data only.  The process is resumable through JSONL partial files
and writes compressed normalized candles compatible with the BTC research data.
"""

from __future__ import annotations

import argparse
import gzip
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API = "https://www.bitstamp.net/api/v2/ohlc/{symbol}/"
STEP_S = 900
PAGE_SIZE = 1000
# Intentionally earlier than each listing. Discovery advances until Bitstamp
# returns its first candle, so no assumed listing date becomes an observation.
EARLIEST_TS = 1356998400  # 2013-01-01 UTC
DISCOVERY_STEP_S = 90 * 86400
SYMBOLS = ("ethusd", "solusd", "xrpusd")


def fetch_page(symbol: str, start: int) -> list[dict]:
    query = urlencode({"step": STEP_S, "limit": PAGE_SIZE, "start": start})
    request = Request(
        API.format(symbol=symbol) + "?" + query,
        headers={"Accept": "application/json", "User-Agent": "gengar-research/1.0"},
    )
    for attempt in range(6):
        try:
            with urlopen(request, timeout=45) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return list(payload.get("data", {}).get("ohlc", []))
        except Exception:
            if attempt == 5:
                raise
            time.sleep(2**attempt)
    return []


def normalize(row: dict) -> dict:
    return {
        "timestamp": int(row["timestamp"]),
        "open": float(row["open"]),
        "high": float(row["high"]),
        "low": float(row["low"]),
        "close": float(row["close"]),
        "volume": float(row["volume"]),
    }


def read_partial(path: Path) -> dict[int, dict]:
    if not path.exists():
        return {}
    values: dict[int, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            values[int(row["timestamp"])] = row
    return values


def write_status(path: Path, **values: object) -> None:
    path.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")


def fetch_symbol(symbol: str, out_dir: Path) -> None:
    partial = out_dir / f"{symbol}_15m_bitstamp.partial.jsonl"
    output = out_dir / f"{symbol}_15m_bitstamp_full.json.gz"
    status = out_dir / f"{symbol}_15m_bitstamp_status.json"
    rows = read_partial(partial)
    cursor = max(rows) + STEP_S if rows else EARLIEST_TS
    discovered = bool(rows)
    pages = 0

    while True:
        requested_start = cursor
        page = fetch_page(symbol, cursor)
        if not page:
            if not discovered:
                cursor += DISCOVERY_STEP_S
                # Nothing listed before this timestamp; continue discovery.
                if cursor < int(time.time()):
                    continue
            break
        discovered = True
        normalized = [normalize(item) for item in page]
        last_ts = max(row["timestamp"] for row in normalized)
        # Bitstamp clamps a start beyond the last available candle to its most
        # recent full page instead of returning [].  Without this guard a
        # complete download loops forever over that final page.
        if discovered and last_ts < requested_start:
            break
        for row in normalized:
            rows[row["timestamp"]] = row
        cursor = last_ts + STEP_S
        pages += 1

        # A line-oriented checkpoint makes interruption and resume safe.
        if pages % 25 == 0:
            partial.write_text(
                "".join(json.dumps(row, separators=(",", ":")) + "\n" for _, row in sorted(rows.items())),
                encoding="utf-8",
            )
        write_status(
            status,
            symbol=symbol,
            candles=len(rows),
            first_timestamp=min(rows) if rows else None,
            last_timestamp=max(rows) if rows else None,
            next_timestamp=cursor,
            complete=False,
        )
        print(f"{symbol} candles={len(rows)} last={last_ts}", flush=True)
        time.sleep(0.20)

    ordered = [row for _, row in sorted(rows.items())]
    with gzip.open(output, "wt", encoding="utf-8") as handle:
        json.dump(ordered, handle, separators=(",", ":"))
    partial.unlink(missing_ok=True)
    write_status(
        status,
        symbol=symbol,
        candles=len(ordered),
        first_timestamp=ordered[0]["timestamp"] if ordered else None,
        last_timestamp=ordered[-1]["timestamp"] if ordered else None,
        complete=True,
        output=str(output),
        completed_at=datetime.now(timezone.utc).isoformat(),
    )
    print(json.dumps({"symbol": symbol, "candles": len(ordered), "output": str(output)}), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path("data"))
    parser.add_argument("--symbols", nargs="*", choices=SYMBOLS, default=list(SYMBOLS))
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for symbol in args.symbols:
        fetch_symbol(symbol, args.out_dir)


if __name__ == "__main__":
    main()
