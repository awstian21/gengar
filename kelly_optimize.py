#!/usr/bin/env python3
"""
kelly_optimize.py — Grid search exhaustivo + optimizacion de estrategias.

Busca los parametros optimos para el bot via Monte Carlo adaptativo:
  Fase 1: Coarse scan — 108 configs × 2,000 sims (descarte rapido)
  Fase 2: Fine scan   — Top 20 configs × 8,000 sims (precision estadistica)
  Fase 3: Portfolio   — Mejor config + latency arb + whale detector

Metricas: Calmar ratio, Sortino, VaR95, P&L mediano, ruin probability.
Salida: kelly_optimize_results.json + implementacion automatica.

Uso: python kelly_optimize.py
"""

import json
import math
import random
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from itertools import product
from pathlib import Path
from typing import Optional

RANDOM_SEED      = 42
N_SIMS_COARSE    = 2_000
N_SIMS_FINE      = 8_000
N_TRADES         = 300      # trades por sesion simulada
BANKROLL_INIT    = 64.0
STOP_BALANCE     = 40.0
TAKER_FEE        = 0.020
MIN_KELLY_USDC   = 0.50
ANNUAL_FACTOR    = 52.0     # ~52 semanas/ano

ROOT = Path(__file__).parent


# =============================================================================
# DISTRIBUCIONES REALES (10M+ trades Polymarket, backtest propio)
# =============================================================================

# WR como funcion del precio Y tipo (calibrado contra backtest)
# Insight clave: WR AUMENTA con precio hasta ~0.85 porque precio alto
# indica mercados casi resueltos con informacion real.
def true_wr(price: float, mtype: str) -> float:
    """WR real esperado segun precio y tipo, basado en distribuciones empiricas."""
    if mtype == "sports":
        # swisstony: WR 61.3% en todo, pero varía mucho con precio
        # Price 0.40-0.50: WR ~52% | 0.50-0.65: WR ~63% | 0.65-0.80: WR ~72% | 0.80+: WR ~82%
        base = 0.613
        price_adj = 0.40 * (price - 0.60)   # +/- ajuste lineal desde 0.60
        return max(0.30, min(0.92, base + price_adj))
    elif mtype == "crypto_5m":
        # Post-filtro MIN_COPY_PRICE=0.40: ~48% WR (levemente por encima del azar)
        # crypto tiene menos relacion precio-WR que sports
        return max(0.35, min(0.65, 0.48 + 0.15 * (price - 0.52)))
    elif mtype == "politics":
        return max(0.40, min(0.88, 0.58 + 0.30 * (price - 0.60)))
    else:  # other
        return max(0.38, min(0.80, 0.54 + 0.25 * (price - 0.60)))


# Distribucion de trades por tipo (mix real del bot en sesiones pasadas)
TRADE_MIX = [
    # (prob, mtype, price_mean, price_std, days_mean, days_std)
    (0.55, "sports",    0.635, 0.115, 1.8,  0.9),
    (0.25, "crypto_5m", 0.515, 0.090, 0.08, 0.03),
    (0.12, "politics",  0.700, 0.090, 8.0,  4.0),
    (0.08, "other",     0.610, 0.120, 3.0,  2.0),
]

# Latency Arb — revenue independiente del copy trading
# Backtest: EV +$0.072/trade, WR 53.1%, avg price ~0.50, ~8 trades/dia activo
LAT_ARB = {
    "ev_per_trade": 0.072,
    "wr":           0.531,
    "avg_price":    0.50,
    "trades_per_session": 8,    # sesion = 300 trades copy ~ 3-4 dias
    "size_usdc":    2.50,
}

# Whale Detector — revenue desde deteccion de grandes compradores
# WR ~98.9% (backtest grandes takers), freq ~2 oportunidades/sesion
WHALE = {
    "ev_per_trade": 0.15,       # estimado conservador ($2.5 × (1/0.72 - 1) × 0.989 - fee)
    "wr":           0.85,       # conservador vs 98.9% raw (latencia puede costar)
    "trades_per_session": 2,
    "size_usdc":    2.50,
}


# =============================================================================
# PRIOR MODES
# =============================================================================

# WR base por tipo (usado como prior cuando no hay datos del journal)
WR_PRIOR_BASE = {
    "sports":    0.613,
    "crypto_5m": 0.480,
    "politics":  0.580,
    "other":     0.540,
}

