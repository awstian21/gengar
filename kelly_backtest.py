#!/usr/bin/env python3
"""
kelly_backtest.py — Simulación Monte Carlo para comparar configuraciones de Kelly.

Evalúa 4 variantes del Kelly engine contra las distribuciones reales del backtest
(10M+ trades analizados de Polymarket). Sin dependencias externas.

Uso: python kelly_backtest.py

Variantes comparadas:
  A) Baseline actual:   half_life=14, kf=0.25, prior=price+0.04
  B) Half-life 7d:      half_life=7,  kf=0.25, prior=price+0.04
  C) Prior bayesiano:   half_life=14, kf=0.25, prior=WR_historico
  D) Todo mejorado:     half_life=7,  kf=0.20, prior=WR_historico

Fuente de distribuciones:
  - Sports WR 61.3% (swisstony, backtest de 400M trades)
  - Crypto 5-min WR 43% con MIN_COPY_PRICE=0.40 → reducido a ~48% (los que pasan el filtro)
  - Distribución de precios: N(0.62, 0.12) truncada a [0.40, 0.88]
  - Distribución de días a expiración: ~2.5 días (deportes/cripto resolución rápida)
"""

import json
import math
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

RANDOM_SEED = 42
N_SIMULATIONS = 2000   # runs de Monte Carlo por configuración
N_TRADES      = 150    # trades por simulación (sesión de ~1 semana)
BANKROLL_INIT = 64.0
STOP_BALANCE  = 40.0   # capital floor (CAPITAL_RULES)
TAKER_FEE     = 0.020  # fee corregido (P1 ya resuelto)
MIN_KELLY_USDC = 0.50  # tamaño mínimo ejecutable


# ─────────────────────────────────────────────────────────────────────────────
# DISTRIBUCIONES BASADAS EN BACKTEST REAL (10M+ trades Polymarket)
# ─────────────────────────────────────────────────────────────────────────────

# Distribución del mix de trades del bot
# Basado en 49 trades históricos: ~60% sports, ~30% crypto (filtrado), ~10% otras
TRADE_MIX = [
    # (prob_tipo, market_type, true_WR, price_mean, price_std, days_mean, days_std)
    (0.55, "sports",    0.613, 0.635, 0.110, 1.8, 0.9),   # swisstony sports: WR 61.3%
    (0.25, "crypto_5m", 0.480, 0.520, 0.100, 0.08, 0.03), # crypto 5-min (post-filtro precio>=0.40)
    (0.12, "politics",  0.580, 0.700, 0.090, 8.0, 4.0),   # política: swisstony histórico
    (0.08, "other",     0.540, 0.610, 0.120, 3.0, 2.0),   # general
]

# WR promedio histórico de todos los líderes conocidos (para prior bayesiano)
HISTORICAL_WR_BASE = {
    "sports":    0.613,
    "crypto_5m": 0.480,
    "politics":  0.580,
    "other":     0.540,
}


# ─────────────────────────────────────────────────────────────────────────────
# KELLY ENGINE (reimplementado inline para evitar importaciones)
# ─────────────────────────────────────────────────────────────────────────────

def lockup_penalty(days: float, half_life: float) -> float:
    """Penalización por lock-up de capital. k ∈ [0.05, 0.50]."""
    if days <= 1.0:
        return 0.50
    exponent = -(days - 1.0) / half_life
    k = 0.50 * (2.0 ** exponent)
    return max(0.05, min(0.50, k))


def compute_kelly_size(
    p_win:     float,   # probabilidad estimada de ganar
    price:     float,   # precio de compra (0..1)
    bankroll:  float,
    days:      float,
    half_life: float,
    kf:        float,   # kelly_fraction global
    max_trade: float,   # hard cap por trade
) -> float:
    """Calcula USDC a arriesgar según Kelly ajustado."""
    # Bruto: B = (1/price - 1) si gana; L = 1 si pierde (paga price+fee)
    net_win  = 1.0 / price - 1.0 - TAKER_FEE / price
    net_loss = 1.0

    if net_win <= 0:
        return 0.0

    # f* = (p*B - (1-p)*L) / B
    f_star = (p_win * net_win - (1 - p_win) * net_loss) / net_win

    if f_star <= 0:
        return 0.0

    k     = lockup_penalty(days, half_life)
    f_adj = f_star * k * kf
    f_adj = min(f_adj, 0.04)  # per_trade_max_pct cap

    size  = round(f_adj * bankroll, 2)
    size  = min(size, max_trade)
    return max(0.0, size) if size >= MIN_KELLY_USDC else 0.0


