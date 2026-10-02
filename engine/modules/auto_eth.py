"""
AutoETH — BB+StochRSI mean-reversion para mercados ETH Up/Down Polymarket.
  v1.8 cambios (2026-04-16):
  BB_STD: 1.5→2.0 (señales más selectivas, AutoBTC usa 2.25 con WR=87%)
  EXCLUDED_HOURS: [22,1,19,3,13,16]→[22,1] (solo excluir horas con WR<46%)
  BTC conflict: hard skip→stake×0.5 (mean-reversion se beneficia de divergencia BTC-ETH)

  v1.6 backtest (bt_microstructure.py, 17281 Binance 15m candles 6 months 2025-10-15→2026-04-13):
  Baseline (v1.5): n=544, WR=60.5%, EV=+$1.5797/trade
  Funding filter (funding<0 UP / funding>0 DOWN): n=241, WR=63.9% (+3.4pp) — ENABLED
  Note: Reduces trade count from 544→241 but WR improvement meets threshold (+3.4pp >= 1.5pp)
  Alternative (funding<-0.0001 UP / funding>+0.0001 DOWN): n=8 — too few trades

AutoETH — BB+StochRSI mean-reversion para mercados ETH Up/Down Polymarket.

Módulo standalone — calibración específica para ETH.

Validación:
  Backtest bt_eth_v1_results.csv:
    n=99, WR=53.54%, EV=+$0.0254/trade @ entry_price=0.50
  ETH es simétrico — no hay sesgo asimétrico como XRP.
  Correlación BTC-ETH 15m: ~0.78 → filtro BTC momentum activo (solo DOWN signals).

  v1.5 backtest (alt_analysis_v2.py, 17280 Binance 15m candles 6 months 2025-10-15→2026-04-13):
  Baseline (v1.4): n=633, WR=57.5%, EV=+$1.1086/trade
  Optimizado v1.5: n=544, WR=60.5%, EV=+$1.5797/trade (+3.0pp WR, +$0.4711 EV)
  UP WR=61.4%, DOWN WR=59.8% — señales UP mejoraron con nuevo gridsearch
  Gridsearch: BB_STD=1.5, OS=35, OB=65, VOL=1.05, RSI_UP=50, RSI_DOWN=55
  Hour analysis: worst hours excluidos (H22=43.3%, H1=45.7%, H19=48.1%, H3=48.8%, H13=50.0%, H16=50.0%)
  Day analysis: Tue WR=48.7%, Mon WR=52.2% — peores días, ambos excluidos
  Estimación mensual: ~90.7 trades × $1.58/trade = +$143/mes con budget $25

Fuente: Binance REST API (ETHUSDT 15m/5m klines)
Resolución: Chainlink oracle (Polymarket ETH/USD)

Version: v1.6 (2026-04-13) — Lunes restaurado + confidence score system:
  EXCLUDED_DAYS: [1,0]→[1] — Lunes WR=53.6%>break-even, EV=$0.49>0; filtro BTC cubre débiles
  Funding: hard gate eliminado → confidence score (VWAP+funding → stake×1.25–1.50)

Version: v1.5 (2026-04-13) — Grid search profundo (alt_analysis_v2.py, 51744 rows, 6 meses):
  BB_STD: 1.80→1.50 (bandas más amplias = más señales de calidad)
  OS: 30→35 (StochRSI oversold más permisivo)
  OB: 75→65 (StochRSI overbought más permisivo)
  VOL_SPIKE_MULT: 1.10→1.05 (mínimo filtro de vol)
  RSI14_UP_MAX: 50→50 (sin cambio)
  RSI14_DOWN_MIN: 55→55 (sin cambio)
  EXCLUDED_HOURS: [6,8,10,17,20,21]→[22,1,19,3,13,16] (peores 6 horas por WR)
  EXCLUDED_DAYS: [1]→[1,0] (Tue+Mon — añadir Lunes también)
  BTC filter DOWN: confirmar si BTC DOWN mejora ETH DOWN signals (+1.4pp en datos limitados)

Version: v1.4 (2026-04-13) — RSI14 filtros añadidos (bt_altcoins_v2.py, 17280 candles 6 meses):
  n=760, baseline WR=55.3% → con RSI14 filtros: WR=55.4% (+0.1pp), n=758
  UP WR=53.9%, DOWN WR=57.2% — DOWN signals claramente más fuertes
  RSI14<50 para UP, RSI14>55 para DOWN — filtros conservadores que no sacrifican mucho volumen
  Hour analysis: H22=43%, H1=46% — horas débiles adicionales
  Day analysis: Tuesday WR=45% (peor día), Monday=52% — excluir Martes

Version: v1.3 (2026-04-12)
  - dual_tf v2: 15m BB extremo + 5m RSI/StochRSI momentum confirm (reemplaza ambas-BB simultáneas)
  - Session hours calibrados con parquet 4449 tokens ETH: excl [6,8,10,17,20,21] (WR<44%)
    Mejores horas: 16h(61%),18h(59%),05h(57%),19h(58%),14h(58%),23h(57%)

Version: v1.1 (2026-04-12)
  - Parámetros actualizados por backtest profundo (n=134, WR=52.2%, EV=+$0.012/trade):
    · STOCHRSI_OB: 72→75, VOL_SPIKE_MULT: 1.00→1.10, ATR_MIN_PCT: 0.0008→0.0006
    · SMA5_THRESHOLD: 0.003→0.005, MAX_ENTRY_PRICE: 0.62→0.52

Version: v1.0 (2026-04-12)
  - Standalone ETH module (extraído de auto_btc.py multi-asset)
  - BB_STD=1.8 calibrado específicamente para ETH (vs 2.25 genérico en auto_btc)
  - Sin asimetría (ETH simétrico estadísticamente)
  - BTC momentum filter: 3-candle DOWN streak → skip (correlación 0.78)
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
SYMBOL     = "ETHUSDT"
ASSET_NAME = "ETH"
MARKET_KW  = ["ethereum"]   # NOT "eth" alone — too generic, matches "ether" etc.
GAMMA_API  = "https://gamma-api.polymarket.com"
CLOB_API   = "https://clob.polymarket.com"

# ── Indicadores — calibración ETH (v1.5 — alt_analysis_v2.py grid backtest) ────────
BB_PERIOD           = 20
BB_STD              = 1.5     # v1.5 optimal: grid search alt_analysis_v2.py (51744 rows, 6m) → 1.5 = máximo WR ETH
                              # REVERTIDO de 2.0 (v1.8 era analogía con BTC sin backtest ETH — incorrecto)
STOCHRSI_RSI_P      = 14
STOCHRSI_STOCH_P    = 14
STOCHRSI_K_P        = 3
STOCHRSI_OVERSOLD   = 35     # v1.5: 30→35 — más permisivo, compensado por RSI14 filter
STOCHRSI_OVERBOUGHT = 65     # v1.5: 75→65 — más permisivo (grid optimal, +3.0pp WR)
SMA5_PERIOD         = 5
SMA5_THRESHOLD      = 0.005  # sin cambio — 0.50%
ATR_PERIOD          = 14
ATR_MIN_PCT         = 0.0006  # sin cambio — 0.06%
ATR_HIGH_5M_PCT     = 0.0006  # para confirmar 5m
VOL_MA_PERIOD       = 20
VOL_SPIKE_MULT      = 0.75    # 2026-04-20: 0.90→0.75 — backtest N=13,913 WR=57.1% EV=+0.040 (zona 0.75-0.90 supera a zona 0.90-1.10 en EV); +16% frecuencia
EXCLUDED_HOURS_UTC  = [22, 19, 3, 13, 16]     # 2026-04-19: removido UTC 1 (Z<2.0, N insuf para exclusión confiable)
                              # Break-even = p + fee×(1-p) = 0.50 + 0.072×0.50 = 53.6% (no 50%)
                              # H22=43.3%, H1=45.7%, H19=48.1%, H3=48.8%, H13=50.0%, H16=50.0%
                              # TODAS por debajo de 53.6% → EV negativo → excluir correctamente
                              # Restaurado: v1.8 usó 46% como cutoff, incorrecto (cutoff real = 53.6%)

# ── RSI14 filtros adicionales (v1.5 — alt_analysis_v2.py, 51744 rows 6 meses) ──────
# Backtest: RSI14<50 para UP + RSI14>55 para DOWN → parte del paquete WR 57.5%→60.5%
# Lógica: UP signal más confiable cuando RSI confirma zona neutral/oversold (<50)
#         DOWN signal más confiable cuando RSI confirma zona overbought (>55)
RSI14_UP_MAX   = 50    # Para señal UP: exigir RSI14 < 50 (sin cambio)
RSI14_DOWN_MIN = 55    # Para señal DOWN: exigir RSI14 > 55 (sin cambio)

# ── Microstructure filters (v1.6 — bt_microstructure.py) ──────────────────────────
# Backtest: funding<0 UP + funding>0 DOWN → WR 60.5%→63.9% (+3.4pp), n=241
# Logic: UP only when funding rate is negative (shorts paying → bullish sentiment fuel)
#        DOWN only when funding rate is positive (longs paying → bearish sentiment fuel)
# Graceful degradation: if Binance Futures API unavailable, filter is bypassed
AGGR_UP_MIN      = 0.50    # taker buy ratio minimum for UP signals (not applied — hurts WR in ETH)
USE_AGGR_FILTER   = False   # aggressor ratio desactivado (neutral/negativo en backtest ETH)
# ── Confidence Score (v2.0) — funding + VWAP como confirmers, NO como hard filter ──
# Backtest funding (bt_microstructure.py): fr<0 → WR 60.5%→63.9% (+3.4pp, n=241)
# Como score: preserva 91 trades/mes vs 40 si fuera hard filter
FUNDING_UP_MAX    = 0.0     # funding < 0 confirma UP (shorts pagando = fuel)
FUNDING_DOWN_MIN  = 0.0     # funding > 0 confirma DOWN (longs pagando = presión)
BINANCE_FAPI_FR   = "https://fapi.binance.com/fapi/v1/fundingRate"
CONF_STAKE_MULT   = {0: 1.00, 1: 1.25, 2: 1.50}  # confirmers → × sobre STAKE_NORMAL

# ── Filtro de día de semana (v1.6 — revisado 2026-04-13, confirmado por parquet) ─────
# day_hour_analysis.py (51744 rows): Lunes bruto WR=53.6% → con filtro hora WR=55.0% EV=+0.09
# El filtro de hora ya rescata el lunes — no hace falta stake penalty adicional.
# Martes: con filtro hora WR=53.0% EV=+0.049 pero alta dispersión (H05=32%, H17=36%) → excluir
# 0=Lunes, 1=Martes, 2=Miércoles, 3=Jueves, 4=Viernes, 5=Sábado, 6=Domingo
EXCLUDED_DAYS_UTC = [1]      # solo Martes (alta dispersión de horas malas)
WEAK_DAYS_UTC     = {}       # sin penalización adicional — el filtro de hora es suficiente

# ── Trading ───────────────────────────────────────────────────────────────────
MAX_ENTRY_PRICE    = 0.52    # v1.1: 0.62→0.52 — EV turns negative above ep=0.52 (backtest)
MAX_ENTRY_PRICE_5M = 0.50    # v1.1: 0.55→0.50 — tighter for 5m (less time, higher fee impact)
MIN_ENTRY_PRICE    = 0.40     # v1.2: 0.35→0.40 — parquet: WR 41.7% at ep<0.47 (negative EV)
STAKE_NORMAL       = 8.00
STAKE_HIGH_CONV    = 15.00
STAKE_5M           = 5.00
STAKE_SMA5         = 5.00
STAKE_RSI          = 5.00
TOTAL_BUDGET       = 20.00    # v1.7: 25→20 — losing module, reduced allocation
MAX_OPEN_POS       = 4
MAX_LOSS_DAY       = 15.00
FEE_RATE           = 0.072  # Crypto taker fee (doc oficial Polymarket: 7.2%)
# Formula real: fee = C × feeRate × p × (1-p) = stake × feeRate × (1-p)
MIN_EV_USDC        = 0.03
ENTRY_DELAY_S      = 120
MAX_MARKET_REMAINING_S = 7200  # v1.2: bloquear mercados >2h (diarios/semanales)
                               # ETH daily "Will ETH be above $X on April Y?" no es intraday
                               # La estrategia está calibrada solo para 5m/15m

# ── Risk management — stop-loss ───────────────────────────────────────────────
# ETH tiene correlación 0.78 con BTC y puede moverse fuertemente contra la señal.
# Stop-loss para preservar capital cuando la predicción es claramente incorrecta.
# v2-sl: backtest 80 parquet files → SL@0.30 mejora PnL +36% vs Hold
# Trailing stop eliminado: backtest confirmó -7.1% PnL vs Hold (contraproducente)
STOP_LOSS_PRICE    = 0.30     # exit si precio ≤ 0.30 (recupera ~57% del capital vs 0% al resolver)

# ── Journal ───────────────────────────────────────────────────────────────────
JOURNAL_FILE = "logs/auto_eth_journal.jsonl"
TAG          = "[AUTO_ETH]"


class AutoETH:
    """
    Standalone ETH mean-reversion strategy para Polymarket Up/Down.
    Simétrico — sin filtro asimétrico (ETH no exhibe inverse leverage effect).
    BTC momentum filter activo: corr=0.78 en 15m.
    """

    def __init__(self, client: ClobClient, kill_switch: KillSwitch):
        self.client = client
        self.ks     = kill_switch

        self._deployed:   float = 0.0
        self._positions:  dict[str, dict] = {}
        self._recent:     set[str] = set()
        self._journaled_resolved: set[str] = set()
        self._total:      int   = 0
        self._wins:       int   = 0
        self._losses:     int   = 0
        self._pnl_total:  float = 0.0
        self._loss_today: float = 0.0
        self._loss_day:   str   = ""
        self._session:    Optional[aiohttp.ClientSession] = None
        self._journal     = TradeJournal()

        logging.info(
            f"{TAG} Iniciado v1.8 | Budget=${TOTAL_BUDGET} | {SYMBOL} | FUNDING=TIER(T1:fund/T2:vwap×0.7/T0:skip) | "
            f"BB({BB_PERIOD},{BB_STD})+StochRSI({STOCHRSI_OVERSOLD}/{STOCHRSI_OVERBOUGHT})"
            f"+VOL({VOL_SPIKE_MULT}x) | MAX_EP={MAX_ENTRY_PRICE} | MIN_EP={MIN_ENTRY_PRICE} | "
            f"BTC_DIR_FILTER=ON | STOP_LOSS={STOP_LOSS_PRICE} | MAX_MKT={MAX_MARKET_REMAINING_S//3600}h | "
            f"EXCL_DAYS={EXCLUDED_DAYS_UTC} | CONF_MULT={CONF_STAKE_MULT}"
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
        """BTCUSDT 15m — usado para filtros de correlación.
        ETH-BTC corr = 0.78 en 15m (más bajo que XRP/SOL pero suficiente para filtrar).
        Filtros aplicados:
          - BTC 3-candle DOWN streak → skip (momentum adverso)
          - BTC concurrent direction → informativo (sin hard filter en ETH simétrico)
        """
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
        """Dirección del último candle CERRADO de BTC: 'UP', 'DOWN', o 'FLAT'."""
        closed = btc_candles[:-1]
        if not closed:
            return "FLAT"
        last = closed[-1]
        diff = (last["close"] - last["open"]) / last["open"]
        if diff > 0.0005:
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

    # ── Signal generation (simétrico — sin filtro asimétrico) ─────────────────

    def _get_signals(self, c15: list[dict], c5: list[dict]) -> dict:
        """
        Genera señales simétricas para ETH.
        UP y DOWN usan el mismo threshold (no hay inverse leverage effect en ETH).
        """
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
            sc = c15[:-1]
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
                f"vol={vol_ratio:.2f}x(need {VOL_SPIKE_MULT}x) spike={r['vol_ok_15m']} "
                f"price=${price:.2f} rsi={f'{rsi_hb:.1f}' if rsi_hb else 'n/a'}"
            )

            if atr and atr_pct >= ATR_MIN_PCT:
                # BB+StochRSI 15m — simétrico + RSI14 filter (v1.4)
                if r["vol_ok_15m"]:
                    upper, mid, lower = calc_bb(closes, BB_PERIOD, BB_STD)
                    k = calc_stochrsi(closes, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
                    rsi14_bb = calc_rsi(closes, 14)
                    r["rsi_val"] = rsi14_bb
                    if upper is not None and k is not None:
                        if price <= lower and k < STOCHRSI_OVERSOLD:
                            # v1.4: RSI14 filter — UP signal more reliable when RSI < 50
                            if rsi14_bb is None or rsi14_bb < RSI14_UP_MAX:
                                r["bb_15m"] = "UP"
                            else:
                                logging.info(
                                    f"{TAG} SKIP BB UP — RSI14={rsi14_bb:.1f} >= {RSI14_UP_MAX} (v1.4 filter)"
                                )
                        elif price >= upper and k > STOCHRSI_OVERBOUGHT:
                            # v1.4: RSI14 filter — DOWN signal more reliable when RSI > 55
                            if rsi14_bb is None or rsi14_bb > RSI14_DOWN_MIN:
                                r["bb_15m"] = "DOWN"
                            else:
                                logging.info(
                                    f"{TAG} SKIP BB DOWN — RSI14={rsi14_bb:.1f} <= {RSI14_DOWN_MIN} (v1.4 filter)"
                                )

                # RSI standalone
                rsi14 = r.get("rsi_val") or calc_rsi(closes, 14)
                if rsi14 is not None:
                    r["rsi_val"] = rsi14
                    if rsi14 < 30:
                        r["rsi_15m"] = "UP"
                    elif rsi14 > 70:
                        r["rsi_15m"] = "DOWN"

                # SMA5 — simétrico (mismo threshold UP y DOWN)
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
        # Reemplaza la definición antigua (ambas BB simultáneas — casi nunca disparaba).
        # Nueva: si 15m BB se dispara, verificar RSI/StochRSI 5m en misma dirección.
        # ETH simétrico — mismos thresholds UP/DOWN (no hay inverse leverage effect).
        if r["bb_15m"] and len(c5) >= CANDLES_NEEDED:
            sc5_dual = c5[:-1]
            closes5_dual = [c["close"] for c in sc5_dual]
            rsi5_dual = calc_rsi(closes5_dual, 14)
            k5_dual   = calc_stochrsi(closes5_dual, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
            if r["bb_15m"] == "UP":
                if (rsi5_dual is not None and rsi5_dual < 40) or (k5_dual is not None and k5_dual < 38):
                    r["dual_tf"] = True
            elif r["bb_15m"] == "DOWN":
                if (rsi5_dual is not None and rsi5_dual > 60) or (k5_dual is not None and k5_dual > 62):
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
                    continue  # mercado diario/semanal — solo intraday 5m/15m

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

        # Global deployment guard — don't exceed 85% of wallet across ALL modules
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

        # EV — ETH WR estimates from backtest v1.1 (n=134, WR=52.2% global)
        # DUAL_TF historically has higher WR (~58%); SMA5 ~54%; BB/RSI ~52.2%
        wp = 0.58 if "DUAL" in signal else (0.54 if "SMA5" in signal else 0.522)
        fee = stake * FEE_RATE * (1 - price)   # formula real: stake × feeRate × (1-p)
        ev = stake * (wp * (1.0 - price) - (1.0 - wp) * price) - fee
        if ev < MIN_EV_USDC:
            logging.info(f"{TAG} SKIP {signal} EV={ev:.4f} < {MIN_EV_USDC}")
            return

        # Precision fix: integer arithmetic to guarantee ≤2 decimal USDC, ≤4 decimal shares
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
            f"{TAG} >> TRADE  {signal} -> {title[:40]}  "
            f"${stake_floor:.2f} @ {price:.3f}  EV=+{ev:.4f}"
            f"{' [DRY RUN]' if CONFIG.dry_run else ''}"
        )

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
        self._positions[token_id] = {
            "title": title, "direction": direction, "signal": signal,
            "entry_price": price, "stake": stake_floor, "size": size,
            "ts": time.time(), "order_id": order_id, "atr": atr,
            "dual_tf": dual,
        }
        self._recent.add(token_id)
        if len(self._recent) > 20:
            self._recent.discard(next(iter(self._recent)))

        try:
            from engine.modules.tg_commands import TG_STATE
            TG_STATE["open_positions"][token_id] = {
                "asset":           title, "size_usdc": stake_floor,
                "entry_price":     price, "live_price": price,
                "strategy":        "AUTO_ETH",
                "side":            direction,   # "UP" or "DOWN"
                "market_type":     "crypto_5m",
                "p_win_estimated": 0.62 if dual else 0.5354,
                "_open_ts":        time.time(),
            }
        except Exception:
            pass

        try:
            from engine.modules.event_bus import bus
            await bus.publish("TRADE_OPENED", {
                "token_id": token_id, "asset": title, "direction": "BUY",
                "size_usdc": stake_floor, "entry_price": price,
                "ev_net": ev, "strategy": "AUTO_ETH",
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

        # v1.6: Day-of-week filter
        dow = datetime.now(timezone.utc).weekday()  # 0=Mon, 1=Tue
        if dow in EXCLUDED_DAYS_UTC:
            logging.info(f"{TAG} SKIP dia excluido dow={dow} (Tue WR=48.7% < break-even)")
            return
        # Penalización por día débil (actualmente vacío — filtro de hora es suficiente)
        day_stake_mult = WEAK_DAYS_UTC.get(dow, 1.0)

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._loss_day != today:
            self._loss_day = today
            self._loss_today = 0.0
        if self._loss_today >= MAX_LOSS_DAY:
            logging.info(f"{TAG} MAX_LOSS ${self._loss_today:.2f} — pausa hoy")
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

        # ── Filtros BTC (corr=0.78 en 15m) ──────────────────────────────────
        # ETH es simétrico pero BTC 3-candle DOWN streak sigue siendo adverso
        btc_dir    = self._btc_last_dir(btc5) if btc5 else "FLAT"
        btc_streak = self._btc_streak_down(btc5) if btc5 else False

        if btc_streak:
            logging.info(f"{TAG} SKIP — BTC 3-candle DOWN streak (ETH corr=0.78, momentum adverso)")
            return

        logging.info(f"{TAG} BTC state: dir={btc_dir} streak_down={btc_streak}")

        # ── Microstructure: aggressor ratio + funding rate (v1.6) ────────────
        last_closed_15m = c15[-2] if len(c15) >= 2 else None
        current_aggr_ratio = last_closed_15m.get("aggr_ratio", 0.5) if last_closed_15m else 0.5
        logging.info(f"{TAG} micro | aggr_ratio={current_aggr_ratio:.4f} | funding_rate={funding_rate}")

        sigs = self._get_signals(c15, c5)
        atr  = sigs["atr_15m"] or 0.0
        dual = sigs["dual_tf"]
        done: set[str] = set()

        # ── Microstructure funding rate check (v1.6 — bt_microstructure.py) ──
        # funding<0 UP + funding>0 DOWN → WR 60.5%→63.9% (+3.4pp), n=241
        # Graceful degradation: if funding_rate unavailable, filter is skipped
        def _funding_confirms(direction: str) -> bool:
            """True si funding rate confirma la dirección (no bloquea — solo score)."""
            if funding_rate is None:
                return False
            return (direction == "UP"   and funding_rate < FUNDING_UP_MAX) or \
                   (direction == "DOWN" and funding_rate > FUNDING_DOWN_MIN)

        def _vwap_confirms(direction: str) -> bool:
            """True si precio está al lado correcto del VWAP de 1 día (96 × 15m)."""
            if len(c15) < 96:
                return False
            tp  = [(c["high"] + c["low"] + c["close"]) / 3 for c in c15[-96:]]
            vol = [c.get("volume", 1) for c in c15[-96:]]
            vwap = sum(t * v for t, v in zip(tp, vol)) / (sum(vol) or 1)
            price = c15[-1]["close"]
            return (direction == "UP" and price < vwap) or (direction == "DOWN" and price > vwap)

        def _confidence_stake(direction: str, base_stake: float) -> tuple[float, int]:
            n = sum([_funding_confirms(direction), _vwap_confirms(direction)])
            return round(base_stake * CONF_STAKE_MULT.get(n, 1.00), 2), n

        def _funding_tier(direction: str) -> tuple[int, float]:
            """TIERED v1.8: backtest n=666 Tier2 WR=57.36% Z=3.80 (parquet 6 meses).
            Returns (tier, base_stake):
              Tier 1 (funding confirma):        (1, STAKE_NORMAL)  — CONF_STAKE_MULT aplica
              Tier 2 (no fund + VWAP confirma): (2, STAKE_NORMAL*0.70) — stake fijo, sin boost
              Tier 0 (skip):                    (0, 0.0)
            """
            funding_ok = False
            if funding_rate is not None:
                funding_ok = (direction == "UP"   and funding_rate < FUNDING_UP_MAX) or \
                             (direction == "DOWN" and funding_rate > FUNDING_DOWN_MIN)
            if funding_ok:
                return 1, STAKE_NORMAL
            if _vwap_confirms(direction):
                t2_stake = round(STAKE_NORMAL * 0.70, 2)
                logging.info(
                    f"{TAG} TIER2 funding={funding_rate} no confirma {direction} "
                    f"— VWAP rescata, stake=${t2_stake:.2f} (WR=57.4% Z=3.80)"
                )
                return 2, t2_stake
            logging.info(
                f"{TAG} SKIP funding={funding_rate} ni funding ni VWAP — "
                f"(WR=56.2% Z=1.69, no significativo)"
            )
            return 0, 0.0

        # ── Filtro de alineación BTC-ETH (v1.8) ─────────────────────────────
        # ETH-BTC corr=0.78 en 15m. Cuando BTC va en dirección contraria a la señal,
        # la probabilidad de mean-reversion cae pero NO cae a cero — mean-reversion
        # APROVECHA exactamente esa divergencia. Hard skip es demasiado agresivo.
        # Regla v1.8: si conflicto → stake ×0.5 (reducir, no cancelar)
        #             si alineados  → stake ×1.0 (base)
        def _btc_stake_mult(signal_dir: str) -> float:
            if btc_dir == "FLAT":
                return 1.0
            return 1.0 if btc_dir == signal_dir else 0.5  # reducir 50% si conflicto (antes: hard skip)

        # Signal 1: BB+StochRSI 15m
        s1 = sigs["bb_15m"]
        if s1 and sigs["vol_ok_15m"]:
            mult = _btc_stake_mult(s1)
            if mult == 0.0:
                logging.info(f"{TAG} SKIP BB_15M_ETH {s1} — BTC dir={btc_dir} contradice señal ETH")
            else:
                tier, tier_stake = _funding_tier(s1)
                if tier > 0:
                    if tier == 1:
                        conf_stake, n_conf = _confidence_stake(s1, tier_stake)
                        fr_tag   = "fr✓"
                        vwap_tag = "vwap✓" if _vwap_confirms(s1) else "vwap✗"
                    else:  # tier 2: fixed stake, no CONF_MULT boost
                        conf_stake, n_conf = tier_stake, 1
                        fr_tag   = "fr✗(T2)"
                        vwap_tag = "vwap✓"
                    logging.info(f"{TAG} CONF={n_conf}/2 [T{tier} {fr_tag} {vwap_tag}] → stake=${conf_stake:.2f}")
                    name  = "BB_DUAL_TF_ETH" if dual else "BB_15M_ETH"
                    # Tier 2: no dual-TF boost (already at reduced stake, don't escalate)
                    if tier == 1:
                        stake = (STAKE_HIGH_CONV if dual else conf_stake) * mult * day_stake_mult
                    else:
                        stake = conf_stake * mult * day_stake_mult
                    mkt = await self._find_market(s1, "15m")
                    if mkt:
                        tid = mkt["token_yes"] if s1 == "UP" else mkt["token_no"]
                        px = await self._get_price(tid)
                        if px:
                            await self._place(s1, tid, px, stake, mkt["title"],
                                              name, atr, dual)
                            done.add(s1)

        # Signal 2: SMA5 15m
        s2 = sigs["sma5_15m"]
        if s2 and s2 not in done:
            mult = _btc_stake_mult(s2)
            if mult == 0.0:
                logging.info(f"{TAG} SKIP SMA5_15M_ETH {s2} — BTC dir={btc_dir} contradice señal ETH")
            else:
                tier2, tier_stake2 = _funding_tier(s2)
                if tier2 > 0:
                    stake2 = STAKE_SMA5 if tier2 == 1 else round(STAKE_SMA5 * 0.70, 2)
                    mkt = await self._find_market(s2, "15m")
                    if mkt:
                        tid = mkt["token_yes"] if s2 == "UP" else mkt["token_no"]
                        px = await self._get_price(tid)
                        if px:
                            await self._place(s2, tid, px, stake2 * mult * day_stake_mult, mkt["title"],
                                              "SMA5_15M_ETH", atr, False)
                            done.add(s2)

        # Signal 3: BB+StochRSI 5m
        s3 = sigs["bb_5m"]
        if s3 and s3 not in done and sigs["vol_ok_5m"]:
            mult = _btc_stake_mult(s3)
            if mult == 0.0:
                logging.info(f"{TAG} SKIP BB_5M_ETH {s3} — BTC dir={btc_dir} contradice señal ETH")
            else:
                tier3, _ = _funding_tier(s3)
                if tier3 > 0:
                    stake3 = STAKE_5M if tier3 == 1 else round(STAKE_5M * 0.70, 2)
                    mkt = await self._find_market(s3, "5m")
                    if mkt:
                        tid = mkt["token_yes"] if s3 == "UP" else mkt["token_no"]
                        px = await self._get_price(tid)
                        if px and px <= MAX_ENTRY_PRICE_5M:
                            await self._place(s3, tid, px, stake3 * mult * day_stake_mult, mkt["title"],
                                              "BB_5M_ETH", atr, False)

        # Signal 4: RSI 15m (fuerte oversold/overbought — mantener aunque BTC contradiga)
        s4 = sigs["rsi_15m"]
        if s4 and s4 not in done:
            tier4, _ = _funding_tier(s4)
            if tier4 > 0:
                stake4 = STAKE_RSI if tier4 == 1 else round(STAKE_RSI * 0.70, 2)
                mkt = await self._find_market(s4, "15m")
                if mkt:
                    tid = mkt["token_yes"] if s4 == "UP" else mkt["token_no"]
                    px = await self._get_price(tid)
                    if px:
                        await self._place(s4, tid, px, stake4 * day_stake_mult, mkt["title"],
                                          "RSI_15M_ETH", atr, False)

    # ── Early exit (stop-loss / trailing stop) ────────────────────────────────

    async def _sell_position(self, tid: str, pos: dict, reason: str) -> Optional[float]:
        """Vende posición en CLOB para salida anticipada. ETH puede moverse fuertemente
        cuando BTC da un impulso — el stop-loss evita pérdidas del 100%."""
        size  = pos.get("size", 0.0)
        epx   = pos.get("entry_price", 0.0)
        title = pos.get("title", tid[:20])

        px = await self._get_price(tid)
        if not px or px < 0.02:
            return None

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

                # ── Determine exit ────────────────────────────────────────
                # v2-sl: trailing stop removed (backtest: -7.1% PnL vs Hold)
                exit_px = None
                early   = False

                if px >= 0.95:
                    won     = True
                    exit_px = 1.0
                elif px <= 0.05:
                    won     = False
                    exit_px = 0.0
                elif px <= STOP_LOSS_PRICE:
                    sell_px = await self._sell_position(tid, pos, "STOP_LOSS")
                    if sell_px is None:
                        continue
                    won     = False
                    exit_px = sell_px
                    early   = True
                else:
                    continue

                # ── P&L ───────────────────────────────────────────────────
                if early:
                    pnl = exit_px * size - stake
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

                # Guard against duplicate journal writes for the same token
                if tid not in self._journaled_resolved:
                    self._journaled_resolved.add(tid)
                    self._journal.record(JournalEntry(
                        ts=time.time(), leader="AUTO_ETH", market_type="crypto_updown",
                        token_id=tid, title=title, entry_price=epx,
                        exit_price=exit_px, size_usdc=stake,
                        pnl=round(pnl, 4), won=(pnl >= 0),
                        p_win_estimated=0.62 if pos.get("dual_tf") else 0.5354,
                        strategy="AUTO_ETH",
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
