"""Audit full Bitstamp altcoin history and replay fixed AutoBTC direction rules.

This is a spot-price directional proxy, not a Polymarket PnL backtest. It uses
only completed candles for signals and never loads credentials or trading code.
"""

from __future__ import annotations

import gzip
import json
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "research" / "bitstamp_alt_history_audit_2026-10-09.json"
STEP = 900
SYMBOLS = ("ethusd", "solusd", "xrpusd")


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def rsi(closes: deque[float]) -> float:
    values = list(closes)[-15:]
    gains = sum(max(values[i] - values[i - 1], 0) for i in range(1, 15)) / 14
    losses = sum(max(values[i - 1] - values[i], 0) for i in range(1, 15)) / 14
    return 100.0 if losses == 0 else 100.0 - 100.0 / (1.0 + gains / losses)


def audit(symbol: str) -> dict:
    path = ROOT / "data" / f"{symbol}_15m_bitstamp_full.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        rows = json.load(handle)
    quality = Counter()
    signals: dict[str, Counter] = {"SMA5": Counter(), "RSI": Counter()}
    annual: dict[str, dict[str, Counter]] = {}
    closes: deque[float] = deque(maxlen=50)
    true_ranges: deque[float] = deque(maxlen=14)
    prior = None
    largest_gap = 0
    for i, row in enumerate(rows):
        ts = int(row["timestamp"])
        o, h, l, c, volume = (float(row[k]) for k in ("open", "high", "low", "close", "volume"))
        if ts % STEP:
            quality["unaligned_timestamps"] += 1
        if min(o, h, l, c) <= 0 or h < max(o, c, l) or l > min(o, c, h) or volume < 0:
            quality["invalid_ohlcv"] += 1
        if volume == 0:
            quality["zero_volume"] += 1
        if prior is not None:
            delta = ts - int(prior["timestamp"])
            if delta <= 0:
                quality["unordered_or_duplicate"] += 1
            elif delta > STEP:
                quality["gaps"] += 1
                quality["missing_slots"] += delta // STEP - 1
                largest_gap = max(largest_gap, delta)
            if delta == STEP:
                prev_close = float(prior["close"])
                true_ranges.append(max(h - l, abs(h - prev_close), abs(l - prev_close)))
            else:
                true_ranges.clear()
                closes.clear()
        closes.append(c)
        # At market start of row i+1, only rows through i have closed.
        if i + 1 < len(rows) and int(rows[i + 1]["timestamp"]) == ts + STEP:
            next_row = rows[i + 1]
            next_open, next_close = float(next_row["open"]), float(next_row["close"])
            if next_close != next_open:
                quality["scorable_next_candles"] += 1
                if len(closes) >= 50 and len(true_ranges) == 14:
                    start_ts = ts + STEP
                    if datetime.fromtimestamp(start_ts, timezone.utc).hour != 13:
                        atr_pct = (sum(true_ranges) / 14) / c
                        if atr_pct >= 0.0008:
                            sma = sum(list(closes)[-5:]) / 5
                            deviation = (c - sma) / sma
                            directions = {
                                "SMA5": "UP" if deviation < -0.004 else "DOWN" if deviation > 0.004 else None,
                                "RSI": "UP" if rsi(closes) < 30 else "DOWN" if rsi(closes) > 70 else None,
                            }
                            actual = "UP" if next_close > next_open else "DOWN"
                            year = str(datetime.fromtimestamp(start_ts, timezone.utc).year)
                            for name, direction in directions.items():
                                if direction is None:
                                    continue
                                bucket = signals[name]
                                year_bucket = annual.setdefault(year, {}).setdefault(name, Counter())
                                for counter in (bucket, year_bucket):
                                    counter["n"] += 1
                                    counter["wins"] += direction == actual
                                    counter[f"{direction.lower()}_n"] += 1
                                    counter[f"{direction.lower()}_wins"] += direction == actual
        prior = row

    def finalize(counter: Counter) -> dict:
        result = dict(counter)
        result["win_rate"] = round(counter["wins"] / counter["n"], 4) if counter["n"] else None
        return result

    return {
        "symbol": symbol,
        "source": str(path.relative_to(ROOT)),
        "candles": len(rows),
        "first_utc": iso(int(rows[0]["timestamp"])),
        "last_utc": iso(int(rows[-1]["timestamp"])),
        "quality": dict(quality),
        "largest_gap_minutes": largest_gap // 60,
        "signals": {name: finalize(bucket) for name, bucket in signals.items()},
        "annual": {year: {name: finalize(bucket) for name, bucket in group.items()} for year, group in sorted(annual.items())},
    }


def main() -> None:
    results = {symbol: audit(symbol) for symbol in SYMBOLS}
    OUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    for symbol, result in results.items():
        print(json.dumps({k: result[k] for k in ("symbol", "candles", "first_utc", "last_utc", "quality", "largest_gap_minutes", "signals")}))


if __name__ == "__main__":
    main()
