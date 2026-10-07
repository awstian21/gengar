"""BTC futures open-interest data for AutoBTC research and paper collection.

The module deliberately classifies market structure only.  It does not authorize
orders or provide a trading probability.  A live filter must first pass the
actual Polymarket resolved-market validator.
"""
from __future__ import annotations

from dataclasses import dataclass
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
