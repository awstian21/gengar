"""
PolygonBlockMonitor
───────────────────
Monitoreo de bloques de Polygon via WebSocket.

Jerarquía WSS (basada en producción real):
  PRIMARY:  PublicNode (mejor llegada medida desde Lima)
  UPGRADE:  Alchemy (~50ms, intento cada 30 min — free tier da 429 constantes)
  FALLBACK: dRPC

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

# Jerarquía WSS: Alchemy (~50ms) > dRPC (~65ms, gratis) > PublicNode (~870ms, gratis)
# HTTP checkpoint: Alchemy > Ankr fallback > PublicNode
_PREMIUM_WSS  = derive_polygon_wss()   # Alchemy WSS si URL es alchemy.com, vacío si no
_PREMIUM_REST = CONFIG.polygon_rpc_url  # Alchemy HTTP o Ankr según .env
_ANKR_REST    = os.environ.get("POLYGON_RPC_FALLBACK", "")  # Ankr como backup HTTP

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
        self.provider_name: str = "Desconectado"
        # PublicNode is primary; Alchemy remains an optional periodic upgrade.
        # Se mantiene _use_premium=False por defecto; Alchemy se intenta como upgrade
        # opcional cada 30 min. Si 429 → retry en 30 min (no en 5 min).
        self._use_premium   = False
        self._alchemy_retry_at: float = 0.0  # primer intento Alchemy: nunca (0 = no intentar)

    # ── Bloque de inicio (checkpoint) ─────────────────────────
    async def _fetch_start_block(self) -> int:
        """REST checkpoint: Alchemy → Ankr fallback → PublicNode."""
        candidates = [u for u in [_PREMIUM_REST, _ANKR_REST, PUBLICNODE_REST] if u]
        for i, url in enumerate(candidates):
            name = ["Alchemy", "Ankr", "PublicNode"][min(i, 2)]
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        url,
                        json={"jsonrpc": "2.0", "method": "eth_blockNumber",
                              "params": [], "id": 1},
                        timeout=aiohttp.ClientTimeout(total=5)
                    ) as r:
                        if r.status in (429, 401, 403):
                            raise Exception(f"HTTP {r.status}")
                        data = await r.json()
                        block = int(data["result"], 16)
                logging.info(f"[BLOCK MONITOR] Checkpoint via {name}: bloque #{block:,}")
                return block
            except Exception as e:
                logging.warning(f"[BLOCK MONITOR] {name} HTTP falló ({e}), probando siguiente...")
        raise Exception("Todos los HTTP RPC fallaron para checkpoint")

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
        # Jerarquía WSS real (basada en observación en producción):
        #   PRIMARY:  PublicNode (winner in the latest local arrival benchmark)
        #   UPGRADE:  Alchemy (~50ms, pero 429 constantes en free tier → no fiable)
        #   FALLBACK: dRPC
        #
        # Alchemy se intenta como "upgrade opcional" cada 30 min.
        # Si da 429 → retry en 30 min (no en 5 min como antes).
        self._publicnode_disabled_until: float = 0.0
        # Primer intento Alchemy: en 30 min (no al arrancar — dRPC es suficiente)
        if _PREMIUM_WSS and self._alchemy_retry_at == 0.0:
            self._alchemy_retry_at = time.time() + 1800  # intentar Alchemy en 30 min

        while True:
            # Intentar upgrade a Alchemy si ha pasado suficiente tiempo
            if _PREMIUM_WSS and not self._use_premium and time.time() >= self._alchemy_retry_at:
                logging.info("[BLOCK MONITOR] Intentando upgrade a Alchemy WSS...")
                self._use_premium = True

            if self._use_premium:
                wss_url  = _PREMIUM_WSS
                rpc_name = "Alchemy"
            elif time.time() < self._publicnode_disabled_until:
                wss_url  = DRPC_WSS
                rpc_name = "dRPC"
            else:
                wss_url  = PUBLICNODE_WSS
                rpc_name = "PublicNode"

            try:
                await self._subscribe(wss_url, rpc_name)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if ("429" in err_str or "401" in err_str or "403" in err_str) and self._use_premium:
                    reason = "429 rate-limit" if "429" in err_str else "401/403 auth"
                    logging.warning(f"[BLOCK MONITOR] Alchemy {reason} → dRPC (retry Alchemy en 30 min)")
                    self._use_premium      = False
                    self._alchemy_retry_at = time.time() + 1800  # 30 min, no 5 min
                    backoff = 1.0
                elif rpc_name == "PublicNode":
                    is_ratelimit = "429" in str(e)
                    backoff_s    = 120 if is_ratelimit else 30
                    reason       = "429 rate-limit" if is_ratelimit else "error transitorio"
                    logging.warning(f"[BLOCK MONITOR] PublicNode {reason} → dRPC fallback ({backoff_s}s) — {e}")
                    self._publicnode_disabled_until = time.time() + backoff_s
                    backoff = 1.0
                else:
                    wait = min(backoff, 30)
                    logging.warning(f"[BLOCK MONITOR] Reconectando en {wait:.0f}s [{rpc_name}] — {e}")
                    await asyncio.sleep(wait)
                    backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str, rpc_name: str):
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
            self.provider_name = rpc_name
            logging.info(
                f"[BLOCK MONITOR] WebSocket conectado | "
                f"Sub ID: {self._sub_id} | "
                f"Checkpoint: #{self.start_block:,}"
            )
            self._ready.set()

            # Recibir bloques
            # Nota: _handle_block es microsegundos (lookup + asignación), await es correcto.
            # create_task fue considerado pero introduce excepciones silenciosas sin beneficio
            # real (el bloqueo medido viene del provider, no del procesamiento local).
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
            latency_ms = max(0.0, raw_latency_ms)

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
