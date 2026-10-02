"""
WC Wallet Scout — encuentra wallets expertas en soccer/fútbol en Polymarket.

Estrategia de descubrimiento:
  1. Busca trades recientes en mercados WC/Copa que wc_data_fetcher ya conoce
  2. Para cada wallet que participó: analiza su historial completo
  3. Filtra: win_rate > MIN_WR y trades_soccer >= MIN_SOCCER_TRADES
  4. Anti-bot: mismos filtros de trader_analyzer (avg_profit_pct > 12%)
  5. Escribe logs/soccer_experts.json (formato compatible con EliteCopyTrader)
  6. Publica WC_EXPERTS_UPDATED con lista de expertos

Output soccer_experts.json (compatible con elite_copy_trader.py LEADERS config):
  [
    {
      "address": "0xabc...",
      "name": "wc_expert_1",
      "win_rate": 0.82,
      "soccer_wr": 0.87,
      "soccer_trades": 23,
      "total_pnl": 145.2,
      "budget_override": 2.0,
      "source": "wc_scout"
    },
    ...
  ]
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

import aiohttp

DATA_URL       = "https://data-api.polymarket.com"
EXPERTS_FILE   = Path("logs/soccer_experts.json")
REFRESH_S      = 7200        # re-escanear cada 2h
TAG            = "[WC_SCOUT]"

# Criterios de selección
MIN_WR              = 0.65   # win rate general mínimo
MIN_SOCCER_TRADES   = 8      # mínimo trades en mercados de soccer
MIN_SOCCER_WR       = 0.70   # win rate específico soccer
MIN_AVG_PROFIT_PCT  = 0.12   # anti-bot: humanos retornan >12% por trade ganador
MAX_AVG_TRADE_USDC  = 5000   # excluir ballenas (mueven mercado)
MIN_AVG_TRADE_USDC  = 1.0    # excluir dust wallets
MAX_EXPERTS         = 20     # máximo expertos a mantener
ANALYZE_CONCURRENCY = 6

# Keywords para identificar trades de soccer en el historial
SOCCER_KEYWORDS = [
    "world cup", "copa america", "fifa", "goal", "score",
    "champions league", "premier league", "la liga", "bundesliga",
    "brazil", "france", "england", "argentina", "germany", "spain",
    "portugal", "netherlands", "mexico", "colombia", "uruguay",
    "match", "soccer", "football", "win", "qualifier", "qualify",
]

# Budget estándar para expertos soccer (conservador hasta validar)
EXPERT_BASE_BUDGET  = 1.50  # USDC por trade
EXPERT_TOP_BUDGET   = 3.00  # si soccer_wr > 0.80


@dataclass
class SoccerExpert:
    address:       str
    name:          str
    win_rate:      float
    soccer_wr:     float
    soccer_trades: int
    total_pnl:     float
    avg_trade_usdc: float = 0.0
    budget_override: float = EXPERT_BASE_BUDGET
    source:        str = "wc_scout"
    discovered_at: float = field(default_factory=time.time)
    last_trade_ts: float = 0.0

    def to_leader_dict(self) -> dict:
        """Formato compatible con EliteCopyTrader LEADERS."""
        return {
            "address":        self.address,
            "name":           self.name,
            "win_rate":       round(self.win_rate, 3),
            "soccer_wr":      round(self.soccer_wr, 3),
            "soccer_trades":  self.soccer_trades,
            "total_pnl":      round(self.total_pnl, 2),
            "budget_override": self.budget_override,
            "source":         self.source,
        }


class WCWalletScout:
    def __init__(self, data_fetcher=None, event_bus=None):
        self._fetcher  = data_fetcher
        self._bus      = event_bus
        self._experts: Dict[str, SoccerExpert] = {}
        self._seen:    Set[str] = set()   # wallets ya analizadas
        EXPERTS_FILE.parent.mkdir(exist_ok=True)
        self._load_experts()

    # ── Public API ─────────────────────────────────────────────────────────────

    def get_experts(self) -> List[SoccerExpert]:
        return sorted(self._experts.values(), key=lambda e: e.soccer_wr, reverse=True)

    def get_top_n(self, n: int = 5) -> List[SoccerExpert]:
        return self.get_experts()[:n]

    # ── Main loop ──────────────────────────────────────────────────────────────

    async def run(self):
        logging.info(f"{TAG} Iniciado | min_wr={MIN_WR} | min_soccer_trades={MIN_SOCCER_TRADES}")
        async with aiohttp.ClientSession() as session:
            self._session = session
            while True:
                try:
                    await self._refresh()
                except Exception as e:
                    logging.warning(f"{TAG} Error refresh: {e}")
                await asyncio.sleep(REFRESH_S)

    async def _refresh(self):
        """Busca wallets en mercados WC conocidos."""
        wc_markets = []
        if self._fetcher:
            wc_markets = self._fetcher.get_markets()

        # 1. Recolectar wallets de mercados WC recientes
        candidate_wallets: Set[str] = set()
        for market in wc_markets[:30]:  # top 30 mercados por volumen
            wallets = await self._wallets_in_market(market.token_id)
            candidate_wallets.update(wallets)

        # Si no hay mercados WC aún, buscar por keyword directamente
        if not candidate_wallets:
            candidate_wallets = await self._discover_via_global_trades()

        new_candidates = candidate_wallets - self._seen
        logging.info(f"{TAG} {len(new_candidates)} nuevas wallets a analizar "
                     f"(ya vistas: {len(self._seen)})")

        # 2. Analizar en paralelo
        sem = asyncio.Semaphore(ANALYZE_CONCURRENCY)
        tasks = [self._analyze(addr, sem) for addr in new_candidates]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        self._seen.update(new_candidates)

        new_experts = [r for r in results if isinstance(r, SoccerExpert)]
        for exp in new_experts:
            self._experts[exp.address] = exp

        # Mantener solo top MAX_EXPERTS por soccer_wr
        if len(self._experts) > MAX_EXPERTS:
            sorted_exp = sorted(self._experts.values(),
                                key=lambda e: e.soccer_wr, reverse=True)
            self._experts = {e.address: e for e in sorted_exp[:MAX_EXPERTS]}

        logging.info(f"{TAG} Expertos soccer: {len(self._experts)} | "
                     f"nuevos esta ronda: {len(new_experts)}")

        if new_experts or not self._experts:
            self._save_experts()
            if self._bus:
                payload = {
                    "ts":      time.time(),
                    "total":   len(self._experts),
                    "new":     len(new_experts),
                    "experts": [e.to_leader_dict() for e in self.get_experts()],
                }
                await self._bus.publish("WC_EXPERTS_UPDATED", payload)

    async def _wallets_in_market(self, token_id: str) -> Set[str]:
        """Devuelve wallets que han operado en un mercado específico."""
        wallets = set()
        try:
            url = f"{DATA_URL}/trades"
            params = {"conditionId": token_id, "limit": 100}
            async with self._session.get(url, params=params,
                                         timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status == 200:
                    data = await r.json()
                    trades = data if isinstance(data, list) else data.get("trades", [])
                    for t in trades:
                        addr = t.get("maker", "") or t.get("taker", "")
                        if addr and addr.startswith("0x") and len(addr) == 42:
                            wallets.add(addr.lower())
        except Exception:
            pass
        return wallets

    async def _discover_via_global_trades(self) -> Set[str]:
        """Fallback: extrae wallets de trades globales recientes con keywords soccer."""
        wallets = set()
        try:
            url = f"{DATA_URL}/trades"
            params = {"limit": 500}
            async with self._session.get(url, params=params,
                                         timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 200:
                    data = await r.json()
                    trades = data if isinstance(data, list) else data.get("trades", [])
                    for t in trades:
                        title = (t.get("title", "") or "").lower()
                        if any(k in title for k in SOCCER_KEYWORDS):
                            addr = t.get("maker", "") or t.get("taker", "")
                            if addr and addr.startswith("0x"):
                                wallets.add(addr.lower())
        except Exception:
            pass
        return wallets

    async def _analyze(self, address: str, sem: asyncio.Semaphore) -> Optional[SoccerExpert]:
        async with sem:
            try:
                return await self._analyze_wallet(address)
            except Exception as e:
                logging.debug(f"{TAG} Error analizando {address[:10]}: {e}")
                return None

    async def _analyze_wallet(self, address: str) -> Optional[SoccerExpert]:
        """Analiza historial completo de una wallet, filtra por criterios soccer."""
        closed = await self._fetch_closed(address)
        if len(closed) < MIN_SOCCER_TRADES:
            return None

        # Calcular win rate general
        wins       = sum(1 for p in closed if float(p.get("realizedPnl", 0)) > 0)
        total      = len(closed)
        win_rate   = wins / total if total else 0.0

        if win_rate < MIN_WR:
            return None

        # Filtro anti-bot: avg_profit_pct
        winning = [p for p in closed if float(p.get("realizedPnl", 0)) > 0]
        if winning:
            avg_profit_pct = sum(
                float(p.get("realizedPnl", 0)) / max(float(p.get("totalBought", 0.01)), 0.01)
                for p in winning
            ) / len(winning)
        else:
            avg_profit_pct = 0.0

        if avg_profit_pct < MIN_AVG_PROFIT_PCT:
            return None

        # Filtro tamaño promedio
        avg_size = sum(float(p.get("totalBought", 0)) for p in closed) / max(total, 1)
        if not (MIN_AVG_TRADE_USDC <= avg_size <= MAX_AVG_TRADE_USDC):
            return None

        # Calcular soccer-specific win rate
        soccer_closed = [p for p in closed if self._is_soccer(p.get("title", "") or p.get("market", ""))]
        if len(soccer_closed) < MIN_SOCCER_TRADES:
            return None

        soccer_wins  = sum(1 for p in soccer_closed if float(p.get("realizedPnl", 0)) > 0)
        soccer_wr    = soccer_wins / len(soccer_closed)

        if soccer_wr < MIN_SOCCER_WR:
            return None

        total_pnl = sum(float(p.get("realizedPnl", 0)) for p in closed)
        budget    = EXPERT_TOP_BUDGET if soccer_wr >= 0.80 else EXPERT_BASE_BUDGET

        # Nombre corto para identificar
        name = f"wc_expert_{address[2:6].lower()}"

        expert = SoccerExpert(
            address        = address,
            name           = name,
            win_rate       = round(win_rate, 3),
            soccer_wr      = round(soccer_wr, 3),
            soccer_trades  = len(soccer_closed),
            total_pnl      = round(total_pnl, 2),
            avg_trade_usdc = round(avg_size, 2),
            budget_override = budget,
        )
        logging.info(f"{TAG} Nuevo experto: {name} WR={win_rate:.0%} sWR={soccer_wr:.0%} "
                     f"trades={total}/{len(soccer_closed)} pnl=${total_pnl:.1f}")
        return expert

    def _is_soccer(self, title: str) -> bool:
        tl = title.lower()
        return any(k in tl for k in SOCCER_KEYWORDS)

    async def _fetch_closed(self, address: str) -> list:
        """Pagina closed-positions para una wallet (hasta 200 posiciones)."""
        all_pos = []
        for offset in range(0, 201, 50):
            try:
                url = f"{DATA_URL}/closed-positions"
                params = {"user": address, "limit": 50, "offset": offset}
                async with self._session.get(url, params=params,
                                             timeout=aiohttp.ClientTimeout(total=8)) as r:
                    if r.status != 200:
                        break
                    data = await r.json()
                    positions = data if isinstance(data, list) else data.get("positions", [])
                    all_pos.extend(positions)
                    if len(positions) < 50:
                        break
            except Exception:
                break
        return all_pos

    # ── Persistencia ──────────────────────────────────────────────────────────

    def _save_experts(self):
        try:
            data = [e.to_leader_dict() for e in self.get_experts()]
            EXPERTS_FILE.write_text(json.dumps(data, indent=2))
            logging.info(f"{TAG} {len(data)} expertos guardados en {EXPERTS_FILE}")
        except Exception as e:
            logging.warning(f"{TAG} Error guardando expertos: {e}")

    def _load_experts(self):
        if not EXPERTS_FILE.exists():
            return
        try:
            data = json.loads(EXPERTS_FILE.read_text())
            for d in data:
                exp = SoccerExpert(
                    address        = d["address"],
                    name           = d["name"],
                    win_rate       = d.get("win_rate", 0.0),
                    soccer_wr      = d.get("soccer_wr", 0.0),
                    soccer_trades  = d.get("soccer_trades", 0),
                    total_pnl      = d.get("total_pnl", 0.0),
                    budget_override = d.get("budget_override", EXPERT_BASE_BUDGET),
                )
                self._experts[exp.address] = exp
            logging.info(f"{TAG} {len(self._experts)} expertos cargados del disco")
        except Exception:
            pass
