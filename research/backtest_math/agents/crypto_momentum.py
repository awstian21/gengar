"""
agents/crypto_momentum.py — OU mean-reversion signal on BTC binary markets.

Strategy: when the z-score of the binary market price deviates significantly
from its rolling mean (OU assumption: price reverts), fade the move.
  - Large positive z → price is "overbought" → short YES (signal < 0)
  - Large negative z → price is "oversold"   → long YES  (signal > 0)
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np

from ..base_agent import SubAgent, register
from ..math_primitives import kelly_from_price, fractional_kelly


@register
class CryptoMomentumAgent(SubAgent):
    """
    OU Mean-Reversion agent for CRYPTO binary prediction markets.

    Features used (indices into CRYPTO feature matrix):
      0: price
      1: log_return
      2: realized_vol
      3: rolling_mean
      4: rolling_std
      5: z_score        ← primary signal driver

    Signal logic:
      s = -tanh(z * theta)   when |z| > sigma_threshold
      s = 0                  otherwise  (neutral)

    The tanh squashes the signal to (-1, 1) while preserving directionality.
    Negative sign implements mean-reversion: high z → sell, low z → buy.
    """

    domain = "CRYPTO"
    name = "crypto_momentum_ou"
    version = "0.1"
    required_features = ["price", "log_return", "realized_vol", "rolling_mean", "rolling_std", "z_score"]

    def __init__(
        self,
        theta: float = 0.15,
        sigma_threshold: float = 1.5,
        vol_scale: bool = True,
    ) -> None:
        """
        Parameters
        ----------
        theta            : OU mean-reversion speed (scales tanh steepness)
        sigma_threshold  : |z| must exceed this to generate a trade
        vol_scale        : if True, scale signal down when realized_vol is high
                           (reduce size in noisy regimes)
        """
        self.theta = theta
        self.sigma_threshold = sigma_threshold
        self.vol_scale = vol_scale

    def signal(self, X: np.ndarray) -> np.ndarray:
        """
        Returns OU mean-reversion signal per trade.

        X columns: [price, log_return, realized_vol, rolling_mean, rolling_std, z_score]
        """
        z: np.ndarray = X[:, 5]          # z_score
        rv: np.ndarray = X[:, 2]         # realized_vol

        # Core mean-reversion signal: fade z-score extremes
        s = -np.tanh(z * self.theta)

        # Threshold gate: only trade when z is extreme enough
        s = np.where(np.abs(z) >= self.sigma_threshold, s, 0.0)

        if self.vol_scale:
            # Vol regime filter: dampen signal when market is noisy
            # norm_vol in [0,1]; high vol → smaller signal
            vol_norm = np.clip(rv / (rv.mean() + 1e-8), 0.0, 2.0)
            vol_dampen = np.exp(-0.5 * vol_norm)  # Gaussian dampening
            s = s * vol_dampen

        return s.astype(np.float64)

    def size(
        self,
        signal: np.ndarray,
        p_win: np.ndarray,
        bankroll: float,
    ) -> np.ndarray:
        """
        Kelly-fractional sizing.

        p_win is treated as market price; Kelly edge = |signal| * estimated advantage.
        """
        # Adjust win probability toward 0.5 by the signal magnitude (edge proxy)
        signal_abs = np.abs(signal)
        p_adjusted = 0.5 + signal_abs * (p_win - 0.5)  # blend toward fair
        p_adjusted = np.clip(p_adjusted, 0.01, 0.99)

        f = kelly_from_price(p_adjusted, p_win, cap=0.10)
        f_frac = fractional_kelly(f, fraction=0.25)

        return signal_abs * f_frac * bankroll
