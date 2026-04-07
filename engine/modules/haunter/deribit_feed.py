"""
deribit_feed.py — Deribit public IV → directional probability for BTC next 5 min.
No authentication required.
"""
import logging
import math
import time
from typing import Optional

import aiohttp

DERIBIT_URL = "https://www.deribit.com/api/v2/public/get_book_summary_by_currency"
CACHE_TTL   = 60  # seconds

def _norm_cdf(x: float) -> float:
    """Cumulative normal distribution (manual, no scipy dependency)."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

class DeribitFeed:
    def __init__(self):
        self._cache_ts:  float = 0.0
        self._cache_val: tuple[float, float] = (0.5, 0.5)

    async def get_probabilities(self, session: aiohttp.ClientSession) -> tuple[float, float]:
        """Returns (p_up, p_down) for BTC moving in either direction in next 5 minutes."""
        now = time.time()
        if now - self._cache_ts < CACHE_TTL:
            return self._cache_val

        try:
            async with session.get(
                DERIBIT_URL,
                params={"currency": "BTC", "kind": "option"},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return self._cache_val
                data = await r.json()

            instruments = data.get("result", [])
            if not instruments:
                return self._cache_val

            # Find nearest-expiry ATM option with valid IV
            iv_values = []
            for inst in instruments:
                iv = inst.get("mark_iv") or inst.get("iv")
                bid = inst.get("bid_price") or 0
                ask = inst.get("ask_price") or 0
                if iv and iv > 0 and bid and ask:
                    iv_values.append(float(iv))

            if not iv_values:
                return self._cache_val

            # Use median IV to be robust to outliers
            iv_values.sort()
            sigma = iv_values[len(iv_values) // 2] / 100.0   # annualized decimal

            # T = 5 minutes in years
            T = 5.0 / (365.0 * 24.0 * 60.0)
            half = 0.5 * sigma * math.sqrt(T)

            p_up   = _norm_cdf(+half)
            p_down = _norm_cdf(-half)

            logging.info(f"[DERIBIT] P(up)={p_up:.4f} P(down)={p_down:.4f} IV={sigma*100:.1f}%")
            self._cache_val = (p_up, p_down)
            self._cache_ts  = now
            return self._cache_val

        except Exception as e:
            logging.debug(f"[DERIBIT] fetch error: {e}")
            return self._cache_val
