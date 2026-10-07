"""Capture BTC OI and higher-timeframe context for the AutoBTC shadow study.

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

from core.btc_macro_regime import classify_macro
from core.btc_oi import classify_oversold_oi, oi_change_pct

OI_URL = "https://fapi.binance.com/futures/data/openInterestHist"
KLINES_URL = "https://api.binance.com/api/v3/klines"
OUT = ROOT / "logs" / "btcusdt_oi_macro_15m.jsonl"


def fetch_json(url: str, params: dict[str, str]) -> list:
    with urlopen(f"{url}?{urlencode(params)}", timeout=10) as response:  # nosec B310: fixed HTTPS hosts
        data = json.load(response)
    if not isinstance(data, list):
        raise RuntimeError("unexpected Binance response")
    return data


def fetch_oi_rows() -> list[dict]:
    return fetch_json(OI_URL, {"symbol": "BTCUSDT", "period": "15m", "limit": "3"})


def fetch_closed_closes(interval: str) -> list[float]:
    rows = fetch_json(KLINES_URL, {"symbol": "BTCUSDT", "interval": interval, "limit": "60"})
    # The final candle is still forming; do not let it leak into a regime label.
    return [float(row[4]) for row in rows[:-1]]


def main() -> None:
    oi_rows = fetch_oi_rows()
    change = oi_change_pct(oi_rows)
    macro = classify_macro(fetch_closed_closes("4h"), fetch_closed_closes("1d"))
    record = {
        "captured_at_ms": int(time.time() * 1000),
        "source": "binance_usdm_open_interest_history+spot_klines",
        "symbol": "BTCUSDT",
        "period": "15m",
        "oi_rows": oi_rows,
        "oi_change_pct": change,
        # OI alone is deliberately neutral: price direction is joined later.
        "oi_regime_without_price": classify_oversold_oi(
            price_change_pct=0.0, oi_change_pct=change
        ).label,
        "macro": macro,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, separators=(",", ":")) + "\n")
    print(
        f"captured {len(oi_rows)} OI rows; change={change!r}; "
        f"macro={macro['label']}; oversold-risk={macro['oversold_long_risk']}"
    )


if __name__ == "__main__":
    main()
