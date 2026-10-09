"""Audit the legacy BB+StochRSI forecast mistakenly applied to RSI paper trades."""

from __future__ import annotations

import json
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
JOURNAL = ROOT / "logs" / "auto_btc_journal.jsonl"
OUT = ROOT / "research" / "autobtc_paper_calibration_2026-10-09.json"
# Historical-code diagnostic only. RSI has no validated signal-specific forecast.
FIXED_PROB = {"RSI_15M_BTC": 0.712}


def wilson_interval(wins: int, n: int) -> tuple[float, float]:
    if not n:
        return (0.0, 1.0)
    z = 1.96
    p = wins / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    radius = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return (center - radius, center + radius)


def main() -> None:
    rows = [json.loads(line) for line in JOURNAL.read_text(encoding="utf-8").splitlines() if line.strip()]
    resolved = [
        row for row in rows
        if row.get("quote_best_ask") is not None and row.get("outcome") in {"WIN", "LOSS"}
        and row.get("signal") in FIXED_PROB
    ]
    trades = []
    for row in resolved:
        price = float(row["entry_price"])
        stake = float(row["stake"])
        fee_rate = float(row.get("fee_rate") or 0.072)
        q = FIXED_PROB[row["signal"]]
        won = row["outcome"] == "WIN"
        fee = stake * fee_rate * (1 - price)
        pnl = stake / price - stake - fee if won else -stake - fee
        forecast_ev = stake * (q / price - 1 - fee_rate * (1 - price))
        trades.append({
            "ts": row["ts"], "signal": row["signal"], "price": price,
            "stake": stake, "won": won, "fee_rate": fee_rate,
            "misapplied_legacy_forecast": q, "forecast_ev": round(forecast_ev, 4),
            "fee_corrected_pnl": round(pnl, 4), "regime": row.get("regime", "unknown"),
        })
    by_signal = {}
    for signal in sorted({trade["signal"] for trade in trades}):
        sample = [trade for trade in trades if trade["signal"] == signal]
        wins, n = sum(trade["won"] for trade in sample), len(sample)
        lower, upper = wilson_interval(wins, n)
        by_signal[signal] = {
            "n": n, "wins": wins, "observed_win_rate": round(wins / n, 4),
            "wilson_95": [round(lower, 4), round(upper, 4)],
            "misapplied_legacy_forecast": FIXED_PROB[signal],
            "forecast_ev_usdc": round(sum(trade["forecast_ev"] for trade in sample), 4),
            "fee_corrected_pnl_usdc": round(sum(trade["fee_corrected_pnl"] for trade in sample), 4),
            "forecast_brier": round(sum((trade["misapplied_legacy_forecast"] - trade["won"]) ** 2 for trade in sample) / n, 4),
            "entry_price_brier": round(sum((trade["price"] - trade["won"]) ** 2 for trade in sample) / n, 4),
        }
    result = {"source": str(JOURNAL.relative_to(ROOT)), "by_signal": by_signal, "trades": trades}
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"by_signal": by_signal}, indent=2))


if __name__ == "__main__":
    main()
