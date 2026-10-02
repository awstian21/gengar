"""
WC Odds Tracker — rastrea historial de precios y genera señales de momentum.

Responsabilidades:
  - Suscribirse al CLOB WebSocket de Polymarket para precios en tiempo real
  - Mantener ventana deslizante de precios por token (últimas N observaciones)
  - Calcular indicadores: momentum, drift, volatilidad, support/resistance
  - Emitir WC_PRICE_SIGNAL cuando detecta patrón de entrada o reversión
  - Detectar "smart money flow": precio sube mientras se compra YES → convicción

Output evento WC_PRICE_SIGNAL:
  {
    "ts":         1234567890,
    "token_id":   "0xabc...",
    "title":      "France to win World Cup 2026?",
    "signal":     "BUY_YES" | "BUY_NO" | "WATCH" | "AVOID",
    "current":    0.72,
    "momentum":   0.04,    # cambio últimas 10 observaciones
    "drift_5m":   0.015,   # tendencia 5 minutos
    "volatility": 0.012,
    "support":    0.68,
    "confidence": 0.74,
    "reason":     "precio subiendo +4% en 5m con volumen creciente"
  }
"""
from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional

import aiohttp
import websockets

CLOB_URL    = "https://clob.polymarket.com"
CLOB_WS     = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
GAMMA_URL   = "https://gamma-api.polymarket.com"
TAG         = "[WC_ODDS]"

# Ventana de historial
WINDOW_SIZE     = 60    # últimas 60 observaciones de precio
MIN_WINDOW      = 10    # mínimo para calcular indicadores
POLL_INTERVAL_S = 30    # fallback REST polling si WS desconectado

# Umbrales de señal
MOMENTUM_BUY_THRESH   = 0.025   # +2.5% momentum → considerar BUY
MOMENTUM_SELL_THRESH  = -0.03   # -3.0% momentum → AVOID / BUY_NO
VOLATILITY_MAX        = 0.08    # >8% vol: mercado inestable, skip
CONFIDENCE_MIN        = 0.60    # confianza mínima para emitir señal

# Golden entry zones (basado en backtest Polymarket sports)
GOLDEN_YES_MIN = 0.55   # zona óptima de compra YES
GOLDEN_YES_MAX = 0.88   # por encima: near-certain (no vale la pena)
GOLDEN_NO_MIN  = 0.12   # zona óptima de compra NO (= 1-price_yes)
GOLDEN_NO_MAX  = 0.45


@dataclass
class PriceSignal:
    ts:         float
    token_id:   str
    title:      str
    signal:     str       # BUY_YES | BUY_NO | WATCH | AVOID
    current:    float
    momentum:   float
    drift_5m:   float
    volatility: float
    support:    float
    confidence: float
    reason:     str

    def to_dict(self) -> dict:
        return {
            "ts":         self.ts,
            "token_id":  self.token_id,
            "title":     self.title,
            "signal":    self.signal,
            "current":   round(self.current, 4),
            "momentum":  round(self.momentum, 4),
            "drift_5m":  round(self.drift_5m, 4),
            "volatility": round(self.volatility, 4),
            "support":   round(self.support, 4),
            "confidence": round(self.confidence, 3),
            "reason":    self.reason,
        }


