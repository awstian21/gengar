"""
ClobBookCache
─────────────
Real-time Polymarket CLOB orderbook cache via WebSocket.

Replaces HTTP GET /book (~320ms) with WS push updates (~1ms lookups).

Endpoint: wss://ws-subscriptions-clob.polymarket.com/ws/market
"""

import asyncio
import json
import logging
import ssl
import time
from typing import Optional

import websockets

_SSL_CTX = ssl.create_default_context()

log = logging.getLogger(__name__)

_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
_PING_INTERVAL_S = 10
_BACKOFF_START_S = 1.0
_BACKOFF_CAP_S = 30.0
_TOP_DEPTH_LEVELS = 3  # levels used for depth_usdc calculation


def _compute_summary(bids_raw: list[tuple[float, float]], asks_raw: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Return (best_bid, best_ask, depth_usdc). Inputs must be pre-sorted."""
    best_bid = bids_raw[0][0] if bids_raw else 0.0
    best_ask = asks_raw[0][0] if asks_raw else 0.0
    depth_usdc = sum(p * s for p, s in asks_raw[:_TOP_DEPTH_LEVELS])
    return best_bid, best_ask, depth_usdc


class ClobBookCache:
    """
    Maintains an in-memory orderbook cache for subscribed Polymarket tokens.

    Usage:
        cache = ClobBookCache()
        cache.subscribe(["token_a", "token_b"])
        asyncio.create_task(cache.run())
        # later:
        book = cache.get_book("token_a")
    """

    def __init__(self) -> None:
        self._cache: dict[str, dict] = {}
        self._subscribed: set[str] = set()
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._lock = asyncio.Lock()

    # ── Public API ─────────────────────────────────────────────────────────

    def subscribe(self, token_ids: list[str]) -> None:
        """Add tokens to watch. Triggers WS subscribe message if connected."""
        new_ids = [t for t in token_ids if t not in self._subscribed]
        if not new_ids:
            return
        self._subscribed.update(new_ids)
        if self._ws is not None:
            asyncio.create_task(self._send_subscribe(new_ids))

    def unsubscribe(self, token_ids: list[str]) -> None:
        """Remove tokens and send WS unsubscribe."""
        removed = [t for t in token_ids if t in self._subscribed]
        if not removed:
            return
        self._subscribed.difference_update(removed)
        for t in removed:
            self._cache.pop(t, None)
        if self._ws is not None:
            asyncio.create_task(self._send_unsubscribe(removed))

    def get_book(self, token_id: str) -> Optional[dict]:
        """
        Returns {"ask", "bid", "depth_usdc", "age_ms"} or None if no data.
        Thread-safe for reads (GIL protects dict access).
        """
        entry = self._cache.get(token_id)
        if entry is None:
            return None
        age_ms = int(time.time() * 1000) - entry["recv_ts_ms"]
        return {
            "ask": entry["ask"],
            "bid": entry["bid"],
            "depth_usdc": entry["depth_usdc"],
            "age_ms": age_ms,
        }

    def is_fresh(self, token_id: str, max_age_ms: int = 5000) -> bool:
        """True if the cache entry exists and is within max_age_ms."""
        entry = self._cache.get(token_id)
        if entry is None:
            return False
        age_ms = int(time.time() * 1000) - entry["recv_ts_ms"]
        return age_ms <= max_age_ms

    # ── Main loop ──────────────────────────────────────────────────────────

    async def run(self) -> None:
        """Connect → subscribe → consume → reconnect with exponential backoff."""
        backoff = _BACKOFF_START_S
        while True:
            try:
                await self._connect_and_consume()
                backoff = _BACKOFF_START_S  # clean exit resets backoff
            except Exception as e:
                wait = min(backoff, _BACKOFF_CAP_S)
                log.warning("[CLOB-WS] disconnected — reconnect in %ds (%s)", int(wait), e)
                self._ws = None
                await asyncio.sleep(wait)
                backoff = min(backoff * 2, _BACKOFF_CAP_S)

    # ── Internal ───────────────────────────────────────────────────────────

    async def _connect_and_consume(self) -> None:
        # Disable protocol pings; Polymarket expects text PING/PONG.
        # Explicit ssl context required for websockets>=15 on Windows.
        async with websockets.connect(
            _WS_URL,
            ssl=_SSL_CTX,
            ping_interval=None,
            ping_timeout=None,
            close_timeout=5,
            open_timeout=15,
        ) as ws:
            self._ws = ws
            log.info("[CLOB-WS] connected")

            if self._subscribed:
                await self._send_subscribe(list(self._subscribed))

            ping_task = asyncio.create_task(self._heartbeat(ws))
            try:
                async for raw in ws:
                    await self._handle_message(raw)
            finally:
                ping_task.cancel()
                self._ws = None

    async def _heartbeat(self, ws: websockets.WebSocketClientProtocol) -> None:
        """Send Polymarket's text heartbeat every 10 seconds."""
        while True:
            await asyncio.sleep(_PING_INTERVAL_S)
            try:
                await ws.send("PING")
            except Exception:
                break  # connection died; _connect_and_consume will handle it

    async def _send_subscribe(self, token_ids: list[str]) -> None:
        if self._ws is None or not token_ids:
            return
        msg = json.dumps({
            "type": "market",
            "assets_ids": token_ids,
            "custom_feature_enabled": True,
        })
        try:
            await self._ws.send(msg)
            log.info("[CLOB-WS] subscribed %d tokens", len(token_ids))
        except Exception as e:
            log.warning("[CLOB-WS] subscribe send failed: %s", e)

    async def _send_unsubscribe(self, token_ids: list[str]) -> None:
        if self._ws is None or not token_ids:
            return
        msg = json.dumps({
            "type": "market",
            "assets_ids": token_ids,
            "operation": "unsubscribe",
        })
        try:
            await self._ws.send(msg)
        except Exception as e:
            log.warning("[CLOB-WS] unsubscribe send failed: %s", e)

    async def _handle_message(self, raw: str) -> None:
        if raw == "PONG":
            return
        try:
            # Polymarket sends arrays of events
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        # Normalise: single dict or list of dicts
        events = data if isinstance(data, list) else [data]
        for event in events:
            if not isinstance(event, dict):
                continue
            etype = event.get("event_type")
            if etype == "book":
                self._handle_book(event)
            elif etype == "price_change":
                self._handle_price_change(event)
            elif etype == "best_bid_ask":
                self._handle_best_bid_ask(event)
            # last_trade_price intentionally ignored

    def _handle_book(self, event: dict) -> None:
        token_id = event.get("asset_id") or event.get("market", "")
        if not token_id:
            return

        try:
            bids_raw = sorted(
                [(float(b["price"]), float(b["size"])) for b in event.get("bids", [])],
                reverse=True,
            )
            asks_raw = sorted(
                [(float(a["price"]), float(a["size"])) for a in event.get("asks", [])],
            )
        except (KeyError, ValueError, TypeError) as e:
            log.debug("[CLOB-WS] malformed book event for %s: %s", token_id[:12], e)
            return

        best_bid, best_ask, depth_usdc = _compute_summary(bids_raw, asks_raw)
        self._cache[token_id] = {
            "ask": best_ask,
            "bid": best_bid,
            "depth_usdc": depth_usdc,
            "recv_ts_ms": int(time.time() * 1000),
            "bids_raw": bids_raw,
            "asks_raw": asks_raw,
        }
        log.info(
            "[CLOB-WS] book update %s... ask=$%.3f bid=$%.3f depth=$%.0f",
            token_id[:12], best_ask, best_bid, depth_usdc,
        )

    def _handle_best_bid_ask(self, event: dict) -> None:
        """Apply the server-computed BBO without discarding cached depth."""
        token_id = event.get("asset_id") or event.get("market", "")
        entry = self._cache.get(token_id)
        if not token_id or entry is None:
            return
        try:
            entry["bid"] = float(event["best_bid"])
            entry["ask"] = float(event["best_ask"])
            entry["recv_ts_ms"] = int(time.time() * 1000)
        except (KeyError, TypeError, ValueError):
            return

    def _handle_price_change(self, event: dict) -> None:
        # Real wire format: top-level "price_changes" list, each item keyed by asset_id.
        # Each change has: asset_id, price, size, side, best_bid, best_ask.
        # We apply the level delta to bids_raw/asks_raw AND use best_bid/best_ask as
        # the authoritative best price (server already computed it).
        price_changes = event.get("price_changes")

        # Fallback: older/alternative format with a single asset_id + "changes" list
        if price_changes is None:
            token_id = event.get("asset_id", "")
            if token_id:
                price_changes = [event]  # treat the event itself as one change record
                # changes sub-list lives in event["changes"]
                single_mode = True
            else:
                return
        else:
            single_mode = False

        for change in price_changes:
            if not isinstance(change, dict):
                continue
            token_id = change.get("asset_id", "")
            if not token_id:
                continue

            entry = self._cache.get(token_id)
            if entry is None:
                log.debug("[CLOB-WS] price_change for %s with no baseline — skipping", token_id[:12])
                continue

            bids_raw: list[tuple[float, float]] = list(entry["bids_raw"])
            asks_raw: list[tuple[float, float]] = list(entry["asks_raw"])

            if single_mode:
                # Older format: iterate change["changes"] sub-list
                sub_changes = change.get("changes", [])
            else:
                # New wire format: the change record itself is one level update
                sub_changes = [change]

            for c in sub_changes:
                try:
                    side = c.get("side", "").upper()
                    price = float(c["price"])
                    size = float(c["size"])
                except (KeyError, ValueError, TypeError) as e:
                    log.debug("[CLOB-WS] malformed change item: %s", e)
                    continue

                if side == "BUY":
                    bids_raw = _apply_level(bids_raw, price, size, descending=True)
                elif side == "SELL":
                    asks_raw = _apply_level(asks_raw, price, size, descending=False)

            # Use server-provided best prices when available (faster / authoritative)
            try:
                best_bid = float(change["best_bid"]) if change.get("best_bid") else (bids_raw[0][0] if bids_raw else 0.0)
                best_ask = float(change["best_ask"]) if change.get("best_ask") else (asks_raw[0][0] if asks_raw else 0.0)
            except (ValueError, TypeError):
                best_bid = bids_raw[0][0] if bids_raw else 0.0
                best_ask = asks_raw[0][0] if asks_raw else 0.0

            depth_usdc = sum(p * s for p, s in asks_raw[:_TOP_DEPTH_LEVELS])
            entry.update({
                "ask": best_ask,
                "bid": best_bid,
                "depth_usdc": depth_usdc,
                "recv_ts_ms": int(time.time() * 1000),
                "bids_raw": bids_raw,
                "asks_raw": asks_raw,
            })


def _apply_level(
    levels: list[tuple[float, float]],
    price: float,
    size: float,
    descending: bool,
) -> list[tuple[float, float]]:
    """
    Upsert or remove a price level.
    size == 0 means remove the level.
    """
    updated = [(p, s) for p, s in levels if p != price]
    if size > 0:
        updated.append((price, size))
    updated.sort(reverse=descending)
    return updated


# ── Singleton factory ──────────────────────────────────────────────────────

_instance: Optional[ClobBookCache] = None


def get_clob_book_cache() -> ClobBookCache:
    """Lazy-init singleton. Import and call from anywhere."""
    global _instance
    if _instance is None:
        _instance = ClobBookCache()
    return _instance
