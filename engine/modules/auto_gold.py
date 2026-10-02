"""
AutoGold — Intraday Momentum para XAU/USD (Oro) en Polymarket.  v1.0

BACKTEST VALIDADO (2y, April 2024 – April 2026, 605 días trading):
  Threshold 0.5%: n=297 señales, WR=94.61%, Z=13.37 **
  Threshold 0.8%: n=200 señales, WR=98.50%, Z=12.08 **
  Threshold 1.0%: n=143 señales, WR=99.30%, Z=10.41 **

  → Comparable a QQQ (95.52%) y NVDA (92.38%) en auto_stocks.py
  → USING 0.8% threshold: balance óptimo entre WR y frecuencia de señal

Estrategia:
  1. Monitorear precio de GC=F (Gold front-month futures) via yfinance 1h
  2. Señal: precio_11AM_ET / cierre_ayer - 1 → si >+0.8%, LONG UP; si <-0.8%, LONG DOWN
  3. Entrar en Polymarket "Gold Up or Down on [date]" o "Will Gold reach $X?"
  4. Resolución Pyth Network — 1-min candle a las 4:59 PM ET

  WTI vs Gold:
    - Gold más estable que WTI (menos geopolítica diaria)
    - Mercados Polymarket: "Gold Up or Down on April 15, 2026" (slug-based discovery)
    - Correlación negativa con DXY, positiva con riesgo sistémico
    - Muy sensible a: CPI, FOMC, Fed statements, USD strength

Budget: $10/día máximo (modo test)
         → subir a $20 cuando confirme ≥3 trades ganadores reales

Autor: Polybot v2 (2026-04-15)
Backtest: scripts/backtest_gold.py → WR=98.5% @ 0.8%, Z=12.08 **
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
    logging.warning("[GOLD] yfinance/pandas no instalado — módulo deshabilitado")

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from core.tradfi_market_catalog import (
    ET, TradFiAssetSpec, discover_daily_contract, in_et_window,
    seconds_until_et_window,
)
from core.tradfi_price_provider import fetch_scanner_quote

TAG = "[GOLD]"
BUY = "BUY"

# ── API Endpoints ──────────────────────────────────────────────────────────────
GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# ── Parámetros de señal ────────────────────────────────────────────────────────
# Backtest 2y (605 días): 0.8% threshold → WR=98.50%, Z=12.08 **
# Gold es más estable que stocks individuales pero más direccional que oil
SIGNAL_THRESHOLD = 0.008   # 0.8% vs cierre anterior → señal significativa
SIGNAL_HOUR_ET   = 11      # 11AM ET — 1.5h después del open NY

# Ventana de entrada (UTC — EDT UTC-4 en uso actual)
# 12PM ET = 16:00 UTC | 3PM ET = 19:00 UTC (1h antes del cierre Polymarket)
ENTRY_WINDOW_START_UTC = 16   # 12PM ET = 16:00 UTC
ENTRY_WINDOW_END_UTC   = 19   # 3PM ET  = 19:00 UTC

# Filtros de precio del token
MAX_ENTRY_PRICE = 0.85   # EV > 0 si WR=98.5% y pagamos < $0.85
MIN_ENTRY_PRICE = 0.42   # skip si ya está casi resuelto en dirección contraria

# ── Sizing ─────────────────────────────────────────────────────────────────────
# Kelly: WR=98.5%, p=0.985, q=0.015, b=(1-0.60)/0.60=0.667 → f*=0.98 (muy agresivo)
# Usar Kelly fraccionado: 8% del Kelly = conservador para modo prueba
WR_ESTIMATE         = 0.985  # validado en backtest @ threshold 0.8%
MAX_STAKE_PER_TRADE = 2.0    # máximo $2 por trade (modo prueba — subir a $5 al confirmar)
MIN_STAKE_PER_TRADE = 0.50   # mínimo $0.50
KELLY_FRACTION      = 0.08   # 8% del Kelly teórico (conservador)
BUDGET              = 20.0   # budget base para kelly sizing (mayor que oil por WR más alto)

# ── Budget diario ──────────────────────────────────────────────────────────────
MAX_DAILY_BUDGET    = 10.0   # máximo $10/día (test — subir a $20 si confirma 3 trades)

# ── Control de posiciones ──────────────────────────────────────────────────────
MAX_OPEN_POSITIONS  = 1      # solo 1 posición Gold (1 mercado diario)
POLL_INTERVAL_S     = 1800   # re-evaluar cada 30 minutos
JOURNAL_PATH        = Path("logs/auto_gold_journal.jsonl")

# PAPER LOCK 2026-04-19: hardcoded True. TIER 2 sin historial live (0 trades en journal).
# Para activar live: cambiar este valor a False directamente en codigo (NUNCA usar env var).
# Requiere: >=5 trades paper confirmados + revision manual antes de pasar a False.
_PAPER_LOCKED       = True   # PAPER LOCKED — nunca ha tradeado en live

# ── Nombres de meses para slug del evento ─────────────────────────────────────
# Patrón verificado: "gold-up-or-down-on-{month}-{day}-{year}"
# Ejemplo:           "gold-up-or-down-on-april-15-2026"
_MONTH_NAMES = {
    1: "january",  2: "february", 3: "march",    4: "april",
    5: "may",      6: "june",     7: "july",      8: "august",
    9: "september",10: "october", 11: "november", 12: "december",
}

# ── Calendario de riesgo GOLD-específico ──────────────────────────────────────
# Gold reacciona fuerte a: FOMC, CPI, NFP, USD strength, safe-haven flows
# Formato: "YYYY-MM-DD" → (stake_multiplier, reason)
GOLD_RISK_CALENDAR: dict[str, tuple[float, str]] = {
    "2026-04-17": (0.70,  "OPEX Abril — vol elevado en todos los activos"),
    "2026-04-18": (0.00,  "Good Friday — Mercados cerrados"),
    "2026-04-21": (0.50,  "Iran ceasefire EXPIRA — safe-haven flows en Gold impredecibles"),
    "2026-04-29": (0.70,  "FOMC día 2 — Gold muy reactivo a señales Fed"),
    "2026-05-01": (0.60,  "FOMC decisión + press conference — Gold reactivo a USD/tasas"),
    "2026-05-08": (0.70,  "NFP Jobs Report — alto vol macro, DXY/Gold correlados"),
    "2026-05-12": (0.60,  "CPI Abril — dato crítico, impacto directo en Gold"),
    "2026-05-21": (0.70,  "May OPEX + macro vol"),
}


class AutoGoldEngine:
    """
    Motor de trading de Gold (XAU/USD) en Polymarket.

    Estrategia: detecta intraday momentum de GC=F a las 11AM ET y entra en
    el mercado "Gold Up or Down on [date]" antes de que el precio refleje
    la alta probabilidad del move diario.

    Backtest validado: WR=98.50% @ 0.8% threshold, Z=12.08 (n=200 señales/2y)
    EV esperado: +$0.45 por trade a precio entrada ~$0.60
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
            f"{TAG} AutoGold v1.1 iniciado | source=OANDA:XAUUSD/TradingView | "
            f"threshold={SIGNAL_THRESHOLD*100:.1f}% | signal_hour={SIGNAL_HOUR_ET}AM ET | "
            f"WR_backtest={WR_ESTIMATE:.1%} | max_daily=${MAX_DAILY_BUDGET:.0f} | "
            f"max_stake=${MAX_STAKE_PER_TRADE:.2f} | Z=12.08 **"
        )

    # ── Session HTTP ───────────────────────────────────────────────────────────

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    # ── Loop principal ─────────────────────────────────────────────────────────

    async def run(self):
        """Loop principal — evalúa señal Gold cada POLL_INTERVAL_S segundos."""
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
        """True si estamos en la ventana de entrada (lunes-viernes, 12-3PM ET)."""
        return in_et_window(dt, SIGNAL_HOUR_ET, 15)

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

        Gold es especialmente sensible a FOMC/CPI/NFP por su relación inversa
        con tasas reales y directa con incertidumbre macro.
        """
        if today_str in GOLD_RISK_CALENDAR:
            mult, reason = GOLD_RISK_CALENDAR[today_str]
            if mult == 0.0:
                logging.warning(f"{TAG} 🚫 [{today_str}] BLOQUEADO — {reason}")
            elif mult < 1.0:
                logging.info(f"{TAG} ⚠️  [{today_str}] stake×{mult:.0%} — {reason}")
            return mult, reason

        return 1.0, ""

    # ── Evaluación principal ───────────────────────────────────────────────────

    async def _evaluate(self, now_utc: datetime):
        """Evalúa señal Gold y ejecuta trade si hay edge."""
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
            logging.debug(f"{TAG} ya tenemos posición Gold abierta — skip")
            return

        # XAUUSD is materially closer to Polymarket's Pyth Metal.XAU/USD
        # settlement feed than the GC futures proxy used by v1.0.
        quote = await fetch_scanner_quote(
            await self._get_session(), "cfd", "OANDA:XAUUSD"
        )
        signal_ret = (
            quote.return_pct
            if quote and abs(quote.return_pct) >= SIGNAL_THRESHOLD
            else None
        )

        if signal_ret is None:
            logging.debug(
                f"{TAG} sin señal Gold "
                f"(|ret| < {SIGNAL_THRESHOLD*100:.1f}% o datos insuficientes)"
            )
            return

        direction = "UP" if signal_ret > 0 else "DOWN"
        logging.info(
            f"{TAG} señal XAUUSD: ret={signal_ret:+.2%} → {direction} | "
            f"px=${quote.price:.3f} source={quote.update_mode}"
        )

        # ── Buscar mercado del día por slug ────────────────────────────────────
        market = await self._find_todays_market(now_utc)
        if market is None:
            logging.warning(f"{TAG} mercado Gold del día no encontrado en Polymarket")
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
            f"{TAG} TRADE: Gold {direction} | "
            f"ret={signal_ret:+.2%} | price={price:.3f} | "
            f"stake=${stake:.2f} | risk×{risk_mult:.0%} | "
            f"EV={ev_pct:+.1f}% | {market['slug']}"
        )

        await self._place_order(
            direction, token_id, price, stake, market["title"],
            market.get("tick_size", "0.01"),
        )

    # ── Señal yfinance GC=F ────────────────────────────────────────────────────

    def _get_gold_signal(self) -> Optional[float]:
        """
        Descarga datos de GC=F (Gold front-month futures) via yfinance y calcula
        el retorno vs cierre anterior.

        Gold cotiza ~24h/día en CME Globex (pausa breve ~4:45-6PM ET).
        Usamos el cierre a las 4-5PM ET del día anterior como referencia
        (settlement daily NY session).

        Returns:
            float: positivo → señal UP, negativo → señal DOWN
            None:  sin señal (|ret| < threshold o datos insuficientes)
        """
        try:
            df = yf.download(
                "GC=F", period="5d", interval="1h",
                auto_adjust=True, progress=False
            )
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            if len(df) < 8:
                logging.warning(f"{TAG} GC=F: datos insuficientes ({len(df)} barras)")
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
            # para mayor representatividad del settlement diario de Gold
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
                f"{TAG} GC=F: prev_close=${prev_close:.2f} | "
                f"current=${current_price:.2f} | ret={ret:+.2%}"
            )

            if abs(ret) < SIGNAL_THRESHOLD:
                logging.debug(
                    f"{TAG} |ret|={abs(ret):.3f} < {SIGNAL_THRESHOLD:.3f} — sin señal"
                )
                return None

            return ret

        except Exception as e:
            logging.warning(f"{TAG} error descargando GC=F: {e}")
            return None

    # ── Market discovery por slug ──────────────────────────────────────────────

    async def _find_todays_market(self, now_utc: datetime) -> Optional[dict]:
        """
        Busca el mercado Gold del día usando el slug de evento en Gamma API.

        Patrones conocidos (en orden de preferencia):
          1. "gold-up-or-down-on-{month}-{day}-{year}"
          2. "xauusd-up-or-down-on-{month}-{day}-{year}"
          3. Búsqueda genérica en top markets por "gold" + "up or down"

        Endpoint: GET /events/slug/{slug} → más eficiente que búsqueda genérica.
        Fallback: GET /markets?active=true&limit=200 filtrando por keywords.
        """
        session = await self._get_session()
        spec = TradFiAssetSpec(
            "GOLD", ("gold", "xauusd"), ("xauusd", "gold", "gold-xauusd")
        )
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

        # Intentar múltiples slugs conocidos
        slugs_to_try = [
            f"gold-up-or-down-on-{month}-{day}-{year}",
            f"xauusd-up-or-down-on-{month}-{day}-{year}",
            f"gold-xauusd-up-or-down-on-{month}-{day}-{year}",
        ]

        for slug in slugs_to_try:
            try:
                async with session.get(
                    f"{GAMMA_API}/events/slug/{slug}",
                    timeout=aiohttp.ClientTimeout(total=12),
                ) as r:
                    if r.status == 404:
                        continue
                    if r.status != 200:
                        logging.warning(f"{TAG} events/slug HTTP {r.status} para {slug}")
                        continue
                    event = await r.json()

                markets = event.get("markets", [])
                if not markets:
                    continue

                for m in markets:
                    result = self._parse_market_tokens(m, slug)
                    if result:
                        logging.info(
                            f"{TAG} mercado encontrado via slug: "
                            f"{result['title'][:55]} | "
                            f"vol={m.get('volume', 'N/A')}"
                        )
                        return result
            except Exception as e:
                logging.debug(f"{TAG} error probando slug {slug}: {e}")
                continue

        # Fallback: búsqueda genérica por keywords
        logging.debug(f"{TAG} slugs no encontrados — intentando búsqueda genérica")
        return await self._find_market_generic(now_et)

    async def _find_market_generic(self, now_et: datetime) -> Optional[dict]:
        """
        Búsqueda genérica de mercados Gold en Polymarket.
        Fallback cuando el slug exacto no existe.
        """
        session = await self._get_session()
        try:
            params = {"active": "true", "limit": "200", "closed": "false",
                      "order": "volume", "ascending": "false"}
            async with session.get(
                f"{GAMMA_API}/markets",
                params=params,
                timeout=aiohttp.ClientTimeout(total=12),
            ) as r:
                if r.status != 200:
                    return None
                markets = await r.json()

            today_et = now_et.date()
            gold_kw  = ["gold", "xau", "xauusd"]

            for m in markets:
                title = (m.get("question") or m.get("title") or "").lower()
                if not any(kw in title for kw in gold_kw):
                    continue
                if "up or down" not in title:
                    continue

                # Intentar confirmar que es de hoy
                end_dt_str = m.get("endDate") or m.get("endDateIso", "")
                if end_dt_str:
                    try:
                        end_dt = datetime.fromisoformat(end_dt_str.replace("Z", "+00:00"))
                        end_date = (end_dt + timedelta(hours=-4)).date()
                        if end_date != today_et:
                            continue
                    except Exception:
                        pass  # Si no podemos parsear la fecha, seguimos

                result = self._parse_market_tokens(m, "generic_search")
                if result:
                    result["slug"] = "generic_search"
                    logging.info(f"{TAG} mercado encontrado via búsqueda genérica: {result['title'][:55]}")
                    return result

            logging.info(f"{TAG} ningún mercado Gold Up/Down encontrado hoy")
            return None

        except Exception as e:
            logging.error(f"{TAG} error en búsqueda genérica: {e}", exc_info=True)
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

        # Determinar cuál token es UP (primer outcome = Up en estos markets)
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

        Con WR=98.5% y precio típico $0.60:
          b = 0.667, f* = (0.985×0.667 - 0.015)/0.667 = 0.972
          raw = 0.972 × 0.08 × 20 = $1.56 → capped en $2.00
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

        GTC (Good Till Cancelled) permite que la orden se quede en el libro
        si no hay liquidez inmediata — apropiado para mercados Gold con
        liquidez variable.
        """
        try:
            # ── PAPER LOCK: loguear señal sin ejecutar orden real ──────────────
            if _PAPER_LOCKED:
                if token_id in self._paper_seen:
                    return
                self._paper_seen.add(token_id)
                logging.info(
                    f"{TAG} [PAPER] SEÑAL Gold {direction} | "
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
                    f"{TAG} ✅ Gold {direction} [{status.upper()}] | "
                    f"stake=${stake:.2f} @ {price:.3f} | "
                    f"daily=${self._daily_spend:.2f}/${MAX_DAILY_BUDGET:.0f} | "
                    f"title={title[:45]}"
                )
                # Sync to TG_STATE so dashboard shows gold positions
                try:
                    from engine.modules.tg_commands import TG_STATE
                    TG_STATE["open_positions"][token_id] = {
                        "asset":           title,
                        "size_usdc":       stake,
                        "entry_price":     price,
                        "live_price":      price,
                        "strategy":        "AUTO_GOLD",
                        "side":            direction,        # "UP" or "DOWN"
                        "market_type":     "commodities_intraday",
                        "p_win_estimated": WR_ESTIMATE,      # 0.985 backtest
                        "_open_ts":        time.time(),
                    }
                except Exception:
                    pass
            else:
                logging.warning(f"{TAG} GTC rechazado o sin fill: {resp}")

        except Exception as e:
            logging.error(f"{TAG} error en _place_order: {e}", exc_info=True)

    # ── Stop-Loss Monitor ──────────────────────────────────────────────────────

    async def _monitor_stop_loss(self):
        """
        Loop de monitoreo: verifica precio de posiciones cada 60s.
        - px >= 0.95 → WIN (resolución favorable)
        - px <= 0.05 → LOSS (resolución desfavorable)
        - px <= 0.35 → STOP LOSS (venta anticipada, recupera ~57%)

        Note: backtest mostró que SL@0.30 mejora PnL vs Hold.
        Usamos 0.35 para Gold (ligeramente más holgado por menor volatilidad intraday).
        """
        SL_PRICE      = 0.35
        MONITOR_INTV  = 60   # segundos

        await asyncio.sleep(30)
        while True:
            try:
                to_close: list[str] = []
                for token_id, pos in list(self._open_pos.items()):
                    if self._ks.state.triggered:
                        break
                    px = await self._get_token_price(token_id)
                    if px is None:
                        continue

                    if px >= 0.95:
                        pnl = round((1.0 - pos["price"]) * (pos["stake"] / pos["price"]), 2)
                        logging.info(f"{TAG} [WIN] Gold {pos['direction']} resuelto pnl=+${pnl:.2f}")
                        self._pnl += pnl
                        self._log_journal(pos.get("direction", "?"), pos["title"],
                                          1.0, pos["stake"], "resolved_win")
                        to_close.append(token_id)

                    elif px <= 0.05:
                        pnl = -pos["stake"]
                        logging.info(f"{TAG} [LOSS] Gold {pos['direction']} resuelto pnl=${pnl:.2f}")
                        self._pnl += pnl
                        self._log_journal(pos.get("direction", "?"), pos["title"],
                                          0.0, pos["stake"], "resolved_loss")
                        to_close.append(token_id)

                    elif px <= SL_PRICE:
                        logging.info(
                            f"{TAG} [SL] Gold precio={px:.3f} ≤ {SL_PRICE} "
                            f"(entrada={pos['price']:.3f}) — STOP LOSS"
                        )
                        # Intentar venta a mercado
                        size = round(pos["stake"] / pos["price"], 4)
                        try:
                            sell_args = OrderArgs(price=px, size=size, side="SELL", token_id=token_id)
                            signed = self._client.create_order(sell_args, PartialCreateOrderOptions(tick_size=0.01))
                            resp   = self._client.post_order(signed, OrderType.GTC)
                            if resp and resp.get("status") in ("matched", "filled", "live"):
                                pnl = round(px * size - pos["stake"], 2)
                                logging.info(f"{TAG} [SL SELL] pnl=${pnl:+.2f}")
                                self._pnl += pnl
                                self._log_journal(pos.get("direction", "?"), pos["title"],
                                                  px, pos["stake"], "stop_loss")
                                to_close.append(token_id)
                        except Exception as sl_e:
                            logging.warning(f"{TAG} error en SL sell: {sl_e}")

                for tid in to_close:
                    self._open_pos.pop(tid, None)
                    try:
                        from engine.modules.tg_commands import TG_STATE
                        TG_STATE["open_positions"].pop(tid, None)
                    except Exception:
                        pass

            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"{TAG} error en _monitor_stop_loss: {e}", exc_info=True)

            await asyncio.sleep(MONITOR_INTV)

    # ── Journal ────────────────────────────────────────────────────────────────

    def _log_journal(
        self, direction: str, title: str,
        price: float, stake: float, event: str
    ):
        """Persiste trade en JSONL para análisis posterior."""
        entry = {
            "ts":        time.time(),
            "asset":     "GOLD",
            "yf_ticker": "GC=F",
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
        print("AutoGold — Demo señal GC=F")
        print("=" * 55)

        if not _DATA_OK:
            print("ERROR: yfinance no disponible")
            return

        # Test señal
        print("\n[1] Señal GC=F (yfinance)...")
        engine = object.__new__(AutoGoldEngine)
        engine._session = None
        sig = engine._get_gold_signal()
        if sig is not None:
            direction = "UP" if sig > 0 else "DOWN"
            print(f"  Señal: {sig:+.2%} → {direction}")
            # EV estimado
            est_price = 0.60
            wr = WR_ESTIMATE
            ev = wr * (1 - est_price) - (1 - wr) * est_price
            print(f"  EV estimado @ precio ${est_price:.2f}: ${ev:.3f} por ${MAX_STAKE_PER_TRADE:.2f} trade")
        else:
            print("  Sin señal (|ret| < threshold o fuera de horario)")

        # Test market discovery
        print("\n[2] Buscando mercado Gold del día (slug)...")
        engine._session = None
        now = datetime.now(timezone.utc)
        market = await engine._find_todays_market(now)
        if market:
            print(f"  Mercado: {market['title'][:60]}")
            print(f"  Slug:    {market['slug']}")
            print(f"  Token UP:   {str(market['token_up'])[:25]}...")
            print(f"  Token DOWN: {str(market['token_down'])[:25]}...")

            up_price   = await engine._get_token_price(market["token_up"])
            down_price = await engine._get_token_price(market["token_down"])
            if up_price:
                print(f"  Precio UP:   ${up_price:.3f}")
            if down_price:
                print(f"  Precio DOWN: ${down_price:.3f}")
        else:
            print("  No se encontró mercado Gold para hoy")

        # Test risk calendar
        print("\n[3] Calendario de riesgo...")
        engine2 = object.__new__(AutoGoldEngine)
        test_dates = ["2026-04-15", "2026-04-18", "2026-04-21", "2026-05-01", "2026-05-12"]
        for date_str in test_dates:
            mult, reason = engine2._get_risk_params(date_str)
            bar = "🚫" if mult == 0 else ("⚠️ " if mult < 1.0 else "✅")
            print(f"  {bar} {date_str}: mult={mult:.0%} — {reason or 'día normal'}")

        # Test kelly
        print("\n[4] Kelly sizing...")
        engine3 = object.__new__(AutoGoldEngine)
        for px in [0.50, 0.60, 0.65, 0.70, 0.75, 0.80]:
            stake = engine3._kelly_stake(WR_ESTIMATE, px)
            ev = WR_ESTIMATE * (1 - px) - (1 - WR_ESTIMATE) * px
            print(f"  precio={px:.2f} → stake=${stake:.2f} | EV per $1=${ev:.3f}")

        if engine._session and not engine._session.closed:
            await engine._session.close()

    asyncio.run(demo())
