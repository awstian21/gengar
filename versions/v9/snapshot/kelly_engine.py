"""
Kelly Engine — Criterio de Kelly Optimizado para Polymarket

Implementa:
  f* = (p_fill · B - (1 - p_fill) · L) / B

Con:
  - Capital Lock-up Penalty (k dinámico por días a vencimiento)
  - p_fill estimado desde profundidad del order book + latencia RPC
  - Evaluador de arbitraje de suma-cero (YES + NO < 1.00)
"""

import logging
import math
import time
from dataclasses import dataclass
from typing import Optional


# ── Constantes ────────────────────────────────────────────────────────────────
_LOCKUP_K_MIN      = 0.05   # k mínimo (mercados > ~6 meses)
_LOCKUP_K_MAX      = 0.50   # k máximo (vence en ≤ 1 día)
_LOCKUP_HALF_DAYS  = 7.0    # k se reduce a la mitad cada 7 días — calibrado para mercados 2-5 días
_LATENCY_HALF_MS   = 400.0  # cada 400 ms de latencia, p_fill cae a la mitad
_TAKER_FEE         = 0.0180 # CLOB v2 conservative static (worst-case at p=0.5: 0.072×0.5×0.5=0.018)
                             # Backtest: 425k BTC trades — V2 always cheaper than old 2% flat.
                             # Vol-weighted avg = 1.45%. Use taker_fee_v2(p) for dynamic calc.
_MIN_KELLY_USDC    = 0.50   # tamaño mínimo ejecutable


def taker_fee_v2(price: float, category: str = "crypto") -> float:
    """
    CLOB v2 dynamic fee formula: fee = C × feeRate × p × (1-p)

    feeRate by category (as of April 2026):
      crypto     = 0.072  → max fee 1.80% at p=0.5 (always < old 2% flat)
      sports     = 0.030  → max fee 0.75% at p=0.5
      politics   = 0.040  → max fee 1.00% at p=0.5
      geopolitics = 0.000 → free

    Backtest result (425k trades, $14.26M volume):
      Old 2% flat: $285,186 in fees. V2 Crypto: $206,177 (−27.7%).
      V2 is cheaper at ALL price points (no crossover exists).

    Usage: replace _TAKER_FEE with taker_fee_v2(entry_price, market_category)
    """
    fee_rates = {
        "crypto":      0.072,
        "sports":      0.030,
        "politics":    0.040,
        "finance":     0.040,
        "geopolitics": 0.000,
    }
    rate = fee_rates.get(category.lower(), 0.072)
    p = max(0.001, min(0.999, price))
    return rate * p * (1.0 - p)


# ── Parquet-backed win probability by entry price range ───────────────────────
# Source: parquet_backtest.md + tp_by_category_v2.json (5M–10M trades analyzed)
# Empirical P(resolves YES | entry_price in range) — NOT theoretical market price
_RANGE_WIN_PROB: list[tuple[float, float, float]] = [
    # (min_price_inclusive, max_price_exclusive, empirical_wr)
    (0.65, 0.72, 0.827),   # parquet: WR=82.7%, Sharpe=5.88
    (0.72, 0.80, 0.911),   # parquet: WR=91.1%, Sharpe=8.66 — best range
    (0.80, 0.88, 0.950),   # tp_by_category: YES@0.80 = 94-96% across categories
    (0.88, 1.00, 0.980),   # tp_by_category: YES@0.90 = 97.5%+
]
_RANGE_WIN_PROB_DEFAULT = 0.750   # fallback for prices outside all ranges


def get_range_win_prob(entry_price: float) -> float:
    """
    Retorna la WR empírica de resolución YES para el rango de precio dado.

    Basado en 5M–10M trades del parquet (análisis tp_by_category_v2.json).
    Usar como p_win en KellyParams para sizing correcto por rango.
    """
    for lo, hi, wr in _RANGE_WIN_PROB:
        if lo <= entry_price < hi:
            return wr
    return _RANGE_WIN_PROB_DEFAULT


# ── Bayesian Beta posterior ────────────────────────────────────────────────────

