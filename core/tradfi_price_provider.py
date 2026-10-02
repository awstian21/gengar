"""Free TradingView scanner adapter for TradFi paper signals."""

from dataclasses import dataclass
from typing import Optional

import aiohttp


@dataclass(frozen=True)
class TradFiQuote:
    symbol: str
    price: float
    previous_close: float
    return_pct: float
    update_mode: str


def parse_scanner_quote(payload: dict, expected_symbol: str) -> Optional[TradFiQuote]:
    for row in payload.get("data", []):
        if row.get("s") != expected_symbol:
            continue
        try:
            price = float(row["d"][0])
            return_pct = float(row["d"][1]) / 100.0
            update_mode = str(row["d"][2] or "unknown")
            previous_close = price / (1.0 + return_pct)
        except (IndexError, TypeError, ValueError, ZeroDivisionError):
            return None
        if price <= 0 or previous_close <= 0:
            return None
        return TradFiQuote(
            symbol=expected_symbol,
            price=price,
            previous_close=previous_close,
            return_pct=return_pct,
            update_mode=update_mode,
        )
    return None


async def fetch_scanner_quote(
    session: aiohttp.ClientSession,
    scanner: str,
    symbol: str,
    timeout_seconds: float = 8.0,
) -> Optional[TradFiQuote]:
    body = {
        "symbols": {"tickers": [symbol], "query": {"types": []}},
        "columns": ["close", "change", "update_mode"],
    }
    try:
        async with session.post(
            f"https://scanner.tradingview.com/{scanner}/scan",
            json=body,
            timeout=aiohttp.ClientTimeout(total=timeout_seconds),
        ) as response:
            if response.status != 200:
                return None
            return parse_scanner_quote(await response.json(), symbol)
    except (aiohttp.ClientError, TimeoutError):
        return None
