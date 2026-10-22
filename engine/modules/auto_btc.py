"""
AutoBTC — BB+StochRSI para mercados BTC Up/Down Polymarket. BTC-only.

Estrategia: mean reversion tecnica propia (sin copy trading).
  Modo 1  — BB+StochRSI (15m): WR=71.2% (datos reales Polymarket)
  Modo 2  — SMA5 (15m):        WR=76.2% (datos reales Polymarket)
  Upgrade — Dual-TF:           WR=88.9% cuando 15m y 5m confirman mismo lado

Asset: BTC-only (v10)
Fuente de datos: Binance REST API (klines BTCUSDT 15m/5m)
Resolucion: Chainlink oracle (mismo que Polymarket usa para settlement)

Version: v10 (2026-04-12) — BTC-only (ETH → auto_eth.py)
Cambios v13:
  - TOTAL_BUDGET: $120 → $200 (depósito $180 USDC native + USDC.e existente)
  - MAX_OPEN_POS: 8 → 13 (alineado con nuevo budget)
Cambios v10:
  - BTC-only: ETH → engine/modules/auto_eth.py (BB_STD=1.8, WR=53.5% backtest)
  - SUPPORTED_ASSETS reducido a {BTC} únicamente
  - TOTAL_BUDGET: $84 → $100 (budget ETH liberado, asignado a BTC)
  - MAX_OPEN_POS: 5 → 6 (más posiciones BTC con budget mayor)
  - MAX_LOSS_PER_ASSET: $25 → $30 (BTC only, puede arriesgar más)
Cambios v9:
  - Multi-asset: BTC + ETH + SOL (3x mercados)
  - SOL config: bb_std=2.30, atr_min_pct=0.0015 (validado MC Aronson p=0.005, Z=+5.4)
Cambios v8:
  - Multi-asset: BTC + ETH (2x mercados)
  - Volume filter: vol > 1.3x vol_ma20 (validado Bitstamp 3m out-of-sample)
  - ATR_MAX eliminado: backtest muestra que el cap en 300 hurta WR
  - Refactor: _evaluate_signals_for_asset() loop por asset
"""

import asyncio
import json
import logging
import math
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import aiohttp
from typing import Any

from core.config import CONFIG
from core.auto_btc_pricing import CRYPTO_TAKER_FEE_RATE, expected_roi
from core.autobtc_resolution import legacy_market_slug, market_asset_ids, resolved_token_won
from core.autobtc_regime import classify as classify_regime
from core.autobtc_topdown import (
    HIGHER_TIMEFRAMES, build_topdown_context, describe_signal_alignment,
    summarize_timeframe,
)
from core.btc_oi import classify_rsi_oi
from core.market_pain import build_positioning_context, calculate_options_max_pain
from engine.modules.risk_manager import KillSwitch, RiskManager
from engine.modules.shared_budget import get_global_budget

_gb = get_global_budget(180.0)

BUY  = "BUY"

# Historical results belong to these exact strategies. They are not forecasts
# for standalone RSI, 5m BB, or another asset.
LEGACY_WIN_PROB_BY_SIGNAL = {
    "BB_STOCHRSI_DUAL_TF_BTC": 0.889,
    "BB_STOCHRSI_15M_BTC": 0.712,
}

# Directional holdout replay, 2026-03-25 through 2026-04-10.  Candidate
# probabilities deliberately live outside the legacy map: they can be used
# only by an explicitly enabled live pilot, never by the general engine.
LIVE_PILOT_CANDIDATE_WIN_PROB_BY_SIGNAL = {
    "RSI_15M_BTC": 0.565,
    "BB_STOCHRSI_15M_ETH": 0.560,
}

# The TAR resolved-market replay (1,022 BTC observations) measured 55.8% for
# this exact threshold. It remains an execution-limited hypothesis: it may be
# trialled only through its own opt-in pilot, never through the broad candidate
# switch that also permits RSI/ETH.
LIVE_PILOT_SMA_SIGNAL = "SMA5_15M_BTC"
LIVE_PILOT_SMA_WIN_PROB = 0.558

# This is a descriptive result from a direction-only historical replay, not a
# calibrated executable win probability.  It must never feed sizing or EV.
SMA5_HISTORICAL_DIRECTIONAL_WR = 0.762
PAPER_ONLY_SIGNAL_PREFIXES = ("SMA5_",)
PAPER_EXPERIMENT_ID = "autobtc-paper-microstructure-v1"


def signal_win_probability(signal_name: str) -> Optional[float]:
    return LEGACY_WIN_PROB_BY_SIGNAL.get(signal_name)


def is_paper_only_signal(signal_name: str) -> bool:
    """Return the single runtime policy for hypotheses not eligible for live."""
    return signal_name.startswith(PAPER_ONLY_SIGNAL_PREFIXES)

# ── Fuente de datos ───────────────────────────────────────────────────────────
BINANCE_KLINES_URL = "https://api.binance.com/api/v3/klines"
COINBASE_CANDLES_URL = "https://api.exchange.coinbase.com/products/{product}/candles"
COINBASE_PRODUCTS = {
    "BTCUSDT": "BTC-USD",
    "ETHUSDT": "ETH-USD",
    "SOLUSDT": "SOL-USD",
}
COINBASE_GRANULARITY = {
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "4h": 21600,
    "1d": 86400,
    # Coinbase publishes daily candles. These are aggregated locally for the
    # top-down weekly and monthly closed-candle views.
    "1w": 86400,
    "1M": 86400,
}
BINANCE_OI_HIST_URL = "https://fapi.binance.com/futures/data/openInterestHist"
BINANCE_FUTURES_DATA_URL = "https://fapi.binance.com/futures/data/"
BINANCE_ADL_RISK_URL = "https://fapi.binance.com/fapi/v1/symbolAdlRisk"
DERIBIT_PUBLIC_URL = "https://www.deribit.com/api/v2/public/"
INTERVAL_15M = "15m"
INTERVAL_5M  = "5m"
CANDLES_NEEDED = 30
# SMA50 regime classification needs 50 closed bars plus the forming bar.
REGIME_CANDLES_15M = 51

# ── Assets soportados (v13.MA — RESTORE multi-asset como v9) ─────────────────
# 2026-04-23: usuario pide restaurar multi-asset (v9 hizo +$37 en 04-09 con BTC+ETH+SOL).
# Los módulos auto_eth.py / auto_sol.py / auto_xrp.py están desactivados en main.py,
# así que no hay duplicación. AutoBTC maneja internamente BTC+ETH+SOL otra vez.
# Params de indicador compartidos (en % → portable entre assets) según refactor v8.
SUPPORTED_ASSETS = {
    "BTC": {
        "symbol":        "BTCUSDT",
        "market_kw":     ["btc", "bitcoin"],
        "budget":        55.00,   # Opción B 2026-04-23: AutoBTC prioritario (mejor track)
    },
    "ETH": {
        "symbol":        "ETHUSDT",
        "market_kw":     ["eth", "ethereum", "ether"],
        "budget":        20.00,
    },
    "SOL": {
        "symbol":        "SOLUSDT",
        "market_kw":     ["sol", "solana"],
        "budget":        15.00,
    },
}

# ── Parametros de indicadores ─────────────────────────────────────────────────
BB_PERIOD   = 20
BB_STD      = 2.25
STOCHRSI_RSI_PERIOD   = 14
STOCHRSI_STOCH_PERIOD = 14
STOCHRSI_K_PERIOD     = 3
STOCHRSI_D_PERIOD     = 3
STOCHRSI_OVERSOLD     = 30    # ampliado 25→30: mercado lateral, necesita red más amplia
STOCHRSI_OVERBOUGHT   = 70    # reducido 75→70: captura reversiones antes

SMA5_PERIOD    = 5
SMA5_THRESHOLD = 0.004  # reducido 0.5%→0.4%: mercado lateral, desviaciones más pequeñas

# ── Filtros ───────────────────────────────────────────────────────────────────
# Evaluate every 15-minute BTC session.  US-market open is no longer excluded:
# its volatility is part of the strategy's intended opportunity set.
EXCLUDED_HOURS_UTC: list[int] = []
ATR_PERIOD         = 14
# v8: ATR en % del precio (portable entre assets)
# BTC 15m: ATR ~$80-300 sobre ~$80k → 0.10%-0.375%
# ETH 15m: ATR ~$10-30 sobre ~$1,800 → 0.55%-1.67%
ATR_MIN_PCT        = 0.0008   # 0.08% mínimo (mkt tranquilo — sin señal)
ATR_HIGH_FOR_5M_PCT = 0.0006  # 0.06% para confirmar 5m
VOL_MA_PERIOD      = 20       # v8: filtro de volumen (validado Bitstamp 3m)
VOL_SPIKE_MULT     = 0.75     # 2026-04-20: 0.9→0.75 — backtest N=13,913 WR=57.1% EV=+0.040 (p=0.175 no sig, pero EV mejora vs 0.90 bucket EV=-0.007); +16% frecuencia sin degradar WR
VOL_SPIKE_MULT_QUIET = 0.70  # OPT-01: quiet-market override — activo cuando ATR_pct < 0.002
                               # (régimen low-vol estructural post-shock). PAPER 10 días.

# Compatibilidad legacy (no se usa en v8 multi-asset)
ATR_MIN    = 80.0
ATR_MAX    = 9999.0
ATR_HIGH_FOR_5M = 80.0

# ── Mercados objetivo ─────────────────────────────────────────────────────────
BTC_MARKET_SLUGS = ["btc-updown-15m", "btc-updown-5m"]  # legacy compat
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# ── Trading ───────────────────────────────────────────────────────────────────
ENTRY_DELAY_S           = 120     # 2min minimum before expiry (secs_remaining >= ENTRY_DELAY_S+30=150s)
MAX_MARKET_REMAINING_S  = 21600   # máximo 6h hasta expiración.
                                  # v13 FIX: Los mercados "Bitcoin Up or Down" se crean 3-6h antes de
                                  # resolver (ej. 5:55PM-6:00PM ET market abre a las 10AM ET).
                                  # Con 2h (7200s) los perdiamos todos. 6h los captura correctamente.
                                  # Mercados semanales/mensuales (>6h) siguen bloqueados.
MAX_ENTRY_PRICE     = 0.75   # OPT-C audit 2026-04-16: 0.62→0.75
                              # journal real: 12 trades con ep≥0.70 → 100% WIN
                              # subimos cap para capturar señales high-conviction
                              # que actualmente skippeamos. Backtest legacy decía
                              # EV<0 >0.63 pero data live invalida (n=12 mejor)
MAX_ENTRY_PRICE_5M  = 0.52   # OPT-C audit 2026-04-16: 0.55→0.52
                              # los 3 LOSS observados fueron a ep=0.5 (5M random)
                              # tighten para evitar el 5M ruidoso
MIN_ENTRY_PRICE     = 0.35
STAKE_NORMAL        = 8.00   # v18 (2026-04-17): 5→8. Live WR=87.5% (21W/3L, n=24, EV=+$2.48/trade).
                             # Edge demostrado — Kelly fraccionario (50%) justifica $8 con WR≥70%.
STAKE_HIGH_CONV     = 15.00  # v18: 8→15. Dual-TF con WR backtest 88.9% + live 87.5% → máxima convicción.
                             # Esta es la señal con mejor EV del stack, escalar agresivo.
STAKE_5M            = 7.00   # v18: 5→7. 5m solo: WR 57% — bump modesto.
STAKE_SMA5          = 7.00   # v18: 5→7. SMA5 (WR 76.2% backtest) — bump.
STAKE_RSI           = 6.00   # v18: 5→6. RSI standalone — bump mínimo (señal más débil).
# The CLOB currently enforces a five-share minimum.  At the 0.75 maximum
# entry price, $4 is the smallest whole-USDC stake that can satisfy it while
# keeping candidate exposure well below the historic strategy stakes.
LIVE_CANDIDATE_STAKE = 4.00
MAX_LOSS_PER_ASSET  = 45.00  # v18: 30→45 — proporcional al budget ×1.5.
TOTAL_BUDGET    = 300.00  # v18 (2026-04-17): 200→300 (+$100). Live edge validado: WR=87.5%, EV=+$2.48/trade.
MAX_OPEN_POS    = 16      # v18: 12→16. Más slots para capturar señales concurrentes 15m+5m+SMA5.
FEE_RATE        = CRYPTO_TAKER_FEE_RATE  # Current crypto taker fee; confirm market details.
# Formula real: fee = C × feeRate × p × (1-p)
# Simplificado con C=stake/p: fee = stake × feeRate × (1-p)
# Era 0.020 (flat) → incorrecto. A p=0.50: fee real = stake×3.5% (no 2%).
MIN_EV_USDC     = 0.03
# The historical dollar floor assumed the original $8 stake.  Live Kelly
# sizing can be smaller, so retain the same quality threshold as an expected
# return on deployed capital instead of rejecting positive small orders.
MIN_EV_ROI      = MIN_EV_USDC / STAKE_NORMAL
MIN_ORDER_USDC  = 1.00
# One-cent cap above the just-read best ask gives the FOK order time to reach
# the CLOB without admitting uncontrolled price movement.
FOK_SLIPPAGE_BUFFER = 0.01

# The default live pilot uses the validated BTC core.  The two explicitly
# selected candidates below are enabled only with LIVE_AUTOBTC_CANDIDATES=true.
# SMA5 and 5m remain unavailable for live execution.
LIVE_PILOT_VALIDATED_CORE_ONLY = True
LIVE_PILOT_CANDIDATE_SIGNALS = frozenset({"RSI_15M_BTC", "BB_STOCHRSI_15M_ETH"})

