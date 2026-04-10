"""
Gas Oracle — Estimador de costo de gas en Polygon → USDC

Estrategia multi-fuente con caché TTL:
  1. RPC directo (eth_gasPrice) — fuente primaria, TTL 10s
  2. Polygonscan Gas API       — fallback, TTL 30s
  3. Precio MATIC/USDC         — CoinGecko simple API, TTL 60s

Uso:
    oracle = GasOracle(w3)
    cost = await oracle.estimate_usdc(gas_units=200_000)
    if cost > edge:
        abort_trade()
"""

import asyncio
import logging
import time
from typing import Optional

import aiohttp
from web3 import Web3


# Unidades de gas típicas por operación en Polymarket
GAS_UNITS = {
    "approve":         60_000,
    "buy_order":       80_000,
    "redeem":         200_000,
    "merge":          300_000,
    "atomic_dual_buy": 180_000,  # comprar YES + NO en un bloque (aprox)
}

_COINGECKO_URL = (
    "https://api.coingecko.com/api/v3/simple/price"
    "?ids=polygon-ecosystem-token&vs_currencies=usd"
)
_POLYGONSCAN_GAS_URL = (
    "https://api.polygonscan.com/api"
    "?module=gastracker&action=gasoracle"
)
# PublicNode REST fallback — free, no rate limits
_PUBLICNODE_REST = "https://polygon-bor-rpc.publicnode.com"


class GasOracle:
    """
    Calcula el costo real de gas en USDC para operaciones en Polygon.
    Thread-safe para uso en asyncio.
    """

    def __init__(self, w3: Web3, matic_price_fallback: float = 0.09):
        self._w3                = w3
        self._matic_fallback    = matic_price_fallback

        self._gas_price_gwei:   Optional[float] = None
        self._gas_price_ts:     float            = 0.0
        self._GAS_PRICE_TTL:    float            = 120.0  # 2 min TTL — Polygon gas is stable, saves RPC credits
        self._alchemy_gas_429_until: float       = 0.0    # backoff when Alchemy 429s gas price

        self._matic_price_usd:  Optional[float] = None
        self._matic_price_ts:   float            = 0.0
        self._MATIC_PRICE_TTL:  float            = 60.0   # segundos

        self._lock = asyncio.Lock()

    # ── API pública ───────────────────────────────────────────────────────────

    async def estimate_usdc(
        self,
        operation: str = "buy_order",
        gas_units: Optional[int] = None,
        priority_multiplier: float = 1.30,   # 30% sobre base para no quedar rezagado
    ) -> float:
        """
        Retorna el costo estimado en USDC de ejecutar `operation` en Polygon.

        Ejemplo:
            await oracle.estimate_usdc("redeem")  → 0.0035
        """
        units = gas_units or GAS_UNITS.get(operation, 150_000)

        async with self._lock:
            gwei       = await self._fetch_gas_price_gwei()
            matic_usd  = await self._fetch_matic_price()

        gas_matic = (gwei * priority_multiplier * units) * 1e-9
        cost_usdc = gas_matic * matic_usd

        logging.debug(
            f"[GAS] {operation}: {units:,} gas @ {gwei:.2f} Gwei "
            f"× {matic_usd:.4f} $/MATIC = ${cost_usdc:.5f}"
        )
        return cost_usdc

    async def is_cheap_enough(
        self, edge_usdc: float, operation: str = "buy_order"
    ) -> bool:
        """Retorna True si el edge cubre el costo de gas."""
        cost = await self.estimate_usdc(operation)
        if cost >= edge_usdc:
            logging.info(
                f"[GAS] Abortando: gas ${cost:.5f} ≥ edge ${edge_usdc:.5f}"
            )
        return cost < edge_usdc

    # ── Fetch gas price ───────────────────────────────────────────────────────

    async def _fetch_gas_price_gwei(self) -> float:
        now = time.monotonic()
        if (self._gas_price_gwei is not None and
                now - self._gas_price_ts < self._GAS_PRICE_TTL):
            return self._gas_price_gwei

        # Fuente primaria: Alchemy RPC (skip if rate-limited)
        if time.monotonic() >= self._alchemy_gas_429_until:
            try:
                loop      = asyncio.get_event_loop()
                gas_wei   = await loop.run_in_executor(None, lambda: self._w3.eth.gas_price)
                gwei      = gas_wei / 1e9
                self._gas_price_gwei = gwei
                self._gas_price_ts   = now
                return gwei
            except Exception as e:
                err = str(e)
                if "429" in err or "Too Many Requests" in err:
                    self._alchemy_gas_429_until = time.monotonic() + 300  # 5 min backoff
                    logging.debug(f"[GAS] Alchemy 429 → PublicNode fallback (5 min)")
                else:
                    logging.debug(f"[GAS] RPC gas_price error: {e}")

        # Fallback 1: PublicNode REST (free, no rate limits)
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(
                    _PUBLICNODE_REST,
                    json={"jsonrpc": "2.0", "method": "eth_gasPrice", "params": [], "id": 1},
                    timeout=aiohttp.ClientTimeout(total=5)
                ) as r:
                    data = await r.json()
            gwei = int(data["result"], 16) / 1e9
            self._gas_price_gwei = gwei
            self._gas_price_ts   = now
            return gwei
        except Exception as e:
            logging.debug(f"[GAS] PublicNode fallback error: {e}")

        # Fallback 2: Polygonscan
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    _POLYGONSCAN_GAS_URL,
                    timeout=aiohttp.ClientTimeout(total=5)
                ) as r:
                    data = await r.json()
            gwei = float(data["result"]["ProposeGasPrice"])
            self._gas_price_gwei = gwei
            self._gas_price_ts   = now
            return gwei
        except Exception as e:
            logging.debug(f"[GAS] Polygonscan fallback error: {e}")

        # Último recurso: asumir 50 Gwei (conservador en Polygon)
        return 50.0

    # ── Fetch MATIC price ─────────────────────────────────────────────────────

    async def _fetch_matic_price(self) -> float:
        now = time.monotonic()
        if (self._matic_price_usd is not None and
                now - self._matic_price_ts < self._MATIC_PRICE_TTL):
            return self._matic_price_usd

        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    _COINGECKO_URL,
                    timeout=aiohttp.ClientTimeout(total=6)
                ) as r:
                    data = await r.json()
            price = float(data["polygon-ecosystem-token"]["usd"])
            self._matic_price_usd = price
            self._matic_price_ts  = now
            return price
        except Exception as e:
            logging.warning(f"[GAS] MATIC price fetch error: {e}, usando fallback")
            return self._matic_fallback
