"""
AutoOil — Intraday Momentum para WTI Crude Oil en Polymarket.  v1.0

Mercado objetivo: "WTI Crude Oil (WTI) Up or Down on [date]"
Resolución: Pyth Network — 1-min candle a las 4:59 PM ET
Señal:      yfinance CL=F (WTI front-month futures, delay ~15min)

Edge base:
  Si WTI está >0.8% vs cierre previo a las 11AM ET → cierra UP/DOWN con alta probabilidad.
  Estrategia análoga a auto_stocks (WR=92%+ en acciones) pero aplicada a oil.

  WTI vs stocks:
    - Más volátil (2-3% moves son normales) → threshold 0.8% en lugar de 0.5%
    - Mercados Polymarket tienen vol bajo (~$1.7K vs $60K+ en QQQ)
      → Discovery por slug de evento (no top-200 por volumen general)
    - Correlación negativa fuerte con USD (−0.81 con SPY)
    - Muy sensible a geopolítica (Iran, OPEC), inventarios EIA

BACKTEST VALIDADO (scripts/backtest_oil.py, 2y CL=F 2024-2026, 605 días, 352 señales @ 0.8%):
  WR=93.47%, Z=14.13** (H0: WR=56.1% break-even) | UP: 95.14% | DOWN: 91.62%
  Por día: Lun=90.6%, Mar=94.3%, Mié(EIA)=88.2%, Jue=95.2%, Vie=98.4%
  Break-even Polymarket: 56.1% (p=fee×(1-price)+price, fee=2%) — edge +37pp sobre break-even
  Nota: Z=33 citado anteriormente usaba SE observado en lugar del SE nulo — fórmula incorrecta

Riesgo macro específico:
  - Miércoles 10:30 AM ET: EIA Petroleum Status Report → reduce stake 30%
  - Iran ceasefire April 21 → stake reducido 70%
  - OPEC meeting dates → skip si confirmado

Budget: $10/día máximo (modo test — igualar a auto_stocks v1)
         → subir a $20 cuando confirme ≥3 trades ganadores

Autor: Polybot v2 (2026-04-14)
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import aiohttp

try:
    import yfinance as yf
    import pandas as pd
    _DATA_OK = True
except ImportError:
    _DATA_OK = False
    logging.warning("[OIL] yfinance/pandas no instalado — módulo deshabilitado")

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from core.tradfi_market_catalog import (
    ET, TradFiAssetSpec, discover_daily_contract, in_et_window,
    seconds_until_et_window,
)
from core.tradfi_price_provider import fetch_scanner_quote

TAG = "[OIL]"
BUY = "BUY"

# ── API Endpoints ──────────────────────────────────────────────────────────────
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# ── Parámetros de señal ────────────────────────────────────────────────────────
# WTI es más volátil que acciones → threshold ligeramente mayor (señal más limpia)
SIGNAL_THRESHOLD = 0.008   # 0.8% vs cierre anterior → señal significativa
SIGNAL_HOUR_ET   = 11      # 11AM ET — 1.5h después del open NY

# Ventana de entrada (UTC — EDT UTC-4 en uso actual)
ENTRY_WINDOW_START_UTC = 16   # 12PM ET = 16:00 UTC
ENTRY_WINDOW_END_UTC   = 20   # 4PM ET  = 20:00 UTC (mercado cierra 4:59PM ET)

# Filtros de precio del token
MAX_ENTRY_PRICE = 0.84   # EV > 0 si WR=85% y pagamos < $0.84
MIN_ENTRY_PRICE = 0.42   # skip si ya está casi resuelto en dirección contraria

# ── Sizing ─────────────────────────────────────────────────────────────────────
WR_ESTIMATE         = 0.935  # backtest validado: 2y CL=F @ 0.8% threshold, n=352, WR=93.47%, Z=14.13**
                             # Z calculado correctamente: (WR-0.561)/sqrt(0.561×0.439/n) vs break-even H0
                             # (era 0.85 estimado — backtest confirma edge REAL y mayor al esperado)
MAX_STAKE_PER_TRADE = 5.0    # +$2 → 3→5 proporcional al budget ampliado
MIN_STAKE_PER_TRADE = 0.50   # mínimo $0.50
KELLY_FRACTION      = 0.10   # 10% del Kelly (subido de 8% — edge validado en backtest)
BUDGET              = 50.0   # +$30 → 20→50 (WR=93.5% Z=14.13 justifica aumento)

# ── Budget diario ──────────────────────────────────────────────────────────────
MAX_DAILY_BUDGET    = 25.0   # +$10 → 15→25/día proporcional al budget (WR=93.5%)

# ── Control de posiciones ──────────────────────────────────────────────────────
MAX_OPEN_POSITIONS  = 1      # solo 1 posición WTI (1 mercado por día)
POLL_INTERVAL_S     = 1800   # re-evaluar cada 30 minutos
JOURNAL_PATH        = Path("logs/auto_oil_journal.jsonl")

# PAPER LOCK 2026-04-19: hardcoded True. TIER 2 sin historial live (0 trades en journal).
# Para activar live: cambiar este valor a False directamente en codigo (NUNCA usar env var).
# Requiere: >=5 trades paper confirmados + revision manual antes de pasar a False.
_PAPER_LOCKED       = True   # PAPER LOCKED — nunca ha tradeado en live

# ── Nombres de meses para construir slug del evento ───────────────────────────
# Slug pattern: "wti-up-or-down-on-{month}-{day}-{year}"
# Ejemplo:      "wti-up-or-down-on-april-14-2026"
_MONTH_NAMES = {
    1: "january",  2: "february", 3: "march",    4: "april",
    5: "may",      6: "june",     7: "july",      8: "august",
    9: "september",10: "october", 11: "november", 12: "december",
}

# ── Calendario de riesgo OIL-específico ───────────────────────────────────────
# Formato: "YYYY-MM-DD" → (stake_multiplier, reason)
# Nota: EIA Petroleum Report (miércoles) se maneja como regla semanal en código
OIL_RISK_CALENDAR: dict[str, tuple[float, str]] = {
    "2026-04-17": (0.60,  "OPEX Abril — vol elevado en energía + gamma unwind"),
    "2026-04-18": (0.00,  "Good Friday — Mercados cerrados"),
    "2026-04-21": (0.30,  "Iran ceasefire EXPIRA — riesgo geopolítico extremo para oil"),
    "2026-04-29": (0.60,  "FOMC día 2 — impacto USD → oil (correlación inversa)"),
    "2026-05-01": (0.60,  "FOMC decisión + press conference — oil reactivo a USD"),
    "2026-05-08": (0.70,  "NFP Jobs Report — alto vol macro, oil correlacionado"),
    "2026-05-12": (0.70,  "CPI Abril — dato macro crítico, USD/oil reactivos"),
    "2026-05-21": (0.70,  "May OPEX + post-NVDA — vol en toda la curva"),
}


class AutoOilEngine:
    """
    Motor de trading de WTI Crude Oil en Polymarket.

    Estrategia: detecta intraday momentum de CL=F a las 11AM ET y entra en
    el mercado "WTI Crude Oil Up or Down on [date]" antes de que el precio
    refleje la alta probabilidad del move diario.

    Discovery de mercado: usa el endpoint /events/slug directamente ya que
    los mercados WTI tienen volumen bajo y pueden no aparecer en top-200
    general de la API.
    """

    def __init__(self, client: ClobClient, kill_switch: KillSwitch):
        self._client          = client
        self._ks              = kill_switch
        self._session: Optional[aiohttp.ClientSession] = None
        self._open_pos: dict[str, dict] = {}   # {token_id: {direction, title, price, stake, ts}}
        self._daily_spend     = 0.0
        self._paper_seen: set[str] = set()
        self._day_reset       = datetime.now(timezone.utc).date()
        self._pnl             = 0.0
        JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
        logging.info(
            f"{TAG} AutoOil v1.1 iniciado | source=NYMEX:CL1!/TradingView | "
            f"threshold={SIGNAL_THRESHOLD*100:.1f}% | signal_hour={SIGNAL_HOUR_ET}AM ET | "
            f"WR_est={WR_ESTIMATE:.0%} | max_daily=${MAX_DAILY_BUDGET:.0f} | "
            f"max_stake=${MAX_STAKE_PER_TRADE:.2f}"
        )

    # ── Session HTTP ───────────────────────────────────────────────────────────

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── Loop principal ─────────────────────────────────────────────────────────

    async def run(self):
        """Loop principal — evalúa señal WTI cada POLL_INTERVAL_S segundos."""
        logging.info(f"{TAG} loop iniciado | ventana {ENTRY_WINDOW_START_UTC}:00-{ENTRY_WINDOW_END_UTC}:00 UTC")
        while True:
            try:
                if self._ks.state.triggered:
                    logging.debug(f"{TAG} kill switch activo — pausando")
                    await asyncio.sleep(300)
                    continue

                now_utc = datetime.now(timezone.utc)
                if not self._in_entry_window(now_utc):
                    wait = self._secs_to_window(now_utc)
                    logging.info(
                        f"{TAG} fuera de ventana — próxima en "
                        f"{wait//3600}h{(wait%3600)//60}m"
                    )
                    await asyncio.sleep(min(wait, 3600))
                    continue

                await self._evaluate(now_utc)

            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"{TAG} error en loop: {e}", exc_info=True)

            await asyncio.sleep(POLL_INTERVAL_S)

    def _in_entry_window(self, dt: datetime) -> bool:
        """True si estamos en la ventana de entrada (lunes-viernes, 12-4PM ET)."""
        return in_et_window(dt, SIGNAL_HOUR_ET, 16)

    def _secs_to_window(self, now: datetime) -> int:
        """Segundos hasta la próxima ventana de entrada."""
        return seconds_until_et_window(now, SIGNAL_HOUR_ET)

    # ── Budget diario ──────────────────────────────────────────────────────────

    def _reset_daily_if_needed(self):
        """Reinicia el contador diario si es un nuevo día UTC."""
        today = datetime.now(timezone.utc).date()
        if today != self._day_reset:
            logging.info(
                f"{TAG} nuevo día UTC — reiniciando daily_spend "
                f"(era ${self._daily_spend:.2f})"
            )
            self._daily_spend = 0.0
            self._day_reset   = today

    # ── Calendario de riesgo ───────────────────────────────────────────────────

    def _get_risk_params(self, today_str: str) -> tuple[float, str]:
        """
        Retorna (stake_multiplier, reason) consultando el calendario de riesgo.

        Reglas por prioridad:
        1. Calendario estático (OIL_RISK_CALENDAR) si el día está listado
        2. EIA Petroleum Report (miércoles) → stake × 0.70
        3. Día normal → stake × 1.00
        """
        # Regla semanal: EIA report los miércoles (10:30 AM ET)
        today_dt = datetime.strptime(today_str, "%Y-%m-%d")
        if today_dt.weekday() == 2:  # miércoles
            eia_mult   = 0.70
            eia_reason = "EIA Petroleum Status Report (miércoles 10:30AM ET)"
        else:
            eia_mult   = 1.0
            eia_reason = ""

        # Calendario estático
        if today_str in OIL_RISK_CALENDAR:
            cal_mult, cal_reason = OIL_RISK_CALENDAR[today_str]
            # Aplicar el más conservador de los dos
            final_mult   = min(eia_mult, cal_mult)
            final_reason = cal_reason
        else:
            final_mult   = eia_mult
            final_reason = eia_reason

        if final_mult == 0.0:
            logging.warning(f"{TAG} 🚫 [{today_str}] BLOQUEADO — {final_reason}")
        elif final_mult < 1.0:
            logging.info(f"{TAG} ⚠️  [{today_str}] stake×{final_mult:.0%} — {final_reason}")

        return final_mult, final_reason

    # ── Evaluación principal ───────────────────────────────────────────────────

    async def _evaluate(self, now_utc: datetime):
        """Evalúa señal WTI y ejecuta trade si hay edge."""
        self._reset_daily_if_needed()

        today_str = now_utc.strftime("%Y-%m-%d")
        risk_mult, _ = self._get_risk_params(today_str)

        if risk_mult == 0.0:
            logging.debug(f"{TAG} día bloqueado por calendario de riesgo")
            return

        if self._daily_spend >= MAX_DAILY_BUDGET:
            logging.info(
                f"{TAG} budget diario agotado "
                f"(${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f}) — esperando mañana"
            )
            return

        if len(self._open_pos) >= MAX_OPEN_POSITIONS:
            logging.debug(f"{TAG} ya tenemos posición WTI abierta — skip")
            return

        # CL1! is the closest free active-front-month proxy. It remains paper
        # only because its rollover and delayed feed can differ from Pyth.
        quote = await fetch_scanner_quote(
            await self._get_session(), "futures", "NYMEX:CL1!"
        )
        signal_ret = (
            quote.return_pct
            if quote and abs(quote.return_pct) >= SIGNAL_THRESHOLD
            else None
        )

        if signal_ret is None:
            logging.debug(
                f"{TAG} sin señal WTI "
                f"(|ret| < {SIGNAL_THRESHOLD*100:.1f}% o datos insuficientes)"
            )
            return

        direction = "UP" if signal_ret > 0 else "DOWN"
        logging.info(
            f"{TAG} señal WTI: ret={signal_ret:+.2%} → {direction} | "
            f"px=${quote.price:.3f} source={quote.update_mode}"
        )

        # ── Buscar mercado del día por slug ────────────────────────────────────
        market = await self._find_todays_market(now_utc)
        if market is None:
            logging.warning(f"{TAG} mercado WTI del día no encontrado en Polymarket")
            return

        token_id = market["token_up"] if direction == "UP" else market["token_down"]

        if token_id in self._open_pos:
            logging.debug(f"{TAG} ya tenemos posición en este token")
            return

        # ── Precio del token ───────────────────────────────────────────────────
        price = await self._get_token_price(token_id)
        if price is None:
            logging.warning(f"{TAG} no se pudo obtener precio del token")
            return

        if price > MAX_ENTRY_PRICE:
            logging.info(
                f"{TAG} SKIP — precio {price:.2f} > {MAX_ENTRY_PRICE:.2f} "
                f"(move ya priceado en mercado)"
            )
            return
        if price < MIN_ENTRY_PRICE:
            logging.info(
                f"{TAG} SKIP — precio {price:.2f} < {MIN_ENTRY_PRICE:.2f} "
                f"(dirección contraria ya resuelta)"
            )
            return

        # ── Kelly sizing + riesgo ──────────────────────────────────────────────
        stake = self._kelly_stake(WR_ESTIMATE, price)
        stake = round(stake * risk_mult, 2)

        if stake < MIN_STAKE_PER_TRADE:
            logging.debug(
                f"{TAG} stake ${stake:.2f} < mínimo ${MIN_STAKE_PER_TRADE:.2f} "
                f"(post risk_mult={risk_mult:.0%}) — skip"
            )
            return

        # Verificar budget diario
        if self._daily_spend + stake > MAX_DAILY_BUDGET:
            remaining = MAX_DAILY_BUDGET - self._daily_spend
            if remaining < MIN_STAKE_PER_TRADE:
                logging.info(
                    f"{TAG} budget insuficiente — restante=${remaining:.2f} "
                    f"< mínimo ${MIN_STAKE_PER_TRADE:.2f}"
                )
                return
            stake = round(remaining, 2)
            logging.info(f"{TAG} stake reducido a ${stake:.2f} (budget restante)")

        # ── EV log ────────────────────────────────────────────────────────────
        ev_pct = (WR_ESTIMATE * (1 - price) - (1 - WR_ESTIMATE) * price) / price * 100
        logging.info(
            f"{TAG} TRADE: WTI {direction} | "
            f"ret={signal_ret:+.2%} | price={price:.3f} | "
            f"stake=${stake:.2f} | risk×{risk_mult:.0%} | "
            f"EV={ev_pct:+.1f}% | {market['slug']}"
        )

        await self._place_order(
            direction, token_id, price, stake, market["title"],
            market.get("tick_size", "0.01"),
        )

    # ── Señal yfinance CL=F ────────────────────────────────────────────────────

    def _get_wti_signal(self) -> Optional[float]:
        """
        Descarga datos de CL=F (WTI front-month futures) via yfinance y calcula
        el retorno vs cierre anterior.

        WTI cotiza ~24/7 en CME Globex (pausa 1h/día a las 5PM ET).
        Usamos el cierre a las 4-5PM ET del día anterior como referencia
        (más representativo del settlement diario).

        Returns:
            float: positivo → señal UP, negativo → señal DOWN
            None:  sin señal (|ret| < threshold o datos insuficientes)
        """
        try:
            df = yf.download(
                "CL=F", period="5d", interval="1h",
                auto_adjust=True, progress=False
            )
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            if len(df) < 8:
                logging.warning(f"{TAG} CL=F: datos insuficientes ({len(df)} barras)")
                return None

            # Convertir a timezone ET
            if df.index.tz is None:
                df.index = df.index.tz_localize("UTC")
            df.index = df.index.tz_convert("America/New_York")
            df["date"] = df.index.date
            df["hour"] = df.index.hour

            today        = df.index[-1].date()
            trading_days = sorted(df["date"].unique())

            if len(trading_days) < 2:
                return None

            today_idx = trading_days.index(today) if today in trading_days else -1
            if today_idx < 1:
                return None

            prev_day  = trading_days[today_idx - 1]
            prev_bars = df[df["date"] == prev_day]
            if len(prev_bars) == 0:
                return None

            # Cierre previo: preferir barras de las 4-6PM ET (cierre NY session)
            # para mayor representatividad del settlement diario de oil
            close_bars = prev_bars[prev_bars["hour"].isin([16, 17, 18])]
            if len(close_bars) > 0:
                prev_close = float(close_bars["Close"].iloc[-1])
            else:
                prev_close = float(prev_bars["Close"].iloc[-1])

            today_bars = df[df["date"] == today]
            if len(today_bars) == 0:
                return None

            current_hour = today_bars.index[-1].hour
            if current_hour < SIGNAL_HOUR_ET:
                logging.debug(
                    f"{TAG} hora ET actual {current_hour}h < señal {SIGNAL_HOUR_ET}h — esperar"
                )
                return None

            current_price = float(today_bars["Close"].iloc[-1])
            ret           = (current_price / prev_close) - 1

            logging.info(
                f"{TAG} CL=F: prev_close=${prev_close:.2f} | "
                f"current=${current_price:.2f} | ret={ret:+.2%}"
            )

            if abs(ret) < SIGNAL_THRESHOLD:
                logging.debug(
                    f"{TAG} |ret|={abs(ret):.3f} < {SIGNAL_THRESHOLD:.3f} — sin señal"
                )
                return None

            return ret

        except Exception as e:
            logging.warning(f"{TAG} error descargando CL=F: {e}")
            return None

    # ── Market discovery por slug ──────────────────────────────────────────────

    async def _find_todays_market(self, now_utc: datetime) -> Optional[dict]:
        """
        Busca el mercado WTI del día usando el slug de evento en Gamma API.

        Patrón verificado: wti-up-or-down-on-{month}-{day}-{year}
        Ejemplo:           wti-up-or-down-on-april-14-2026

        Endpoint: GET /events/slug/{slug}

        Ventaja sobre búsqueda genérica: WTI markets tienen volumen bajo
        (~$1.7K) y pueden no aparecer en los top-200 de la API general.
        """
        session = await self._get_session()
        spec = TradFiAssetSpec("WTI", ("wti", "crude oil"), ("wti",))
        contract = await discover_daily_contract(
            session, spec, now_utc.astimezone(ET).date()
        )
        if contract:
            try:
                from core.clob_book_cache import get_clob_book_cache
                get_clob_book_cache().subscribe([contract.token_up, contract.token_down])
            except Exception:
                pass
            return {
                "title": contract.title,
                "token_up": contract.token_up,
                "token_down": contract.token_down,
                "tick_size": contract.tick_size,
                "liquidity": contract.liquidity,
                "slug": contract.slug,
            }

        now_et = now_utc.astimezone(ET)
        month     = _MONTH_NAMES[now_et.month]
        day       = now_et.day
        year      = now_et.year
        slug      = f"wti-up-or-down-on-{month}-{day}-{year}"

        try:
            async with session.get(
                f"{GAMMA_API}/events/slug/{slug}",
                timeout=aiohttp.ClientTimeout(total=12),
            ) as r:
                if r.status == 404:
                    logging.debug(f"{TAG} slug no encontrado: {slug}")
                    return None
                if r.status != 200:
                    logging.warning(f"{TAG} events/slug HTTP {r.status} para {slug}")
                    return None
                event = await r.json()

            markets = event.get("markets", [])
            if not markets:
                logging.warning(f"{TAG} evento encontrado pero sin markets: {slug}")
                return None

            # Parsear el primer market del evento (único para Up/Down diario)
            for m in markets:
                result = self._parse_market_tokens(m, slug)
                if result:
                    logging.info(
                        f"{TAG} mercado encontrado: "
                        f"{result['title'][:55]} | "
                        f"vol={m.get('volume', 'N/A')}"
                    )
                    return result

            logging.warning(f"{TAG} evento {slug} encontrado pero sin market parseable")
            return None

        except Exception as e:
            logging.error(f"{TAG} error buscando slug {slug}: {e}", exc_info=True)
            return None

    def _parse_market_tokens(self, m: dict, slug: str) -> Optional[dict]:
        """Extrae token_up / token_down de un market dict de la Gamma API."""
        tokens_raw = m.get("clobTokenIds") or []
        if isinstance(tokens_raw, str):
            try:
                tokens = json.loads(tokens_raw)
            except Exception:
                return None
        else:
            tokens = list(tokens_raw)

        if len(tokens) < 2:
            return None

        outcomes_raw = m.get("outcomes", "[]")
        if isinstance(outcomes_raw, str):
            try:
                outcomes = json.loads(outcomes_raw)
            except Exception:
                outcomes = []
        else:
            outcomes = list(outcomes_raw) if outcomes_raw else []

        # Determinar cuál token es UP (primer outcome = Up en WTI markets)
        up_first = True
        if outcomes and len(outcomes) >= 2:
            first    = str(outcomes[0]).lower()
            up_first = "up" in first or "yes" in first or "higher" in first

        return {
            "title":      m.get("question") or m.get("title") or slug,
            "token_up":   tokens[0] if up_first else tokens[1],
            "token_down": tokens[1] if up_first else tokens[0],
            "condition":  m.get("conditionId", ""),
            "slug":       slug,
        }

    # ── Pricing ────────────────────────────────────────────────────────────────

    async def _get_token_price(self, token_id: str) -> Optional[float]:
        """Consulta el midpoint del token en el CLOB de Polymarket."""
        session = await self._get_session()
        try:
            async with session.get(
                f"{CLOB_API}/midpoint",
                params={"token_id": token_id},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return None
                data  = await r.json()
                mid   = data.get("mid")
                return float(mid) if mid is not None else None
        except Exception as e:
            logging.debug(f"{TAG} error precio {str(token_id)[:14]}...: {e}")
            return None

    # ── Kelly sizing ───────────────────────────────────────────────────────────

    def _kelly_stake(self, wr: float, price: float) -> float:
        """
        Kelly sizing para apuesta binaria de Polymarket.

        b     = (1 - price) / price  (pago por $1 si ganamos)
        f*    = (wr*b - (1-wr)) / b  (fracción Kelly)
        stake = min(f* × KELLY_FRACTION × BUDGET, MAX_STAKE)
        """
        if price <= 0 or price >= 1:
            return 0.0
        q = 1.0 - wr
        b = (1.0 - price) / price
        if b <= 0:
            return 0.0
        kelly_f = (wr * b - q) / b
        if kelly_f <= 0:
            return 0.0
        raw = kelly_f * KELLY_FRACTION * BUDGET
        return min(max(raw, 0.0), MAX_STAKE_PER_TRADE)

    # ── Order execution ────────────────────────────────────────────────────────

    async def _place_order(
        self, direction: str, token_id: str,
        price: float, stake: float, title: str, tick_size: str = "0.01"
    ):
        """
        Coloca orden GTC en Polymarket CLOB.

        GTC (Good Till Cancelled) en lugar de FOK porque los mercados WTI
        tienen liquidez más baja — la orden se queda en el libro y espera
        al market maker.
        """
        try:
            # ── PAPER LOCK: loguear señal sin ejecutar orden real ──────────────
            if _PAPER_LOCKED:
                if token_id in self._paper_seen:
                    return
                self._paper_seen.add(token_id)
                logging.info(
                    f"{TAG} [PAPER] SEÑAL WTI {direction} | "
                    f"stake=${stake:.2f} @ {price:.3f} | "
                    f"daily=${self._daily_spend + stake:.2f}/${MAX_DAILY_BUDGET:.0f} | "
                    f"title={title[:45]}"
                )
                self._log_journal(direction, title, price, stake, "paper_signal")
                return
            # ──────────────────────────────────────────────────────────────────

            size = round(stake / price, 4)   # shares = USDC / precio

            order_args = OrderArgs(
                price=price,
                size=size,
                side=BUY,
                token_id=token_id,
            )
            signed_order = self._client.create_order(
                order_args,
                PartialCreateOrderOptions(tick_size=tick_size),
            )
            resp = self._client.post_order(signed_order, OrderType.GTC)

            if resp and resp.get("status") in ("matched", "filled", "live"):
                self._open_pos[token_id] = {
                    "direction": direction,
                    "title":     title,
                    "price":     price,
                    "stake":     stake,
                    "ts":        time.time(),
                }
                self._daily_spend += stake
                self._log_journal(direction, title, price, stake, "entered")
                status = resp.get("status", "?")
                logging.info(
                    f"{TAG} ✅ WTI {direction} [{status.upper()}] | "
                    f"stake=${stake:.2f} @ {price:.3f} | "
                    f"daily=${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f} | "
                    f"title={title[:45]}"
                )
                # Sync to TG_STATE so dashboard shows oil positions
                try:
                    from engine.modules.tg_commands import TG_STATE
                    TG_STATE["open_positions"][token_id] = {
                        "asset":           title,
                        "size_usdc":       stake,
                        "entry_price":     price,
                        "live_price":      price,
                        "strategy":        "AUTO_OIL",
                        "side":            direction,        # "UP" or "DOWN"
                        "market_type":     "commodities_intraday",
                        "p_win_estimated": WR_ESTIMATE,      # 0.85 estimated
                        "_open_ts":        time.time(),
                    }
                except Exception:
                    pass
            else:
                logging.warning(f"{TAG} GTC rechazado o sin fill: {resp}")

        except Exception as e:
            logging.error(f"{TAG} error en _place_order: {e}", exc_info=True)

    # ── Journal ────────────────────────────────────────────────────────────────

    def _log_journal(
        self, direction: str, title: str,
        price: float, stake: float, event: str
    ):
        """Persiste trade en JSONL para análisis posterior."""
        entry = {
            "ts":        time.time(),
            "asset":     "WTI",
            "yf_ticker": "CL=F",
            "direction": direction,
            "title":     title[:80],
            "price":     price,
            "stake":     stake,
            "event":     event,
        }
        try:
            with open(JOURNAL_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            logging.warning(f"{TAG} error escribiendo journal: {e}")

    # ── Estado ────────────────────────────────────────────────────────────────

    def status(self) -> str:
        """String de estado para logs y Telegram."""
        remaining = MAX_DAILY_BUDGET - self._daily_spend
        pos_dirs  = [v["direction"] for v in self._open_pos.values()]
        return (
            f"{TAG} posiciones={len(self._open_pos)}/{MAX_OPEN_POSITIONS} "
            f"[{', '.join(pos_dirs) or 'ninguna'}] | "
            f"budget_hoy=${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f} "
            f"(restante=${remaining:.2f}) | pnl=${self._pnl:+.2f}"
        )


# ── CLI de prueba ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import logging as _log
    _log.basicConfig(level=_log.DEBUG, format="%(asctime)s %(levelname)s %(message)s")

    async def demo():
        print("AutoOil — Demo señal WTI")
        print("=" * 55)

        if not _DATA_OK:
            print("ERROR: yfinance no disponible")
            return

        # Test señal
        print("\n[1] Señal CL=F (yfinance)...")
        engine = object.__new__(AutoOilEngine)
        engine._session = None
        sig = engine._get_wti_signal()
        if sig is not None:
            direction = "UP" if sig > 0 else "DOWN"
            print(f"  Señal: {sig:+.2%} → {direction}")
        else:
            print("  Sin señal (|ret| < threshold o fuera de horario)")

        # Test market discovery
        print("\n[2] Buscando mercado WTI del día (slug)...")
        engine._session = None
        now = datetime.now(timezone.utc)
        market = await engine._find_todays_market(now)
        if market:
            print(f"  Mercado: {market['title'][:60]}")
            print(f"  Slug:    {market['slug']}")
            print(f"  Token UP:   {str(market['token_up'])[:25]}...")
            print(f"  Token DOWN: {str(market['token_down'])[:25]}...")

            # Precios actuales
            up_price   = await engine._get_token_price(market["token_up"])
            down_price = await engine._get_token_price(market["token_down"])
            print(f"  Precio UP:   ${up_price:.3f}" if up_price else "  Precio UP:   N/A")
            print(f"  Precio DOWN: ${down_price:.3f}" if down_price else "  Precio DOWN: N/A")
        else:
            print("  No se encontró mercado WTI para hoy")

        # Test risk calendar
        print("\n[3] Calendario de riesgo...")
        engine2 = object.__new__(AutoOilEngine)
        for date_str in ["2026-04-14", "2026-04-16", "2026-04-21", "2026-04-18"]:
            mult, reason = engine2._get_risk_params(date_str)
            bar = "🚫" if mult == 0 else ("⚠️ " if mult < 1.0 else "✅")
            print(f"  {bar} {date_str}: mult={mult:.0%} — {reason or 'normal'}")

        if engine._session and not engine._session.closed:
            await engine._session.close()

    asyncio.run(demo())
