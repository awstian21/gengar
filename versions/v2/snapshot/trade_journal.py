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
_CRYPTO_KW  = ("bitcoin","btc","ethereum","eth","solana","sol","xrp","ripple",
               "dogecoin","doge","cardano","ada","matic","polygon","crypto",
               "up or down","updown","5-min","1-min","5 min","1 min")
_SPORTS_KW  = ("win","score","goals","o/u","over/under","btts","both teams",
               "nfl","nba","mlb","la liga","premier","bundesliga","serie a",
               "champions","copa","j league","j1","j2","playoff","season",
               "spread:","spread ","ligue","serie b","eredivisie","scottish",
               "nhl","pga","atp","wta","cricket","ipl","mls","liga mx",
               "serie c","championship","league one","league two","2. bundesliga",
               "ligue 2","ligue2","russian","superliga","ekstraklasa",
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
               "sooners","mountaineers","golden hurricane")
_POLITICS_KW = ("president","election","congress","senate","vote","democrat",
                "republican","trump","biden","harris","minister","parliament")
_ESPORTS_KW = ("counter-strike","cs:go","cs2","league of legends","lol:",
               "dota","valorant","overwatch","rocket league","esports",
               "e-sports","starcraft","hearthstone","fortnite","pubg",
               "rainbow six","r6","apex legends","halo","call of duty","cod",
               "major","esl","blast","pgl","faceit")


def classify_market(title: str) -> str:
    t = title.lower()
    if any(k in t for k in _CRYPTO_KW):
        return "crypto_5m"
    if any(k in t for k in _ESPORTS_KW):
        return "esports"
    if any(k in t for k in _SPORTS_KW):
        return "sports"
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
            logging.info(
                f"[JOURNAL] {entry.leader} | {entry.market_type} | "
                f"{'WIN' if entry.won else 'LOSS'} | "
                f"P&L={entry.pnl:+.2f} | entry={entry.entry_price:.3f}"
            )

    # ── Consultas ─────────────────────────────────────────────────────────────

    def _filtered(self, leader: Optional[str] = None,
                  market_type: Optional[str] = None) -> list[JournalEntry]:
        entries = self._entries
        if leader:
            entries = [e for e in entries if e.leader == leader]
        if market_type:
            entries = [e for e in entries if e.market_type == market_type]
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
              market_type: Optional[str] = None) -> int:
        return len(self._filtered(leader, market_type))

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
        """Formatea stats para Telegram /stats."""
        stats = self.leader_stats()
        if not stats:
            return "Sin trades registrados aún."
        lines = ["📊 STATS DE RENDIMIENTO"]
        lines.append("─" * 30)
        for name, s in sorted(stats.items(), key=lambda x: x[1]["win_rate"], reverse=True):
            wr_pct = int(s["win_rate"] * 100)
            by_type_str = " | ".join(
                f"{t}: {int(w*100)}%"
                for t, w in s["by_type"].items()
            )
            lines.append(
                f"{name}: {wr_pct}% WR  P&L={s['pnl']:+.2f}  "
                f"({s['trades']} trades)"
            )
            if by_type_str:
                lines.append(f"  └ {by_type_str}")
        return "\n".join(lines)