# ── Journal ───────────────────────────────────────────────────────────────────
JOURNAL_FILE     = "logs/auto_btc_journal.jsonl"
POSITIONS_FILE   = "logs/auto_btc_positions.json"  # persisted open positions
PAPER_LEDGER_FILE = "logs/auto_btc_paper_ledger.jsonl"


class AutoBTC:
    """
    Bot de trading autonomo para mercados BTC Up/Down en Polymarket.
    Estrategia propia basada en mean reversion (sin copy trading).

    Modo 1 -- BB+StochRSI: senal al inicio de cada periodo 15min
    Modo 2 -- SMA5: senal complementaria independiente
    Upgrade -- Dual TF: cuando 15m y 5m confirman mismo lado -> stake doble

    Fuente: Binance REST API (BTCUSDT 15m/5m klines)
    Resolucion: Chainlink oracle (mismo que Polymarket)
    WR esperado: 71-76% individual | 88.9% en senal dual-TF

    v13: event-id scan para descubrir mercados Bitcoin Up or Down.
    El endpoint Gamma /markets NO indexa estos mercados; se necesita
    escanear IDs de eventos recientes (los mercados estan en IDs 370000+).
    """

    # Clase-nivel: maximo ID de evento conocido (se actualiza en runtime)
    _event_scan_max_id: int = 403500   # seed actualizado 2026-04-21 — mercados reales en 403000+ (PAUSADO — no abrir posiciones sin revisión)

    @staticmethod
    def should_consider_daily_fallback() -> bool:
        """The live pilot is restricted to the validated 5m/15m market family."""
        return False

    def __init__(
        self,
        client: Any,
        kill_switch: KillSwitch,
        status_file: Optional[str] = None,
        live_bankroll: float | None = None,
    ):
        self.client = client
        self.ks     = kill_switch
        self._live_pilot = (
            not CONFIG.dry_run
            and os.environ.get("LIVE_PILOT", "false").lower() == "true"
        )
        self._live_kelly_mode = self._live_pilot and os.environ.get(
            "LIVE_AUTOBTC_KELLY", "false"
        ).lower() == "true"
        self._live_candidates = self._live_pilot and os.environ.get(
            "LIVE_AUTOBTC_CANDIDATES", "false"
        ).lower() == "true"
        self._live_sma_pilot = self._live_pilot and os.environ.get(
            "LIVE_AUTOBTC_SMA_PILOT", "false"
        ).lower() == "true"
        self._live_bankroll = float(live_bankroll or 0.0)
        btc_only = os.environ.get("AUTO_BTC_ONLY", "false").lower() == "true"
        if self._live_pilot:
            pilot_assets = {"BTC": SUPPORTED_ASSETS["BTC"]}
            if self._live_candidates:
                pilot_assets["ETH"] = SUPPORTED_ASSETS["ETH"]
            self._assets = pilot_assets
        else:
            self._assets = {"BTC": SUPPORTED_ASSETS["BTC"]} if btc_only else SUPPORTED_ASSETS
        self._positions_file = (
            "logs/auto_btc_positions_live_pilot.json" if self._live_pilot else POSITIONS_FILE
        )
        self._journal_file = (
            "logs/auto_btc_journal_live_pilot.jsonl" if self._live_pilot else JOURNAL_FILE
        )
        self._paper_ledger_file = PAPER_LEDGER_FILE
        self._persistence_incident = False
        self._status_file = status_file or (
            "logs/auto_btc_status_live_pilot.json" if self._live_pilot else "logs/auto_btc_status.json"
        )
        self._status: dict[str, object] = {}
        self._active_regime: dict[str, object] = {"label": "unknown"}
        self._topdown_cache: dict[tuple[str, str], tuple[int, dict]] = {}
        self._market_data_sources: set[str] = set()
        self._positioning_cache: dict[str, tuple[int, int, dict]] = {}
        self._options_cache: tuple[int, int, list, list] | None = None
        # Latest executable CLOB quote for each token.  Paper entries retain it
        # so net-performance analysis uses the ask that would have been paid,
        # rather than a synthetic midpoint.
        self._quote_cache: dict[str, dict[str, float]] = {}

        self._deployed_usdc:  float = 0.0
        self._open_positions: dict[str, dict] = {}  # token_id -> pos dict
        self._recent_signals: set[str] = set()      # token_ids operados recientemente
        self._scan_day = ""
        self._scans_today = 0
        self._raw_signals_today = 0
        # Pre-populate from the matching paper/live journal so dedup survives restarts.
        self._journaled_resolved: set[str] = self._load_journaled_resolved()

        # Restore persisted open positions from disk (survive restarts)
        self._open_positions = self._load_positions()
        self._deployed_usdc  = sum(p.get("budget_reserved", p.get("stake", 0)) for p in self._open_positions.values())

        self._total_trades: int   = 0
        self._wins:         int   = 0
        self._losses:       int   = 0
        self._pnl_total:    float = 0.0

        self._session: Optional[aiohttp.ClientSession] = None

        # Presupuesto por asset (no comparte budget)
        self._asset_deployed: dict[str, float] = {a: 0.0 for a in self._assets}

        # Pérdidas del día por asset — para MAX_LOSS_PER_ASSET guard
        self._asset_losses_today: dict[str, float] = {a: 0.0 for a in self._assets}
        self._losses_day: str = ""   # fecha YYYY-MM-DD para reset diario

        assets_str = "+".join(self._assets.keys())
        logging.info(
            f"[AUTO_BTC] Iniciado v13.MA multi-asset | Budget=${TOTAL_BUDGET} "
            f"| Assets: {assets_str} | BB+StochRSI+VOL + SMA5 | Dual-TF: ON"
        )
        self._write_status(
            phase="boot",
            mode="LIVE_PILOT" if self._live_pilot else ("DRY_RUN" if CONFIG.dry_run else "LIVE"),
            assets=list(self._assets.keys()),
            last_action="boot",
            scans_today=0,
            raw_signals_today=0,
        )

    # ── Utilities ─────────────────────────────────────────────────────────────

    def _budget_remaining(self) -> float:
        return max(0.0, TOTAL_BUDGET - self._deployed_usdc)

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── Indicadores tecnicos ──────────────────────────────────────────────────

    @staticmethod
    def _aggregate_coinbase_daily(rows: list[dict], interval: str) -> list[dict]:
        """Aggregate Coinbase daily rows into closed UTC weekly/monthly bars."""
        if interval not in {"1w", "1M"}:
            return rows

        buckets: dict[int, dict] = {}
        for row in rows:
            stamp = datetime.fromtimestamp(int(row["ts"]) / 1000, timezone.utc)
            if interval == "1w":
                start = (stamp - timedelta(days=stamp.weekday())).replace(
                    hour=0, minute=0, second=0, microsecond=0,
                )
                end = start + timedelta(days=7)
            else:
                start = stamp.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                if start.month == 12:
                    end = start.replace(year=start.year + 1, month=1)
                else:
                    end = start.replace(month=start.month + 1)
            key = int(start.timestamp() * 1000)
            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = {
                    "ts": key, "open": row["open"], "high": row["high"],
                    "low": row["low"], "close": row["close"],
                    "volume": row["volume"], "close_ts": int(end.timestamp() * 1000),
                }
                continue
            bucket["high"] = max(bucket["high"], row["high"])
            bucket["low"] = min(bucket["low"], row["low"])
            bucket["close"] = row["close"]
            bucket["volume"] += row["volume"]
        return [buckets[key] for key in sorted(buckets)]

    async def _fetch_coinbase_candles(self, interval: str, limit: int, symbol: str) -> list:
        """Fallback public candles when Binance is unavailable from this host."""
        product = COINBASE_PRODUCTS.get(symbol)
        granularity = COINBASE_GRANULARITY.get(interval)
        if not product or not granularity:
            return []

        session = await self._get_session()
        daily_aggregation = interval in {"1w", "1M"}
        target_rows = limit * (7 if interval == "1w" else 32 if interval == "1M" else 1)
        raw_by_ts: dict[int, list] = {}
        end = datetime.now(timezone.utc)
        while len(raw_by_ts) < target_rows:
            params: dict[str, str | int] = {"granularity": granularity}
            if daily_aggregation:
                start = end - timedelta(days=299)
                params.update(start=start.isoformat().replace("+00:00", "Z"), end=end.isoformat().replace("+00:00", "Z"))
            try:
                async with session.get(
                    COINBASE_CANDLES_URL.format(product=product),
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=8),
                ) as response:
                    if response.status != 200:
                        logging.warning("[AUTO_BTC] Coinbase candles HTTP %s", response.status)
                        return []
                    payload = await response.json()
            except Exception as error:
                logging.warning("[AUTO_BTC] Coinbase candles unavailable: %s", type(error).__name__)
                return []
            if not isinstance(payload, list) or not payload:
                return []
            for row in payload:
                if isinstance(row, list) and len(row) >= 6:
                    raw_by_ts[int(row[0])] = row
            if not daily_aggregation or len(payload) < 300:
                break
            end = start - timedelta(seconds=1)

        rows = []
        for row in sorted(raw_by_ts.values(), key=lambda value: int(value[0])):
            ts_ms = int(row[0]) * 1000
            rows.append({
                "ts": ts_ms, "low": float(row[1]), "high": float(row[2]),
                "open": float(row[3]), "close": float(row[4]), "volume": float(row[5]),
                "close_ts": ts_ms + granularity * 1000,
            })
        rows = self._aggregate_coinbase_daily(rows, interval)
        self._market_data_sources.add("coinbase_exchange")
        return rows[-limit:]

    async def _fetch_candles(self, interval: str, limit: int,
                             symbol: str = "BTCUSDT") -> list:
        """Fetch primary Binance candles with a public Coinbase fallback."""
        session = await self._get_session()
        params = {
            "symbol":   symbol,
            "interval": interval,
            "limit":    str(limit),
        }
        try:
            async with session.get(
                BINANCE_KLINES_URL,
                params=params,
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    logging.warning(f"[AUTO_BTC] Binance klines HTTP {r.status}")
                    return await self._fetch_coinbase_candles(interval, limit, symbol)
                raw = await r.json()
            candles = []
            for row in raw:
                candles.append({
                    "ts":     int(row[0]),
                    "open":   float(row[1]),
                    "high":   float(row[2]),
                    "low":    float(row[3]),
                    "close":  float(row[4]),
                    "volume": float(row[5]),
                    "close_ts": int(row[6]),
                })
            self._market_data_sources.add("binance_spot")
            return candles
        except Exception as e:
            logging.warning("[AUTO_BTC] Binance candles unavailable: %s", type(e).__name__)
            return await self._fetch_coinbase_candles(interval, limit, symbol)

    async def _get_higher_timeframe(self, symbol: str, interval: str, now_ms: int) -> dict:
        """Refresh a higher-timeframe view only when its forming bar can close."""
        key = (symbol, interval)
        cached = self._topdown_cache.get(key)
        if cached and now_ms < cached[0]:
            return cached[1]
        candles = await self._fetch_candles(interval, 22, symbol=symbol)
        summary = summarize_timeframe(candles, now_ms)
        future_closes = [
            int(row["close_ts"]) for row in candles
            if "close_ts" in row and int(row["close_ts"]) >= now_ms
        ]
        # Retry missing data soon. A valid closed view stays fixed until the
        # current monthly/weekly/daily/4h/1h candle has finished.
        expires = min(future_closes) + 1 if future_closes and summary["bias"] != "UNAVAILABLE" else now_ms + 60_000
        self._topdown_cache[key] = (expires, summary)
        return summary

    def _get_topdown_context(
        self, symbol: str, candles_15m: list[dict], candles_5m: list[dict], now_ms: int,
        higher: dict[str, dict],
    ) -> dict:
        summaries = dict(higher)
        summaries["15m"] = summarize_timeframe(candles_15m, now_ms)
        summaries["5m"] = summarize_timeframe(candles_5m, now_ms)
        context = build_topdown_context(symbol, summaries, now_ms)
        if self._market_data_sources:
            context["source"] = "+".join(sorted(self._market_data_sources))
        return context

    async def _fetch_rsi_oi_context(
        self, symbol: str, direction: str, candles_15m: list[dict]
    ) -> dict:
        """Read recent futures OI as context for a closed-candle RSI signal."""
        closed = candles_15m[-2]
        previous = candles_15m[-3]
        candle_end_ms = int(closed["ts"]) + 900_000
        previous_close = float(previous["close"])
        price_change = (
            (float(closed["close"]) - previous_close) / previous_close
            if previous_close > 0 else 0.0
        )
        observed_at_ms = int(time.time() * 1000)
        rows: list[dict] = []
        try:
            session = await self._get_session()
            async with session.get(
                BINANCE_OI_HIST_URL,
                params={"symbol": symbol, "period": "15m", "limit": "5"},
                timeout=aiohttp.ClientTimeout(total=4),
            ) as response:
                if response.status == 200:
                    payload = await response.json()
                    if isinstance(payload, list):
                        rows = payload
                else:
                    logging.warning("[AUTO_BTC] RSI OI HTTP %s for %s", response.status, symbol)
        except Exception as error:
            logging.warning("[AUTO_BTC] RSI OI unavailable for %s: %s", symbol, type(error).__name__)
        context = classify_rsi_oi(
            rows, direction=direction, price_change_pct=price_change,
            closed_candle_end_ms=candle_end_ms, observed_at_ms=observed_at_ms,
        )
        context.update(source="binance_usdm_openInterestHist", symbol=symbol)
        return context

    async def _read_public_json(self, url: str, params: dict, timeout_s: int = 12):
        try:
            session = await self._get_session()
            async with session.get(
                url, params=params, timeout=aiohttp.ClientTimeout(total=timeout_s),
            ) as response:
                if response.status == 200:
                    return await response.json()
                logging.warning("[AUTO_BTC] market context HTTP %s", response.status)
        except Exception as error:
            logging.warning("[AUTO_BTC] market context unavailable: %s", type(error).__name__)
        return None

    async def _fetch_positioning_context(
        self, symbol: str, candle_end_ms: int, observed_at_ms: int,
    ) -> dict:
        cached = self._positioning_cache.get(symbol)
        if cached and cached[0] == candle_end_ms and observed_at_ms < cached[1]:
            return cached[2]
        paths = {
            "top_positions": "topLongShortPositionRatio",
            "top_accounts": "topLongShortAccountRatio",
            "global_accounts": "globalLongShortAccountRatio",
            "taker": "takerlongshortRatio",
        }
        responses = await asyncio.gather(*[
            self._read_public_json(
                BINANCE_FUTURES_DATA_URL + path,
                {"symbol": symbol, "period": "15m", "limit": "40" if name == "top_positions" else "4"},
            ) for name, path in paths.items()
        ], self._read_public_json(BINANCE_ADL_RISK_URL, {"symbol": symbol}))
        datasets = dict(zip(paths, responses[:4]))
        datasets["adl_risk"] = responses[4]
        context = build_positioning_context(
            datasets, symbol=symbol, cutoff_ms=candle_end_ms,
            observed_at_ms=observed_at_ms,
        )
        ready = context["top_position_long_share"] is not None
        self._positioning_cache[symbol] = (
            candle_end_ms, candle_end_ms + 900_000 if ready else observed_at_ms + 60_000,
            context,
        )
        return context

    async def _fetch_options_context(self, spot_usd: float, observed_at_ms: int) -> dict:
        cached = self._options_cache
        if cached and observed_at_ms < cached[0]:
            fetched_at_ms, instruments, summaries = cached[1:]
        else:
            instruments_response, summaries_response = await asyncio.gather(
                self._read_public_json(
                    DERIBIT_PUBLIC_URL + "get_instruments",
                    {"currency": "BTC", "kind": "option", "expired": "false"},
                    timeout_s=10,
                ),
                self._read_public_json(
                    DERIBIT_PUBLIC_URL + "get_book_summary_by_currency",
                    {"currency": "BTC", "kind": "option"}, timeout_s=10,
                ),
            )
            instruments = instruments_response.get("result") if isinstance(instruments_response, dict) else []
            summaries = summaries_response.get("result") if isinstance(summaries_response, dict) else []
            ready = bool(instruments) and bool(summaries)
            fetched_at_ms = observed_at_ms if ready else 0
            self._options_cache = (
                observed_at_ms + (300_000 if ready else 60_000),
                fetched_at_ms, instruments, summaries,
            )
        return calculate_options_max_pain(
            instruments, summaries, spot_usd=spot_usd,
            observed_at_ms=observed_at_ms,
            source_fetched_at_ms=fetched_at_ms or None,
        )

    def _calc_bb(self, closes: list, period: int, std_dev: float) -> tuple:
        """Bollinger Bands. Retorna (upper, middle, lower) para la ultima vela."""
        if len(closes) < period:
            return (None, None, None)
        window = closes[-period:]
        sma    = sum(window) / period
        variance = sum((x - sma) ** 2 for x in window) / period
        std    = math.sqrt(variance)
        upper  = sma + std_dev * std
        lower  = sma - std_dev * std
        return (upper, sma, lower)

    def _calc_rsi_series(self, closes: list, period: int) -> list:
        """Calcula serie de RSI para los ultimos N+period valores. Retorna lista de RSI."""
        if len(closes) < period + 1:
            return []
        rsi_values = []
        for i in range(period, len(closes)):
            window = closes[i - period: i + 1]
            gains  = [max(window[j] - window[j - 1], 0.0) for j in range(1, len(window))]
            losses = [max(window[j - 1] - window[j], 0.0) for j in range(1, len(window))]
            avg_gain = sum(gains) / period
            avg_loss = sum(losses) / period
            if avg_loss == 0:
                rsi = 100.0
            else:
                rs  = avg_gain / avg_loss
                rsi = 100.0 - (100.0 / (1.0 + rs))
            rsi_values.append(rsi)
        return rsi_values

    def _calc_stochrsi(self, closes: list) -> Optional[float]:
        """
        StochRSI K line (0-100).
        Paso 1: RSI(14) para ultimas 14+N velas
        Paso 2: StochRSI sobre ventana de 14 RSI valores
        Paso 3: SMA3 de StochRSI -> K
        """
        needed = STOCHRSI_RSI_PERIOD + STOCHRSI_STOCH_PERIOD + STOCHRSI_K_PERIOD + 2
        if len(closes) < needed:
            return None

        rsi_series = self._calc_rsi_series(closes, STOCHRSI_RSI_PERIOD)
        if len(rsi_series) < STOCHRSI_STOCH_PERIOD + STOCHRSI_K_PERIOD:
            return None

        # StochRSI para cada punto de la serie RSI
        stochrsi_vals = []
        for i in range(STOCHRSI_STOCH_PERIOD - 1, len(rsi_series)):
            window  = rsi_series[i - STOCHRSI_STOCH_PERIOD + 1: i + 1]
            rsi_min = min(window)
            rsi_max = max(window)
            denom   = rsi_max - rsi_min
            if denom == 0:
                stochrsi_vals.append(50.0)
            else:
                stochrsi_vals.append(
                    100.0 * (rsi_series[i] - rsi_min) / denom
                )

        if len(stochrsi_vals) < STOCHRSI_K_PERIOD:
            return None

        # K = SMA3 de los ultimos 3 stochrsi values
        k_window = stochrsi_vals[-STOCHRSI_K_PERIOD:]
        k = sum(k_window) / STOCHRSI_K_PERIOD
        return k

    def _calc_sma(self, closes: list, period: int) -> Optional[float]:
        """SMA simple."""
        if len(closes) < period:
            return None
        return sum(closes[-period:]) / period

    def _calc_vol_ma(self, volumes: list, period: int) -> Optional[float]:
        """Media móvil de volumen para filtro de spike."""
        if len(volumes) < period:
            return None
        return sum(volumes[-period:]) / period

    def _calc_atr(self, candles: list, period: int) -> Optional[float]:
        """Average True Range."""
        if len(candles) < period + 1:
            return None
        true_ranges = []
        for i in range(1, len(candles)):
            high       = candles[i]["high"]
            low        = candles[i]["low"]
            prev_close = candles[i - 1]["close"]
            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low  - prev_close),
            )
            true_ranges.append(tr)
        recent = true_ranges[-period:]
        return sum(recent) / len(recent)

    def _calc_rsi(self, closes: list, period: int = 14) -> Optional[float]:
        """Simple RSI using average gain/loss over last `period` bars."""
        if len(closes) < period + 1:
            return None
        gains  = [max(closes[i] - closes[i - 1], 0) for i in range(-period, 0)]
        losses = [max(closes[i - 1] - closes[i], 0) for i in range(-period, 0)]
        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period
        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100 - (100 / (1 + rs))

    # ── Generador de senales ──────────────────────────────────────────────────

    def _get_signals(self, candles_15m: list, candles_5m: list) -> dict:
        """Evalua todos los indicadores y retorna dict de senales.
        v8: agrega volume spike filter (vol > 1.3x vol_ma20).
        """
        now_utc  = datetime.now(timezone.utc)
        hour_utc = now_utc.hour

        result = {
            "bb_stochrsi_15m": None,
            "sma5_15m":        None,
            "bb_stochrsi_5m":  None,
            "rsi_15m":         None,
            "rsi_val_15m":     None,
            "atr_15m":         None,
            "atr_5m":          None,
            "vol_ok_15m":      False,
            "vol_ok_5m":       False,
            "quiet_market":    False,   # OPT-01: True cuando ATR_pct < 0.002
            "hour_utc":        hour_utc,
            "excluded_hour":   hour_utc in EXCLUDED_HOURS_UTC,
            "dual_tf":         False,
            "high_conviction": False,
            "regime": "unknown",
            "regime_features": {},
        }

        atr_pct = 0.0  # OPT-01 fallback: si no hay suficientes velas 15m, low-vol = False
        # -- 15m indicators --
        if len(candles_15m) >= CANDLES_NEEDED:
            # Usar penultima vela (cerrada), no la actual en formacion
            signal_candles = candles_15m[:-1]
            closes_15m  = [c["close"]  for c in signal_candles]
            volumes_15m = [c["volume"] for c in signal_candles]

            atr_15m = self._calc_atr(signal_candles, ATR_PERIOD)
            result["atr_15m"] = atr_15m

            # v8: ATR porcentual — portable entre BTC ($80k) y ETH ($1,800)
            # Computado antes del filtro de volumen para OPT-01 quiet-market detection
            price_ref = closes_15m[-1] if closes_15m else 1.0
            atr_pct   = (atr_15m / price_ref) if (atr_15m and price_ref > 0) else 0.0

            # v8: volume spike filter
            # OPT-01: en régimen low-vol (ATR_pct < 0.002), usar mult reducido 0.85 en lugar de 1.1
            _vol_mult = VOL_SPIKE_MULT_QUIET if atr_pct < 0.002 else VOL_SPIKE_MULT
            result["quiet_market"] = atr_pct < 0.002
            vol_ma = self._calc_vol_ma(volumes_15m[:-1], VOL_MA_PERIOD)
            if vol_ma and vol_ma > 0:
                result["vol_ok_15m"] = volumes_15m[-1] >= vol_ma * _vol_mult

            # Heartbeat: log condiciones aunque no haya señal
            vol_ratio = 0.0
            if len(volumes_15m) > VOL_MA_PERIOD:
                vol_ma = self._calc_vol_ma(volumes_15m[:-1], VOL_MA_PERIOD) or 1
                vol_ratio = volumes_15m[-1] / vol_ma if vol_ma else 0.0
            # Compute RSI here for heartbeat log (before the ATR gate)
            _rsi_hb = self._calc_rsi(closes_15m, period=14)
            regime = classify_regime(
                close=price_ref,
                sma20=self._calc_sma(closes_15m, 20),
                sma50=self._calc_sma(closes_15m, 50),
                atr_pct=atr_pct,
                volume_ratio=vol_ratio,
                rsi14=_rsi_hb,
            )
            result["regime"] = regime["label"]
            result["regime_features"] = regime
            _rsi_hb_str = f"{_rsi_hb:.1f}" if _rsi_hb is not None else "n/a"
            _quiet_tag = "*QUIET-OPT01" if atr_pct < 0.002 else ""
            logging.info(
                f"[AUTO_BTC] indicators | ATR_pct={atr_pct:.4f}(>={ATR_MIN_PCT}) "
                f"vol={vol_ratio:.2f}x(need {_vol_mult:.2f}x{_quiet_tag}) spike={result['vol_ok_15m']} "
                f"price={price_ref:.0f} rsi={_rsi_hb_str}"
            )

            if atr_15m is not None and atr_pct >= ATR_MIN_PCT:
                # BB+StochRSI 15m — solo cuando hay spike de volumen
                if result["vol_ok_15m"]:
                    upper, mid, lower = self._calc_bb(closes_15m, BB_PERIOD, BB_STD)
                    stochrsi_k = self._calc_stochrsi(closes_15m)
                    price = closes_15m[-1]

                    if upper is not None and stochrsi_k is not None:
                        if price <= lower and stochrsi_k < STOCHRSI_OVERSOLD:
                            result["bb_stochrsi_15m"] = "UP"
                        elif price >= upper and stochrsi_k > STOCHRSI_OVERBOUGHT:
                            result["bb_stochrsi_15m"] = "DOWN"

                # RSI standalone signal — fires when RSI extreme regardless of BB position
                # Doesn't need vol spike (reversal signal, not momentum)
                rsi14 = self._calc_rsi(closes_15m, period=14)
                if rsi14 is not None:
                    result["rsi_val_15m"] = rsi14
                    if rsi14 < 30:
                        result["rsi_15m"] = "UP"   # oversold → expect bounce
                    elif rsi14 > 70:
                        result["rsi_15m"] = "DOWN"  # overbought → expect pullback

                # SMA5 15m — sin filtro de volumen (señal independiente)
                sma5  = self._calc_sma(closes_15m, SMA5_PERIOD)
                price = closes_15m[-1]
                if sma5 is not None and sma5 > 0:
                    deviation = (price - sma5) / sma5
                    if deviation < -SMA5_THRESHOLD:
                        result["sma5_15m"] = "UP"
                    elif deviation > SMA5_THRESHOLD:
                        result["sma5_15m"] = "DOWN"

        # -- 5m indicators --
        if len(candles_5m) >= CANDLES_NEEDED:
            signal_candles_5m = candles_5m[:-1]
            closes_5m  = [c["close"]  for c in signal_candles_5m]
            volumes_5m = [c["volume"] for c in signal_candles_5m]

            atr_5m = self._calc_atr(signal_candles_5m, ATR_PERIOD)
            result["atr_5m"] = atr_5m

            vol_ma_5m = self._calc_vol_ma(volumes_5m[:-1], VOL_MA_PERIOD)
            if vol_ma_5m and vol_ma_5m > 0:
                # OPT-01: mismo régimen quiet-market aplica al 5m
                _vol_mult_5m = VOL_SPIKE_MULT_QUIET if atr_pct < 0.002 else VOL_SPIKE_MULT
                result["vol_ok_5m"] = volumes_5m[-1] >= vol_ma_5m * _vol_mult_5m

            # v8: ATR porcentual para 5m también
            price_ref_5m = closes_5m[-1] if closes_5m else 1.0
            atr_pct_5m   = (atr_5m / price_ref_5m) if (atr_5m and price_ref_5m > 0) else 0.0

            if atr_5m is not None and atr_pct_5m >= ATR_HIGH_FOR_5M_PCT:
                if result["vol_ok_5m"]:
                    upper5, mid5, lower5 = self._calc_bb(closes_5m, BB_PERIOD, BB_STD)
                    stochrsi_k5 = self._calc_stochrsi(closes_5m)
                    price5 = closes_5m[-1]

                    if upper5 is not None and stochrsi_k5 is not None:
                        if price5 <= lower5 and stochrsi_k5 < STOCHRSI_OVERSOLD:
                            result["bb_stochrsi_5m"] = "UP"
                        elif price5 >= upper5 and stochrsi_k5 > STOCHRSI_OVERBOUGHT:
                            result["bb_stochrsi_5m"] = "DOWN"

        # -- Dual TF check --
        sig_15 = result["bb_stochrsi_15m"]
        sig_5  = result["bb_stochrsi_5m"]
        if sig_15 is not None and sig_5 is not None and sig_15 == sig_5:
            result["dual_tf"] = True
            atr15 = result["atr_15m"] or 0.0
            result["high_conviction"] = atr15 > ATR_HIGH_FOR_5M

        return result

    # ── Descubrimiento de mercados ────────────────────────────────────────────

    @staticmethod
    def _updown_event_slugs(asset_keywords: list, timeframe: str, now_ts: float) -> list[str]:
        """Return current/nearby deterministic Gamma slugs in chronological order."""
        joined = " ".join(asset_keywords).lower()
        if "eth" in joined or "ether" in joined:
            asset = "eth"
        elif "sol" in joined:
            asset = "sol"
        elif "xrp" in joined:
            asset = "xrp"
        else:
            asset = "btc"

        window_s = 300 if timeframe == "5m" else 900
        anchor = int(now_ts) // window_s * window_s
        return [
            f"{asset}-updown-{timeframe}-{anchor + offset * window_s}"
            for offset in (-1, 0, 1, 2)
        ]

    async def _scan_btc_updown_events(
        self,
        asset_keywords: list = None,
        timeframe: str = "15m",
        scan_window: int = 6000,
        step: int = 50,
    ) -> list:
        """
        v19: Discover short-window markets by deterministic time-based slug.
        Four bounded requests replace the stale numeric-ID sweep (up to 120
        requests), so newly-created windows are found without runtime drift.
        """
        if asset_keywords is None:
            asset_keywords = ["btc", "bitcoin"]

        import json as _json
        from datetime import datetime, timezone

        session = await self._get_session()
        now_ts  = time.time()
        results = []

        slugs = self._updown_event_slugs(asset_keywords, timeframe, now_ts)
        reqs = [
            session.get(
                f"{GAMMA_API}/events/slug/{slug}",
                timeout=aiohttp.ClientTimeout(total=4),
            )
            for slug in slugs
        ]
        responses = await asyncio.gather(*reqs, return_exceptions=True)

        for slug, resp in zip(slugs, responses):
                try:
                    if isinstance(resp, Exception):
                        continue
                    if resp.status == 404:
                        continue
                    event = await resp.json()
                    if not event or not isinstance(event, dict):
                        continue

                    title = (event.get("title") or "").lower()
                    # Only "bitcoin up or down" short-window markets
                    is_btc = any(kw in title for kw in asset_keywords)
                    is_updown = "up or down" in title
                    if not (is_btc and is_updown):
                        continue

                    for mkt in event.get("markets", []):
                        if mkt.get("closed", False):
                            continue

                        # V1 trades CTF token IDs; V2 trades position IDs.
                        tids = market_asset_ids(mkt)
                        if len(tids) < 2:
                            continue

                        # End time
                        end_str = event.get("endDate") or mkt.get("endDate") or ""
                        end_ts  = 0.0
                        if end_str:
                            try:
                                end_ts = datetime.fromisoformat(
                                    str(end_str).replace("Z", "+00:00")
                                ).timestamp()
                            except Exception:
                                pass
                        if end_ts == 0.0:
                            continue

                        secs_remaining = end_ts - now_ts
                        if secs_remaining < ENTRY_DELAY_S + 30:
                            continue
                        if secs_remaining > MAX_MARKET_REMAINING_S:
                            continue

                        liq = float(mkt.get("liquidity") or 0)
                        results.append({
                            "token_id_yes":   tids[0],
                            "token_id_no":    tids[1],
                            "title":          mkt.get("question") or event.get("title") or "",
                            "end_time":       end_ts,
                            "secs_remaining": secs_remaining,
                            "slug":           event.get("ticker") or event.get("slug") or "",
                            "market_id":      str(mkt.get("id") or ""),
                            "market_version": mkt.get("version"),
                            "event_id":       int(event.get("id") or 0),
                            "liquidity":      liq,
                        })
                except Exception:
                    continue

        logging.info(
            f"[AUTO_BTC] slug-scan {timeframe} ({len(slugs)} requests): "
            f"{len(results)} mercados open"
        )
        return results

    async def _find_active_market(
        self, direction: str, timeframe: str = "15m",
        asset_keywords: list = None,
    ) -> Optional[dict]:
        """
        v13: usa event-ID scan en lugar del endpoint Gamma /markets.
        El endpoint /markets NO indexa los mercados 'Bitcoin Up or Down' de corto plazo.
        """
        if asset_keywords is None:
            asset_keywords = ["btc", "bitcoin"]

        try:
            candidates = await self._scan_btc_updown_events(
                asset_keywords=asset_keywords,
                timeframe=timeframe,
            )

            if not candidates:
                logging.info(
                    f"[AUTO_BTC] _find_active_market: 0 candidatos {timeframe} "
                    f"({'+'.join(asset_keywords)})"
                )
                return None

            # Prefer markets with meaningful liquidity and appropriate window
            # Sort by secs_remaining ascending (pick most imminent = most traded)
            candidates.sort(key=lambda x: x["secs_remaining"])
            return candidates[0]

        except Exception as e:
            logging.warning(f"[AUTO_BTC] _find_active_market error: {e}")
            return None

    async def _find_daily_btc_market(self, current_btc_price: float) -> Optional[dict]:
        """
        v13: Find 'Bitcoin above $X on [date]' hourly markets via event ID scan.
        These markets resolve in 1-6h and have specific strike prices.
        We trade them when our TA direction aligns with the strike relationship.
        Strike window: ±6% of current BTC price.
        """
        import json as _json
        import re

        session = await self._get_session()
        now_ts  = time.time()

        try:
            # Scan recent event IDs for "bitcoin above" hourly price markets
            # (same ID range as "bitcoin up or down" markets)
            start_id = AutoBTC._event_scan_max_id + 500
            end_id   = max(0, start_id - 6000)
            step     = 50

            import asyncio
            candidates = []
            ids_to_check = list(range(start_id, end_id, -step))
            BATCH = 20

            for i in range(0, len(ids_to_check), BATCH):
                batch = ids_to_check[i:i+BATCH]
                reqs  = [
                    session.get(f"{GAMMA_API}/events/{eid}",
                                timeout=aiohttp.ClientTimeout(total=4))
                    for eid in batch
                ]
                responses = await asyncio.gather(*reqs, return_exceptions=True)

                for eid, resp in zip(batch, responses):
                    try:
                        if isinstance(resp, Exception): continue
                        if resp.status == 404: continue
                        event = await resp.json()
                        if not event or not isinstance(event, dict): continue

                        title = (event.get("title") or "").lower()
                        # Only "bitcoin above" hourly price checkpoint markets
                        if "bitcoin above" not in title: continue
                        if "up or down" in title: continue

                        if eid > AutoBTC._event_scan_max_id:
                            AutoBTC._event_scan_max_id = eid

                        for mkt in event.get("markets", []):
                            if mkt.get("closed", False): continue

                            tids_raw = mkt.get("clobTokenIds") or []
                            if isinstance(tids_raw, str):
                                try:    tids = _json.loads(tids_raw)
                                except: tids = []
                            else:
                                tids = tids_raw or []
                            if len(tids) < 2: continue

                            end_str = event.get("endDate") or mkt.get("endDate") or ""
                            end_ts  = 0.0
                            if end_str:
                                try:
                                    end_ts = datetime.fromisoformat(
                                        str(end_str).replace("Z", "+00:00")
                                    ).timestamp()
                                except Exception:
                                    pass
                            if end_ts == 0.0: continue

                            secs_remaining = end_ts - now_ts
                            if secs_remaining < 300: continue       # min 5 min
                            if secs_remaining > 6 * 3600: continue  # max 6h

                            # Extract strike from question
                            q = (mkt.get("question") or event.get("title") or "").lower()
                            strike_match = re.search(r'([0-9][0-9,]{3,})', q)
                            if not strike_match: continue
                            strike = float(strike_match.group(1).replace(",", ""))

                            pct_diff = abs(current_btc_price - strike) / current_btc_price
                            if pct_diff > 0.06: continue

                            # Get prices
                            prices_raw = mkt.get("outcomePrices") or "[0.5, 0.5]"
                            if isinstance(prices_raw, str):
                                try:    prices = _json.loads(prices_raw)
                                except: prices = [0.5, 0.5]
                            else:
                                prices = prices_raw or [0.5, 0.5]

                            yes_price = float(prices[0]) if prices else 0.5
                            no_price  = float(prices[1]) if len(prices) > 1 else 1 - yes_price

                            if yes_price > 0.92 or yes_price < 0.08: continue

                            candidates.append({
                                "token_id_yes":   tids[0],
                                "token_id_no":    tids[1],
                                "title":          mkt.get("question") or event.get("title") or "",
                                "slug":           event.get("ticker") or event.get("slug") or "",
                                "strike":         strike,
                                "yes_price":      yes_price,
                                "no_price":       no_price,
                                "secs_remaining": secs_remaining,
                                "pct_diff":       pct_diff,
                                "is_above":       "above" in q,
                                "market_type":    "daily",
                            })
                    except Exception:
                        continue

            if not candidates:
                logging.debug(
                    f"[AUTO_BTC] _find_daily_btc_market: 0 candidatos "
                    f"(BTC=${current_btc_price:,.0f}, strike ±6%)"
                )
                return None

            candidates.sort(key=lambda x: x["pct_diff"])
            best = candidates[0]
            logging.info(
                f"[AUTO_BTC] Daily BTC market: {best['title']} | "
                f"strike=${best['strike']:,.0f} BTC=${current_btc_price:,.0f} "
                f"diff={best['pct_diff']*100:.1f}% YES={best['yes_price']:.3f} "
                f"{best['secs_remaining']/3600:.1f}h"
            )
            return best

        except Exception as e:
            logging.warning(f"[AUTO_BTC] _find_daily_btc_market error: {e}")
            return None

    async def _handle_daily_market(
        self, market: dict, btc_price: float, indicators: dict,
        topdown_context: dict | None = None,
        market_pain_context: dict | None = None,
    ):
        """
        Enter a daily BTC price market using TA direction + strike relationship.

        Logic:
        - If BTC is BELOW strike AND TA is bullish -> buy YES (bet BTC will rise above)
        - If BTC is ABOVE strike AND TA is bearish -> buy NO (bet BTC will drop below)
        - If BTC is ABOVE strike AND TA is bullish -> buy YES (confirm BTC stays above)
        - If BTC is BELOW strike AND TA is bearish -> buy NO (confirm BTC stays below)
        """
        is_above_market = market["is_above"]  # True = "Will BTC be above $X?"
        strike = market["strike"]
        yes_price = market["yes_price"]
        no_price  = market["no_price"]

        # Determine TA direction from indicators
        bb_signal   = indicators.get("bb_signal_15m")
        sma5_signal = indicators.get("sma5_signal_15m")
        rsi_signal  = indicators.get("rsi_signal_15m")

        # Aggregate signals
        up_signals   = sum(1 for s in [bb_signal, sma5_signal, rsi_signal] if s == "UP")
        down_signals = sum(1 for s in [bb_signal, sma5_signal, rsi_signal] if s == "DOWN")

        if up_signals == 0 and down_signals == 0:
            logging.info(f"[AUTO_BTC] Daily market: sin senales TA — skip")
            return

        ta_bullish = up_signals > down_signals
        btc_above_strike = btc_price > strike

        # Decision matrix
        if is_above_market:
            if ta_bullish and not btc_above_strike:
                # BTC below strike, TA says up -> YES (bullish bet it will rise above)
                side = "YES"
                entry_price = yes_price
                token_id = market["token_id_yes"]
                signal_name = "DAILY_BTC_YES_RISING"
            elif not ta_bullish and btc_above_strike:
                # BTC above strike, TA says down -> NO (bearish bet it will drop below)
                side = "NO"
                entry_price = no_price
                token_id = market["token_id_no"]
                signal_name = "DAILY_BTC_NO_FALLING"
            elif ta_bullish and btc_above_strike:
                # BTC above strike, TA confirms up -> YES (momentum continues)
                side = "YES"
                entry_price = yes_price
                token_id = market["token_id_yes"]
                signal_name = "DAILY_BTC_YES_MOMENTUM"
            else:
                # BTC below strike, TA says down -> NO (confirmed below)
                side = "NO"
                entry_price = no_price
                token_id = market["token_id_no"]
                signal_name = "DAILY_BTC_NO_MOMENTUM"
        else:
            logging.debug("[AUTO_BTC] 'below' markets not supported yet")
            return

        # Price sanity
        if not (MIN_ENTRY_PRICE <= entry_price <= MAX_ENTRY_PRICE):
            logging.info(
                f"[AUTO_BTC] Daily {signal_name} skip: precio {entry_price:.3f} "
                f"fuera de [{MIN_ENTRY_PRICE},{MAX_ENTRY_PRICE}]"
            )
            return

        # Use STAKE_NORMAL for daily markets
        stake = STAKE_NORMAL

        logging.info(
            f"[AUTO_BTC] Daily signal {signal_name} | {market['title']} | "
            f"BTC=${btc_price:,.0f} strike=${strike:,.0f} | "
            f"{side}@{entry_price:.3f} stake=${stake:.2f}"
        )

        await self._place_trade(
            direction=side,
            token_id=token_id,
            price=entry_price,
            stake=stake,
            title=market["title"],
            signal_name=signal_name,
            atr=0.0,
            dual_tf=False,
            topdown_context=topdown_context,
            market_pain_context=market_pain_context,
        )

    async def _get_market_quote(self, token_id: str) -> Optional[dict[str, float]]:
        """Return the current executable best bid/ask for a CLOB token."""
        session = await self._get_session()
        try:
            async with session.get(
                f"{CLOB_API}/book",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            asks = sorted(data.get("asks", []), key=lambda x: float(x.get("price", 1)))
            if asks:
                bids = sorted(data.get("bids", []), key=lambda x: float(x.get("price", 0)), reverse=True)
                best_ask = float(asks[0]["price"])
                best_bid = float(bids[0]["price"]) if bids else 0.0
                limit_cap = min(MAX_ENTRY_PRICE, round(best_ask + FOK_SLIPPAGE_BUFFER, 2))
                depth_usdc = sum(
                    float(level["price"]) * float(level["size"])
                    for level in asks if float(level["price"]) <= limit_cap
                )
                quote = {
                    "best_ask": best_ask,
                    "best_bid": best_bid,
                    "spread": max(0.0, best_ask - best_bid) if best_bid else 0.0,
                    "quoted_at": time.time(),
                    "min_order_size": float(data.get("min_order_size") or 0),
                    "ask_depth_usdc_at_cap": depth_usdc,
                    "depth_price_cap": limit_cap,
                }
                self._quote_cache[token_id] = quote
                return quote
        except Exception as e:
            logging.debug(f"[AUTO_BTC] _get_market_quote error: {e}")
        return None

    async def _get_market_price(self, token_id: str) -> Optional[float]:
        """Return the executable best ask while retaining the full quote."""
        quote = await self._get_market_quote(token_id)
        return quote["best_ask"] if quote else None

        # ── Ejecucion de trades ───────────────────────────────────────────────────

    def _kelly_stake(self, *, price: float, signal_name: str, fallback: float) -> float:
        """Return a fractional-Kelly stake for the live BTC wallet.

        The historic fixed stakes were calibrated for a much larger bankroll.
        Live Kelly mode therefore sizes from the current collateral instead of
        carrying those dollar amounts into a smaller account.
        """
        if not self._live_kelly_mode or self._live_bankroll <= 0:
            return fallback
        win_prob = self._signal_win_probability(signal_name)
        if win_prob is None:
            return 0.0
        max_pct = 0.05 if "DUAL" in signal_name else 0.04
        return min(
            fallback,
            RiskManager.kelly_size(
                win_prob,
                price,
                self._live_bankroll,
                max_pct=max_pct,
            ),
        )

    def _signal_win_probability(self, signal_name: str) -> Optional[float]:
        """Resolve candidates only inside the explicitly enabled live pilot."""
        legacy = signal_win_probability(signal_name)
        if legacy is not None:
            return legacy
        if self._live_sma_pilot and signal_name == LIVE_PILOT_SMA_SIGNAL:
            return LIVE_PILOT_SMA_WIN_PROB
        if self._live_pilot and self._live_candidates:
            return LIVE_PILOT_CANDIDATE_WIN_PROB_BY_SIGNAL.get(signal_name)
        return None

    async def _place_trade(
        self,
        direction:   str,
        token_id:    str,
        price:       float,
        stake:       float,
        title:       str,
        signal_name: str,
        atr:         float,
        dual_tf:     bool,
        market_slug: str | None = None,
        market_id: str | None = None,
        market_version: str | None = None,
        rsi_oi_context: dict | None = None,
        topdown_context: dict | None = None,
        market_pain_context: dict | None = None,
    ) -> None:
        """Coloca una orden FOK en el CLOB."""

        candidate_id = uuid.uuid4().hex
        if CONFIG.dry_run:
            self._paper_ledger_write({
                "event": "candidate", "experiment_id": PAPER_EXPERIMENT_ID,
                "candidate_id": candidate_id, "signal": signal_name,
                "direction": direction, "token_id": token_id, "title": title,
                "signal_ts": int(time.time()), "requested_stake": stake,
                "quoted_price": price, "market_slug": market_slug,
            })

        def paper_decision(decision: str, reason: str, **details: object) -> None:
            if CONFIG.dry_run:
                quote = self._quote_cache.get(token_id, {})
                self._paper_ledger_write({
                    "event": "gate_decision", "experiment_id": PAPER_EXPERIMENT_ID,
                    "candidate_id": candidate_id, "signal": signal_name,
                    "direction": direction, "token_id": token_id, "title": title,
                    "decision": decision, "reason": reason,
                    "quote_best_ask": quote.get("best_ask"),
                    "quote_ts": quote.get("quoted_at"),
                    "fok_price_cap": details.pop("fok_price_cap", None),
                    "ask_depth_usdc_at_cap": quote.get("ask_depth_usdc_at_cap"),
                    "min_order_shares": quote.get("min_order_size"),
                    "stake": details.pop("stake", stake),
                    "simulated_fok": decision == "opened",
                    **details,
                })

        if self._persistence_incident:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_persistence_incident", reason="durable_state_unverified")
            paper_decision("rejected", "durable_state_unverified")
            return

        live_sma_pilot_signal = self._live_sma_pilot and signal_name == LIVE_PILOT_SMA_SIGNAL
        if not CONFIG.dry_run and is_paper_only_signal(signal_name) and not live_sma_pilot_signal:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_paper_only_signal", reason="sma5_paper_only")
            logging.info(f"[AUTO_BTC] SKIP {signal_name} — policy paper_only")
            return

        win_prob = self._signal_win_probability(signal_name)
        if win_prob is None and not CONFIG.dry_run:
            self._write_status(
                phase="trade_gate", signal=signal_name,
                last_action="skip_missing_signal_probability",
                reason="no_signal_specific_win_probability",
            )
            logging.info(f"[AUTO_BTC] SKIP {signal_name} — no signal-specific win probability")
            return

        if self._live_pilot and not self._live_kelly_mode:
            allow_candidate = (
                (signal_name in LIVE_PILOT_CANDIDATE_SIGNALS and self._live_candidates)
                or live_sma_pilot_signal
            )
            if not dual_tf and not allow_candidate:
                self._write_status(
                    phase="trade_gate",
                    signal=signal_name,
                    last_action="skip_live_pilot_gate",
                    reason="requires_dual_tf",
                )
                logging.info(
                    f"[AUTO_BTC] PILOT SKIP {signal_name} — requiere confirmación dual-TF"
                )
                return
            stake = min(stake, LIVE_CANDIDATE_STAKE)

        stake = self._kelly_stake(price=price, signal_name=signal_name, fallback=stake)
        if stake < 0.50:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_kelly_minimum", reason="kelly_below_minimum")
            logging.info(f"[AUTO_BTC] SKIP {signal_name} — Kelly ${stake:.2f} below exchange minimum")
            paper_decision("rejected", "kelly_below_minimum")
            return

        # Kill switch check
        killed = await self.ks.check(0.0, 0.0)
        if killed:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_kill_switch", reason="kill_switch")
            logging.info(f"[AUTO_BTC] SKIP {signal_name} — kill switch activo")
            paper_decision("rejected", "kill_switch")
            return

        # v9: Global deployment guard — don't exceed 85% of wallet across ALL modules
        try:
            from engine.modules.tg_commands import TG_STATE
            total_deployed = sum(float(p.get("size_usdc", 0))
                                 for p in TG_STATE.get("open_positions", {}).values())
            wallet_bal = TG_STATE.get("balance", 170.0)
            if wallet_bal > 0 and (total_deployed + stake) / wallet_bal > 0.85:
                self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_global_deploy_cap", reason="global_deploy_cap")
                logging.info(f"[AUTO_BTC] SKIP {signal_name} — global deploy "
                             f"${total_deployed:.0f}+${stake:.0f} > 85% of ${wallet_bal:.0f}")
                paper_decision("rejected", "global_deploy_cap")
                return
        except Exception:
            pass

        # Budget check
        if self._budget_remaining() < stake:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_budget", reason="budget_insuficiente")
            logging.warning(
                f"[AUTO_BTC] SKIP {signal_name} — budget insuficiente "
                f"(restante=${self._budget_remaining():.2f})"
            )
            paper_decision("rejected", "budget_insufficient")
            return

        # Max open positions
        max_open = MAX_OPEN_POS if self._live_kelly_mode else (1 if self._live_pilot else MAX_OPEN_POS)
        if len(self._open_positions) >= max_open:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_max_open_positions", reason="max_open_positions")
            logging.info(
                f"[AUTO_BTC] SKIP {signal_name} — max {max_open} posiciones abiertas"
            )
            paper_decision("rejected", "max_open_positions")
            return

        # Dedup: ya tenemos este token
        if token_id in self._open_positions:
            logging.debug(f"[AUTO_BTC] SKIP {signal_name} — token ya en posicion")
            paper_decision("rejected", "already_open")
            return
        if token_id in self._recent_signals:
            logging.debug(f"[AUTO_BTC] SKIP {signal_name} — senal reciente duplicada")
            paper_decision("rejected", "recent_duplicate")
            return

        # Price filter
        if not (MIN_ENTRY_PRICE <= price <= MAX_ENTRY_PRICE):
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_price_band", reason="price_out_of_band", market_price=round(float(price), 3))
            logging.info(
                f"[AUTO_BTC] SIGNAL {direction} ({signal_name}) "
                f"| price={price:.3f} | ATR={atr:.0f} "
                f"| skip: precio fuera de [{MIN_ENTRY_PRICE},{MAX_ENTRY_PRICE}]"
            )
            paper_decision("rejected", "price_out_of_band")
            return

        # The quote was read just before this call, but FOK orders can still be
        # killed if that best ask moves during signing/network transit. Allow one
        # cent of explicitly bounded slippage; all EV and position accounting use
        # this conservative executable cap.
        execution_price = min(
            MAX_ENTRY_PRICE,
            round(float(price) + FOK_SLIPPAGE_BUFFER, 2),
        )
        if execution_price < price:
            execution_price = price
        price = execution_price

        # The official SDK accepts an exact USDC amount for a market order.
        # Keep legacy precision handling only for the obsolete client path.
        if hasattr(self.client, "place_market_order"):
            stake_floor = max(MIN_ORDER_USDC, round(float(stake), 2))
            size = 0.0
        else:
            # PRECISION FIX v2: Use integer arithmetic to guarantee
        # maker_amount (USDC) has exactly ≤2 decimal places AND
        # taker_amount (shares) has exactly ≤4 decimal places.
        #
        # Root cause: float 1.4706 × 0.51 = 0.7500059999… → "0.750006" (6 decimals) → API rejects
        # Fix: work in integer cents so maker_cents / 100 is always exact.
        #
        # For price P (as P_cents/100) and size S (as S_ten_k/10000):
        #   maker = P_cents × S_ten_k / 1_000_000  → exact 2-decimal iff P_cents × S_ten_k % 10000 == 0
        #   i.e. S_ten_k must be a multiple of 10000 / gcd(P_cents, 10000)
        # Equivalent: find largest valid maker_cents ≤ stake such that maker_cents / P_cents is exact.
            price = round(price, 2)
            P_cents = round(price * 100)
            stake_cents = max(round(stake * 100), round(MIN_ORDER_USDC * 100))

            d = math.gcd(P_cents, 10000)
            step_cents = P_cents // d
            n_steps = int(stake_cents) // step_cents
            if n_steps == 0:
                n_steps = 1
            actual_maker_cents = n_steps * step_cents

            stake_floor = actual_maker_cents / 100
            size = round(actual_maker_cents / P_cents, 4)

        if stake_floor < MIN_ORDER_USDC:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_min_order", reason="below_clob_min_order", adjusted_stake=round(float(stake_floor), 2))
            logging.info(
                f"[AUTO_BTC] SKIP {signal_name} — stake ajustado ${stake_floor:.2f} "
                f"< ${MIN_ORDER_USDC} mínimo CLOB (price={price:.2f} step=${step_cents/100:.2f})"
            )
            paper_decision("rejected", "below_clob_min_order", stake=stake_floor, fok_price_cap=price)
            return

        quote = self._quote_cache.get(token_id)
        if quote:
            if time.time() - quote["quoted_at"] > 10:
                self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_stale_quote", reason="quote_older_than_10s")
                paper_decision("rejected", "quote_older_than_10s", stake=stake_floor, fok_price_cap=price)
                return
            min_shares = float(quote.get("min_order_size") or 0)
            if min_shares > 0 and stake_floor / price < min_shares:
                self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_order_below_min_shares", reason="order_below_book_minimum", min_shares=min_shares)
                paper_decision("rejected", "order_below_book_minimum", stake=stake_floor, fok_price_cap=price)
                return
            if float(quote.get("ask_depth_usdc_at_cap") or 0) + 1e-6 < stake_floor:
                self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_insufficient_book_depth", reason="fok_not_fillable_at_price_cap")
                paper_decision("rejected", "fok_not_fillable_at_price_cap", stake=stake_floor, fok_price_cap=price)
                return

        # EV calculation uses the executable size, including the exchange
        # minimum if fractional Kelly is below it.
        fee = stake_floor * FEE_RATE * (1 - price)
        ev_roi = expected_roi(win_prob=win_prob, price=price, fee_rate=FEE_RATE) if win_prob is not None else None
        ev = stake_floor * ev_roi if ev_roi is not None else None
        if ev_roi is not None and ev_roi < MIN_EV_ROI:
            self._write_status(phase="trade_gate", signal=signal_name, last_action="skip_low_ev", reason="ev_roi_below_floor", ev=round(float(ev), 4), ev_roi=round(float(ev_roi), 5), market_price=round(float(price), 3))
            logging.info(
                f"[AUTO_BTC] SIGNAL {direction} ({signal_name}) "
                f"| price={price:.3f} | ATR={atr:.0f} "
                f"| skip: EV ROI={ev_roi:.4%} < {MIN_EV_ROI:.4%}"
            )
            paper_decision("rejected", "ev_roi_below_floor", stake=stake_floor, fok_price_cap=price)
            return

        logging.info(
            f"[AUTO_BTC] >> TRADE  {signal_name} -> {title[:40]}  "
            f"${stake_floor:.2f} @ {price:.3f}  "
            f"EV={f'{ev:+.4f}' if ev is not None else 'unestimated'}"
            f"{' [DRY RUN]' if CONFIG.dry_run else ''}"
        )

        # Reserve before sending a live order so an accepted fill always has
        # budget and can be persisted locally.
        ok = await _gb.reserve(token_id, stake_floor, "AutoBTC")
        if not ok:
            self._write_status(phase="trade_post", signal=signal_name, last_action="skip_global_budget", reason="global_budget_agotado")
            logging.info(f"[AUTO_BTC] SKIP — GlobalBudget agotado")
            paper_decision("rejected", "global_budget_exhausted", stake=stake_floor, fok_price_cap=price)
            return

        reserved_cap = stake_floor
        order_id = "DRY_RUN"
        if not CONFIG.dry_run:
            try:
                from core.polymarket_execution import submit_fok_buy

                fill_receipt: dict[str, float] = {}
                loop  = asyncio.get_event_loop()
                accepted, order_id, rejection_reason = await loop.run_in_executor(
                    None,
                    lambda: submit_fok_buy(
                        self.client,
                        token_id=token_id,
                        amount=stake_floor,
                        max_price=price,
                        receipt=fill_receipt,
                    ),
                )
                if not accepted:
                    await _gb.release(token_id)
                    self._write_status(phase="trade_post", signal=signal_name, last_action="order_rejected", reason=rejection_reason)
                    logging.warning(
                        f"[AUTO_BTC] Orden rechazada: {rejection_reason}"
                    )
                    return
                if fill_receipt:
                    stake_floor = fill_receipt["making_amount"]
                    size = fill_receipt["taking_amount"]
                    price = stake_floor / size
                    ev_roi = expected_roi(win_prob=win_prob, price=price, fee_rate=FEE_RATE)
                    ev = stake_floor * ev_roi
                logging.info(
                    f"[AUTO_BTC] ORDER FILLED  {signal_name} -> {title[:35]}  "
                    f"${stake_floor:.2f} @ {price:.3f}  EV=+{ev:.4f}  [{order_id[:8]}]"
                )
            except Exception as e:
                await _gb.release(token_id)
                self._write_status(phase="trade_post", signal=signal_name, last_action="order_exception", reason=str(e))
                logging.warning(f"[AUTO_BTC] _place_trade CLOB error: {e}")
                return

        # Preserve the actual book quote used by paper and live accounting.
        quote = self._quote_cache.get(token_id, {})

        # Update state
        self._deployed_usdc += reserved_cap
        pos_dict = {
            "title":        title,
            "direction":    direction,
            "signal_name":  signal_name,
            "execution_mode": "PAPER" if CONFIG.dry_run else "LIVE",
            "token_id": token_id,
            "market_slug": market_slug,
            "market_id": market_id,
            "market_version": market_version,
            "p_win_estimated": win_prob,
            "probability_source": "legacy_exact_signal" if win_prob is not None else "unvalidated_paper_signal",
            "ev_model_usdc": ev,
            "entry_price":  price,
            "stake":        stake_floor,
            "budget_reserved": reserved_cap,
            "fee_rate":     FEE_RATE,
            "size":         size,
            "ts":           time.time(),
            "order_id":     order_id,
            "atr":          atr,
            "dual_tf":      dual_tf,
            "quote_best_ask": quote.get("best_ask"),
            "quote_best_bid": quote.get("best_bid"),
            "quote_spread": quote.get("spread"),
            "quote_ts": quote.get("quoted_at"),
            "book_min_order_shares": quote.get("min_order_size"),
            "book_ask_depth_usdc_at_cap": quote.get("ask_depth_usdc_at_cap"),
            "paper_fill_basis": "book_depth_at_limit" if quote and CONFIG.dry_run else None,
            "regime":       self._active_regime.get("label", "unknown"),
            "regime_features": self._active_regime,
            "rsi_oi_context": rsi_oi_context,
            "topdown_context": topdown_context,
            "topdown_signal_context": describe_signal_alignment(topdown_context, direction) if topdown_context else None,
            "market_pain_context": market_pain_context,
            "experiment_id": PAPER_EXPERIMENT_ID if CONFIG.dry_run else None,
            "candidate_id": candidate_id if CONFIG.dry_run else None,
        }
        self._open_positions[token_id] = pos_dict
        if not self._save_positions():
            self._persistence_incident = True
            self._write_status(phase="persistence_incident", signal=signal_name, last_action="persistence_incident", reason="open_position_snapshot_failed")
            self._journal_write({
                "ts": int(time.time()), "event": "persistence_incident",
                "reason": "open_position_snapshot_failed", "token_id": token_id,
                "signal": signal_name, "direction": direction,
                "execution_mode": "PAPER" if CONFIG.dry_run else "LIVE",
                "order_id": order_id, "budget_reserved": reserved_cap,
            })
            paper_decision("incident", "open_position_snapshot_failed", stake=stake_floor, fok_price_cap=price)
            # Paper state is entirely simulated, so do not retain an open
            # position whose durable snapshot failed.  A live fill remains in
            # memory for reconciliation, but all subsequent entries fail closed.
            if CONFIG.dry_run:
                self._open_positions.pop(token_id, None)
                self._deployed_usdc = max(0.0, self._deployed_usdc - reserved_cap)
                await _gb.release(token_id)
            return
        paper_decision("opened", "simulated_fok_fillable_at_cap", stake=stake_floor, fok_price_cap=price)
        self._write_status(
            phase="trade_open",
            signal=signal_name,
            last_action="trade_opened",
            title=title,
            direction=direction,
            market_price=round(float(price), 3),
            stake=round(float(stake_floor), 2),
            dual_tf=bool(dual_tf),
        )
        # v9: sync to TG_STATE so dashboard sees auto positions + capital util
        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE["open_positions"][token_id] = {
                "asset":           title, "size_usdc": stake_floor,
                "entry_price":     price, "live_price": price,
                "strategy":        "AUTO_BTC",
                "side":            direction,   # "UP" or "DOWN" — more informative than YES/NO
                "market_type":     "crypto_5m",
                "p_win_estimated": win_prob,
                "_open_ts":        time.time(),
            }
        except Exception:
            pass
        # Track recent signals (rolling set capped at 20)
        self._recent_signals.add(token_id)
        if len(self._recent_signals) > 20:
            oldest = next(iter(self._recent_signals))
            self._recent_signals.discard(oldest)

        # Journal
        self._journal_write({
            "ts":           int(time.time()),
            "signal":       signal_name,
            "execution_mode": "PAPER" if CONFIG.dry_run else "LIVE",
            "token_id": token_id,
            "market_slug": market_slug,
            "market_id": market_id,
            "market_version": market_version,
            "p_win_estimated": win_prob,
            "probability_source": "legacy_exact_signal" if win_prob is not None else "unvalidated_paper_signal",
            "ev_model_usdc": ev,
            "direction":    direction,
            "title":        title,
            "entry_price":  price,
            "stake":        stake_floor,
            "budget_reserved": reserved_cap,
            "outcome":      None,
            "pnl":          None,
            "atr":          round(atr, 2),
            "dual_tf":      dual_tf,
            "quote_best_ask": quote.get("best_ask"),
            "quote_best_bid": quote.get("best_bid"),
            "quote_spread": quote.get("spread"),
            "quote_ts": quote.get("quoted_at"),
            "book_min_order_shares": quote.get("min_order_size"),
            "book_ask_depth_usdc_at_cap": quote.get("ask_depth_usdc_at_cap"),
            "paper_fill_basis": "book_depth_at_limit" if quote and CONFIG.dry_run else None,
            "fee_rate":     FEE_RATE,
            "regime":       self._active_regime.get("label", "unknown"),
            "regime_features": self._active_regime,
            "rsi_oi_context": rsi_oi_context,
            "topdown_context": topdown_context,
            "topdown_signal_context": describe_signal_alignment(topdown_context, direction) if topdown_context else None,
            "market_pain_context": market_pain_context,
            "order_id":     order_id,
            "experiment_id": PAPER_EXPERIMENT_ID if CONFIG.dry_run else None,
            "candidate_id": candidate_id if CONFIG.dry_run else None,
        })
        from core.telegram_alerts import notify_trade_opened
        notify_trade_opened({
            "asset": title,
            "direction": direction,
            "size_usdc": stake_floor,
            "entry_price": price,
            "strategy": "AUTO_BTC",
            "execution_mode": "PAPER" if CONFIG.dry_run else "LIVE",
            "signal": signal_name,
            "market_slug": market_slug,
        })
        try:
            from core.event_bus import bus
            await bus.publish("TRADE_OPENED", {
                "token_id": token_id,
                "asset": title,
                "direction": direction,
                "size_usdc": stake_floor,
                "entry_price": price,
                "ev_net": ev,
                "strategy": "AUTO_BTC",
            })
        except Exception as event_error:
            logging.warning(f"[AUTO_BTC] open event publish error: {event_error}")

    # ── Logica de evaluacion de senales ───────────────────────────────────────

    async def _evaluate_signals_for_asset(
        self, asset_name: str, asset_cfg: dict
    ) -> None:
        """
        v10: evalua señales para BTC (único asset en este módulo).
        ETH → auto_eth.py (BB_STD=1.8, WR=53.5% backtest).
        """
        symbol       = asset_cfg["symbol"]
        asset_kw     = asset_cfg["market_kw"]
        asset_budget = asset_cfg.get("budget", STAKE_NORMAL * 2)
        tag          = f"[AUTO_BTC:{asset_name}]"

        now_ms = int(time.time() * 1000)
        higher = {}
        for interval in HIGHER_TIMEFRAMES:
            higher[interval] = await self._get_higher_timeframe(symbol, interval, now_ms)

        try:
            candles_15m, candles_5m = await asyncio.gather(
                self._fetch_candles(INTERVAL_15M, REGIME_CANDLES_15M, symbol=symbol),
                self._fetch_candles(INTERVAL_5M,  CANDLES_NEEDED, symbol=symbol),
            )
        except Exception as e:
            logging.warning(f"{tag} fetch error: {e}")
            return

        if len(candles_15m) < CANDLES_NEEDED or len(candles_5m) < CANDLES_NEEDED:
            return

        topdown_context = self._get_topdown_context(
            symbol, candles_15m, candles_5m, int(time.time() * 1000), higher,
        )
        if not topdown_context["complete"]:
            self._write_status(
                phase="topdown", asset=asset_name, symbol=symbol,
                topdown_context=topdown_context,
                last_action="skip_topdown_unavailable",
                reason="missing_closed_timeframe_history",
            )
            logging.warning(
                "%s skipping signals: top-down history unavailable for %s",
                tag, ",".join(topdown_context["missing_timeframes"]),
            )
            return

        # Publish latest BTC price to TG_STATE for dashboard charts
        try:
            from engine.modules.tg_commands import TG_STATE
            latest_close = candles_15m[-1].get("close") if candles_15m else None
            if latest_close is not None and asset_name == "BTC":
                TG_STATE["btc_price"] = float(latest_close)
        except Exception:
            pass

        signals = self._get_signals(candles_15m, candles_5m)
        market_pain_context = None
        if any(signals.get(name) is not None for name in (
            "bb_stochrsi_15m", "sma5_15m", "bb_stochrsi_5m", "rsi_15m",
        )):
            observed_at_ms = int(time.time() * 1000)
            candle_end_ms = int(candles_15m[-2]["ts"]) + 900_000
            positioning, options = await asyncio.gather(
                self._fetch_positioning_context(symbol, candle_end_ms, observed_at_ms),
                self._fetch_options_context(float(candles_15m[-2]["close"]), observed_at_ms)
                if asset_name == "BTC" else asyncio.sleep(0, result=None),
            )
            market_pain_context = {"perps": positioning, "options": options}
        self._active_regime = signals.get("regime_features") or {"label": "unknown"}
        self._record_scan(signals)
        hour    = signals["hour_utc"]
        atr_15m = signals["atr_15m"] or 0.0
        dual_tf         = signals["dual_tf"]
        high_conviction = signals["high_conviction"]
        last_close_15m = candles_15m[-2]["close"] if len(candles_15m) >= 2 else candles_15m[-1]["close"]

        self._write_status(
            phase="signals",
            asset=asset_name,
            symbol=symbol,
            hour_utc=hour,
            price=round(float(last_close_15m), 2),
            atr_15m=round(float(atr_15m), 2),
            rsi_15m=round(float(signals.get("rsi_val_15m") or 0.0), 2) if signals.get("rsi_val_15m") is not None else None,
            quiet_market=bool(signals.get("quiet_market")),
            vol_ok_15m=bool(signals.get("vol_ok_15m")),
            vol_ok_5m=bool(signals.get("vol_ok_5m")),
            bb_15m=signals.get("bb_stochrsi_15m"),
            sma5_15m=signals.get("sma5_15m"),
            rsi_signal_15m=signals.get("rsi_15m"),
            bb_5m=signals.get("bb_stochrsi_5m"),
            dual_tf=bool(dual_tf),
            regime=signals.get("regime"),
            regime_features=self._active_regime,
            topdown_context=topdown_context,
            market_pain_context=market_pain_context,
            rsi_oi_context=None,
            last_action="signals_ready",
            scans_today=self._scans_today,
            raw_signals_today=self._raw_signals_today,
        )

        if signals["excluded_hour"]:
            self._write_status(last_action="skip_excluded_hour", reason=f"excluded_hour_{hour}")
            return  # ya logueado en el primer asset

        # v8: ATR como % del precio (portable entre assets)
        # _get_signals() ya calculó atr_pct internamente; aquí no tenemos el precio
        # Usamos el check del propio _get_signals — si no hay señal, no hay trade
        # El log de skip ya ocurre dentro de _get_signals si no pasa el filtro ATR_PCT

        # ── MAX_LOSS_PER_ASSET guard: reset diario y check ────────────────────
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._losses_day != today_str:
            self._losses_day = today_str
            self._asset_losses_today = {a: 0.0 for a in self._assets}
            logging.info(f"[AUTO_BTC] Nuevo día {today_str} — pérdidas por asset reseteadas")
        if self._asset_losses_today.get(asset_name, 0.0) >= MAX_LOSS_PER_ASSET:
            self._write_status(
                last_action="skip_daily_loss_cap",
                reason=f"{asset_name}_daily_loss_cap",
                daily_loss=round(self._asset_losses_today[asset_name], 2),
            )
            logging.info(
                f"{tag} MAX_LOSS_PER_ASSET alcanzado "
                f"(${self._asset_losses_today[asset_name]:.2f} >= ${MAX_LOSS_PER_ASSET}) "
                f"— skip señales hoy para {asset_name}"
            )
            return

        executed_directions: set[str] = set()

        # ── Señal 1: BB+StochRSI 15m (con filtro de volumen) ─────────────────
        sig_bb = signals["bb_stochrsi_15m"]
        vol_ok = signals["vol_ok_15m"]
        if sig_bb is not None:
            if not vol_ok:
                self._write_status(last_action="skip_bb_no_volume", reason=f"{asset_name}_bb_no_volume", signal=sig_bb)
                logging.info(
                    f"{tag} SIGNAL {sig_bb} BB_STOCHRSI | skip: vol sin spike "
                    f"(vol_ok={vol_ok})"
                )
            else:
                is_eth_candidate = self._live_pilot and self._live_candidates and asset_name == "ETH"
                signal_name = (
                    "BB_STOCHRSI_15M_ETH" if is_eth_candidate
                    else (f"BB_STOCHRSI_DUAL_TF_{asset_name}" if dual_tf else f"BB_STOCHRSI_15M_{asset_name}")
                )
                stake_bb = min(
                    LIVE_CANDIDATE_STAKE if is_eth_candidate else (STAKE_HIGH_CONV if dual_tf else STAKE_NORMAL),
                    asset_budget,
                )
                # OPT-01 PAPER LOCK 2026-04-19: hardcoded paper. NO usar env var.
                # Para activar live: cambiar el `True` siguiente a `False` directamente en código.
                _OPT01_PAPER_LOCKED = True  # PAPER LOCK — irrompible vía env var
                if signals.get("quiet_market", False) and _OPT01_PAPER_LOCKED:
                    self._write_status(last_action="skip_opt01_paper_lock", reason=f"{asset_name}_quiet_market_paper_lock", signal=signal_name)
                    logging.info(
                        f"{tag} [PAPER-OPT01] {signal_name} — quiet market (ATR_pct<0.002, "
                        f"mult={VOL_SPIKE_MULT_QUIET}x). dir={sig_bb} — PAPER LOCKED en código."
                    )
                else:
                    market = await self._find_active_market(sig_bb, "15m", asset_keywords=asset_kw)
                    if market is None:
                        self._write_status(last_action="skip_bb_no_market_15m", reason=f"{asset_name}_bb_no_market_15m", signal=signal_name)
                        logging.info(f"{tag} SIGNAL {sig_bb} ({signal_name}) | skip: no hay mercado activo 15m")
                    else:
                        token_id = market["token_id_yes"] if sig_bb == "UP" else market["token_id_no"]
                        price    = await self._get_market_price(token_id)
                        if price is not None:
                            await self._place_trade(
                                direction=sig_bb, token_id=token_id, price=price,
                                stake=stake_bb, title=market["title"],
                                signal_name=signal_name, atr=atr_15m, dual_tf=(dual_tf and not is_eth_candidate),
                                market_slug=market.get("slug"), market_id=market.get("market_id"),
                                market_version=market.get("market_version"),
                                topdown_context=topdown_context,
                                market_pain_context=market_pain_context,
                            )
                            executed_directions.add(sig_bb)

        # ── Señal 2: SMA5 15m (independiente, sin filtro de volumen) ─────────
        sig_sma = signals["sma5_15m"]
        sma_signal_name = f"SMA5_15M_{asset_name}"
        allow_live_sma = self._live_sma_pilot and sma_signal_name == LIVE_PILOT_SMA_SIGNAL
        if (not self._live_pilot or not is_paper_only_signal(sma_signal_name) or allow_live_sma) and sig_sma is not None and sig_sma not in executed_directions:
            market = await self._find_active_market(sig_sma, "15m", asset_keywords=asset_kw)
            if market is None:
                self._write_status(last_action="skip_sma_no_market_15m", reason=f"{asset_name}_sma_no_market_15m", signal=f"SMA5_15M_{asset_name}")
                logging.info(f"{tag} SIGNAL {sig_sma} SMA5_15M | skip: no hay mercado activo 15m")
            else:
                token_id = market["token_id_yes"] if sig_sma == "UP" else market["token_id_no"]
                price    = await self._get_market_price(token_id)
                if price is not None:
                    await self._place_trade(
                        direction=sig_sma, token_id=token_id, price=price,
                        stake=LIVE_CANDIDATE_STAKE if allow_live_sma else STAKE_SMA5, title=market["title"],
                        signal_name=sma_signal_name, atr=atr_15m, dual_tf=False,
                        market_slug=market.get("slug"), market_id=market.get("market_id"),
                        market_version=market.get("market_version"),
                        topdown_context=topdown_context,
                        market_pain_context=market_pain_context,
                    )
                    executed_directions.add(sig_sma)

        # ── Señal 3: BB+StochRSI 5m — peso reducido ───────────────────────────
        # Backtest API: WR=57% en 5m vs 71% en 15m. Sin datos parquet 5m directos.
        # Solo actua si: hay spike vol 5m + sin trade 15m ya ejecutado en esa dir.
        sig_5m   = signals["bb_stochrsi_5m"]
        vol_5m   = signals["vol_ok_5m"]
        if (not self._live_pilot or not LIVE_PILOT_VALIDATED_CORE_ONLY) and sig_5m is not None and sig_5m not in executed_directions and vol_5m:
            market_5m = await self._find_active_market(sig_5m, "5m", asset_keywords=asset_kw)
            if market_5m is None:
                self._write_status(last_action="skip_bb_no_market_5m", reason=f"{asset_name}_bb_no_market_5m", signal=f"BB_5M_{asset_name}")
                logging.info(f"{tag} SIGNAL {sig_5m} BB_5M | skip: no hay mercado activo 5m")
            else:
                token_id = market_5m["token_id_yes"] if sig_5m == "UP" else market_5m["token_id_no"]
                price    = await self._get_market_price(token_id)
                if price is not None:
                    if price > MAX_ENTRY_PRICE_5M:
                        self._write_status(last_action="skip_5m_price_too_high", reason=f"{asset_name}_5m_price_too_high", signal=f"BB_5M_{asset_name}", market_price=round(float(price), 3))
                        logging.info(
                            f"{tag} SIGNAL {sig_5m} BB_5M | skip: precio {price:.3f} "
                            f"> max 5m {MAX_ENTRY_PRICE_5M} (15m threshold {MAX_ENTRY_PRICE})"
                        )
                    else:
                        await self._place_trade(
                            direction=sig_5m, token_id=token_id, price=price,
                            stake=STAKE_5M, title=market_5m["title"],
                            signal_name=f"BB_5M_{asset_name}", atr=atr_15m, dual_tf=False,
                            market_slug=market_5m.get("slug"), market_id=market_5m.get("market_id"),
                            market_version=market_5m.get("market_version"),
                            topdown_context=topdown_context,
                            market_pain_context=market_pain_context,
                        )

        # ── Señal 4: RSI extremo 15m — sin filtro de volumen ─────────────────
        sig_rsi = signals.get("rsi_15m")
        allow_live_btc_rsi = self._live_pilot and self._live_candidates and asset_name == "BTC"
        if (not self._live_pilot or not LIVE_PILOT_VALIDATED_CORE_ONLY or allow_live_btc_rsi) and sig_rsi is not None and sig_rsi not in executed_directions:
            rsi_oi_context = await self._fetch_rsi_oi_context(symbol, sig_rsi, candles_15m)
            self._write_status(rsi_oi_context=rsi_oi_context)
            market = await self._find_active_market(sig_rsi, "15m", asset_keywords=asset_kw)
            if market is None:
                self._write_status(last_action="skip_rsi_no_market_15m", reason=f"{asset_name}_rsi_no_market_15m", signal=f"RSI_15M_{asset_name}")
                logging.info(f"{tag} RSI={signals.get('rsi_val_15m', 0) or 0:.1f} signal {sig_rsi} | skip: no hay mercado activo 15m")
            else:
                token_id = market["token_id_yes"] if sig_rsi == "UP" else market["token_id_no"]
                price = await self._get_market_price(token_id)
                if price is not None:
                    await self._place_trade(
                        direction=sig_rsi, token_id=token_id, price=price,
                        stake=LIVE_CANDIDATE_STAKE if allow_live_btc_rsi else STAKE_RSI, title=market["title"],
                        signal_name=f"RSI_15M_{asset_name}", atr=atr_15m, dual_tf=False,
                        market_slug=market.get("slug"), market_id=market.get("market_id"),
                        market_version=market.get("market_version"),
                        rsi_oi_context=rsi_oi_context,
                        topdown_context=topdown_context,
                        market_pain_context=market_pain_context,
                    )
                    executed_directions.add(sig_rsi)

        # Legacy daily fallback is disabled for the 5m/15m live pilot.
        if (
            asset_name == "BTC"
            and not executed_directions
            and self.should_consider_daily_fallback()
        ):
            btc_price_now = candles_15m[-1]["close"] if candles_15m else None
            if btc_price_now:
                daily_market = await self._find_daily_btc_market(float(btc_price_now))
                if daily_market:
                    # Build indicators dict from signals for _handle_daily_market
                    daily_indicators = {
                        "bb_signal_15m":  signals.get("bb_stochrsi_15m"),
                        "sma5_signal_15m": signals.get("sma5_15m"),
                        "rsi_signal_15m":  signals.get("rsi_15m"),
                    }
                    await self._handle_daily_market(
                        daily_market, float(btc_price_now), daily_indicators,
                        topdown_context=topdown_context,
                        market_pain_context=market_pain_context,
                    )
                else:
                    self._write_status(last_action="idle_no_daily_market", reason="btc_no_daily_market")
        elif asset_name == "BTC" and not executed_directions and not any(
            signals.get(name) is not None
            for name in ("bb_stochrsi_15m", "sma5_15m", "bb_stochrsi_5m", "rsi_15m")
        ):
            self._write_status(
                last_action="idle_no_intraday_execution",
                reason="btc_no_5m_15m_execution",
            )

    async def _evaluate_signals(self) -> None:
        """v10: evalua señales para BTC (BTC-only desde v10)."""
        now_utc  = datetime.now(timezone.utc)
        hour_utc = now_utc.hour
        if hour_utc in EXCLUDED_HOURS_UTC:
            logging.info(f"[AUTO_BTC] SKIP hora excluida UTC {hour_utc}")
            return

        # Lanzar evaluación en paralelo para cada asset
        logging.info(f"[AUTO_BTC] Evaluando señales hora UTC={hour_utc}")
        await asyncio.gather(*[
            self._evaluate_signals_for_asset(name, cfg)
            for name, cfg in self._assets.items()
        ])

    def _record_scan(self, signals: dict) -> None:
        """Persist scan activity separately from executable orders."""
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if day != self._scan_day:
            self._scan_day = day
            self._scans_today = 0
            self._raw_signals_today = 0
        self._scans_today += 1
        self._raw_signals_today += sum(
            signals.get(name) is not None
            for name in ("bb_stochrsi_15m", "sma5_15m", "rsi_15m", "bb_stochrsi_5m")
        )

    # ── Monitor de posiciones ─────────────────────────────────────────────────

    async def _get_final_outcome(self, token_id: str, pos: dict) -> tuple[bool, str] | None:
        """Wait for Gamma to report a final 1/0 result for this exact token."""
        market_id = pos.get("market_id")
        slug = pos.get("market_slug") or legacy_market_slug(pos)
        if not market_id and not slug:
            return None
        url = f"{GAMMA_API}/markets/{market_id}" if market_id else f"{GAMMA_API}/events/slug/{slug}"
        session = await self._get_session()
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as response:
            if response.status != 200:
                return None
            payload = await response.json()
        markets = [payload] if market_id else payload.get("markets", []) if isinstance(payload, dict) else []
        for market in markets:
            if not isinstance(market, dict):
                continue
            won = resolved_token_won(market, token_id)
            if won is not None:
                return won, "gamma_closed_binary_outcome"
        return None

    async def _monitor_positions(self) -> None:
        """Verifica si los mercados abiertos ya resolvieron."""
        if not self._open_positions:
            return

        closed_tokens = []
        for token_id, pos in list(self._open_positions.items()):
            try:
                final = await self._get_final_outcome(token_id, pos)
                if final is None:
                    continue
                won, resolution_source = final

                stake     = pos["stake"]
                size      = pos["size"]
                entry_px  = pos["entry_price"]
                title     = pos["title"]
                direction = pos["direction"]

                from core.auto_btc_reporting import settlement_pnl
                pnl = settlement_pnl(
                    stake=stake,
                    entry_price=entry_px,
                    recorded_size=size,
                    won=won,
                    fee_rate=float(pos.get("fee_rate", FEE_RATE)),
                )

                dedup_key = f"token:{token_id}"
                legacy_key = f"legacy:{title}:{pos.get('signal_name')}:{direction}"
                new_resolution = dedup_key not in self._journaled_resolved and legacy_key not in self._journaled_resolved
                if new_resolution:
                    resolution_entry = {
                        "ts": int(time.time()),
                        "signal": pos["signal_name"],
                        "execution_mode": pos.get("execution_mode", "UNKNOWN_LEGACY"),
                        "token_id": token_id,
                        "market_slug": pos.get("market_slug") or legacy_market_slug(pos),
                        "market_id": pos.get("market_id"),
                        "market_version": pos.get("market_version"),
                        "order_id": pos.get("order_id"),
                        "resolution_source": resolution_source,
                        "p_win_estimated": pos.get("p_win_estimated"),
                        "probability_source": pos.get("probability_source"),
                        "ev_model_usdc": pos.get("ev_model_usdc"),
                        "direction": direction,
                        "title": title,
                        "entry_price": entry_px,
                        "stake": stake,
                        "outcome": "WIN" if won else "LOSS",
                        "pnl": round(pnl, 4),
                        "atr": round(pos.get("atr", 0.0), 2),
                        "dual_tf": pos.get("dual_tf", False),
                        "quote_best_ask": pos.get("quote_best_ask"),
                        "quote_best_bid": pos.get("quote_best_bid"),
                        "quote_spread": pos.get("quote_spread"),
                        "quote_ts": pos.get("quote_ts"),
                        "fee_rate": float(pos.get("fee_rate", FEE_RATE)),
                        "regime": pos.get("regime", "unknown"),
                        "regime_features": pos.get("regime_features", {}),
                        "rsi_oi_context": pos.get("rsi_oi_context"),
                        "topdown_context": pos.get("topdown_context"),
                        "topdown_signal_context": pos.get("topdown_signal_context"),
                        "market_pain_context": pos.get("market_pain_context"),
                    }
                    if not self._journal_write(resolution_entry):
                        # Retain the position and retry next cycle. Otherwise a
                        # settled outcome could disappear from evaluation data.
                        continue
                    self._journaled_resolved.add(dedup_key)
                    if (pos.get("execution_mode") == "PAPER" or CONFIG.dry_run) and pos.get("candidate_id"):
                        self._paper_ledger_write({
                            "event": "resolved",
                            "experiment_id": pos.get("experiment_id", PAPER_EXPERIMENT_ID),
                            "candidate_id": pos["candidate_id"],
                            "token_id": token_id,
                            "signal": pos.get("signal_name"),
                            "direction": direction,
                            "outcome": "WIN" if won else "LOSS",
                            "pnl": round(pnl, 4),
                            "resolution_source": resolution_source,
                            "opened_at": pos.get("ts"),
                        })

                self._total_trades += 1
                self._pnl_total    += pnl
                if won:
                    self._wins   += 1
                    logging.info(
                        f"[AUTO_BTC] [WIN]  {title[:45]}  "
                        f"+${pnl:.2f}  (WR: {self._wins}/{self._total_trades})"
                    )
                else:
                    self._losses += 1
                    logging.info(
                        f"[AUTO_BTC] [LOSS]  {title[:45]}  "
                        f"-${abs(pnl):.2f}  (WR: {self._wins}/{self._total_trades})"
                    )
                    # Acumular pérdida en KS por módulo (daily loss guard)
                    asyncio.create_task(self.ks.record_loss(abs(pnl)))
                    # Acumular pérdida del día por asset para MAX_LOSS_PER_ASSET
                    signal_name_pos = pos.get("signal_name", "")
                    for asset_name in self._assets:
                        if asset_name in signal_name_pos.upper():
                            self._asset_losses_today[asset_name] = (
                                self._asset_losses_today.get(asset_name, 0.0) + abs(pnl)
                            )
                            if self._asset_losses_today[asset_name] >= MAX_LOSS_PER_ASSET:
                                logging.warning(
                                    f"[AUTO_BTC] {asset_name} pérdidas acumuladas hoy "
                                    f"${self._asset_losses_today[asset_name]:.2f} >= "
                                    f"${MAX_LOSS_PER_ASSET} — señales pausadas para hoy"
                                )
                            break

                # Release budget
                self._deployed_usdc = max(0.0, self._deployed_usdc - pos.get("budget_reserved", stake))
                await _gb.release(token_id)
                closed_tokens.append(token_id)

                if new_resolution:
                    from core.telegram_alerts import notify_trade_closed
                    notify_trade_closed({
                        "asset": title,
                        "direction": direction,
                        "pnl_usdc": pnl,
                        "strategy": "AUTO_BTC",
                        "execution_mode": pos.get("execution_mode", "UNKNOWN_LEGACY"),
                        "signal": pos.get("signal_name"),
                        "market_slug": pos.get("market_slug"),
                    })
                    try:
                        from core.event_bus import bus
                        await bus.publish("TRADE_CLOSED", {
                            "token_id": token_id,
                            "asset": title,
                            "direction": direction,
                            "pnl_usdc": round(pnl, 4),
                            "entry_price": entry_px,
                            "exit_price": 1.0 if won else 0.0,
                            "duration_s": round(time.time() - pos.get("ts", time.time()), 1),
                            "strategy": "AUTO_BTC",
                        })
                    except Exception as event_error:
                        logging.warning(f"[AUTO_BTC] close event publish error: {event_error}")
                else:
                    logging.debug(f"[AUTO_BTC] journal dedup — token {token_id[:12]} ya registrado")

            except Exception as e:
                logging.warning(f"[AUTO_BTC] _monitor_positions token error: {e}")

        for token_id in closed_tokens:
            pos = self._open_positions.pop(token_id, None)
            self._save_positions()  # persist after closing
            # v9: sync close to TG_STATE (match auto_sol/auto_xrp pattern)
            try:
                from engine.modules.tg_commands import TG_STATE
                TG_STATE["open_positions"].pop(token_id, None)
            except Exception:
                pass

    # ── Posición persistence (survive restarts) ───────────────────────────────

    def _load_journaled_resolved(self) -> set[str]:
        """
        Read settled token IDs from this instance's journal. Old rows without a
        token ID retain title-based dedup for backward compatibility.
        """
        resolved: set[str] = set()
        try:
            path = Path(self._journal_file)
            if not path.exists():
                return resolved
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("outcome") in ("WIN", "LOSS"):
                    if entry.get("token_id"):
                        resolved.add(f"token:{entry['token_id']}")
                    elif entry.get("title"):
                        resolved.add(
                            f"legacy:{entry['title']}:{entry.get('signal')}:{entry.get('direction')}"
                        )
            if resolved:
                logging.info(
                    f"[AUTO_BTC] journal dedup: {len(resolved)} posiciones ya resueltas "
                    f"cargados desde disco — no se re-escribirán"
                )
        except Exception as e:
            logging.warning(f"[AUTO_BTC] _load_journaled_resolved error: {e}")
        return resolved

    def _load_positions(self) -> dict:
        """Load open positions from disk on startup."""
        try:
            path = Path(self._positions_file)
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data:
                    logging.info(f"[AUTO_BTC] Restauradas {len(data)} posiciones abiertas desde disco")
                return data
        except Exception as e:
            logging.warning(f"[AUTO_BTC] _load_positions error: {e}")
        return {}

    def _save_positions(self) -> bool:
        """Persist open positions atomically and report a durable-write failure."""
        try:
            path = Path(self._positions_file)
            path.parent.mkdir(exist_ok=True)
            pending = path.with_name(path.name + ".tmp")
            pending.write_text(json.dumps(self._open_positions, default=str), encoding="utf-8")
            os.replace(pending, path)
            return True
        except Exception as e:
            logging.warning(f"[AUTO_BTC] _save_positions error: {e}")
            return False

    # ── Journal ───────────────────────────────────────────────────────────────

    def _journal_write(self, entry: dict) -> bool:
        try:
            path = Path(self._journal_file)
            path.parent.mkdir(exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
            return True
        except Exception as e:
            logging.warning(f"[AUTO_BTC] journal_write error: {e}")
            return False

    def _paper_ledger_write(self, entry: dict) -> bool:
        """Append immutable paper experiment evidence; never used for orders."""
        try:
            path = Path(self._paper_ledger_file)
            path.parent.mkdir(exist_ok=True)
            record = {"recorded_at": datetime.now(timezone.utc).isoformat(), **entry}
            with open(path, "a", encoding="utf-8") as file:
                file.write(json.dumps(record, default=str, sort_keys=True) + "\n")
            return True
        except Exception as exc:
            logging.warning(f"[AUTO_BTC] paper ledger write error: {exc}")
            return False

    def _write_status(self, **fields) -> None:
        try:
            self._status.update(fields)
            self._status["ts"] = int(time.time())
            path = Path(self._status_file)
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(self._status, ensure_ascii=True), encoding="utf-8")
        except Exception as e:
            logging.debug(f"[AUTO_BTC] status_write error: {e}")

    # ── Loop principal ────────────────────────────────────────────────────────

    async def run(self) -> None:
        """Loop principal del AutoBTC."""
        logging.info("[AUTO_BTC] run() iniciado")

        last_eval_minute = -1
        session = await self._get_session()

        while True:
            try:
                # Esperar que kill switch no este activo
                if self.ks.state.triggered:
                    logging.info("[AUTO_BTC] Kill switch activo — pausado 30s")
                    await asyncio.sleep(30)
                    continue

                now = datetime.now(timezone.utc)

                # Evaluar senales al inicio de cada vela de 15min
                # (minutos 0, 15, 30, 45 UTC)
                current_15m_period = (now.minute // 15) * 15
                eval_key = now.hour * 100 + current_15m_period

                if eval_key != last_eval_minute:
                    # Esperar ENTRY_DELAY_S segundos despues del inicio de vela
                    secs_into_period = (now.minute % 15) * 60 + now.second
                    if secs_into_period >= ENTRY_DELAY_S:
                        last_eval_minute = eval_key
                        try:
                            await self._evaluate_signals()
                        except Exception as e:
                            logging.warning(f"[AUTO_BTC] _evaluate_signals: {e}")
                    else:
                        self._write_status(
                            phase="waiting_next_eval",
                            last_action="waiting_entry_delay",
                            secs_into_period=secs_into_period,
                            next_eval_in_s=max(0, ENTRY_DELAY_S - secs_into_period),
                        )

                # Monitor de posiciones cada ciclo (30s efectivo via sleep)
                try:
                    await self._monitor_positions()
                except Exception as e:
                    logging.warning(f"[AUTO_BTC] _monitor_positions: {e}")

                await asyncio.sleep(30)

            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"[AUTO_BTC] run() error inesperado: {e}", exc_info=True)
                await asyncio.sleep(60)
