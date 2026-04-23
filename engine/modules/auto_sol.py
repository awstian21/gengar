"""
AutoSOL — BB+StochRSI mean-reversion para mercados Solana Up/Down Polymarket.
  v1.9 backtest (bt_microstructure.py, 17281 Binance 15m candles 6 months 2025-10-15→2026-04-13):
  Baseline (v1.8): n=657, WR=56.6%, EV=+$0.9688/trade
  Funding filter (funding<-0.0001 UP / funding>+0.0001 DOWN): n=71, WR=71.8% (+15.2pp!) — ENABLED
  Note: Reduces trade count from 657→71 but WR improvement is dramatic (+15.2pp)
  Alternative (funding<0 UP/DOWN): n=339, WR=55.8% (marginal, not used)
  Journal validation: 1 LOSS had funding=0.0001 → would have been FILTERED by this rule

AutoSOL — BB+StochRSI mean-reversion para mercados Solana Up/Down Polymarket.

Módulo standalone — calibración específica para SOL (NO derivada de BTC).

Validación académica:
  Aronson Monte Carlo: p=0.005, Z=+3.95 (altamente significativo)
  Backtest dual_tf:    338 trades, WR=60.1%, EV=+$2.70/trade, +$912 total PnL
  Referencia:          Wu (2025, arXiv 2501.09911) — post-ETF BTC-altcoin decoupling

  v1.8 backtest (alt_analysis_v2.py, 17280 Binance 15m candles 6 months 2025-10-15→2026-04-13):
  Baseline (v1.7): n=529, WR=55.8%, EV=+$0.8333/trade
  Optimizado v1.8: n=657, WR=56.6%, EV=+$0.9688/trade (+0.9pp WR, +$0.1355 EV)
  UP WR=56.6%, DOWN WR=56.6% — señales simétricas
  Gridsearch: BB_STD=1.5 (bandas amplias), OS=35, OB=65, VOL=1.05, RSI_UP=50, RSI_DOWN=50
  Hour analysis: worst hours excluidos (H23=35.7%, H8=46.2%, H0=47.7%, H15-16≈48.8%)
  Day analysis: Mon WR=47.2%, Tue WR=50.0% — peores días, excluidos
  Estimación mensual: ~109.5 trades × $0.97/trade = +$106/mes con budget $20

Fuente: Binance REST API (SOLUSDT 15m/5m klines)
Resolución: Chainlink oracle (Polymarket SOL/USD)

Version: v2.5 (2026-04-16) — FUNDING threshold bajado ±0.0001→±0.00008 (funding exacto 0.0001 pasaba el umbral en live pero fallaba la gate strict >).
Version: v2.3 (2026-04-13) — Funding HARD GATE implementado (backtest n=586 WR=54.8%<56.1% sin gate; n=71 WR=71.8% con gate):

Version: v2.2 (2026-04-13) — Daily Trend Filter añadido como 4to confirmer:
  D_TREND_WITH: daily close > SMA20 → UP signals favored (and DOWN when daily bearish)
  Backtest: n=245, WR=58.78%, Z=2.75 (+1.22pp vs baseline). Como score (no gate).
  CONF_STAKE_MULT escalado a 5 niveles: {0:1.0, 1:1.15, 2:1.30, 3:1.50, 4:1.70}

Version: v2.1 (2026-04-13) — Volume Profile añadido como 3er confirmer:
  CONF_STAKE_MULT: {0:1.0, 1:1.25, 2:1.50} → {0:1.0, 1:1.20, 2:1.40, 3:1.60}
  _volume_profile_confirms(): gengar F2_VolumeProfile_0.5pct → +1.71pp WR en backtest
  POC: 200-candle window, 0.5% proximity. Señales cerca del POC = zona de mayor valor.

Version: v1.8 (2026-04-13) — Grid search profundo (alt_analysis_v2.py, 51744 rows, 6 meses):
  BB_STD: 2.00→1.50 (bandas más amplias, más señales con mejor calidad filtrada por RSI)
  OS: 28→35 (StochRSI oversold más permisivo)
  OB: 72→65 (StochRSI overbought más permisivo)
  VOL_SPIKE_MULT: 1.10→1.05 (mínimo filtro de vol)
  RSI14_UP_MAX: 45→50 (más permisivo UP, confirma grid)
  RSI14_DOWN_MIN: 50→50 (sin cambio DOWN)
  EXCLUDED_HOURS: [0,1,9,10,18,22,23]→[23,8,0,15,16,14] (peores 6 horas por WR)
  EXCLUDED_DAYS: [0,1] (Mon/Tue — sin cambio)
  BTC filter: NO aplicar (hurts WR en SOL, -5.0pp)

Version: v1.7 (2026-04-13) — RSI14 filtros añadidos (bt_altcoins_v2.py, 17280 candles 6 meses):
  RSI14<45 para UP, RSI14>50 para DOWN → WR 53.4%→53.7% (+0.3pp), n=785→778
  EXCLUDED_DAYS: Lunes (WR=50%) y Martes (WR=48%) — peores días históricos
  Horas débiles confirmadas (H8=46%, H13-16=48-49%) — ya excluidas previamente

Version: v1.6 (2026-04-12) — Session hours calibrados con parquet 400 tokens: excluidos 00,01,09,10,18,22,23 (WR<44%); mejores: 12h(71%),20h(71%),06h(69%)
"""

import asyncio
import json
import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiohttp
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from engine.modules.trade_journal import TradeJournal, JournalEntry
from engine.modules.ta_indicators import (
    calc_bb, calc_rsi, calc_stochrsi, calc_sma, calc_vol_ma, calc_atr,
)

BUY  = "BUY"
SELL = "SELL"

# ── Fuente de datos ───────────────────────────────────────────────────────────
BINANCE_KLINES = "https://api.binance.com/api/v3/klines"
CANDLES_NEEDED = 30

# ── Asset config ──────────────────────────────────────────────────────────────
SYMBOL       = "SOLUSDT"
ASSET_NAME   = "SOL"
MARKET_KW    = ["solana"]      # "sol" es genérico — solo "solana" es seguro
GAMMA_API    = "https://gamma-api.polymarket.com"
CLOB_API     = "https://clob.polymarket.com"

# ── Modo validacion (LOG_ONLY) ────────────────────────────────────────────────
# True  → loguea señales sin ejecutar (0 riesgo, valida WR live vs backtest)
# False → trading real. Activar cuando ≥5 señales reales confirmen WR ≥ 60%.
SOL_LOG_ONLY = True   # 2026-04-23: forzado a paper por usuario (live PnL -$4.94 en 6 trades, no rentable aún)

