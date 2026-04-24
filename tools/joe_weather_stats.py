"""
JoeTheMeteorologist weather stats — extrae trades COPY_JOEMET del journal
y computa WR, PnL, ROI por ciudad / temperature bucket / día.

Uso:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\joe_weather_stats.py

Para filtro custom:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\joe_weather_stats.py --last 20
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\joe_weather_stats.py --city London
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

JOURNAL = Path("D:/claude/polybot/logs/journal.jsonl")

# City/location regex — extract from title
_CITY_RE = re.compile(r"temperature in (\w+(?:\s\w+)?)", re.I)
# Temperature threshold — extract degrees
_TEMP_RE = re.compile(r"be (\d+)\s*°?\s*[cf]", re.I)


def parse_title(title: str) -> dict:
    """Extract city + temperature from Joe-style titles."""
    out = {"city": None, "temp_c": None}
    m = _CITY_RE.search(title)
    if m:
        out["city"] = m.group(1).strip().title()
    m = _TEMP_RE.search(title)
    if m:
        try:
            out["temp_c"] = int(m.group(1))
        except ValueError:
            pass
    return out


def load_joe_trades() -> list[dict]:
    if not JOURNAL.exists():
        return []
    out = []
    with open(JOURNAL, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                t = json.loads(line)
            except Exception:
                continue
            if (t.get("strategy") or "").upper() == "COPY_JOEMET":
                out.append(t)
    return out


def format_stats(trades: list[dict]) -> None:
    if not trades:
        print("[JOE-STATS] 0 trades COPY_JOEMET en el journal todavía")
        return

    total = len(trades)
    resolved = [t for t in trades if t.get("won") is not None]
    open_t   = [t for t in trades if t.get("won") is None]

    print(f"=== JoeTheMeteorologist — WEATHER SUB-BOOK ===")
    print(f"Total trades:  {total}")
    print(f"Resolved:      {len(resolved)}")
    print(f"Open:          {len(open_t)}")

    if resolved:
        wins = sum(1 for t in resolved if t.get("won"))
        pnl  = sum(t.get("pnl", 0) or 0 for t in resolved)
        cost = sum(t.get("size_usdc", 0) or 0 for t in resolved)
        roi  = pnl / cost * 100 if cost else 0
        print(f"\nWR:  {wins}/{len(resolved)} ({wins/len(resolved)*100:.0f}%)")
        print(f"PnL: ${pnl:+.2f}")
        print(f"Cost: ${cost:.2f}")
        print(f"ROI: {roi:+.1f}%")

    # Breakdown by city
    by_city = defaultdict(lambda: {"n": 0, "wins": 0, "pnl": 0.0, "cost": 0.0})
    for t in resolved:
        info = parse_title(t.get("title", ""))
        city = info["city"] or "?"
        by_city[city]["n"] += 1
        by_city[city]["wins"] += int(bool(t.get("won")))
        by_city[city]["pnl"] += t.get("pnl", 0) or 0
        by_city[city]["cost"] += t.get("size_usdc", 0) or 0
    if by_city:
        print(f"\nPor ciudad:")
        for c, s in sorted(by_city.items(), key=lambda x: -x[1]["n"])[:10]:
            wr = s["wins"] / s["n"] * 100 if s["n"] else 0
            roi = s["pnl"] / s["cost"] * 100 if s["cost"] else 0
            print(f"  {c:18s} n={s['n']:3d}  WR={wr:3.0f}%  PnL=${s['pnl']:+6.2f}  ROI={roi:+5.0f}%")

    # Last 10 trades
    print(f"\nÚltimos trades:")
    for t in trades[-10:]:
        ts = t.get("ts", 0)
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%m-%d %H:%M")
        ep = t.get("entry_price", 0) or 0
        sz = t.get("size_usdc", 0) or 0
        won = t.get("won")
        icon = "?" if won is None else ("W" if won else "L")
        pnl = t.get("pnl", 0) or 0
        title = (t.get("title") or "")[:50]
        print(f"  {dt}  [{icon}]  @{ep:.3f} ${sz:.2f} pnl=${pnl:+.2f}  {title}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--last", type=int, default=None, help="Only last N trades")
    p.add_argument("--city", type=str, default=None, help="Filter by city")
    args = p.parse_args()

    trades = load_joe_trades()
    if args.city:
        city_l = args.city.lower()
        trades = [t for t in trades
                  if parse_title(t.get("title", "")).get("city", "").lower() == city_l]
    if args.last:
        trades = trades[-args.last:]

    format_stats(trades)
    return 0


if __name__ == "__main__":
    sys.exit(main())
