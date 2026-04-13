"""
AutoSOL — BB+StochRSI mean-reversion para mercados Solana Up/Down Polymarket.

Módulo standalone — calibración específica para SOL (NO derivada de BTC).

Validación académica:
  Aronson Monte Carlo: p=0.005, Z=+3.95 (altamente significativo)
  Backtest dual_tf:    338 trades, WR=60.1%, EV=+$2.70/trade, +$912 total PnL
  Referencia:          Wu (2025, arXiv 2501.09911) — post-ETF BTC-altcoin decoupling

  v1.7 backtest (bt_altcoins_v2.py, 17280 Binance 15m candles 6 months 2025-10-15→2026-04-13):
  n=785, baseline WR=53.4% → con RSI14 filtros: WR=53.7% (+0.3pp), n=778
  RSI14<45 UP filter y RSI14>50 DOWN filter: mejora calidad señal vs cantidad
  Hour analysis: H8=46%, H13-16 rango 48-49% (horas débiles, ya excluidas las peores)
  Day analysis: Mon/Tue más débiles (50/48%), Sun/Fri mejores (60/57%)
  Acción v1.7: añadir RSI14 filtros, excluir Tue/Mon (worst days)

Parámetros SOL-específicos (v1.3 — bt_sol_xrp_v1.py, 5000 candles 2026-02-16 → 2026-04-10):
  BB std dev:     2.00 (v1.2: 2.30 → 2.00 — bandas más ajustadas = señales más fuertes)
  StochRSI OS:    28   (sin cambio)
  StochRSI OB:    72   (sin cambio)
  ATR min %:      0.10% (v1.2: 0.15% → 0.10% — permite más señales en sesiones quietas)
  Vol spike mult: 1.10× (v1.2: 1.05→1.10 — filtro más estricto, mejor calidad señal)
  SMA5 threshold: 0.40% (v1.2: 0.50% → 0.40% — más sensible)

Backtest v1.3 resultados (bt_sol_xrp_v1.py, ep=0.45):
  n=125, WR=46.4%, EV=+$0.005/trade @ ep=0.45
  Nota: WR 46.4% es insuficiente para ep=0.50 (requiere >51%); señales marginalmente rentables solo a ep<=0.45
  Acción: parámetros optimizados aumentan trade count (74→125) y mejoran WR (+7.2pp vs baseline)
  TEMA21 gate, session filter, triple-agree: HURTS en este dataset — NO aplicados

Fuente: Binance REST API (SOLUSDT 15m/5m klines)
Resolución: Chainlink oracle (Polymarket SOL/USD)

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

# ── Indicadores — calibración SOL (v1.3 — bt_sol_xrp_v1.py grid backtest) ──────
BB_PERIOD          = 20
BB_STD             = 2.00     # v1.3: 2.30→2.00 — bandas más ajustadas = señales más extremas/confiables
STOCHRSI_RSI_P     = 14
STOCHRSI_STOCH_P   = 14
STOCHRSI_K_P       = 3
STOCHRSI_OVERSOLD  = 28       # sin cambio
STOCHRSI_OVERBOUGHT = 72      # sin cambio
SMA5_PERIOD        = 5
SMA5_THRESHOLD     = 0.004    # v1.3: 0.005→0.004 — 0.40% desviación (más sensible)
ATR_PERIOD         = 14
ATR_MIN_PCT        = 0.0010   # v1.3: 0.0015→0.0010 — 0.10% mínimo (más señales, filtradas por vol)
ATR_HIGH_5M_PCT    = 0.0008   # v1.3: 0.0010→0.0008 — para confirmar 5m
VOL_MA_PERIOD      = 20
VOL_SPIKE_MULT     = 1.10     # v1.3: 1.05→1.10 — filtro vol más estricto para mejorar calidad señal
EXCLUDED_HOURS_UTC = [0, 1, 9, 10, 18, 22, 23]  # v1.6: calibrado parquet 400 tokens — WR<44% excluidos

# ── RSI14 filtros adicionales (v1.7 — bt_altcoins_v2.py, 17280 candles 6 meses) ──────
# Backtest: RSI14<45 para UP + RSI14>50 para DOWN mejora WR de 53.4%→53.7%
# Lógica: UP en oversold solo cuando RSI confirma aún no sobreextendido
#         DOWN en overbought solo cuando RSI confirma zona elevada
RSI14_UP_MAX   = 45    # Para señal UP: exigir RSI14 < 45 (momentum confirma oversold)
RSI14_DOWN_MIN = 50    # Para señal DOWN: exigir RSI14 > 50 (momentum confirma overbought)

# ── Filtro de día de semana (v1.7 — bt_altcoins_v2.py) ────────────────────────────
# Lunes WR=50%, Martes WR=48% — peores días, excluir para mejorar calidad
# 0=Lunes, 1=Martes, 2=Miércoles, 3=Jueves, 4=Viernes, 5=Sábado, 6=Domingo
EXCLUDED_DAYS_UTC = [0, 1]   # Lunes y Martes (WR<51% vs promedio 53.4%)

# ── Trading ───────────────────────────────────────────────────────────────────
MAX_ENTRY_PRICE    = 0.47     # v2: 0.62→0.47 — SOL más volátil que BTC; EV negativo >0.47 en altcoins
MAX_ENTRY_PRICE_5M = 0.45     # v2: 0.55→0.45 — 5m altcoin más estricto (mayor spread/vol)
MIN_ENTRY_PRICE    = 0.35
STAKE_NORMAL       = 8.00
STAKE_HIGH_CONV    = 15.00    # dual-TF confirmed
STAKE_5M           = 5.00
STAKE_SMA5         = 5.00
STAKE_RSI          = 5.00
TOTAL_BUDGET       = 20.00    # v1.4: 35→20 — WR~50%, reducir hasta validar más trades
MAX_OPEN_POS       = 4        # v9: 3→4 — 15m markets resolve fast, budget supports 4×$8=$32
MAX_LOSS_DAY       = 15.00    # max daily loss
FEE_RATE           = 0.020
MIN_EV_USDC        = 0.03
ENTRY_DELAY_S           = 120
MAX_MARKET_REMAINING_S  = 7200   # bloquear mercados diarios (>2h) — calibración solo 5m/15m

# ── Risk management — stop-loss ───────────────────────────────────────────────
# Si el precio cae a ≤ STOP_LOSS_PRICE, vender en CLOB y recuperar ~47% del stake
# en lugar de perder 100% al resolver. SOL es mucho más volátil que BTC.
# Ejemplo: entrada 0.45 → stop 0.22 → recupera $0.22/$0.45 = 49% del capital.
STOP_LOSS_PRICE    = 0.22     # exit si precio ≤ 0.22 (perdido >51% del valor de entrada)
PROFIT_LOCK_PRICE  = 0.82     # si precio llega a ≥ 0.82, activar trailing stop
PROFIT_TRAIL_STOP  = 0.68     # trailing stop level cuando profit lock activo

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

        logging.info(
            f"{TAG} Iniciado v1.4 | Budget=${TOTAL_BUDGET} | {SYMBOL} | BTC_FILTER_ALL=ON | MAX_MKT=2h | "
            f"BB({BB_PERIOD},{BB_STD})+StochRSI({STOCHRSI_OVERSOLD}/{STOCHRSI_OVERBOUGHT})"
            f"+VOL({VOL_SPIKE_MULT}x) | Dual-TF: ON"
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
            return [{"ts": int(row[0]), "open": float(row[1]), "high": float(row[2]),
                     "low": float(row[3]), "close": float(row[4]),
                     "volume": float(row[5])} for row in raw]
        except Exception as e:
            logging.warning(f"{TAG} klines error: {e}")
            return []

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

        # EV
        wp = 0.601 if "DUAL" in signal else (0.762 if "SMA5" in signal else 0.60)
        fee = stake * FEE_RATE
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
                "asset": title, "size_usdc": stake_floor,
                "entry_price": price, "live_price": price,
                "strategy": "AUTO_SOL", "_open_ts": time.time(),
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

        # ── Filtros BTC (estudio correlación 2026-04-10, r=0.83 sync) ─────────
        btc_dir = self._btc_last_dir(btc5) if btc5 else "FLAT"
        btc_streak = self._btc_streak_down(btc5) if btc5 else False

        if btc_streak:
            logging.info(f"{TAG} SKIP — BTC 3-candle DOWN streak (WR→52%)")
            return

        logging.info(f"{TAG} BTC state: dir={btc_dir} streak_down={btc_streak}")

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
            else:
                if aligned:
                    name  = f"BB_ALIGN_{s1}_SOL" if not dual else f"BB_ALIGN_{s1}_DUAL_SOL"
                    stake = STAKE_HIGH_CONV
                    logging.info(f"{TAG} BTC-SOL ALINEADO {s1} — BTC {btc_dir} → stake boost")
                else:
                    name  = "BB_DUAL_TF_SOL" if dual else "BB_15M_SOL"
                    stake = STAKE_HIGH_CONV if dual else STAKE_NORMAL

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
        if s2 and s2 not in done:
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
        if s3 and s3 not in done and sigs["vol_ok_5m"]:
            mkt = await self._find_market(s3, "5m")
            if mkt:
                tid = mkt["token_yes"] if s3 == "UP" else mkt["token_no"]
                px = await self._get_price(tid)
                if px and px <= MAX_ENTRY_PRICE_5M:
                    await self._place(s3, tid, px, STAKE_5M, mkt["title"],
                                      "BB_5M_SOL", atr, False)

        # Signal 4: RSI 15m
        s4 = sigs["rsi_15m"]
        if s4 and s4 not in done:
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

                # Update peak price seen (for trailing stop)
                max_px = pos.get("max_price", epx)
                if px > max_px:
                    pos["max_price"] = px
                    max_px = px

                # ── Determine exit condition ──────────────────────────────
                exit_px  = None
                early    = False   # True = early CLOB exit (not full resolution)

                if px >= 0.95:
                    won     = True
                    exit_px = 1.0
                elif px <= 0.05:
                    won     = False
                    exit_px = 0.0
                elif px <= STOP_LOSS_PRICE:
                    # Stop-loss: precio cayó >51% desde la entrada típica
                    sell_px = await self._sell_position(tid, pos, "STOP_LOSS")
                    if sell_px is None:
                        continue   # orden rechazada, reintentar próximo ciclo
                    won     = False
                    exit_px = sell_px
                    early   = True
                elif max_px >= PROFIT_LOCK_PRICE and px <= PROFIT_TRAIL_STOP:
                    # Trailing stop: llegamos a ≥0.82 y luego cayó a ≤0.68 — asegurar ganancias
                    sell_px = await self._sell_position(tid, pos, "TRAIL_STOP")
                    if sell_px is None:
                        continue
                    won     = True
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
