"""
Trader Analyzer — Identifica y analiza traders elite en Polymarket.

Criterios de seleccion:
  - Win rate > 90%  (calculado desde closed-positions con realizedPnl > 0)
  - Mas de 100 trades realizados (closed positions)

Estrategia de descubrimiento:
  1. Fetch global /trades (sin auth) → extrae wallets activas recientes
  2. Para cada wallet candidata: pagina /closed-positions (offset=0,50,100...)
  3. Calcula win_rate = wins / total_closed
  4. Filtra: win_rate > MIN_WIN_RATE AND total_closed >= MIN_TRADES

APIs usadas (todas publicas, sin auth):
  data-api.polymarket.com/trades              -> global + por usuario
  data-api.polymarket.com/closed-positions    -> PnL por mercado resuelto
  data-api.polymarket.com/positions           -> posiciones abiertas
  data-api.polymarket.com/value               -> valor cartera
"""

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import aiohttp

DATA_URL = "https://data-api.polymarket.com"

# ── Criterios de seleccion ─────────────────────────────────────────────────────
MIN_WIN_RATE    = 0.70     # bajado de 0.90 — permite encontrar más humanos reales
MIN_TRADES      = 30       # bajado de 100 — wallets humanas tienen menos trades que bots
CLOSED_PER_PAGE = 50       # maximo por peticion en closed-positions
MAX_CLOSED_PAGES = 20      # hasta 1000 closed positions por trader
GLOBAL_TRADE_PAGES = 10    # paginas de 500 trades globales = ~5000 trades
GLOBAL_TRADE_LIMIT = 500
REFRESH_SECS    = 3600     # re-escanear cada hora
ANALYZE_CONCURRENCY = 8    # wallets analizadas en paralelo

# ── Filtros anti-bot (redención) ──────────────────────────────────────────────
# Bots de redención compran a $0.95 justo antes del cierre → WR=100% sin alpha
# Señal clave: avg_profit_pct (retorno/capital) muy bajo (~5%) vs humanos (~40-70%)
MIN_AVG_PROFIT_PCT  = 0.12   # retorno mínimo por trade ganador (bots ≈ 5%, humanos ≈ 40%+)
MAX_AVG_TRADE_USDC  = 5000   # excluir ballenas que mueven mercado (>$5K avg)
MIN_AVG_TRADE_USDC  = 1.0    # excluir dust/test wallets
MAX_WIN_STREAK_FOR_100WR = 40 # si WR=100% y streak >40 → bot de redención

# ── Modelos ────────────────────────────────────────────────────────────────────

@dataclass
class EliteTrader:
    address:      str
    name:         str
    win_rate:     float
    total_pnl:    float
    trade_count:  int        # closed positions totales
    volume:       float      # USDC comprado en total

    # Metricas enriquecidas
    avg_trade_usdc:    float = 0.0
    favorite_assets:   list  = field(default_factory=list)
    buy_ratio:         float = 1.0
    open_positions:    int   = 0
    portfolio_value:   float = 0.0
    last_trade_ts:     float = 0.0
    win_streak_max:    int   = 0

    @property
    def is_elite(self) -> bool:
        return self.win_rate >= MIN_WIN_RATE and self.trade_count >= MIN_TRADES

    @property
    def last_active_h(self) -> str:
        if not self.last_trade_ts:
            return "?"
        h = (time.time() - self.last_trade_ts) / 3600
        if h < 1:
            return f"{int(h*60)}m"
        if h < 24:
            return f"{h:.1f}h"
        return f"{h/24:.1f}d"

    def summary_text(self) -> str:
        lines = [
            f"  Wallet : {self.address}",
            f"  Nombre : {self.name or 'anonimo'}",
            f"  WinRate: {self.win_rate:.1%}  |  Closed: {self.trade_count}  |  PnL: ${self.total_pnl:+,.2f}",
            f"  Volumen: ${self.volume:,.0f}  |  Avg size: ${self.avg_trade_usdc:.2f}",
            f"  Abiertas: {self.open_positions}  |  Cartera: ${self.portfolio_value:,.2f}",
            f"  Activo hace: {self.last_active_h}  |  MaxStreak: {self.win_streak_max}",
        ]
        if self.favorite_assets:
            lines.append(f"  Top mkts: {' | '.join(self.favorite_assets[:3])}")
        return "\n".join(lines)


@dataclass
class AnalysisReport:
    scanned:    int
    elite:      int
    traders:    list
    generated:  float = field(default_factory=time.time)

    def to_telegram(self) -> str:
        ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(self.generated))
        lines = [
            f"TRADERS ELITE POLYMARKET - {ts}",
            f"Escaneados: {self.scanned} | Elite (>{MIN_WIN_RATE:.0%}, >{MIN_TRADES}): {self.elite}",
            "",
        ]
        for i, t in enumerate(self.traders[:15], 1):
            lines.append(f"#{i} {t.name or t.address[:14]}...")
            lines.append(t.summary_text())
            lines.append("")
        if self.elite > 15:
            lines.append(f"... y {self.elite - 15} traders mas en elite_traders.json")
        return "\n".join(lines)


