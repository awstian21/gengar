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


# Alchemy WSS = máxima velocidad (~1s). PublicNode = fallback gratuito (~2s).
# chain_watcher siempre intenta Alchemy primero; si devuelve 429 usa PublicNode.
_ALCHEMY_WSS   = ""          # se rellena en tiempo de ejecución desde .env
_PUBLICNODE_WSS = "wss://polygon-bor-rpc.publicnode.com"

def _build_alchemy_wss() -> str:
    url = CONFIG.polygon_rpc_url
    if "alchemy.com" in url:
        api_key = url.rstrip("/").split("/")[-1]
        return f"wss://polygon-mainnet.g.alchemy.com/v2/{api_key}"
    return ""   # no hay key de Alchemy configurado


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
        self._alchemy_wss   = _build_alchemy_wss()
        self._use_alchemy   = bool(self._alchemy_wss)   # intentar Alchemy si disponible
        self._alchemy_retry_at: float = 0.0             # cuándo reintentar Alchemy

    async def run(self):
        logging.info(
            f"[CHAIN] Iniciado | Exchange={_CTF_EXCHANGE[:10]}... | "
            f"Monitoreando {len(self._leaders)} wallets via WSS"
        )
        backoff = 1.0
        while True:
            # Cada 5 min re-intentar Alchemy si estamos en fallback
            import time
            if not self._use_alchemy and self._alchemy_wss and time.time() >= self._alchemy_retry_at:
                logging.info("[CHAIN] Reintentando Alchemy WSS (prioridad máxima)...")
                self._use_alchemy = True

            wss_url = self._alchemy_wss if self._use_alchemy else _PUBLICNODE_WSS
            try:
                await self._subscribe(wss_url)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if "429" in err_str and self._use_alchemy:
                    # Alchemy 429 -> fallback inmediato a PublicNode, reintentar en 5 min
                    logging.warning("[CHAIN] Alchemy 429 -> usando PublicNode (reintento Alchemy en 5 min)")
                    self._use_alchemy   = False
                    self._alchemy_retry_at = time.time() + 300
                    backoff = 1.0   # PublicNode conecta de inmediato
                else:
                    rpc_name = "Alchemy" if self._use_alchemy else "PublicNode"
                    logging.warning(f"[CHAIN] Reconectando en {min(backoff,30):.0f}s [{rpc_name}] — {e}")
                await asyncio.sleep(min(backoff, 30))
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
            raw = bytes.fromhex(data.lstrip("0x"))
            if len(raw) < 160:
                return

            maker_asset_id = int.from_bytes(raw[0:32],   "big")
            taker_asset_id = int.from_bytes(raw[32:64],  "big")
            maker_amount   = int.from_bytes(raw[64:96],  "big")
            taker_amount   = int.from_bytes(raw[96:128], "big")

            # BUY: maker paga USDC (assetId=0) y recibe CTF shares
            if maker_asset_id == _USDC_ASSET_ID and taker_asset_id != _USDC_ASSET_ID:
                token_id = str(taker_asset_id)
                if taker_amount == 0:
                    return
                price = maker_amount / taker_amount   # USDC per share (ambos 1e6)
            elif taker_asset_id == _USDC_ASSET_ID and maker_asset_id != _USDC_ASSET_ID:
                logging.debug(f"[CHAIN] {leader['name']} SELL — ignorado")
                return
            else:
                return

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
