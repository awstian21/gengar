"""
WC Data Fetcher — descubre y clasifica mercados WC/Copa/NBA en Gamma API.

Responsabilidades:
  - Poll Gamma API cada REFRESH_S buscando keywords: "world cup", "copa america",
    "fifa", "nba finals", equipo y selecciones específicas
  - Clasifica cada mercado: tipo (match_winner, top_scorer, tournament_winner,
    total_goals, btts, handicap), torneo, y equipos involucrados
  - Publica WC_MARKETS_UPDATED cuando encuentra mercados nuevos o actualizados
  - Persiste caché local en logs/wc_markets.json (survives restarts)

Output evento WC_MARKETS_UPDATED:
  {
    "ts": 1234567890,
    "total": 42,
    "new": 3,
    "markets": [WCMarket, ...]
  }
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import aiohttp

GAMMA_URL   = "https://gamma-api.polymarket.com"
REFRESH_S   = 900        # re-escanear cada 15 min
CACHE_FILE  = Path("logs/wc_markets.json")
TAG         = "[WC_FETCHER]"

# Keywords para detectar mercados relevantes
WC_KEYWORDS = [
    "world cup", "copa america", "fifa", "euro 2026",
    "nba finals", "nba championship",
    # Selecciones WC 2026
    "brazil", "france", "england", "argentina", "germany", "spain",
    "portugal", "netherlands", "usa", "mexico", "japan", "morocco",
    "colombia", "uruguay", "australia", "south korea", "nigeria",
    "senegal", "croatia", "poland", "canada",
    # NBA teams
    "celtics", "warriors", "lakers", "nuggets", "bucks", "heat",
    "knicks", "thunder", "timberwolves", "pacers",
]

MARKET_TYPES = {
    "match_winner":      ["win", "winner", "beat", "qualify"],
    "tournament_winner": ["champion", "championship", "lift the trophy", "win the world cup",
                          "win world cup", "win copa", "nba champion"],
    "top_scorer":        ["top scorer", "golden boot", "most goals", "leading scorer"],
    "total_goals":       ["over", "under", "o/u", "goals", "score"],
    "btts":              ["both teams", "btts", "both score"],
    "group_stage":       ["group stage", "advance", "qualify", "round of 16"],
    "handicap":          ["handicap", "asian", "-1", "+1"],
}

TOURNAMENT_TAGS = {
    "wc2026":       ["world cup", "fifa world cup", "2026"],
    "copa_america": ["copa america", "conmebol"],
    "euro2026":     ["euro 2026", "euros 2026", "european championship 2026"],
    "nba":          ["nba finals", "nba champion", "nba playoffs"],
}


@dataclass
class WCMarket:
    token_id:    str
    slug:        str
    title:       str
    yes_price:   float
    volume_usdc: float
    end_date:    str
    market_type: str   = "unknown"
    tournament:  str   = "unknown"
    team_a:      str   = ""
    team_b:      str   = ""
    fetched_at:  float = field(default_factory=time.time)

    @property
    def is_live(self) -> bool:
        return self.end_date > time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class WCDataFetcher:
    def __init__(self, event_bus=None):
        self._bus        = event_bus
        self._markets:   Dict[str, WCMarket] = {}
        self._last_ids:  set = set()
        self._session:   Optional[aiohttp.ClientSession] = None
        CACHE_FILE.parent.mkdir(exist_ok=True)
        self._load_cache()

    # ── Public API ─────────────────────────────────────────────────────────────

    def get_markets(self) -> List[WCMarket]:
        return list(self._markets.values())

    def get_by_tournament(self, tournament: str) -> List[WCMarket]:
        return [m for m in self._markets.values() if m.tournament == tournament]

    def get_by_type(self, market_type: str) -> List[WCMarket]:
        return [m for m in self._markets.values() if m.market_type == market_type]

    # ── Main loop ──────────────────────────────────────────────────────────────

    async def run(self):
        logging.info(f"{TAG} Iniciado | refresh={REFRESH_S}s | keywords={len(WC_KEYWORDS)}")
        async with aiohttp.ClientSession() as session:
            self._session = session
            while True:
                try:
                    await self._refresh()
                except Exception as e:
                    logging.warning(f"{TAG} Error refresh: {e}")
                await asyncio.sleep(REFRESH_S)

    async def _refresh(self):
        found = {}
        for keyword in WC_KEYWORDS:
            markets = await self._search(keyword)
            for m in markets:
                if m.token_id not in found:
                    found[m.token_id] = m

        new_ids    = set(found.keys()) - self._last_ids
        self._markets.update(found)
        self._last_ids = set(found.keys())

        active = [m for m in found.values() if m.is_live]
        logging.info(f"{TAG} {len(active)} mercados activos | {len(new_ids)} nuevos | "
                     f"WC={len(self.get_by_tournament('wc2026'))} "
                     f"Copa={len(self.get_by_tournament('copa_america'))} "
                     f"NBA={len(self.get_by_tournament('nba'))}")

        if self._bus and (new_ids or not self._last_ids):
            payload = {
                "ts":      time.time(),
                "total":   len(active),
                "new":     len(new_ids),
                "markets": [asdict(m) for m in active],
            }
            await self._bus.publish("WC_MARKETS_UPDATED", payload)

        self._save_cache()

    async def _search(self, keyword: str) -> List[WCMarket]:
        """Busca mercados por keyword en Gamma API."""
        url = f"{GAMMA_URL}/markets"
        params = {
            "keyword": keyword,
            "active":  "true",
            "limit":   50,
        }
        try:
            async with self._session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200:
                    return []
                data = await r.json()
                markets = data if isinstance(data, list) else data.get("markets", [])
                return [self._parse(m) for m in markets if self._is_relevant(m)]
        except Exception:
            return []

    def _is_relevant(self, m: dict) -> bool:
        title = (m.get("question", "") or m.get("title", "")).lower()
        return any(kw in title for kw in WC_KEYWORDS)

    def _parse(self, m: dict) -> WCMarket:
        title = m.get("question", "") or m.get("title", "") or ""
        tokens = m.get("tokens", []) or m.get("outcomes", []) or [{}]
        yes_price = float(tokens[0].get("price", 0.5) if tokens else 0.5)

        market = WCMarket(
            token_id    = m.get("conditionId", "") or m.get("id", ""),
            slug        = m.get("slug", ""),
            title       = title,
            yes_price   = yes_price,
            volume_usdc = float(m.get("volume", 0) or 0),
            end_date    = m.get("endDate", "") or m.get("end_date_iso", ""),
        )
        market.market_type = self._classify_type(title)
        market.tournament  = self._classify_tournament(title)
        market.team_a, market.team_b = self._extract_teams(title)
        return market

    def _classify_type(self, title: str) -> str:
        tl = title.lower()
        for mtype, keywords in MARKET_TYPES.items():
            if any(k in tl for k in keywords):
                return mtype
        return "match_winner"  # default para resultados de partidos

    def _classify_tournament(self, title: str) -> str:
        tl = title.lower()
        for tournament, keywords in TOURNAMENT_TAGS.items():
            if any(k in tl for k in keywords):
                return tournament
        return "other"

    def _extract_teams(self, title: str) -> tuple[str, str]:
        """Extrae equipos del título 'X vs Y' o 'X to beat Y'."""
        tl = title.lower()
        for sep in [" vs ", " v ", " to beat ", " defeat "]:
            if sep in tl:
                parts = tl.split(sep, 1)
                return parts[0].strip()[:20], parts[1].strip()[:20]
        return "", ""

    # ── Persistencia ──────────────────────────────────────────────────────────

    def _save_cache(self):
        try:
            data = {k: asdict(v) for k, v in self._markets.items()}
            CACHE_FILE.write_text(json.dumps(data, indent=2))
        except Exception:
            pass

    def _load_cache(self):
        if not CACHE_FILE.exists():
            return
        try:
            data = json.loads(CACHE_FILE.read_text())
            for k, v in data.items():
                self._markets[k] = WCMarket(**v)
            self._last_ids = set(self._markets.keys())
            logging.info(f"{TAG} Cache cargado: {len(self._markets)} mercados")
        except Exception:
            pass
