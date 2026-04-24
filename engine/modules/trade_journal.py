"""
TradeJournal — persiste y analiza cada trade cerrado.
Aprende en tiempo real: win rate por líder × tipo de mercado.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

LOG_DIR = Path(__file__).parent.parent.parent / "logs"
JOURNAL_FILE = LOG_DIR / "journal.jsonl"

# ── Dedup global compartido entre todas las instancias del mismo proceso ───────
# Safe para uso sin lock en la comprobación inicial porque solo se añaden
# elementos, nunca se eliminan. El lock de instancia garantiza atomicidad
# en el double-check + insert.
_GLOBAL_RECORDED: set[str] = set()

# ── Clasificación de mercado ──────────────────────────────────────────────────
import re as _re

# Crypto keywords que requieren word-boundary (evita "eth" en "Ethan", "sol" en "csolc", etc.)
_CRYPTO_KW_EXACT = ("bitcoin","ethereum","solana","xrp","ripple","dogecoin",
                    "cardano","polygon","crypto","up or down","updown","5-min",
                    "1-min","5 min","1 min")
# Abreviaciones cortas: solo como token completo (rodeado de no-letras)
_CRYPTO_KW_TOKEN = ("btc","eth","sol","doge","ada","matic")
_CRYPTO_KW  = _CRYPTO_KW_EXACT  # legacy alias — no usar directamente
_SPORTS_KW  = ("win","score","goals","o/u","over/under","btts","both teams",
               "nfl","nba","mlb","la liga","premier","bundesliga","serie a",
               "champions","copa","j league","j1","j2","playoff","season",
               "spread:","spread ","ligue","serie b","eredivisie","scottish",
               "nhl","pga","atp","wta","cricket","ipl","mls","liga mx",
               "serie c","championship","league one","league two","2. bundesliga",
               "ligue 2","ligue2","russian","superliga","ekstraklasa",
               # Tennis tournaments by name
               "wuning","roland garros","wimbledon","us open","australian open",
               # Tennis — Total Sets / Total Games markets
               "total sets","total games",
               # Football — bare head-to-head (FC/SC clubs, draw markets)
               " fc "," sc ","in a draw",
               # MLB — team names without "mlb" in title (27 equipos, excluye ambiguos)
               "orioles","phillies","mariners","blue jays","brewers","padres",
               "guardians","pirates","white sox","rockies","royals","diamondbacks",
               "marlins","astros","dodgers","rays","athletics","yankees","cubs",
               "cardinals","reds","twins","angels","mets","red sox","braves","tigers",
               # NCAA — college sports con señal elite confirmada
               "sooners","mountaineers","golden hurricane",
               # MMA / combat sports
               "ufc","fight night","bellator","mma","boxing","wrestling",
               # Tennis events (Grand Slams + ATP/WTA named events)
               "wimbledon","french open","australian open","us open",
               "monte carlo","miami open","madrid open","indian wells","roland garros",
               "rolex","credit one","charleston","sao leopoldo","grand prix hassan",
               "grand slam",
               # Cycling
               "tour de","paris-roubaix","liege","giro d","vuelta","tirreno",
               "strade bianche","amstel","la fleche","tour of flanders",
               # In-game / live markets
               "halftime","half-time","half time","leading at",
               # Top-N finisher markets (cycling, golf, etc.)
               "in the top","finish in the top")
_POLITICS_KW = ("president","election","congress","senate","vote","democrat",
                "republican","trump","biden","harris","vance","minister","parliament",
                "party","seats","coalition","referendum","gubernatorial",
                # Geopolitics
                "iran","israel","ukraine","russia","nato","nuclear",
                "military","ceasefire","negotiations","invasion","war",
                "sanctions","diplomat","diplomatic","diplomacy","prime minister","chancellor",
                # Macro economy
                "federal reserve","fed rate","interest rate","rate cut","rate hike",
                "inflation","cpi","ppi","fomc","ecb","bce","boe",
                "bank of england","gdp","unemployment","jobs report","nfp")
_ESPORTS_KW = ("counter-strike","cs:go","cs2","league of legends","lol:",
               "dota","valorant","overwatch","rocket league","esports",
               "e-sports","starcraft","hearthstone","fortnite","pubg",
               "rainbow six","r6","apex legends","halo","call of duty","cod",
               "major","esl","blast","pgl","faceit")

# NBA team names (city-less — not in _SPORTS_KW to avoid false positives)
_NBA_TEAMS  = ("cavaliers","celtics","knicks","bucks","heat","magic","pistons",
               "hawks","wizards","nets","76ers","sixers","bulls","pacers","hornets",
               "nuggets","thunder","warriors","timberwolves","jazz","suns","clippers",
               "lakers","blazers","kings","pelicans","spurs","mavericks","rockets",
               "grizzlies")
# NHL team names (not caught by "nhl" keyword when title uses only mascot)
_NHL_TEAMS  = ("bruins","sabres","red wings","canadiens","senators","maple leafs",
               "panthers","lightning","capitals","rangers","islanders","devils",
               "flyers","penguins","hurricanes","blue jackets","predators","blues",
               "stars","avalanche","jets","wild","blackhawks","ducks","sharks",
               "flames","oilers","canucks","kraken","coyotes","golden knights")
# Club-suffix regex: CF, FC (standalone), SC (standalone), AC, UD, AFC, RFC, FK, SK, BK, IF, JK
# Uses negative lookahead to avoid matching "fc barcelona" mid-title (already caught by " fc ")
_CLUB_SFX_RE = _re.compile(
    # Matches club suffixes at word boundaries.
    # Removed 'if' (too common in English conditional titles → false positives).
    # 'ac' guarded: only when preceded by space+letters (e.g. "AS Roma" already caught).
    r'\b(cf|fc(?!\s+[a-z])|sc(?!\s+[a-z])|ud\b|afc\b|rfc\b|fk\b|sk\b|bk\b|jk\b)\b'
)


def classify_market(title: str) -> str:
    """
    Classifies a Polymarket title into one of:
      crypto_5m | weather | esports | sports | politics | other

    Order is intentional (crypto and esports checked before sports to
    prevent 'win'/'major' keywords from false-matching).

    v3 changes vs v2 (2026-04-24):
      - Added "weather" category for JoeTheMeteorologist shadow-copy
        (temperature-in-city, celsius/fahrenheit markets)
    """
    t = title.lower()

    # 1. Crypto (hard negative EV — always exclude)
    # Crypto: exact phrases OR short tickers as whole words (not substrings of names)
    import re as _re
    if any(k in t for k in _CRYPTO_KW_EXACT):
        return "crypto_5m"
    if any(_re.search(r'\b' + _re.escape(k) + r'\b', t) for k in _CRYPTO_KW_TOKEN):
        return "crypto_5m"

    # 1a. Weather — checked before politics/sports. Markets like
    #     "Will the highest temperature in London be 17°C on April 24?"
    #     "Will 2026 be the hottest year on record?"
    # JoeTheMeteorologist is a specialist ($8.4K portfolio, +643% weather ROI real).
    _WEATHER_KW = (
        # Temperature specific
        "temperature in ", "temperature be ", "highest temperature",
        "lowest temperature", "warmer than", "colder than",
        "celsius", "fahrenheit", "°c", "°f",
        "daily high", "daily low", "dew point",
        "above freezing", "below freezing",
        # Climate / records
        "hottest year", "coldest year", "hottest month",
        "coldest month", "hottest day", "coldest day",
        "record high", "record low", "heat wave",
        "cold snap", "climate record",
        # Precipitation
        "will it rain ", "will it snow ", "rainfall",
        "snowfall", "precipitation", "inches of rain",
        "inches of snow", "millimeters of rain",
        # Storms / extreme
        "hurricane",  "tropical storm", "tornado",
        "blizzard", "named storm",
    )
    if any(k in t for k in _WEATHER_KW):
        return "weather"

    # 1b. Politics override: geopolitical/diplomatic titles trump sports patterns.
    # Check strong political signals before the sports blob so that titles like
    # "US × Iran diplomatic meeting" aren't mis-tagged as sports via vs./club regexes.
    _STRONG_POLITICS = ("diplomat","iran","israel","ukraine","russia","nato",
                        "trump","biden","harris","vance","president","election",
                        "congress","senate","ceasefire","nuclear","military",
                        "federal reserve","fed rate","interest rate","fomc")
    if any(k in t for k in _STRONG_POLITICS):
        return "politics"

    # 2. Esports (checked before sports: 'major'/'esl' overlap)
    if any(k in t for k in _ESPORTS_KW):
        return "esports"

    # 3. Sports — keyword list
    if any(k in t for k in _SPORTS_KW):
        return "sports"

    # 3b. Pattern: bare "X vs. Y" matchup (not crypto/esports, not weather)
    if (_re.search(r'\bvs\.?\s+\w', t)
            and "temperature" not in t
            and "will the" not in t):
        return "sports"

    # 3c. NBA team names (city-less bare matchup e.g. "Suns vs. Bulls")
    if any(k in t for k in _NBA_TEAMS):
        return "sports"

    # 3d. NHL team names (e.g. "Bruins vs. Flyers")
    if any(k in t for k in _NHL_TEAMS):
        return "sports"

    # 3e. Football club abbreviations: "CF America", "FK Spartak", "UD Almeria"
    if _CLUB_SFX_RE.search(t):
        return "sports"

    # 4. Politics (remaining keywords not in strong-politics override)
    if any(k in t for k in _POLITICS_KW):
        return "politics"

    return "other"


# ── Dataclass ─────────────────────────────────────────────────────────────────
@dataclass
class JournalEntry:
    ts: float
    leader: str          # "swisstony" | "HAUNTER" | "ARB" | etc.
    market_type: str     # "sports" | "crypto_5m" | "politics" | "other"
    token_id: str
    title: str
    entry_price: float
    exit_price: float
    size_usdc: float
    pnl: float
    won: bool
    p_win_estimated: float = 0.0  # p_win at entry (for IC tracking) # QUANT_UPGRADE v2
    strategy: str = ""           # GENGAR | GENGAR_ELITE | AUTO_BTC | WEEKLY_CRYPTO | LAT_ARB | WHALE | ARB | HAUNTER | PATTERN


# ── TradeJournal ──────────────────────────────────────────────────────────────
class TradeJournal:
    """Thread-safe (asyncio) journal que aprende de cada trade cerrado."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._entries: list[JournalEntry] = []
        self._recorded_ids: set[str] = set()   # dedup: each token_id recorded once
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._load_existing()

    # ── Persistencia ─────────────────────────────────────────────────────────

    def _load_existing(self) -> None:
        if not JOURNAL_FILE.exists():
            return
        try:
            seen_ids: set[str] = set()
            with open(JOURNAL_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                        tid = d.get("token_id", d.get("title", ""))
                        if tid in seen_ids:
                            continue   # skip duplicate
                        seen_ids.add(tid)
                        self._recorded_ids.add(tid)
                        _GLOBAL_RECORDED.add(tid)   # poblar set global
                        self._entries.append(JournalEntry(**d))
                    except Exception:
                        pass
            logging.info(f"[JOURNAL] Cargados {len(self._entries)} trades historicos (unicos)")
        except Exception as e:
            logging.warning(f"[JOURNAL] No se pudo cargar histórico: {e}")

    async def record(self, entry: JournalEntry) -> None:
        tid = entry.token_id or entry.title
        # Fast path: check global set sin lock (safe — solo se añaden elementos)
        if tid in _GLOBAL_RECORDED:
            return
        async with self._lock:
            # Double-check tras adquirir el lock (otra instancia pudo insertar)
            if tid in _GLOBAL_RECORDED:
                return
            _GLOBAL_RECORDED.add(tid)
            self._recorded_ids.add(tid)
            self._entries.append(entry)
            try:
                with open(JOURNAL_FILE, "a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(entry)) + "\n")
            except Exception as e:
                logging.warning(f"[JOURNAL] Error guardando entrada: {e}")
            strat_tag = f" | strat={entry.strategy}" if entry.strategy else ""
            logging.info(
                f"[JOURNAL] {entry.leader} | {entry.market_type}{strat_tag} | "
                f"{'WIN' if entry.won else 'LOSS'} | "
                f"P&L={entry.pnl:+.2f} | entry={entry.entry_price:.3f}"
            )

    # ── Consultas ─────────────────────────────────────────────────────────────

    def _filtered(self, leader: Optional[str] = None,
                  market_type: Optional[str] = None,
                  strategy: Optional[str] = None) -> list[JournalEntry]:
        entries = self._entries
        if leader:
            entries = [e for e in entries if e.leader == leader]
        if market_type:
            entries = [e for e in entries if e.market_type == market_type]
        if strategy:
            entries = [e for e in entries if e.strategy == strategy]
        return entries

    def win_rate(self, leader: Optional[str] = None,
                 market_type: Optional[str] = None,
                 last_n: int = 20) -> float:
        """Retorna win rate (0–1). Si hay < 5 datos, retorna 0.5 (neutral)."""
        entries = self._filtered(leader, market_type)
        if len(entries) < 5:
            return 0.5
        recent = entries[-last_n:]
        return sum(1 for e in recent if e.won) / len(recent)

    def count(self, leader: Optional[str] = None,
              market_type: Optional[str] = None,
              won: Optional[bool] = None) -> int:
        entries = self._filtered(leader, market_type)
        if won is not None:
            entries = [e for e in entries if e.won == won]
        return len(entries)

    def leader_stats(self) -> dict:
        """Estadísticas completas por líder para /stats de Telegram."""
        leaders: dict[str, dict] = {}
        for e in self._entries:
            s = leaders.setdefault(e.leader, {
                "wins": 0, "losses": 0, "pnl": 0.0,
                "by_type": {}
            })
            s["wins" if e.won else "losses"] += 1
            s["pnl"] += e.pnl
            t = s["by_type"].setdefault(e.market_type, {"wins": 0, "losses": 0})
            t["wins" if e.won else "losses"] += 1

        result = {}
        for name, s in leaders.items():
            total = s["wins"] + s["losses"]
            wr = s["wins"] / total if total else 0.5
            by_type = {
                mtype: (d["wins"] / (d["wins"] + d["losses"]))
                for mtype, d in s["by_type"].items()
                if (d["wins"] + d["losses"]) > 0
            }
            result[name] = {
                "win_rate": wr, "pnl": s["pnl"],
                "trades": total, "by_type": by_type
            }
        return result

    def strategy_stats(self) -> dict:
        """Estadísticas por strategy tag (GENGAR, GENGAR_ELITE, AUTO_BTC, etc.)."""
        strategies: dict[str, dict] = {}
        for e in self._entries:
            tag = e.strategy or "unknown"
            s = strategies.setdefault(tag, {
                "wins": 0, "losses": 0, "pnl": 0.0, "sizes": []
            })
            s["wins" if e.won else "losses"] += 1
            s["pnl"] += e.pnl
            s["sizes"].append(e.size_usdc)

        result = {}
        for tag, s in strategies.items():
            total = s["wins"] + s["losses"]
            wr = s["wins"] / total if total else 0.5
            avg_size = sum(s["sizes"]) / len(s["sizes"]) if s["sizes"] else 0
            result[tag] = {
                "win_rate": wr, "pnl": round(s["pnl"], 2),
                "trades": total, "avg_size": round(avg_size, 2),
                "wins": s["wins"], "losses": s["losses"]
            }
        return result

    def beta_params(self, leader: str, market_type: str) -> tuple:
        """
        Returns (wins, losses) for Bayesian Beta posterior.
        # QUANT_UPGRADE v1
        """
        entries = self._filtered(leader, market_type)
        wins   = sum(1 for e in entries if e.won)
        losses = len(entries) - wins
        return wins, losses

    def calculate_ic(self, leader: Optional[str] = None,
                     market_type: Optional[str] = None,
                     window: int = 30) -> float:
        """
        Information Coefficient: Pearson correlation between p_win_estimated
        and actual outcome (1.0=win, 0.0=loss).
        Returns float('nan') if < 5 data points with p_win_estimated > 0.
        # QUANT_UPGRADE v2
        """
        entries = self._filtered(leader, market_type)
        recent  = [e for e in entries if e.p_win_estimated > 0][-window:]
        if len(recent) < 5:
            return float("nan")
        preds   = [e.p_win_estimated for e in recent]
        actuals = [1.0 if e.won else 0.0 for e in recent]
        n       = len(preds)
        mean_p  = sum(preds) / n
        mean_a  = sum(actuals) / n
        cov     = sum((p - mean_p) * (a - mean_a) for p, a in zip(preds, actuals)) / n
        std_p   = (sum((p - mean_p) ** 2 for p in preds) / n) ** 0.5
        std_a   = (sum((a - mean_a) ** 2 for a in actuals) / n) ** 0.5
        if std_p < 1e-9 or std_a < 1e-9:
            return 0.0
        return cov / (std_p * std_a)

    def budget_multiplier(self, leader: str, last_n: int = 15) -> float:
        """
        Multiplicador de presupuesto basado en win rate rolling.
        WR > 80% → 2.0x | WR > 65% → 1.5x | WR > 50% → 1.0x
        WR > 35% → 0.70x | WR <= 35% → 0.30x
        Sin datos suficientes → 1.0x (neutral)
        """
        wr = self.win_rate(leader=leader, last_n=last_n)
        if self.count(leader=leader) < 5:
            return 1.0
        if wr > 0.80:
            return 2.0
        if wr > 0.65:
            return 1.5
        if wr > 0.50:
            return 1.0
        if wr > 0.35:
            return 0.70
        return 0.30

    def format_stats(self) -> str:
        """Formatea stats para Telegram /stats — dos secciones: estrategias propias + copy trading."""
        leader_s = self.leader_stats()
        strat_s  = self.strategy_stats()

        if not leader_s and not strat_s:
            return "Sin trades registrados aun."

        lines: list[str] = []

        # ── Sección 1: Estrategias propias ─────────────────────────────────────
        lines.append("ESTRATEGIAS PROPIAS")
        lines.append("─" * 32)

        # Orden preferido de visualización
        _STRAT_ORDER = [
            "WEEKLY_CRYPTO", "DAILY_BTC", "AUTO_BTC", "AUTO_ETH",
            "AUTO_SOL", "AUTO_XRP", "LAT_ARB", "WHALE", "ARB_SCAN",
            "HAUNTER", "GENGAR", "GENGAR_ELITE",
        ]
        _OWN_STRATS = set(_STRAT_ORDER)
        shown: set[str] = set()

        def _strat_line(strat: str, s: dict) -> str:
            wr_pct = int(s["win_rate"] * 100)
            w, l   = s["wins"], s["losses"]
            pnl    = s["pnl"]
            sign   = "+" if pnl >= 0 else ""
            size_s = f"  avg=${s['avg_size']:.2f}" if s.get("avg_size") else ""
            return (
                f"{strat:<14} {wr_pct:>3}% WR  "
                f"P&L={sign}${abs(pnl):.2f}  "
                f"({w}W/{l}L){size_s}"
            )

        any_own = False
        for strat in _STRAT_ORDER:
            if strat in strat_s:
                lines.append(_strat_line(strat, strat_s[strat]))
                shown.add(strat)
                any_own = True

        # Estrategias desconocidas o no en la lista predefinida
        for strat, s in sorted(strat_s.items()):
            if strat not in shown and strat not in ("unknown",):
                lines.append(_strat_line(strat, s))
                any_own = True

        if not any_own:
            lines.append("  Sin trades de estrategias propias aun.")

        # ── Sección 2: Copy trading por líder ──────────────────────────────────
        if leader_s:
            # Solo mostrar líderes que no sean estrategias propias
            copy_leaders = {
                k: v for k, v in leader_s.items()
                if k.upper() not in _OWN_STRATS
            }
            if copy_leaders:
                lines.append("")
                lines.append("COPY TRADING — LIDERES")
                lines.append("─" * 32)
                for name, s in sorted(
                    copy_leaders.items(),
                    key=lambda x: x[1]["win_rate"],
                    reverse=True,
                ):
                    wr_pct = int(s["win_rate"] * 100)
                    by_type_str = "  ".join(
                        f"{t}:{int(w*100)}%"
                        for t, w in s["by_type"].items()
                    )
                    lines.append(
                        f"{name:<14} {wr_pct:>3}% WR  "
                        f"P&L={s['pnl']:+.2f}  ({s['trades']} trades)"
                    )
                    if by_type_str:
                        lines.append(f"  ↳ {by_type_str}")

        return "\n".join(lines)