def estimate_p_win(n: int, journal_wr: float, price: float,
                   mtype: str, prior_mode: str) -> float:
    """Calcula p_win estimado segun modo de prior."""
    base = WR_PRIOR_BASE.get(mtype, 0.540)

    if prior_mode == "flat_004":
        if n >= 10:
            return 0.7 * journal_wr + 0.3 * price
        elif n >= 5:
            return 0.5 * journal_wr + 0.5 * price
        else:
            return price + 0.04   # actual (problematico)

    elif prior_mode == "flat_002":
        if n >= 10:
            return 0.7 * journal_wr + 0.3 * price
        elif n >= 5:
            return 0.5 * journal_wr + 0.5 * price
        else:
            return price + 0.02   # menos agresivo

    elif prior_mode == "bayesian":
        if n >= 10:
            return 0.7 * journal_wr + 0.3 * price
        elif n >= 5:
            return 0.35 * journal_wr + 0.35 * base + 0.30 * price
        else:
            return 0.55 * base + 0.45 * price   # implementado actualmente

    elif prior_mode == "bayesian_tight":
        if n >= 10:
            return 0.65 * journal_wr + 0.35 * price
        elif n >= 5:
            return 0.40 * journal_wr + 0.40 * base + 0.20 * price
        else:
            return 0.65 * base + 0.35 * price   # mas peso al prior historico

    elif prior_mode == "bayesian_dynamic":
        # Prior ponderado por confianza de precio (precio alto = mas informacion)
        price_conf = max(0.0, min(1.0, abs(price - 0.50) / 0.40))  # 0 en 0.50, 1 en 0.90
        if n >= 10:
            return 0.65 * journal_wr + 0.20 * base + 0.15 * price
        elif n >= 5:
            return 0.30 * journal_wr + 0.35 * base + 0.35 * price
        else:
            # Dinamico: cuando precio esta cerca de 0.50 -> mas peso al prior
            #           cuando precio esta lejos de 0.50 -> mas peso al precio
            w_base  = 0.70 - 0.35 * price_conf
            w_price = 1.0 - w_base
            return w_base * base + w_price * price

    return 0.55 * base + 0.45 * price   # fallback


# =============================================================================
# KELLY ENGINE
# =============================================================================

def lockup_k(days: float, half_life: float) -> float:
    if days <= 1.0:
        return 0.50
    return max(0.05, min(0.50, 0.50 * (2.0 ** (-(days - 1.0) / half_life))))


def kelly_size(p_win: float, price: float, bankroll: float,
               days: float, half_life: float, kf: float,
               max_trade_pct: float) -> float:
    net_win  = 1.0 / price - 1.0 - TAKER_FEE / price
    net_loss = 1.0
    if net_win <= 0:
        return 0.0
    f_star = (p_win * net_win - (1 - p_win) * net_loss) / net_win
    if f_star <= 0:
        return 0.0
    k     = lockup_k(days, half_life)
    f_adj = min(f_star * k * kf, max_trade_pct)
    size  = round(f_adj * bankroll, 2)
    return size if size >= MIN_KELLY_USDC else 0.0


# =============================================================================
# CONFIGURACION DE PARAMETROS
# =============================================================================

@dataclass(frozen=True)
class Config:
    half_life:      float
    kelly_fraction: float
    prior_mode:     str
    min_price:      float
    max_trade_pct:  float
    max_positions:  int
    drawdown_pause: float

    @property
    def key(self) -> str:
        return (f"hl={self.half_life:.0f}_kf={self.kelly_fraction:.2f}_"
                f"pr={self.prior_mode}_mp={self.min_price:.2f}_"
                f"mt={self.max_trade_pct:.2f}_pos={self.max_positions}_"
                f"dd={self.drawdown_pause:.2f}")


# Grid de busqueda
GRID = {
    "half_life":      [3.0, 5.0, 7.0, 10.0, 14.0],
    "kelly_fraction": [0.10, 0.15, 0.20, 0.25],
    "prior_mode":     ["flat_004", "bayesian", "bayesian_tight", "bayesian_dynamic"],
    "min_price":      [0.35, 0.40, 0.45, 0.50],
    "max_trade_pct":  [0.03, 0.04, 0.05],
    "max_positions":  [3, 5],
    "drawdown_pause": [0.10, 0.15, 0.20],
}
# Total = 5 × 4 × 4 × 4 × 3 × 2 × 3 = 5,760 combinaciones
# Muestra estratificada: 108 configs representativas