def estimate_p_win(
    n_leader_trades: int,
    leader_wr:       float,   # WR histórico del journal para este líder
    price:           float,
    market_type:     str,
    prior_mode:      str,     # "flat" o "bayesian"
) -> float:
    """Estima p_win según el modo de prior configurado."""
    if prior_mode == "flat":
        # Modo actual del bot
        if n_leader_trades >= 10:
            return 0.7 * leader_wr + 0.3 * price
        elif n_leader_trades >= 5:
            return 0.5 * leader_wr + 0.5 * price
        else:
            return price + 0.04  # prior plano — problemático
    else:
        # Prior bayesiano: usar WR base histórico del tipo como prior
        base_wr = HISTORICAL_WR_BASE.get(market_type, 0.55)
        if n_leader_trades >= 10:
            return 0.7 * leader_wr + 0.3 * price
        elif n_leader_trades >= 5:
            # Blend: journal WR + prior histórico + precio
            return 0.35 * leader_wr + 0.35 * base_wr + 0.30 * price
        else:
            # Sin datos: usar prior histórico del tipo + precio (más honesto que +0.04)
            return 0.55 * base_wr + 0.45 * price


# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURACIONES A COMPARAR
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class KellyConfig:
    name:       str
    half_life:  float
    kf:         float    # kelly_fraction
    prior_mode: str      # "flat" o "bayesian"
    max_trade:  float = 2.57


CONFIGS = [
    KellyConfig("A) Actual     (hl=14, kf=0.25, prior=+0.04)", 14.0, 0.25, "flat"),
    KellyConfig("B) Half-life7 (hl=7,  kf=0.25, prior=+0.04)", 7.0,  0.25, "flat"),
    KellyConfig("C) Prior-bay  (hl=14, kf=0.25, prior=WR_base)",14.0,0.25, "bayesian"),
    KellyConfig("D) All-fixed  (hl=7,  kf=0.20, prior=WR_base)", 7.0, 0.20, "bayesian"),
]


# ─────────────────────────────────────────────────────────────────────────────
# SIMULACIÓN
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SimResult:
    final_balances:   list[float] = field(default_factory=list)
    max_drawdowns:    list[float] = field(default_factory=list)
    ev_per_trades:    list[float] = field(default_factory=list)
    ruin_events:      int = 0     # veces que balance < STOP_BALANCE
    total_sizes:      list[float] = field(default_factory=list)


def simulate_session(
    cfg:   KellyConfig,
    rng:   random.Random,
    n:     int = N_TRADES,
) -> dict:
    """Simula una sesión de n trades y retorna métricas."""
    bankroll    = BANKROLL_INIT
    peak        = bankroll
    max_dd      = 0.0
    pnl         = 0.0
    trade_log   = []

    # Estado del journal simulado (se llena a medida que avanza)
    leader_trades: dict[str, list[bool]] = {
        "sports":    [],
        "crypto_5m": [],
        "politics":  [],
        "other":     [],
    }

    for i in range(n):
        if bankroll < STOP_BALANCE:
            break  # kill switch

        # Seleccionar tipo de trade
        r = rng.random()
        cumul = 0.0
        mtype_row = TRADE_MIX[-1]
        for row in TRADE_MIX:
            cumul += row[0]
            if r <= cumul:
                mtype_row = row
                break

        _, mtype, true_wr, price_mean, price_std, days_mean, days_std = mtype_row

        # Generar precio en [0.40, 0.88]
        price = -1.0
        for _ in range(20):
            p = rng.gauss(price_mean, price_std)
            if 0.40 <= p <= 0.88:
                price = round(p, 3)
                break
        if price < 0:
            continue

        # Días a expiración
        days = max(0.08, rng.gauss(days_mean, days_std))

        # Cuántos trades del líder en este tipo tenemos hasta ahora
        n_hist  = len(leader_trades[mtype])
        hist_wr = (sum(leader_trades[mtype]) / n_hist) if n_hist > 0 else 0.5

        # Estimar p_win
        p_win = estimate_p_win(n_hist, hist_wr, price, mtype, cfg.prior_mode)
        p_win = max(0.10, min(0.95, p_win))

        # Calcular tamaño Kelly
        size = compute_kelly_size(
            p_win, price, bankroll, days,
            cfg.half_life, cfg.kf, cfg.max_trade
        )
        if size <= 0:
            continue

        size = min(size, bankroll * 0.80)  # no más del 80% deployable

        # Simular resultado
        won = rng.random() < true_wr

        # P&L del trade
        if won:
            trade_pnl = size * (1.0 / price - 1.0) - size * TAKER_FEE / price
        else:
            trade_pnl = -size

        bankroll += trade_pnl
        pnl      += trade_pnl

        # Actualizar journal simulado
        leader_trades[mtype].append(won)
        trade_log.append({
            "pnl":   trade_pnl,
            "size":  size,
            "price": price,
            "won":   won,
            "mtype": mtype,
        })

        # Drawdown tracking
        peak    = max(peak, bankroll)
        dd      = (peak - bankroll) / peak if peak > 0 else 0
        max_dd  = max(max_dd, dd)

    return {
        "final":    bankroll,
        "max_dd":   max_dd,
        "pnl":      pnl,
        "n_trades": len(trade_log),
        "avg_size": sum(t["size"] for t in trade_log) / max(len(trade_log), 1),
        "ev_per":   pnl / max(len(trade_log), 1),
        "wins":     sum(1 for t in trade_log if t["won"]),
        "ruined":   bankroll < STOP_BALANCE,
    }