def get_bayesian_p_win(
    wins: int, losses: int,
    prior_alpha: float = 2.0, prior_beta: float = 2.0,
) -> float:
    """
    Posterior mean of Beta(prior_alpha + wins, prior_beta + losses).

    With prior_alpha=prior_beta=2 (weak symmetric prior):
      - 0 obs  → 0.50  (shrinks to 50/50)
      - 5W/0L  → 0.78  (vs freq 1.00 — much more conservative)
      - 8W/2L  → 0.71  (vs freq 0.80)
      - 20W/5L → 0.88  (converges to frequentist as n grows)

    # QUANT_UPGRADE v1
    """
    alpha_post = prior_alpha + wins
    beta_post  = prior_beta  + losses
    return alpha_post / (alpha_post + beta_post)


@dataclass(frozen=True)
class KellyParams:
    """Parámetros para un cálculo de Kelly en Polymarket."""
    p_fill:          float   # probabilidad de fill sin slippage (0..1)
    gross_profit:    float   # B: beneficio bruto por USDC arriesgado si gana
    max_loss:        float   # L: pérdida máxima por USDC si falla una pata
    days_to_expiry:  float   # días hasta resolución del mercado
    bankroll:        float   # USDC disponibles en la cuenta
    p_win:           float = 0.0  # WR empírica por rango (parquet). 0.0 = usar p_fill legacy


@dataclass(frozen=True)
class KellyResult:
    f_star:      float   # fracción Kelly pura  (0..1)
    k_lockup:    float   # penalizador de lock-up (0..1)
    size_usdc:   float   # USDC a arriesgar en este trade
    viable:      bool    # True si size_usdc >= mínimo ejecutable


@dataclass(frozen=True)
class ArbOpportunity:
    """Arbitraje de suma-cero detectado en un mercado binario."""
    yes_ask:     float
    no_ask:      float
    gross_edge:  float   # 1.0 - yes_ask - no_ask  (antes de fees/gas)
    net_edge:    float   # gross_edge - 2 × taker_fee - gas_usdc_fraction
    viable:      bool


# ── Capital Lock-up Penalty ───────────────────────────────────────────────────

def lockup_penalty(days_to_expiry: float) -> float:
    """
    Devuelve k ∈ [0.05, 0.50].

    Lógica:
      - Vence en ≤ 1 día  → k = 0.50   (capital liberado pronto)
      - Vence en N días   → k = 0.50 × 2^(-(N-1) / 14)   (half-life 14 días)
      - Floor en 0.05     (nunca apostamos casi nada por mercados lejanos)
    """
    if days_to_expiry <= 1.0:
        return _LOCKUP_K_MAX
    exponent = -(days_to_expiry - 1.0) / _LOCKUP_HALF_DAYS
    k = _LOCKUP_K_MAX * (2.0 ** exponent)
    return max(_LOCKUP_K_MIN, min(_LOCKUP_K_MAX, k))


# ── p_fill desde order book + latencia ───────────────────────────────────────

def estimate_p_fill(
    book_depth_usdc: float,   # liquidez disponible al precio objetivo o mejor
    order_size_usdc: float,   # tamaño que queremos ejecutar
    latency_ms:      float,   # latencia RPC al CLOB en ms
    slippage_pct:    float,   # slippage observado vs precio del líder (0..1)
    max_slippage:    float,   # límite de slippage configurado
) -> float:
    """
    Estima la probabilidad de llenar la orden SIN slippage adicional.

    Componentes multiplicativos:
      1. p_liq   — qué fracción de la orden puede absorberse con liquidez actual
      2. p_lat   — penalización exponencial por latencia (half-life 400 ms)
      3. p_slip  — penalización si ya hay slippage vs el líder
    """
    if order_size_usdc <= 0 or book_depth_usdc < 0:
        return 0.0

    # 1. Liquidez: si hay el doble de liquidez que la orden → p_liq ~ 1
    p_liq = min(1.0, book_depth_usdc / max(order_size_usdc, 0.01))

    # 2. Latencia: exponencial con half-life de 400 ms
    p_lat = 2.0 ** (-latency_ms / _LATENCY_HALF_MS)

    # 3. Slippage ya observado penaliza proporcionalmente
    p_slip = max(0.0, 1.0 - slippage_pct / max(max_slippage, 0.001))

    p = p_liq * p_lat * p_slip
    return max(0.01, min(0.99, p))


