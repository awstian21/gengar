"""
ChainWatcher — Detección on-chain de trades en tiempo real.

En lugar de polling REST cada 8s al Data API, suscribimos via WebSocket
a los logs del CTF Exchange de Polymarket en Polygon.

Latencia: ~1-2s (un bloque de Polygon) vs 8-16s con REST polling.

Evento escuchado:
  OrderFilled(bytes32 orderHash, address maker, address taker,
              uint256 makerAssetId, uint256 takerAssetId,
              uint256 makerAmountFilled, uint256 takerAmountFilled, uint256 fee)

Si maker = wallet líder → señal de compra inmediata al copy trader.
"""

import asyncio
import json
import logging
from typing import Callable, Awaitable

import websockets

from core.config import CONFIG

# ── Constantes ──────────────────────────────────────────────────────────────
_CTF_EXCHANGE  = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
_ORDER_FILLED  = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"

# USDC.e en Polygon = assetId 0 en el exchange (colateral)
_USDC_ASSET_ID = 0


# Jerarquía WSS (2026-04-24 reorg tras expiración Alchemy premium):
#   1. Alchemy (~50ms) SOLO si POLYGON_RPC_URL contiene key válida — legacy path
#   2. dRPC (~65ms, gratis, sin auth) — primario tras Alchemy
#   3. BlockPI (~100ms, gratis, sin auth) — segundo fallback
#   4. PublicNode (~870ms, gratis, sin auth) — backup estable lento
_PREMIUM_WSS    = ""          # se rellena desde .env via _derive_wss()
_DRPC_WSS       = "wss://polygon.drpc.org"
_BLOCKPI_WSS    = "wss://polygon.blockpi.network/v1/ws/public"
_PUBLICNODE_WSS = "wss://polygon-bor-rpc.publicnode.com"

def _derive_wss() -> str:
    """Derive WSS from RPC URL — supports Alchemy + Ankr Premium."""
    from core.config import derive_polygon_wss
    return derive_polygon_wss()


def _pad_address(addr: str) -> str:
    """Convierte address a topic de 32 bytes."""
    return "0x" + addr.lower().lstrip("0x").zfill(64)


# Callback type: (token_id, price_usdc_per_share, leader_name, leader_dict) → None
SignalCallback = Callable[[str, float, str, dict], Awaitable[None]]


