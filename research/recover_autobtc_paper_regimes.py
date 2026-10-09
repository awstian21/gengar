"""Recover missing 15m BTC regime labels for prior quote-captured paper trades.

Research only. Uses public Binance candles closed before each entry; does not
rewrite the operational journal or connect to a trading client.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.autobtc_regime import classify


JOURNAL = ROOT / "logs" / "auto_btc_journal.jsonl"
OUT = ROOT / "research" / "autobtc_paper_regime_recovery_2026-10-09.json"
STEP = 900


def load_pairs() -> list[tuple[dict, dict]]:
    rows = [json.loads(line) for line in JOURNAL.read_text(encoding="utf-8").splitlines() if line.strip()]
    entries = {
        row.get("title"): row for row in rows
        if row.get("quote_best_ask") is not None and row.get("outcome") is None
        and row.get("signal") == "RSI_15M_BTC"
    }
    return [
        (entries[row.get("title")], row) for row in rows
        if row.get("quote_best_ask") is not None and row.get("outcome") in {"WIN", "LOSS"}
        and row.get("signal") == "RSI_15M_BTC" and row.get("title") in entries
    ]


def fetch_candles(start_ts: int, end_ts: int) -> list[dict]:
    params = urlencode({
        "symbol": "BTCUSDT", "interval": "15m", "limit": 1000,
        "startTime": (start_ts - 100 * STEP) * 1000,
        "endTime": end_ts * 1000,
    })
    request = Request("https://api.binance.com/api/v3/klines?" + params, headers={"User-Agent": "gengar-research/1.0"})
    with urlopen(request, timeout=30) as response:
        raw = json.load(response)
    return [
        {"ts": int(row[0]) // 1000, "high": float(row[2]), "low": float(row[3]),
         "close": float(row[4]), "volume": float(row[5])}
        for row in raw
    ]


def label_before(entry_ts: int, candles: list[dict]) -> dict:
    current_start = entry_ts // STEP * STEP
    prior = [row for row in candles if row["ts"] < current_start]
    if len(prior) < 50:
        return {"label": "unknown", "reason": "fewer_than_50_closed_candles"}
    closes = [row["close"] for row in prior]
    volumes = [row["volume"] for row in prior]
    true_ranges = [
        max(prior[i]["high"] - prior[i]["low"],
            abs(prior[i]["high"] - prior[i - 1]["close"]),
            abs(prior[i]["low"] - prior[i - 1]["close"]))
        for i in range(1, len(prior))
    ]
    atr_pct = sum(true_ranges[-14:]) / 14 / closes[-1]
    avg_volume = sum(volumes[-21:-1]) / 20
    volume_ratio = volumes[-1] / avg_volume if avg_volume else 0
    differences = [closes[i] - closes[i - 1] for i in range(len(closes) - 14, len(closes))]
    gain = sum(max(value, 0) for value in differences) / 14
    loss = sum(max(-value, 0) for value in differences) / 14
    rsi = 100 if loss == 0 else 100 - 100 / (1 + gain / loss)
    result = classify(
        close=closes[-1], sma20=sum(closes[-20:]) / 20,
        sma50=sum(closes[-50:]) / 50, atr_pct=atr_pct,
        volume_ratio=volume_ratio, rsi14=rsi,
    )
    result["last_closed_ts"] = prior[-1]["ts"]
    return result


def main() -> None:
    pairs = load_pairs()
    if not pairs:
        raise RuntimeError("no paired quote-captured BTC paper trades")
    candles = fetch_candles(min(entry["ts"] for entry, _ in pairs), max(entry["ts"] for entry, _ in pairs))
    records = []
    for entry, settled in pairs:
        price = float(entry["entry_price"])
        stake = float(entry["stake"])
        fee_rate = float(entry.get("fee_rate") or 0.072)
        fee = stake * fee_rate * (1 - price)
        corrected_pnl = float(settled["pnl"]) - (fee if settled["outcome"] == "LOSS" else 0)
        records.append({
            "entry_ts": entry["ts"], "title": entry["title"], "price": price,
            "stake": stake, "outcome": settled["outcome"],
            "recorded_pnl": settled["pnl"], "fee_corrected_pnl": round(corrected_pnl, 4),
            "regime": label_before(int(entry["ts"]), candles),
        })
    summary: dict[str, dict] = {}
    for label in sorted({record["regime"]["label"] for record in records}):
        sample = [record for record in records if record["regime"]["label"] == label]
        summary[label] = {
            "n": len(sample), "wins": sum(record["outcome"] == "WIN" for record in sample),
            "fee_corrected_pnl": round(sum(record["fee_corrected_pnl"] for record in sample), 4),
        }
    result = {"source": "public Binance BTCUSDT 15m plus local paper journal", "trades": records, "by_regime": summary}
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"trades": len(records), "by_regime": summary}, indent=2))


if __name__ == "__main__":
    main()