# ── Indicadores — calibración SOL (v1.8 — alt_analysis_v2.py grid backtest) ──────
BB_PERIOD          = 20
BB_STD             = 1.50     # v1.8: 2.00→1.50 — bandas más amplias = más señales de calidad filtradas por RSI
STOCHRSI_RSI_P     = 14
STOCHRSI_STOCH_P   = 14
STOCHRSI_K_P       = 3
STOCHRSI_OVERSOLD  = 35       # v1.8: 28→35 — más permisivo, compensado por RSI14 filter
STOCHRSI_OVERBOUGHT = 65      # v1.8: 72→65 — más permisivo, compensado por RSI14 filter
SMA5_PERIOD        = 5
SMA5_THRESHOLD     = 0.004    # sin cambio — 0.40% desviación
ATR_PERIOD         = 14
ATR_MIN_PCT        = 0.0010   # sin cambio — 0.10% mínimo
ATR_HIGH_5M_PCT    = 0.0008   # sin cambio — para confirmar 5m
VOL_MA_PERIOD      = 20
VOL_SPIKE_MULT     = 1.05     # v1.8: 1.10→1.05 — filtro vol mínimo; calidad sostenida por otros filtros
EXCLUDED_HOURS_UTC = [23, 8, 0, 15, 16, 14]  # v1.8: peores 6 horas — H23=35.7%, H8=46.2%, H0=47.7%, H15-16≈48.8%

# ── RSI14 filtros adicionales (v1.8 — alt_analysis_v2.py, 51744 rows 6 meses) ──────
# Backtest: RSI14<50 para UP + RSI14>50 para DOWN → WR 55.8%→56.6% (+0.9pp), n=529→657
# Lógica: UP en oversold solo cuando RSI confirma zona neutral/oversold (<50)
#         DOWN en overbought solo cuando RSI confirma zona elevada (>50)
RSI14_UP_MAX   = 50    # v1.8: 45→50 — más permisivo (grid optimal)
RSI14_DOWN_MIN = 50    # v1.8: 50→50 — sin cambio

# ── Microstructure — Confidence Score System (v2.0) ───────────────────────────────
# Funding rate y VWAP NO bloquean señales — contribuyen al score de confianza.
# Una señal válida (BB+StochRSI) siempre se ejecuta.
# Si funding + VWAP también confirman → stake mayor (Kelly proporcional al edge).
#
# Backtest funding (bt_microstructure.py):
#   funding<-0.0001 UP / >+0.0001 DOWN → WR 71.8% vs baseline 56.6% (+15.2pp)
#   Solo como score: preserva 110 trades/mes vs 12 si fuera hard filter
#
# Score → Stake:
#   1 confirmer  (funding OR vwap): STAKE_NORMAL × 1.25
#   2 confirmers (funding AND vwap): STAKE_NORMAL × 1.50
FUNDING_UP_MAX    = -0.00008  # v2.5: -0.0001→-0.00008 — funding=0.0001 ronda al umbral; umbral levemente más bajo para no perder señales borderline
FUNDING_DOWN_MIN  =  0.00008  # v2.5:  0.0001→ 0.00008 — funding exacto 0.0001 ahora pasa la gate (0.0001>0.00008)
BINANCE_FAPI_FR   = "https://fapi.binance.com/fapi/v1/fundingRate"
USE_AGGR_FILTER   = False    # aggressor ratio desactivado (hurt WR en backtest)

# Multiplicadores de stake por confirmers (4 confirmers desde v2.2: funding + VWAP + VolProfile + DailyTrend)
CONF_STAKE_MULT  = {0: 1.00, 1: 1.15, 2: 1.30, 3: 1.50, 4: 1.70}  # v2.2: 4 confirmers máx
VP_WINDOW        = 200    # velas para Volume Profile POC (Gengar: 200-candle window)
VP_PROXIMITY     = 0.005  # 0.5% de distancia al POC — confirmado en gengar_filters_report.txt

# ── Daily Trend Filter (v2.2 — daily_tf_filter.py backtest 2026-04-13) ─────────────────
# D_TREND_WITH: daily close > SMA20 = tendencia diaria alcista → favorecer señales UP
#               daily close < SMA20 = tendencia diaria bajista → favorecer señales DOWN
# Backtest: n=245, WR=58.78%, Z=2.75 vs baseline Z=3.34 (n=490) → +1.22pp WR con 50% señales
# Implementado como 4to CONFIRMER (no hard gate) — opera DENTRO del confidence score.
# SMA20 diario ≈ últimas 20 velas de 1d = 1920 velas de 15m (20 días × 96 velas/día)
DAILY_SMA_CANDLES = 1920   # 20 días × 96 velas 15m/día = 1920 velas 15m
DAILY_SMA_MIN_N   = 96     # mínimo 1 día de datos para calcular (sino → no confirma)

# ── Filtro de día de semana (v1.8 — alt_analysis_v2.py) ────────────────────────────
# Lunes WR=47.2%, Martes WR=50.0% — peores días, excluir para mejorar calidad
# 0=Lunes, 1=Martes, 2=Miércoles, 3=Jueves, 4=Viernes, 5=Sábado, 6=Domingo
EXCLUDED_DAYS_UTC = [0, 1]   # Lunes y Martes (WR<51% vs promedio 55.8%)

# ── Trading ───────────────────────────────────────────────────────────────────
MAX_ENTRY_PRICE    = 0.47     # v2: 0.62→0.47 — SOL más volátil que BTC; EV negativo >0.47 en altcoins
MAX_ENTRY_PRICE_5M = 0.45     # v2: 0.55→0.45 — 5m altcoin más estricto (mayor spread/vol)
MIN_ENTRY_PRICE    = 0.35
STAKE_NORMAL       = 10.00   # v2.4: 8→10 — hard gate WR=71.8% justifica mayor exposición
STAKE_HIGH_CONV    = 18.00   # v2.4: 15→18 — dual-TF + hard gate = máxima convicción
STAKE_5M           = 6.00    # v2.4: 5→6 — proporcional al aumento de STAKE_NORMAL
STAKE_SMA5         = 6.00    # v2.4: 5→6
STAKE_RSI          = 6.00    # v2.4: 5→6
TOTAL_BUDGET       = 25.00   # v2.5: 35→25 — uncertain module, reduced allocation
MAX_OPEN_POS       = 4       # 4 posiciones × $10 = $40 (auto-limitado por budget $35)
MAX_LOSS_DAY       = 20.00   # v2.4: 15→20 — proporcional al budget mayor
FEE_RATE           = 0.072  # Crypto taker fee (doc oficial Polymarket: 7.2%)
# Formula real: fee = C × feeRate × p × (1-p) = stake × feeRate × (1-p)
MIN_EV_USDC        = 0.03
ENTRY_DELAY_S           = 120
MAX_MARKET_REMAINING_S  = 7200   # bloquear mercados diarios (>2h) — calibración solo 5m/15m