class ChainWatcher:
    """
    Suscribe via WebSocket a OrderFilled en el CTF Exchange de Polymarket.
    Cuando detecta un trade de un líder, llama a on_signal() inmediatamente.
    """

    def __init__(self, leaders: list[dict], on_signal: SignalCallback):
        self._leaders       = leaders
        self._on_signal     = on_signal
        self._leader_map    = {L["wallet"].lower(): L for L in leaders}
        self._seen_hashes: set[str] = set()
        self._premium_wss          = _derive_wss()
        self._use_premium          = bool(self._premium_wss)
        self._alchemy_retry_at:  float = 0.0
        self._drpc_disabled_until: float = 0.0
        self._blockpi_disabled_until: float = 0.0

    async def run(self):
        logging.info(
            f"[CHAIN] Iniciado | Exchange={_CTF_EXCHANGE[:10]}... | "
            f"Monitoreando {len(self._leaders)} wallets via WSS"
        )
        import time
        backoff = 1.0
        while True:
            if not self._use_premium and self._premium_wss and time.time() >= self._alchemy_retry_at:
                logging.info("[CHAIN] Reintentando premium WSS...")
                self._use_premium = True

            # Orden de preferencia: Alchemy > dRPC > BlockPI > PublicNode
            # 2026-04-24: Alchemy premium expiró. Si POLYGON_RPC_URL contiene
            # key, se intenta igual (puede funcionar en free tier degradado).
            now = time.time()
            if self._use_premium:
                wss_url  = self._premium_wss
                rpc_name = "Alchemy"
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
                await self._subscribe(wss_url)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if ("429" in err_str or "401" in err_str or "403" in err_str) and self._use_premium:
                    logging.warning("[CHAIN] Alchemy auth error → dRPC fallback (5 min)")
                    self._use_premium      = False
                    self._alchemy_retry_at = time.time() + 300
                    backoff = 1.0
                elif rpc_name == "dRPC":
                    logging.warning(f"[CHAIN] dRPC error → BlockPI fallback (5 min) — {e}")
                    self._drpc_disabled_until = time.time() + 300
                    backoff = 1.0
                elif rpc_name == "BlockPI":
                    logging.warning(f"[CHAIN] BlockPI error → PublicNode fallback (5 min) — {e}")
                    self._blockpi_disabled_until = time.time() + 300
                    backoff = 1.0
                else:
                    wait = min(backoff, 30)
                    logging.warning(f"[CHAIN] Reconectando en {wait:.0f}s [{rpc_name}] — {e}")
                    await asyncio.sleep(wait)
                    backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str):
        async with websockets.connect(
            wss_url,
            ping_interval=20,
            ping_timeout=10,
        ) as ws:
            # OPTIMIZACIÓN v2: 1 sola suscripción para TODOS los líderes
            # Antes: 2 suscripciones × N wallets → 429 en Alchemy con muchas wallets
            # Ahora: 1 suscripción a todos los OrderFilled + filtro por wallet en handler
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id":      1,
                "method":  "eth_subscribe",
                "params":  ["logs", {
                    "address": _CTF_EXCHANGE,
                    "topics":  [_ORDER_FILLED],   # solo firma del evento, sin filtro wallet
                }],
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            resp = json.loads(raw)
            sub_id = resp.get("result")
            if not sub_id:
                raise ValueError(f"Suscripción fallida: {resp}")

            logging.info(
                f"[CHAIN] Suscripción ÚNICA activa | sub={sub_id[:10]}... | "
                f"Monitoreando {len(self._leaders)} wallets via address filter"
            )

            async for raw_msg in ws:
                try:
                    msg = json.loads(raw_msg)
                    if msg.get("method") != "eth_subscription":
                        continue
                    if msg["params"].get("subscription") != sub_id:
                        continue
                    await self._handle_log(msg["params"]["result"])
                except Exception as e:
                    logging.debug(f"[CHAIN] Parse error: {e}")

    async def _handle_log(self, log: dict):
        """
        Procesa un OrderFilled event. Filtra por wallet usando _leader_map (O(1) lookup).
        topics: [sig, orderHash, maker(indexed), taker(indexed)]
        data:   abi.encode(makerAssetId, takerAssetId, makerAmountFilled,
                           takerAmountFilled, fee)  — 5 × uint256 = 160 bytes
        """
        tx_hash = log.get("transactionHash", "")
        if tx_hash in self._seen_hashes:
            return
        self._seen_hashes.add(tx_hash)
        if len(self._seen_hashes) > 10_000:
            self._seen_hashes.clear()

        topics = log.get("topics", [])
        if len(topics) < 4:
            return

        # Extraer maker y taker: topics[2] y topics[3] padded a 32 bytes
        maker_addr = "0x" + topics[2][-40:]   # últimos 20 bytes = dirección Ethereum
        taker_addr = "0x" + topics[3][-40:]

        # Lookup O(1): si ninguno es líder tracked, descartar inmediatamente
        leader = (self._leader_map.get(maker_addr.lower())
                  or self._leader_map.get(taker_addr.lower()))
        if not leader:
            return

        data = log.get("data", "0x")
        try:
            hex_str = data.lstrip("0x")
            if len(hex_str) % 2:
                hex_str = "0" + hex_str
            raw = bytes.fromhex(hex_str)
            if len(raw) < 160:
                return

            maker_asset_id = int.from_bytes(raw[0:32],   "big")
            taker_asset_id = int.from_bytes(raw[32:64],  "big")
            maker_amount   = int.from_bytes(raw[64:96],  "big")
            taker_amount   = int.from_bytes(raw[96:128], "big")

            # En Polymarket el comprador es SIEMPRE el taker (ordenes FOK).
            # Caso A: taker paga USDC → taker es el COMPRADOR de tokens
            if taker_asset_id == _USDC_ASSET_ID and maker_asset_id != _USDC_ASSET_ID:
                token_id  = str(maker_asset_id)
                buyer_addr = taker_addr
                if maker_amount == 0:
                    return
                price = taker_amount / maker_amount   # USDC pagado / shares recibidas
            # Caso B: maker paga USDC → maker es el COMPRADOR (límite, menos común)
            elif maker_asset_id == _USDC_ASSET_ID and taker_asset_id != _USDC_ASSET_ID:
                token_id  = str(taker_asset_id)
                buyer_addr = maker_addr
                if taker_amount == 0:
                    return
                price = maker_amount / taker_amount
            else:
                return

            # Solo señal si el COMPRADOR es un líder trackeado
            buyer_leader = self._leader_map.get(buyer_addr.lower())
            if not buyer_leader:
                logging.debug(f"[CHAIN] {leader['name']} en evento pero no como comprador — ignorado")
                return
            leader = buyer_leader

            if not (0.01 <= price <= 0.99):
                return

            logging.info(
                f"[CHAIN] {leader['name']} BUY on-chain "
                f"token={token_id[:12]}... @ ${price:.4f} "
                f"tx={tx_hash[:10]}..."
            )
            await self._on_signal(token_id, price, leader["name"], leader)

        except Exception as e:
            logging.debug(f"[CHAIN] decode error: {e}")
