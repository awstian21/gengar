"""
MemoryAgent — agente de memoria y contexto centralizado.

Fuentes de precio (3 capas, de menor a mayor latencia):
  1. Binance WS kline_1s  → precio CEX de referencia
  2. Chainlink RTDS WS    → precio oracle que RESUELVE el mercado
  3. Polymarket CLOB WS   → precio del mercado (lo que compramos)

Lag signal:
  lat_dir_norm = (bn - cl) / cl × bn_return_1s
  Cuando bn > cl y subiendo → UP gana (oracle aún no captura el movimiento)

Contexto de wallets:
  Cargado desde data/ (CSVs de collectmarkets2) al arrancar.
  Si no hay data.tar/data/, funciona con contexto vacío.
"""

import asyncio
import csv
import io
import json
import logging
import math
import tarfile
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import aiohttp
import websockets

from .base_agent import BaseAgent

log = logging.getLogger("agent.memory")

# ── Constantes ────────────────────────────────────────────────────────────────

DATA_DIR = Path("data")  # output de collectmarkets2 / data.tar contents

# Staleness threshold: si la fuente no se actualiza en 5s, está stale
STALE_THRESHOLD_S = 5.0

# Temporal boost window: últimos 240s antes del cierre reciben Kelly más alto
TEMPORAL_BOOST_S = 240

# URLs públicas — sin credenciales
_BINANCE_WS_URL    = "wss://stream.binance.com:9443/ws/btcusdt@kline_1s"
_POLYMARKET_RTDS   = "wss://ws-subscriptions-clob.polymarket.com/ws/"
_GAMMA_EVENTS_URL  = "https://gamma-api.polymarket.com/events"

# Backoff limits para reconexión WS
_BACKOFF_MIN_S = 1.0
_BACKOFF_MAX_S = 60.0


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class PriceSource:
    name:       str
    price:      float = 0.0
    updated_at: float = 0.0
    history:    deque = field(default_factory=lambda: deque(maxlen=35))

    @property
    def is_fresh(self) -> bool:
        return (time.time() - self.updated_at) < STALE_THRESHOLD_S

    @property
    def return_1s(self) -> float:
        """Retorno de 1 segundo para cálculo de lag."""
        if len(self.history) < 2:
            return 0.0
        p_now = self.history[-1][1]
        p_1s_ago = next(
            (p for t, p in reversed(list(self.history)) if time.time() - t >= 1.0),
            None,
        )
        if p_1s_ago is None or p_1s_ago == 0:
            return 0.0
        return (p_now - p_1s_ago) / p_1s_ago


@dataclass
class LagSignal:
    """
    Señal de lag entre Binance y el oracle Chainlink.

    Formula (de polyrec):
      lat_dir = (bn_price - cl_price) / cl_price × bn_return_1s

    Positivo → BN por encima del oracle y subiendo → lado UP gana
    Negativo → BN por debajo del oracle o cayendo → lado DOWN gana
    """
    asset:        str
    lat_dir:      float   # métrica de lag directo
    lat_dir_norm: float   # versión normalizada
    direction:    str     # "UP", "DOWN", o "NEUTRAL"
    confidence:   float   # 0..1
    bn_price:     float
    cl_price:     float
    computed_at:  float = field(default_factory=time.time)

    @property
    def is_fresh(self) -> bool:
        return (time.time() - self.computed_at) < STALE_THRESHOLD_S


@dataclass
class WalletContext:
    address:        str
    total_trades:   int          = 0
    win_rate:       float        = 0.5
    avg_size:       float        = 0.0
    avg_price:      float        = 0.0
    tokens_traded:  List[str]    = field(default_factory=list)
    last_active:    float        = 0.0

    @property
    def p_fill_boost(self) -> float:
        """
        Multiplicador para p_fill en Kelly basado en historial.
        Win rate > 60% → boost hasta 1.25×
        Win rate < 40% → penalty hasta 0.75×
        Mínimo 20 trades para aplicar boost.
        """
        if self.total_trades < 20:
            return 1.0
        deviation = self.win_rate - 0.50
        return max(0.75, min(1.25, 1.0 + deviation * 1.25))


# ── MemoryAgent ───────────────────────────────────────────────────────────────

