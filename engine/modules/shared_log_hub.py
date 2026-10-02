"""
SharedLogHub — Single eth_subscribe(OrderFilled) shared by all consumers.

Saves ~70% of WSS RPC credits by replacing 3 duplicate subscriptions with 1.

Consumers:
  - ChainWatcher  (copy_trader leader detection)
  - WhaleDetector (large-taker detection)
  - BracketSniper (burst-wallet pattern detection)

All three listen to the same event on the same contract.
This hub maintains ONE WebSocket, parses each log ONCE,
and fires all registered handlers via asyncio.create_task.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Callable, Awaitable

import websockets

from core.config import derive_polygon_wss

_CTF_EXCHANGE   = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
_ORDER_FILLED   = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"
# WSS hierarchy (2026-04-24 post-Alchemy): premium > dRPC > BlockPI > PublicNode
# PublicNode tiene ~870ms latencia de bloque vs dRPC ~65ms → detección ~800ms más lenta
_DRPC_WSS       = "wss://polygon.drpc.org"
_BLOCKPI_WSS    = "wss://polygon.blockpi.network/v1/ws/public"
_PUBLICNODE_WSS = "wss://polygon-bor-rpc.publicnode.com"


def _pad_topic_address(addr: str) -> str:
    """Convierte address a topic 32-byte format (left-pad with 12 zero bytes)."""
    return "0x" + addr.lower().lstrip("0x").rjust(64, "0")

LogHandler = Callable[[dict], Awaitable[None]]


class SharedLogHub:
    """
    Single WebSocket subscription for OrderFilled logs on CTF Exchange.
    Distributes each log to all registered handlers via asyncio.create_task.

    Usage:
        hub = SharedLogHub()
        hub.register(chain_watcher._handle_log)
        hub.register(whale_detector._handle_log)
        hub.register(bracket_sniper._handle_log)
        await hub.run()  # runs forever, one WSS connection
    """

    def __init__(self, leader_wallets: list[str] | None = None):
        """
        leader_wallets: lista de addresses para filtrar server-side.
        Si None, suscribe a todos los OrderFilled (legacy, alto consumo CU).
        Si list, suscribe SOLO eventos donde maker O taker está en la lista.
        Reducción de CU típica: 99%+ (de ~200K events/día → ~50/día).
        """
        self._handlers: list[LogHandler] = []
        self._premium_wss = derive_polygon_wss()
        self._use_premium = bool(self._premium_wss)
        self._premium_retry_at: float = 0.0
        self._drpc_disabled_until:    float = 0.0
        self._blockpi_disabled_until: float = 0.0
        self._log_count: int = 0
        self._subscription_ids: set[str] = set()
        # Pre-compute padded topics para filter server-side
        if leader_wallets:
            self._padded_wallets = [_pad_topic_address(w) for w in leader_wallets]
            logging.info(
                f"[LOG_HUB] Filter ENABLED: {len(self._padded_wallets)} wallets "
                f"(reducción esperada CU ~99%)"
            )
        else:
            self._padded_wallets = []
            logging.warning(
                "[LOG_HUB] NO wallet filter — subscribed to ALL OrderFilled "
                "(alto consumo CU, considera pasar leader_wallets)"
            )

    def register(self, handler: LogHandler) -> None:
        """Register a coroutine handler that receives raw log dicts."""
        self._handlers.append(handler)
        logging.info(
            f"[LOG_HUB] Handler registrado ({len(self._handlers)} total)"
        )

    @property
    def handler_count(self) -> int:
        return len(self._handlers)

    @property
    def log_count(self) -> int:
        return self._log_count

    def _is_active_subscription(self, subscription_id: str) -> bool:
        """Return whether a websocket notification belongs to this hub."""
        return subscription_id in self._subscription_ids

    async def run(self):
        # FIX 0b (apply_engine_fixes.py): wait for async handler registration.
        # Modules register handlers inside their own run() coroutines, which start
        # AFTER this run() is added to gather. Without waiting, hub gives up before
        # handlers have a chance to register.
        for _ in range(60):
            if self._handlers:
                break
            await asyncio.sleep(0.5)
        if not self._handlers:
            logging.warning("[LOG_HUB] No handlers después de 30s — no arranca")
            return

        logging.info(
            f"[LOG_HUB] Iniciado — 1 suscripción → "
            f"{len(self._handlers)} consumidores"
        )
        backoff = 1.0
        while True:
            if (not self._use_premium and self._premium_wss
                    and time.time() >= self._premium_retry_at):
                logging.info("[LOG_HUB] Reintentando premium WSS...")
                self._use_premium = True

            # WSS hierarchy: premium > dRPC > BlockPI > PublicNode
            now = time.time()
            if self._use_premium:
                wss_url  = self._premium_wss
                rpc_name = "Premium"
            elif now < self._drpc_disabled_until:
                if now < self._blockpi_disabled_until:
                    wss_url  = _PUBLICNODE_WSS
                    rpc_name = "PublicNode"
                else:
                    wss_url  = _BLOCKPI_WSS
                    rpc_name = "BlockPI"
            else:
                wss_url  = _DRPC_WSS
                rpc_name = "dRPC"

            try:
                await self._subscribe(wss_url, rpc_name)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if ("429" in err_str or "401" in err_str or "403" in err_str) and self._use_premium:
                    logging.warning(
                        "[LOG_HUB] Premium auth error → dRPC fallback (5 min)"
                    )
                    self._use_premium = False
                    self._premium_retry_at = time.time() + 300
                    backoff = 1.0
                elif rpc_name == "dRPC":
                    logging.warning(
                        f"[LOG_HUB] dRPC error → BlockPI fallback (5 min) — {e}"
                    )
                    self._drpc_disabled_until = time.time() + 300
                    backoff = 1.0
                elif rpc_name == "BlockPI":
                    logging.warning(
                        f"[LOG_HUB] BlockPI error → PublicNode fallback (5 min) — {e}"
                    )
                    self._blockpi_disabled_until = time.time() + 300
                    backoff = 1.0
                else:
                    wait = min(backoff, 30)
                    logging.warning(
                        f"[LOG_HUB] Reconectando en {wait:.0f}s "
                        f"[{rpc_name}] — {e}"
                    )
                    await asyncio.sleep(wait)
                    backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str, rpc_label: str = "?"):
        # Max silence before forcing reconnect (PublicNode often silently stalls)
        _RECV_TIMEOUT_S = 600  # 10 min — if no events, reconnect
        async with websockets.connect(
            wss_url, ping_interval=20, ping_timeout=10
        ) as ws:
            # CU OPTIMIZATION (2026-04-25): si tenemos wallet filter, usar 2 subs:
            # - Sub A: topics=[sig, null, [leaders]]      → maker es leader
            # - Sub B: topics=[sig, null, null, [leaders]] → taker es leader
            # Server-side filter reduce traffic ~99% (de ~200K events/día → ~50)
            # Sin filter → 1 sub legacy (toda la actividad de CTF Exchange)
            if self._padded_wallets:
                # Sub A: maker filter (topic[2])
                await ws.send(json.dumps({
                    "jsonrpc": "2.0", "id": 1, "method": "eth_subscribe",
                    "params": ["logs", {
                        "address": _CTF_EXCHANGE,
                        "topics":  [_ORDER_FILLED, None, self._padded_wallets],
                    }],
                }))
                raw_a = await asyncio.wait_for(ws.recv(), timeout=5)
                sub_a = json.loads(raw_a).get("result", "?")
                # Sub B: taker filter (topic[3])
                await ws.send(json.dumps({
                    "jsonrpc": "2.0", "id": 2, "method": "eth_subscribe",
                    "params": ["logs", {
                        "address": _CTF_EXCHANGE,
                        "topics":  [_ORDER_FILLED, None, None, self._padded_wallets],
                    }],
                }))
                raw_b = await asyncio.wait_for(ws.recv(), timeout=5)
                sub_b = json.loads(raw_b).get("result", "?")
                self._subscription_ids = {sub_a, sub_b}
                logging.info(
                    f"[LOG_HUB] Filtered subs [{rpc_label}] → maker={sub_a[:8]} "
                    f"taker={sub_b[:8]} ({len(self._padded_wallets)} wallets, "
                    f"{len(self._handlers)} handlers)"
                )
            else:
                # Legacy: subscribe to all OrderFilled
                await ws.send(json.dumps({
                    "jsonrpc": "2.0", "id": 1, "method": "eth_subscribe",
                    "params":  ["logs", {
                        "address": _CTF_EXCHANGE,
                        "topics":  [_ORDER_FILLED],
                    }],
                }))
                raw = await asyncio.wait_for(ws.recv(), timeout=5)
                sub_id = json.loads(raw).get("result", "?")
                self._subscription_ids = {sub_id}
                logging.info(
                    f"[LOG_HUB] Suscrito a OrderFilled [{rpc_label}] "
                    f"(sub={sub_id[:8]}, NO filter) → {len(self._handlers)} handlers"
                )

            # Use explicit recv loop with timeout instead of async-for so we
            # can detect a silent PublicNode subscription that stays alive
            # (pings pass) but stops delivering events.
            while True:
                try:
                    raw_msg = await asyncio.wait_for(
                        ws.recv(), timeout=_RECV_TIMEOUT_S
                    )
                except asyncio.TimeoutError:
                    logging.warning(
                        f"[LOG_HUB] Sin eventos en {_RECV_TIMEOUT_S}s "
                        f"[{rpc_label}] — forzando reconexión"
                    )
                    return  # exits _subscribe; run() will reconnect
                try:
                    msg = json.loads(raw_msg)
                    if msg.get("method") != "eth_subscription":
                        continue
                    if not self._is_active_subscription(
                        msg["params"].get("subscription", "")
                    ):
                        continue
                    log = msg["params"]["result"]
                    self._log_count += 1
                    # Fire all handlers concurrently — each has its own dedup
                    for handler in self._handlers:
                        asyncio.create_task(handler(log))
                except Exception as e:
                    logging.debug(f"[LOG_HUB] Parse error: {e}")
