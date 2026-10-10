"""Offline directional diagnostic of BTC BB signals versus prior positioning.

This is not a Polymarket P&L backtest: Binance spot closes are only a proxy
for next-window direction and no executable prediction-market quote is used.
"""

from __future__ import annotations

import argparse
import bisect
import json
from collections import defaultdict
from pathlib import Path

from engine.modules.auto_btc import AutoBTC


PERIOD_MS = 900_000


def prior_position_row(rows: list[dict], period_end_ms: int) -> dict | None:
    """Use one full 15m publication-latency bar; never the signal's period."""
    times = [int(row["timestamp"]) for row in rows]
    index = bisect.bisect_right(times, period_end_ms - PERIOD_MS) - 1
    if index < 0 or period_end_ms - times[index] > 2 * PERIOD_MS:
        return None
    return rows[index]


def replay(data: dict) -> dict:
    raw_spot = data["spot_klines"]
    positions = sorted(data["top_positions"], key=lambda row: int(row["timestamp"]))
    position_times = [int(row["timestamp"]) for row in positions]
    position_shares = [float(row["longAccount"]) for row in positions]
    candles = [{
        "ts": int(row[0]), "open": float(row[1]), "high": float(row[2]),
        "low": float(row[3]), "close": float(row[4]), "volume": float(row[5]),
    } for row in raw_spot]
    bot = AutoBTC.__new__(AutoBTC)  # calculation methods only; no client or engine
    observations = []
    for i in range(49, len(candles) - 1):
        current, following = candles[i:i + 2]
        if following["ts"] != current["ts"] + PERIOD_MS:
            continue
        # The live method expects the last item to be forming. This placeholder
        # contains no future price or volume and is excluded by _get_signals.
        placeholder = {**current, "ts": current["ts"] + PERIOD_MS}
        signals = bot._get_signals(candles[i - 49:i + 1] + [placeholder], [])
        direction = signals["bb_stochrsi_15m"]
        if direction is None:
            continue
        decision_ms = current["ts"] + PERIOD_MS
        position = prior_position_row(positions, decision_ms)
        share = float(position["longAccount"]) if position else None
        position_index = bisect.bisect_right(position_times, decision_ms - PERIOD_MS) - 1
        prior_window = position_shares[max(0, position_index - 32):position_index]
        percentile = (
            sum(value <= share for value in prior_window) / len(prior_window)
            if share is not None and len(prior_window) >= 24 else None
        )
        relative_bucket = (
            "LOW" if percentile is not None and percentile <= 0.25 else
            "HIGH" if percentile is not None and percentile >= 0.75 else
            "MIDDLE" if percentile is not None else "UNAVAILABLE"
        )
        if share is None:
            crowd = "UNAVAILABLE"
        elif share >= 0.60:
            crowd = "LONGS"
        elif share <= 0.40:
            crowd = "SHORTS"
        else:
            crowd = "BALANCED"
        relation = (
            "SAME_SIDE" if (direction == "UP" and crowd == "LONGS") or
            (direction == "DOWN" and crowd == "SHORTS") else
            "OPPOSITE_SIDE" if crowd in ("LONGS", "SHORTS") else crowd
        )
        next_move = following["close"] - current["close"]
        observations.append({
            "decision_ms": decision_ms, "direction": direction,
            "position_period_end_ms": int(position["timestamp"]) if position else None,
            "top_position_long_share": share, "crowded_side": crowd,
            "relative_8h_percentile": percentile,
            "relative_8h_bucket_exploratory": relative_bucket,
            "signal_crowding_relation": relation,
            "next_spot_directional_hit": (
                None if next_move == 0 else
                (next_move > 0) == (direction == "UP")
            ),
        })
    groups = defaultdict(list)
    relative_groups = defaultdict(list)
    for row in observations:
        groups[(row["direction"], row["signal_crowding_relation"])].append(row)
        relative_groups[(row["direction"], row["relative_8h_bucket_exploratory"])].append(row)
    grouped = [{
        "direction": direction, "crowding_relation": relation,
        "signals": len(items),
        "hits": sum(item["next_spot_directional_hit"] is True for item in items),
        "misses": sum(item["next_spot_directional_hit"] is False for item in items),
        "ties": sum(item["next_spot_directional_hit"] is None for item in items),
    } for (direction, relation), items in sorted(groups.items())]
    relative_grouped = [{
        "direction": direction, "relative_8h_bucket_exploratory": bucket,
        "signals": len(items),
        "hits": sum(item["next_spot_directional_hit"] is True for item in items),
        "misses": sum(item["next_spot_directional_hit"] is False for item in items),
        "ties": sum(item["next_spot_directional_hit"] is None for item in items),
    } for (direction, bucket), items in sorted(relative_groups.items())]
    return {
        "method": "current AutoBTC BB+StochRSI 15m indicator, 50 closed candles; prior Binance top-position period; next Binance spot close directional proxy",
        "limitations": "No Polymarket ask, fee, fill, Chainlink resolution or options-OI history; not an executable edge estimate",
        "spot_candles": len(candles), "position_periods": len(positions),
        "signals": len(observations), "groups": grouped,
        "relative_8h_groups_exploratory": relative_grouped,
        "observations": observations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("research/data/btc_positioning_29d.json"))
    parser.add_argument("--output", type=Path, default=Path("research/data/btc_positioning_replay_29d.json"))
    args = parser.parse_args()
    result = replay(json.loads(args.input.read_text(encoding="utf-8")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "observations"}, indent=2))


if __name__ == "__main__":
    main()
