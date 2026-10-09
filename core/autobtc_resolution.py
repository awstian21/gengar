"""Read a final binary outcome from Gamma market metadata, never from a book quote."""

from __future__ import annotations

import json


def _array(value: object) -> list:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    return value if isinstance(value, list) else []


def market_asset_ids(market: dict) -> list[str]:
    """Select the trading identifiers for the market's declared protocol version."""
    version = market.get("version")
    key = "positionIds" if version == "v2" else "clobTokenIds" if version == "v1" else None
    if key is None:
        return []
    ids = _array(market.get(key))
    return [str(asset_id) for asset_id in ids] if len(ids) == 2 and all(ids) else []


def resolved_token_won(market: dict, token_id: str) -> bool | None:
    """Return the final result only when the queried token belongs to a closed market."""
    if market.get("closed") is not True:
        return None
    tokens = market_asset_ids(market)
    prices = _array(market.get("outcomePrices") or market.get("outcome_prices"))
    if len(tokens) != 2 or len(prices) != 2:
        return None
    tokens = [str(token) for token in tokens]
    if token_id not in tokens or tokens[0] == tokens[1]:
        return None
    try:
        values = [float(price) for price in prices]
    except (TypeError, ValueError):
        return None
    if sorted(values) != [0.0, 1.0]:
        return None
    return values[tokens.index(token_id)] == 1.0


def legacy_market_slug(position: dict) -> str | None:
    """Recover an intraday slug for old paper positions that predate slug capture."""
    signal = str(position.get("signal_name") or "")
    asset = signal.rsplit("_", 1)[-1].lower()
    if asset not in {"btc", "eth", "sol", "xrp"}:
        return None
    window = 300 if "_5M_" in signal else 900 if "_15M_" in signal or "DUAL_TF_" in signal else None
    try:
        entry_ts = int(float(position["ts"]))
    except (KeyError, TypeError, ValueError):
        return None
    if not window or entry_ts <= 0:
        return None
    return f"{asset}-updown-{window // 60}m-{entry_ts // window * window}"
