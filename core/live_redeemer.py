"""Redeem resolved, valuable AutoBTC positions through the current Polymarket SDK."""
from __future__ import annotations

import asyncio
import logging
from typing import Any


class LiveRedeemer:
    """Return resolved winning shares to collateral without broad approvals."""

    def __init__(self, client: Any, wallet: str, *, interval_s: float = 60.0) -> None:
        self._client = client
        self._wallet = wallet
        self._interval_s = interval_s
        self._approval_checked = False

    def _redeem_adapter_approval_is_missing(self) -> bool:
        state = self._client.get_trading_approvals_state()
        missing = getattr(state, "missing", {}) or {}
        erc1155 = missing.get("erc1155", ()) if isinstance(missing, dict) else ()
        conditional = self._client._ctx.environment_config.conditional_tokens.lower()
        adapter = self._client._ctx.environment_config.collateral_adapter.lower()
        return any(
            str(item.get("token_address", "")).lower() == conditional
            and str(item.get("operator", "")).lower() == adapter
            for item in erc1155
        )

    def ensure_redeem_approval(self) -> None:
        """Approve only the CTF collateral adapter when it is missing."""
        if self._approval_checked:
            return
        if self._redeem_adapter_approval_is_missing():
            cfg = self._client._ctx.environment_config
            handle = self._client.approve_erc1155_for_all(
                token_address=cfg.conditional_tokens,
                operator_address=cfg.collateral_adapter,
                metadata="Enable AutoBTC CTF redemption",
            )
            handle.wait()
            logging.info("[REDEEMER] CTF collateral-adapter approval confirmed")
        self._approval_checked = True

    def redeem_available_once(self) -> list[str]:
        """Redeem only positions with a positive resolved value."""
        self.ensure_redeem_approval()
        submitted: list[str] = []
        paginator = self._client.list_positions(
            user=self._wallet,
            status="REDEEMABLE",
            page_size=100,
        )
        for position in paginator.iter_items():
            value = float(getattr(position, "current_value", 0) or 0)
            condition_id = str(getattr(position, "condition_id", "") or "")
            if value < 0.01 or not condition_id:
                continue
            outcome = self._client.redeem_positions(
                condition_id=condition_id,
                metadata="Redeem resolved AutoBTC winner",
            ).wait()
            submitted.append(str(getattr(outcome, "transaction_hash", "")))
            logging.info("[REDEEMER] redeemed %.4f for condition %s", value, condition_id[:10])
        return submitted

    async def run(self) -> None:
        """Poll after startup; redemption failures never stop trading."""
        logging.info("[REDEEMER] live AutoBTC redemption loop started")
        while True:
            try:
                await asyncio.get_running_loop().run_in_executor(None, self.redeem_available_once)
            except Exception as exc:
                logging.warning("[REDEEMER] scan failed: %s", exc)
            await asyncio.sleep(self._interval_s)