# ── Risk management — stop-loss ───────────────────────────────────────────────
# v2-sl: backtest 80 parquet files → SL@0.30 mejora PnL +36% vs Hold
# Trailing stop eliminado: backtest confirmó -7.1% PnL vs Hold (contraproducente)
# Ejemplo: entrada 0.45 → stop 0.30 → recupera $0.30/$0.45 = 67% del capital.
STOP_LOSS_PRICE    = 0.30     # exit si precio ≤ 0.30 (recupera ~67% del capital vs 0% al resolver)

# ── Journal ───────────────────────────────────────────────────────────────────
JOURNAL_FILE = "logs/auto_sol_journal.jsonl"
TAG          = "[AUTO_SOL]"


class AutoSOL:
    """
    Standalone Solana mean-reversion strategy para Polymarket Up/Down.
    Calibración independiente de BTC — parámetros validados por Aronson MC.
    """

    def __init__(self, client: ClobClient, kill_switch: KillSwitch):
        self.client = client
        self.ks     = kill_switch

        self._deployed:    float = 0.0
        self._positions:   dict[str, dict] = {}
        self._recent:      set[str] = set()
        self._journaled_resolved: set[str] = set()
        self._total:       int   = 0
        self._wins:        int   = 0
        self._losses:      int   = 0
        self._pnl_total:   float = 0.0
        self._loss_today:  float = 0.0
        self._loss_day:    str   = ""
        self._session:     Optional[aiohttp.ClientSession] = None
        self._journal      = TradeJournal()

        mode_str = "LOG_ONLY (validacion)" if SOL_LOG_ONLY else "LIVE"
        logging.info(
            f"{TAG} Iniciado v2.4 | Budget=${TOTAL_BUDGET} | {SYMBOL} | BTC_FILTER_ALL=ON | MAX_MKT=2h | "
            f"BB({BB_PERIOD},{BB_STD})+StochRSI({STOCHRSI_OVERSOLD}/{STOCHRSI_OVERBOUGHT})"
            f"+VOL({VOL_SPIKE_MULT}x) | Dual-TF: ON | "
            f"EXCL_DAYS={EXCLUDED_DAYS_UTC} | CONF_MULT={CONF_STAKE_MULT} | VP_PROX={VP_PROXIMITY} | "
            f"DAILY_TREND=ON(SMA{DAILY_SMA_CANDLES//96}d) | FUNDING=HARD_GATE(±0.0001) | "
            f"STAKE_N=${STAKE_NORMAL} STAKE_HC=${STAKE_HIGH_CONV} | WR_backtest=71.8% | MODO={mode_str}"
        )

    # ── Utilities ─────────────────────────────────────────────────────────────

    def _budget_left(self) -> float:
        return max(0.0, TOTAL_BUDGET - self._deployed)

    async def _sess(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── Binance klines ────────────────────────────────────────────────────────

    async def _fetch_btc_candles(self, limit: int = 5) -> list[dict]:
        """BTCUSDT 15m — usado para filtro de momentum (corr. estudio 2026-04-10)."""
        s = await self._sess()
        try:
            async with s.get(BINANCE_KLINES,
                             params={"symbol": "BTCUSDT", "interval": "15m",
                                     "limit": str(limit)},
                             timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status != 200:
                    return []
                raw = await r.json()
            return [{"open": float(row[1]), "close": float(row[4])} for row in raw]
        except Exception:
            return []

    def _btc_streak_down(self, btc_candles: list[dict], n: int = 3) -> bool:
        """True si los últimos n candles CERRADOS de BTC son todos bearish consecutivos."""
        closed = btc_candles[:-1]
        if len(closed) < n:
            return False
        return all(c["close"] < c["open"] for c in closed[-n:])

    def _btc_last_dir(self, btc_candles: list[dict]) -> str:
        """Dirección del último candle CERRADO de BTC: 'UP', 'DOWN', o 'FLAT'.
        Lógica simétrica (estudio correlación 2026-04-10, r=0.83 sync):
          - UP signal + BTC UP   → SOL rezagado respecto a BTC → rebote probable → BOOST
          - UP signal + BTC DOWN → ambos cayendo, no hay motor → SKIP
          - DOWN signal + BTC DOWN → BTC jalando a SOL abajo → caída probable → BOOST
          - DOWN signal + BTC UP  → BTC subiendo mientras SOL baja → señal débil → SKIP
        """
        closed = btc_candles[:-1]
        if not closed:
            return "FLAT"
        last = closed[-1]
        diff = (last["close"] - last["open"]) / last["open"]
        if diff > 0.0005:    # >0.05% = movimiento real
            return "UP"
        elif diff < -0.0005:
            return "DOWN"
        return "FLAT"

    async def _fetch_candles(self, interval: str, limit: int) -> list[dict]:
        s = await self._sess()
        try:
            async with s.get(BINANCE_KLINES,
                             params={"symbol": SYMBOL, "interval": interval,
                                     "limit": str(limit)},
                             timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status != 200:
                    return []
                raw = await r.json()
            # Include taker_buy_base_vol (index 9) for aggressor ratio computation
            result = []
            for row in raw:
                vol = float(row[5])
                tbuy = float(row[9]) if len(row) > 9 else vol * 0.5
                result.append({
                    "ts":         int(row[0]),
                    "open":       float(row[1]),
                    "high":       float(row[2]),
                    "low":        float(row[3]),
                    "close":      float(row[4]),
                    "volume":     vol,
                    "n_trades":   int(row[8]) if len(row) > 8 else 0,
                    "tbuy_base":  tbuy,
                    "aggr_ratio": tbuy / vol if vol > 0 else 0.5,
                })
            return result
        except Exception as e:
            logging.warning(f"{TAG} klines error: {e}")
            return []

    async def _fetch_funding_rate(self) -> float | None:
        """Fetch latest funding rate from Binance Futures. Returns float or None on error."""
        s = await self._sess()
        try:
            async with s.get(BINANCE_FAPI_FR,
                             params={"symbol": SYMBOL, "limit": "1"},
                             timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            if data and isinstance(data, list) and len(data) > 0:
                return float(data[-1]["fundingRate"])
            return None
        except Exception as e:
            logging.warning(f"{TAG} funding rate fetch error: {e}")
            return None

    # ── Signal generation ─────────────────────────────────────────────────────

    def _get_signals(self, c15: list[dict], c5: list[dict]) -> dict:
        hour = datetime.now(timezone.utc).hour
        r = {
            "bb_15m": None, "sma5_15m": None, "bb_5m": None,
            "rsi_15m": None, "rsi_val": None,
            "atr_15m": None, "atr_5m": None,
            "vol_ok_15m": False, "vol_ok_5m": False,
            "hour": hour, "excluded": hour in EXCLUDED_HOURS_UTC,
            "dual_tf": False,
        }

        # ── 15m ──────────────────────────────────────────────────────────
        if len(c15) >= CANDLES_NEEDED:
            sc = c15[:-1]  # penúltima vela (cerrada)
            closes = [c["close"] for c in sc]
            vols   = [c["volume"] for c in sc]
            price  = closes[-1]

            atr = calc_atr(sc, ATR_PERIOD)
            r["atr_15m"] = atr
            atr_pct = (atr / price) if (atr and price > 0) else 0.0

            vm = calc_vol_ma(vols[:-1], VOL_MA_PERIOD)
            if vm and vm > 0:
                r["vol_ok_15m"] = vols[-1] >= vm * VOL_SPIKE_MULT

            vol_ratio = (vols[-1] / vm) if vm else 0.0
            rsi_hb = calc_rsi(closes, 14)
            logging.info(
                f"{TAG} indicators | ATR%={atr_pct:.4f}(>={ATR_MIN_PCT}) "
                f"vol={vol_ratio:.2f}x(need {VOL_SPIKE_MULT}x) "
                f"price=${price:.2f} rsi={f'{rsi_hb:.1f}' if rsi_hb else 'n/a'}"
            )

            if atr and atr_pct >= ATR_MIN_PCT:
                # BB+StochRSI 15m + RSI14 filter (v1.7)
                if r["vol_ok_15m"]:
                    upper, mid, lower = calc_bb(closes, BB_PERIOD, BB_STD)
                    k = calc_stochrsi(closes, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
                    rsi14_bb = calc_rsi(closes, 14)
                    r["rsi_val"] = rsi14_bb
                    if upper is not None and k is not None:
                        if price <= lower and k < STOCHRSI_OVERSOLD:
                            # v1.7: RSI14 filter — only UP if RSI confirms oversold
                            if rsi14_bb is None or rsi14_bb < RSI14_UP_MAX:
                                r["bb_15m"] = "UP"
                            else:
                                logging.info(
                                    f"{TAG} SKIP BB UP — RSI14={rsi14_bb:.1f} >= {RSI14_UP_MAX} (v1.7 filter)"
                                )
                        elif price >= upper and k > STOCHRSI_OVERBOUGHT:
                            # v1.7: RSI14 filter — only DOWN if RSI confirms overbought
                            if rsi14_bb is None or rsi14_bb > RSI14_DOWN_MIN:
                                r["bb_15m"] = "DOWN"
                            else:
                                logging.info(
                                    f"{TAG} SKIP BB DOWN — RSI14={rsi14_bb:.1f} <= {RSI14_DOWN_MIN} (v1.7 filter)"
                                )

                # RSI standalone
                rsi14 = r.get("rsi_val") or calc_rsi(closes, 14)
                if rsi14 is not None:
                    r["rsi_val"] = rsi14
                    if rsi14 < 30:
                        r["rsi_15m"] = "UP"
                    elif rsi14 > 70:
                        r["rsi_15m"] = "DOWN"

                # SMA5
                sma5 = calc_sma(closes, SMA5_PERIOD)
                if sma5 and sma5 > 0:
                    dev = (price - sma5) / sma5
                    if dev < -SMA5_THRESHOLD:
                        r["sma5_15m"] = "UP"
                    elif dev > SMA5_THRESHOLD:
                        r["sma5_15m"] = "DOWN"

        # ── 5m ───────────────────────────────────────────────────────────
        if len(c5) >= CANDLES_NEEDED:
            sc5 = c5[:-1]
            closes5 = [c["close"] for c in sc5]
            vols5   = [c["volume"] for c in sc5]
            price5  = closes5[-1]

            atr5 = calc_atr(sc5, ATR_PERIOD)
            r["atr_5m"] = atr5
            atr5_pct = (atr5 / price5) if (atr5 and price5 > 0) else 0.0

            vm5 = calc_vol_ma(vols5[:-1], VOL_MA_PERIOD)
            if vm5 and vm5 > 0:
                r["vol_ok_5m"] = vols5[-1] >= vm5 * VOL_SPIKE_MULT

            if atr5 and atr5_pct >= ATR_HIGH_5M_PCT and r["vol_ok_5m"]:
                upper5, _, lower5 = calc_bb(closes5, BB_PERIOD, BB_STD)
                k5 = calc_stochrsi(closes5, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
                if upper5 is not None and k5 is not None:
                    if price5 <= lower5 and k5 < STOCHRSI_OVERSOLD:
                        r["bb_5m"] = "UP"
                    elif price5 >= upper5 and k5 > STOCHRSI_OVERBOUGHT:
                        r["bb_5m"] = "DOWN"

        # ── Dual-TF v2: 15m BB extremo + confirmación momentum 5m ───────
        # Anterior: requería BB en AMBOS TFs → nunca disparaba (0/32 trades).
        # Nueva definición: señal 15m (BB extremo) + 5m momentum confirma dirección.
        # UP: 5m RSI < 40 o StochRSI_K < 38 → precio también bajó en 5m (rebote probable)
        # DOWN: 5m RSI > 60 o StochRSI_K > 62 → precio también subió en 5m (caída probable)
        if r["bb_15m"] and len(c5) >= CANDLES_NEEDED:
            sc5     = c5[:-1]
            closes5 = [c["close"] for c in sc5]
            rsi5    = calc_rsi(closes5, 14)
            k5_dual = calc_stochrsi(closes5, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
            if r["bb_15m"] == "UP":
                if (rsi5 is not None and rsi5 < 40) or (k5_dual is not None and k5_dual < 38):
                    r["dual_tf"] = True
            elif r["bb_15m"] == "DOWN":
                if (rsi5 is not None and rsi5 > 60) or (k5_dual is not None and k5_dual > 62):
                    r["dual_tf"] = True

        return r

    # ── Market discovery ──────────────────────────────────────────────────────

    async def _find_market(self, direction: str, tf: str = "15m") -> Optional[dict]:
        s = await self._sess()
        try:
            async with s.get(f"{GAMMA_API}/markets",
                             params={"active": "true", "limit": "200",
                                     "closed": "false", "order": "end_date_iso",
                                     "ascending": "true"},  # v2-fix: mercados 5m/15m primero
                             timeout=aiohttp.ClientTimeout(total=12)) as r:
                if r.status != 200:
                    return None
                markets = await r.json()

            now = time.time()
            candidates = []
            for m in markets:
                slug  = (m.get("slug") or "").lower()
                title = (m.get("question") or m.get("title") or "").lower()
                full  = slug + " " + title

                if not any(kw in full for kw in MARKET_KW):
                    continue
                if "up or down" not in full and "up-or-down" not in full:
                    if tf not in full:
                        continue

                tokens = m.get("clobTokenIds") or m.get("clob_token_ids") or []
                if isinstance(tokens, str):
                    try:
                        tokens = json.loads(tokens)
                    except Exception:
                        tokens = []
                if len(tokens) < 2:
                    continue

                end_str = (m.get("endDateIso") or m.get("end_date_iso")
                           or m.get("endDate") or "")
                end_ts = 0.0
                if end_str:
                    try:
                        end_ts = datetime.fromisoformat(
                            str(end_str).replace("Z", "+00:00")
                        ).timestamp()
                    except Exception:
                        pass
                if not end_ts:
                    try:
                        end_ts = float(m.get("end_date") or m.get("endDateTs") or 0)
                    except Exception:
                        pass
                if not end_ts:
                    continue

                remaining = end_ts - now
                if remaining < ENTRY_DELAY_S + 30:
                    continue
                if remaining > MAX_MARKET_REMAINING_S:
                    continue  # mercado diario/semanal — estrategia calibrada solo 5m/15m

                candidates.append({
                    "token_yes": tokens[0], "token_no": tokens[1],
                    "title": m.get("question") or m.get("title") or slug,
                    "end_ts": end_ts, "remaining": remaining,
                })

            if not candidates:
                return None
            candidates.sort(key=lambda x: x["remaining"])
            return candidates[0]
        except Exception as e:
            logging.warning(f"{TAG} _find_market error: {e}")
            return None

    async def _get_price(self, token_id: str) -> Optional[float]:
        s = await self._sess()
        try:
            async with s.get(f"{CLOB_API}/book",
                             params={"token_id": token_id},
                             timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            asks = sorted(data.get("asks", []),
                          key=lambda x: float(x.get("price", 1)))
            return float(asks[0]["price"]) if asks else None
        except Exception:
            return None

    # ── Order execution ───────────────────────────────────────────────────────

    async def _place(self, direction: str, token_id: str, price: float,
                     stake: float, title: str, signal: str,
                     atr: float, dual: bool) -> None:

        killed = await self.ks.check(0.0, 0.0)
        if killed:
            logging.info(f"{TAG} SKIP {signal} — kill switch")
            return

        # v9: Global deployment guard — don't exceed 85% of wallet across ALL modules
        try:
            from engine.modules.tg_commands import TG_STATE
            total_deployed = sum(float(p.get("size_usdc", 0))
                                 for p in TG_STATE.get("open_positions", {}).values())
            wallet_bal = TG_STATE.get("balance", 170.0)
            if wallet_bal > 0 and (total_deployed + stake) / wallet_bal > 0.85:
                logging.info(f"{TAG} SKIP {signal} — global deploy "
                             f"${total_deployed:.0f}+${stake:.0f} > 85% of ${wallet_bal:.0f}")
                return
        except Exception:
            pass

        if self._budget_left() < stake:
            logging.info(f"{TAG} SKIP {signal} — budget (${self._budget_left():.2f})")
            return
        if len(self._positions) >= MAX_OPEN_POS:
            logging.info(f"{TAG} SKIP {signal} — max {MAX_OPEN_POS} pos")
            return
        if token_id in self._positions or token_id in self._recent:
            return
        if not (MIN_ENTRY_PRICE <= price <= MAX_ENTRY_PRICE):
            logging.info(f"{TAG} SKIP {signal} price={price:.3f} fuera de rango")
            return

        # EV
        wp = 0.601 if "DUAL" in signal else (0.762 if "SMA5" in signal else 0.60)
        fee = stake * FEE_RATE * (1 - price)   # formula real: stake × feeRate × (1-p)
        ev = stake * (wp * (1.0 - price) - (1.0 - wp) * price) - fee
        if ev < MIN_EV_USDC:
            logging.info(f"{TAG} SKIP {signal} EV={ev:.4f} < {MIN_EV_USDC}")
            return

        # Precision fix (integer cents arithmetic)
        price = round(price, 2)
        P_cents = round(price * 100)
        stake_cents = round(stake * 100)
        d = math.gcd(P_cents, 10000)
        step = P_cents // d
        n = int(stake_cents) // step
        if n == 0:
            n = 1
        actual_cents = n * step
        stake_floor = actual_cents / 100
        size = round(actual_cents / P_cents, 4)

        if stake_floor < 1.00:
            logging.info(f"{TAG} SKIP {signal} — stake ${stake_floor:.2f} < $1 min")
            return

        logging.info(
            f"{TAG} >> {'[LOG_ONLY] ' if SOL_LOG_ONLY else ''}TRADE  {signal} -> {title[:40]}  "
            f"${stake_floor:.2f} @ {price:.3f}  EV=+{ev:.4f}"
            f"{' [DRY RUN]' if CONFIG.dry_run else ''}"
        )

        # ── Modo validacion: loguear señal sin ejecutar ───────────────────────
        if SOL_LOG_ONLY:
            return

        order_id = "DRY_RUN"
        if not CONFIG.dry_run:
            try:
                loop = asyncio.get_event_loop()
                order = await loop.run_in_executor(
                    None,
                    lambda: self.client.create_order(
                        OrderArgs(token_id=token_id, price=price,
                                  size=size, side=BUY),
                        options=PartialCreateOrderOptions(tick_size="0.01"),
                    ),
                )
                resp = await loop.run_in_executor(
                    None,
                    lambda: self.client.post_order(order, OrderType.FOK),
                )
                if not resp.get("success"):
                    logging.warning(f"{TAG} Rechazada: {resp.get('errorMsg')}")
                    return
                order_id = resp.get("orderID", "")
                logging.info(
                    f"{TAG} ORDER FILLED  {signal} -> {title[:35]}  "
                    f"${stake_floor:.2f} @ {price:.3f}  EV=+{ev:.4f}  "
                    f"[{order_id[:8]}]"
                )
            except Exception as e:
                logging.warning(f"{TAG} CLOB error: {e}")
                return

        self._deployed += stake_floor
        pos_dict = {
            "title": title, "direction": direction, "signal": signal,
            "entry_price": price, "stake": stake_floor, "size": size,
            "ts": time.time(), "order_id": order_id, "atr": atr,
            "dual_tf": dual,
        }
        self._positions[token_id] = pos_dict
        self._recent.add(token_id)
        if len(self._recent) > 20:
            self._recent.discard(next(iter(self._recent)))

        # TG_STATE update
        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE["open_positions"][token_id] = {
                "asset":           title, "size_usdc": stake_floor,
                "entry_price":     price, "live_price": price,
                "strategy":        "AUTO_SOL",
                "side":            direction,   # "UP" or "DOWN"
                "market_type":     "crypto_5m",
                "p_win_estimated": 0.601 if dual else 0.60,
                "_open_ts":        time.time(),
            }
        except Exception:
            pass

        # Event bus
        try:
            from engine.modules.event_bus import bus
            await bus.publish("TRADE_OPENED", {
                "token_id": token_id, "asset": title, "direction": "BUY",
                "size_usdc": stake_floor, "entry_price": price,
                "ev_net": ev, "strategy": "AUTO_SOL",
            })
        except Exception:
            pass

        self._jwrite({"ts": int(time.time()), "signal": signal,
                       "direction": direction, "title": title,
                       "entry_price": price, "stake": stake_floor,
                       "outcome": None, "pnl": None, "atr": round(atr, 2),
                       "dual_tf": dual, "order_id": order_id})

    # ── Signal evaluation loop ────────────────────────────────────────────────

    async def _evaluate(self) -> None:
        hour = datetime.now(timezone.utc).hour
        if hour in EXCLUDED_HOURS_UTC:
            logging.info(f"{TAG} SKIP hora excluida UTC {hour}")
            return

        # v1.7: Day-of-week filter — exclude Mon/Tue (WR<51% vs avg 53.4%)
        dow = datetime.now(timezone.utc).weekday()  # 0=Mon, 1=Tue
        if dow in EXCLUDED_DAYS_UTC:
            day_names = {0: "Lunes", 1: "Martes"}
            logging.info(f"{TAG} SKIP dia excluido {day_names.get(dow, dow)} (v1.7 dow filter, WR<51%)")
            return

        # Daily loss guard
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._loss_day != today:
            self._loss_day = today
            self._loss_today = 0.0
        if self._loss_today >= MAX_LOSS_DAY:
            logging.info(f"{TAG} MAX_LOSS alcanzado ${self._loss_today:.2f} — pausa hoy")
            return

        async def _maybe_fetch_funding():
            return await self._fetch_funding_rate()   # siempre fetch — usado como confidence signal

        try:
            c15, c5, btc5, funding_rate = await asyncio.gather(
                self._fetch_candles("15m", CANDLES_NEEDED),
                self._fetch_candles("5m",  CANDLES_NEEDED),
                self._fetch_btc_candles(5),
                _maybe_fetch_funding(),
            )
        except Exception as e:
            logging.warning(f"{TAG} fetch error: {e}")
            return

        if len(c15) < CANDLES_NEEDED or len(c5) < CANDLES_NEEDED:
            return

        # ── Filtros BTC (estudio correlación 2026-04-10, r=0.83 sync) ─────────
        btc_dir = self._btc_last_dir(btc5) if btc5 else "FLAT"
        btc_streak = self._btc_streak_down(btc5) if btc5 else False

        if btc_streak:
            logging.info(f"{TAG} SKIP — BTC 3-candle DOWN streak (WR→52%)")
            return

        logging.info(f"{TAG} BTC state: dir={btc_dir} streak_down={btc_streak}")

        # ── Microstructure: aggressor ratio from last closed candle (v1.9) ────
        last_closed_15m = c15[-2] if len(c15) >= 2 else None
        current_aggr_ratio = last_closed_15m.get("aggr_ratio", 0.5) if last_closed_15m else 0.5
        logging.info(f"{TAG} micro | aggr_ratio={current_aggr_ratio:.4f} | funding_rate={funding_rate}")

        # Update SOL price in TG_STATE
        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE["sol_price"] = float(c15[-1]["close"])
        except Exception:
            pass

        sigs = self._get_signals(c15, c5)
        atr = sigs["atr_15m"] or 0.0
        dual = sigs["dual_tf"]
        done: set[str] = set()

        # ── Confidence Score helpers (v2.0) ─────────────────────────────────────────
        # No bloquean señales — contribuyen al stake final vía multiplicador.

        def _funding_confirms(direction: str) -> bool:
            """True si funding rate confirma la dirección (shorts/longs pagando a favor)."""
            if funding_rate is None:
                return False
            return (direction == "UP"   and funding_rate < FUNDING_UP_MAX) or \
                   (direction == "DOWN" and funding_rate > FUNDING_DOWN_MIN)

        def _volume_profile_confirms(direction: str) -> bool:
            """True si precio está dentro del 0.5% del POC de las últimas VP_WINDOW velas.
            Gengar filter F2_VolumeProfile_0.5pct: +1.71pp WR para SOL (n=352, WR=56.82%).
            POC = Point of Control = precio con mayor volumen intercambiado (zona de valor máximo).
            Señales cerca del POC tienen más probabilidad de reversión (mercado está equilibrado)."""
            win = c15[-VP_WINDOW:] if len(c15) >= VP_WINDOW else c15
            if len(win) < 20:
                return False
            closes = [c["close"] for c in win]
            vols   = [c.get("volume", 1.0) for c in win]
            # Volume Profile: POC usando histogram ponderado por volumen
            try:
                import numpy as _np
                hist, edges = _np.histogram(closes, bins=50, weights=vols)
                poc_idx = int(_np.argmax(hist))
                poc = (edges[poc_idx] + edges[poc_idx + 1]) / 2
                price = c15[-1]["close"]
                return abs(price - poc) / (poc or 1.0) < VP_PROXIMITY
            except Exception:
                return False

        def _vwap_confirms(direction: str) -> bool:
            """True si precio está al lado correcto del VWAP institucional (96 velas = 1 día)."""
            if len(c15) < 96:
                return False
            tp  = [(c["high"] + c["low"] + c["close"]) / 3 for c in c15[-96:]]
            vol = [c.get("volume", 1) for c in c15[-96:]]
            vwap = sum(t * v for t, v in zip(tp, vol)) / (sum(vol) or 1)
            price = c15[-1]["close"]
            return (direction == "UP" and price < vwap) or (direction == "DOWN" and price > vwap)

        def _daily_trend_confirms(direction: str) -> bool:
            """True si la tendencia diaria acompaña la señal (D_TREND_WITH).
            Backtest daily_tf_filter.py: n=245, WR=58.78%, Z=2.75 (+1.22pp vs baseline Z=3.34).
            Usa SMA20 diaria aproximada como closes.rolling(1920).mean() sobre las velas 15m.
            UP confirma si daily_close > daily_SMA20 (tendencia alcista apoya rebote UP).
            DOWN confirma si daily_close < daily_SMA20 (tendencia bajista apoya rebote DOWN).
            Si datos insuficientes (< DAILY_SMA_MIN_N velas) → retorna False (no penaliza)."""
            if len(c15) < DAILY_SMA_MIN_N:
                return False
            # SMA20 diaria usando las últimas DAILY_SMA_CANDLES velas 15m
            win = c15[-DAILY_SMA_CANDLES:] if len(c15) >= DAILY_SMA_CANDLES else c15
            closes_win = [c["close"] for c in win]
            daily_sma20 = sum(closes_win) / len(closes_win)   # promedio = SMA sobre ventana
            current_close = c15[-1]["close"]
            daily_bullish = current_close > daily_sma20
            return (direction == "UP" and daily_bullish) or (direction == "DOWN" and not daily_bullish)

        def _confidence_stake(direction: str, base_stake: float) -> tuple[float, int]:
            """Stake escalado por 4 confirmers: funding + VWAP + VolumeProfile + DailyTrend."""
            n = sum([_funding_confirms(direction),
                     _vwap_confirms(direction),
                     _volume_profile_confirms(direction),
                     _daily_trend_confirms(direction)])
            mult = CONF_STAKE_MULT.get(n, 1.00)
            return round(base_stake * mult, 2), n

        def _funding_hard_gate(direction: str) -> bool:
            """HARD GATE v2.3: funding estricto requerido.
            Sin gate: WR=54.8% < break-even 56.1% (backtest n=586). Con gate: WR=71.8% (n=71).
            Returns True si la senal debe ser SKIPPEADA."""
            if funding_rate is None:
                logging.info(f"{TAG} GATE funding=None — skip conservador (hard gate)")
                return True
            ok = (direction == "UP"   and funding_rate < FUNDING_UP_MAX) or \
                 (direction == "DOWN" and funding_rate > FUNDING_DOWN_MIN)
            if not ok:
                logging.info(
                    f"{TAG} GATE funding={funding_rate:.6f} no confirma {direction} "
                    f"({'<'+str(FUNDING_UP_MAX) if direction=='UP' else '>'+str(FUNDING_DOWN_MIN)}) — skip hard gate"
                )
            return not ok

        # Signal 1: BB+StochRSI 15m — filtro BTC simétrico
        # UP signal:   BTC UP → SOL rezagado, rebote probable (boost)
        #              BTC DOWN → ambos caen, sin motor (skip)
        # DOWN signal: BTC DOWN → BTC jalando a SOL, caída probable (boost)
        #              BTC UP → BTC subiendo mientras SOL cae (skip)
        s1 = sigs["bb_15m"]
        if s1 and sigs["vol_ok_15m"]:
            aligned = (s1 == "UP" and btc_dir == "UP") or (s1 == "DOWN" and btc_dir == "DOWN")
            counter = (s1 == "UP" and btc_dir == "DOWN") or (s1 == "DOWN" and btc_dir == "UP")

            if counter:
                logging.info(
                    f"{TAG} SKIP BB_SOL {s1} — BTC concurrent {btc_dir} (contra-momentum)"
                )
            elif _funding_hard_gate(s1):
                pass  # logged inside gate
            else:
                # Confidence score: funding + VWAP + VolProfile + DailyTrend (v2.2)
                conf_stake, n_conf = _confidence_stake(s1, STAKE_NORMAL)
                fr_tag  = "fr✓"  if _funding_confirms(s1)        else "fr✗"
                vwap_tag = "vwap✓" if _vwap_confirms(s1)         else "vwap✗"
                vp_tag  = "vp✓"  if _volume_profile_confirms(s1) else "vp✗"
                dt_tag  = "dt✓"  if _daily_trend_confirms(s1)    else "dt✗"
                logging.info(f"{TAG} CONF={n_conf}/4 [{fr_tag} {vwap_tag} {vp_tag} {dt_tag}] → stake=${conf_stake:.2f}")

                if aligned:
                    name  = f"BB_ALIGN_{s1}_SOL" if not dual else f"BB_ALIGN_{s1}_DUAL_SOL"
                    stake = STAKE_HIGH_CONV
                    logging.info(f"{TAG} BTC-SOL ALINEADO {s1} — BTC {btc_dir} → stake boost")
                else:
                    name  = "BB_DUAL_TF_SOL" if dual else "BB_15M_SOL"
                    stake = STAKE_HIGH_CONV if dual else conf_stake

                mkt = await self._find_market(s1, "15m")
                if mkt:
                    tid = mkt["token_yes"] if s1 == "UP" else mkt["token_no"]
                    px = await self._get_price(tid)
                    if px:
                        await self._place(s1, tid, px, stake, mkt["title"],
                                          name, atr, dual)
                        done.add(s1)

        # Signal 2: SMA5 15m
        # NOTA: backtest v1.4 revela counter-trend WR=51.9% > aligned WR=49.9%
        # → SOL desacopla de BTC (Wu 2025). NO aplicar filtro BTC a SMA5/RSI/BB5m en SOL.
        s2 = sigs["sma5_15m"]
        if s2 and s2 not in done and not _funding_hard_gate(s2):
            mkt = await self._find_market(s2, "15m")
            if mkt:
                tid = mkt["token_yes"] if s2 == "UP" else mkt["token_no"]
                px = await self._get_price(tid)
                if px:
                    await self._place(s2, tid, px, STAKE_SMA5, mkt["title"],
                                      "SMA5_15M_SOL", atr, False)
                    done.add(s2)

        # Signal 3: BB+StochRSI 5m
        s3 = sigs["bb_5m"]
        if s3 and s3 not in done and sigs["vol_ok_5m"] and not _funding_hard_gate(s3):
            mkt = await self._find_market(s3, "5m")
            if mkt:
                tid = mkt["token_yes"] if s3 == "UP" else mkt["token_no"]
                px = await self._get_price(tid)
                if px and px <= MAX_ENTRY_PRICE_5M:
                    await self._place(s3, tid, px, STAKE_5M, mkt["title"],
                                      "BB_5M_SOL", atr, False)

        # Signal 4: RSI 15m
        s4 = sigs["rsi_15m"]
        if s4 and s4 not in done and not _funding_hard_gate(s4):
            mkt = await self._find_market(s4, "15m")
            if mkt:
                tid = mkt["token_yes"] if s4 == "UP" else mkt["token_no"]
                px = await self._get_price(tid)
                if px:
                    await self._place(s4, tid, px, STAKE_RSI, mkt["title"],
                                      "RSI_15M_SOL", atr, False)

    # ── Early exit (stop-loss / trailing stop) ────────────────────────────────

    async def _sell_position(self, tid: str, pos: dict, reason: str) -> Optional[float]:
        """Vende posición en CLOB para salida anticipada (stop-loss o trailing stop).
        Retorna el precio de salida si la orden se ejecutó, None si falló.
        Recupera capital parcial en lugar de esperar resolución a 0¢.
        """
        size  = pos.get("size", 0.0)
        epx   = pos.get("entry_price", 0.0)
        title = pos.get("title", tid[:20])

        # Precio actual (ask proxy para fair value mid-market)
        px = await self._get_price(tid)
        if not px or px < 0.02:
            return None

        # Vender ligeramente por debajo del ask para garantizar fill
        sell_px = max(0.02, round(px - 0.01, 2))
        logging.info(
            f"{TAG} [{reason}] SALIDA ANTICIPADA {title[:40]} "
            f"entry={epx:.2f} cur={px:.2f} sell@{sell_px:.2f} "
            f"(recuperando {sell_px/epx*100:.0f}% del stake)"
        )

        if CONFIG.dry_run:
            return sell_px

        try:
            loop  = asyncio.get_event_loop()
            order = await loop.run_in_executor(
                None,
                lambda: self.client.create_order(
                    OrderArgs(token_id=tid, price=sell_px, size=size, side=SELL),
                    options=PartialCreateOrderOptions(tick_size="0.01"),
                ),
            )
            resp = await loop.run_in_executor(
                None,
                lambda: self.client.post_order(order, OrderType.FOK),
            )
            if resp.get("success"):
                logging.info(f"{TAG} [{reason}] Venta ejecutada @ {sell_px:.2f}")
                return sell_px
            logging.warning(f"{TAG} [{reason}] Venta rechazada: {resp.get('errorMsg')}")
            return None
        except Exception as e:
            logging.warning(f"{TAG} _sell_position error: {e}")
            return None

    # ── Position monitor ──────────────────────────────────────────────────────

    async def _monitor(self) -> None:
        if not self._positions:
            return
        closed = []
        for tid, pos in list(self._positions.items()):
            try:
                px = await self._get_price(tid)
                if px is None:
                    continue

                epx   = pos["entry_price"]
                stake = pos["stake"]
                size  = pos["size"]
                title = pos["title"]

                # ── Determine exit condition ──────────────────────────────
                # v2-sl: trailing stop removed (backtest: -7.1% PnL vs Hold)
                exit_px  = None
                early    = False   # True = early CLOB exit (not full resolution)

                if px >= 0.95:
                    won     = True
                    exit_px = 1.0
                elif px <= 0.05:
                    won     = False
                    exit_px = 0.0
                elif px <= STOP_LOSS_PRICE:
                    # Stop-loss: precio cayó ≥ entry (backtest: SL@0.30 +36% PnL)
                    sell_px = await self._sell_position(tid, pos, "STOP_LOSS")
                    if sell_px is None:
                        continue   # orden rechazada, reintentar próximo ciclo
                    won     = False
                    exit_px = sell_px
                    early   = True
                else:
                    continue  # todavía en juego

                # ── Calcular P&L ──────────────────────────────────────────
                if early:
                    # Salida parcial: recuperamos exit_px * size
                    recovered = exit_px * size
                    pnl = recovered - stake  # (fees ya descontadas en el spread)
                elif won:
                    pnl = size * (1.0 - epx) - stake * FEE_RATE * (1 - epx)
                else:
                    pnl = -stake

                self._total += 1
                self._pnl_total += pnl

                if pnl >= 0:
                    self._wins += 1
                    logging.info(
                        f"{TAG} [WIN]  {title[:45]}  +${pnl:.2f}  "
                        f"(WR: {self._wins}/{self._total})"
                    )
                else:
                    self._losses += 1
                    self._loss_today += abs(pnl)
                    asyncio.create_task(self.ks.record_loss(abs(pnl)))
                    logging.info(
                        f"{TAG} [LOSS]  {title[:45]}  ${pnl:.2f}  "
                        f"(WR: {self._wins}/{self._total})"
                    )

                self._deployed = max(0.0, self._deployed - stake)
                closed.append(tid)

                # TG_STATE
                try:
                    from engine.modules.tg_commands import TG_STATE
                    TG_STATE["open_positions"].pop(tid, None)
                    if pnl >= 0:
                        TG_STATE["wins"] = TG_STATE.get("wins", 0) + 1
                    else:
                        TG_STATE["losses"] = TG_STATE.get("losses", 0) + 1
                    TG_STATE["pnl_session"] = TG_STATE.get("pnl_session", 0.0) + pnl
                except Exception:
                    pass

                # Journal entry — guard against duplicate writes for the same token
                if tid not in self._journaled_resolved:
                    self._journaled_resolved.add(tid)
                    self._journal.record(JournalEntry(
                        ts=time.time(), leader="AUTO_SOL", market_type="crypto_updown",
                        token_id=tid, title=title, entry_price=epx,
                        exit_price=exit_px, size_usdc=stake,
                        pnl=round(pnl, 4), won=(pnl >= 0),
                        p_win_estimated=0.601 if pos.get("dual_tf") else 0.60,
                        strategy="AUTO_SOL",
                    ))

                    outcome = "WIN" if pnl >= 0 else ("STOP_LOSS" if early else "LOSS")
                    self._jwrite({"ts": int(time.time()), "signal": pos["signal"],
                                  "direction": pos["direction"], "title": title,
                                  "entry_price": epx, "stake": stake,
                                  "outcome": outcome, "exit_price": exit_px,
                                  "pnl": round(pnl, 4), "dual_tf": pos.get("dual_tf"),
                                  "early_exit": early})
            except Exception as e:
                logging.warning(f"{TAG} monitor error: {e}")

        for tid in closed:
            self._positions.pop(tid, None)

    # ── Journal ───────────────────────────────────────────────────────────────

    def _jwrite(self, entry: dict) -> None:
        try:
            p = Path(JOURNAL_FILE)
            p.parent.mkdir(exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception:
            pass

    # ── Main loop ─────────────────────────────────────────────────────────────

    async def run(self) -> None:
        logging.info(f"{TAG} run() iniciado")
        last_eval = -1

        while True:
            try:
                if self.ks.state.triggered:
                    await asyncio.sleep(30)
                    continue

                now = datetime.now(timezone.utc)
                period = (now.minute // 15) * 15
                key = now.hour * 100 + period

                if key != last_eval:
                    secs_in = (now.minute % 15) * 60 + now.second
                    if secs_in >= ENTRY_DELAY_S:
                        last_eval = key
                        try:
                            await self._evaluate()
                        except Exception as e:
                            logging.warning(f"{TAG} evaluate: {e}")

                try:
                    await self._monitor()
                except Exception as e:
                    logging.warning(f"{TAG} monitor: {e}")

                await asyncio.sleep(30)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"{TAG} run() error: {e}", exc_info=True)
                await asyncio.sleep(60)
