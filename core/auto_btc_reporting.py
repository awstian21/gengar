"""Persisted reporting helpers for the isolated AutoBTC live pilot."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone, tzinfo
from pathlib import Path


def settlement_pnl(
    *, stake: float, entry_price: float, recorded_size: float, won: bool, fee_rate: float
) -> float:
    """Return net settlement PnL, deriving shares for SDK market orders."""
    fee = stake * fee_rate * (1.0 - entry_price)
    if not won:
        return round(-stake - fee, 4)
    shares = recorded_size if recorded_size > 0 else stake / entry_price
    return round(shares * (1.0 - entry_price) - fee, 4)


def reported_pnl(row: dict) -> float:
    """Repair old quote-captured paper arithmetic without changing its source journal."""
    pnl = float(row.get("pnl", 0) or 0)
    outcome = row.get("outcome")
    stake = float(row.get("stake", 0) or 0)
    entry_price = float(row.get("entry_price", 0) or 0)
    if outcome not in {"WIN", "LOSS"} or stake <= 0 or not 0 < entry_price < 1:
        return pnl
    fee_rate = float(row.get("fee_rate") or 0.072)
    if row.get("quote_best_ask") is not None and not row.get("resolution_source") and not row.get("order_id"):
        # Before the accounting repair, paper losses omitted the match fee;
        # recompute both outcomes consistently from their captured entry cap.
        return settlement_pnl(
            stake=stake, entry_price=entry_price, recorded_size=0.0,
            won=outcome == "WIN", fee_rate=fee_rate,
        )
    if outcome == "WIN" and pnl <= 0:
        # Older SDK rows had zero recorded shares and reported only the fee.
        return settlement_pnl(
            stake=stake, entry_price=entry_price, recorded_size=0.0,
            won=True, fee_rate=fee_rate,
        )
    return pnl


def load_resolved_trade_feed(journal_path: Path, limit: int = 50) -> list[dict]:
    """Read completed AutoBTC trades from a JSONL journal, newest first."""
    if not journal_path.exists():
        return []

    resolved: list[dict] = []
    for raw in journal_path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if row.get("outcome") not in {"WIN", "LOSS"}:
            continue
        timestamp = int(row.get("ts", 0) or 0)
        pnl = reported_pnl(row)
        resolved.append({
            "asset": row.get("title", "BTC"),
            "direction": row.get("direction", "?"),
            "pnl": round(pnl, 4),
            "strategy": "AUTO_BTC",
            "entry_price": float(row.get("entry_price", 0) or 0),
            "exit_price": 1.0 if row.get("outcome") == "WIN" else 0.0,
            "time": datetime.fromtimestamp(timestamp, timezone.utc).strftime("%H:%M:%S"),
        })
    return list(reversed(resolved[-limit:]))


def summarize_resolved_trades_for_day(
    journal_path: Path, target_day: date, local_tz: tzinfo
) -> dict[str, float | int]:
    """Return realized pilot PnL and outcomes for one local calendar day."""
    summary: dict[str, float | int] = {"pnl": 0.0, "wins": 0, "losses": 0}
    if not journal_path.exists():
        return summary

    for raw in journal_path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(raw)
        except (TypeError, ValueError):
            continue
        outcome = row.get("outcome")
        timestamp = int(row.get("ts", 0) or 0)
        if outcome not in {"WIN", "LOSS"} or not timestamp:
            continue
        if datetime.fromtimestamp(timestamp, local_tz).date() != target_day:
            continue

        pnl = reported_pnl(row)
        summary["pnl"] = round(float(summary["pnl"]) + pnl, 4)
        if outcome == "WIN":
            summary["wins"] = int(summary["wins"]) + 1
        else:
            summary["losses"] = int(summary["losses"]) + 1
    return summary