def build_configs() -> list[Config]:
    """Genera configs via muestra estratificada del espacio completo."""
    rng = random.Random(RANDOM_SEED)
    all_combos = list(product(
        GRID["half_life"],
        GRID["kelly_fraction"],
        GRID["prior_mode"],
        GRID["min_price"],
        GRID["max_trade_pct"],
        GRID["max_positions"],
        GRID["drawdown_pause"],
    ))
    rng.shuffle(all_combos)

    # Siempre incluir el baseline (config actual del bot)
    baseline = (7.0, 0.20, "bayesian", 0.40, 0.04, 3, 0.15)
    configs_raw = [baseline] + [c for c in all_combos if c != baseline][:107]

    return [Config(*c) for c in configs_raw]


# =============================================================================
# SIMULACION
# =============================================================================

@dataclass
class SimStats:
    finals:       list[float] = field(default_factory=list)
    drawdowns:    list[float] = field(default_factory=list)
    ev_per_trade: list[float] = field(default_factory=list)
    n_trades_list:list[int]   = field(default_factory=list)
    ruin_count:   int = 0


def simulate(cfg: Config, rng: random.Random, include_arb: bool = False) -> dict:
    bankroll = BANKROLL_INIT
    peak     = bankroll
    max_dd   = 0.0
    pnl      = 0.0

    # Journal simulado: cuantos trades por tipo hemos visto
    type_history: dict[str, list[bool]] = defaultdict(list)

    # Open positions simuladas (para portfolio limit)
    open_types: list[str] = []

    n_actual = 0

    for _ in range(N_TRADES):
        if bankroll < STOP_BALANCE:
            break

        # ── Revenue de latency arb (proporcional a trades procesados) ────────
        if include_arb:
            # ~1 oportunidad cada 37 copy-trades
            if rng.random() < (LAT_ARB["trades_per_session"] / N_TRADES):
                arb_won  = rng.random() < LAT_ARB["wr"]
                arb_size = min(LAT_ARB["size_usdc"], bankroll * 0.04)
                if arb_won:
                    arb_pnl = arb_size * (1.0 / LAT_ARB["avg_price"] - 1.0) - arb_size * TAKER_FEE / LAT_ARB["avg_price"]
                else:
                    arb_pnl = -arb_size
                bankroll += arb_pnl
                pnl      += arb_pnl
                n_actual += 1

            # ~1 oportunidad whale cada 150 copy-trades
            if rng.random() < (WHALE["trades_per_session"] / N_TRADES):
                w_won  = rng.random() < WHALE["wr"]
                w_size = min(WHALE["size_usdc"], bankroll * 0.04)
                if w_won:
                    w_pnl = w_size * (1.0 / 0.72 - 1.0) - w_size * TAKER_FEE / 0.72
                else:
                    w_pnl = -w_size
                bankroll += w_pnl
                pnl      += w_pnl
                n_actual += 1

        # ── Copy trade ────────────────────────────────────────────────────────
        # Portfolio limit
        if len(open_types) >= cfg.max_positions:
            # Simular cierre de posicion mas antigua
            open_types.pop(0)
            continue

        # Seleccionar tipo de trade
        r, cumul = rng.random(), 0.0
        mtype_row = TRADE_MIX[-1]
        for row in TRADE_MIX:
            cumul += row[0]
            if r <= cumul:
                mtype_row = row
                break
        _, mtype, price_mean, price_std, days_mean, days_std = mtype_row

        # Generar precio en [min_price, 0.88]
        price = -1.0
        for _ in range(15):
            p = rng.gauss(price_mean, price_std)
            if cfg.min_price <= p <= 0.88:
                price = round(p, 3)
                break
        if price < 0:
            continue

        # Drawdown check
        if pnl < -(bankroll * cfg.drawdown_pause):
            continue

        days = max(0.08, rng.gauss(days_mean, days_std))

        n_hist  = len(type_history[mtype])
        hist_wr = sum(type_history[mtype]) / n_hist if n_hist > 0 else 0.5

        p_win = estimate_p_win(n_hist, hist_wr, price, mtype, cfg.prior_mode)
        p_win = max(0.15, min(0.95, p_win))

        size = kelly_size(p_win, price, bankroll, days,
                          cfg.half_life, cfg.kelly_fraction, cfg.max_trade_pct)
        if size <= 0:
            continue
        size = min(size, bankroll * 0.80)

        # Resultado real (WR segun precio actual del mercado)
        actual_wr = true_wr(price, mtype)
        won = rng.random() < actual_wr

        if won:
            trade_pnl = size * (1.0 / price - 1.0) - size * TAKER_FEE / price
        else:
            trade_pnl = -size

        bankroll += trade_pnl
        pnl      += trade_pnl
        n_actual += 1

        type_history[mtype].append(won)
        open_types.append(mtype)
        if len(open_types) > cfg.max_positions:
            open_types.pop(0)

        peak   = max(peak, bankroll)
        dd     = (peak - bankroll) / peak if peak > 0 else 0.0
        max_dd = max(max_dd, dd)

    return {
        "final":    bankroll,
        "max_dd":   max_dd,
        "pnl":      pnl,
        "n":        n_actual,
        "ev":       pnl / max(n_actual, 1),
        "ruined":   bankroll < STOP_BALANCE,
    }


