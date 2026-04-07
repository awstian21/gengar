"""
micro_timing.py — Binance aggTrade stream → synthetic 5s candles → RSI/StochRSI signals.
"""
import asyncio
import json
import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Awaitable

import pandas as pd
import websockets

WSS_BINANCE    = "wss://fstream.binance.com/ws/btcusdt@aggTrade"
CANDLE_SECONDS = 5
MIN_CANDLES    = 20   # warmup candles before signals are valid
MAX_CANDLES    = 50   # rolling window size

@dataclass
class Signal:
    direction: str   # "UP", "DOWN", "NONE"
    rsi: float
    stoch_k: float
    stoch_d: float
    price: float
    timestamp: float
    vol_ratio: float = 1.0   # current vol / avg vol (confirmación de momentum)

SignalCallback = Callable[[Signal], Awaitable[None]]

class MicroTiming:
    def __init__(self):
        self._candles: deque[dict] = deque(maxlen=MAX_CANDLES)
        self._current_bucket: int = 0
        self._bucket_ticks: list[dict] = []
        self._last_signal_ts: float = 0.0

    async def run(self, on_signal: SignalCallback) -> None:
        logging.info("[TIMING] Iniciado — conectando a Binance aggTrade")
        backoff = 1.0
        while True:
            try:
                await self._connect(on_signal)
                backoff = 1.0
            except Exception as e:
                logging.warning(f"[TIMING] Reconectando en {backoff:.0f}s — {e}")
                await asyncio.sleep(min(backoff, 30))
                backoff = min(backoff * 2, 30)

    async def _connect(self, on_signal: SignalCallback) -> None:
        async with websockets.connect(
            WSS_BINANCE,
            ping_interval=20,
            ping_timeout=10,
        ) as ws:
            logging.info("[TIMING] Conectado a Binance aggTrade")
            async for raw in ws:
                try:
                    tick = json.loads(raw)
                    if tick.get("e") != "aggTrade":
                        continue
                    await self._process_tick(tick, on_signal)
                except Exception as e:
                    logging.debug(f"[TIMING] tick error: {e}")

    async def _process_tick(self, tick: dict, on_signal: SignalCallback) -> None:
        price = float(tick["p"])
        qty   = float(tick["q"])
        ts_ms = int(tick["T"])
        bucket = ts_ms // (CANDLE_SECONDS * 1000)

        if bucket != self._current_bucket:
            # Close previous bucket → new candle
            if self._bucket_ticks:
                candle = self._build_candle(self._bucket_ticks)
                if candle:
                    self._candles.append(candle)
                    # Emit signal every new candle if warmed up
                    if len(self._candles) >= MIN_CANDLES:
                        sig = self._compute_signal()
                        if sig.direction != "NONE":
                            await on_signal(sig)
            self._current_bucket = bucket
            self._bucket_ticks = []

        self._bucket_ticks.append({"p": price, "q": qty, "T": ts_ms})

    def _build_candle(self, ticks: list[dict]) -> dict | None:
        if not ticks:
            return None
        prices = [t["p"] for t in ticks]
        return {
            "open":  prices[0],
            "high":  max(prices),
            "low":   min(prices),
            "close": prices[-1],
            "vol":   sum(t["q"] for t in ticks),
            "ts":    ticks[-1]["T"] / 1000,
        }

    @staticmethod
    def _rsi(closes: pd.Series, length: int = 14) -> pd.Series:
        delta = closes.diff()
        gain  = delta.clip(lower=0)
        loss  = (-delta).clip(lower=0)
        avg_g = gain.ewm(alpha=1.0 / length, min_periods=length, adjust=False).mean()
        avg_l = loss.ewm(alpha=1.0 / length, min_periods=length, adjust=False).mean()
        rs    = avg_g / avg_l.replace(0, float("nan"))
        return 100.0 - (100.0 / (1.0 + rs))

    @staticmethod
    def _stochrsi(closes: pd.Series, length: int = 14, rsi_length: int = 14,
                  k: int = 3, d: int = 3) -> tuple[pd.Series, pd.Series]:
        rsi_vals = MicroTiming._rsi(closes, rsi_length)
        rsi_min  = rsi_vals.rolling(length).min()
        rsi_max  = rsi_vals.rolling(length).max()
        stoch    = (rsi_vals - rsi_min) / (rsi_max - rsi_min).replace(0, float("nan")) * 100.0
        k_line   = stoch.rolling(k).mean()
        d_line   = k_line.rolling(d).mean()
        return k_line, d_line

    def _compute_signal(self) -> Signal:
        closes  = pd.Series([c["close"] for c in self._candles])
        volumes = pd.Series([c["vol"]   for c in self._candles])
        price   = closes.iloc[-1]

        try:
            rsi_s        = self._rsi(closes, length=14)
            stk_s, std_s = self._stochrsi(closes, length=14, rsi_length=14, k=3, d=3)
            rsi = float(rsi_s.iloc[-1])
            stk = float(stk_s.iloc[-1])
            std = float(std_s.iloc[-1])
        except Exception:
            return Signal("NONE", 50.0, 50.0, 50.0, price, time.time())

        if pd.isna(rsi) or pd.isna(stk):
            return Signal("NONE", 50.0, 50.0, 50.0, price, time.time())

        # Confirmación de volumen: ratio vs media rolling de 20 velas
        avg_vol   = float(volumes.iloc[:-1].tail(20).mean()) or 1.0
        cur_vol   = float(volumes.iloc[-1])
        vol_ratio = cur_vol / avg_vol

        direction = "NONE"
        # Thresholds relajados levemente + requieren vol spike ≥1.3x
        if rsi < 35 and stk < 25 and vol_ratio >= 1.3:
            direction = "UP"
        elif rsi > 65 and stk > 75 and vol_ratio >= 1.3:
            direction = "DOWN"

        logging.info(
            f"[TIMING] Signal: {direction} rsi={rsi:.1f} "
            f"stoch_k={stk:.1f} stoch_d={std:.1f} "
            f"vol_ratio={vol_ratio:.2f} price={price:.1f}"
        )
        return Signal(direction, rsi, stk, std, price, time.time(), vol_ratio)
