"""
Pyth Hermes REST Client — price oracle para Motor D (Oracle Sniper).

Endpoint: https://hermes.pyth.network/v2/updates/price/latest?ids[]=<feedid>
Usa polling REST (más simple que SSE streaming para nuestros checks puntuales).
Publish frequency: ~400ms, cache local 2s.

Assets soportados (mismos que Polymarket Up/Down crypto):
    BTC, ETH, SOL, XRP, BNB, DOGE

Uso:
    client = PythClient()
    await client.start(session)
    price = await client.get_price("BTC")       # float | None
    prices = await client.get_prices(["BTC","ETH"])  # dict[str, float]
"""

import asyncio
import logging
import time
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)

HERMES_BASE = "https://hermes.pyth.network"

# Feed IDs verificados via API 2026-04-17
PYTH_FEEDS: dict[str, str] = {
    "BTC":  "e62df6c8b4a85fe1a67db44dc12de5db330f7ac66b72dc658afedf0f4a415b43",
    "ETH":  "ff61491a931112ddf1bd8147cd1b641375f79f5825126d665480874634fd0ace",
    "SOL":  "ef0d8b6fda2ceba41da15d4095d1da392a0d2f8ed0c6c7bc0f4cfac8c280b56d",
    "XRP":  "ec5d399846a9209f3fe5881d70aae9268c94339ff9817e8d18ff19fa05eea1c8",
    "BNB":  "2f95862b045670cd22bee3114c39763a4a08beeb663b145d283c31d7d1101c4f",
    "DOGE": "dcef50dd0a4cd2dcc17e45df1676dcb336a11a61c69df7a0299b0150c672d25c",
}

CACHE_TTL_SECS = 1.5  # refresh price cada 1.5s


class PythClient:
    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._owns_session = False
        # cache: asset → (price, publish_ts, fetched_at)
        self._cache: dict[str, tuple[float, int, float]] = {}
        self._lock = asyncio.Lock()

    async def start(self, session: Optional[aiohttp.ClientSession] = None) -> None:
        if session is not None:
            self._session = session
            self._owns_session = False
        else:
            self._session = aiohttp.ClientSession()
            self._owns_session = True

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()

    async def _fetch_raw(self, assets: list[str]) -> dict[str, tuple[float, int]]:
        """Fetch raw prices from Hermes. Returns asset → (price, publish_ts)."""
        if not self._session:
            raise RuntimeError("PythClient not started — call .start() first")
        ids = [PYTH_FEEDS[a] for a in assets if a in PYTH_FEEDS]
        if not ids:
            return {}
        url = f"{HERMES_BASE}/v2/updates/price/latest"
        params = [("ids[]", i) for i in ids]
        try:
            async with self._session.get(
                url, params=params, timeout=aiohttp.ClientTimeout(total=5)
            ) as r:
                if r.status != 200:
                    log.debug(f"[PYTH] status={r.status}")
                    return {}
                data = await r.json()
        except Exception as e:
            log.debug(f"[PYTH] fetch err: {e}")
            return {}

        out: dict[str, tuple[float, int]] = {}
        parsed = data.get("parsed", [])
        # invertir mapeo id→asset
        id_to_asset = {v: k for k, v in PYTH_FEEDS.items()}
        for item in parsed:
            raw_id = item.get("id", "")
            asset = id_to_asset.get(raw_id)
            if not asset:
                continue
            p = item.get("price", {})
            try:
                price_int = int(p.get("price", "0"))
                expo = int(p.get("expo", 0))
                publish_ts = int(p.get("publish_time", 0))
                price = price_int * (10 ** expo)
                if price > 0:
                    out[asset] = (price, publish_ts)
            except Exception:
                continue
        return out

    async def get_price(self, asset: str) -> Optional[float]:
        """Get cached/fresh price for single asset. None if unavailable."""
        asset = asset.upper()
        if asset not in PYTH_FEEDS:
            return None
        now = time.time()
        async with self._lock:
            cached = self._cache.get(asset)
            if cached and now - cached[2] < CACHE_TTL_SECS:
                return cached[0]
        # cache miss → refresh
        raw = await self._fetch_raw([asset])
        if asset not in raw:
            return None
        price, pub_ts = raw[asset]
        async with self._lock:
            self._cache[asset] = (price, pub_ts, now)
        return price

    async def get_prices(self, assets: list[str]) -> dict[str, float]:
        """Get prices for multiple assets in one batch call. Uses cache when fresh."""
        assets = [a.upper() for a in assets]
        now = time.time()
        need_fetch: list[str] = []
        result: dict[str, float] = {}
        async with self._lock:
            for a in assets:
                if a not in PYTH_FEEDS:
                    continue
                cached = self._cache.get(a)
                if cached and now - cached[2] < CACHE_TTL_SECS:
                    result[a] = cached[0]
                else:
                    need_fetch.append(a)
        if need_fetch:
            raw = await self._fetch_raw(need_fetch)
            async with self._lock:
                for a, (p, pub_ts) in raw.items():
                    self._cache[a] = (p, pub_ts, now)
                    result[a] = p
        return result

    def age_secs(self, asset: str) -> Optional[float]:
        """How stale is the cached price? (None if not cached)"""
        asset = asset.upper()
        cached = self._cache.get(asset)
        if not cached:
            return None
        return time.time() - cached[2]