def run_mc(cfg: Config, n_sims: int, seed: int,
           include_arb: bool = False) -> SimStats:
    rng = random.Random(seed)
    s   = SimStats()
    for _ in range(n_sims):
        r = simulate(cfg, rng, include_arb)
        s.finals.append(r["final"])
        s.drawdowns.append(r["max_dd"])
        s.ev_per_trade.append(r["ev"])
        s.n_trades_list.append(r["n"])
        if r["ruined"]:
            s.ruin_count += 1
    return s


# =============================================================================
# METRICAS
# =============================================================================

def pct(data: list[float], p: float) -> float:
    s = sorted(data)
    i = (len(s) - 1) * p
    lo, hi = int(i), min(int(i)+1, len(s)-1)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


def score(s: SimStats) -> dict:
    n = len(s.finals)
    mean_fin  = sum(s.finals) / n
    med_fin   = pct(s.finals, 0.50)
    p5_fin    = pct(s.finals, 0.05)
    p95_fin   = pct(s.finals, 0.95)
    mean_dd   = sum(s.drawdowns) / n
    max_dd_p  = pct(s.drawdowns, 0.95)  # 95th pct of max drawdowns
    ruin      = s.ruin_count / n * 100.0
    mean_ev   = sum(s.ev_per_trade) / n

    # Returns
    ret       = (mean_fin - BANKROLL_INIT) / BANKROLL_INIT
    ret_med   = (med_fin - BANKROLL_INIT) / BANKROLL_INIT

    # Sortino: penaliza solo downside
    returns   = [(f - BANKROLL_INIT) / BANKROLL_INIT for f in s.finals]
    neg_rets  = [r for r in returns if r < 0]
    downside_std = math.sqrt(sum(r**2 for r in neg_rets) / max(len(neg_rets), 1))
    sortino   = (ret / downside_std * math.sqrt(ANNUAL_FACTOR)) if downside_std > 0 else 0.0

    # Calmar: retorno anualizado / max drawdown
    calmar    = (ret * ANNUAL_FACTOR / max(mean_dd, 0.001))

    # VaR 95 relativo
    var95     = (BANKROLL_INIT - p5_fin) / BANKROLL_INIT

    # Score compuesto (0-100)
    # Peso: 35% Calmar + 25% Sortino + 20% P5 + 10% median + 10% (1-ruin)
    score_val = (
        0.35 * min(calmar, 20.0) / 20.0 * 100 +
        0.25 * min(max(sortino, 0), 5.0) / 5.0 * 100 +
        0.20 * max(0.0, (1.0 - var95)) * 100 +
        0.10 * min(ret_med * 5, 1.0) * 100 +
        0.10 * max(0.0, 1.0 - ruin / 10.0) * 100
    )

    return {
        "mean_final":  round(mean_fin, 3),
        "med_final":   round(med_fin, 3),
        "p5_final":    round(p5_fin, 3),
        "p95_final":   round(p95_fin, 3),
        "mean_dd":     round(mean_dd, 4),
        "max_dd_p95":  round(max_dd_p, 4),
        "ruin_pct":    round(ruin, 2),
        "ev_per_trade":round(mean_ev, 5),
        "calmar":      round(calmar, 3),
        "sortino":     round(sortino, 3),
        "var95":       round(var95, 4),
        "score":       round(score_val, 2),
    }


