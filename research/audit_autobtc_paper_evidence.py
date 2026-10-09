"""Reconcile quote-captured BTC paper labels against closed Gamma markets.

Read-only: no wallet, orders, redemption, or private API calls. The output
distinguishes verified settlement from simulated execution quality.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from core.auto_btc_reporting import reported_pnl


ROOT = Path(__file__).resolve().parent.parent
JOURNAL = ROOT / "logs" / "auto_btc_journal.jsonl"
OUT = ROOT / "research" / "autobtc_paper_evidence_audit_2026-10-09.json"


def pair_quote_captured_btc(rows: list[dict]) -> list[tuple[dict, dict]]:
    opens: dict[tuple[str, str, str], list[dict]] = {}
    pairs = []
    for row in sorted(rows, key=lambda entry: int(entry.get("ts") or 0)):
        if row.get("quote_best_ask") is None or not str(row.get("signal", "")).endswith("_BTC"):
            continue
        key = (str(row.get("title")), str(row.get("signal")), str(row.get("direction")))
        if row.get("outcome") is None:
            opens.setdefault(key, []).append(row)
        elif row.get("outcome") in {"WIN", "LOSS"} and opens.get(key):
            pairs.append((opens[key].pop(0), row))
    return pairs


def verify_pair(pair: tuple[dict, dict]) -> dict:
    opened, closed = pair
    slug = opened.get("market_slug") or f"btc-updown-15m-{int(opened['ts']) // 900 * 900}"
    result = {
        "slug": slug,
        "signal": opened["signal"],
        "entry_ts": opened["ts"],
        "settlement_ts": closed["ts"],
        "journal_outcome": closed["outcome"],
        "entry_price_cap": opened["entry_price"],
        "stake": opened["stake"],
        "recorded_pnl": closed["pnl"],
        "fee_corrected_paper_pnl": reported_pnl(closed),
        "book_depth_verified_at_entry": opened.get("paper_fill_basis") == "book_depth_at_limit",
        "real_fill_verified": False,
        "verification": "unavailable",
    }
    try:
        response = requests.get(f"https://gamma-api.polymarket.com/events/slug/{slug}", timeout=10)
        response.raise_for_status()
        markets = response.json().get("markets", [])
        market = next((item for item in markets if item.get("question") == opened.get("title")), None)
        if not market or market.get("closed") is not True:
            return result
        labels = json.loads(market["outcomes"]) if isinstance(market.get("outcomes"), str) else market.get("outcomes", [])
        prices = json.loads(market["outcomePrices"]) if isinstance(market.get("outcomePrices"), str) else market.get("outcomePrices", [])
        if len(labels) != 2 or len(prices) != 2:
            return result
        indexed = {str(label).upper(): float(price) for label, price in zip(labels, prices)}
        if sorted(indexed.values()) != [0.0, 1.0] or opened.get("direction") not in indexed:
            return result
        actual = "WIN" if indexed[opened["direction"]] == 1.0 else "LOSS"
        result["official_outcome"] = actual
        result["verification"] = "match" if actual == closed["outcome"] else "mismatch"
    except (requests.RequestException, ValueError, TypeError, KeyError):
        pass
    return result


def main() -> None:
    rows = [json.loads(line) for line in JOURNAL.read_text(encoding="utf-8").splitlines() if line.strip()]
    pairs = pair_quote_captured_btc(rows)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(verify_pair, pairs))
    summary = {
        "paired_quote_captured_btc": len(results),
        "official_matches": sum(item["verification"] == "match" for item in results),
        "official_mismatches": sum(item["verification"] == "mismatch" for item in results),
        "official_unavailable": sum(item["verification"] == "unavailable" for item in results),
        "paper_depth_verified": sum(item["book_depth_verified_at_entry"] for item in results),
        "real_fills_verified": 0,
        "recorded_pnl": round(sum(item["recorded_pnl"] for item in results), 4),
        "fee_corrected_paper_pnl": round(sum(item["fee_corrected_paper_pnl"] for item in results), 4),
    }
    OUT.write_text(json.dumps({"summary": summary, "trades": results}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