class WCOddsTracker:
    def __init__(self, data_fetcher=None, event_bus=None):
        self._fetcher    = data_fetcher
        self._bus        = event_bus
        # token_id → deque of (timestamp, price) tuples
        self._history:   Dict[str, Deque] = {}
        self._titles:    Dict[str, str]   = {}
        self._last_sig:  Dict[str, float] = {}   # ts último signal por token
        self._cooldown_s = 300   # 5 min entre señales por token

    # ── Main loop ─────────────────────────────────────────────────────────────

    async def run(self):
        logging.info(f"{TAG} Iniciado | window={WINDOW_SIZE} | thresh={MOMENTUM_BUY_THRESH:.1%}")
        while True:
            try:
                await self._ws_loop()
            except Exception as e:
                logging.warning(f"{TAG} WS desconectado: {e} — fallback polling")
                await self._poll_loop()

    async def _ws_loop(self):
        """Suscripción WebSocket al CLOB para precios en tiempo real."""
        wc_markets = self._fetcher.get_markets() if self._fetcher else []
        if not wc_markets:
            logging.info(f"{TAG} Sin mercados WC aún — esperando fetcher...")
            await asyncio.sleep(60)
            return

        token_ids = [m.token_id for m in wc_markets if m.token_id][:50]
        for m in wc_markets:
            self._titles[m.token_id] = m.title

        async with websockets.connect(CLOB_WS, ping_interval=20) as ws:
            subscribe_msg = {
                "type": "subscribe",
                "channel": "price_change",
                "assets_ids": token_ids,
            }
            await ws.send(json.dumps(subscribe_msg))
            logging.info(f"{TAG} WS suscrito a {len(token_ids)} mercados WC")

            async for raw in ws:
                try:
                    msg = json.loads(raw)
                    await self._handle_ws_msg(msg)
                except Exception as e:
                    logging.debug(f"{TAG} Error msg WS: {e}")

    async def _poll_loop(self):
        """Fallback: REST polling si WebSocket no disponible."""
        async with aiohttp.ClientSession() as session:
            while True:
                wc_markets = self._fetcher.get_markets() if self._fetcher else []
                for market in wc_markets[:30]:
                    try:
                        price = await self._fetch_price(session, market.token_id)
                        if price is not None:
                            self._record_price(market.token_id, price)
                            self._titles[market.token_id] = market.title
                            await self._maybe_emit_signal(market.token_id)
                    except Exception:
                        pass
                await asyncio.sleep(POLL_INTERVAL_S)

    async def _handle_ws_msg(self, msg: dict):
        """Procesa mensaje del WebSocket CLOB."""
        # Formato: {"type": "price_change", "asset_id": "0x...", "price": "0.72"}
        if msg.get("type") not in ("price_change", "book"):
            return

        token_id = msg.get("asset_id", "") or msg.get("token_id", "")
        price_str = msg.get("price") or msg.get("yes") or msg.get("bid_price")
        if not token_id or price_str is None:
            return

        try:
            price = float(price_str)
            if 0.0 < price < 1.0:
                self._record_price(token_id, price)
                await self._maybe_emit_signal(token_id)
        except (ValueError, TypeError):
            pass

    def _record_price(self, token_id: str, price: float):
        if token_id not in self._history:
            self._history[token_id] = deque(maxlen=WINDOW_SIZE)
        self._history[token_id].append((time.time(), price))

    async def _maybe_emit_signal(self, token_id: str):
        hist = self._history.get(token_id)
        if not hist or len(hist) < MIN_WINDOW:
            return

        # Cooldown check
        last = self._last_sig.get(token_id, 0)
        if time.time() - last < self._cooldown_s:
            return

        sig = self._compute_signal(token_id, hist)
        if sig and sig.signal in ("BUY_YES", "BUY_NO"):
            self._last_sig[token_id] = time.time()
            logging.info(f"{TAG} {sig.signal} | {sig.title[:40]} | "
                         f"p={sig.current:.3f} mom={sig.momentum:+.3f} "
                         f"conf={sig.confidence:.0%}")
            if self._bus:
                await self._bus.publish("WC_PRICE_SIGNAL", sig.to_dict())

    def _compute_signal(self, token_id: str, hist: Deque) -> Optional[PriceSignal]:
        prices = [p for _, p in hist]
        times  = [t for t, _ in hist]

        current    = prices[-1]
        oldest     = prices[0]
        momentum   = current - oldest  # total change in window
        mid_idx    = len(prices) // 2
        drift_5m   = current - prices[mid_idx]  # 2nd half drift

        # Volatility: std of price changes
        changes = [abs(prices[i] - prices[i-1]) for i in range(1, len(prices))]
        volatility = statistics.stdev(changes) if len(changes) > 1 else 0.0

        # Support: minimum in last 2/3 of window
        recent = prices[len(prices)//3:]
        support = min(recent)

        # Skip if too volatile
        if volatility > VOLATILITY_MAX:
            return None

        # Determine signal
        in_golden_yes = GOLDEN_YES_MIN <= current <= GOLDEN_YES_MAX
        in_golden_no  = GOLDEN_NO_MIN <= (1 - current) <= GOLDEN_NO_MAX

        signal = "WATCH"
        reason = ""
        confidence = 0.5

        if momentum >= MOMENTUM_BUY_THRESH and in_golden_yes and drift_5m > 0:
            signal     = "BUY_YES"
            reason     = f"precio subiendo +{momentum:.1%} con drift positivo {drift_5m:+.3f}"
            confidence = min(0.95, 0.60 + momentum * 5 + (0.1 if in_golden_yes else 0))
        elif momentum <= MOMENTUM_SELL_THRESH and in_golden_no and drift_5m < 0:
            signal     = "BUY_NO"
            reason     = f"precio cayendo {momentum:.1%} — NO en golden zone {1-current:.2f}"
            confidence = min(0.90, 0.60 + abs(momentum) * 4)
        elif momentum > 0.05:
            signal     = "AVOID"  # ya subió mucho, tarde
            reason     = f"precio ya subió {momentum:.1%} — entrada tardía"
        else:
            return None  # no hay señal clara

        if confidence < CONFIDENCE_MIN:
            return None

        return PriceSignal(
            ts         = time.time(),
            token_id   = token_id,
            title      = self._titles.get(token_id, token_id[:16]),
            signal     = signal,
            current    = current,
            momentum   = momentum,
            drift_5m   = drift_5m,
            volatility = volatility,
            support    = support,
            confidence = confidence,
            reason     = reason,
        )

    async def _fetch_price(self, session: aiohttp.ClientSession, token_id: str) -> Optional[float]:
        try:
            url = f"{CLOB_URL}/last-trade-price"
            params = {"token_id": token_id}
            async with session.get(url, params=params,
                                   timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status == 200:
                    data = await r.json()
                    return float(data.get("price", 0)) or None
        except Exception:
            return None

    # ── Queries ───────────────────────────────────────────────────────────────

    def get_current_price(self, token_id: str) -> Optional[float]:
        hist = self._history.get(token_id)
        if hist:
            return hist[-1][1]
        return None

    def get_price_history(self, token_id: str, last_n: int = 20) -> List[tuple]:
        hist = self._history.get(token_id, deque())
        return list(hist)[-last_n:]

    def get_momentum(self, token_id: str) -> float:
        hist = self._history.get(token_id)
        if not hist or len(hist) < 2:
            return 0.0
        prices = [p for _, p in hist]
        return prices[-1] - prices[0]
