"""Observable positioning and options max-pain snapshots for paper research.

Neither snapshot estimates exact futures liquidation prices or a win rate.
"""
from __future__ import annotations

import math
from typing import Any


PERIOD_MS = 900_000
MAX_AGE_MS = 1_800_000


def _closed_row(rows: Any, cutoff_ms: int, *, timestamp_is_start: bool = False) -> dict | None:
    """Select the last completed, recent 15-minute derivatives period."""
    if not isinstance(rows, list):
        return None
    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            end_ms = int(row["timestamp"]) + (PERIOD_MS if timestamp_is_start else 0)
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if cutoff_ms - MAX_AGE_MS <= end_ms <= cutoff_ms:
            candidates.append((end_ms, row))
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def _fraction(row: dict | None, key: str) -> float | None:
    try:
        value = float(row[key])
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    return value if math.isfinite(value) and 0 <= value <= 1 else None


def build_positioning_context(
    datasets: dict[str, Any], *, symbol: str, cutoff_ms: int, observed_at_ms: int,
) -> dict[str, Any]:
    """Preserve position share, account share and taker flow as distinct data."""
    top_positions = _closed_row(datasets.get("top_positions"), cutoff_ms)
    top_accounts = _closed_row(datasets.get("top_accounts"), cutoff_ms)
    global_accounts = _closed_row(datasets.get("global_accounts"), cutoff_ms)
    taker = _closed_row(datasets.get("taker"), cutoff_ms, timestamp_is_start=True)
    adl = datasets.get("adl_risk")
    if not isinstance(adl, dict):
        adl = {}
    try:
        adl_update_ms = int(adl["updateTime"])
    except (KeyError, ValueError, TypeError, OverflowError):
        adl_update_ms = None
    adl_label = adl.get("adlRisk") if adl_update_ms is not None and 0 <= observed_at_ms - adl_update_ms <= 3_600_000 else None
    if isinstance(adl_label, str):
        adl_label = adl_label.lower()
    if adl_label not in ("low", "medium", "high"):
        adl_label = None
    top_long = _fraction(top_positions, "longAccount")
    top_short = _fraction(top_positions, "shortAccount")
    top_account_long = _fraction(top_accounts, "longAccount")
    global_long = _fraction(global_accounts, "longAccount")
    try:
        taker_ratio = float(taker["buySellRatio"]) if taker else None
    except (KeyError, ValueError, TypeError, OverflowError):
        taker_ratio = None
    if taker_ratio is not None and (not math.isfinite(taker_ratio) or taker_ratio <= 0):
        taker_ratio = None
    if top_long is not None and top_short is not None and top_long + top_short > 0:
        long_position_share = top_long / (top_long + top_short)
    else:
        long_position_share = None
    prior_shares: list[float] = []
    one_hour_prior_share = None
    top_period_end = int(top_positions["timestamp"]) if top_positions else None
    if top_period_end is not None and isinstance(datasets.get("top_positions"), list):
        for row in datasets["top_positions"]:
            if not isinstance(row, dict):
                continue
            try:
                row_end = int(row["timestamp"])
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
            long, short = _fraction(row, "longAccount"), _fraction(row, "shortAccount")
            if long is None or short is None or long + short <= 0:
                continue
            share = long / (long + short)
            if top_period_end - 32 * PERIOD_MS <= row_end < top_period_end:
                prior_shares.append(share)
            if row_end == top_period_end - 4 * PERIOD_MS:
                one_hour_prior_share = share
    relative_percentile = (
        sum(share <= long_position_share for share in prior_shares) / len(prior_shares)
        if long_position_share is not None and len(prior_shares) >= 24 else None
    )
    if long_position_share is None:
        crowded_side = "UNAVAILABLE"
    elif long_position_share >= 0.60:
        crowded_side = "LONGS"
    elif long_position_share <= 0.40:
        crowded_side = "SHORTS"
    else:
        crowded_side = "BALANCED"
    return {
        "source": "binance_usdm_futures_15m", "symbol": symbol,
        "observed_at_ms": observed_at_ms, "closed_period_end_ms": cutoff_ms,
        "feed_period_end_ms": {
            "top_positions": int(top_positions["timestamp"]) if top_positions else None,
            "top_accounts": int(top_accounts["timestamp"]) if top_accounts else None,
            "global_accounts": int(global_accounts["timestamp"]) if global_accounts else None,
            "taker": int(taker["timestamp"]) + PERIOD_MS if taker else None,
        },
        "adl_updated_at_ms": adl_update_ms if adl_label else None,
        "top_position_long_share": long_position_share,
        "top_position_long_share_8h_percentile": relative_percentile,
        "top_position_long_share_change_1h": (
            long_position_share - one_hour_prior_share
            if long_position_share is not None and one_hour_prior_share is not None else None
        ),
        "top_position_8h_prior_periods": len(prior_shares),
        "top_account_long_share": top_account_long,
        "global_account_long_share": global_long,
        "taker_buy_sell_ratio": taker_ratio,
        "adl_risk": adl_label,
        "crowded_side": crowded_side,
        "crowding_threshold_exploratory": 0.60,
        "hypothesized_pain_side": (
            "LONGS_ON_DOWNSIDE" if crowded_side == "LONGS" else
            "SHORTS_ON_UPSIDE" if crowded_side == "SHORTS" else None
        ),
        "liquidation_zone_prices": None,
        "confidence_adjustment": None,
    }


