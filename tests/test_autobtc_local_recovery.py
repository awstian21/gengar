import asyncio
import json
from dataclasses import replace

import pytest

from engine import live_pilot
from engine.modules import auto_btc
from engine.modules.auto_btc import AutoBTC


class _KillSwitch:
    async def check(self, *_args):
        return False


def _position():
    return {
        "title": "Bitcoin Up or Down", "direction": "UP",
        "signal_name": "SMA5_15M_BTC", "entry_price": 0.50,
        "stake": 1.0, "budget_reserved": 1.0, "size": 2.0,
        "ts": 1791491728, "market_slug": "btc-updown-15m-1791491400",
        "atr": 100.0, "execution_mode": "PAPER", "fee_rate": 0.072,
    }


def test_live_pilot_passes_distinct_session_and_relayer_identities_to_client(monkeypatch):
    calls = []
    monkeypatch.setenv("LIVE_PILOT", "true")
    monkeypatch.setattr(
        live_pilot,
        "CONFIG",
        replace(
            live_pilot.CONFIG,
            dry_run=False,
            poly_signature_type=3,
            poly_pilot_deposit_wallet_address="0xcA72912fBc17054bBA0e366189ea163689Ff1689",
            poly_private_key="0x" + "11" * 32,
            relayer_api_key_address="0x176fe77794c6C3FedDEA38F0baa4f431D5E83318",
        ),
    )
    monkeypatch.setattr(
        live_pilot, "create_live_client",
        lambda **kwargs: calls.append(kwargs) or (_ for _ in ()).throw(RuntimeError("client construction reached")),
    )

    # The session signer gets its CLOB scope from the Deposit Wallet.  It is
    # intentionally distinct from the Relayer credential identity.
    with pytest.raises(RuntimeError, match="client construction reached"):
        asyncio.run(live_pilot.main())

    assert calls[0]["private_key"] == "0x" + "11" * 32
    assert calls[0]["relayer_address"] == "0x176fe77794c6C3FedDEA38F0baa4f431D5E83318"


def test_restart_restores_position_then_resolves_journals_and_releases_budget(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    first = AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status-1.json"))
    first._open_positions = {"token-1": _position()}
    first._save_positions()

    second = AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status-2.json"))
    assert second._open_positions == {"token-1": _position()}
    assert second._deployed_usdc == 1.0

    async def resolved(*_args):
        return True, "gamma_closed_binary_outcome"

    releases = []
    async def release(token_id):
        releases.append(token_id)

    import core.event_bus as event_bus
    import core.telegram_alerts as telegram_alerts
    monkeypatch.setattr(second, "_get_final_outcome", resolved)
    monkeypatch.setattr(auto_btc._gb, "release", release)
    monkeypatch.setattr(event_bus.bus, "publish", lambda *_args, **_kwargs: asyncio.sleep(0))
    monkeypatch.setattr(telegram_alerts, "notify_trade_closed", lambda _event: None)

    asyncio.run(second._monitor_positions())

    assert second._open_positions == {}
    assert second._deployed_usdc == 0.0
    assert releases == ["token-1"]
    assert json.loads((tmp_path / second._positions_file).read_text()) == {}
    rows = [json.loads(line) for line in (tmp_path / second._journal_file).read_text().splitlines()]
    assert rows[0]["token_id"] == "token-1"
    assert rows[0]["outcome"] == "WIN"