# ── Analizador ─────────────────────────────────────────────────────────────────

class TraderAnalyzer:

    def __init__(self):
        self._elite:    list[EliteTrader] = []
        self._session:  Optional[aiohttp.ClientSession] = None
        self._sem       = asyncio.Semaphore(ANALYZE_CONCURRENCY)

    # ── Entry point ───────────────────────────────────────────────────────────

    async def run(self):
        logging.info(
            f"[ANALYZER] Iniciado | win_rate>{MIN_WIN_RATE:.0%} | "
            f"trades>{MIN_TRADES}"
        )
        async with aiohttp.ClientSession(
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as session:
            self._session = session
            while True:
                try:
                    report = await self.scan()
                    await self._publish(report)
                except Exception as e:
                    logging.error(f"[ANALYZER] Ciclo error: {e}")
                await asyncio.sleep(REFRESH_SECS)

    async def scan(self) -> AnalysisReport:
        # 1. Descubrir wallets desde el feed global de trades
        wallets = await self._discover_wallets()
        logging.info(f"[ANALYZER] {len(wallets)} wallets descubiertas")

        # 2. Analizar en paralelo (con semaforo para no saturar API)
        tasks   = [self._analyze_wallet(w) for w in wallets]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # 3. Filtrar elite
        elite = [
            r for r in results
            if isinstance(r, EliteTrader) and r.is_elite
        ]
        elite.sort(key=lambda t: (-t.win_rate, -t.total_pnl))

        self._elite = elite
        report = AnalysisReport(
            scanned = len(wallets),
            elite   = len(elite),
            traders = elite,
        )
        logging.info(
            f"[ANALYZER] Resultado: {len(elite)} elite de {len(wallets)} escaneados"
        )
        return report

    # ── Descubrimiento de wallets ─────────────────────────────────────────────

    async def _discover_wallets(self) -> list[str]:
        """
        Descarga multiples paginas del feed global de /trades (sin auth).
        Extrae wallets unicas. Aproximadamente 300-350 wallets por pagina de 500 trades.
        """
        seen = set()
        for page in range(GLOBAL_TRADE_PAGES):
            offset = page * GLOBAL_TRADE_LIMIT
            try:
                trades = await self._get(
                    f"{DATA_URL}/trades",
                    {"limit": GLOBAL_TRADE_LIMIT, "offset": offset},
                )
                if not trades:
                    break
                for t in trades:
                    w = t.get("proxyWallet", "")
                    if w:
                        seen.add(w)
                logging.info(
                    f"[ANALYZER] Pagina {page+1}/{GLOBAL_TRADE_PAGES}: "
                    f"{len(trades)} trades, {len(seen)} wallets acumuladas"
                )
            except Exception as e:
                logging.warning(f"[ANALYZER] Trades page {page}: {e}")
            await asyncio.sleep(0.3)

        return list(seen)

    # ── Analisis de una wallet ────────────────────────────────────────────────

    async def _analyze_wallet(self, address: str) -> Optional[EliteTrader]:
        """
        Calcula metricas completas para una wallet:
          - win_rate    : closed positions con realizedPnl > 0 / total
          - trade_count : total closed positions
          - total_pnl   : suma de realizedPnl
          - volume      : suma de totalBought
        """
        async with self._sem:
            try:
                closed = await self._fetch_closed_all(address)
                if not closed:
                    return None

                total = len(closed)
                wins  = sum(1 for p in closed if float(p.get("realizedPnl", 0)) > 0)

                # Necesitamos suficientes datos para ser confiables
                if total < MIN_TRADES:
                    return None

                win_rate = wins / total

                total_pnl = sum(float(p.get("realizedPnl", 0)) for p in closed)
                volume    = sum(float(p.get("totalBought", 0)) for p in closed)
                avg_size  = volume / total if total else 0

                # ── Filtro anti-bot (redención) ──────────────────────────────
                # Bots de redención: compran a $0.95 justo antes del cierre
                # → WR=100% pero retorno/capital ≈ 5% (sin alpha real)
                # Humanos reales: retorno ≈ 40-70% por trade ganador
                winning_closed = [p for p in closed if float(p.get("realizedPnl", 0)) > 0]
                if winning_closed:
                    avg_profit_pct = sum(
                        float(p.get("realizedPnl", 0)) / max(float(p.get("totalBought", 0.01)), 0.01)
                        for p in winning_closed
                    ) / len(winning_closed)
                else:
                    avg_profit_pct = 0.0

                # Excluir bots de redención (retorno < 12% = compraron casi resuelto)
                if avg_profit_pct < MIN_AVG_PROFIT_PCT:
                    logging.debug(
                        f"[ANALYZER] {address[:12]} SKIP bot-redención avg_profit={avg_profit_pct:.1%}"
                    )
                    return None

                # Excluir tamaños extremos (market-movers o dust wallets)
                if not (MIN_AVG_TRADE_USDC <= avg_size <= MAX_AVG_TRADE_USDC):
                    logging.debug(
                        f"[ANALYZER] {address[:12]} SKIP avg_size=${avg_size:.2f} fuera de rango"
                    )
                    return None

                # Nombre del trader (del primer registro)
                name = closed[0].get("name") or closed[0].get("pseudonym") or ""

                # Ultimo trade
                timestamps = [
                    float(p.get("timestamp", 0))
                    for p in closed
                    if p.get("timestamp")
                ]
                last_ts = max(timestamps) if timestamps else 0.0

                # Mercados favoritos (por frecuencia de eventSlug)
                slugs = Counter(
                    (p.get("eventSlug") or p.get("title") or "")[:40]
                    for p in closed
                )
                # Limpiar y formatear nombres de mercados
                fav = [s for s, _ in slugs.most_common(5) if s]

                # Max win streak
                streak = _max_streak([
                    float(p.get("realizedPnl", 0)) > 0
                    for p in closed
                ])

                # Excluir bots con WR=100% y racha larga (redención sistemática)
                if win_rate >= 0.999 and streak > MAX_WIN_STREAK_FOR_100WR:
                    logging.debug(
                        f"[ANALYZER] {address[:12]} SKIP WR=100% streak={streak} → bot"
                    )
                    return None

                trader = EliteTrader(
                    address       = address,
                    name          = name[:30],
                    win_rate      = round(win_rate, 4),
                    total_pnl     = round(total_pnl, 2),
                    trade_count   = total,
                    volume        = round(volume, 2),
                    avg_trade_usdc= round(avg_size, 2),
                    favorite_assets = fav,
                    last_trade_ts = last_ts,
                    win_streak_max= streak,
                )

                # Posiciones abiertas y valor cartera (no bloquea si falla)
                try:
                    pos = await self._get(
                        f"{DATA_URL}/positions",
                        {"user": address, "sizeThreshold": "0"},
                    )
                    trader.open_positions = len(pos) if pos else 0
                except Exception:
                    pass

                try:
                    val = await self._get(f"{DATA_URL}/value", {"user": address})
                    if val and isinstance(val, list):
                        trader.portfolio_value = float(val[0].get("value", 0))
                except Exception:
                    pass

                return trader

            except Exception as e:
                logging.debug(f"[ANALYZER] {address[:12]} error: {e}")
                return None

    # ── Paginacion de closed-positions ────────────────────────────────────────

    async def _fetch_closed_all(self, address: str) -> list[dict]:
        """
        Pagina /closed-positions de 50 en 50 hasta MAX_CLOSED_PAGES.
        Para wallets con muchos trades, esto da hasta 1000 posiciones.
        Termina antes si una pagina devuelve menos de 50 (ultima pagina).
        """
        all_closed = []
        for page in range(MAX_CLOSED_PAGES):
            offset = page * CLOSED_PER_PAGE
            try:
                batch = await self._get(
                    f"{DATA_URL}/closed-positions",
                    {"user": address, "limit": CLOSED_PER_PAGE, "offset": offset},
                )
            except Exception:
                break

            if not batch:
                break

            all_closed.extend(batch)

            # Si la pagina esta incompleta, es la ultima
            if len(batch) < CLOSED_PER_PAGE:
                break

            # Optimizacion temprana: si ya tenemos suficientes datos
            # y el win rate parcial es claramente por debajo del minimo, parar
            if len(all_closed) >= 50:
                partial_wins = sum(
                    1 for p in all_closed
                    if float(p.get("realizedPnl", 0)) > 0
                )
                partial_wr = partial_wins / len(all_closed)
                # Solo descartar si es imposible alcanzar el minimo
                if partial_wr < MIN_WIN_RATE * 0.7:
                    break

        return all_closed

    # ── HTTP helper ───────────────────────────────────────────────────────────

    async def _get(self, url: str, params: dict = None) -> list:
        if self._session is None:
            raise RuntimeError("Session no iniciada")
        async with self._session.get(url, params=params) as r:
            if r.status != 200:
                raise ValueError(f"HTTP {r.status}")
            return await r.json()

    # ── Publicacion ───────────────────────────────────────────────────────────

    async def _publish(self, report: AnalysisReport):
        try:
            from core.event_bus import bus
            await bus.publish("ALERT", {"message": report.to_telegram()})
        except Exception as e:
            logging.error(f"[ANALYZER] Publish error: {e}")

    # ── Getters ───────────────────────────────────────────────────────────────

    def get_elite(self) -> list[EliteTrader]:
        return list(self._elite)

    def get_elite_addresses(self) -> list[str]:
        return [t.address for t in self._elite]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _max_streak(wins: list[bool]) -> int:
    max_s = cur_s = 0
    for w in wins:
        cur_s = cur_s + 1 if w else 0
        max_s = max(max_s, cur_s)
    return max_s


# Instancia global
analyzer = TraderAnalyzer()
