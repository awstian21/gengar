"""
PolygonBlockMonitor
───────────────────
Monitoreo de bloques de Polygon via WebSocket (Alchemy prioritario, PublicNode fallback).

Principios clave:
  - Checkpoint al arrancar: guarda el bloque actual como START_BLOCK
  - Solo procesa bloques >= START_BLOCK (nunca reprocesa el pasado)
  - WebSocket en lugar de REST polling (latencia ~1s vs ~5s)
  - Reconexión automática con backoff exponencial
  - Expone: latest_block, latency_ms, is_healthy para el Kill Switch
"""

import asyncio
import json
import logging
import os
import time
from typing import Optional

import aiohttp
import websockets
from dotenv import load_dotenv

load_dotenv()

from core.config import CONFIG, derive_polygon_wss

# HTTP RPC: usa Ankr si disponible (funciona bien para REST)
# WSS primary:  dRPC — gratis, sin cuenta, ~65ms por bloque
# WSS fallback: PublicNode — gratis, sin cuenta, ~870ms por bloque
_PREMIUM_WSS  = derive_polygon_wss()   # vacío para Ankr, válido para Alchemy
_PREMIUM_REST = CONFIG.polygon_rpc_url  # Ankr HTTP funciona perfectamente

DRPC_WSS        = "wss://polygon.drpc.org"
PUBLICNODE_WSS  = "wss://polygon-bor-rpc.publicnode.com"
PUBLICNODE_REST = "https://polygon-bor-rpc.publicnode.com"

# Máx aceptable entre bloques: Polygon produce 1 bloque ~cada 2s
# Si no recibimos bloque en 10s algo está mal
BLOCK_TIMEOUT_S  = 10
KILL_LATENCY_MS  = 2000


