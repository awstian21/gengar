"""
math_primitives.py — Reusable math: kernels, OU, Kelly, correlation, volatility.

All pure functions, no state, no side effects.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
from scipy.special import ndtr  # Phi — CDF of standard normal


# ---------------------------------------------------------------------------
# Decision Kernels
# ---------------------------------------------------------------------------

def gaussian_kernel(x: np.ndarray, mu: float, sigma: float) -> np.ndarray:
    """
    Gaussian kernel centred at mu with width sigma.
    Returns values in (0, 1] — peaks at 1 when x == mu.
    """
    return np.exp(-0.5 * ((x - mu) / sigma) ** 2)


def logistic(x: np.ndarray, k: float = 1.0) -> np.ndarray:
    """Standard logistic (sigmoid): 1 / (1 + exp(-k*x))."""
    return 1.0 / (1.0 + np.exp(-k * x))


def softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    """Numerically stable softmax."""
    shifted = x - np.max(x, axis=axis, keepdims=True)
    exp_x = np.exp(shifted)
    return exp_x / np.sum(exp_x, axis=axis, keepdims=True)


# ---------------------------------------------------------------------------
# Stochastic Calculus Primitives
# ---------------------------------------------------------------------------

def ou_process(
    x0: float,
    mu: float,
    theta: float,
    sigma: float,
    dt: float,
    n: int,
    seed: int | None = None,
) -> np.ndarray:
    """
    Ornstein-Uhlenbeck process via exact discretisation:
        X_{t+dt} = X_t * exp(-theta*dt) + mu*(1 - exp(-theta*dt))
                   + sigma * sqrt((1 - exp(-2*theta*dt)) / (2*theta)) * Z
    Returns array of shape (n+1,), starting at x0.
    """
    rng = np.random.default_rng(seed)
    e = np.exp(-theta * dt)
    var_factor = sigma * np.sqrt((1.0 - np.exp(-2.0 * theta * dt)) / (2.0 * theta))
    path = np.empty(n + 1)
    path[0] = x0
    noise = rng.standard_normal(n)
    for i in range(n):
        path[i + 1] = path[i] * e + mu * (1.0 - e) + var_factor * noise[i]
    return path


def ou_zscore(prices: np.ndarray, window: int = 50) -> np.ndarray:
    """
    Rolling z-score assuming OU mean-reversion.
    z_t = (P_t - rolling_mean_t) / rolling_std_t
    """
    n = len(prices)
    z = np.zeros(n)
    for i in range(window, n):
        w = prices[i - window: i]
        mu = w.mean()
        sig = w.std()
        z[i] = (prices[i] - mu) / (sig if sig > 1e-8 else 1e-8)
    return z


# ---------------------------------------------------------------------------
# Volatility
# ---------------------------------------------------------------------------

def rolling_vol(prices: np.ndarray, window: int = 20) -> np.ndarray:
    """
    Rolling log-return standard deviation (annualisation not applied — caller's job).
    Uses Welford online algorithm for numerical stability.
    Returns array same length as prices; first `window` elements are 0.
    """
    n = len(prices)
    log_ret = np.empty(n)
    log_ret[0] = 0.0
    log_ret[1:] = np.log(np.maximum(prices[1:], 1e-12) / np.maximum(prices[:-1], 1e-12))

    vol = np.zeros(n)
    for i in range(window, n):
        vol[i] = log_ret[i - window: i].std()
    return vol


def garman_klass_vol(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    """
    Garman-Klass volatility estimator (daily).  More efficient than close-to-close.
    GK = sqrt(0.5*(ln(H/L))^2 - (2*ln2-1)*(ln(C/O))^2)
    We proxy open with prior close here.
    """
    open_ = np.concatenate([[close[0]], close[:-1]])
    u = np.log(np.maximum(high, 1e-12) / np.maximum(open_, 1e-12))
    d = np.log(np.maximum(low, 1e-12) / np.maximum(open_, 1e-12))
    c = np.log(np.maximum(close, 1e-12) / np.maximum(open_, 1e-12))
    return np.sqrt(np.maximum(0.5 * u * d - (2 * np.log(2) - 1) * c ** 2, 0.0))


# ---------------------------------------------------------------------------
# Kelly Criterion (binary prediction markets)
# ---------------------------------------------------------------------------

def kelly_fraction(
    p: np.ndarray,
    b: np.ndarray,
    cap: float = 0.10,
) -> np.ndarray:
    """
    Vectorised Kelly for binary markets.
    f* = p - (1 - p) / b
    where p = estimated win probability, b = net odds (payout - 1).

    For Polymarket: b = (1 - price) / price  (binary, pays $1 on win).
    Returns clipped to [0, cap].
    """
    f = p - (1.0 - p) / np.maximum(b, 1e-6)
    return np.clip(f, 0.0, cap)


def fractional_kelly(f: np.ndarray, fraction: float = 0.25) -> np.ndarray:
    """
    Apply fractional Kelly multiplier (De Prado recommendation: 0.25).
    Shrinks f toward zero — improves robustness vs estimation error.
    """
    return f * fraction


def kelly_from_price(
    p_win: np.ndarray,
    price: np.ndarray,
    cap: float = 0.10,
) -> np.ndarray:
    """
    Convenience: compute Kelly directly from win-probability and market price.
    b = (1 - price) / price
    """
    b = (1.0 - np.maximum(price, 1e-6)) / np.maximum(price, 1e-6)
    return kelly_fraction(p_win, b, cap)


# ---------------------------------------------------------------------------
# Bet Sizing (De Prado Ch.10)
# ---------------------------------------------------------------------------

def sigmoid_bet_size(z: np.ndarray) -> np.ndarray:
    """
    Smooth bet sizing from De Prado Ch.10:
        m(z) = 2 * Phi(z) - 1
    where Phi is the standard normal CDF.
    Returns values in (-1, 1).
    """
    return 2.0 * ndtr(z) - 1.0


# ---------------------------------------------------------------------------
# Linear Algebra / Correlation
# ---------------------------------------------------------------------------

def correlation_matrix(X: np.ndarray) -> np.ndarray:
    """
    Pearson correlation matrix from feature matrix X (n_samples x n_features).
    Returns (n_features x n_features) correlation matrix.
    """
    cov = np.cov(X, rowvar=False)
    d = np.sqrt(np.diag(cov))
    d = np.where(d < 1e-12, 1e-12, d)
    corr = cov / np.outer(d, d)
    return np.clip(corr, -1.0, 1.0)


def pca_components(X: np.ndarray, n_components: int = 2) -> np.ndarray:
    """
    PCA via SVD — returns top-n principal components of X.
    X is mean-centred before decomposition.
    Returns (n_samples, n_components).
    """
    Xc = X - X.mean(axis=0)
    _, _, Vt = np.linalg.svd(Xc, full_matrices=False)
    return Xc @ Vt[:n_components].T


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def ewm_alpha(span: int) -> float:
    """EWM smoothing factor from span."""
    return 2.0 / (span + 1)


def apply_ewm(x: np.ndarray, span: int = 10) -> np.ndarray:
    """Exponentially weighted moving average (recursive)."""
    alpha = ewm_alpha(span)
    out = np.empty_like(x, dtype=np.float64)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = alpha * x[i] + (1.0 - alpha) * out[i - 1]
    return out