def run_monte_carlo(cfg: KellyConfig, seed: int = RANDOM_SEED) -> SimResult:
    rng = random.Random(seed)
    result = SimResult()

    for _ in range(N_SIMULATIONS):
        r = simulate_session(cfg, rng)
        result.final_balances.append(r["final"])
        result.max_drawdowns.append(r["max_dd"])
        result.ev_per_trades.append(r["ev_per"])
        result.total_sizes.append(r["avg_size"])
        if r["ruined"]:
            result.ruin_events += 1

    return result


def percentile(data: list[float], pct: float) -> float:
    s = sorted(data)
    i = (len(s) - 1) * pct / 100
    lo = int(i)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main():
    print(f"\n{'='*80}")
    print("POLYBOT — Kelly Backtest Monte Carlo")
    print(f"Simulaciones: {N_SIMULATIONS} × {N_TRADES} trades | Bankroll inicial: ${BANKROLL_INIT}")
    print(f"Stop balance: ${STOP_BALANCE} | Taker fee: {TAKER_FEE*100:.1f}%")
    print(f"{'='*80}\n")

    results = {}
    for cfg in CONFIGS:
        print(f"Simulando {cfg.name}...", end=" ", flush=True)
        results[cfg.name] = run_monte_carlo(cfg)
        print("OK")

    print(f"\n{'='*80}")
    print("RESULTADOS — Balance Final (partiendo de ${:.2f})".format(BANKROLL_INIT))
    print(f"{'='*80}")
    print(f"{'Configuración':<50} {'P10':>7} {'Med':>7} {'P90':>7} {'Media':>7} "
          f"{'MaxDD%':>7} {'Ruina%':>7} {'AvgSize':>8}")
    print("-" * 100)

    winner = None
    best_median = -999

    for cfg in CONFIGS:
        r = results[cfg.name]
        p10    = percentile(r.final_balances, 10)
        med    = percentile(r.final_balances, 50)
        p90    = percentile(r.final_balances, 90)
        mean   = sum(r.final_balances) / len(r.final_balances)
        avg_dd = sum(r.max_drawdowns) / len(r.max_drawdowns) * 100
        ruin   = r.ruin_events / N_SIMULATIONS * 100
        avg_sz = sum(r.total_sizes) / len(r.total_sizes)
        marker = " <--" if med == max(
            percentile(results[c.name].final_balances, 50) for c in CONFIGS
        ) else ""
        print(
            f"{cfg.name:<50} ${p10:>5.1f} ${med:>5.1f} ${p90:>5.1f} ${mean:>5.1f} "
            f"{avg_dd:>6.1f}% {ruin:>6.1f}% ${avg_sz:>6.3f}{marker}"
        )
        if med > best_median:
            best_median = med
            winner = cfg.name

    print(f"\n{'='*80}")
    print("ANÁLISIS DE VARIANZA — ¿Qué mejora más?")
    print(f"{'='*80}")

    baseline = results[CONFIGS[0].name]
    base_med = percentile(baseline.final_balances, 50)
    base_dd  = sum(baseline.max_drawdowns) / len(baseline.max_drawdowns) * 100
    base_ruin = baseline.ruin_events / N_SIMULATIONS * 100

    for cfg in CONFIGS[1:]:
        r = results[cfg.name]
        med    = percentile(r.final_balances, 50)
        avg_dd = sum(r.max_drawdowns) / len(r.max_drawdowns) * 100
        ruin   = r.ruin_events / N_SIMULATIONS * 100

        delta_bal   = med - base_med
        delta_dd    = avg_dd - base_dd
        delta_ruin  = ruin - base_ruin

        print(f"\nvs Baseline — {cfg.name.split('(')[0].strip()}:")
        print(f"  Balance mediano:   {delta_bal:+.2f} USDC ({delta_bal/base_med*100:+.1f}%)")
        print(f"  Max drawdown avg:  {delta_dd:+.1f}pp")
        print(f"  Riesgo de ruina:   {delta_ruin:+.1f}pp")

    print(f"\n{'='*80}")
    print("VEREDICTO")
    print(f"{'='*80}")

    # EV analysis
    for cfg in CONFIGS:
        r = results[cfg.name]
        avg_ev = sum(r.ev_per_trades) / len(r.ev_per_trades)
        avg_sz = sum(r.total_sizes) / len(r.total_sizes)
        med    = percentile(r.final_balances, 50)
        ruin   = r.ruin_events / N_SIMULATIONS * 100
        avg_dd = sum(r.max_drawdowns) / len(r.max_drawdowns) * 100
        print(f"\n{cfg.name}:")
        print(f"  EV promedio/trade: ${avg_ev:+.4f}")
        print(f"  Tamaño promedio:   ${avg_sz:.3f}")
        print(f"  Balance mediano:   ${med:.2f}")
        print(f"  MaxDD promedio:    {avg_dd:.1f}%")
        print(f"  Riesgo de ruina:   {ruin:.1f}%")

    print(f"\n{'='*80}")
    print("RECOMENDACIÓN")
    print(f"{'='*80}")
    print(f"Ganador (mayor balance mediano): {winner}")
    print()

    # Specific recommendations
    cfg_b = results[CONFIGS[1].name]
    cfg_c = results[CONFIGS[2].name]
    cfg_d = results[CONFIGS[3].name]
    base  = results[CONFIGS[0].name]

    med_b = percentile(cfg_b.final_balances, 50)
    med_c = percentile(cfg_c.final_balances, 50)
    med_d = percentile(cfg_d.final_balances, 50)
    med_a = base_med

    print("Análisis por cambio individual:")
    print(f"  half_life 14->7:   {med_b - med_a:+.2f} USDC mediano")
    print(f"  prior bayesiano:   {med_c - med_a:+.2f} USDC mediano")
    print(f"  combinado D:       {med_d - med_a:+.2f} USDC mediano")
    print()

    # Guardar resultados en JSON
    out_path = Path(__file__).parent / "logs" / "kelly_backtest_results.json"
    out_path.parent.mkdir(exist_ok=True)
    output = {}
    for cfg in CONFIGS:
        r = results[cfg.name]
        output[cfg.name] = {
            "median_final":    round(percentile(r.final_balances, 50), 3),
            "p10_final":       round(percentile(r.final_balances, 10), 3),
            "p90_final":       round(percentile(r.final_balances, 90), 3),
            "mean_final":      round(sum(r.final_balances) / len(r.final_balances), 3),
            "avg_max_drawdown":round(sum(r.max_drawdowns) / len(r.max_drawdowns), 4),
            "ruin_pct":        round(r.ruin_events / N_SIMULATIONS * 100, 2),
            "avg_ev_per_trade":round(sum(r.ev_per_trades) / len(r.ev_per_trades), 5),
            "avg_trade_size":  round(sum(r.total_sizes) / len(r.total_sizes), 4),
            "params": {
                "half_life":  CONFIGS[list(r for r in results).index(cfg.name)].half_life if False else None,
            }
        }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"Resultados guardados: {out_path}")
    print()


if __name__ == "__main__":
    main()