# ── Cálculo principal de Kelly ────────────────────────────────────────────────

def compute_kelly(params: KellyParams, max_fraction: float = 0.10) -> KellyResult:
    """
    Calcula tamaño óptimo de posición con Kelly fraccional ajustado por lock-up.

        f* = (p_fill · B - (1 - p_fill) · L) / B

    El resultado se limita a max_fraction del bankroll para safety.
    """
    p_fill, B, L = params.p_fill, params.gross_profit, params.max_loss

    if B <= 0:
        return KellyResult(f_star=0.0, k_lockup=0.0, size_usdc=0.0, viable=False)

    if params.p_win > 0:
        # Parquet-backed mode: use empirical WR for outcome, p_fill as fill multiplier
        # f* = p_fill × (p_win × B - (1-p_win) × L) / B
        p_outcome = params.p_win
        f_star = p_fill * (p_outcome * B - (1.0 - p_outcome) * L) / B
        logging.debug(
            f"[KELLY] range_win={p_outcome:.3f} p_fill={p_fill:.3f} "
            f"B={B:.3f} L={L:.3f}"
        )
    else:
        # Legacy: p_fill as combined fill+win probability
        f_star = (p_fill * B - (1.0 - p_fill) * L) / B

    if f_star <= 0:
        return KellyResult(f_star=0.0, k_lockup=0.0, size_usdc=0.0, viable=False)

    k = lockup_penalty(params.days_to_expiry)
    f_adj = f_star * k

    # Hard cap: nunca más del max_fraction del bankroll en un trade
    f_final  = min(f_adj, max_fraction)
    size     = round(f_final * params.bankroll, 2)
    viable   = size >= _MIN_KELLY_USDC

    logging.debug(
        f"[KELLY] f*={f_star:.4f} k={k:.3f} f_adj={f_adj:.4f} "
        f"→ ${size:.2f} (viable={viable})"
    )

    return KellyResult(
        f_star=f_star, k_lockup=k,
        size_usdc=size, viable=viable,
    )


# ── Evaluador de arbitraje suma-cero ─────────────────────────────────────────

def evaluate_arb(
    yes_ask:       float,
    no_ask:        float,
    gas_cost_usdc: float,
    position_usdc: float = 10.0,  # tamaño referencia para prorratear gas
    category:      str   = "crypto",  # CLOB v2: fee depends on category
) -> ArbOpportunity:
    """
    Detecta si YES_ask + NO_ask < 1.00 (oportunidad de arbitraje garantizado).

    El profit neto descuenta:
      - 2 × taker_fee_v2(price, category) — una pata YES, una pata NO
      - gas_cost_usdc prorrateado sobre el tamaño de posición

    CLOB v2: fees are price-dependent — use taker_fee_v2() for accurate calc.
    """
    if yes_ask <= 0 or no_ask <= 0:
        return ArbOpportunity(
            yes_ask=yes_ask, no_ask=no_ask,
            gross_edge=0.0, net_edge=0.0, viable=False,
        )

    gross_edge = 1.0 - yes_ask - no_ask
    # V2: fee for each leg at its own price
    fee_yes  = yes_ask * taker_fee_v2(yes_ask, category)
    fee_no   = no_ask  * taker_fee_v2(no_ask,  category)
    fee_cost = fee_yes + fee_no
    gas_frac = gas_cost_usdc / max(position_usdc, 1.0)
    net_edge = gross_edge - fee_cost - gas_frac

    return ArbOpportunity(
        yes_ask=yes_ask, no_ask=no_ask,
        gross_edge=round(gross_edge, 4),
        net_edge=round(net_edge, 4),
        viable=net_edge > 0.005,   # mínimo 0.5% de edge neto para ejecutar
    )
