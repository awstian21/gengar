"""Score fixed historical AutoBTC signals against settled altcoin contracts.

Bitstamp candles are an independent price feed; contract outcomes come from the
local resolved Gamma archive. No entry price or PnL is imputed.
"""

from __future__ import annotations

import gzip
import json
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from audit_bitstamp_alt_history import ROOT, STEP, rsi


MARKETS = ROOT / "research" / "resolved_markets.parquet"
OUT = ROOT / "research" / "alt_bitstamp_actual_market_replay_2026-10-09.json"
ASSETS = {"ethusd": "eth", "solusd": "sol", "xrpusd": "xrp"}


def load_markets() -> dict[str, dict[int, bool]]:
    frame = pd.read_parquet(MARKETS, columns=["slug", "outcomes", "outcome_prices"])
    result: dict[str, dict[int, bool]] = {}
    for symbol, prefix in ASSETS.items():
        sample = frame[frame["slug"].str.match(rf"^{prefix}-(?:updown|up-or-down)-15m-\d+$", na=False)]
        sample = sample.drop_duplicates("slug")
        market: dict[int, bool] = {}
        for row in sample.itertuples(index=False):
            try:
                outcomes = [str(x).lower() for x in json.loads(row.outcomes)]
                up_price = float(json.loads(row.outcome_prices)[outcomes.index("up")])
                if up_price >= 0.95 or up_price <= 0.05:
                    market[int(row.slug.rsplit("-", 1)[-1])] = up_price >= 0.95
            except (ValueError, TypeError, IndexError, json.JSONDecodeError):
                continue
        result[symbol] = market
    return result


def score_symbol(symbol: str, markets: dict[int, bool]) -> dict:
    path = ROOT / "data" / f"{symbol}_15m_bitstamp_full.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        rows = json.load(handle)
    buckets = {"SMA5": Counter(), "RSI": Counter()}
    yearly: dict[str, dict[str, Counter]] = {}
    closes: deque[float] = deque(maxlen=50)
    ranges: deque[float] = deque(maxlen=14)
    matched = 0
    spot_agreement = Counter()
    prior = None
    for i, row in enumerate(rows):
        ts = int(row["timestamp"])
        close = float(row["close"])
        if prior is not None and ts - int(prior["timestamp"]) == STEP:
            h, l, pc = float(row["high"]), float(row["low"]), float(prior["close"])
            ranges.append(max(h - l, abs(h - pc), abs(l - pc)))
        else:
            ranges.clear()
            closes.clear()
        closes.append(close)
        start = ts + STEP
        if start in markets:
            matched += 1
            actual_up = markets[start]
            if i + 1 < len(rows) and int(rows[i + 1]["timestamp"]) == start:
                next_row = rows[i + 1]
                next_open, next_close = float(next_row["open"]), float(next_row["close"])
                if next_close != next_open:
                    spot_agreement["n"] += 1
                    spot_agreement["agree"] += (next_close > next_open) == actual_up
            if len(closes) >= 50 and len(ranges) == 14 and datetime.fromtimestamp(start, timezone.utc).hour != 13:
                if sum(ranges) / 14 / close >= 0.0008:
                    sma = sum(list(closes)[-5:]) / 5
                    deviation = (close - sma) / sma
                    directions = {
                        "SMA5": True if deviation < -0.004 else False if deviation > 0.004 else None,
                        "RSI": True if rsi(closes) < 30 else False if rsi(closes) > 70 else None,
                    }
                    year = str(datetime.fromtimestamp(start, timezone.utc).year)
                    for name, up_signal in directions.items():
                        if up_signal is None:
                            continue
                        annual = yearly.setdefault(year, {}).setdefault(name, Counter())
                        for bucket in (buckets[name], annual):
                            bucket["n"] += 1
                            bucket["wins"] += up_signal == actual_up
        prior = row

    def finalize(counter: Counter) -> dict:
        return {"n": counter["n"], "wins": counter["wins"], "win_rate": round(counter["wins"] / counter["n"], 4) if counter["n"] else None}

    return {
        "settled_markets_in_archive": len(markets),
        "matched_market_starts": matched,
        "spot_vs_contract_direction": {"n": spot_agreement["n"], "agree": spot_agreement["agree"], "agreement_rate": round(spot_agreement["agree"] / spot_agreement["n"], 4) if spot_agreement["n"] else None},
        "signals": {name: finalize(bucket) for name, bucket in buckets.items()},
        "annual": {year: {name: finalize(bucket) for name, bucket in group.items()} for year, group in sorted(yearly.items())},
    }


def main() -> None:
    markets = load_markets()
    result = {symbol: score_symbol(symbol, values) for symbol, values in markets.items()}
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
