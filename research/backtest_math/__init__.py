"""
research/backtest_math — Math-first modular backtesting engine for Polymarket.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

from .data_loader import ParquetDataLoader
from .base_agent import SubAgent, AGENT_REGISTRY, register
from .engine import BacktestEngine
from .metrics import BacktestResult, compute_all
from . import math_primitives
from . import agents  # triggers agent registration

__all__ = [
    "ParquetDataLoader",
    "SubAgent",
    "AGENT_REGISTRY",
    "register",
    "BacktestEngine",
    "BacktestResult",
    "compute_all",
    "math_primitives",
    "agents",
]
