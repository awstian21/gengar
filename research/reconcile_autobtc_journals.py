"""Read-only reconciliation of AutoBTC openings and resolutions by Lima entry day.

The two journals have different execution modes. A Telegram opening and closing
alert can describe one position, so the unit counted here is the opening row.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict, deque
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core.auto_btc_reporting import reported_pnl


LIMA = ZoneInfo("America/Lima")


def _identity(row: dict) -> tuple[str, ...]:
    token = row.get("token_id")
    if token:
        return ("token", str(token))
    return (
        "legacy", str(row.get("title")), str(row.get("signal")),
        str(row.get("direction")),
    )


def reconcile_journal(path: Path, entry_day: date, mode: str) -> tuple[list[dict], list[dict]]:
    """Pair rows without modifying the source; report every unmatched close."""
    if not path.exists():
        return [], []
    rows = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        try:
            row = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(row, dict) and row.get("ts"):
            rows.append((int(row["ts"]), line_number, row))
    rows.sort(key=lambda item: (item[0], item[1]))

    waiting: dict[tuple[str, ...], deque[dict]] = defaultdict(deque)
    openings: list[dict] = []
    orphan_closes: list[dict] = []
    for _, line_number, row in rows:
        outcome = row.get("outcome")
        identity = _identity(row)
        if outcome is None:
            item = {"open": row, "close": None, "mode": mode, "open_line": line_number}
            waiting[identity].append(item)
            if datetime.fromtimestamp(int(row["ts"]), LIMA).date() == entry_day:
                openings.append(item)
        elif outcome in {"WIN", "LOSS"}:
            legacy_identity = (
                "legacy", str(row.get("title")), str(row.get("signal")),
                str(row.get("direction")),
            )
            match_key = identity if waiting[identity] else legacy_identity
            if waiting[match_key]:
                waiting[match_key].popleft()["close"] = row
            elif datetime.fromtimestamp(int(row["ts"]), LIMA).date() == entry_day:
                orphan_closes.append({"close": row, "mode": mode, "close_line": line_number})
    return openings, orphan_closes


def summarize_openings(openings: list[dict]) -> dict[str, float | int]:
    closes = [item["close"] for item in openings if item["close"]]
    return {
        "openings": len(openings),
        "closed": len(closes),
        "unmatched": len(openings) - len(closes),
        "wins": sum(row["outcome"] == "WIN" for row in closes),
        "losses": sum(row["outcome"] == "LOSS" for row in closes),
        "pnl": round(sum(reported_pnl(row) for row in closes), 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat, help="Entry date in America/Lima, YYYY-MM-DD")
    parser.add_argument("--logs", type=Path, default=Path("logs"))
    args = parser.parse_args()
    for filename, mode in (
        ("auto_btc_journal_live_pilot.jsonl", "LIVE_PILOT"),
        ("auto_btc_journal.jsonl", "PAPER_OR_LEGACY"),
    ):
        openings, orphan_closes = reconcile_journal(args.logs / filename, args.day, mode)
        print(f"{filename}: {summarize_openings(openings)}; orphan closes on day={len(orphan_closes)}")
        for item in openings:
            opening, closing = item["open"], item["close"]
            clock = datetime.fromtimestamp(int(opening["ts"]), LIMA).strftime("%H:%M")
            result = closing["outcome"] if closing else "NO_CLOSE_ROW"
            pnl = f"{reported_pnl(closing):+.4f}" if closing else "?"
            print(
                f"  {clock} {opening.get('signal')} {opening.get('direction')} "
                f"stake={opening.get('stake')} {result} pnl={pnl} "
                f"line={item['open_line']}"
            )


if __name__ == "__main__":
    main()
