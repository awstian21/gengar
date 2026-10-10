"""Futures open-interest context for AutoBTC RSI research and paper collection.

The module deliberately classifies market structure only.  It does not authorize
orders or provide a trading probability.  A live filter must first pass the
actual Polymarket resolved-market validator.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


@dataclass(frozen=True)
class OIRegime:
    label: str
    oi_change_pct: float | None
    reason: str


def classify_oversold_oi(
    *,
    price_change_pct: float,
    oi_change_pct: float | None,
    threshold_pct: float = 0.001,
) -> OIRegime:
    """Classify an already-oversold BTC move using futures OI.

    OI itself has no direction.  For a falling price:
    - falling OI may describe long liquidation / position closure (``flush``);
    - rising OI may describe new shorts entering (``short_build``).

    The labels are research features, never a live trading decision.  ``None``
    preserves a fail-closed data state rather than inventing a signal.
    """
    if oi_change_pct is None:
        return OIRegime("unavailable", None, "OI history unavailable")
    if price_change_pct >= 0:
        return OIRegime("not_price_down", oi_change_pct, "not a falling-price setup")
    if oi_change_pct <= -threshold_pct:
        return OIRegime("flush_candidate", oi_change_pct, "price down and OI down")
    if oi_change_pct >= threshold_pct:
        return OIRegime("short_build", oi_change_pct, "price down and OI up")
    return OIRegime("neutral", oi_change_pct, "OI change inside neutral band")


def oi_change_pct(rows: list[dict[str, Any]]) -> float | None:
    """Return change in USD OI value between the final two valid rows."""
    valid: list[float] = []
    for row in rows:
        try:
            value = float(row["sumOpenInterestValue"])
        except (KeyError, TypeError, ValueError):
            continue
        if value > 0:
            valid.append(value)
    if len(valid) < 2:
        return None
    return (valid[-1] - valid[-2]) / valid[-2]


def classify_rsi_oi(
    rows: list[dict[str, Any]], *, direction: str,
    price_change_pct: float, closed_candle_end_ms: int,
    observed_at_ms: int, threshold_pct: float = 0.001,
) -> dict[str, Any]:
    """Describe futures positioning beside an RSI reversal candidate.

    Binance timestamps are period ends. Use only consecutive 15m OI periods
    ending no later than the already-closed spot candle, and reject old data.
    The shadow decision is for paper comparison; it never authorizes an order.
    """
    result: dict[str, Any] = {
        "label": "unavailable", "shadow_decision": "UNSCORED",
        "oi_change_pct": None, "oi_value_change_pct": None,
        "oi_period_end_ms": None, "price_change_pct": price_change_pct,
        "oi_quantity_previous": None, "oi_quantity_latest": None,
        "threshold_pct": threshold_pct, "observed_at_ms": observed_at_ms,
    }
    if direction not in {"UP", "DOWN"} or not math.isfinite(price_change_pct):
        return result
    valid: dict[int, tuple[float, float | None]] = {}
    for row in rows:
        try:
            ts = int(row["timestamp"])
            quantity = float(row["sumOpenInterest"])
            value = float(row.get("sumOpenInterestValue") or 0)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            ts <= closed_candle_end_ms and ts <= observed_at_ms
            and quantity > 0 and math.isfinite(quantity)
        ):
            valid[ts] = (quantity, value if value > 0 and math.isfinite(value) else None)
    if len(valid) < 2:
        return result
    latest_ts = max(valid)
    previous_ts = latest_ts - 900_000
    if (
        previous_ts not in valid
        or closed_candle_end_ms - latest_ts > 1_800_000
        or observed_at_ms - latest_ts > 1_800_000
    ):
        return result
    previous_qty, previous_value = valid[previous_ts]
    latest_qty, latest_value = valid[latest_ts]
    change = (latest_qty - previous_qty) / previous_qty
    result["oi_change_pct"] = change
    result["oi_period_end_ms"] = latest_ts
    result["oi_quantity_previous"] = previous_qty
    result["oi_quantity_latest"] = latest_qty
    if previous_value and latest_value:
        result["oi_value_change_pct"] = (latest_value - previous_value) / previous_value

    if direction == "UP" and price_change_pct < 0:
        if change <= -threshold_pct:
            result.update(label="flush_candidate", shadow_decision="ALLOW")
        elif change >= threshold_pct:
            result.update(label="short_build", shadow_decision="SKIP")
        else:
            result.update(label="neutral", shadow_decision="UNSCORED")
    elif direction == "DOWN" and price_change_pct > 0:
        if change <= -threshold_pct:
            result.update(label="short_cover_candidate", shadow_decision="ALLOW")
        elif change >= threshold_pct:
            result.update(label="long_build", shadow_decision="SKIP")
        else:
            result.update(label="neutral", shadow_decision="UNSCORED")
    else:
        result.update(label="price_direction_mismatch", shadow_decision="UNSCORED")
    return result
