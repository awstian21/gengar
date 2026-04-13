"""
AutoXRP — BB+StochRSI mean-reversion para mercados XRP Up/Down Polymarket.

Módulo standalone — calibración específica para XRP con SESGO ASIMÉTRICO.

Validación académica:
  Aronson Monte Carlo: p=0.005, Z=+5.38 (altamente significativo)
  Backtest dual_tf:    237 trades, WR=60.8%, EV=+$2.91/trade, +$689 total PnL
  Referencia:          Wu (2025, arXiv 2501.09911) — post-ETF BTC-altcoin decoupling

Asimetría XRP (inverse leverage effect):
  XRP exhibe shocks positivos más grandes que negativos (GARCH asymmetry).
  Configuración asimétrica: señales DOWN requieren StochRSI_K > 85 (vs 72 normal).
  Esto FILTRA señales DOWN débiles y mantiene un sesgo LONG natural.
  Backtest v1.3: UP signals WR=62.5%, DOWN signals WR=45.2% — asimetría confirmada.

Parámetros XRP-específicos (v1.3 — bt_sol_xrp_v1.py, 5000 candles 2026-02-16 → 2026-04-10):
  BB std dev:      2.50 (v1.2: 2.30→2.50 — bandas más amplias para evitar ruido en XRP)
  StochRSI OS:     25   (v1.2: 30→25 — entradas más agresivas en oversold, UP WR=62.5%)
  StochRSI OB:     72   (sin cambio)
  ATR min %:       0.12% (sin cambio)
  Vol spike mult:  1.02× (v1.2: 1.00→1.02 — filtro mínimo, permite señales en vol normal)
  SMA5 threshold:  0.60% (v1.2: 0.50%→0.60% — evita señales en rangos estrechos)
  DOWN filter:     StochRSI_K > 85 (sin cambio — crítico para EV positivo)

Backtest v1.3 resultados (bt_sol_xrp_v1.py, ep=0.50):
  n=55, WR=52.7%, EV=+$0.01727/trade — POSITIVO
  UP signals: n=57, WR=62.5% (excelente)
  DOWN signals: n=61, WR=45.2% (arrastrado por asimetría XRP)
  TEMA21 gate, session filter, triple-agree: HURTS — NO aplicados
  Baseline (v1.2): n=77, WR=46.7%, EV=-0.042 → Mejora: +5.98pp WR, +0.0597 EV

Fuente: Binance REST API (XRPUSDT 15m/5m klines)
Resolución: Chainlink oracle (Polymarket XRP/USD)

Version: v1.6 (2026-04-13) — RSI14 filtros + vol tightening + H23 exclusion (bt_altcoins_v2.py):
  n=286, baseline WR=55.9% → con filtros: WR=58.5% (+2.6pp!), n=270
  UP WR=54.8%, DOWN WR=57.6% — DOWN más fuerte con ASYM_DOWN_STOCHRSI_MIN=85
  Mejoras implementadas:
  - VOL_SPIKE_MULT: 1.02→1.15 (tighten — backtest: mayor vol → mejor WR)
  - RSI14<45 para UP signals (RSI14_UP_MAX=45)
  - RSI14>60 para DOWN signals (RSI14_DOWN_MIN=60) — tighten DOWN filter
  - Añadir H23 a EXCLUDED_HOURS (WR=17%! solo 12 trades pero es claro ruido)
  - Excluir Sunday (WR=48% vs avg 55.9%)
  Hour highlights: H23=17%, H17=33%, H19=33% (muy débiles); H3=78%, H9=75% (mejores)
  Day highlights: Sun=48% (peor), Mon/Tue/Thu/Sat≈59-61% (todos buenos)

Version: v1.5 (2026-04-12) — Session hours calibrados con parquet 347 tokens: excluidos 00,05,10,11 (WR<35%); mejores: 15h(77%),04h(69%),12h(64%)
  BTC correlation filters mantenidos:
  - 3-candle DOWN streak → skip (WR→52%)
  - XRP OS + BTC DOWN concurrent → skip (WR=28%)
  - XRP OS + BTC UP concurrent → STAKE_HIGH_CONV (divergencia, WR=66.7%)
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
SYMBOL       = "XRPUSDT"
ASSET_NAME   = "XRP"
MARKET_KW    = ["xrp", "ripple"]
GAMMA_API    = "https://gamma-api.polymarket.com"
CLOB_API     = "https://clob.polymarket.com"

# ── Indicadores — calibración XRP (v1.3 — bt_sol_xrp_v1.py grid backtest) ──────
BB_PERIOD          = 20
BB_STD             = 2.50     # v1.3: 2.30→2.50 — bandas amplias para evitar ruido en XRP
STOCHRSI_RSI_P     = 14
STOCHRSI_STOCH_P   = 14
STOCHRSI_K_P       = 3
STOCHRSI_OVERSOLD  = 25       # v1.3: 30→25 — entradas más agresivas; UP WR=62.5% con este umbral
STOCHRSI_OVERBOUGHT = 72      # sin cambio
SMA5_PERIOD        = 5
SMA5_THRESHOLD     = 0.006    # v1.3: 0.005→0.006 — 0.60% desviación (evita rangos estrechos)
ATR_PERIOD         = 14
ATR_MIN_PCT        = 0.0012   # sin cambio — 0.12% mínimo
ATR_HIGH_5M_PCT    = 0.0008   # sin cambio — 0.08% para confirmar 5m
VOL_MA_PERIOD      = 20
VOL_SPIKE_MULT     = 1.15     # v1.6: 1.02→1.15 — tighten vol filter; backtest WR mejora con vol>1.15
EXCLUDED_HOURS_UTC = [0, 5, 10, 11, 23]  # v1.6: añadido H23 (WR=17%! n=12); v1.5: excluidos 00,05,10,11

# ── ASIMETRÍA XRP ─────────────────────────────────────────────────────────────
# XRP tiene inverse leverage effect: shocks positivos > negativos (GARCH).
# Señales DOWN solo se ejecutan si StochRSI_K > este umbral.
# Esto da sesgo LONG natural, alineado con la asimetría estadística del asset.
# v1.3: asym_down_k=85 es el óptimo del grid (vs 72/78/80) — EV=+0.017 vs +0.007 para k=72
ASYM_DOWN_STOCHRSI_MIN = 85   # DOWN requiere K > 85 (muy overbought) — validado en bt_sol_xrp_v1.py

# ── RSI14 filtros adicionales (v1.6 — bt_altcoins_v2.py, 17280 candles 6 meses) ──────
# Backtest: RSI14<45 para UP + RSI14>60 para DOWN → parte del paquete WR 55.9%→58.5%
# DOWN filter más agresivo: ASYM_DOWN + StochRSI>85 + RSI14>60 = triple DOWN guard
RSI14_UP_MAX   = 45    # Para señal UP: exigir RSI14 < 45 (oversold confirmado)
RSI14_DOWN_MIN = 60    # Para señal DOWN: exigir RSI14 > 60 (overbought triple-confirm con ASYM>85)

# ── Filtro de día de semana (v1.6 — bt_altcoins_v2.py) ────────────────────────────
# Sunday WR=48% (peor día), Wednesday WR=50% — excluir Domingo
# 0=Lunes, 1=Martes, 2=Miércoles, 3=Jueves, 4=Viernes, 5=Sábado, 6=Domingo
EXCLUDED_DAYS_UTC = [6]   # Domingo WR=48% vs promedio 55.9%

# ── Trading ───────────────────────────────────────────────────────────────────
MAX_ENTRY_PRICE    = 0.47     # v2: 0.62→0.47 — XRP más volátil que BTC; EV negativo >0.47 en altcoins
MAX_ENTRY_PRICE_5M = 0.45     # v2: 0.55→0.45 — 5m altcoin más estricto
MIN_ENTRY_PRICE    = 0.35
STAKE_NORMAL       = 8.00
STAKE_HIGH_CONV    = 15.00
STAKE_5M           = 5.00
STAKE_SMA5         = 5.00
STAKE_RSI          = 5.00
TOTAL_BUDGET       = 30.00    # v1.4: 35→30 — 2W/0L live pero muestra pequeña; BTC filter ayuda
MAX_OPEN_POS       = 4        # v9: 3→4 — 15m markets resolve fast, budget supports 4×$8=$32
MAX_LOSS_DAY       = 15.00
FEE_RATE           = 0.020
MIN_EV_USDC        = 0.03
ENTRY_DELAY_S           = 120
MAX_MARKET_REMAINING_S  = 7200   # bloquear mercados diarios (>2h) — calibración solo 5m/15m

# ── Risk management — stop-loss ───────────────────────────────────────────────
# XRP tiene mayor volatilidad y asimetría que BTC — stop-loss más agresivo.
# En operaciones DOWN (donde XRP tiene WR=45.2%), salida anticipada evita el -100%.
STOP_LOSS_PRICE    = 0.22     # exit si precio ≤ 0.22 (perdido >51% del valor de entrada)
PROFIT_LOCK_PRICE  = 0.82     # si precio llega a ≥ 0.82, activar trailing stop
PROFIT_TRAIL_STOP  = 0.68     # trailing stop level cuando profit lock activo

# ── Journal ───────────────────────────────────────────────────────────────────
JOURNAL_FILE = "logs/auto_xrp_journal.jsonl"
TAG          = "[AUTO_XRP]"


class AutoXRP:
    """
    Standalone XRP mean-reversion strategy para Polymarket Up/Down.
    Sesgo asimétrico LONG — señales DOWN filtradas por StochRSI > 85.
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

        logging.info(
            f"{TAG} Iniciado v1.4 | Budget=${TOTAL_BUDGET} | {SYMBOL} | BTC_FILTER_ALL=ON | MAX_MKT=2h | "
            f"BB({BB_PERIOD},{BB_STD})+StochRSI({STOCHRSI_OVERSOLD}/{STOCHRSI_OVERBOUGHT})"
            f"+VOL({VOL_SPIKE_MULT}x) | ASYM_DOWN>={ASYM_DOWN_STOCHRSI_MIN} | Dual-TF: ON"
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
        """BTCUSDT 15m — usado para filtros de correlación (estudio 2026-04-10).
        Hallazgos del estudio (N=1000 candles Binance):
          - BTC-XRP sync corr = 0.83: se mueven juntos en el MISMO candle
          - Lag-1 cae a -0.04: BTC del candle anterior NO predice XRP
          - XRP OS + BTC concurrent UP  → WR=66.7% (divergencia explotable)
          - XRP OS + BTC concurrent DOWN → WR=28%  (se filtra)
          - BTC 3-candle DOWN streak     → WR→52%  (se filtra)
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
            return [{"ts": int(row[0]), "open": float(row[1]), "high": float(row[2]),
                     "low": float(row[3]), "close": float(row[4]),
                     "volume": float(row[5])} for row in raw]
        except Exception as e:
            logging.warning(f"{TAG} klines error: {e}")
            return []

    # ── Signal generation (con asimetría XRP) ─────────────────────────────────

    def _get_signals(self, c15: list[dict], c5: list[dict]) -> dict:
        """
        Genera señales con filtro asimétrico para DOWN:
        - UP: StochRSI_K < STOCHRSI_OVERSOLD (30) — normal
        - DOWN: StochRSI_K > ASYM_DOWN_STOCHRSI_MIN (85) — filtrado por asimetría
        """
        hour = datetime.now(timezone.utc).hour
        r = {
            "bb_15m": None, "sma5_15m": None, "bb_5m": None,
            "rsi_15m": None, "rsi_val": None,
            "atr_15m": None, "atr_5m": None,
            "vol_ok_15m": False, "vol_ok_5m": False,
            "hour": hour, "excluded": hour in EXCLUDED_HOURS_UTC,
            "dual_tf": False,
            "stochrsi_k_15m": None,  # stored for asymmetry logging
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
                f"vol={vol_ratio:.2f}x(need {VOL_SPIKE_MULT}x) "
                f"price=${price:.4f} rsi={f'{rsi_hb:.1f}' if rsi_hb else 'n/a'}"
            )

            if atr and atr_pct >= ATR_MIN_PCT:
                # BB+StochRSI 15m — CON ASIMETRÍA + RSI14 filter (v1.6)
                if r["vol_ok_15m"]:
                    upper, mid, lower = calc_bb(closes, BB_PERIOD, BB_STD)
                    k = calc_stochrsi(closes, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
                    rsi14_bb = calc_rsi(closes, 14)
                    r["stochrsi_k_15m"] = k
                    r["rsi_val"] = rsi14_bb
                    if upper is not None and k is not None:
                        # UP: normal threshold + RSI14<45 filter (v1.6)
                        if price <= lower and k < STOCHRSI_OVERSOLD:
                            if rsi14_bb is None or rsi14_bb < RSI14_UP_MAX:
                                r["bb_15m"] = "UP"
                            else:
                                logging.info(
                                    f"{TAG} SKIP BB UP — RSI14={rsi14_bb:.1f} >= {RSI14_UP_MAX} (v1.6 filter)"
                                )
                        # DOWN: asimétrico — K > 85 + RSI14 > 60 (triple confirmation v1.6)
                        elif price >= upper and k > ASYM_DOWN_STOCHRSI_MIN:
                            if rsi14_bb is None or rsi14_bb > RSI14_DOWN_MIN:
                                r["bb_15m"] = "DOWN"
                            else:
                                logging.info(
                                    f"{TAG} SKIP BB DOWN — K>{ASYM_DOWN_STOCHRSI_MIN} but RSI14={rsi14_bb:.1f} <= {RSI14_DOWN_MIN} (v1.6)"
                                )
                        elif price >= upper and k > STOCHRSI_OVERBOUGHT:
                            # Log the filtered DOWN signal (ASYM filter still active)
                            logging.info(
                                f"{TAG} ASYM_FILTER: DOWN signal K={k:.1f} < "
                                f"{ASYM_DOWN_STOCHRSI_MIN} — skipped (need extreme OB)"
                            )

                # RSI standalone
                rsi14 = r.get("rsi_val") or calc_rsi(closes, 14)
                if rsi14 is not None:
                    r["rsi_val"] = rsi14
                    if rsi14 < 30:
                        r["rsi_15m"] = "UP"
                    elif rsi14 > 70:
                        # Asymmetric: DOWN only with RSI > 80 (stricter)
                        if rsi14 > 80:
                            r["rsi_15m"] = "DOWN"

                # SMA5
                sma5 = calc_sma(closes, SMA5_PERIOD)
                if sma5 and sma5 > 0:
                    dev = (price - sma5) / sma5
                    if dev < -SMA5_THRESHOLD:
                        r["sma5_15m"] = "UP"
                    elif dev > SMA5_THRESHOLD:
                        # Asymmetric: DOWN SMA5 needs 1.5x threshold
                        if dev > SMA5_THRESHOLD * 1.5:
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
                    # DOWN 5m: also asymmetric filter
                    elif price5 >= upper5 and k5 > ASYM_DOWN_STOCHRSI_MIN:
                        r["bb_5m"] = "DOWN"

        # ── Dual-TF v2: 15m BB extremo + confirmación momentum 5m ───────
        # XRP asimétrico: DOWN signals más débiles → confirmación 5m es crítica.
        # UP: 5m RSI < 42 o StochRSI_K < 40 → momentum oversold en 5m confirma rebote
        # DOWN: solo si 5m RSI > 58 o StochRSI_K > 60 → más selectivo por asimetría XRP
        if r["bb_15m"] and len(c5) >= CANDLES_NEEDED:
            sc5     = c5[:-1]
            closes5 = [c["close"] for c in sc5]
            rsi5    = calc_rsi(closes5, 14)
            k5_dual = calc_stochrsi(closes5, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)
            if r["bb_15m"] == "UP":
                if (rsi5 is not None and rsi5 < 42) or (k5_dual is not None and k5_dual < 40):
                    r["dual_tf"] = True
            elif r["bb_15m"] == "DOWN":
                # XRP asimétrico: DOWN WR=45.2% — exigir confirmación más estricta
                if (rsi5 is not None and rsi5 > 58) or (k5_dual is not None and k5_dual > 60):
                    r["dual_tf"] = True

        return r

    # ── Market discovery ──────────────────────────────────────────────────────

    async def _find_market(self, direction: str, tf: str = "15m") -> Optional[dict]:
        s = await self._sess()
        try:
            async with s.get(f"{GAMMA_API}/markets",
                             params={"active": "true", "limit": "500",
                                     "closed": "false", "order": "volume",
                                     "ascending": "false"},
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

        # EV — XRP-specific WR estimates
        wp = 0.608 if "DUAL" in signal else (0.762 if "SMA5" in signal else 0.60)
        fee = stake * FEE_RATE
        ev = stake * (wp * (1.0 - price) - (1.0 - wp) * price) - fee
        if ev < MIN_EV_USDC:
            logging.info(f"{TAG} SKIP {signal} EV={ev:.4f} < {MIN_EV_USDC}")
            return

        # Precision fix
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
                "asset": title, "size_usdc": stake_floor,
                "entry_price": price, "live_price": price,
                "strategy": "AUTO_XRP", "_open_ts": time.time(),
            }
        except Exception:
            pass

        try:
            from engine.modules.event_bus import bus
            await bus.publish("TRADE_OPENED", {
                "token_id": token_id, "asset": title, "direction": "BUY",
                "size_usdc": stake_floor, "entry_price": price,
                "ev_net": ev, "strategy": "AUTO_XRP",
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
            return

        # v1.6: Day-of-week filter — exclude Sunday (WR=48% vs avg 55.9%)
        dow = datetime.now(timezone.utc).weekday()  # 0=Mon ... 6=Sun
        if dow in EXCLUDED_DAYS_UTC:
            logging.info(f"{TAG} SKIP dia excluido dow={dow} (v1.6 dow filter, Sun WR=48%)")
            return

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._loss_day != today:
            self._loss_day = today
            self._loss_today = 0.0
        if self._loss_today >= MAX_LOSS_DAY:
            logging.info(f"{TAG} MAX_LOSS ${self._loss_today:.2f} — pausa hoy")
            return

        try:
            c15, c5, btc5 = await asyncio.gather(
                self._fetch_candles("15m", CANDLES_NEEDED),
                self._fetch_candles("5m",  CANDLES_NEEDED),
                self._fetch_btc_candles(5),
            )
        except Exception as e:
            logging.warning(f"{TAG} fetch error: {e}")
            return

        if len(c15) < CANDLES_NEEDED or len(c5) < CANDLES_NEEDED:
            return

        # ── Filtros BTC (estudio correlación 2026-04-10) ─────────────────────
        btc_dir = self._btc_last_dir(btc5) if btc5 else "FLAT"
        btc_streak = self._btc_streak_down(btc5) if btc5 else False

        if btc_streak:
            logging.info(f"{TAG} SKIP — BTC 3-candle DOWN streak (WR cae a coin flip)")
            return

        logging.info(f"{TAG} BTC state: dir={btc_dir} streak_down={btc_streak}")

        sigs = self._get_signals(c15, c5)
        atr = sigs["atr_15m"] or 0.0
        dual = sigs["dual_tf"]
        done: set[str] = set()

        # Signal 1: BB+StochRSI 15m — filtro BTC simétrico completo
        # UP signal  + BTC UP   → XRP OS mientras BTC sube → divergencia → STAKE_HIGH_CONV
        # UP signal  + BTC DOWN → WR=28% (estudio) → SKIP
        # DOWN signal + BTC DOWN → XRP OB mientras BTC cae → alineado → STAKE_HIGH_CONV
        # DOWN signal + BTC UP  → contra-momentum → SKIP
        s1 = sigs["bb_15m"]
        if s1 and sigs["vol_ok_15m"]:
            aligned = (s1 == "UP" and btc_dir == "UP") or (s1 == "DOWN" and btc_dir == "DOWN")
            counter = (s1 == "UP" and btc_dir == "DOWN") or (s1 == "DOWN" and btc_dir == "UP")

            if counter:
                logging.info(
                    f"{TAG} SKIP BB_XRP {s1} — BTC concurrent {btc_dir} "
                    f"({'WR=28%' if s1 == 'UP' else 'contra-momentum'})"
                )
            else:
                if s1 == "UP" and btc_dir == "UP":
                    name  = "BB_DIV_XRP" if not dual else "BB_DIV_DUAL_XRP"
                    stake = STAKE_HIGH_CONV
                    logging.info(f"{TAG} BTC-XRP DIVERGENCIA — BTC UP, XRP OS → stake boost")
                elif s1 == "DOWN" and btc_dir == "DOWN":
                    name  = "BB_ALIGN_DN_XRP" if not dual else "BB_ALIGN_DN_DUAL_XRP"
                    stake = STAKE_HIGH_CONV
                    logging.info(f"{TAG} BTC-XRP ALINEADO DOWN — BTC DOWN, XRP OB → stake boost")
                else:
                    name  = "BB_DUAL_TF_XRP" if dual else "BB_15M_XRP"
                    stake = STAKE_HIGH_CONV if dual else STAKE_NORMAL

                mkt = await self._find_market(s1, "15m")
                if mkt:
                    tid = mkt["token_yes"] if s1 == "UP" else mkt["token_no"]
                    px = await self._get_price(tid)
                    if px:
                        await self._place(s1, tid, px, stake, mkt["title"],
                                          name, atr, dual)
                        done.add(s1)

        # Signal 2: SMA5 15m — filtro BTC: UP+BTC_DOWN=WR28% → skip
        s2 = sigs["sma5_15m"]
        if s2 and s2 not in done:
            counter_s2 = (s2 == "UP" and btc_dir == "DOWN") or (s2 == "DOWN" and btc_dir == "UP")
            if counter_s2 and btc_dir != "FLAT":
                logging.info(f"{TAG} SKIP SMA5_XRP {s2} — BTC dir={btc_dir} contra-momentum")
            else:
                mkt = await self._find_market(s2, "15m")
                if mkt:
                    tid = mkt["token_yes"] if s2 == "UP" else mkt["token_no"]
                    px = await self._get_price(tid)
                    if px:
                        await self._place(s2, tid, px, STAKE_SMA5, mkt["title"],
                                          "SMA5_15M_XRP", atr, False)
                        done.add(s2)

        # Signal 3: BB+StochRSI 5m — filtro BTC
        s3 = sigs["bb_5m"]
        if s3 and s3 not in done and sigs["vol_ok_5m"]:
            counter_s3 = (s3 == "UP" and btc_dir == "DOWN") or (s3 == "DOWN" and btc_dir == "UP")
            if counter_s3 and btc_dir != "FLAT":
                logging.info(f"{TAG} SKIP BB_5M_XRP {s3} — BTC dir={btc_dir} contra-momentum")
            else:
                mkt = await self._find_market(s3, "5m")
                if mkt:
                    tid = mkt["token_yes"] if s3 == "UP" else mkt["token_no"]
                    px = await self._get_price(tid)
                    if px and px <= MAX_ENTRY_PRICE_5M:
                        await self._place(s3, tid, px, STAKE_5M, mkt["title"],
                                          "BB_5M_XRP", atr, False)

        # Signal 4: RSI 15m — filtro BTC: DOWN XRP es débil cuando BTC sube (asimetría XRP)
        s4 = sigs["rsi_15m"]
        if s4 and s4 not in done:
            counter_s4 = (s4 == "UP" and btc_dir == "DOWN") or (s4 == "DOWN" and btc_dir == "UP")
            if counter_s4 and btc_dir != "FLAT":
                logging.info(f"{TAG} SKIP RSI_XRP {s4} — BTC dir={btc_dir} contra-momentum")
            else:
                mkt = await self._find_market(s4, "15m")
                if mkt:
                    tid = mkt["token_yes"] if s4 == "UP" else mkt["token_no"]
                    px = await self._get_price(tid)
                    if px:
                        await self._place(s4, tid, px, STAKE_RSI, mkt["title"],
                                          "RSI_15M_XRP", atr, False)

    # ── Early exit (stop-loss / trailing stop) ────────────────────────────────

    async def _sell_position(self, tid: str, pos: dict, reason: str) -> Optional[float]:
        """Vende posición en CLOB para salida anticipada (stop-loss o trailing stop).
        XRP tiene alta volatilidad y sesgo asimétrico DOWN — stop-loss es crítico
        para limitar pérdidas en señales DOWN con WR=45.2%.
        """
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

                # Update peak price seen (for trailing stop)
                max_px = pos.get("max_price", epx)
                if px > max_px:
                    pos["max_price"] = px
                    max_px = px

                # ── Determine exit condition ──────────────────────────────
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
                elif max_px >= PROFIT_LOCK_PRICE and px <= PROFIT_TRAIL_STOP:
                    sell_px = await self._sell_position(tid, pos, "TRAIL_STOP")
                    if sell_px is None:
                        continue
                    won     = True
                    exit_px = sell_px
                    early   = True
                else:
                    continue

                # ── Calcular P&L ──────────────────────────────────────────
                if early:
                    recovered = exit_px * size
                    pnl = recovered - stake
                elif won:
                    pnl = size * (1.0 - epx) - stake * FEE_RATE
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
                        ts=time.time(), leader="AUTO_XRP", market_type="crypto_updown",
                        token_id=tid, title=title, entry_price=epx,
                        exit_price=exit_px, size_usdc=stake,
                        pnl=round(pnl, 4), won=(pnl >= 0),
                        p_win_estimated=0.608 if pos.get("dual_tf") else 0.60,
                        strategy="AUTO_XRP",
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