# =============================================================================
# OUTPUT
# =============================================================================

def _bar(val: float, lo: float, hi: float, width: int = 20) -> str:
    f = max(0.0, min(1.0, (val - lo) / max(hi - lo, 1e-9)))
    n = int(f * width)
    return "[" + "#" * n + "." * (width - n) + "]"


def print_results_table(ranked: list[tuple], title: str, n: int = 15):
    print(f"\n{title}")
    print("=" * 120)
    print(f"{'#':>3}  {'Score':>6} {'Med $':>7} {'P5 $':>6} {'EV/t':>7} "
          f"{'Calmar':>7} {'Sortino':>7} {'DD%':>6} {'Ruin%':>6}  Params")
    print("-" * 120)
    for i, (cfg, sc) in enumerate(ranked[:n]):
        print(
            f"{i+1:>3}  {sc['score']:>6.1f} "
            f"${sc['med_final']:>6.2f} ${sc['p5_final']:>5.2f} "
            f"{sc['ev_per_trade']:>+7.4f} "
            f"{sc['calmar']:>7.2f} {sc['sortino']:>7.2f} "
            f"{sc['mean_dd']*100:>5.1f}% {sc['ruin_pct']:>5.1f}%  "
            f"hl={cfg.half_life:.0f} kf={cfg.kelly_fraction:.2f} "
            f"pr={cfg.prior_mode:20s} mp={cfg.min_price:.2f} "
            f"mt={cfg.max_trade_pct:.2f} pos={cfg.max_positions} "
            f"dd={cfg.drawdown_pause:.2f}"
        )


def print_prior_analysis(coarse_results: dict):
    """Analiza el impacto del prior mode en el score."""
    prior_scores = defaultdict(list)
    for cfg, sc in coarse_results.items():
        prior_scores[cfg.prior_mode].append(sc["score"])

    print("\n--- Impacto del Prior Mode ---")
    for mode, scores in sorted(prior_scores.items(), key=lambda x: -sum(x[1])/len(x[1])):
        avg = sum(scores) / len(scores)
        mx  = max(scores)
        print(f"  {mode:25s}  avg_score={avg:5.1f}  max_score={mx:5.1f}  n={len(scores)}")


def print_param_sensitivity(coarse_results: dict):
    """Muestra sensibilidad de cada parametro."""
    print("\n--- Sensibilidad de Parametros (avg score por valor) ---")
    for param, values in GRID.items():
        print(f"\n  {param}:")
        for val in values:
            scores = [sc["score"] for cfg, sc in coarse_results.items()
                      if getattr(cfg, param) == val]
            if scores:
                avg = sum(scores) / len(scores)
                bar = _bar(avg, 20, 70, 15)
                print(f"    {str(val):>8}  {bar}  {avg:.1f}")


# =============================================================================
# IMPLEMENTACION AUTOMATICA
# =============================================================================

