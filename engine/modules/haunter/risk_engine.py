"""
risk_engine.py — Haunter position sizing and risk controls.
"""
import logging
import math
import time

from engine.modules.gas_oracle import GasOracle

MAX_RISK_USDC = 1.00    # hard max loss per trade
MAX_GAS_USDC  = 0.15    # cancel if gas exceeds this
COOLDOWN_S    = 60      # seconds between trades

class RiskEngine:
    def __init__(self, budget_usdc: float, gas_oracle: GasOracle):
        self._budget      = budget_usdc
        self._gas_oracle  = gas_oracle
        self._spent       = 0.0
        self._pnl         = 0.0
        self._last_trade  = 0.0

    async def size_trade(self, ask: float) -> tuple[int, float] | None:
        """
        Returns (shares, actual_usdc) or None if trade should be skipped.
        S = floor((MAX_RISK_USDC - G) / ask)
        """
        now = time.time()

        # Cooldown check
        if now - self._last_trade < COOLDOWN_S:
            remaining = COOLDOWN_S - (now - self._last_trade)
            logging.debug(f"[RISK] Cooldown activo — {remaining:.0f}s restantes")
            return None

        # Budget check
        if self._spent >= self._budget:
            logging.debug(f"[RISK] Budget agotado ${self._spent:.2f}/${self._budget:.2f}")
            return None

        # Gas estimate
        try:
            gas_usdc = await self._gas_oracle.estimate_usdc("buy_order")
        except Exception:
            gas_usdc = 0.05   # fallback

        if gas_usdc > MAX_GAS_USDC:
            logging.info(f"[RISK] Gas muy alto ${gas_usdc:.4f} > ${MAX_GAS_USDC} — cancelando")
            return None

        # Size formula
        available_risk = MAX_RISK_USDC - gas_usdc
        if available_risk <= 0:
            return None

        shares = math.floor(available_risk / ask)
        if shares < 1:
            logging.debug(f"[RISK] Shares < 1 (ask={ask:.3f} risk_available={available_risk:.3f})")
            return None

        actual_usdc = round(shares * ask, 4)

        # Don't exceed remaining budget
        remaining_budget = self._budget - self._spent
        if actual_usdc > remaining_budget:
            shares = math.floor(remaining_budget / ask)
            if shares < 1:
                return None
            actual_usdc = round(shares * ask, 4)

        logging.info(f"[RISK] OK: {shares} shares @ ${ask:.3f} = ${actual_usdc:.4f} (gas=${gas_usdc:.4f})")
        return shares, actual_usdc

    def record_trade(self, usdc_spent: float) -> None:
        self._spent      += usdc_spent
        self._last_trade  = time.time()

    def record_close(self, pnl: float) -> None:
        self._pnl += pnl

    @property
    def spent_today(self) -> float:
        return self._spent

    @property
    def pnl_session(self) -> float:
        return self._pnl
