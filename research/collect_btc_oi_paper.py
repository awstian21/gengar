"""Capture Binance BTCUSDT 15m open interest for the OI shadow study.

Binance's public OI-history endpoint keeps only the latest 30 days. Run this
collector at least once per 15-minute session to build a local, reproducible
archive for future Polymarket outcome validation. It never places orders.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.btc_oi import classify_oversold_oi, oi_change_pct

URL = "https://fapi.binance.com/futures/data/openInterestHist"
OUT = ROOT / "logs" / "btcusdt_open_interest_15m.jsonl"


def fetch_rows() -> list[dict]:
    query = urlencode({"symbol": "BTCUSDT", "period": "15m", "limit": 3})
    with urlopen(f"{URL}?{query}", timeout=10) as response:  # nosec B310: fixed HTTPS host
        data = json.load(response)
    if not isinstance(data, list):
        raise RuntimeError("unexpected Binance OI response")
    return data


def main() -> None:
    rows = fetch_rows()
    change = oi_change_pct(rows)
    # This script records OI only. Price change is deliberately absent until
    # the signal/outcome join; do not derive an OI direction by itself.
    record = {
        "captured_at_ms": int(time.time() * 1000),
        "source": "binance_usdm_open_interest_history",
        "symbol": "BTCUSDT",
        "period": "15m",
        "rows": rows,
        "oi_change_pct": change,
        "oi_regime_without_price": classify_oversold_oi(
            price_change_pct=0.0, oi_change_pct=change
        ).label,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, separators=(",", ":")) + "\n")
    print(f"captured {len(rows)} OI rows; change={change!r}")


if __name__ == "__main__":
    main()
