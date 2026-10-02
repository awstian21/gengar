"""
World Cup Intelligence Subagent
================================
Microservice architecture for WC 2026, Copa América & NBA predictions.

Services (each <300 lines, loosely coupled via Redis pub/sub):
  wc_data_fetcher    — discovers WC/Copa/NBA markets on Gamma API
  wc_wallet_scout    — finds soccer expert wallets, writes soccer_experts.json
  wc_odds_tracker    — tracks price history, emits momentum signals
  wc_brain           — central coordinator, maintains team ratings + state
  wc_signal_generator — generates actionable trade signals → EliteCopyTrader

Usage:
    from engine.modules.wc.wc_brain import WCBrain
    brain = WCBrain(event_bus=bus)
    await brain.run()   # starts all sub-services internally
"""

from engine.modules.wc.wc_brain import WCBrain

__all__ = ["WCBrain"]
