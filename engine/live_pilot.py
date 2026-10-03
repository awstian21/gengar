"""Minimal real-money pilot: AutoBTC only, isolated from the full engine."""

import asyncio
import logging
import os
import sys

from py_clob_client.client import ClobClient

from core.config import CONFIG
from core import live_bankroll
from engine.modules.auto_btc import AutoBTC
from engine.modules.risk_manager import KillSwitch, ModuleKillSwitch


def _derive_signer_address(private_key: str) -> str:
    from eth_account import Account

    return Account.from_key(private_key).address


def _assert_account_identity() -> None:
    """Prevent mixing a new relayer key with an old account signer."""
    if not CONFIG.relayer_api_key_address:
        return
    if not CONFIG.poly_private_key:
        raise RuntimeError(
            "live pilot requires SIGNER_PRIVATE_KEY matching RELAYER_API_KEY_ADDRESS; "
            "legacy POLY_PRIVATE_KEY was removed from the active config"
        )
    signer = _derive_signer_address(CONFIG.poly_private_key)
    if signer.lower() != CONFIG.relayer_api_key_address.lower():
        raise RuntimeError(
            "relayer key address does not match configured signer: "
            f"signer={signer} relayer={CONFIG.relayer_api_key_address}"
        )


async def main() -> None:
    if CONFIG.dry_run or os.environ.get("LIVE_PILOT", "false").lower() != "true":
        raise RuntimeError("live pilot requires DRY_RUN=false and LIVE_PILOT=true")
    if CONFIG.poly_signature_type != 3 or not CONFIG.poly_account_wallet_address:
        raise RuntimeError("deposit wallet configuration is incomplete")
    _assert_account_identity()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    client = ClobClient(
        "https://clob.polymarket.com",
        key=CONFIG.poly_private_key,
        chain_id=137,
        signature_type=CONFIG.poly_signature_type,
        funder=CONFIG.poly_account_wallet_address,
    )
    client.set_api_creds(client.create_or_derive_api_creds())

    snapshot = live_bankroll.refresh()
    if not 5.0 <= snapshot.clob_cash <= 25.0:
        raise RuntimeError(f"pilot bankroll outside approved range: ${snapshot.clob_cash:.2f}")

    from core.block_monitor import block_monitor
    from core.event_bus import bus
    from engine.modules import tg_commands, ws_broadcaster

    await bus.connect()
    shared = KillSwitch()
    pilot_ks = ModuleKillSwitch(shared, max_daily_loss=2.0, module_name="AUTO_BTC_PILOT")
    auto_btc = AutoBTC(client=client, kill_switch=pilot_ks)

    logging.critical(
        "[LIVE_PILOT] ACTIVE | AutoBTC BTC-only | dual-TF required | "
        "$1 max/trade | 1 position | $2 daily loss | bankroll=$%.2f",
        snapshot.clob_cash,
    )
    await asyncio.gather(
        block_monitor.run(),
        auto_btc.run(),
        tg_commands.run(),
        ws_broadcaster.run(),
        live_bankroll.start_refresh_loop(),
    )


if __name__ == "__main__":
    asyncio.run(main())
