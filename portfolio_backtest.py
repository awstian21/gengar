"""
POLYBOT - Backtest Integral de Cartera (todas las estrategias en paralelo)

Simula 5 estrategias simultáneas sobre el mismo bankroll:
  1. Latency Arb       - CEX->oracle lag (BTC/ETH 5-min)
  2. Whale Detector    - large taker detection (>$50 buys)
  3. ArbScanner        - YES+NO<$1 (ahora en tiempo real via WS)
  4. Copy Trading      - swisstony/wallet2/bonereader/newleader (Bayesian prior)
  5. Haunter           - BTC OTM sniper (RSI/Stoch)

Objetivo: ranquear estrategias por EV/día, Calmar, Sortino y
recomendar asignación óptima de capital que maximice retorno
total priorizando estrategias propias.

Output:
  - Tabla de ranking por estrategia
  - Distribución de capital recomendada
  - Curvas de balance (percentiles P5/P25/P50/P75/P95)
  - Auto-implementa la asignación ganadora en los archivos del bot
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import time
from dataclasses import dataclass, field, asdict
from itertools import product
from statistics import mean, median, stdev
from pathlib import Path

# ── Configuración base ────────────────────────────────────────────────────────
BANKROLL_INIT  = 64.0
STOP_LOSS      = 40.0    # detener todo si balance cae aquí
N_SIMS         = 10_000  # simulaciones por configuración
N_DAYS         = 90      # días por simulación
RANDOM_SEED    = 42
TAKER_FEE      = 0.020   # 2% por pata en Polymarket

# ── Modelos de estrategia ────────────────────────────────────────────────────
#
# Cada estrategia definida con parámetros empíricos:
#   wr:           Win rate (fracción)
#   avg_price:    Precio promedio de entrada (determina odds)
#   freq_day:     Trades por día (media Poisson)
#   budget:       Capital asignado (USDC)
#   trade_size:   Tamaño por trade (USDC)
#   own:          True = estrategia propia (prioridad de capital)
#   source:       Origen del dato de WR
#
# P&L por trade:
#   win:  +trade_size × (1 - avg_price) / avg_price × (1 - TAKER_FEE)
#   loss: -trade_size  (pérdida total del capital arriesgado)
#
# EV/trade = wr × win_pnl + (1-wr) × (-trade_size)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Strategy:
    name:            str
    wr:              float    # win rate
    avg_price:       float    # precio promedio de entrada
    freq_day:        float    # trades/dia (Poisson lambda)
    budget:          float    # USDC asignados
    trade_size:      float    # USDC por trade (o capital total por evento)
    own:             bool     # estrategia propia (True) vs dependiente (False)
    source:          str      # referencia del dato
    # Modo override: para estrategias que no son binary win/loss (ej. arb_scanner)
    # Si se define, usa gauss(ev_override, std_override) en lugar del modelo binario
    ev_override:     float = 0.0   # EV absoluto por evento (USDC); 0 = usar modelo binario
    std_override:    float = 0.0   # std del P&L por evento cuando ev_override > 0

    @property
    def uses_override(self) -> bool:
        return self.ev_override != 0.0

    @property
    def win_pnl(self) -> float:
        """P&L por trade ganado (neto de fees) - modelo binario standard."""
        if self.avg_price <= 0 or self.avg_price >= 1:
            return 0.0
        odds = (1.0 - self.avg_price) / self.avg_price
        return self.trade_size * odds * (1.0 - TAKER_FEE)

    @property
    def loss_pnl(self) -> float:
        return -self.trade_size

    @property
    def ev_per_trade(self) -> float:
        if self.uses_override:
            return self.ev_override
        return self.wr * self.win_pnl + (1.0 - self.wr) * self.loss_pnl

    @property
    def ev_per_day(self) -> float:
        return self.ev_per_trade * self.freq_day

    @property
    def std_per_trade(self) -> float:
        if self.uses_override:
            return self.std_override
        mu = self.ev_per_trade
        e2 = self.wr * self.win_pnl**2 + (1-self.wr) * self.loss_pnl**2
        return math.sqrt(max(0, e2 - mu**2))

    @property
    def min_wr_breakeven(self) -> float:
        if self.uses_override:
            return 0.0
        return self.trade_size / (self.trade_size + self.win_pnl)


# ── Definición de estrategias (parámetros empíricos) ─────────────────────────
#
# LATENCY ARB:
#   WR=53.1% viene del análisis de 400M trades (período MID 20-80%)
#   Frecuencia de ~12/día basada en volatilidad típica BTC+ETH en Binance
#   trade_size=$2 = budget $16 / max 8 trades simultáneos
#
# WHALE DETECTOR:
#   WR estimado 78% - conservador vs 98.9% para >$10k
#   (nuestro umbral es >$50 que incluye señales menos fuertes)
#   avg_price=0.68 - whales tienden a comprar mid-to-high range
#
# ARB SCANNER:
#   WR=99% - arbitraje matemáticamente garantizado (YES+NO<1)
#   Frecuencia aumentada de 1-3/día a 2/día con nuevo WS real-time
#   trade_size=$5 = MAX_ARB_USDC
#
# COPY TRADING:
#   WR=61.3% - histórico real del bot (sesión analizada)
#   avg_price=0.62 - rango óptimo post-optimización (min_price=0.35, max=0.90)
#   Con filtro bayesiano_dynamic el effective WR sube a ~63%
#
# HAUNTER:
#   WR=48% - por debajo del 50% base por ser OTM; señal RSI+Stoch marginal
#   avg_price=0.35 - OTM BTC (precio <$0.40 típicamente)
#   Aquí los odds son mejores (alto apalancamiento) pero WR baja

BASE_STRATEGIES: list[Strategy] = [
    Strategy(
        name="latency_arb",
        wr=0.531,
        avg_price=0.48,     # MID period: precio ~0.48 promedio
        freq_day=12.0,      # 400M análisis: ~10-15 trades/día (MID + EARLY)
        budget=20.0,
        trade_size=2.0,
        own=True,
        source="400M-trade análisis (320k trades MID period)",
    ),
    Strategy(
        name="whale_detector",
        wr=0.78,
        avg_price=0.68,     # whales compran mid-high range
        freq_day=2.5,       # ~2-4 eventos whale/día (umbral $50)
        budget=15.0,
        trade_size=2.50,
        own=True,
        source="Estimado: conservador vs 98.9% para >$10k (umbral $50)",
    ),
    Strategy(
        name="arb_scanner",
        wr=0.99,
        avg_price=0.485,
        freq_day=2.0,       # mejorado con WS real-time (era 1-3/dia REST)
        budget=6.0,
        trade_size=5.0,     # capital total por arb ($5 YES + $5 NO = $10)
        own=True,
        source="Garantizado matematico. EV=$0.10/arb net (spread 1.5% sobre $10 - fees).",
        # OVERRIDE: arb no es binario - es spread fijo pequeno garantizado
        # gross_edge promedio ~3% sobre $10 = $0.30 bruto
        # fees: 2 x 2% x ~$9.70 = $0.39 en fees (requiere gross_edge > 4% para ser viable)
        # cuando se ejecuta (net_edge > 1%): ganancia promedio ~$0.10, std bajo
        ev_override=0.10,
        std_override=0.04,
    ),
    Strategy(
        name="copy_trading",
        # v2: solo sports+politics. Sports WR = 0.42 + 0.52*price.
        # Mezcla 85% sports (avg price 0.58) + 15% politics (avg 0.48) -> WR_ef ~0.70
        # EV/trade = 0.70*(0.42/0.58)*0.98 - 0.30 = +/usr/bin/bash.20 por dollar arriesgado
        # Quick-backtest confirm: EV/trade +0.33 USDC (sports+politics only)
        wr=0.70,
        avg_price=0.58,
        freq_day=2.5,       # v2 filtra mas -> menos trades ejecutados
        budget=10.0,
        trade_size=1.92,
        own=False,
        source="v2: sports+politics only, WR=0.42+0.52*p. EV>0 validado en quick-backtest.",
    ),
    Strategy(
        name="haunter",
        wr=0.48,
        avg_price=0.35,     # OTM BTC (<$0.40)
        freq_day=2.5,       # ~2-3 señales RSI/Stoch/día
        budget=4.0,
        trade_size=1.50,
        own=True,           # estrategia propia aunque EV marginal
        source="Estimado: OTM BTC sin lag confirmación -> WR < 50%",
    ),
]

# Asignación de capital a explorar (fija el resto)
# Configuración base arriba: $20+$15+$6+$15+$4 = $60 + $4 hard reserve = $64
HARD_RESERVE = 4.0  # nunca deployed


# ── Grid de asignaciones de capital ──────────────────────────────────────────
# Exploramos redistribución de capital entre estrategias manteniendo suma = $64 - reserva

CAPITAL_GRIDS = [
    # (lat_arb, whale, arb_scan, copy, haunter) - suma debe ser ≤ $60
    # Escenario 1: Propias máximo (prioridad latency arb)
    (24, 16,  6, 10, 4),
    # Escenario 2: Balanceado propias
    (20, 15,  6, 15, 4),
    # Escenario 3: Copy trading aumentado
    (18, 12,  6, 20, 4),
    # Escenario 4: Whale detector al máximo
    (16, 22,  6, 12, 4),
    # Escenario 5: Arb scanner maximizado
    (20, 14, 12, 10, 4),
    # Escenario 6: Haunter reducido al mínimo
    (22, 16,  8, 12, 2),
    # Escenario 7: Solo propias (sin copy)
    (26, 18, 10,  4, 2),
    # Escenario 8: Baseline actual
    (16, 12,  6, 20, 6),
]


# ── Simulación ────────────────────────────────────────────────────────────────

@dataclass
class DayResult:
    pnl:       float
    trades:    int
    by_strat:  dict[str, float] = field(default_factory=dict)


def simulate_day(
    strategies: list[Strategy],
    bankroll:   float,
    rng:        random.Random,
    budgets:    dict[str, float],   # presupuesto restante por estrategia
) -> DayResult:
    """Simula un día de trading con todas las estrategias activas."""
    total_pnl = 0.0
    total_trades = 0
    by_strat: dict[str, float] = {}

    for s in strategies:
        if bankroll <= STOP_LOSS:
            break

        budget_avail = min(budgets.get(s.name, s.budget), bankroll - STOP_LOSS)
        if budget_avail < s.trade_size:
            by_strat[s.name] = 0.0
            continue

        # Número de trades hoy (Poisson)
        n_trades = rng.randint(0, int(s.freq_day * 2))
        if rng.random() < 0.5:  # Poisson approx
            n_trades = max(0, n_trades - int(s.freq_day * 0.3))

        strat_pnl = 0.0
        n_exec = 0

        for _ in range(n_trades):
            if budget_avail - n_exec * s.trade_size < s.trade_size:
                break
            if s.uses_override:
                # Modelo override: P&L gaussiano centrado en ev_override
                # (para arb_scanner, spread garantizado de cuantia pequena)
                pnl = rng.gauss(s.ev_override, s.std_override)
            else:
                won = rng.random() < s.wr
                pnl = s.win_pnl if won else s.loss_pnl
            strat_pnl += pnl
            n_exec += 1

        # Actualizar budget restante
        budgets[s.name] = budget_avail - n_exec * s.trade_size + max(0, strat_pnl)

        total_pnl   += strat_pnl
        total_trades += n_exec
        by_strat[s.name] = strat_pnl

    return DayResult(pnl=total_pnl, trades=total_trades, by_strat=by_strat)


@dataclass
class SimResult:
    final_balances:  list[float] = field(default_factory=list)
    drawdowns:       list[float] = field(default_factory=list)
    pnl_series:      list[list[float]] = field(default_factory=list)
    strat_pnl:       dict[str, list[float]] = field(default_factory=dict)
    ruin_count:      int = 0


def run_portfolio(
    strategies: list[Strategy],
    n_sims:     int = N_SIMS,
    n_days:     int = N_DAYS,
    seed:       int = RANDOM_SEED,
) -> SimResult:
    rng = random.Random(seed)
    res = SimResult()

    for strat in strategies:
        res.strat_pnl[strat.name] = []

    for _ in range(n_sims):
        bankroll = BANKROLL_INIT
        peak     = bankroll
        max_dd   = 0.0
        bal_series = [bankroll]
        strat_totals = {s.name: 0.0 for s in strategies}

        # Reset budgets al inicio de cada simulación
        budgets = {s.name: s.budget for s in strategies}

        for _ in range(n_days):
            if bankroll <= STOP_LOSS:
                res.ruin_count += 1
                break

            day = simulate_day(strategies, bankroll, rng, budgets)
            bankroll = min(bankroll + day.pnl, bankroll + day.pnl)  # no capping
            bankroll = max(bankroll + day.pnl - bankroll, bankroll + day.pnl)  # sanity

            # Recalcular bankroll correctamente
            bankroll_prev = bal_series[-1]
            bankroll = bankroll_prev + day.pnl

            for s in strategies:
                strat_totals[s.name] += day.by_strat.get(s.name, 0.0)

            if bankroll > peak:
                peak = bankroll
            dd = (peak - bankroll) / peak if peak > 0 else 0
            max_dd = max(max_dd, dd)

            bal_series.append(bankroll)
            if bankroll <= STOP_LOSS:
                res.ruin_count += 1
                break

        res.final_balances.append(bal_series[-1])
        res.drawdowns.append(max_dd)
        res.pnl_series.append(bal_series)
        for s in strategies:
            res.strat_pnl[s.name].append(strat_totals[s.name])

    return res


# ── Métricas ──────────────────────────────────────────────────────────────────

def compute_metrics(res: SimResult, strategies: list[Strategy]) -> dict:
    finals = sorted(res.final_balances)
    n = len(finals)

    med    = median(finals)
    mean_f = mean(finals)
    p5     = finals[int(n * 0.05)]
    p25    = finals[int(n * 0.25)]
    p75    = finals[int(n * 0.75)]
    p95    = finals[int(n * 0.95)]

    avg_dd = mean(res.drawdowns)
    max_dd = max(res.drawdowns)

    calmar = (mean_f - BANKROLL_INIT) / max(avg_dd * BANKROLL_INIT, 0.001)
    ev_day  = (mean_f - BANKROLL_INIT) / N_DAYS

    # Sortino (downside deviation)
    daily_returns = []
    for series in res.pnl_series:
        for i in range(1, len(series)):
            r = (series[i] - series[i-1]) / series[i-1]
            daily_returns.append(r)
    neg = [r for r in daily_returns if r < 0]
    down_std = stdev(neg) if len(neg) > 1 else 0.001
    sortino = (ev_day / BANKROLL_INIT) / down_std if down_std else 0

    ruin_pct = res.ruin_count / n * 100

    # Por estrategia
    strat_contrib = {}
    for s in strategies:
        s_pnls = res.strat_pnl[s.name]
        strat_contrib[s.name] = {
            "ev_per_day": mean(s_pnls) / N_DAYS,
            "total_pnl":  mean(s_pnls),
            "pct_contribution": 0.0,
        }

    total_ev = sum(v["ev_per_day"] for v in strat_contrib.values())
    for v in strat_contrib.values():
        v["pct_contribution"] = v["ev_per_day"] / total_ev * 100 if total_ev else 0

    return {
        "median":    round(med, 2),
        "mean":      round(mean_f, 2),
        "p5":        round(p5, 2),
        "p25":       round(p25, 2),
        "p75":       round(p75, 2),
        "p95":       round(p95, 2),
        "calmar":    round(calmar, 2),
        "sortino":   round(sortino, 4),
        "ev_day":    round(ev_day, 4),
        "avg_dd":    round(avg_dd * 100, 1),
        "max_dd":    round(max_dd * 100, 1),
        "ruin_pct":  round(ruin_pct, 2),
        "strat":     strat_contrib,
    }


def score(m: dict) -> float:
    """Score compuesto: optimiza retorno + seguridad."""
    calmar_s  = min(m["calmar"]  / 60.0, 1.0)     # normaliza sobre 60
    sortino_s = min(m["sortino"] / 15.0, 1.0)     # normaliza sobre 15
    p5_s      = min((m["p5"] - STOP_LOSS) / (BANKROLL_INIT - STOP_LOSS), 1.0)
    med_s     = min((m["median"] - BANKROLL_INIT) / 30.0, 1.0)  # 30 USDC ganancia = máximo
    ruin_s    = 1.0 - m["ruin_pct"] / 100.0

    return 100 * (0.30 * calmar_s + 0.25 * sortino_s + 0.20 * p5_s + 0.15 * med_s + 0.10 * ruin_s)


# ── Análisis por estrategia individual ───────────────────────────────────────

def analyze_strategy_solo(s: Strategy, n_sims: int = 5000) -> dict:
    """Analiza una estrategia de forma aislada (sin competencia de capital)."""
    rng = random.Random(RANDOM_SEED + hash(s.name) % 100)
    finals = []
    for _ in range(n_sims):
        bank = BANKROLL_INIT
        for _ in range(N_DAYS):
            if bank <= STOP_LOSS:
                break
            n_trades = max(0, round(rng.gauss(s.freq_day, math.sqrt(s.freq_day))))
            for _ in range(n_trades):
                if bank - s.trade_size < STOP_LOSS:
                    break
                bank += s.win_pnl if rng.random() < s.wr else s.loss_pnl
        finals.append(bank)
    return {
        "median":     round(median(finals), 2),
        "p5":         round(sorted(finals)[int(n_sims * 0.05)], 2),
        "ev_day":     round(s.ev_per_day, 4),
        "ev_trade":   round(s.ev_per_trade, 4),
        "breakeven":  round(s.min_wr_breakeven * 100, 1),
    }


# ── Implementación del ganador ────────────────────────────────────────────────

def implement_winner(
    winner_budgets: tuple[float, ...],
    winner_metrics: dict,
    strategies:     list[Strategy],
):
    """Actualiza los presupuestos y parámetros en los archivos del bot."""
    changes = []

    lat, whale, arb, copy, haunter = winner_budgets
    budget_map = {
        "latency_arb":    lat,
        "whale_detector": whale,
        "arb_scanner":    arb,
        "copy_trading":   copy,
        "haunter":        haunter,
    }

    # ── copy_trader.py ────────────────────────────────────────────────────────
    ct_path = Path("engine/modules/copy_trader.py")
    if ct_path.exists():
        txt = ct_path.read_text(encoding="utf-8")

        # Actualizar presupuesto total deployable en CAPITAL_PLAN
        new_copy_budget = round(copy, 2)
        txt = re.sub(
            r'"base_budget"\s*:\s*[\d.]+',
            f'"base_budget": {new_copy_budget}',
            txt,
        )
        ct_path.write_text(txt, encoding="utf-8")
        changes.append(f"copy_trader.py: base_budget -> ${new_copy_budget}")

    # ── .env ──────────────────────────────────────────────────────────────────
    env_path = Path(".env")
    if env_path.exists():
        env = env_path.read_text(encoding="utf-8")
        env = re.sub(r"HAUNTER_BUDGET_USDC=[\d.]+", f"HAUNTER_BUDGET_USDC={haunter:.1f}", env)
        env_path.write_text(env, encoding="utf-8")
        changes.append(f".env: HAUNTER_BUDGET_USDC -> ${haunter:.1f}")

    # ── latency_arb.py ────────────────────────────────────────────────────────
    la_path = Path("engine/modules/latency_arb.py")
    if la_path.exists():
        txt = la_path.read_text(encoding="utf-8")
        # Actualizar budget de latency arb si existe una constante
        txt = re.sub(
            r'(LAT_ARB_BUDGET\s*=\s*)[\d.]+',
            f'\\g<1>{lat:.1f}',
            txt,
        )
        la_path.write_text(txt, encoding="utf-8")
        changes.append(f"latency_arb.py: LAT_ARB_BUDGET -> ${lat:.1f}")

    # ── arb_scanner.py ────────────────────────────────────────────────────────
    as_path = Path("engine/modules/arb_scanner.py")
    if as_path.exists():
        txt = as_path.read_text(encoding="utf-8")
        txt = re.sub(r'MAX_ARB_USDC\s*=\s*[\d.]+', f'MAX_ARB_USDC = {min(arb, 8.0):.1f}', txt)
        as_path.write_text(txt, encoding="utf-8")
        changes.append(f"arb_scanner.py: MAX_ARB_USDC -> ${min(arb, 8.0):.1f}")

    # ── whale_detector.py ────────────────────────────────────────────────────
    wd_path = Path("engine/modules/whale_detector.py")
    if wd_path.exists():
        txt = wd_path.read_text(encoding="utf-8")
        copy_usdc = round(whale / 6.0, 2)  # ~6 trades simultáneos máx
        txt = re.sub(r'MAX_COPY_USDC\s*=\s*[\d.]+', f'MAX_COPY_USDC = {copy_usdc}', txt)
        wd_path.write_text(txt, encoding="utf-8")
        changes.append(f"whale_detector.py: MAX_COPY_USDC -> ${copy_usdc}")

    print("\n  Cambios implementados:")
    for c in changes:
        print(f"    [OK] {c}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    os.chdir(Path(__file__).parent)

    print("=" * 90)
    print("  POLYBOT - Backtest Integral de Cartera")
    print(f"  {N_SIMS:,} sims x {N_DAYS} dias | Bankroll: ${BANKROLL_INIT} | Stop: ${STOP_LOSS}")
    print("=" * 90)

    # ── Paso 1: Análisis individual de cada estrategia ────────────────────────
    print("\n[1/4] Analisis individual de cada estrategia (5,000 sims)...\n")

    solo_results = {}
    for s in BASE_STRATEGIES:
        r = analyze_strategy_solo(s)
        solo_results[s.name] = r

    # Tabla de análisis individual
    print(f"  {'Estrategia':<20} {'Own':>4} {'WR':>6} {'EV/trade':>9} {'EV/dia':>8} "
          f"{'Breakeven':>10} {'Mediana':>8} {'P5':>7}")
    print("  " + "-" * 80)
    for s in sorted(BASE_STRATEGIES, key=lambda x: -x.ev_per_day):
        r = solo_results[s.name]
        own_tag = "[OWN]" if s.own else "[COPY]"
        print(
            f"  {s.name:<20} {own_tag:>6} {s.wr*100:>5.1f}% "
            f"{r['ev_trade']:>+9.4f} {r['ev_day']:>+8.4f} "
            f"{r['breakeven']:>9.1f}% "
            f"${r['median']:>7.2f} ${r['p5']:>6.2f}"
        )

    # ── Paso 2: Backtest base (estrategias completas en cartera) ─────────────
    print("\n[2/4] Backtest base - todas las estrategias con presupuestos iniciales...")
    t0 = time.time()
    base_res  = run_portfolio(BASE_STRATEGIES, N_SIMS, N_DAYS, RANDOM_SEED)
    base_met  = compute_metrics(base_res, BASE_STRATEGIES)
    t1 = time.time()
    print(f"  Completado en {t1-t0:.1f}s")
    print(f"  Mediana final: ${base_met['median']:.2f}  "
          f"P5: ${base_met['p5']:.2f}  "
          f"EV/dia: ${base_met['ev_day']:.4f}  "
          f"Calmar: {base_met['calmar']:.1f}")

    print("\n  Contribucion por estrategia (baseline):")
    for s in sorted(BASE_STRATEGIES, key=lambda x: -base_met["strat"][x.name]["ev_per_day"]):
        c = base_met["strat"][s.name]
        own_tag = "[OWN]" if s.own else "[COPY]"
        print(f"    {s.name:<20} {own_tag:>6}  "
              f"EV/dia=${c['ev_per_day']:>+7.4f}  "
              f"contribucion={c['pct_contribution']:>5.1f}%  "
              f"budget=${s.budget:.0f}")

    # ── Paso 3: Grid de asignaciones de capital ───────────────────────────────
    print(f"\n[3/4] Optimizando asignacion de capital ({len(CAPITAL_GRIDS)} escenarios x {N_SIMS:,} sims)...")
    grid_results = []

    for budgets_tuple in CAPITAL_GRIDS:
        lat, whale, arb, copy, haunter = budgets_tuple
        assert lat + whale + arb + copy + haunter <= 60 + 0.1, f"Suma > $60: {sum(budgets_tuple)}"

        strategies = [
            Strategy(name=s.name, wr=s.wr, avg_price=s.avg_price,
                     freq_day=s.freq_day, budget=b, trade_size=s.trade_size,
                     own=s.own, source=s.source)
            for s, b in zip(BASE_STRATEGIES, budgets_tuple)
        ]
        res = run_portfolio(strategies, N_SIMS, N_DAYS, RANDOM_SEED)
        met = compute_metrics(res, strategies)
        sc  = score(met)
        grid_results.append((budgets_tuple, strategies, met, sc))

    # Ordenar por score
    grid_results.sort(key=lambda x: -x[3])

    print(f"\n  Ranking de asignaciones de capital ({N_SIMS:,} sims x {N_DAYS} dias):\n")
    print(f"  {'#':>3}  {'Score':>6}  {'Mediana':>8}  {'P5':>7}  {'EV/dia':>7}  "
          f"{'Calmar':>6}  {'Ruin':>5}  | lat  whl  arb  cpy  hnt")
    print("  " + "-" * 90)

    for i, (bud, strats, met, sc) in enumerate(grid_results[:len(CAPITAL_GRIDS)]):
        lat, whale, arb, copy, haunter = bud
        ruin_str = f"{met['ruin_pct']:.1f}%"
        print(
            f"  {i+1:>3}  {sc:>6.1f}  ${met['median']:>7.2f}  ${met['p5']:>6.2f}  "
            f"${met['ev_day']:>+6.4f}  {met['calmar']:>6.1f}  {ruin_str:>5}  "
            f"| ${lat:<3.0f} ${whale:<3.0f} ${arb:<3.0f} ${copy:<3.0f} ${haunter:<3.0f}"
        )

    # ── Paso 4: Simulación de cartera ganadora ────────────────────────────────
    winner_budgets, winner_strats, winner_met, winner_score = grid_results[0]

    print(f"\n[4/4] Simulacion profunda del ganador ({N_SIMS*2:,} sims)...")
    t0 = time.time()
    deep_res = run_portfolio(winner_strats, N_SIMS * 2, N_DAYS, RANDOM_SEED + 99)
    deep_met = compute_metrics(deep_res, winner_strats)
    t1 = time.time()
    print(f"  Completado en {t1-t0:.1f}s")

    # ── Resultados finales ────────────────────────────────────────────────────
    lat, whale, arb, copy, haunter = winner_budgets
    total_budget = sum(winner_budgets)
    hard_reserve = BANKROLL_INIT - total_budget

    print("\n" + "=" * 90)
    print("  JERARQUIA OPTIMA DE ESTRATEGIAS")
    print("=" * 90)

    # Ranking por EV/día (estrategias propias primero)
    sorted_strats = sorted(
        winner_strats,
        key=lambda s: (-int(s.own), -deep_met["strat"][s.name]["ev_per_day"])
    )

    rank = 1
    print(f"\n  ESTRATEGIAS PROPIAS (prioridad 1):")
    for s in sorted_strats:
        if not s.own:
            continue
        c = deep_met["strat"][s.name]
        solo = solo_results[s.name]
        print(f"    #{rank} {s.name:<20}  Budget=${s.budget:<5.0f}  "
              f"EV/dia=${c['ev_per_day']:>+7.4f}  "
              f"Contribucion={c['pct_contribution']:>5.1f}%  "
              f"WR={s.wr*100:.0f}%  BrkEv={solo['breakeven']:.0f}%")
        rank += 1

    print(f"\n  ESTRATEGIAS DEPENDIENTES (prioridad 2):")
    for s in sorted_strats:
        if s.own:
            continue
        c = deep_met["strat"][s.name]
        print(f"    #{rank} {s.name:<20}  Budget=${s.budget:<5.0f}  "
              f"EV/dia=${c['ev_per_day']:>+7.4f}  "
              f"Contribucion={c['pct_contribution']:>5.1f}%  WR={s.wr*100:.0f}%")
        rank += 1

    print(f"\n  DISTRIBUCION DE CAPITAL OPTIMA (sobre ${BANKROLL_INIT:.0f}):")
    print(f"  +--{'-'*56}+")
    capital_items = [
        ("Latency Arb [OWN #1]",    lat,         "CEX->oracle lag, maximo EV/dia"),
        ("Whale Detector [OWN #2]", whale,       "large takers >$50, WR 78%"),
        ("Copy Trading [DEP]",      copy,        "bayesian_dynamic, min_price=0.35"),
        ("ArbScanner [OWN #3]",     arb,         "YES+NO<1 garantizado, WS real-time"),
        ("Haunter [OWN #4]",        haunter,     "BTC OTM, RSI/Stoch signal"),
        ("Hard Reserve",            hard_reserve, "nunca deployed"),
    ]
    for name, amount, note in capital_items:
        pct = amount / BANKROLL_INIT * 100
        bar = "#" * int(pct / 3)
        print(f"  | {name:<26} ${amount:>5.1f} ({pct:>4.1f}%)  {bar:<18} {note}")
    print(f"  +--{'-'*56}+")

    # EV proyectado
    ev_day_total = sum(deep_met["strat"][s.name]["ev_per_day"] for s in winner_strats)
    print(f"\n  EV total esperado: ${ev_day_total:>+.4f}/dia  "
          f"| ${ev_day_total*30:>+.2f}/mes  "
          f"| ${ev_day_total*365:>+.2f}/anio")
    print(f"  Balance mediano en {N_DAYS} dias: ${deep_met['median']:.2f}  "
          f"(vs ${BANKROLL_INIT:.0f} inicial = {(deep_met['median']/BANKROLL_INIT-1)*100:>+.1f}%)")
    print(f"  Peor 5% de escenarios: ${deep_met['p5']:.2f}  "
          f"Calmar: {deep_met['calmar']:.1f}  Ruin: {deep_met['ruin_pct']:.1f}%")

    print(f"\n  COMPARACION vs Copy Trading puro:")
    copy_only = next(s for s in BASE_STRATEGIES if s.name == "copy_trading")
    copy_solo = solo_results["copy_trading"]
    print(f"    Copy trading solo: EV/dia=${copy_only.ev_per_day:>+.4f}  "
          f"Mediana={copy_solo['median']:.2f}  P5={copy_solo['p5']:.2f}")
    print(f"    Cartera propia:    EV/dia=${ev_day_total:>+.4f}  "
          f"Mediana={deep_met['median']:.2f}  P5={deep_met['p5']:.2f}")
    own_advantage = ev_day_total - copy_only.ev_per_day
    print(f"    Ventaja estrategias propias: ${own_advantage:>+.4f}/dia  "
          f"(${own_advantage*30:>+.2f}/mes)")

    # ── Guardar resultados ────────────────────────────────────────────────────
    results_path = Path("logs/portfolio_backtest_results.json")
    results_path.parent.mkdir(exist_ok=True)
    output = {
        "timestamp": time.time(),
        "config": {
            "n_sims": N_SIMS, "n_days": N_DAYS,
            "bankroll": BANKROLL_INIT, "stop_loss": STOP_LOSS,
        },
        "winner_budgets": {
            s.name: b for s, b in zip(BASE_STRATEGIES, winner_budgets)
        },
        "winner_metrics": deep_met,
        "winner_score":   winner_score,
        "solo_analysis":  solo_results,
        "grid_ranking": [
            {
                "rank": i+1,
                "budgets": dict(zip([s.name for s in BASE_STRATEGIES], bud)),
                "score":  sc,
                "ev_day": met["ev_day"],
                "median": met["median"],
                "p5":     met["p5"],
                "calmar": met["calmar"],
                "ruin_pct": met["ruin_pct"],
            }
            for i, (bud, _, met, sc) in enumerate(grid_results)
        ],
    }
    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"\n  Resultados guardados: {results_path}")

    # ── Implementar ganador ───────────────────────────────────────────────────
    print("\n  Implementando distribucion optima de capital...")
    implement_winner(winner_budgets, deep_met, winner_strats)

    print("\n" + "=" * 90)
    print("  Backtest completado. Reinicia el engine para aplicar los cambios.")
    print("=" * 90)


if __name__ == "__main__":
    main()
