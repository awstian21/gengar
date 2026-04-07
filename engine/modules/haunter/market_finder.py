"""
market_finder.py — Finds active Polymarket BTC Up/Down 5-min markets.
"""
import json
import logging
import time
from dataclasses import dataclass
from typing import Optional

import aiohttp

GAMMA_API   = "https://gamma-api.polymarket.com"
CLOB_API    = "https://clob.polymarket.com"
CACHE_TTL   = 10  # seconds

@dataclass
class BTCMarket:
    token_up:   str
    token_down: str
    ask_up:     float
    ask_down:   float
    expiry_ts:  float
    slug:       str
    market_url: str

class MarketFinder:
    def __init__(self):
        self._cache_ts:  float = 0.0
        self._cache_val: Optional[BTCMarket] = None

    async def find_active(self, session: aiohttp.ClientSession) -> Optional[BTCMarket]:
        """Returns the soonest-expiring active BTC Up/Down market where one side is $0.01–$0.10."""
        now = time.time()
        if now - self._cache_ts < CACHE_TTL and self._cache_val:
            return self._cache_val

        try:
            # Get active BTC updown events
            async with session.get(
                f"{GAMMA_API}/events",
                params={"slug_contains": "btc-updown-5m", "active": "true", "limit": "20"},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return self._cache_val
                events = await r.json()

            best: Optional[BTCMarket] = None
            best_expiry: float = float("inf")

            for event in (events or []):
                for market in event.get("markets", []):
                    end_date = market.get("endDate", "")
                    if not end_date:
                        continue

                    # Parse expiry
                    from datetime import datetime, timezone
                    try:
                        dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
                        expiry_ts = dt.timestamp()
                    except Exception:
                        continue

                    # Must have >30s before expiry
                    if expiry_ts - now < 30:
                        continue
                    if expiry_ts > best_expiry:
                        continue

                    tokens_raw = market.get("clobTokenIds", "[]")
                    outcomes_raw = market.get("outcomes", "[]")
                    try:
                        tokens   = json.loads(tokens_raw) if isinstance(tokens_raw, str) else tokens_raw
                        outcomes = json.loads(outcomes_raw) if isinstance(outcomes_raw, str) else outcomes_raw
                    except Exception:
                        continue

                    if len(tokens) < 2 or len(outcomes) < 2:
                        continue

                    # Determine which token is Up vs Down
                    up_idx = next((i for i, o in enumerate(outcomes) if "up" in str(o).lower()), 0)
                    dn_idx = 1 - up_idx

                    token_up   = tokens[up_idx]
                    token_down = tokens[dn_idx]

                    # Fetch prices from CLOB
                    ask_up   = await self._get_ask(session, token_up)
                    ask_down = await self._get_ask(session, token_down)

                    if ask_up is None or ask_down is None:
                        continue

                    # At least one side must be deep OTM ($0.01–$0.10)
                    if not (0.01 <= ask_up <= 0.10 or 0.01 <= ask_down <= 0.10):
                        continue

                    slug = market.get("slug", "")
                    best = BTCMarket(
                        token_up=token_up,
                        token_down=token_down,
                        ask_up=ask_up,
                        ask_down=ask_down,
                        expiry_ts=expiry_ts,
                        slug=slug,
                        market_url=f"https://polymarket.com/event/{event.get('slug', slug)}",
                    )
                    best_expiry = expiry_ts

            if best:
                logging.debug(
                    f"[MARKET] BTC Up/Down: up@{best.ask_up:.3f} down@{best.ask_down:.3f} "
                    f"expires_in={best.expiry_ts - now:.0f}s"
                )

            self._cache_val = best
            self._cache_ts  = now
            return best

        except Exception as e:
            logging.debug(f"[MARKET] fetch error: {e}")
            return self._cache_val

    async def _get_ask(self, session: aiohttp.ClientSession, token_id: str) -> Optional[float]:
        try:
            async with session.get(
                f"{CLOB_API}/book",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status != 200:
                    return None
                book = await r.json()
            asks = book.get("asks", [])
            if not asks:
                return None
            return float(asks[0]["price"])
        except Exception:
            return None