class PolygonBlockMonitor:
    """
    Monitor en tiempo real de bloques de Polygon.
    Usa WebSocket para newHeads — nunca REST polling.
    """

    def __init__(self):
        self.start_block:   int   = 0
        self.latest_block:  int   = 0
        self.latency_ms:    float = 0.0
        self.last_block_ts: float = 0.0
        self._sub_id:       Optional[str] = None
        self._ready:        asyncio.Event = asyncio.Event()
        self._use_premium   = bool(_PREMIUM_WSS)
        self._alchemy_retry_at: float = 0.0

    # ── Bloque de inicio (checkpoint) ─────────────────────────
    async def _fetch_start_block(self) -> int:
        """REST: intenta premium (Ankr/Alchemy) primero, fallback PublicNode."""
        rest_url = _PREMIUM_REST if _PREMIUM_REST else PUBLICNODE_REST
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    rest_url,
                    json={"jsonrpc": "2.0", "method": "eth_blockNumber",
                          "params": [], "id": 1},
                    timeout=aiohttp.ClientTimeout(total=5)
                ) as r:
                    if r.status == 429:
                        raise Exception("429")
                    data = await r.json()
                    block = int(data["result"], 16)
            logging.info(
                f"[BLOCK MONITOR] Checkpoint via premium RPC: bloque #{block:,}"
            )
            return block   # ← fix: Alchemy success path must return
        except Exception:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    PUBLICNODE_REST,
                    json={"jsonrpc": "2.0", "method": "eth_blockNumber",
                          "params": [], "id": 1},
                    timeout=aiohttp.ClientTimeout(total=5)
                ) as r:
                    data = await r.json()
                    block = int(data["result"], 16)
                logging.info(
                    f"[BLOCK MONITOR] Checkpoint: bloque #{block:,} "
                    f"(solo procesaremos bloques >= #{block:,})"
                )
                return block

    # ── Suscripción WebSocket a newHeads ──────────────────────
    async def run(self):
        """
        Loop principal: suscribe a newHeads y mantiene reconexión.
        Nunca retorna (corre en background indefinidamente).
        """
        # Checkpoint de bloque de inicio
        try:
            self.start_block  = await self._fetch_start_block()
            self.latest_block = self.start_block
        except Exception as e:
            logging.error(f"[BLOCK MONITOR] No se pudo obtener bloque inicial: {e}")
            self.start_block = 0

        backoff = 1.0
        # Jerarquía WSS: Alchemy (si key) > dRPC (gratis, 65ms) > PublicNode (fallback)
        self._drpc_disabled_until: float = 0.0
        while True:
            if not self._use_premium and _PREMIUM_WSS and time.time() >= self._alchemy_retry_at:
                logging.info("[BLOCK MONITOR] Reintentando premium WSS...")
                self._use_premium = True

            if self._use_premium:
                wss_url = _PREMIUM_WSS
                rpc_name = "Alchemy"
            elif time.time() < self._drpc_disabled_until:
                wss_url  = PUBLICNODE_WSS
                rpc_name = "PublicNode"
            else:
                wss_url  = DRPC_WSS
                rpc_name = "dRPC"

            try:
                await self._subscribe(wss_url)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if ("429" in err_str or "401" in err_str or "403" in err_str) and self._use_premium:
                    reason = "429 rate-limit" if "429" in err_str else "401/403 auth"
                    logging.warning(f"[BLOCK MONITOR] Premium {reason} → dRPC fallback (5 min)")
                    self._use_premium      = False
                    self._alchemy_retry_at = time.time() + 300
                    backoff = 1.0
                elif rpc_name == "dRPC":
                    logging.warning(f"[BLOCK MONITOR] dRPC error → PublicNode fallback (5 min) — {e}")
                    self._drpc_disabled_until = time.time() + 300
                    backoff = 1.0
                else:
                    wait = min(backoff, 30)
                    logging.warning(f"[BLOCK MONITOR] Reconectando en {wait:.0f}s [{rpc_name}] — {e}")
                    await asyncio.sleep(wait)
                    backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str):
        async with websockets.connect(
            wss_url,
            ping_interval=20,
            ping_timeout=10,
        ) as ws:
            # Suscribirse a newHeads
            await ws.send(json.dumps({
                "jsonrpc": "2.0", "id": 1,
                "method":  "eth_subscribe",
                "params":  ["newHeads"]
            }))

            # Confirmar suscripción
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            resp = json.loads(raw)
            if "result" not in resp:
                raise ValueError(f"Suscripción fallida: {resp}")
            self._sub_id = resp["result"]
            logging.info(
                f"[BLOCK MONITOR] WebSocket conectado | "
                f"Sub ID: {self._sub_id} | "
                f"Checkpoint: #{self.start_block:,}"
            )
            self._ready.set()

            # Recibir bloques
            async for raw_msg in ws:
                t_received = time.time()
                try:
                    msg = json.loads(raw_msg)
                    await self._handle_block(msg, t_received)
                except (json.JSONDecodeError, KeyError, ValueError) as e:
                    logging.debug(f"[BLOCK MONITOR] Parse error: {e}")

    async def _handle_block(self, msg: dict, t_received: float):
        # Solo procesar notificaciones de suscripción
        if msg.get("method") != "eth_subscription":
            return

        result = msg.get("params", {}).get("result", {})
        block_num = int(result.get("number", "0x0"), 16)
        block_ts  = int(result.get("timestamp", "0x0"), 16)

        # ── FILTRO CRÍTICO: ignorar bloques del pasado ────────
        if block_num < self.start_block:
            logging.debug(
                f"[BLOCK MONITOR] Ignorando bloque pasado "
                f"#{block_num:,} < checkpoint #{self.start_block:,}"
            )
            return

        # Latencia = diferencia entre timestamp del bloque y recepción local.
        # Si la diferencia supera 10s es un batch de reconexión (no latencia real):
        # en ese caso, usar el delta entre bloques recibidos consecutivamente.
        raw_latency_ms = (t_received - block_ts) * 1000
        if self.last_block_ts > 0 and raw_latency_ms > 10_000:
            # Reconexión batch: calcular delta inter-bloque local (más real)
            latency_ms = (t_received - self.last_block_ts) * 1000
        else:
            latency_ms = raw_latency_ms

        # Guardar estado
        self.latest_block  = block_num
        self.latency_ms    = latency_ms
        self.last_block_ts = t_received

        status = "OK" if latency_ms < KILL_LATENCY_MS else "LENTO"
        if raw_latency_ms > 10_000:
            status = "RECONNECT"
        logging.info(
            f"[BLOCK] #{block_num:,} | "
            f"Latencia: {latency_ms:.0f}ms | {status}"
        )

        # Alerta si la latencia supera el umbral del kill switch
        if latency_ms > KILL_LATENCY_MS:
            logging.warning(
                f"[BLOCK MONITOR] Latencia alta: {latency_ms:.0f}ms > "
                f"{KILL_LATENCY_MS}ms — Kill Switch puede activarse"
            )

    # ── Propiedades para uso externo ──────────────────────────
    @property
    def is_healthy(self) -> bool:
        """True si recibimos un bloque en los últimos BLOCK_TIMEOUT_S."""
        if self.last_block_ts == 0:
            return False
        return (time.time() - self.last_block_ts) < BLOCK_TIMEOUT_S

    @property
    def blocks_since_start(self) -> int:
        """Cuántos bloques han pasado desde el arranque del bot."""
        return max(0, self.latest_block - self.start_block)

    async def wait_ready(self, timeout: float = 10.0):
        """Espera hasta que el primer bloque sea recibido."""
        await asyncio.wait_for(self._ready.wait(), timeout=timeout)


# Instancia global compartida entre módulos
block_monitor = PolygonBlockMonitor()
