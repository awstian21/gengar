"""Minimal real-money pilot: AutoBTC only, isolated from the full engine."""

import asyncio
import logging
import os
import sys

from core.config import CONFIG
from core import live_bankroll
from core.polymarket_execution import create_live_client
from core.live_redeemer import LiveRedeemer
from engine.modules import auto_btc as auto_btc_module
from engine.modules.auto_btc import AutoBTC
from engine.modules.risk_manager import KillSwitch, ModuleKillSwitch


def _assert_wallet_signer() -> None:
    """Fail closed when the isolated Deposit Wallet session signer is unusable.

    The signer may intentionally differ from ``RELAYER_API_KEY_ADDRESS``.  The
    former is granted CLOB scope by the Deposit Wallet authorization, whereas
    the latter identifies a Relayer credential.  Comparing them would reject
    a valid, scoped session-signer setup before its authorization can be
    verified by Polymarket.
    """
    private_key = CONFIG.poly_private_key
    if not private_key:
        raise RuntimeError("live pilot requires POLYMARKET_PRIVATE_KEY")
    try:
        from eth_account import Account

        Account.from_key(private_key)
    except Exception as exc:
        raise RuntimeError("POLYMARKET_PRIVATE_KEY is invalid") from exc

def _configure_live_budget(bankroll: float) -> None:
    """Scale the validated BTC strategy to its actual funded collateral."""
    deployable = round(bankroll * 0.85, 2)
    auto_btc_module.TOTAL_BUDGET = deployable
    auto_btc_module.SUPPORTED_ASSETS["BTC"]["budget"] = deployable


async def _wait_for_block_monitor(block_monitor, timeout_s: float = 15.0) -> bool:
    """Avoid losing the first signal while the infrastructure guard warms up."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    while asyncio.get_running_loop().time() < deadline:
        if block_monitor.is_healthy:
            return True
        await asyncio.sleep(0.25)
    return bool(block_monitor.is_healthy)


async def main() -> None:
    if CONFIG.dry_run or os.environ.get("LIVE_PILOT", "false").lower() != "true":
        raise RuntimeError("live pilot requires DRY_RUN=false and LIVE_PILOT=true")
    pilot_wallet = CONFIG.poly_pilot_deposit_wallet_address
    if CONFIG.poly_signature_type != 3 or not pilot_wallet:
        raise RuntimeError("deposit wallet configuration is incomplete")
    _assert_wallet_signer()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    client = create_live_client(
        private_key=CONFIG.poly_private_key,
        wallet=pilot_wallet,
        builder_key=CONFIG.poly_builder_api_key,
        builder_secret=CONFIG.poly_builder_api_secret,
        builder_passphrase=CONFIG.poly_builder_api_passphrase,
        relayer_key=CONFIG.relayer_api_key,
        relayer_address=CONFIG.relayer_api_key_address,
    )

    snapshot = live_bankroll.refresh()
    if not 5.0 <= snapshot.clob_cash <= 25.0:
        raise RuntimeError(f"pilot bankroll outside approved range: ${snapshot.clob_cash:.2f}")
    _configure_live_budget(snapshot.clob_cash)

    from core.block_monitor import block_monitor
    from core.event_bus import bus
    from engine.modules import tg_commands, ws_broadcaster

    await bus.connect()
    block_task = asyncio.create_task(block_monitor.run(), name="block-monitor")
    if not await _wait_for_block_monitor(block_monitor):
        logging.warning(
            "[AUTO_BTC_LIVE] Block monitor did not become healthy during startup; "
            "the kill switch will keep order placement blocked until it does."
        )
    shared = KillSwitch()
    pilot_ks = ModuleKillSwitch(
        shared,
        max_daily_loss=CONFIG.max_daily_loss_usdc,
        module_name="AUTO_BTC_LIVE",
    )
    auto_btc = AutoBTC(
        client=client,
        kill_switch=pilot_ks,
        live_bankroll=snapshot.clob_cash,
    )
    redeemer = LiveRedeemer(client, pilot_wallet)

    logging.critical(
        "[AUTO_BTC_LIVE] ACTIVE | assets=%s | candidates=%s | fractional Kelly=%s | "
        "deployable=$%.2f | bankroll=$%.2f",
        ",".join(auto_btc._assets),
        auto_btc._live_candidates,
        CONFIG.kelly_fraction,
        auto_btc_module.TOTAL_BUDGET,
        snapshot.clob_cash,
    )
    await asyncio.gather(
        block_task,
        auto_btc.run(),
        redeemer.run(),
        tg_commands.run(),
        ws_broadcaster.run(),
        live_bankroll.start_refresh_loop(),
    )


if __name__ == "__main__":
    asyncio.run(main())
