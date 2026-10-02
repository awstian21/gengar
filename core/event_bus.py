import json
import asyncio
import logging
from dataclasses import asdict, is_dataclass
from typing import Callable, Any
import redis.asyncio as aioredis

REDIS_URL = "redis://localhost:6379/0"

CHANNELS = {
    "TRADE_OPENED": "bot:trade:opened",
    "TRADE_CLOSED":  "bot:trade:closed",
    "KILL_SWITCH":   "bot:kill_switch",
    "ALERT":         "bot:alert",
    # ── World Cup Intelligence channels ───────────────────────────────
    "WC_MARKETS_UPDATED": "wc:markets:updated",   # wc_data_fetcher → wc_brain
    "WC_EXPERTS_UPDATED": "wc:experts:updated",   # wc_wallet_scout → wc_brain
    "WC_PRICE_SIGNAL":    "wc:price:signal",       # wc_odds_tracker → wc_brain
    "WC_SIGNAL":          "wc:signal",             # wc_signal_gen   → EliteCopyTrader
    "WC_BRAIN_UPDATED":   "wc:brain:updated",      # wc_brain        → all
}

class EventBus:
    def __init__(self):
        self._redis = None

    async def connect(self):
        self._redis = await aioredis.from_url(REDIS_URL, decode_responses=True)
        logging.info("[EVENTBUS] Conectado a Redis")

    async def publish(self, channel_key: str, payload: Any):
        if channel_key not in CHANNELS:
            raise ValueError(f"Canal desconocido: {channel_key}")
        data = asdict(payload) if is_dataclass(payload) else payload
        await self._redis.publish(CHANNELS[channel_key], json.dumps(data))

    async def subscribe(self, channel_key: str, handler: Callable):
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(CHANNELS[channel_key])
        async for message in pubsub.listen():
            if message["type"] == "message":
                try:
                    data = json.loads(message["data"])
                    await handler(data)
                except Exception as e:
                    logging.error(f"[EVENTBUS] Handler error: {e}")

bus = EventBus()