def calculate_options_max_pain(
    instruments: Any, summaries: Any, *, spot_usd: float,
    observed_at_ms: int, max_expiries: int = 2,
    source_fetched_at_ms: int | None = None,
) -> dict[str, Any]:
    """Minimize intrinsic payout separately for the nearest BTC expiries."""
    result: dict[str, Any] = {
        "source": "deribit_btc_options", "observed_at_ms": observed_at_ms,
        "source_fetched_at_ms": source_fetched_at_ms,
        "spot_usd": spot_usd, "expiries": [], "confidence_adjustment": None,
    }
    if not isinstance(instruments, list) or not isinstance(summaries, list):
        return result
    oi_by_name = {}
    for row in summaries:
        try:
            oi = float(row["open_interest"])
            name = str(row["instrument_name"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(oi) and oi > 0:
            oi_by_name[name] = oi
    by_expiry: dict[int, list[tuple[float, str, float]]] = {}
    for item in instruments:
        try:
            name = str(item["instrument_name"])
            expiry = int(item["expiration_timestamp"])
            strike = float(item["strike"])
            side = item["option_type"]
            oi = oi_by_name.get(name, 0.0)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if expiry > observed_at_ms and strike > 0 and math.isfinite(strike) and side in ("call", "put") and oi > 0:
            by_expiry.setdefault(expiry, []).append((strike, side, oi))
    for expiry in sorted(by_expiry):
        options = by_expiry[expiry]
        strikes = sorted({strike for strike, _, _ in options})
        if len(strikes) < 2 or not any(side == "call" for _, side, _ in options) or not any(side == "put" for _, side, _ in options):
            continue
        payouts = {
            settle: sum(
                oi * (max(settle - strike, 0) if side == "call" else max(strike - settle, 0))
                for strike, side, oi in options
            ) for settle in strikes
        }
        pain = min(strikes, key=lambda settle: (payouts[settle], settle))
        call_oi = sum(oi for _, side, oi in options if side == "call")
        put_oi = sum(oi for _, side, oi in options if side == "put")
        result["expiries"].append({
            "expiry_ms": expiry, "max_pain_usd": pain,
            "distance_from_spot_pct": pain / spot_usd - 1 if spot_usd > 0 else None,
            "call_oi_btc": call_oi, "put_oi_btc": put_oi,
            "strikes": len(strikes), "instruments": len(options),
            "intrinsic_payout_usd_at_max_pain": payouts[pain],
        })
        if len(result["expiries"]) >= max_expiries:
            break
    return result
