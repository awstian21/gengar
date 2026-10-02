"""
market_regime_agent.py — 2-State Hidden Markov Model for market regime detection.

Academic basis:
- Hamilton (1989) "A New Approach to the Economic Analysis of Nonstationary
  Time Series and the Business Cycle", Econometrica 57(2), pp. 357-384.
  Key contribution: time series can switch between distinct regimes (e.g.,
  expansion vs recession), each with its own dynamics. The switch itself is
  a latent Markov process — unobservable, but inferable from data.

- Rabiner (1989) "A Tutorial on Hidden Markov Models and Selected Applications
  in Speech Recognition", Proc. IEEE 77(2), pp. 257-286.
  Key contribution: three fundamental HMM algorithms:
    1. Evaluation (forward algorithm): P(observations | model)
    2. Decoding (Viterbi): most likely state sequence
    3. Learning (Baum-Welch EM): estimate model parameters from data

GENGAR Application:
    State 0 = MEAN_REVERSION — Motor C active, Motor D paused.
              BTC is ranging: RSI bounces between 40-60, low volatility,
              volume is near average. Bollinger squeeze is typical.

    State 1 = TRENDING — Motor D Sniper active, Motor C paused.
              BTC is directional: sustained RSI above 65 or below 35,
              volume spikes, price breaks BB boundaries and holds.

    The key insight from Hamilton (1989) is that we CANNOT observe the regime
    directly — we must INFER it from observations via probabilistic filtering.
    This is superior to a simple RSI threshold rule because it captures the
    persistence of regimes (Hamilton's estimated persistence: 0.85-0.95 per
    period for US business cycle; we use similar values for crypto).

Observation vector at each timestep t:
    [price_change_pct_5m, volume_ratio, rsi_distance_from_50]

    price_change_pct_5m: BTC price % change over last 5 minutes
    volume_ratio:        current 5m volume / 20-period average volume
    rsi_distance_from_50: |RSI(14) - 50| / 50  (0=neutral, 1=extreme)

HMM Parameters (initialized with informed priors, updated via Baum-Welch):
    A = transition matrix [[p00, p01], [p10, p11]]
      - p00 = P(stay in MR | currently MR) ≈ 0.90 (MR regimes persist)
      - p11 = P(stay in TR | currently TR) ≈ 0.88 (TR regimes persist)

    Emission: Gaussian — each state has a mean vector μ and diagonal covariance σ
      State 0 (MR): μ ≈ [0.0, 1.0, 0.2]  (small moves, normal vol, RSI neutral)
      State 1 (TR): μ ≈ [0.8, 1.8, 0.6]  (large moves, high vol, RSI extreme)

    pi = initial state distribution [0.6, 0.4] (MR more likely as baseline)

Usage:
    agent = MarketRegimeAgent()
    asyncio.create_task(agent.run())
    ...
    regime = agent.get_regime()   # "mean_reversion", "trending", or "unknown"
    p_trending = agent.get_p_trending()   # float in [0, 1]
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from typing import Literal

import aiohttp

log = logging.getLogger("market_regime_agent")

# ── Regime labels ──────────────────────────────────────────────────────────────
REGIME_MR      = "mean_reversion"
REGIME_TR      = "trending"
REGIME_UNKNOWN = "unknown"

RegimeLabel = Literal["mean_reversion", "trending", "unknown"]

# ── HMM constants (Hamilton 1989 informed priors for financial regimes) ────────
# Transition matrix: A[i][j] = P(next_state=j | current_state=i)
# Row 0 = from MR state, Row 1 = from TR state
_A_INIT: list[list[float]] = [
    [0.90, 0.10],   # MR → MR=90%, MR → TR=10%
    [0.12, 0.88],   # TR → MR=12%, TR → TR=88%
]

# Emission means for each state: μ[state] = [price_chg, vol_ratio, rsi_dist]
_MU_INIT: list[list[float]] = [
    [0.0, 1.0, 0.20],   # State 0 (MR): small moves, normal vol, RSI near 50
    [0.8, 1.8, 0.60],   # State 1 (TR): large moves, high vol, RSI extreme
]

# Emission std deviations: σ[state] = [σ_price, σ_vol, σ_rsi]
_SIGMA_INIT: list[list[float]] = [
    [0.20, 0.30, 0.15],  # MR: tight distributions
    [0.50, 0.60, 0.20],  # TR: wider distributions
]

# Initial state distribution π[state]
_PI_INIT: list[float] = [0.60, 0.40]   # MR more likely as baseline

# ── Operational constants ──────────────────────────────────────────────────────
_N_STATES    = 2
_POLL_S      = 60          # seconds between Binance kline polls
_SEQ_LEN     = 20          # number of observations for Baum-Welch update
_EM_MAX_ITER = 5           # Baum-Welch iterations per update (keep fast)
_EM_TOL      = 1e-4        # convergence tolerance for log-likelihood
_MIN_OBS     = 5           # minimum observations before declaring a regime
_TREND_THRESHOLD = 0.60    # P(trending) > this → trending regime
_MR_THRESHOLD    = 0.40    # P(trending) < this → MR regime

# Binance klines endpoint for BTC/USDT 5m candles
_BINANCE_URL = "https://api.binance.com/api/v3/klines"
_SYMBOL      = "BTCUSDT"
_INTERVAL    = "5m"
_KLINE_LIMIT = 30          # fetch 30 candles → enough for RSI(14) + 5m changes


# ── Gaussian emission helpers (Rabiner 1989, Section III) ─────────────────────

def _gaussian_pdf(x: float, mu: float, sigma: float) -> float:
    """
    Univariate Gaussian probability density.

    p(x | μ, σ) = (1 / (σ√2π)) × exp(-0.5 × ((x-μ)/σ)²)

    Returns a small positive floor (1e-300) to prevent log(0) in Viterbi.
    """
    sigma = max(sigma, 1e-6)
    z = (x - mu) / sigma
    exponent = -0.5 * z * z
    coeff = 1.0 / (sigma * math.sqrt(2.0 * math.pi))
    return max(coeff * math.exp(exponent), 1e-300)


def _emission_prob(obs: list[float], state: int,
                   mu: list[list[float]],
                   sigma: list[list[float]]) -> float:
    """
    Joint emission probability under diagonal Gaussian assumption.

    b_j(o_t) = Π_k p(o_t[k] | μ_j[k], σ_j[k])

    With diagonal covariance, features are treated as independent.
    This is the standard simplification used in practical HMM implementations
    (Rabiner 1989, Section III-C, equation 2.9 for continuous densities).

    Args:
        obs:   Observation vector [price_chg, vol_ratio, rsi_dist].
        state: State index (0=MR, 1=TR).
        mu:    Emission means mu[state][feature].
        sigma: Emission stds sigma[state][feature].

    Returns:
        Joint emission probability (float > 0).
    """
    prob = 1.0
    for k in range(len(obs)):
        prob *= _gaussian_pdf(obs[k], mu[state][k], sigma[state][k])
    return prob


# ── Forward algorithm (Rabiner 1989, Section IV-A, eq 18-20) ─────────────────

def _forward(obs_seq: list[list[float]],
             pi: list[float],
             A: list[list[float]],
             mu: list[list[float]],
             sigma: list[list[float]]) -> list[list[float]]:
    """
    Compute forward variables α_t(i) = P(o_1,...,o_t, q_t=i | λ).

    Rabiner (1989) eq 18-20:
        Initialization:  α_1(i) = π_i × b_i(o_1)
        Induction:       α_{t+1}(j) = [Σ_i α_t(i) × a_{ij}] × b_j(o_{t+1})
        Termination:     P(O|λ) = Σ_i α_T(i)

    Scaled version to prevent underflow: each α_t is normalised by its sum.
    The scaling factor c_t is tracked separately (not returned here, we only
    need γ and ξ for Baum-Welch, which are ratios and cancel the scaling).

    Args:
        obs_seq: T×3 list of observation vectors.
        pi:      Initial state probabilities (length N).
        A:       Transition matrix N×N.
        mu, sigma: Emission parameters N×3.

    Returns:
        alpha: T×N matrix of scaled forward variables.
    """
    T = len(obs_seq)
    N = _N_STATES

    alpha = [[0.0] * N for _ in range(T)]

    # Initialization
    for i in range(N):
        alpha[0][i] = pi[i] * _emission_prob(obs_seq[0], i, mu, sigma)

    # Scale t=0
    scale_0 = sum(alpha[0])
    if scale_0 > 0:
        for i in range(N):
            alpha[0][i] /= scale_0

    # Induction
    for t in range(1, T):
        for j in range(N):
            total = sum(alpha[t - 1][i] * A[i][j] for i in range(N))
            alpha[t][j] = total * _emission_prob(obs_seq[t], j, mu, sigma)

        scale_t = sum(alpha[t])
        if scale_t > 0:
            for j in range(N):
                alpha[t][j] /= scale_t

    return alpha


# ── Backward algorithm (Rabiner 1989, Section IV-A, eq 23-25) ────────────────

def _backward(obs_seq: list[list[float]],
              A: list[list[float]],
              mu: list[list[float]],
              sigma: list[list[float]]) -> list[list[float]]:
    """
    Compute backward variables β_t(i) = P(o_{t+1},...,o_T | q_t=i, λ).

    Rabiner (1989) eq 23-25:
        Initialization:  β_T(i) = 1
        Induction:       β_t(i) = Σ_j a_{ij} × b_j(o_{t+1}) × β_{t+1}(j)

    Scaled for numerical stability (same scaling as forward).

    Returns:
        beta: T×N matrix of scaled backward variables.
    """
    T = len(obs_seq)
    N = _N_STATES

    beta = [[0.0] * N for _ in range(T)]

    # Initialization
    for i in range(N):
        beta[T - 1][i] = 1.0

    # Induction (backward)
    for t in range(T - 2, -1, -1):
        for i in range(N):
            beta[t][i] = sum(
                A[i][j] * _emission_prob(obs_seq[t + 1], j, mu, sigma) * beta[t + 1][j]
                for j in range(N)
            )
        scale_t = sum(beta[t])
        if scale_t > 0:
            for i in range(N):
                beta[t][i] /= scale_t

    return beta


# ── Viterbi algorithm (Rabiner 1989, Section IV-B, eq 26-33) ─────────────────

def viterbi(obs_seq: list[list[float]],
            pi: list[float],
            A: list[list[float]],
            mu: list[list[float]],
            sigma: list[list[float]]) -> list[int]:
    """
    Find the most likely state sequence via Viterbi decoding.

    Rabiner (1989) eq 26-33:
        δ_t(i)  = max_{q_1,...,q_{t-1}} P(q_1,...,q_{t-1},q_t=i,o_1,...,o_t | λ)
        ψ_t(i)  = argmax_j [δ_{t-1}(j) × a_{ji}]   (backpointer)

        Initialization:
            δ_1(i) = π_i × b_i(o_1)
            ψ_1(i) = 0

        Recursion (t = 2,...,T):
            δ_t(j) = max_i [δ_{t-1}(i) × a_{ij}] × b_j(o_t)
            ψ_t(j) = argmax_i [δ_{t-1}(i) × a_{ij}]

        Termination:
            q*_T = argmax_i δ_T(i)

        Backtracking:
            q*_t = ψ_{t+1}(q*_{t+1})   for t = T-1,...,1

    Uses log-domain to prevent underflow.

    Args:
        obs_seq: T×3 list of observations.
        pi, A, mu, sigma: HMM parameters.

    Returns:
        state_seq: Most likely sequence of state indices (length T).
    """
    T = len(obs_seq)
    N = _N_STATES

    # Work in log domain: log(0) = -inf handled via max
    log_delta = [[-math.inf] * N for _ in range(T)]
    psi = [[0] * N for _ in range(T)]

    # Initialization (t=0)
    for i in range(N):
        b = _emission_prob(obs_seq[0], i, mu, sigma)
        log_delta[0][i] = math.log(max(pi[i], 1e-300)) + math.log(b)
        psi[0][i] = 0

    # Recursion (t=1,...,T-1)
    for t in range(1, T):
        for j in range(N):
            best_val = -math.inf
            best_i   = 0
            for i in range(N):
                val = log_delta[t - 1][i] + math.log(max(A[i][j], 1e-300))
                if val > best_val:
                    best_val = val
                    best_i   = i
            b = _emission_prob(obs_seq[t], j, mu, sigma)
            log_delta[t][j] = best_val + math.log(b)
            psi[t][j] = best_i

    # Termination
    best_last = max(range(N), key=lambda i: log_delta[T - 1][i])

    # Backtracking
    state_seq = [0] * T
    state_seq[T - 1] = best_last
    for t in range(T - 2, -1, -1):
        state_seq[t] = psi[t + 1][state_seq[t + 1]]

    return state_seq


# ── Baum-Welch EM re-estimation (Rabiner 1989, Section IV-C, eq 34-43) ────────

def _baum_welch_step(
    obs_seq: list[list[float]],
    pi: list[float],
    A: list[list[float]],
    mu: list[list[float]],
    sigma: list[list[float]],
) -> tuple[list[float], list[list[float]], list[list[float]], list[list[float]]]:
    """
    One EM step of Baum-Welch re-estimation.

    Rabiner (1989) eq 34-43:

    E-step: compute γ_t(i) and ξ_t(i,j)
        γ_t(i)   = α_t(i) × β_t(i) / Σ_j [α_t(j) × β_t(j)]
                 = P(q_t=i | O, λ)    (posterior state probability)

        ξ_t(i,j) = α_t(i) × a_{ij} × b_j(o_{t+1}) × β_{t+1}(j)
                   / Σ_i Σ_j [α_t(i) × a_{ij} × b_j(o_{t+1}) × β_{t+1}(j)]
                 = P(q_t=i, q_{t+1}=j | O, λ)  (joint posterior)

    M-step re-estimation (eq 40-43):
        π̄_i    = γ_1(i)
        ā_{ij}  = Σ_{t=1}^{T-1} ξ_t(i,j)  /  Σ_{t=1}^{T-1} γ_t(i)
        μ̄_j[k] = Σ_t γ_t(j) × o_t[k]  /  Σ_t γ_t(j)
        σ̄_j[k] = √(Σ_t γ_t(j) × (o_t[k] - μ̄_j[k])²  /  Σ_t γ_t(j))

    We enforce σ ≥ 0.05 to prevent degenerate distributions.

    Args:
        obs_seq: T×3 observations.
        pi, A, mu, sigma: Current HMM parameters.

    Returns:
        (new_pi, new_A, new_mu, new_sigma): Updated parameters.
    """
    T = len(obs_seq)
    N = _N_STATES
    n_features = len(obs_seq[0])

    alpha = _forward(obs_seq, pi, A, mu, sigma)
    beta  = _backward(obs_seq, A, mu, sigma)

    # ── γ_t(i): posterior state probabilities ─────────────────────────────────
    gamma: list[list[float]] = []
    for t in range(T):
        denom = sum(alpha[t][i] * beta[t][i] for i in range(N))
        if denom <= 0:
            row = [1.0 / N] * N  # uniform fallback
        else:
            row = [alpha[t][i] * beta[t][i] / denom for i in range(N)]
        gamma.append(row)

    # ── ξ_t(i,j): joint posteriors (only for t=0,...,T-2) ────────────────────
    xi: list[list[list[float]]] = []
    for t in range(T - 1):
        mat = [[0.0] * N for _ in range(N)]
        b_next = [_emission_prob(obs_seq[t + 1], j, mu, sigma) for j in range(N)]
        total = 0.0
        for i in range(N):
            for j in range(N):
                mat[i][j] = alpha[t][i] * A[i][j] * b_next[j] * beta[t + 1][j]
                total += mat[i][j]
        if total > 0:
            for i in range(N):
                for j in range(N):
                    mat[i][j] /= total
        xi.append(mat)

    # ── M-step: re-estimate π ─────────────────────────────────────────────────
    new_pi = [gamma[0][i] for i in range(N)]

    # ── M-step: re-estimate A ─────────────────────────────────────────────────
    new_A = [[0.0] * N for _ in range(N)]
    for i in range(N):
        denom_i = sum(gamma[t][i] for t in range(T - 1))
        for j in range(N):
            numer_ij = sum(xi[t][i][j] for t in range(T - 1))
            new_A[i][j] = numer_ij / max(denom_i, 1e-300)

        # Renormalise row to sum to 1
        row_sum = sum(new_A[i])
        if row_sum > 0:
            new_A[i] = [v / row_sum for v in new_A[i]]
        else:
            new_A[i] = [1.0 / N] * N  # uniform fallback

    # ── M-step: re-estimate μ and σ ───────────────────────────────────────────
    new_mu    = [[0.0] * n_features for _ in range(N)]
    new_sigma = [[0.05] * n_features for _ in range(N)]   # floor at 0.05

    for j in range(N):
        denom_j = sum(gamma[t][j] for t in range(T))
        if denom_j <= 0:
            new_mu[j]    = mu[j][:]
            new_sigma[j] = sigma[j][:]
            continue

        # Mean re-estimation
        for k in range(n_features):
            new_mu[j][k] = sum(gamma[t][j] * obs_seq[t][k] for t in range(T)) / denom_j

        # Variance re-estimation
        for k in range(n_features):
            var = sum(
                gamma[t][j] * (obs_seq[t][k] - new_mu[j][k]) ** 2
                for t in range(T)
            ) / denom_j
            new_sigma[j][k] = max(math.sqrt(var), 0.05)  # enforce floor

    return new_pi, new_A, new_mu, new_sigma


# ── Feature extraction from Binance klines ────────────────────────────────────

def _extract_features(candles: list[dict]) -> list[float] | None:
    """
    Extract the 3-feature observation vector from recent BTC klines.

    Features:
        [price_change_pct_5m, volume_ratio, rsi_distance_from_50]

    price_change_pct_5m:
        Percentage change of the most recent close vs the prior close.
        Clamped to [-5, +5] to avoid outlier distortion.

    volume_ratio:
        Current 5m volume / 20-period average volume.
        Clamped to [0, 5] to handle volume spikes gracefully.

    rsi_distance_from_50:
        |RSI(14) - 50| / 50, so 0=neutral, 1=extreme (RSI at 0 or 100).
        Simple RSI using average gain/loss (Wilder method approximation).

    Args:
        candles: List of OHLCV dicts with keys: open, high, low, close, volume.
                 Needs at least 21 candles (14 for RSI + 7 for price context).

    Returns:
        [price_chg, vol_ratio, rsi_dist] or None if insufficient data.
    """
    if len(candles) < 21:
        return None

    closes  = [c["close"]  for c in candles]
    volumes = [c["volume"] for c in candles]

    # 1. Price change % (last candle vs previous)
    if closes[-2] <= 0:
        return None
    raw_chg = abs((closes[-1] - closes[-2]) / closes[-2]) * 100.0
    price_chg = min(raw_chg, 5.0)

    # 2. Volume ratio (last candle vs 20-period average)
    vol_avg = sum(volumes[-20:]) / 20
    vol_ratio = min(volumes[-1] / max(vol_avg, 1e-9), 5.0)

    # 3. RSI(14) distance from 50 — Wilder's method (simple avg approximation)
    period = 14
    gains  = [max(closes[i] - closes[i - 1], 0) for i in range(-period, 0)]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(-period, 0)]
    avg_g  = sum(gains)  / period
    avg_l  = sum(losses) / period
    if avg_l == 0:
        rsi = 100.0
    else:
        rsi = 100.0 - (100.0 / (1.0 + avg_g / avg_l))
    rsi_dist = abs(rsi - 50.0) / 50.0

    return [price_chg, vol_ratio, rsi_dist]


# ── Main agent class ───────────────────────────────────────────────────────────

class MarketRegimeAgent:
    """
    2-state HMM regime detector for GENGAR OS.

    Polls Binance every 60s for BTC/USDT 5m klines, extracts a 3-feature
    observation vector, and updates the HMM state estimate via Baum-Welch EM
    on a rolling window of _SEQ_LEN observations.

    State 0 (MEAN_REVERSION): Motor C active, Motor D paused.
    State 1 (TRENDING): Motor D Sniper active, Motor C paused.

    Public interface:
        get_regime()      → RegimeLabel ("mean_reversion", "trending", "unknown")
        get_p_trending()  → float in [0, 1], posterior P(state=TRENDING)
        run()             → async loop, poll forever
    """

    def __init__(self) -> None:
        # HMM parameters (will be updated via Baum-Welch as data accumulates)
        self._pi:    list[float]        = _PI_INIT[:]
        self._A:     list[list[float]]  = [row[:] for row in _A_INIT]
        self._mu:    list[list[float]]  = [row[:] for row in _MU_INIT]
        self._sigma: list[list[float]]  = [row[:] for row in _SIGMA_INIT]

        # Observation history (rolling window of length _SEQ_LEN)
        self._obs_history: list[list[float]] = []

        # Current regime state
        self._p_trending: float   = 0.5      # posterior P(trending)
        self._regime: RegimeLabel = REGIME_UNKNOWN
        self._last_update: float  = 0.0
        self._n_obs:       int    = 0         # total observations seen

        log.info("[REGIME] MarketRegimeAgent initialised (Hamilton 1989 + Rabiner 1989)")

    # ── Public API ─────────────────────────────────────────────────────────────

    def get_regime(self) -> RegimeLabel:
        """
        Return current market regime label.

        Returns "unknown" if not enough data has been collected yet (_MIN_OBS).
        Returns "trending" if P(trending) > _TREND_THRESHOLD (0.60).
        Returns "mean_reversion" if P(trending) < _MR_THRESHOLD (0.40).
        Returns "unknown" in the ambiguous middle band.
        """
        if self._n_obs < _MIN_OBS:
            return REGIME_UNKNOWN
        return self._regime

    def get_p_trending(self) -> float:
        """Return posterior probability of trending state (0=MR, 1=TR)."""
        return self._p_trending

    # ── Binance fetch ──────────────────────────────────────────────────────────

    async def _fetch_candles(self) -> list[dict] | None:
        """
        Fetch last _KLINE_LIMIT BTC/USDT 5m candles from Binance public API.

        Returns list of dicts with keys: open, high, low, close, volume.
        Returns None on network error (agent retries next poll cycle).
        """
        params = {
            "symbol":   _SYMBOL,
            "interval": _INTERVAL,
            "limit":    _KLINE_LIMIT,
        }
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    _BINANCE_URL,
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=8),
                ) as resp:
                    if resp.status != 200:
                        log.warning(f"[REGIME] Binance HTTP {resp.status}")
                        return None
                    data = await resp.json()

            candles = []
            for row in data:
                # Binance kline format: [open_time, open, high, low, close, volume, ...]
                candles.append({
                    "open":   float(row[1]),
                    "high":   float(row[2]),
                    "low":    float(row[3]),
                    "close":  float(row[4]),
                    "volume": float(row[5]),
                })
            return candles
        except Exception as e:
            log.warning(f"[REGIME] Binance fetch error: {e}")
            return None

    # ── State update ───────────────────────────────────────────────────────────

    def _update_state(self, obs: list[float]) -> None:
        """
        Incorporate a new observation and update regime estimate.

        Steps:
            1. Append obs to rolling history window.
            2. Compute one-step forward filter for the current posterior
               (Hamilton 1989 filter, simplified to last step of forward algo).
            3. If history has _SEQ_LEN entries, run Baum-Welch EM to
               update model parameters (learning).
            4. Update _p_trending and _regime from posterior.
        """
        self._obs_history.append(obs)
        self._n_obs += 1

        # Keep rolling window
        if len(self._obs_history) > _SEQ_LEN:
            self._obs_history.pop(0)

        # Run Baum-Welch if we have enough history
        if len(self._obs_history) >= _SEQ_LEN:
            self._run_em()

        # Hamilton filter: compute posterior P(state | all obs so far)
        # Use the last α vector from the forward algorithm on current history
        if len(self._obs_history) >= 2:
            alpha = _forward(
                self._obs_history,
                self._pi, self._A, self._mu, self._sigma,
            )
            last_alpha = alpha[-1]
            total = sum(last_alpha)
            if total > 0:
                p_tr = last_alpha[1] / total
            else:
                p_tr = 0.5
        else:
            # Single observation: use emission ratio
            b0 = _emission_prob(obs, 0, self._mu, self._sigma)
            b1 = _emission_prob(obs, 1, self._mu, self._sigma)
            p0 = self._pi[0] * b0
            p1 = self._pi[1] * b1
            total = p0 + p1
            p_tr = p1 / total if total > 0 else 0.5

        self._p_trending = round(p_tr, 4)

        # Apply thresholds
        if p_tr > _TREND_THRESHOLD:
            self._regime = REGIME_TR
        elif p_tr < _MR_THRESHOLD:
            self._regime = REGIME_MR
        else:
            self._regime = REGIME_UNKNOWN  # ambiguous band

        self._last_update = time.time()

    def _run_em(self) -> None:
        """
        Run Baum-Welch EM on the current observation window.

        Executes up to _EM_MAX_ITER iterations. Stops early if log-likelihood
        improvement falls below _EM_TOL. Updates self._pi, _A, _mu, _sigma.
        """
        seq = self._obs_history[:]
        pi, A, mu, sigma = self._pi, self._A, self._mu, self._sigma

        prev_ll = -math.inf
        for iteration in range(_EM_MAX_ITER):
            try:
                pi, A, mu, sigma = _baum_welch_step(seq, pi, A, mu, sigma)
            except Exception as e:
                log.debug(f"[REGIME] Baum-Welch step error (iter {iteration}): {e}")
                break

            # Compute log-likelihood for convergence check
            alpha = _forward(seq, pi, A, mu, sigma)
            # Approximate LL as log of sum of final alpha (scaled, not true LL,
            # but monotonic and sufficient for convergence detection)
            ll_approx = math.log(max(sum(alpha[-1]), 1e-300))
            if abs(ll_approx - prev_ll) < _EM_TOL:
                break
            prev_ll = ll_approx

        self._pi    = pi
        self._A     = A
        self._mu    = mu
        self._sigma = sigma

    # ── Main run loop ──────────────────────────────────────────────────────────

    async def run(self) -> None:
        """
        Async run loop — polls Binance every _POLL_S seconds.

        Designed to run as an asyncio task:
            asyncio.create_task(regime_agent.run())

        Never raises — all exceptions are caught and logged.
        Logs regime transitions at INFO level, routine updates at DEBUG.
        """
        log.info(f"[REGIME] Starting poll loop (every {_POLL_S}s, symbol={_SYMBOL})")

        prev_regime: RegimeLabel = REGIME_UNKNOWN
        while True:
            try:
                candles = await self._fetch_candles()
                if candles:
                    obs = _extract_features(candles)
                    if obs:
                        self._update_state(obs)

                        # Log regime transitions at INFO
                        if self._regime != prev_regime:
                            log.info(
                                f"[REGIME] TRANSITION: {prev_regime} → {self._regime} "
                                f"(p_trending={self._p_trending:.3f}, n_obs={self._n_obs})"
                            )
                            prev_regime = self._regime
                        else:
                            log.debug(
                                f"[REGIME] regime={self._regime} "
                                f"p_tr={self._p_trending:.3f} "
                                f"obs={[round(x, 3) for x in obs]}"
                            )
                    else:
                        log.debug("[REGIME] Insufficient candle data for features")
                else:
                    log.debug("[REGIME] Binance fetch returned None")

            except Exception as e:
                log.warning(f"[REGIME] Unhandled error in run loop: {e}")

            await asyncio.sleep(_POLL_S)

    # ── Diagnostic ─────────────────────────────────────────────────────────────

    def status_str(self) -> str:
        """Return a single-line status string for logging/dashboard."""
        return (
            f"regime={self._regime} p_trending={self._p_trending:.3f} "
            f"n_obs={self._n_obs} "
            f"A=[[{self._A[0][0]:.2f},{self._A[0][1]:.2f}],"
            f"[{self._A[1][0]:.2f},{self._A[1][1]:.2f}]] "
            f"μ_MR={[round(v,2) for v in self._mu[0]]} "
            f"μ_TR={[round(v,2) for v in self._mu[1]]}"
        )
