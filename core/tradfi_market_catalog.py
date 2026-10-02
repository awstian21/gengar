"""Discovery and validation for daily TradFi Up/Down Polymarket contracts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import aiohttp

GAMMA_API = "https://gamma-api.polymarket.com"
ET = ZoneInfo("America/New_York")

_MONTHS = (
    "", "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
)


@dataclass(frozen=True)
class TradFiAssetSpec:
    symbol: str
    aliases: tuple[str, ...]
    slug_prefixes: tuple[str, ...]


@dataclass(frozen=True)
class DailyContract:
    symbol: str
    title: str
    slug: str
    token_up: str
    token_down: str
    tick_size: str
    liquidity: float
    end_date: str


def in_et_window(now_utc: datetime, start_hour: int, end_hour: int) -> bool:
    now_et = now_utc.astimezone(ET)
    return now_et.weekday() < 5 and start_hour <= now_et.hour < end_hour


def seconds_until_et_window(now_utc: datetime, start_hour: int) -> int:
    now_et = now_utc.astimezone(ET)
    candidate = now_et.replace(hour=start_hour, minute=0, second=0, microsecond=0)
    if now_et >= candidate:
        candidate += timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return max(60, int((candidate - now_et).total_seconds()))


def slug_candidates(spec: TradFiAssetSpec, trading_date: date) -> list[str]:
    suffix = (
        f"{_MONTHS[trading_date.month]}-{trading_date.day}-{trading_date.year}"
    )
    return [f"{prefix}-up-or-down-on-{suffix}" for prefix in spec.slug_prefixes]


def _as_list(value) -> list:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    return list(value) if isinstance(value, (list, tuple)) else []


def _market_end_date(market: dict) -> Optional[date]:
    raw = market.get("endDate") or market.get("endDateIso") or market.get("end_date_iso")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(ET).date()
    except (TypeError, ValueError):
        return None


def parse_daily_contract(
    event: dict,
    spec: TradFiAssetSpec,
    trading_date: date,
) -> Optional[DailyContract]:
    slug = str(event.get("slug") or "")
    for market in event.get("markets") or []:
        title = str(market.get("question") or market.get("title") or "")
        normalized = title.lower()
        if not any(alias in normalized for alias in spec.aliases):
            continue
        if "up or down" not in normalized:
            continue
        if not market.get("active", True) or market.get("closed", False):
            continue
        if market.get("acceptingOrders") is False:
            continue
        if _market_end_date(market) != trading_date:
            continue

        outcomes = [str(x).strip().lower() for x in _as_list(market.get("outcomes"))]
        tokens = [str(x) for x in _as_list(market.get("clobTokenIds"))]
        if len(outcomes) != 2 or len(tokens) != 2:
            continue
        try:
            up_index = outcomes.index("up")
            down_index = outcomes.index("down")
        except ValueError:
            continue

        tick = str(market.get("orderPriceMinTickSize") or "0.01")
        try:
            liquidity = float(market.get("liquidity") or event.get("liquidity") or 0)
        except (TypeError, ValueError):
            liquidity = 0.0
        return DailyContract(
            symbol=spec.symbol,
            title=title,
            slug=slug or str(market.get("slug") or ""),
            token_up=tokens[up_index],
            token_down=tokens[down_index],
            tick_size=tick,
            liquidity=liquidity,
            end_date=str(market.get("endDate") or ""),
        )
    return None


async def discover_daily_contract(
    session: aiohttp.ClientSession,
    spec: TradFiAssetSpec,
    trading_date: date,
) -> Optional[DailyContract]:
    timeout = aiohttp.ClientTimeout(total=10)
    for slug in slug_candidates(spec, trading_date):
        async with session.get(f"{GAMMA_API}/events/slug/{slug}", timeout=timeout) as response:
            if response.status == 404:
                continue
            if response.status != 200:
                continue
            contract = parse_daily_contract(await response.json(), spec, trading_date)
            if contract:
                return contract

    query = " ".join(spec.aliases[:2])
    params = {
        "q": query,
        "events_status": "active",
        "limit_per_type": 20,
        "keep_closed_markets": 0,
        "search_profiles": "false",
    }
    async with session.get(f"{GAMMA_API}/public-search", params=params, timeout=timeout) as response:
        if response.status != 200:
            return None
        payload = await response.json()
    for event in payload.get("events") or []:
        contract = parse_daily_contract(event, spec, trading_date)
        if contract:
            return contract
    return None