class MemoryAgent(BaseAgent):
    """
    Agente de memoria y contexto centralizado.

    Arranca tres feeds en paralelo:
      1. Binance kline_1s WS — precio CEX
      2. Chainlink RTDS WS (con fallback a REST polling) — precio oracle
      3. Loop de cómputo de lag cada 0.5s

    También carga historial de wallets desde data/ al arrancar.
    """

    def __init__(self):
        super().__init__("MEMORY")

        # Fuentes de precio por asset (key = símbolo normalizado, ej. "btcusdt")
        self._binance:    Dict[str, PriceSource] = {}
        self._chainlink:  Dict[str, PriceSource] = {}
        self._polymarket: Dict[str, float]       = {}

        # Lag signals computados
        self._lag: Dict[str, LagSignal] = {}

        # Contexto de wallets cargado desde data/
        self._wallets: Dict[str, WalletContext] = {}

        # Tokens vistos por periodo (para detectar sobreexposición)
        self._period_tokens: Dict[int, set] = defaultdict(set)

        self._lock  = asyncio.Lock()
        self._ready = asyncio.Event()

    # ── _run: orquesta todos los sub-loops ────────────────────

    async def _run(self):
        await asyncio.gather(
            self._load_historical_data(),
            self._binance_ws_loop(),
            self._chainlink_rtds_loop(),
            self._lag_compute_loop(),
        )

    # ── Carga de datos históricos ──────────────────────────────

    async def _load_historical_data(self):
        """
        1. Si existe data.tar, lo extrae a DATA_DIR.
        2. Escanea DATA_DIR en busca de CSVs.
        3. Construye WalletContext por proxyWallet.
        4. Marca el evento _ready al terminar (con o sin datos).
        """
        # Intentar extraer data.tar si existe
        tar_path = Path("data.tar")
        if tar_path.exists():
            try:
                log.info("[MEMORY] Extrayendo data.tar...")
                with tarfile.open(tar_path, "r:*") as tf:
                    tf.extractall(path=DATA_DIR)
                log.info(f"[MEMORY] data.tar extraído en {DATA_DIR}/")
            except Exception as exc:
                log.warning(f"[MEMORY] No se pudo extraer data.tar: {exc}")
        else:
            log.info("[MEMORY] No se encontró data.tar — continuando sin historial")

        # Escanear CSVs
        if not DATA_DIR.exists():
            log.info("[MEMORY] Directorio data/ no existe — contexto de wallets vacío")
            self._ready.set()
            return

        csv_files = list(DATA_DIR.glob("**/*.csv"))
        if not csv_files:
            log.info("[MEMORY] No se encontraron CSVs en data/ — contexto vacío")
            self._ready.set()
            return

        # Acumuladores temporales para calcular win_rate correctamente
        # Estructura: wallet → {"trades": [(side, price, asset, size, ts), ...]}
        raw: Dict[str, dict] = {}

        total_rows = 0
        for csv_path in csv_files:
            try:
                with open(csv_path, newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        total_rows += 1
                        wallet = row.get("proxyWallet", "").strip()
                        if not wallet:
                            continue

                        if wallet not in raw:
                            raw[wallet] = {
                                "trades":     [],
                                "total_size": 0.0,
                                "total_price_size": 0.0,
                            }

                        try:
                            ts    = float(row.get("timestamp", 0) or 0)
                            side  = row.get("side", "").upper()
                            asset = row.get("asset", "").lower().strip()
                            price = float(row.get("price", 0) or 0)
                            size  = float(row.get("usdcSize", 0) or 0)
                            token = row.get("transactionHash", "").strip()
                        except (ValueError, TypeError):
                            continue

                        raw[wallet]["trades"].append({
                            "ts": ts, "side": side, "asset": asset,
                            "price": price, "size": size, "token": token,
                        })
                        raw[wallet]["total_size"]        += size
                        raw[wallet]["total_price_size"]  += price * size

            except Exception as exc:
                log.warning(f"[MEMORY] Error leyendo {csv_path.name}: {exc}")

        # Construir WalletContext por wallet
        async with self._lock:
            for wallet, data in raw.items():
                trades      = data["trades"]
                total_size  = data["total_size"]
                total_ps    = data["total_price_size"]
                n           = len(trades)
                if n == 0:
                    continue

                # Win rate: trades BUY donde el precio de compra era cercano a 0
                # y el mercado resolvió a 1.0 (precio > 0.95 = win aproximado)
                # Con datos de historial puro asumimos win en BUY con precio < 0.5
                # (compraron el lado que ganó, heurística conservadora)
                buy_trades   = [t for t in trades if t["side"] == "BUY"]
                wins         = [t for t in buy_trades if t["price"] < 0.5]
                win_rate     = len(wins) / len(buy_trades) if buy_trades else 0.5
                avg_size     = total_size / n if n > 0 else 0.0
                avg_price    = total_ps / total_size if total_size > 0 else 0.0
                last_active  = max((t["ts"] for t in trades), default=0.0)
                tokens       = list({t["token"] for t in trades if t["token"]})

                self._wallets[wallet] = WalletContext(
                    address       = wallet,
                    total_trades  = n,
                    win_rate      = win_rate,
                    avg_size      = avg_size,
                    avg_price     = avg_price,
                    tokens_traded = tokens,
                    last_active   = last_active,
                )

        wallet_count = len(self._wallets)
        log.info(
            f"[MEMORY] Historial cargado: {wallet_count} wallets, "
            f"{total_rows} filas procesadas de {len(csv_files)} archivo(s)"
        )
        self._ready.set()

    # ── Binance WebSocket kline_1s ─────────────────────────────

    async def _binance_ws_loop(self):
        """
        Conecta a Binance WS stream kline_1s para BTC.
        Reconexión automática con backoff exponencial.
        """
        # Inicializar fuente
        async with self._lock:
            self._binance["btcusdt"] = PriceSource(name="binance")

        backoff = _BACKOFF_MIN_S
        while self._running:
            try:
                await self._binance_ws_connect()
                backoff = _BACKOFF_MIN_S  # reset en conexión exitosa
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning(
                    f"[MEMORY] Binance WS desconectado: {exc} — "
                    f"reconectando en {backoff:.0f}s"
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, _BACKOFF_MAX_S)

    async def _binance_ws_connect(self):
        async with websockets.connect(
            _BINANCE_WS_URL,
            ping_interval=20,
            ping_timeout=10,
            open_timeout=10,
        ) as ws:
            log.info("[MEMORY] Binance WS conectado")
            async for raw in ws:
                if not self._running:
                    break
                try:
                    msg = json.loads(raw)
                    # kline message: {"k": {"c": "close_price", "x": bool}}
                    k = msg.get("k", {})
                    close_price = float(k.get("c", 0))
                    if close_price <= 0:
                        continue
                    now = time.time()
                    src = self._binance["btcusdt"]
                    src.price      = close_price
                    src.updated_at = now
                    src.history.append((now, close_price))
                    log.debug(f"[MEMORY] Binance BTC={close_price:.2f}")
                    self.heartbeat()
                except (json.JSONDecodeError, KeyError, ValueError) as exc:
                    log.debug(f"[MEMORY] Binance parse error: {exc}")

    # ── Chainlink RTDS WebSocket (con fallback REST) ───────────

    async def _chainlink_rtds_loop(self):
        """
        Intenta conectar al WebSocket RTDS de Polymarket para obtener
        precios del oracle Chainlink. Si falla persistentemente, cae
        al polling REST de gamma-api.polymarket.com.
        """
        # Inicializar fuente
        async with self._lock:
            self._chainlink["btcusdt"] = PriceSource(name="chainlink")

        ws_failures = 0
        backoff     = _BACKOFF_MIN_S

        while self._running:
            if ws_failures < 5:
                # Intentar WS primero
                try:
                    await self._rtds_ws_connect()
                    ws_failures = 0
                    backoff     = _BACKOFF_MIN_S
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    ws_failures += 1
                    log.warning(
                        f"[MEMORY] RTDS WS fallo #{ws_failures}: {exc} — "
                        f"reconectando en {backoff:.0f}s"
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, _BACKOFF_MAX_S)
            else:
                # Fallback a REST polling
                log.info(
                    "[MEMORY] Demasiados fallos WS — usando REST polling "
                    "para precios Chainlink"
                )
                try:
                    await self._chainlink_rest_loop()
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    log.warning(f"[MEMORY] REST polling error: {exc}")
                    await asyncio.sleep(10)
                # Reintentar WS después de un ciclo REST prolongado
                ws_failures = 0
                backoff     = _BACKOFF_MIN_S

    async def _rtds_ws_connect(self):
        """
        Conecta al WebSocket de RTDS de Polymarket.
        Suscribe a price_change para obtener precios de assets.
        """
        async with websockets.connect(
            _POLYMARKET_RTDS,
            ping_interval=20,
            ping_timeout=10,
            open_timeout=10,
        ) as ws:
            # Suscribir a cambios de precio del oracle
            sub_msg = json.dumps({
                "auth":       {},
                "type":       "price_change",
                "assets_ids": [],
            })
            await ws.send(sub_msg)
            log.info("[MEMORY] RTDS WS conectado — esperando precios Chainlink")

            async for raw in ws:
                if not self._running:
                    break
                try:
                    msg = json.loads(raw)
                    await self._parse_rtds_message(msg)
                    self.heartbeat()
                except (json.JSONDecodeError, KeyError, ValueError) as exc:
                    log.debug(f"[MEMORY] RTDS parse error: {exc}")

    async def _parse_rtds_message(self, msg: dict):
        """
        Parsea mensajes RTDS. El formato puede variar; intentamos
        múltiples variantes conocidas del protocolo Polymarket.
        """
        event_type = msg.get("event_type") or msg.get("type", "")

        # Variante 1: precio de asset con event_type == "price_change"
        if event_type in ("price_change", "price"):
            asset_id = msg.get("asset_id") or msg.get("token_id", "")
            price    = msg.get("price") or msg.get("outcome_price")
            if asset_id and price is not None:
                try:
                    p = float(price)
                    # RTDS precios de Polymarket son 0-1 (probabilidades)
                    # Para Chainlink BTC usamos otra señal: buscamos mensajes
                    # con "market" data que incluya referencePrice
                    now = time.time()
                    # Guardar como precio de chainlink si tiene referencePrice
                    ref_price = msg.get("referencePrice") or msg.get("reference_price")
                    if ref_price:
                        rp = float(ref_price)
                        src = self._chainlink["btcusdt"]
                        src.price      = rp
                        src.updated_at = now
                        src.history.append((now, rp))
                        log.debug(f"[MEMORY] Chainlink BTC={rp:.2f} (RTDS)")
                    return
                except (TypeError, ValueError):
                    pass

        # Variante 2: mensaje de tipo "oracle" o "resolution"
        if event_type in ("oracle", "resolution", "chainlink"):
            price = msg.get("price") or msg.get("value")
            if price:
                try:
                    p   = float(price)
                    now = time.time()
                    src = self._chainlink["btcusdt"]
                    src.price      = p
                    src.updated_at = now
                    src.history.append((now, p))
                    log.debug(f"[MEMORY] Chainlink BTC={p:.2f} (oracle msg)")
                except (TypeError, ValueError):
                    pass

        # Variante 3: array de updates
        updates = msg.get("updates") or msg.get("prices") or []
        if isinstance(updates, list):
            for item in updates:
                if not isinstance(item, dict):
                    continue
                ref_price = item.get("referencePrice") or item.get("oraclePrice")
                if ref_price:
                    try:
                        rp  = float(ref_price)
                        now = time.time()
                        src = self._chainlink["btcusdt"]
                        src.price      = rp
                        src.updated_at = now
                        src.history.append((now, rp))
                        log.debug(f"[MEMORY] Chainlink BTC={rp:.2f} (batch)")
                    except (TypeError, ValueError):
                        pass

    async def _chainlink_rest_loop(self):
        """
        Fallback: polling REST a gamma-api.polymarket.com cada 3s.
        Busca eventos de BTC y extrae el referencePrice del Chainlink oracle.
        """
        log.info("[MEMORY] Iniciando fallback REST polling para Chainlink BTC")
        async with aiohttp.ClientSession() as session:
            while self._running:
                try:
                    # Buscar mercados de BTC activos
                    params = {"slug": "btc", "active": "true", "limit": "5"}
                    async with session.get(
                        _GAMMA_EVENTS_URL,
                        params=params,
                        timeout=aiohttp.ClientTimeout(total=5),
                    ) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            await self._parse_gamma_events(data)
                except aiohttp.ClientError as exc:
                    log.debug(f"[MEMORY] REST poll error: {exc}")
                except Exception as exc:
                    log.warning(f"[MEMORY] REST poll inesperado: {exc}")

                await asyncio.sleep(3.0)

    async def _parse_gamma_events(self, events):
        """
        Extrae precios de oracle desde respuesta de gamma-api /events.
        El campo outcomePrices contiene probabilidades [up, down].
        El campo referencePrice contiene el precio del activo subyacente.
        """
        if not isinstance(events, list):
            events = [events] if isinstance(events, dict) else []

        for event in events:
            if not isinstance(event, dict):
                continue

            # Precio de referencia del oracle (precio real del activo)
            ref_price = (
                event.get("referencePrice")
                or event.get("reference_price")
                or event.get("oraclePrice")
            )
            if ref_price is not None:
                try:
                    rp  = float(ref_price)
                    now = time.time()
                    src = self._chainlink["btcusdt"]
                    src.price      = rp
                    src.updated_at = now
                    src.history.append((now, rp))
                    log.debug(f"[MEMORY] Chainlink BTC={rp:.2f} (REST)")
                    return
                except (TypeError, ValueError):
                    pass

            # Intentar desde mercados hijos
            markets = event.get("markets") or []
            for market in markets:
                if not isinstance(market, dict):
                    continue
                ref = market.get("referencePrice") or market.get("oraclePrice")
                if ref:
                    try:
                        rp  = float(ref)
                        now = time.time()
                        src = self._chainlink["btcusdt"]
                        src.price      = rp
                        src.updated_at = now
                        src.history.append((now, rp))
                        log.debug(f"[MEMORY] Chainlink BTC={rp:.2f} (market REST)")
                        return
                    except (TypeError, ValueError):
                        pass

    # ── Lag compute loop ───────────────────────────────────────

    async def _lag_compute_loop(self):
        """
        Corre cada 0.5s. Calcula lat_dir_norm para cada asset
        donde tengamos ambas fuentes frescas.
        """
        while self._running:
            await asyncio.sleep(0.5)
            try:
                await self._compute_lag_signals()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.debug(f"[MEMORY] Lag compute error: {exc}")

    async def _compute_lag_signals(self):
        async with self._lock:
            assets = set(self._binance.keys()) & set(self._chainlink.keys())

        for asset in assets:
            async with self._lock:
                bn_src = self._binance.get(asset)
                cl_src = self._chainlink.get(asset)

            if not bn_src or not cl_src:
                continue
            if not bn_src.is_fresh or not cl_src.is_fresh:
                continue
            if cl_src.price <= 0:
                continue

            bn_price      = bn_src.price
            cl_price      = cl_src.price
            bn_return_1s  = bn_src.return_1s

            # lat_dir_norm = (bn - cl) / cl × bn_return_1s
            lat_dir_raw  = (bn_price - cl_price) / max(cl_price, 0.001)
            lat_dir_norm = lat_dir_raw * bn_return_1s

            if lat_dir_norm > 0.0001:
                direction = "UP"
            elif lat_dir_norm < -0.0001:
                direction = "DOWN"
            else:
                direction = "NEUTRAL"

            # Confianza escalada a 0..1 (threshold 0.001 = confianza máxima)
            confidence = min(1.0, abs(lat_dir_norm) / 0.001)

            signal = LagSignal(
                asset        = asset,
                lat_dir      = lat_dir_raw,
                lat_dir_norm = lat_dir_norm,
                direction    = direction,
                confidence   = confidence,
                bn_price     = bn_price,
                cl_price     = cl_price,
                computed_at  = time.time(),
            )

            async with self._lock:
                self._lag[asset] = signal

            log.debug(
                f"[MEMORY] Lag {asset}: {direction} "
                f"norm={lat_dir_norm:.6f} conf={confidence:.3f} "
                f"bn={bn_price:.2f} cl={cl_price:.2f}"
            )

    # ── Métodos públicos de consulta ───────────────────────────

    async def get_lag_signal(self, asset: str) -> Optional[LagSignal]:
        """Devuelve el lag signal más reciente para el asset, o None si no hay."""
        async with self._lock:
            sig = self._lag.get(asset.lower())
        if sig and sig.is_fresh:
            return sig
        return None

    async def get_wallet_context(self, address: str) -> Optional[WalletContext]:
        """Devuelve el WalletContext para una wallet, o None si no está en historial."""
        async with self._lock:
            return self._wallets.get(address)

    async def get_leader_p_fill_boost(self, address: str) -> float:
        """
        Retorna el multiplicador p_fill_boost para una wallet líder.
        1.0 si la wallet no tiene historial suficiente.
        """
        ctx = await self.get_wallet_context(address)
        if ctx is None:
            return 1.0
        return ctx.p_fill_boost

    async def are_sources_fresh(self, asset: str) -> bool:
        """
        True solo si AMBAS fuentes (Binance y Chainlink) están frescas
        para el asset solicitado.
        """
        key = asset.lower()
        async with self._lock:
            bn = self._binance.get(key)
            cl = self._chainlink.get(key)
        if bn is None or cl is None:
            return False
        return bn.is_fresh and cl.is_fresh

    async def get_temporal_boost(self, seconds_to_expiry: float) -> float:
        """
        Boost temporal de Kelly para mercados próximos a cerrar.
        Basado en el patrón de 4coinsbot.

        < 120s → 1.5×
        < 240s → 1.2×
        else   → 1.0×
        """
        if seconds_to_expiry < 120:
            return 1.5
        if seconds_to_expiry < TEMPORAL_BOOST_S:
            return 1.2
        return 1.0

    async def record_trade(
        self,
        token_id: str,
        wallet:   str,
        won:      bool,
        size:     float,
        price:    float,
    ):
        """
        Actualiza el WalletContext en memoria con el resultado de un trade.
        No persiste a disco — solo afecta la sesión actual.
        """
        async with self._lock:
            ctx = self._wallets.get(wallet)
            if ctx is None:
                ctx = WalletContext(address=wallet)
                self._wallets[wallet] = ctx

            # Actualizar acumuladores
            n               = ctx.total_trades
            old_win_rate    = ctx.win_rate
            old_avg_size    = ctx.avg_size
            old_avg_price   = ctx.avg_price

            ctx.total_trades += 1
            new_n            = ctx.total_trades

            # Running average
            ctx.avg_size  = (old_avg_size  * n + size)  / new_n
            ctx.avg_price = (old_avg_price * n + price) / new_n

            # Running win rate (solo actualizamos si el trade terminó)
            wins_before  = round(old_win_rate * n)
            wins_now     = wins_before + (1 if won else 0)
            ctx.win_rate = wins_now / new_n

            ctx.last_active = time.time()
            if token_id and token_id not in ctx.tokens_traded:
                ctx.tokens_traded.append(token_id)

        log.info(
            f"[MEMORY] Trade registrado: wallet={wallet[:8]}... "
            f"won={won} size=${size:.2f} price={price:.3f} "
            f"total_trades={ctx.total_trades} win_rate={ctx.win_rate:.2%}"
        )

    async def wait_ready(self, timeout: float = 30.0):
        """
        Espera hasta que los datos históricos hayan sido cargados.
        Lanza asyncio.TimeoutError si supera el timeout.
        """
        await asyncio.wait_for(self._ready.wait(), timeout=timeout)

    # ── Métricas ───────────────────────────────────────────────

    @property
    def metrics(self) -> dict:
        """
        Snapshot de estado actual del MemoryAgent.
        Thread-safe para lectura (sin lock — solo lectura de primitivos).
        """
        bn_prices = {
            asset: src.price
            for asset, src in self._binance.items()
        }
        cl_prices = {
            asset: src.price
            for asset, src in self._chainlink.items()
        }
        lag_info = {
            asset: {
                "direction":    sig.direction,
                "confidence":   sig.confidence,
                "lat_dir_norm": sig.lat_dir_norm,
                "fresh":        sig.is_fresh,
            }
            for asset, sig in self._lag.items()
        }
        freshness = {
            asset: {
                "binance_fresh":    self._binance.get(asset, PriceSource("")).is_fresh,
                "chainlink_fresh":  self._chainlink.get(asset, PriceSource("")).is_fresh,
            }
            for asset in set(self._binance) | set(self._chainlink)
        }
        return {
            "binance_prices":   bn_prices,
            "chainlink_prices": cl_prices,
            "lag_signals":      lag_info,
            "wallet_count":     len(self._wallets),
            "data_freshness":   freshness,
            "ready":            self._ready.is_set(),
        }
