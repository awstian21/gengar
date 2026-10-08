"""Reconstruct the April 2026 AutoBTC profile without touching live execution.

This is deliberately an outcome-only replay.  The archived Gamma records retain
the resolved contract result, but not a contemporaneous order-book snapshot.  It
therefore measures directional hit rate only; it does not invent historical
fills, PnL, or a tradable EV.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
RESEARCH = ROOT / "research"
JOURNAL = ROOT / "logs" / "auto_btc_journal.jsonl"
OUT = RESEARCH / "historical_autobtc_profile_replay_2026-10-08.json"

# Source: git commit 3487b3b (AutoBTC v18 lineage), not an optimized sweep.
PROFILE = {
    "source_commit": "3487b3b",
    "sma_period": 5,
    "sma_threshold": 0.004,
    "rsi_period": 14,
    "rsi_oversold": 30.0,
    "rsi_overbought": 70.0,
    "atr_period": 14,
    "atr_min_pct": 0.0008,
    "excluded_hours_utc": [13],
}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def market_start(row: dict) -> int | None:
    if row.get("start_ts"):
        return int(row["start_ts"])
    match = re.search(r"-(\d+)$", row.get("slug", ""))
    return int(match.group(1)) if match else None


def winner(row: dict) -> str | None:
    value = row.get("winner")
    if value in {"Up", "Down"}:
        return value.upper()
    outcomes = row.get("outcomes", [])
    prices = row.get("outcomePrices", [])
    if isinstance(outcomes, str):
        outcomes = json.loads(outcomes)
    if isinstance(prices, str):
        prices = json.loads(prices)
    for outcome, price in zip(outcomes, prices):
        if float(price) >= 0.999:
            return str(outcome).upper()
    return None


def is_resolved(row: dict) -> bool:
    return bool(winner(row)) and row.get("closed", True)


def read_candles(path: Path) -> list[dict]:
    rows = load_json(path)
    return [
        {"ts": int(x["timestamp"]), "high": float(x["high"]), "low": float(x["low"]),
         "close": float(x["close"]), "volume": float(x["volume"])}
        for x in rows
    ]


def rsi(closes: list[float], period: int) -> float | None:
    if len(closes) < period + 1:
        return None
    values = closes[-(period + 1):]
    gains = [max(values[i] - values[i - 1], 0.0) for i in range(1, len(values))]
    losses = [max(values[i - 1] - values[i], 0.0) for i in range(1, len(values))]
    avg_gain, avg_loss = sum(gains) / period, sum(losses) / period
    if avg_loss == 0:
        return 100.0
    return 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))


def atr(candles: list[dict], period: int) -> float | None:
    if len(candles) < period + 1:
        return None
    values = candles[-(period + 1):]
    ranges = [
        max(values[i]["high"] - values[i]["low"], abs(values[i]["high"] - values[i - 1]["close"]),
            abs(values[i]["low"] - values[i - 1]["close"]))
        for i in range(1, len(values))
    ]
    return sum(ranges) / period


def signals_before(candles: list[dict], start_ts: int) -> dict[str, str | None]:
    # The live module uses completed candles only; the candle that begins at
    # `start_ts` is still forming and is intentionally excluded.
    prior = [c for c in candles if c["ts"] < start_ts]
    if len(prior) < 50 or start_ts % 86400 // 3600 in PROFILE["excluded_hours_utc"]:
        return {"SMA5": None, "RSI": None}
    closes = [c["close"] for c in prior]
    current_atr = atr(prior, PROFILE["atr_period"])
    if current_atr is None or current_atr / closes[-1] < PROFILE["atr_min_pct"]:
        return {"SMA5": None, "RSI": None}
    sma5 = sum(closes[-PROFILE["sma_period"]:]) / PROFILE["sma_period"]
    deviation = (closes[-1] - sma5) / sma5
    sma_signal = "UP" if deviation < -PROFILE["sma_threshold"] else "DOWN" if deviation > PROFILE["sma_threshold"] else None
    value = rsi(closes, PROFILE["rsi_period"])
    rsi_signal = "UP" if value is not None and value < PROFILE["rsi_oversold"] else "DOWN" if value is not None and value > PROFILE["rsi_overbought"] else None
    return {"SMA5": sma_signal, "RSI": rsi_signal}


def score(rows: list[tuple[str, str]]) -> dict:
    n = len(rows)
    wins = sum(direction == actual for direction, actual in rows)
    if n:
        z = 1.96
        p = wins / n
        centre = (p + z * z / (2 * n)) / (1 + z * z / n)
        radius = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / (1 + z * z / n)
        lower = round(centre - radius, 4)
    else:
        lower = None
    return {
        "n": n, "wins": wins, "losses": n - wins,
        "win_rate": round(wins / n, 4) if n else None,
        "wilson_lower_95": lower,
    }


def journal_summary() -> dict:
    rows = [json.loads(line) for line in JOURNAL.read_text(encoding="utf-8").splitlines() if line.strip()]
    # The April legacy cohort predates the later paper runs.  Some settlement
    # rows lack an order id, so keep the operational journal separately from
    # the stricter transaction-id-only subset.
    legacy_cutoff = 1780000000  # 2026-05-05 UTC; safely before dry-run cohorts.
    legacy = [r for r in rows if not r.get("reconstructed") and r.get("ts", 0) < legacy_cutoff]
    closed = [r for r in legacy if r.get("outcome") in {"WIN", "LOSS"}]
    txid_closed = [r for r in closed if r.get("order_id") not in {None, "DRY_RUN"}]
    by_signal = {}
    for signal in sorted({r["signal"] for r in closed}):
        subset = [r for r in closed if r["signal"] == signal]
        by_signal[signal] = {
            "n": len(subset), "wins": sum(r["outcome"] == "WIN" for r in subset),
            "pnl_usdc": round(sum(float(r.get("pnl") or 0) for r in subset), 4),
        }
    return {
        "window": "2026-04-07 through 2026-04-21 (legacy operational journal)",
        "legacy_resolved_records": len(closed),
        "wins": sum(r["outcome"] == "WIN" for r in closed),
        "losses": sum(r["outcome"] == "LOSS" for r in closed),
        "pnl_usdc": round(sum(float(r.get("pnl") or 0) for r in closed), 4),
        "transaction_id_resolved_subset": len(txid_closed),
        "by_signal": by_signal,
    }


def main() -> None:
    candles_15m = read_candles(RESEARCH / "btc_ohlcv_15m.json")
    markets_15m = load_json(RESEARCH / "polymarket_btc_markets.json")
    # 5m records are retained to document the historical journal's mixed
    # contract labels.  The v18 SMA5/RSI implementation actually requested 15m.
    markets_5m = load_json(RESEARCH / "polymarket_btc_5m_markets.json")

    matched = {"SMA5": [], "RSI": []}
    coverage = {"resolved_15m": 0, "with_price_history": 0}
    for market in markets_15m:
        start, actual = market_start(market), winner(market)
        if not start or not actual or not is_resolved(market):
            continue
        coverage["resolved_15m"] += 1
        if not (candles_15m[0]["ts"] + 50 * 900 <= start <= candles_15m[-1]["ts"] + 900):
            continue
        coverage["with_price_history"] += 1
        for name, direction in signals_before(candles_15m, start).items():
            if direction:
                matched[name].append((direction, actual))

    result = {
        "profile": PROFILE,
        "journal_direct_execution": journal_summary(),
        "replay": {
            "contract_horizon": "15m only",
            "coverage": coverage,
            "signals": {name: score(rows) for name, rows in matched.items()},
        },
        "data_limits": [
            "Gamma archive stores final resolution, not historical executable bid/ask or queue position.",
            "The replay is therefore directional only and cannot validate historical PnL, fees, or Kelly sizing.",
            "The local 15m price series ends before many April journal orders, so it is a partial replay.",
            f"The local archive contains {sum(1 for m in markets_5m if is_resolved(m))} resolved 5m contracts, but SMA5/RSI in commit 3487b3b explicitly requested 15m contracts.",
        ],
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
