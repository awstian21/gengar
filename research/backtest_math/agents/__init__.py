"""
agents/__init__.py — Auto-import all agent modules to populate AGENT_REGISTRY.

Drop a new agent file here and import it below — that's all.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

from .crypto_momentum import CryptoMomentumAgent
from .sports_kelly import SportsKellyAgent

__all__ = ["CryptoMomentumAgent", "SportsKellyAgent"]