def implement_winner(winner: Config, winner_score: dict):
    """Actualiza los archivos del bot con los parametros optimos."""
    changes = []

    # 1. kelly_engine.py — half_life
    ke = ROOT / "engine" / "modules" / "kelly_engine.py"
    if ke.exists():
        text = ke.read_text(encoding="utf-8")
        import re
        new_text = re.sub(
            r"_LOCKUP_HALF_DAYS\s*=\s*[\d.]+",
            f"_LOCKUP_HALF_DAYS  = {winner.half_life:.1f}",
            text
        )
        if new_text != text:
            ke.write_text(new_text, encoding="utf-8")
            changes.append(f"kelly_engine.py: _LOCKUP_HALF_DAYS = {winner.half_life:.1f}")

    # 2. .env — kelly_fraction
    env_file = ROOT / ".env"
    if env_file.exists():
        text = env_file.read_text(encoding="utf-8")
        new_text = re.sub(
            r"KELLY_FRACTION=[\d.]+",
            f"KELLY_FRACTION={winner.kelly_fraction:.2f}",
            text
        )
        if new_text != text:
            env_file.write_text(new_text, encoding="utf-8")
            changes.append(f".env: KELLY_FRACTION={winner.kelly_fraction:.2f}")

    # 3. copy_trader.py — prior mode, min_price, max_trade_usdc, capital rules
    ct = ROOT / "engine" / "modules" / "copy_trader.py"
    if ct.exists():
        text = ct.read_text(encoding="utf-8")

        # _MIN_COPY_PRICE
        new_text = re.sub(
            r"(_MIN_COPY_PRICE\s*=\s*)[\d.]+",
            f"\\g<1>{winner.min_price:.2f}",
            text
        )
        if new_text != text:
            changes.append(f"copy_trader.py: _MIN_COPY_PRICE = {winner.min_price:.2f}")
            text = new_text

        # max_trade_usdc — actualizar con max_trade_pct × bankroll
        new_max_trade = round(winner.max_trade_pct * BANKROLL_INIT, 2)
        new_text = re.sub(
            r'("max_trade_usdc"\s*:\s*)[\d.]+',
            f"\\g<1>{new_max_trade}",
            text
        )
        if new_text != text:
            changes.append(f"copy_trader.py: max_trade_usdc = {new_max_trade}")
            text = new_text

        # max_open_positions
        new_text = re.sub(
            r'("max_open_positions"\s*:\s*)\d+',
            f"\\g<1>{winner.max_positions}",
            text
        )
        if new_text != text:
            changes.append(f"copy_trader.py: max_open_positions = {winner.max_positions}")
            text = new_text

        # drawdown_pause
        new_text = re.sub(
            r'("drawdown_pause"\s*:\s*)[\d.]+',
            f"\\g<1>{winner.drawdown_pause:.2f}",
            text
        )
        if new_text != text:
            changes.append(f"copy_trader.py: drawdown_pause = {winner.drawdown_pause:.2f}")
            text = new_text

        # Actualizar prior mode en _estimate_p_win
        # Generar el bloque correcto segun el prior_mode ganador
        if winner.prior_mode == "bayesian_tight":
            new_block = '''    def _estimate_p_win(self, leader: dict, market_type: str, price: float) -> float:
        """
        Prior bayesiano tight — mas peso al historial (optimizado: kelly_optimize.py).
        Score: {score:.1f} | Calmar: {calmar:.2f} | EV/trade: {ev:+.4f}
        """.format(score=winner_score['score'], calmar=winner_score['calmar'],
                   ev=winner_score['ev_per_trade'])
        n    = self._journal.count(leader=leader["name"], market_type=market_type)
        wr   = self._journal.win_rate(leader=leader["name"], market_type=market_type, last_n=20)
        base = self._WR_PRIOR.get(market_type, 0.540)
        if n >= 10:
            return 0.65 * wr + 0.35 * price
        elif n >= 5:
            return 0.40 * wr + 0.40 * base + 0.20 * price
        else:
            return 0.65 * base + 0.35 * price'''
        elif winner.prior_mode == "bayesian_dynamic":
            new_block = '''    def _estimate_p_win(self, leader: dict, market_type: str, price: float) -> float:
        """
        Prior bayesiano dinamico — prior ponderado por confianza del precio.
        Optimizado: kelly_optimize.py score={score:.1f}.
        """.format(score=winner_score['score'])
        n    = self._journal.count(leader=leader["name"], market_type=market_type)
        wr   = self._journal.win_rate(leader=leader["name"], market_type=market_type, last_n=20)
        base = self._WR_PRIOR.get(market_type, 0.540)
        price_conf = max(0.0, min(1.0, abs(price - 0.50) / 0.40))
        if n >= 10:
            return 0.65 * wr + 0.20 * base + 0.15 * price
        elif n >= 5:
            return 0.30 * wr + 0.35 * base + 0.35 * price
        else:
            w_base  = 0.70 - 0.35 * price_conf
            w_price = 1.0 - w_base
            return max(0.15, min(0.95, w_base * base + w_price * price))'''
        else:
            new_block = None  # bayesian ya esta implementado, no tocar

        if new_block:
            # Reemplazar el metodo _estimate_p_win completo
            old_pattern = re.compile(
                r'    def _estimate_p_win\(self.*?(?=\n    def |\n    # )',
                re.DOTALL
            )
            m = old_pattern.search(text)
            if m:
                new_text = text[:m.start()] + new_block + "\n\n" + text[m.end():]
                changes.append(f"copy_trader.py: prior_mode actualizado a {winner.prior_mode}")
                text = new_text

        ct.write_text(text, encoding="utf-8")

    # 4. kelly_engine.py — max_fraction
    if ke.exists():
        text = ke.read_text(encoding="utf-8")
        new_text = re.sub(
            r'(kelly_max_fraction.*?:\s*)[\d.]+',
            f"\\g<1>{winner.max_trade_pct:.2f}",
            text
        )
        # Solo actualizar el comentario del RISK dict, no hay RISK en kelly_engine.py directamente

    return changes


