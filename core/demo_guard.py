"""Process-wide execution guard for demo sessions."""

from __future__ import annotations

import logging
import uuid

from core.models import KillSwitchState


def install_clob_demo_guard(client_cls) -> None:
    """Replace every CLOB order submission entry point with a simulated fill."""
    if getattr(client_cls, "_gengar_demo_guard", False):
        return

    def _simulated_post_order(self, *args, **kwargs):
        order_id = f"DRY-RUN-{uuid.uuid4().hex[:12]}"
        logging.warning("[DEMO_GUARD] CLOB order blocked and simulated: %s", order_id)
        return {
            "success": True,
            "orderID": order_id,
            "status": "simulated",
            "dry_run": True,
        }

    def _simulated_post_orders(self, orders, *args, **kwargs):
        return [_simulated_post_order(self, order) for order in orders]

    client_cls.post_order = _simulated_post_order
    client_cls.post_orders = _simulated_post_orders
    client_cls._gengar_demo_guard = True


class DemoKillSwitch:
    """KillSwitch-compatible no-op used only behind the process-wide order lock."""

    def __init__(self):
        self.state = KillSwitchState()

    async def check(self, _poly_spread: float, _gap_pct: float) -> bool:
        return False

    async def record_loss(self, _loss_usdc: float) -> None:
        return None

    def reset_daily(self) -> None:
        self.state = KillSwitchState()
