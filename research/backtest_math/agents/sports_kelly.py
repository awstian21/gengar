"""
agents/sports_kelly.py — Gaussian calibration kernel for SPORTS markets.

Strategy: exploit Polymarket pricing inefficiencies near the "sweet spot"
price bucket (historically ~0.55 shows positive EV in sports markets).
A Gaussian kernel centred on sweet_spot defines signal strength.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np

from ..base_agent import SubAgent, register
from ..math_primitives import gaussian_kernel, kelly_from_price, fractional_kelly


@register
class SportsKellyAgent(SubAgent):
    """
    Gaussian calibration kernel agent for SPORTS binary prediction markets.

    Strategy rationale:
    - Sports markets on Polymarket tend to misprice near the 0.5-0.65 range
      (bookmaker-equivalent odds that attract most liquidity).
    - We place a Gaussian signal centred at sweet_spot — strongest signal
      when price is exactly there, decaying symmetrically.
    - Momentum filter: only trade when 5-bar price momentum is aligned
      (don't fade a strong trend blindly).

    Features used (indices into SPORTS feature matrix):
      0: price
      1: time_proxy        (normalised block delta)
      2: size_usdc
      3: side              (+1/-1)
      4: price_momentum    (EWM log-return)
    """

    domain = "SPORTS"
    name = "sports_gaussian_kelly"
    version = "0.1"
    required_features = ["price", "time_to_resolution", "size_usdc", "side", "price_momentum"]

    def __init__(
        self,
        sweet_spot: float = 0.55,
        sigma: float = 0.08,
        momentum_gate: float = 0.0,
    ) -> None:
        """
        Parameters
        ----------
        sweet_spot     : price level where edge is maximised (Gaussian centre)
        sigma          : width of the Gaussian kernel (price bandwidth)
        momentum_gate  : minimum |momentum| required to confirm trade direction
                         (0 = no filter)
        """
        self.sweet_spot = sweet_spot
        self.sigma = sigma
        self.momentum_gate = momentum_gate

    def signal(self, X: np.ndarray) -> np.ndarray:
        """
        Returns Gaussian-calibrated signal.

        Positive signal = long YES (expect price to appreciate toward 1).
        Signal direction uses momentum as tiebreaker near the sweet spot.
        """
        price: np.ndarray = X[:, 0]
        momentum: np.ndarray = X[:, 4]

        # Gaussian kernel: peaks at sweet_spot, decays symmetrically
        kernel: np.ndarray = gaussian_kernel(price, self.sweet_spot, self.sigma)

        # Direction: long when price < sweet_spot (expect appreciation),
        # short when price > sweet_spot (expect depreciation toward resolution).
        direction = np.where(price < self.sweet_spot, 1.0, -1.0)

        # Momentum confirmation gate
        if self.momentum_gate > 0.0:
            momentum_aligned = np.abs(momentum) > self.momentum_gate
            direction = np.where(momentum_aligned, direction, 0.0)

        return (kernel * direction).astype(np.float64)

    def size(
        self,
        signal: np.ndarray,
        p_win: np.ndarray,
        bankroll: float,
    ) -> np.ndarray:
        """
        Kelly sizing using binary market odds: b = (1 - price) / price.

        p_win = market price (used as estimated win probability).
        """
        signal_abs = np.abs(signal)

        # Binary market odds
        price = np.clip(p_win, 0.01, 0.99)
        b = (1.0 - price) / price  # net odds per $1 risked

        # Kelly fraction then fractional
        f = kelly_from_price(p_win, price, cap=0.10)
        f_frac = fractional_kelly(f, fraction=0.25)

        return signal_abs * f_frac * bankroll
