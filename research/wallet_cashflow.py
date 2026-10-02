"""Read-only wallet cashflow accounting for research and paper candidacy."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
import re
from typing import Callable
from urllib.parse import urlencode
from typing import Any


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def validate_wallet(wallet: str) -> str | None:
    """Return a normalized EVM wallet address or reject malformed input."""
    normalized = wallet.strip().lower()
    return normalized if re.fullmatch(r"0x[a-f0-9]{40}", normalized) else None


def load_wallet_snapshot(
    wallet: str, fetch_json: Callable[[str], object]
) -> dict[str, list[dict[str, Any]]]:
    """Load public activity and positions through an injected read-only fetcher."""
    normalized = validate_wallet(wallet)
    if normalized is None:
        raise ValueError("wallet must be a 0x-prefixed 40-hex EVM address")
    base = "https://data-api.polymarket.com"
    activity = fetch_json(f"{base}/activity?{urlencode({'user': normalized, 'limit': 500})}")
    positions = fetch_json(f"{base}/positions?{urlencode({'user': normalized, 'limit': 500})}")
    return {
        "activity": activity if isinstance(activity, list) else [],
        "positions": positions if isinstance(positions, list) else [],
    }


def summarize_wallet(
    activity: Iterable[dict[str, Any]], positions: Iterable[dict[str, Any]]
) -> dict[str, float | int | bool]:
    """Summarize trade cashflows plus the current position snapshot.

    This deliberately avoids the Data API closed-positions endpoint. A wallet
    remains incomplete while it holds a non-redeemable position, preventing an
    unresolved winner from being presented as realized alpha.
    """
    buy_notional = 0.0
    sell_notional = 0.0
    redeem_notional = 0.0

    for row in activity:
        activity_type = str(row.get("type", "TRADE")).upper()
        if activity_type == "REDEEM":
            redeem_notional += _number(row.get("usdcSize") or row.get("size"))
            continue
        if activity_type != "TRADE":
            continue
        notional = _number(row.get("size")) * _number(row.get("price"))
        side = str(row.get("side", "")).upper()
        if side == "BUY":
            buy_notional += notional
        elif side == "SELL":
            sell_notional += notional

    current_value = 0.0
    open_positions = 0
    redeemable_positions = 0
    for position in positions:
        size = _number(position.get("size"))
        redeemable = bool(position.get("redeemable", False))
        current_value += _number(position.get("currentValue"))
        if size > 0.01:
            if redeemable:
                redeemable_positions += 1
            else:
                open_positions += 1

    buy_notional = round(buy_notional, 6)
    sell_notional = round(sell_notional, 6)
    redeem_notional = round(redeem_notional, 6)
    current_value = round(current_value, 6)
    return {
        "buy_notional": buy_notional,
        "sell_notional": sell_notional,
        "redeem_notional": redeem_notional,
        "current_value": current_value,
        "net_pnl": round(
            sell_notional + redeem_notional + current_value - buy_notional, 6
        ),
        "open_positions": open_positions,
        "redeemable_positions": redeemable_positions,
        "cashflow_complete": open_positions == 0,
    }


def candidate_verdict(
    summary: dict[str, float | int | bool],
    trade_count: int,
    activity_complete: bool = True,
) -> str:
    """Gate wallet research candidates before any shadow-copy consideration."""
    if (
        not activity_complete
        or not summary.get("cashflow_complete")
        or trade_count < 100
    ):
        return "needs_more_data"
    return "candidate" if float(summary.get("net_pnl", 0.0)) > 0 else "falsified"


def render_markdown(
    wallet: str, summary: dict[str, float | int | bool], trade_count: int
) -> str:
    """Render a RAG-compatible, explicitly paper-only wallet audit note."""
    verdict = candidate_verdict(summary, trade_count)
    created_at = datetime.now(timezone.utc).isoformat()
    return f"""---
id: wallet-cashflow-{wallet.lower()}-{datetime.now(timezone.utc).date().isoformat()}
created_at: {created_at}
source_type: wallet_audit
module: wallet_cashflow_auditor
market: polymarket
sample_n: {trade_count}
verdict: {verdict}
promotion_gate: paper_only
risks:
  - survivorship_bias
  - unresolved_positions
---

# Wallet Cashflow Audit

Wallet: `{wallet}`

| Metric | Value |
|---|---:|
| Buy notional | ${float(summary['buy_notional']):.2f} |
| Sell notional | ${float(summary['sell_notional']):.2f} |
| Redeem notional | ${float(summary.get('redeem_notional', 0.0)):.2f} |
| Current value | ${float(summary['current_value']):.2f} |
| Net cashflow PnL | ${float(summary['net_pnl']):.2f} |
| Open positions | {int(summary['open_positions'])} |
| Redeemable positions | {int(summary['redeemable_positions'])} |
| Cashflow complete | {bool(summary['cashflow_complete'])} |

This audit uses `activity` plus the current `positions` snapshot. It does not
use `closed-positions` as proof of profitability. A `{verdict}` result is not
permission to copy or trade; it is paper research only.
"""
