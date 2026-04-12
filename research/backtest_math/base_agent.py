"""
base_agent.py — SubAgent ABC + registry.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

from abc import ABC, abstractmethod
from typing import Literal
import numpy as np

# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

AGENT_REGISTRY: dict[str, type["SubAgent"]] = {}


def register(cls: type["SubAgent"]) -> type["SubAgent"]:
    """Class decorator: add agent to AGENT_REGISTRY by cls.name."""
    AGENT_REGISTRY[cls.name] = cls
    return cls


# ---------------------------------------------------------------------------
# Abstract Base Class
# ---------------------------------------------------------------------------

class SubAgent(ABC):
    """
    Abstract base for all backtesting sub-agents.

    Contract:
    - `domain`    : declares which data slice this agent operates on.
    - `signal(X)` : pure signal in [-1, 1] per trade row.
    - `size(...)` : USDC position size via Kelly-based sizing.
    - `fit(...)`  : optional supervised training on train split.
    """

    domain: Literal["CRYPTO", "SPORTS"]
    name: str
    version: str
    required_features: list[str]

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    @abstractmethod
    def signal(self, X: np.ndarray) -> np.ndarray:
        """
        Compute trade signals.

        Parameters
        ----------
        X : np.ndarray, shape (n_trades, n_features)

        Returns
        -------
        signals : np.ndarray, shape (n_trades,)
            Values in [-1, 1].  0 = neutral / no trade.
        """

    @abstractmethod
    def size(
        self,
        signal: np.ndarray,
        p_win: np.ndarray,
        bankroll: float,
    ) -> np.ndarray:
        """
        Compute position size in USDC per trade.

        Parameters
        ----------
        signal   : np.ndarray, shape (n_trades,)  — from self.signal()
        p_win    : np.ndarray, shape (n_trades,)  — estimated win prob (= price used as proxy)
        bankroll : float                           — current bankroll in USDC

        Returns
        -------
        sizes : np.ndarray, shape (n_trades,)   — USDC to deploy (≥ 0)
        """

    # ------------------------------------------------------------------
    # Optional training
    # ------------------------------------------------------------------

    def fit(self, X: np.ndarray, y: np.ndarray) -> "SubAgent":
        """
        Optional supervised training.  Default: no-op (stateless agents).

        Parameters
        ----------
        X : feature matrix, shape (n_train, n_features)
        y : labels/returns, shape (n_train,)
        """
        return self

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    @property
    def metadata(self) -> dict:
        return {
            "name": self.name,
            "version": self.version,
            "domain": self.domain,
            "required_features": self.required_features,
        }

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} domain={self.domain} v={self.version}>"
