"""
WC Brain — coordinador central del subagente de inteligencia deportiva.

Responsabilidades:
  - Arrancar y orquestar los 4 sub-servicios (fetcher, scout, tracker, signal_gen)
  - Mantener ratings de selecciones basados en:
      a) Seed ratings empíricos (historia WC + Elo FIFA)
      b) Actualizaciones desde odds_tracker (WC_PRICE_SIGNAL)
      c) Expertos wallets (WC_EXPERTS_UPDATED)
  - Exponer get_ml_features(token_id) → dict para ML sports model
  - Publicar WC_BRAIN_UPDATED cada vez que el estado cambia significativamente
  - Comando /wc_status en Telegram via TG_STATE["wc_brain"] = self

Fuentes de truth (research agent actualizado April 2026):
  WC 2026: 48 equipos, 12 grupos de 4, inicia 11 Jun 2026, Final ~19 Jul 2026
  - Draw diciembre 2025: España Group H (fácil), Francia Group I, Inglaterra Group L
  - $636M+ traded en el mercado outright de Polymarket (mayor en historia de sports)
  - España ~18% Polymarket (co-líder con Francia), cotización sportsbook +450
  - Argentina campeón 2022 + Copa América 2024 (2 títulos en 2 años con Messi 38yo)
  Copa América 2024: Argentina venció a Colombia 1-0 AET (16 títulos, récord histórico)
  NBA 2026: OKC Thunder +125 favorito | Celtics +550 | Spurs +550 | Pistons #1 East +2000
  - Playoffs inician April 18, 2026. Houston Rockets -750 vs Lakers (notable anomalía)

Hallazgos clave del research:
  - El favorito pre-torneo ganó el WC solo 1 vez desde 2010 (España 2010). Hit rate ~12.5%
  - Zona de valor: 8-25% probabilidad implícita (equipos subvalorados con buen sorteo)
  - USA sobrepriced por dinero patriótico — es más caro de lo que debería en Polymarket US
  - Top-3 favoritos pre-torneo ganan ~50-55% de los mundiales históricamente
  - Formato 48 equipos: más partidos = más riesgo lesiones para selecciones que llegan lejos
  - Re-entrada post-tropiezo en día 1 de grupos: favorito cae → precio sube → value buy
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

TAG         = "[WC_BRAIN]"
STATE_FILE  = Path("logs/wc_brain_state.json")

# ── Seed ratings (escala 0-100) ─────────────────────────────────────────────
# Fuente: Research agent April 2026 | Sportsbook odds + Polymarket + FIFA Elo + sorteo WC2026
#
# Probabilidades implícitas sportsbook actuales (para calcular edge):
#   España  +450 → 18.2% | Francia +550 → 15.4% | Inglaterra +650 → 13.3%
#   Argentina +850 → 10.5% | Brasil +850 → 10.5%
#
# SORTEO WC 2026 (diciembre 2025):
#   España    → Group H: Uruguay, Arabia Saudita, Cabo Verde (FAVORABLE)
#   Francia   → Group I: Senegal, Iraq, Noruega
#   Inglaterra → Group L: Croacia, Ghana, Panamá
#   Argentina → Group J: Algeria, Austria, Jordania
#
# Zona de valor: 8-25% probabilidad implícita (research: mejor relación EV/riesgo)
# Sub-3%: evitar (USA, México host-pumped por dinero patriótico, illiquid)
WC_SEED_RATINGS: Dict[str, Dict[str, Any]] = {
    # ── Tier 1: Top favoritos (precio comprimido, upside limitado) ─────────────
    # PRECIOS REALES POLYMARKET (April 2026, market vol $636M+)
    # España: mejor sorteo del torneo (Group H facilísimo), Elo top, Euro 2024 campeón
    "spain":       {"elo": 91, "wc_titles": 1, "last_wc": "r16_2022",       "region": "UEFA",
                    "implied_mkt": 0.173, "group": "H", "group_path": "easy",
                    "polymarket_price": 0.173,
                    "note": "FAVORITO. Mejor sorteo (GrH: Uruguay/Arabia/Cabo Verde). "
                            "Euro 2024 campeón. 31 partidos invicto. Racha histórica."},
    # Francia: squad profundo, Mbappé ganó 2-1 vs Brasil el 26 mar 2026
    "france":      {"elo": 89, "wc_titles": 2, "last_wc": "finalist_2022",  "region": "UEFA",
                    "implied_mkt": 0.166, "group": "I", "group_path": "moderate",
                    "polymarket_price": 0.166,
                    "note": "Finalista 2022. Mbappé en forma (2-1 vs Brasil mar2026). Group I."},
    # Inglaterra: consistente pero historia de tropiezos en torneos
    "england":     {"elo": 85, "wc_titles": 1, "last_wc": "qf_2022",        "region": "UEFA",
                    "implied_mkt": 0.111, "group": "L", "group_path": "easy",
                    "polymarket_price": 0.111,
                    "note": "Group L fácil (Croacia/Ghana/Panamá). Euro 2024 finalista."},
    # Argentina: campeón 2022, pero squad envejecido (Messi 38 en WC2026)
    "argentina":   {"elo": 87, "wc_titles": 3, "last_wc": "champion_2022",  "region": "CONMEBOL",
                    "implied_mkt": 0.089, "group": "J", "group_path": "easy",
                    "polymarket_price": 0.089,
                    "note": "Campeón 2022 + Copa 2024. Messi 38yo = fatigue/injury risk."},
    # Brasil: sobrevaluado históricamente. 5 títulos pero QF 2018, QF 2022.
    "brazil":      {"elo": 84, "wc_titles": 5, "last_wc": "qf_2022",        "region": "CONMEBOL",
                    "implied_mkt": 0.086, "group": "?", "group_path": "moderate",
                    "polymarket_price": 0.086,
                    "note": "Históricamente overrated. QF 2018+2022. Perdió vs Francia mar2026."},

    # ── Tier 2: Contendientes reales en zona de valor 8-15% ──────────────────
    # Alemania: cuartos en grupos 2022 pero squad rejuvenecido, Euros 2024 anfitrión
    "germany":     {"elo": 83, "wc_titles": 4, "last_wc": "group_2022",     "region": "UEFA",
                    "implied_mkt": 0.052, "group": "?", "group_path": "moderate",
                    "polymarket_price": 0.052,
                    "note": "Eliminado en grupos 2022. Rejuvenecido. Polymarket 5.2%."},
    # Portugal — ANÁLISIS DETALLADO (research agent April 2026):
    # Polymarket: $0.070 (7.0%) ← POSIBLE SUBVALUACIÓN
    # BetMGM: +1100 (~8.3%) | Abrió +1400 → ajustó a +1100 tras ganar Nations League jun 2025
    # Opta Supercomputer (10k sims): 6.92% | NerdyTips AI (100k sims): 8.2%
    # Unanimo/cuantitativo: 8.9% | Perplexity AI: 19% (outlier optimista)
    # BetMGM 2do por dinero total apostado → señal de smart money en libros tradicionales
    # Diogo Costa: specialist en penaltis (subestimado en modelos de prob. pura)
    # Grupo K: 64% prob de ganar el grupo, 98% de clasificar (grupos fáciles)
    # Ronaldo: incertidumbre (41 años) → deprime precio artificialmente
    # VEREDICTO: subvaluado ~1.3pp vs sportsbooks | modelo serio: 8-9% vs 7% Polymarket
    "portugal":    {"elo": 84, "wc_titles": 0, "last_wc": "qf_2022",        "region": "UEFA",
                    "implied_mkt": 0.070, "group": "K", "group_path": "easy",
                    "polymarket_price": 0.070,
                    "sportsbook_impl": 0.083,  # BetMGM +1100 → ~8.3% TRUE implied
                    "opta_model": 0.0692,       # Opta supercomputer
                    "ai_model_avg": 0.082,      # NerdyTips 8.2% + Unanimo 8.9% avg
                    "edge_vs_market": 0.013,    # ~1.3pp subvaluación vs libros
                    "note": "Nations League 2025 campeón. Grupo K fácil (64% ganar grupo). "
                            "Bernardo+Fernandes en prime. Diogo Costa penalti specialist. "
                            "Ronaldo factor (41yo) deprime precio. BetMGM 2do por dinero. "
                            "ZONA DE VALOR: modelos IA dicen 8-9%, Polymarket paga 7%."},
    # Países Bajos: QF 2022, squad en peak (Gakpo, Reijnders)
    "netherlands": {"elo": 80, "wc_titles": 0, "last_wc": "qf_2022",        "region": "UEFA",
                    "implied_mkt": 0.033, "group": "?", "group_path": "moderate",
                    "polymarket_price": 0.033,
                    "note": "QF 2022. Gakpo, De Jong en prime. 3.3% Polymarket."},

    # ── Tier 3: Outsiders peligrosos (precios Polymarket reales) ─────────────
    "norway":      {"elo": 74, "wc_titles": 0, "last_wc": "n/a",            "region": "UEFA",
                    "implied_mkt": 0.023, "group": "I", "group_path": "hard",
                    "polymarket_price": 0.023,
                    "note": "Haaland (bajas expectativas en WC si Norway no va deep). Group I con Francia."},
    "belgium":     {"elo": 73, "wc_titles": 0, "last_wc": "qf_2022",        "region": "UEFA",
                    "implied_mkt": 0.018, "group": "?", "group_path": "moderate",
                    "polymarket_price": 0.018,
                    "note": "Golden generation aging. 1.8% Polymarket."},
    "colombia":    {"elo": 76, "wc_titles": 0, "last_wc": "r16_2018",       "region": "CONMEBOL",
                    "implied_mkt": 0.017, "group": "?", "group_path": "unknown",
                    "polymarket_price": 0.017,
                    "note": "Finalista Copa 2024. Díaz en prime. 1.7% Polymarket."},
    "morocco":     {"elo": 76, "wc_titles": 0, "last_wc": "sf_2022",        "region": "CAF",
                    "implied_mkt": 0.016, "group": "?", "group_path": "unknown",
                    "polymarket_price": 0.016,
                    "note": "SF 2022. Mejor equipo africano. 1.6% Polymarket."},
    "japan":       {"elo": 75, "wc_titles": 0, "last_wc": "r16_2022",       "region": "AFC",
                    "implied_mkt": 0.019, "group": "?", "group_path": "unknown",
                    "polymarket_price": 0.019,
                    "note": "Eliminó a Germany+Spain en Qatar. Bundesliga core maduro. 1.9%."},
    "switzerland": {"elo": 72, "wc_titles": 0, "last_wc": "qf_2022",        "region": "UEFA",
                    "implied_mkt": 0.010, "group": "?", "group_path": "moderate",
                    "polymarket_price": 0.010,
                    "note": "QF 2022. Sólidos pero sin explosividad. 1.0% Polymarket."},
    "croatia":     {"elo": 73, "wc_titles": 0, "last_wc": "r16_2022",       "region": "UEFA",
                    "implied_mkt": 0.010, "group": "L", "group_path": "moderate",
                    "polymarket_price": 0.010,
                    "note": "Group L con Inglaterra. Modric aging. 1.0% Polymarket."},
    # Uruguay: 2 títulos WC históricos pero QF 2010 fue su pico reciente
    "uruguay":     {"elo": 74, "wc_titles": 2, "last_wc": "r16_2022",       "region": "CONMEBOL",
                    "implied_mkt": 0.010, "group": "H", "group_path": "moderate",
                    "polymarket_price": 0.010,
                    "note": "Group H con España. Núñez, Valverde en prime. 1.0%."},

    # ── Tier 4: Host-inflated / bajo valor real ────────────────────────────────
    # USA: +4000 sportsbook. 1.4% Polymarket. Patriotic money infla en libros US
    "usa":         {"elo": 70, "wc_titles": 0, "last_wc": "r16_2022",       "region": "CONCACAF",
                    "implied_mkt": 0.014, "group": "?", "group_path": "host",
                    "polymarket_price": 0.014,
                    "note": "HOST. 1.4% Polymarket vs 2.4% sportsbook (patriotic money OVER)."},
    "mexico":      {"elo": 68, "wc_titles": 0, "last_wc": "r32_2022",       "region": "CONCACAF",
                    "implied_mkt": 0.012, "group": "?", "group_path": "host",
                    "polymarket_price": 0.012,
                    "note": "HOST. 1.2% Polymarket. Eliminado R32 2022."},
    "canada":      {"elo": 67, "wc_titles": 0, "last_wc": "group_2022",     "region": "CONCACAF",
                    "implied_mkt": 0.006, "group": "?", "group_path": "host",
                    "polymarket_price": 0.006,
                    "note": "HOST. 0.6% Polymarket. Sub-3% → skip según research."},

    # ── NBA 2025-26 Playoffs (inician April 18, 2026) ─────────────────────────
    # OKC Thunder: #1 West, +125 favorito absoluto. SGA key person risk.
    "okc_thunder": {"elo": 93, "wc_titles": 0, "last_wc": "n/a",            "region": "NBA_WEST",
                    "implied_mkt": 0.44, "group": "W1", "group_path": "clear",
                    "note": "+125 favorito. SGA MVP-level. Injury = -30% price instantly."},
    # Celtics: #2 East, +550. Campeón 2024. Conocen el camino.
    "boston_celtics": {"elo": 87, "wc_titles": 18, "last_wc": "champion_2024", "region": "NBA_EAST",
                       "implied_mkt": 0.15, "group": "E2", "group_path": "moderate",
                       "note": "+550. Campeón 2024. Tatum+Brown. Experienced roster."},
    # Spurs: #2 West, +550. Wemby second year. Sorpresa posible.
    "san_antonio_spurs": {"elo": 82, "wc_titles": 5, "last_wc": "n/a",      "region": "NBA_WEST",
                          "implied_mkt": 0.15, "group": "W2", "group_path": "moderate",
                          "note": "+550. Wembanyama año 2. Dark horse real."},
    # Nuggets: #3 West, +1100. Jokic MVP-level pero sin rest advantage
    "denver_nuggets": {"elo": 83, "wc_titles": 1, "last_wc": "champion_2023", "region": "NBA_WEST",
                       "implied_mkt": 0.08, "group": "W3", "group_path": "hard",
                       "note": "+1100. Jokic 3x MVP. Campeón 2023. Vs Timberwolves duro."},
    # Pistons: #1 East pero +2000. Mercado no cree en ellos. Notable anomalía.
    "detroit_pistons": {"elo": 75, "wc_titles": 3, "last_wc": "n/a",        "region": "NBA_EAST",
                        "implied_mkt": 0.05, "group": "E1", "group_path": "clear",
                        "note": "+2000 vs #1 seed. Mercado dice NO. Posible BTTS negativo."},
}

# ── Estrategia de entrada por tipo de mercado ──────────────────────────────────
# Basado en research: timing óptimo y zonas de precio con mejor EV histórico
ENTRY_RULES = {
    "tournament_winner": {
        # Research: zona de valor 8-25% implied probability para soccer WC
        # Pre-torneo: equipos Tier2 (8-15%) con buen sorteo = mejor riesgo/retorno
        # Post-grupo D1 tropiezo: re-entrada en favorito que tropieza = overreaction value
        "value_zone_min":         0.08,   # zona sweet spot: >8% implied
        "value_zone_max":         0.25,   # zona sweet spot: <25% implied (top2 muy comprimidos)
        "early_entry_price_max":  0.25,   # antes del torneo → equipos Tier2/3
        "qf_entry_price_max":     0.65,   # después de cuartos de final
        "sf_entry_price_max":     0.82,   # después de semifinal
        "min_elo":                76,     # mínimo Elo para tournament_winner
        "skip_hosts":             True,   # USA/México/Canadá: overpriced por patriotic money
        "skip_sub3pct":           True,   # evitar <3% implied (illiquid, spread amplio)
        "reentry_after_upset":    True,   # re-entrada si favorito cae en Day1 (overreaction)
    },
    "match_winner": {
        # Research: grupos fáciles = favorito near-lock $0.70-$0.82 (Spain Group H)
        # Draw rate grupos: 16.7% (2018). Knockouts: ~25-30%
        "favorite_min":   0.65,
        "favorite_max":   0.82,
        "underdog_max":   0.35,   # underdog especulativo: <35% (vs <40% original)
        "easy_group_min": 0.72,   # para favorities con sorteo fácil (Spain H, England L)
        "min_volume":     5000,   # mínimo $5K de volumen
    },
    "total_goals": {
        # WC grupo stage: scores más comunes 1-0, 2-1, 2-0. Draw rate 16.7%
        # O/U 2.5 goles: precio justo ~$0.52-0.58 en la mayoría de partidos
        "min_price":  0.45,
        "max_price":  0.60,
    },
    "btts": {
        # BTTS yes: depende de estilos. Equipos top vs minnows: BTTS NO más probable
        # BTTS yes value cuando ambos equipos tienen ataque en grupos avanzados
        "min_price":  0.40,
        "max_price":  0.62,
    },
    "group_stage": {
        # Avance de grupo para Tier1 con sorteo fácil: near-certain entry
        # Spain, England, Argentina todos con sorteos muy favorables = 80-90% prob
        "easy_group_min":   0.75,   # entrada si favorito claro con sorteo fácil
        "easy_group_max":   0.92,   # techo (no comprar si casi resuelto)
        "min_volume":       3000,
    },
    "nba_series": {
        # Research: 1v8 → 1-seed gana ~92%. 3v6 y 4v5: mejor análisis necesario
        # Houston -750 vs LA (5-seed) = notable anomalía (seeding vs true quality gap)
        "skip_1v8_underdog":  True,   # no apostar por 8-seed (7.9% histórico)
        "value_zone_series":  [0.55, 0.82],  # zona de valor para favorito de serie
    },
}

# Takeprofit targets por tipo
TAKEPROFIT_RULES = {
    "tournament_winner": {"tp_price": 0.90},   # salir en $0.90 (cerca del final)
    "match_winner":      {"tp_price": 0.92},   # salir en $0.92 o resolución
    "total_goals":       {"tp_price": 0.88},
    "btts":              {"tp_price": 0.88},
}


@dataclass
class TeamRating:
    team:          str
    elo:           float
    wc_titles:     int
    last_wc:       str
    region:        str
    market_price:  float = 0.0   # precio actual en Polymarket "to win WC"
    implied_prob:  float = 0.0   # precio implícito mercado
    smart_money:   float = 0.0   # precio ponderado por wallets expertas
    momentum:      float = 0.0   # cambio precio últimas 24h
    updated_at:    float = field(default_factory=time.time)

    @property
    def edge_score(self) -> float:
        """Score 0-1 de edge esperado. Elo > implied_prob → valor."""
        elo_prob = self.elo / 100.0
        if self.implied_prob > 0:
            return max(0.0, elo_prob - self.implied_prob)
        return 0.0


class WCBrain:
    """
    Coordinador central. Arranca todos los sub-servicios y mantiene estado global.
    """
    def __init__(self, event_bus=None):
        from engine.modules.wc.wc_data_fetcher import WCDataFetcher
        from engine.modules.wc.wc_wallet_scout import WCWalletScout
        from engine.modules.wc.wc_odds_tracker import WCOddsTracker
        from engine.modules.wc.wc_signal_generator import WCSignalGenerator

        self._bus      = event_bus
        self._fetcher  = WCDataFetcher(event_bus=event_bus)
        self._scout    = WCWalletScout(data_fetcher=self._fetcher, event_bus=event_bus)
        self._tracker  = WCOddsTracker(data_fetcher=self._fetcher, event_bus=event_bus)
        self._signal_gen = WCSignalGenerator(brain=self, event_bus=event_bus)

        # State
        self._ratings:    Dict[str, TeamRating] = self._init_ratings()
        self._last_update: float = 0.0
        self._signals_today: int = 0
        STATE_FILE.parent.mkdir(exist_ok=True)
        self._load_state()

    # ── Main entrypoint ───────────────────────────────────────────────────────

    async def run(self):
        logging.info(f"{TAG} Iniciado | teams={len(self._ratings)} | WC2026 + Copa + NBA")

        # Suscribir a eventos de sub-servicios
        if self._bus:
            asyncio.ensure_future(self._bus.subscribe("WC_MARKETS_UPDATED", self._on_markets))
            asyncio.ensure_future(self._bus.subscribe("WC_EXPERTS_UPDATED", self._on_experts))
            asyncio.ensure_future(self._bus.subscribe("WC_PRICE_SIGNAL",    self._on_price_signal))

        # Arrancar todos los sub-servicios en paralelo
        await asyncio.gather(
            self._fetcher.run(),
            self._scout.run(),
            self._tracker.run(),
            self._signal_gen.run(),
            self._heartbeat(),
        )

    async def _heartbeat(self):
        """Publica WC_BRAIN_UPDATED cada 30 min con el estado actual."""
        while True:
            await asyncio.sleep(1800)
            await self._publish_state()

    # ── Event handlers ────────────────────────────────────────────────────────

    async def _on_markets(self, data: dict):
        """Recibe WC_MARKETS_UPDATED → actualiza precios de ratings."""
        markets = data.get("markets", [])
        updated = 0
        for m in markets:
            title = (m.get("title", "") or "").lower()
            price = float(m.get("yes_price", 0) or 0)
            if not price:
                continue
            # Intentar asignar a una selección
            for team, rating in self._ratings.items():
                if team.replace("_", " ") in title:
                    if rating.market_price == 0 or abs(price - rating.market_price) > 0.01:
                        rating.market_price = price
                        rating.implied_prob = price
                        rating.updated_at   = time.time()
                        updated += 1
                    break
        if updated:
            logging.info(f"{TAG} {updated} precios de selecciones actualizados")
            await self._publish_state()

    async def _on_experts(self, data: dict):
        """Recibe WC_EXPERTS_UPDATED → actualiza smart_money score."""
        experts = data.get("experts", [])
        logging.info(f"{TAG} {len(experts)} expertos soccer disponibles")
        # El signal_generator usará la lista de expertos directamente del scout
        await self._publish_state()

    async def _on_price_signal(self, data: dict):
        """Recibe WC_PRICE_SIGNAL → actualiza momentum del equipo."""
        token_id = data.get("token_id", "")
        momentum = float(data.get("momentum", 0))
        title    = (data.get("title", "") or "").lower()

        for team, rating in self._ratings.items():
            if team.replace("_", " ") in title:
                rating.momentum   = momentum
                rating.updated_at = time.time()
                break

    async def _publish_state(self):
        self._last_update = time.time()
        if self._bus:
            payload = {
                "ts":      self._last_update,
                "ratings": {t: asdict(r) for t, r in self._ratings.items()},
                "experts": len(self._scout.get_experts()),
                "markets": len(self._fetcher.get_markets()),
                "signals_today": self._signals_today,
            }
            await self._bus.publish("WC_BRAIN_UPDATED", payload)
        self._save_state()

    # ── Public API (para ML sports model y signal_generator) ─────────────────

    def get_ml_features(self, token_id: str) -> Optional[Dict]:
        """
        Devuelve features para el ML sports model.
        Integración: sports_ml.predict(brain.get_ml_features(token_id))
        """
        market = next(
            (m for m in self._fetcher.get_markets() if m.token_id == token_id),
            None
        )
        if not market:
            return None

        # Buscar equipo involucrado
        team_a_rating = self._find_team_rating(market.team_a)
        team_b_rating = self._find_team_rating(market.team_b)

        current_price = self._tracker.get_current_price(token_id) or market.yes_price
        momentum      = self._tracker.get_momentum(token_id)

        return {
            "token_id":          token_id,
            "market_type":       market.market_type,
            "tournament":        market.tournament,
            "current_price":     current_price,
            "momentum":          momentum,
            "team_a_elo":        team_a_rating.elo if team_a_rating else 70.0,
            "team_b_elo":        team_b_rating.elo if team_b_rating else 70.0,
            "elo_diff":          (team_a_rating.elo if team_a_rating else 70.0) -
                                 (team_b_rating.elo if team_b_rating else 70.0),
            "team_a_wc_titles":  team_a_rating.wc_titles if team_a_rating else 0,
            "team_b_wc_titles":  team_b_rating.wc_titles if team_b_rating else 0,
            "expert_consensus":  self._expert_consensus(token_id),
            "volume_usdc":       market.volume_usdc,
            "is_wc2026":         1 if market.tournament == "wc2026" else 0,
            "is_copa":           1 if market.tournament == "copa_america" else 0,
            "is_nba":            1 if market.tournament == "nba" else 0,
        }

    def get_entry_rules(self, market_type: str) -> Dict:
        return ENTRY_RULES.get(market_type, {})

    def get_takeprofit(self, market_type: str) -> float:
        return TAKEPROFIT_RULES.get(market_type, {}).get("tp_price", 0.90)

    def get_ratings(self) -> Dict[str, TeamRating]:
        return dict(self._ratings)

    def get_status(self) -> str:
        """Texto para /wc_status en Telegram."""
        markets = self._fetcher.get_markets()
        experts = self._scout.get_experts()
        wc_mkts = [m for m in markets if m.tournament == "wc2026"]
        copa    = [m for m in markets if m.tournament == "copa_america"]
        nba     = [m for m in markets if m.tournament == "nba"]

        lines = [
            "WC INTELLIGENCE STATUS (Apr 2026)",
            "=" * 34,
            f"Mercados: WC={len(wc_mkts)} Copa={len(copa)} NBA={len(nba)}",
            f"Expertos soccer: {len(experts)} | Señales hoy: {self._signals_today}",
            "─" * 34,
            "POLYMARKET WC 2026 (vol $636M+):",
            "  ESP $0.173 (17.3%) GrH FACIL  ",
            "  FRA $0.166 (16.6%) GrI        ",
            "  ENG $0.111 (11.1%) GrL facil  ",
            "  ARG $0.089 ( 8.9%) GrJ easy   ",
            "  BRA $0.086 ( 8.6%)            ",
            "  POR $0.070 ( 7.0%) GrK FACIL  ← VALOR",
            "  GER $0.052 ( 5.2%)            ",
            "  NED $0.033 ( 3.3%)            ",
            "─" * 34,
            "PORTUGAL — ANALISIS IA (Apr 2026):",
            "  Polymarket:    7.0% ($0.070)",
            "  BetMGM +1100:  8.3% (smart$)",
            "  Opta 10k sims: 6.9%",
            "  NerdyTips AI:  8.2%",
            "  Unanimo quant: 8.9%",
            "  Perplexity AI: 19%  (outlier)",
            "  EDGE vs mkt: +1.3pp (subvalor)",
            "  GrK: 98% clasifica / 64% lider",
            "  Diogo Costa: penalti specialist",
            "  Gano Nations League jun 2025",
            "─" * 34,
            "Zona de valor: 8-25% | <3% SKIP",
            "Re-entrada Day1: favorito tropieza",
            " → precio sube → overreaction buy",
            "─" * 34,
            "NBA Playoffs (Apr 18, 2026):",
            "  OKC +125 | BOS/SAS +550 | DEN +1100",
            "  Pistons #1 East pero +2000 ANOMALIA",
            "  Houston -750 vs Lakers 5-seed ANOMALIA",
        ]
        if experts:
            top = experts[0]
            lines.append(f"Mejor experto: {top.name} sWR={top.soccer_wr:.0%} ({top.soccer_trades}t)")
        return "\n".join(lines)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _find_team_rating(self, team_name: str) -> Optional[TeamRating]:
        if not team_name:
            return None
        tl = team_name.lower().strip()
        return self._ratings.get(tl) or self._ratings.get(tl.replace(" ", "_"))

    def _expert_consensus(self, token_id: str) -> float:
        """Precio promedio ponderado de wallets expertas en este mercado. 0.5 si sin datos."""
        # TODO: integrar con wc_scout.get_experts() y sus trades recientes en el mercado
        # Por ahora retorna 0.5 (neutral) hasta que tengamos datos de wallets
        return 0.5

    def _init_ratings(self) -> Dict[str, TeamRating]:
        ratings = {}
        for team, data in WC_SEED_RATINGS.items():
            r = TeamRating(
                team       = team,
                elo        = float(data["elo"]),
                wc_titles  = int(data["wc_titles"]),
                last_wc    = data["last_wc"],
                region     = data["region"],
            )
            # Pre-cargar probabilidad implícita desde seed (research data)
            impl = data.get("implied_mkt", 0.0)
            if impl > 0:
                r.implied_prob = impl
            ratings[team] = r
        return ratings

    def _save_state(self):
        try:
            data = {
                "ratings":    {t: asdict(r) for t, r in self._ratings.items()},
                "signals_today": self._signals_today,
                "ts":         time.time(),
            }
            STATE_FILE.write_text(json.dumps(data, indent=2))
        except Exception:
            pass

    def _load_state(self):
        if not STATE_FILE.exists():
            return
        try:
            data = json.loads(STATE_FILE.read_text())
            for team, rdata in data.get("ratings", {}).items():
                if team in self._ratings:
                    r = self._ratings[team]
                    r.market_price = rdata.get("market_price", 0.0)
                    r.implied_prob = rdata.get("implied_prob", 0.0)
                    r.momentum     = rdata.get("momentum", 0.0)
            self._signals_today = data.get("signals_today", 0)
            logging.info(f"{TAG} Estado restaurado desde disco")
        except Exception:
            pass
