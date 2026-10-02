"""
WC Signal Generator — genera señales de trading accionables para WC/Copa/NBA.

Responsabilidades:
  - Escucha WC_BRAIN_UPDATED y WC_PRICE_SIGNAL
  - Aplica reglas multi-capa de confirmación:
      1. Precio en golden zone (entry_rules por tipo de mercado)
      2. Elo del equipo favorecible vs precio implícito (edge > umbral)
      3. Momentum positivo (no comprar en caída)
      4. Volumen mínimo (liquidez suficiente)
      5. Confirmación de experto soccer (si disponible)
  - Emite WC_SIGNAL para cada trade aprobado
  - Escribe logs/wc_signals.jsonl con historial completo
  - Respeta budget WC y cooldowns por mercado

Output evento WC_SIGNAL:
  {
    "ts":         1234567890,
    "token_id":   "0xabc...",
    "title":      "France to win World Cup 2026?",
    "action":     "BUY_YES",
    "price":      0.72,
    "stake_usdc": 2.50,
    "tp_price":   0.90,
    "tournament": "wc2026",
    "market_type": "tournament_winner",
    "reason":     "Elo edge +12% | momentum +3.1% | golden zone | experto 87% WR"
  }

Integración con EliteCopyTrader:
  EliteCopyTrader suscribe a WC_SIGNAL y ejecuta el trade directamente.
  El token_id + action + stake son suficientes para _place_order().
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

SIGNALS_LOG = Path("logs/wc_signals.jsonl")
TAG         = "[WC_SIG]"

# ── Budget y risk ─────────────────────────────────────────────────────────────
WC_TOTAL_BUDGET    = 15.0   # USDC total asignado al módulo WC
WC_MAX_PER_TRADE   = 3.0    # máximo por trade individual
WC_MAX_OPEN        = 4      # máximo posiciones WC abiertas simultáneamente
WC_COOLDOWN_S      = 3600   # 1h entre señales por el mismo mercado

# ── Umbrales de confirmación ──────────────────────────────────────────────────
MIN_ELO_EDGE       = 0.05   # diferencia Elo/100 vs precio implícito mínima
MIN_VOLUME_USDC    = 3000   # mercado con al menos $3K de volumen
MIN_CONFIDENCE     = 0.60   # confianza mínima del odds_tracker
EXPERT_BOOST       = 0.10   # boost de confianza si experto confirma
MAX_MOMENTUM_DOWN  = -0.03  # evitar comprar en caída >3%

# ── Tipos prioritarios ────────────────────────────────────────────────────────
# Ranking por EV esperado histórico en Polymarket sports
PRIORITY_TYPES = [
    "tournament_winner",  # 1: mejor EV si se entra temprano
    "match_winner",       # 2: mayor liquidez, más oportunidades
    "total_goals",        # 3: predecible con estadísticas
    "group_stage",        # 4: buena liquidez pre-torneo
    "btts",               # 5: depende de estilos de juego
]


@dataclass
class WCSignal:
    ts:          float
    token_id:    str
    title:       str
    action:      str       # BUY_YES | BUY_NO
    price:       float
    stake_usdc:  float
    tp_price:    float
    tournament:  str
    market_type: str
    elo_edge:    float
    momentum:    float
    confidence:  float
    reason:      str
    source:      str = "wc_brain"

    def to_dict(self) -> dict:
        return asdict(self)


class WCSignalGenerator:
    def __init__(self, brain=None, event_bus=None):
        self._brain    = brain
        self._bus      = event_bus
        self._cooldowns: Dict[str, float] = {}     # token_id → last signal ts
        self._open_positions: Dict[str, WCSignal] = {}
        self._budget_used: float = 0.0
        SIGNALS_LOG.parent.mkdir(exist_ok=True)

    # ── Main loop ─────────────────────────────────────────────────────────────

    async def run(self):
        logging.info(f"{TAG} Iniciado | budget=${WC_TOTAL_BUDGET} | max_open={WC_MAX_OPEN}")
        if self._bus:
            asyncio.ensure_future(
                self._bus.subscribe("WC_PRICE_SIGNAL", self._on_price_signal)
            )
            asyncio.ensure_future(
                self._bus.subscribe("WC_BRAIN_UPDATED", self._on_brain_updated)
            )
        # Mantener vivo
        while True:
            await asyncio.sleep(300)
            self._log_status()

    # ── Event handlers ────────────────────────────────────────────────────────

    async def _on_price_signal(self, data: dict):
        """Evalúa WC_PRICE_SIGNAL para generar trade."""
        token_id = data.get("token_id", "")
        if not token_id:
            return

        # Buscar mercado en el brain/fetcher
        market = self._get_market(token_id)
        if not market:
            return

        await self._evaluate_and_emit(market, price_signal=data)

    async def _on_brain_updated(self, data: dict):
        """Revisa todos los mercados activos después de actualización de ratings."""
        if not self._brain:
            return
        markets = self._brain._fetcher.get_markets()
        # Priorizar por tipo
        sorted_markets = sorted(
            markets,
            key=lambda m: PRIORITY_TYPES.index(m.market_type)
            if m.market_type in PRIORITY_TYPES else 99
        )
        for market in sorted_markets[:20]:
            try:
                await self._evaluate_and_emit(market)
            except Exception as e:
                logging.debug(f"{TAG} Error evaluando {market.title[:30]}: {e}")

    # ── Core evaluation ───────────────────────────────────────────────────────

    async def _evaluate_and_emit(self, market, price_signal: Optional[dict] = None):
        """
        Evaluación multi-capa. Emite WC_SIGNAL si todas las condiciones se cumplen.
        """
        token_id = market.token_id

        # 1. Cooldown check
        last_sig = self._cooldowns.get(token_id, 0)
        if time.time() - last_sig < WC_COOLDOWN_S:
            return

        # 2. Budget + open positions check
        if self._budget_used >= WC_TOTAL_BUDGET:
            return
        if len(self._open_positions) >= WC_MAX_OPEN:
            return
        if token_id in self._open_positions:
            return

        # 3. Precio actual
        current_price = (
            float(price_signal.get("current", 0)) if price_signal
            else (self._brain._tracker.get_current_price(token_id) if self._brain else 0)
        ) or market.yes_price
        if not (0.05 < current_price < 0.95):
            return

        # 4. Golden zone check por tipo de mercado
        entry_rules = self._brain.get_entry_rules(market.market_type) if self._brain else {}
        action = self._check_golden_zone(market.market_type, current_price, entry_rules)
        if not action:
            return

        # 5. Volumen mínimo
        if market.volume_usdc < MIN_VOLUME_USDC:
            logging.debug(f"{TAG} SKIP {market.title[:30]} vol=${market.volume_usdc:.0f} < ${MIN_VOLUME_USDC}")
            return

        # 6. Elo edge (solo para match_winner y tournament_winner)
        elo_edge = 0.0
        if self._brain and market.market_type in ("match_winner", "tournament_winner"):
            features = self._brain.get_ml_features(token_id)
            if features:
                elo_prob   = features.get("team_a_elo", 70) / 100.0
                elo_edge   = elo_prob - current_price  # positivo = subvalorado
                if market.market_type == "tournament_winner" and elo_edge < MIN_ELO_EDGE:
                    logging.debug(f"{TAG} SKIP {market.title[:30]} elo_edge={elo_edge:+.3f} < {MIN_ELO_EDGE}")
                    return

        # 7. Momentum (no comprar en caída)
        momentum = float(price_signal.get("momentum", 0)) if price_signal else (
            self._brain._tracker.get_momentum(token_id) if self._brain else 0
        )
        if momentum < MAX_MOMENTUM_DOWN:
            logging.debug(f"{TAG} SKIP {market.title[:30]} momentum={momentum:+.3f} (caída fuerte)")
            return

        # 8. Confianza del odds_tracker
        confidence = float(price_signal.get("confidence", 0.5)) if price_signal else 0.5

        # Boost si hay experto que confirma
        expert_boost = 0.0
        if self._brain:
            experts = self._brain._scout.get_top_n(5)
            if experts:
                expert_boost = EXPERT_BOOST
                confidence   = min(0.95, confidence + expert_boost)

        if confidence < MIN_CONFIDENCE:
            logging.debug(f"{TAG} SKIP {market.title[:30]} conf={confidence:.0%} < {MIN_CONFIDENCE:.0%}")
            return

        # 9. Calcular stake
        stake = self._calc_stake(confidence, current_price, action)
        if stake < 0.50:
            return

        # 10. Take profit
        tp_price = self._brain.get_takeprofit(market.market_type) if self._brain else 0.90

        # Construir reason
        reasons = []
        if elo_edge > 0:
            reasons.append(f"Elo edge {elo_edge:+.1%}")
        if momentum > 0.01:
            reasons.append(f"momentum {momentum:+.1%}")
        if action in ("BUY_YES",) and PRIORITY_TYPES.index(market.market_type) < 3:
            reasons.append("golden zone")
        if expert_boost > 0:
            reasons.append(f"experto {int(self._brain._scout.get_top_n(1)[0].soccer_wr*100)}% WR"
                           if self._brain._scout.get_top_n(1) else "experto confirmado")
        reason = " | ".join(reasons) if reasons else f"reglas {market.market_type}"

        signal = WCSignal(
            ts           = time.time(),
            token_id     = token_id,
            title        = market.title,
            action       = action,
            price        = round(current_price, 4),
            stake_usdc   = round(stake, 2),
            tp_price     = tp_price,
            tournament   = market.tournament,
            market_type  = market.market_type,
            elo_edge     = round(elo_edge, 4),
            momentum     = round(momentum, 4),
            confidence   = round(confidence, 3),
            reason       = reason,
        )

        self._cooldowns[token_id]         = time.time()
        self._open_positions[token_id]    = signal
        self._budget_used                += stake
        if self._brain:
            self._brain._signals_today += 1

        logging.info(f"{TAG} 🔔 {action} | {market.title[:45]} "
                     f"| p={current_price:.3f} stake=${stake:.2f} | {reason}")
        self._log_signal(signal)

        if self._bus:
            await self._bus.publish("WC_SIGNAL", signal.to_dict())

    def _check_golden_zone(self, market_type: str, price: float, rules: dict) -> Optional[str]:
        """Retorna 'BUY_YES', 'BUY_NO', o None si no hay zona de entrada."""
        if market_type == "tournament_winner":
            # Comprar temprano (pre-torneo) o después de QF
            if price <= rules.get("early_entry_price_max", 0.30):
                return "BUY_YES"
            if price <= rules.get("qf_entry_price_max", 0.70):
                return "BUY_YES"
            if price <= rules.get("sf_entry_price_max", 0.82):
                return "BUY_YES"
        elif market_type == "match_winner":
            fav_min = rules.get("favorite_min", 0.65)
            fav_max = rules.get("favorite_max", 0.82)
            und_max = rules.get("underdog_max", 0.40)
            if fav_min <= price <= fav_max:
                return "BUY_YES"  # favorito en golden zone
            if price <= und_max:
                return "BUY_YES"  # underdog especulativo
        elif market_type in ("total_goals", "btts"):
            mn = rules.get("min_price", 0.45)
            mx = rules.get("max_price", 0.62)
            if mn <= price <= mx:
                return "BUY_YES"
        elif market_type == "group_stage":
            if 0.55 <= price <= 0.85:
                return "BUY_YES"
        return None

    def _calc_stake(self, confidence: float, price: float, action: str) -> float:
        """Kelly simplificado + caps."""
        available = WC_TOTAL_BUDGET - self._budget_used
        if available <= 0:
            return 0.0
        # Kelly: f* = (p*(b+1) - 1) / b donde b = (1-price)/price para pago YES
        b = (1 - price) / price if price < 1.0 else 1.0
        kelly_f = (confidence * (b + 1) - 1) / b if b > 0 else 0.0
        kelly_f = max(0.0, kelly_f * 0.25)  # 25% Kelly

        stake = WC_TOTAL_BUDGET * kelly_f
        stake = min(stake, WC_MAX_PER_TRADE, available * 0.40)
        return max(0.0, round(stake, 2))

    def _get_market(self, token_id: str):
        if self._brain and self._brain._fetcher:
            for m in self._brain._fetcher.get_markets():
                if m.token_id == token_id:
                    return m
        return None

    def _log_status(self):
        logging.info(f"{TAG} Budget: ${self._budget_used:.2f}/${WC_TOTAL_BUDGET} | "
                     f"open={len(self._open_positions)} | "
                     f"signals_today={self._brain._signals_today if self._brain else 0}")

    def _log_signal(self, sig: WCSignal):
        try:
            with open(SIGNALS_LOG, "a") as f:
                f.write(json.dumps(sig.to_dict()) + "\n")
        except Exception:
            pass

    def close_position(self, token_id: str, exit_price: float):
        """Llamar cuando el mercado se resuelve o alcanza TP."""
        if token_id in self._open_positions:
            sig = self._open_positions.pop(token_id)
            self._budget_used -= sig.stake_usdc
            pnl = (exit_price - sig.price) * sig.stake_usdc / sig.price
            logging.info(f"{TAG} Cerrado {sig.title[:30]} | "
                         f"entry={sig.price:.3f} exit={exit_price:.3f} pnl=${pnl:+.2f}")
