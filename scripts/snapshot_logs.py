"""
snapshot_logs.py — Bundle a tail of engine.log into the dashboard static assets
so the Vercel deploy has meaningful logs to display even without local file
access. Run periodically (cron, GitHub Actions) or before deploy.

Default: keep the last 2000 matching lines (meaningful decision events).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_SRC = ROOT / "logs" / "engine.log"
LOG_DST = ROOT / "dashboard" / "frontend" / "public" / "data" / "engine.log"

# Mirror the filters in app/api/engine-logs/route.ts
SKIP_PATTERNS = [
    re.compile(r"\[BLOCK\]"),
    re.compile(r"ARB_SCAN\] REST scan:"),
    re.compile(r"sigma_\w+=0\.00000"),
    re.compile(r"LAT_ARB\] sigma_"),
]
INCLUDE_PATTERNS = [
    re.compile(r"\[AUTO_BTC\]"),
    re.compile(r"\[WEEKLY_CRYPTO\]"),
    re.compile(r"\[ELITE_COPY\]"),
    re.compile(r"\[COPY\]"),
    re.compile(r"\[HAUNTER\]"),
    re.compile(r"\[KELLY\]"),
    re.compile(r"\[CAPITAL\]"),
    re.compile(r"\[TRADE\]"),
    re.compile(r"\[ARB_SCAN\](?!.*REST scan)"),
    re.compile(r"\[LAT_ARB\](?!.*sigma_)"),
    re.compile(r"WIN|LOSS|SKIP|REJECT|FILL|ENTRY|EXIT|ORDER|BUY|SELL"),
    re.compile(r"TRADE_OPEN|TRADE_CLOSE"),
    re.compile(r"edge=|gap=|Evaluando|indicators"),
    re.compile(r"skip:", re.IGNORECASE),
]
KEEP_LAST = 2000


def main() -> int:
    if not LOG_SRC.exists():
        print(f"[snapshot] source missing: {LOG_SRC}", file=sys.stderr)
        return 1

    matched: list[str] = []
    with LOG_SRC.open(encoding="utf-8", errors="replace") as f:
        for raw in f:
            if any(p.search(raw) for p in SKIP_PATTERNS):
                continue
            if not any(p.search(raw) for p in INCLUDE_PATTERNS):
                continue
            matched.append(raw)
            if len(matched) > KEEP_LAST * 2:
                matched = matched[-KEEP_LAST:]

    matched = matched[-KEEP_LAST:]
    LOG_DST.parent.mkdir(parents=True, exist_ok=True)
    LOG_DST.write_text("".join(matched), encoding="utf-8")
    size_kb = LOG_DST.stat().st_size / 1024
    print(f"[snapshot] wrote {len(matched)} lines ({size_kb:.1f} KB) -> {LOG_DST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