# =============================================================================
# MAIN
# =============================================================================

def main():
    t0 = time.time()
    print(f"{'='*80}")
    print("POLYBOT — Optimizacion de Estrategias (Monte Carlo adaptativo)")
    print(f"Grid: {len(list(product(*GRID.values())))} combinaciones | "
          f"Muestra: 108 configs × {N_SIMS_COARSE} sims (coarse) + "
          f"top20 × {N_SIMS_FINE} sims (fine)")
    print(f"Bankroll: ${BANKROLL_INIT} | Stop: ${STOP_BALANCE} | Fee: {TAKER_FEE*100:.0f}%")
    print(f"{'='*80}")

    # ── Fase 1: Coarse scan ────────────────────────────────────────────────────
    print(f"\n[Fase 1] Coarse scan — 108 configs × {N_SIMS_COARSE} simulaciones...")
    configs = build_configs()
    coarse_results: dict[Config, dict] = {}

    for i, cfg in enumerate(configs):
        if (i+1) % 20 == 0 or i == 0:
            print(f"  {i+1}/{len(configs)} configs procesadas...")
        stats = run_mc(cfg, N_SIMS_COARSE, RANDOM_SEED)
        coarse_results[cfg] = score(stats)

    # Ordenar por score
    ranked_coarse = sorted(coarse_results.items(), key=lambda x: -x[1]["score"])
    print(f"  Completado en {time.time()-t0:.1f}s")

    # Analisis de sensibilidad
    print_prior_analysis(coarse_results)
    print_param_sensitivity(coarse_results)
    print_results_table(ranked_coarse, "[Fase 1] Top 20 configs (coarse)", n=20)

    # ── Fase 2: Fine scan sobre top 20 ────────────────────────────────────────
    print(f"\n[Fase 2] Fine scan — Top 20 configs × {N_SIMS_FINE} simulaciones...")
    top20 = [cfg for cfg, _ in ranked_coarse[:20]]
    fine_results: dict[Config, dict] = {}

    for i, cfg in enumerate(top20):
        stats = run_mc(cfg, N_SIMS_FINE, RANDOM_SEED + 1)
        fine_results[cfg] = score(stats)
        print(f"  {i+1}/20  score={fine_results[cfg]['score']:.1f}  "
              f"med=${fine_results[cfg]['med_final']:.2f}  "
              f"ev={fine_results[cfg]['ev_per_trade']:+.4f}")

    ranked_fine = sorted(fine_results.items(), key=lambda x: -x[1]["score"])
    print_results_table(ranked_fine, "[Fase 2] Top 20 configs (fine)", n=20)

    # ── Fase 3: Portfolio completo (copy + latency arb + whale) ───────────────
    print(f"\n[Fase 3] Portfolio simulation — top 5 configs con todas las estrategias...")
    portfolio_results: dict[Config, dict] = {}
    for cfg, _ in ranked_fine[:5]:
        stats = run_mc(cfg, N_SIMS_FINE, RANDOM_SEED + 2, include_arb=True)
        portfolio_results[cfg] = score(stats)
        sc = portfolio_results[cfg]
        print(f"  {cfg.prior_mode:25s} kf={cfg.kelly_fraction:.2f}  "
              f"med=${sc['med_final']:.2f}  ev={sc['ev_per_trade']:+.4f}  "
              f"score={sc['score']:.1f}")

    ranked_portfolio = sorted(portfolio_results.items(), key=lambda x: -x[1]["score"])
    print_results_table(ranked_portfolio, "[Fase 3] Portfolio completo (top 5)", n=5)

    # ── Ganador ────────────────────────────────────────────────────────────────
    # El ganador es el mejor en la fase fina (portfolio es bonus)
    winner_cfg, winner_sc = ranked_fine[0]

    print(f"\n{'='*80}")
    print("GANADOR")
    print(f"{'='*80}")
    print(f"  half_life:      {winner_cfg.half_life:.0f} dias")
    print(f"  kelly_fraction: {winner_cfg.kelly_fraction:.2f}")
    print(f"  prior_mode:     {winner_cfg.prior_mode}")
    print(f"  min_price:      {winner_cfg.min_price:.2f}")
    print(f"  max_trade_pct:  {winner_cfg.max_trade_pct:.2f}  (${winner_cfg.max_trade_pct*BANKROLL_INIT:.2f} USDC)")
    print(f"  max_positions:  {winner_cfg.max_positions}")
    print(f"  drawdown_pause: {winner_cfg.drawdown_pause:.2f}")
    print()
    print(f"  Score:          {winner_sc['score']:.2f}")
    print(f"  Balance mediano: ${winner_sc['med_final']:.2f}")
    print(f"  P5 balance:     ${winner_sc['p5_final']:.2f}  (peor 5% de escenarios)")
    print(f"  EV por trade:   ${winner_sc['ev_per_trade']:+.4f}")
    print(f"  Calmar ratio:   {winner_sc['calmar']:.3f}")
    print(f"  Sortino ratio:  {winner_sc['sortino']:.3f}")
    print(f"  Max DD P95:     {winner_sc['max_dd_p95']*100:.1f}%")
    print(f"  Riesgo de ruina:{winner_sc['ruin_pct']:.1f}%")

    # Comparar vs baseline (config actual del bot)
    baseline_cfg = configs[0]  # siempre el primero = baseline
    baseline_sc  = fine_results.get(baseline_cfg) or coarse_results.get(baseline_cfg, {})
    if baseline_sc:
        delta_med = winner_sc["med_final"] - baseline_sc.get("med_final", BANKROLL_INIT)
        delta_ev  = winner_sc["ev_per_trade"] - baseline_sc.get("ev_per_trade", 0)
        print(f"\n  vs config actual:")
        print(f"    Balance mediano: {delta_med:+.2f} USDC")
        print(f"    EV por trade:    {delta_ev:+.4f}")
        print(f"    Score:           {winner_sc['score'] - baseline_sc.get('score', 0):+.1f} puntos")

    # ── Guardar resultados ─────────────────────────────────────────────────────
    out = {
        "winner": {
            "params": asdict(winner_cfg),
            "metrics": winner_sc,
        },
        "top10_fine": [
            {"params": asdict(cfg), "metrics": sc}
            for cfg, sc in ranked_fine[:10]
        ],
        "baseline": {
            "params": asdict(baseline_cfg),
            "metrics": baseline_sc,
        },
        "prior_analysis": {
            mode: {
                "avg_score": round(sum(sc["score"] for cfg, sc in coarse_results.items()
                                       if cfg.prior_mode == mode) /
                                   max(sum(1 for cfg in coarse_results if cfg.prior_mode == mode), 1), 2),
                "avg_ev": round(sum(sc["ev_per_trade"] for cfg, sc in coarse_results.items()
                                    if cfg.prior_mode == mode) /
                                max(sum(1 for cfg in coarse_results if cfg.prior_mode == mode), 1), 5),
            }
            for mode in GRID["prior_mode"]
        },
        "generated_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "n_sims_coarse": N_SIMS_COARSE,
        "n_sims_fine":   N_SIMS_FINE,
    }

    out_path = ROOT / "logs" / "kelly_optimize_results.json"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\n  Resultados guardados: {out_path}")

    # ── Implementar ganador ────────────────────────────────────────────────────
    print(f"\n{'='*80}")
    print("Implementando configuracion optima...")
    changes = implement_winner(winner_cfg, winner_sc)
    if changes:
        for c in changes:
            print(f"  [OK] {c}")
    else:
        print("  (sin cambios — config actual ya es optima)")

    elapsed = time.time() - t0
    print(f"\n{'='*80}")
    print(f"Optimizacion completada en {elapsed:.1f}s")
    print(f"Ejecutar el engine para aplicar los cambios.")
    print(f"{'='*80}")


if __name__ == "__main__":
    main()
