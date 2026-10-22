import os
import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from engine import live_pilot
from engine.modules import auto_btc
from engine.modules.auto_btc import AutoBTC


def test_live_pilot_uses_btc_only_and_test_status_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    status_path = tmp_path / "auto_btc_status.json"
    with patch.dict(os.environ, {"LIVE_PILOT": "true"}):
        bot = AutoBTC(
            client=object(),
            kill_switch=object(),
            status_file=str(status_path),
        )

    assert list(bot._assets) == ["BTC"]
    assert bot._positions_file.endswith("auto_btc_positions_live_pilot.json")
    assert bot._journal_file.endswith("auto_btc_journal_live_pilot.jsonl")
    assert bot._status_file == str(status_path)
    assert status_path.exists()


def test_live_pilot_candidates_add_only_eth(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    with patch.dict(os.environ, {"LIVE_PILOT": "true", "LIVE_AUTOBTC_CANDIDATES": "true"}):
        bot = AutoBTC(client=object(), kill_switch=object(), status_file=str(tmp_path / "status.json"))

    assert list(bot._assets) == ["BTC", "ETH"]
    assert bot._live_candidates is True


def test_candidate_probabilities_are_specific_to_the_validated_holdout_signals():
    assert auto_btc.signal_win_probability("RSI_15M_BTC") is None
    assert auto_btc.signal_win_probability("BB_STOCHRSI_15M_ETH") is None
    original_config = auto_btc.CONFIG
    auto_btc.CONFIG = replace(auto_btc.CONFIG, dry_run=False)
    with patch.dict(os.environ, {"LIVE_PILOT": "true", "LIVE_AUTOBTC_CANDIDATES": "true"}):
        bot = AutoBTC(client=object(), kill_switch=object())
    auto_btc.CONFIG = original_config
    assert bot._signal_win_probability("RSI_15M_BTC") == 0.565
    assert bot._signal_win_probability("BB_STOCHRSI_15M_ETH") == 0.560
    assert bot._signal_win_probability("BB_STOCHRSI_DUAL_TF_ETH") is None


def test_live_candidate_stake_covers_five_share_minimum_at_price_cap():
    assert auto_btc.LIVE_CANDIDATE_STAKE >= 5 * auto_btc.MAX_ENTRY_PRICE


def test_dry_run_does_not_enable_live_pilot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LIVE_PILOT", "true")
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    bot = AutoBTC(client=object(), kill_switch=object(),
                  status_file=str(tmp_path / "status.json"))
    assert bot._live_pilot is False
    assert "live_pilot" not in bot._positions_file


def test_autobtc_does_not_exclude_any_utc_hour():
    assert auto_btc.EXCLUDED_HOURS_UTC == []


def test_autobtc_regime_has_enough_completed_candles(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    bot = AutoBTC(client=None, kill_switch=object(), status_file=str(tmp_path / "status.json"))
    assert auto_btc.REGIME_CANDLES_15M >= 51
    candles = [
        {"ts": i * 900000, "open": 100 + .1 * i, "high": 100.3 + .1 * i,
         "low": 99.7 + .1 * i, "close": 100 + .1 * i, "volume": 100.0}
        for i in range(auto_btc.REGIME_CANDLES_15M)
    ]
    signals = bot._get_signals(candles, candles[-30:])
    assert signals["regime"] != "unknown"


def test_live_pilot_rejects_invalid_wallet_signer(monkeypatch):
    monkeypatch.setattr(
        live_pilot,
        "CONFIG",
        replace(
            live_pilot.CONFIG,
            poly_private_key="not-a-private-key",
        ),
    )
    try:
        live_pilot._assert_wallet_signer()
    except RuntimeError as exc:
        assert str(exc) == "POLYMARKET_PRIVATE_KEY is invalid"
    else:
        raise AssertionError("expected invalid signer to fail")


def test_live_pilot_rejects_missing_wallet_signer(monkeypatch):
    monkeypatch.setattr(
        live_pilot,
        "CONFIG",
        replace(
            live_pilot.CONFIG,
            poly_private_key="",
        ),
    )

    try:
        live_pilot._assert_wallet_signer()
    except RuntimeError as exc:
        assert str(exc) == "live pilot requires POLYMARKET_PRIVATE_KEY"
    else:
        raise AssertionError("expected missing signer to fail")


def test_live_pilot_accepts_wallet_signer(monkeypatch):
    monkeypatch.setattr(
        live_pilot,
        "CONFIG",
        replace(
            live_pilot.CONFIG,
            poly_private_key="0x" + "11" * 32,
        ),
    )
    live_pilot._assert_wallet_signer()


def test_live_pilot_allows_distinct_session_signer_and_relayer_identity(monkeypatch):
    """Deposit Wallet session authorization intentionally keeps these separate."""
    monkeypatch.setattr(
        live_pilot,
        "CONFIG",
        replace(
            live_pilot.CONFIG,
            poly_private_key="0x" + "11" * 32,
            relayer_api_key_address="0x176fe77794c6C3FedDEA38F0baa4f431D5E83318",
        ),
    )

    live_pilot._assert_wallet_signer()


def test_live_budget_scales_to_current_collateral(monkeypatch):
    monkeypatch.setattr(auto_btc, "TOTAL_BUDGET", 300.0)
    monkeypatch.setattr(auto_btc, "MAX_OPEN_POS", 16)
    monkeypatch.setitem(auto_btc.SUPPORTED_ASSETS["BTC"], "budget", 55.0)

    live_pilot._configure_live_budget(16.850295)

    assert auto_btc.TOTAL_BUDGET == 14.32
    assert auto_btc.SUPPORTED_ASSETS["BTC"]["budget"] == 14.32


class _FakeKillSwitch:
    async def check(self, *_args):
        return False


class _FakeBudget:
    def __init__(self, calls):
        self.calls = calls

    async def reserve(self, trade_id, amount, module):
        self.calls.append(("reserve", trade_id, amount, module))
        return True

    async def release(self, trade_id):
        self.calls.append(("release", trade_id))


class _AcceptedClient:
    def __init__(self, calls):
        self.calls = calls

    def place_market_order(self, **kwargs):
        self.calls.append(("place_market_order", kwargs))
        return SimpleNamespace(ok=True, order_id="order-1")


class _RejectedClient:
    def __init__(self, calls):
        self.calls = calls

    def place_market_order(self, **kwargs):
        self.calls.append(("place_market_order", kwargs))
        return SimpleNamespace(ok=False, message="no fill")


class _FilledClient(_AcceptedClient):
    def place_market_order(self, **kwargs):
        self.calls.append(("place_market_order", kwargs))
        return SimpleNamespace(
            ok=True, order_id="order-filled", making_amount="0.96", taking_amount="1.92",
        )


async def _noop_publish(*_args, **_kwargs):
    return None


def test_autobtc_reserves_before_live_order_and_persists(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))

    import core.telegram_alerts as telegram_alerts
    import core.event_bus as event_bus

    monkeypatch.setattr(
        telegram_alerts,
        "notify_trade_opened",
        lambda _data: asyncio.create_task(asyncio.sleep(0)),
    )
    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)

    bot = AutoBTC(
        client=_AcceptedClient(calls),
        kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(
        bot._place_trade(
            "UP",
            "token-1",
            0.5,
            1.0,
            "Bitcoin Up or Down",
            "BB_STOCHRSI_15M_BTC",
            100.0,
            False,
        )
    )

    assert calls[0][0] == "reserve"
    assert calls[1][0] == "place_market_order"
    assert "token-1" in bot._open_positions
    assert bot._open_positions["token-1"]["stake"] == 1.0


def test_autobtc_releases_budget_when_live_order_rejected(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))

    bot = AutoBTC(
        client=_RejectedClient(calls),
        kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(
        bot._place_trade(
            "UP",
            "token-1",
            0.5,
            1.0,
            "Bitcoin Up or Down",
            "BB_STOCHRSI_15M_BTC",
            100.0,
            False,
        )
    )

    assert [c[0] for c in calls] == ["reserve", "place_market_order", "release"]
    assert bot._open_positions == {}


def test_autobtc_records_actual_sdk_fill_under_reserved_spend(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))

    import core.event_bus as event_bus
    import core.telegram_alerts as telegram_alerts

    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)
    monkeypatch.setattr(
        telegram_alerts, "notify_trade_opened",
        lambda _data: asyncio.create_task(asyncio.sleep(0)),
    )
    bot = AutoBTC(
        client=_FilledClient(calls), kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(bot._place_trade(
        "UP", "token-filled", 0.50, 1.0, "Bitcoin Up or Down",
        "BB_STOCHRSI_15M_BTC", 100.0, False,
    ))

    pos = bot._open_positions["token-filled"]
    assert calls[0][2] == 1.0
    assert calls[1][1]["max_spend"] == "1.00"
    assert pos["stake"] == 0.96
    assert pos["size"] == 1.92
    assert pos["entry_price"] == 0.5
    assert pos["budget_reserved"] == 1.0
    assert bot._deployed_usdc == 1.0


def test_autobtc_bumps_fractional_kelly_to_exchange_minimum(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))

    import core.event_bus as event_bus
    import core.telegram_alerts as telegram_alerts

    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)
    monkeypatch.setattr(
        telegram_alerts,
        "notify_trade_opened",
        lambda _data: asyncio.create_task(asyncio.sleep(0)),
    )
    bot = AutoBTC(
        client=_AcceptedClient(calls),
        kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(
        bot._place_trade(
            "UP", "token-kelly", 0.50, 0.67, "Bitcoin Up or Down",
            "BB_STOCHRSI_15M_BTC", 100.0, False,
        )
    )

    assert float(calls[1][1]["amount"]) == 1.0


def test_autobtc_uses_bounded_one_cent_fok_price_buffer(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))

    import core.event_bus as event_bus
    import core.telegram_alerts as telegram_alerts

    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)
    monkeypatch.setattr(
        telegram_alerts,
        "notify_trade_opened",
        lambda _data: asyncio.create_task(asyncio.sleep(0)),
    )
    bot = AutoBTC(
        client=_AcceptedClient(calls),
        kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(
        bot._place_trade(
            "UP", "token-buffer", 0.50, 1.0, "Bitcoin Up or Down",
        "BB_STOCHRSI_15M_BTC", 100.0, False,
        )
    )

    assert calls[1][1]["max_price"] == "0.51"
    assert bot._open_positions["token-buffer"]["entry_price"] == 0.51


class _HealthyAfterTwoChecks:
    def __init__(self):
        self.checks = 0

    @property
    def is_healthy(self):
        self.checks += 1
        return self.checks >= 3


def test_live_pilot_waits_for_block_monitor_before_autobtc_starts():
    monitor = _HealthyAfterTwoChecks()
    assert asyncio.run(live_pilot._wait_for_block_monitor(monitor, timeout_s=1.0))
    assert monitor.checks >= 3


def test_win_probability_is_bound_to_exact_historical_signal():
    assert auto_btc.signal_win_probability("BB_STOCHRSI_15M_BTC") == 0.712
    assert auto_btc.signal_win_probability("SMA5_15M_BTC") is None
    assert auto_btc.SMA5_HISTORICAL_DIRECTIONAL_WR == 0.762
    assert auto_btc.signal_win_probability("BB_STOCHRSI_DUAL_TF_BTC") == 0.889
    assert auto_btc.signal_win_probability("RSI_15M_BTC") is None
    assert auto_btc.signal_win_probability("BB_5M_BTC") is None
    assert auto_btc.signal_win_probability("SMA5_15M_ETH") is None


def test_unvalidated_rsi_cannot_place_live_order(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    bot = AutoBTC(
        client=_AcceptedClient(calls), kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(bot._place_trade(
        "UP", "token-rsi", 0.50, 1.0, "Bitcoin Up or Down",
        "RSI_15M_BTC", 100.0, False,
    ))

    assert calls == []
    assert bot._open_positions == {}
    import json
    assert json.loads((tmp_path / "status.json").read_text())["last_action"] == "skip_missing_signal_probability"


def test_unvalidated_rsi_paper_entry_has_no_projected_ev(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    import core.telegram_alerts as telegram_alerts
    import core.event_bus as event_bus
    monkeypatch.setattr(telegram_alerts, "notify_trade_opened", lambda _data: None)
    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)
    bot = AutoBTC(
        client=_AcceptedClient(calls), kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )

    asyncio.run(bot._place_trade(
        "UP", "token-rsi-paper", 0.50, 1.0, "Bitcoin Up or Down",
        "RSI_15M_BTC", 100.0, False,
        topdown_context={
            "daily_bias": "DOWN", "macro_alignment": "ALIGNED",
            "frames": {
                frame: {"bias": "DOWN", "closed_at_ms": 1}
                for frame in ("1M", "1w", "1d", "4h", "1h", "15m", "5m")
            },
        },
        market_pain_context={
            "perps": {"crowded_side": "LONGS", "confidence_adjustment": None},
            "options": {"expiries": [{"max_pain_usd": 100}], "confidence_adjustment": None},
        },
    ))

    assert [c[0] for c in calls] == ["reserve"]
    position = bot._open_positions["token-rsi-paper"]
    assert position["p_win_estimated"] is None
    assert position["ev_model_usdc"] is None
    assert position["topdown_context"]["daily_bias"] == "DOWN"
    assert position["topdown_signal_context"]["daily_relation"] == "AGAINST_DAILY"
    assert position["market_pain_context"]["perps"]["crowded_side"] == "LONGS"
    import json
    journal = json.loads((tmp_path / bot._journal_file).read_text().splitlines()[-1])
    assert journal["p_win_estimated"] is None
    assert journal["ev_model_usdc"] is None
    assert journal["topdown_signal_context"]["opposing_timeframes"] == 4
    assert journal["market_pain_context"]["options"]["expiries"][0]["max_pain_usd"] == 100


def test_paper_entry_requires_book_minimum_and_depth(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    bot = AutoBTC(
        client=_AcceptedClient(calls), kill_switch=_FakeKillSwitch(),
        status_file=str(tmp_path / "status.json"),
    )
    import time
    import json
    bot._quote_cache["paper"] = {
        "best_ask": 0.50, "best_bid": 0.49, "spread": 0.01,
        "quoted_at": time.time(), "min_order_size": 5,
        "ask_depth_usdc_at_cap": 10.0,
    }
    asyncio.run(bot._place_trade(
        "UP", "paper", 0.50, 1.0, "Bitcoin Up or Down",
        "RSI_15M_BTC", 100.0, False,
    ))
    assert json.loads((tmp_path / "status.json").read_text())["last_action"] == "skip_order_below_min_shares"
    bot._quote_cache["paper"]["min_order_size"] = 1
    bot._quote_cache["paper"]["ask_depth_usdc_at_cap"] = 0.5
    asyncio.run(bot._place_trade(
        "UP", "paper", 0.50, 1.0, "Bitcoin Up or Down",
        "RSI_15M_BTC", 100.0, False,
    ))
    assert json.loads((tmp_path / "status.json").read_text())["last_action"] == "skip_insufficient_book_depth"
    assert calls == []


def test_live_pilot_uses_only_validated_stochrsi_bollinger_core():
    assert auto_btc.LIVE_PILOT_VALIDATED_CORE_ONLY is True


def test_sma5_is_paper_only_even_when_place_trade_is_called_directly(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    bot = AutoBTC(_AcceptedClient(calls), _FakeKillSwitch(), status_file=str(tmp_path / "status.json"))

    asyncio.run(bot._place_trade(
        "UP", "sma5-live", 0.50, 1.0, "Bitcoin Up or Down",
        "SMA5_15M_BTC", 100.0, False,
    ))

    assert calls == []
    assert bot._open_positions == {}
    assert json.loads((tmp_path / "status.json").read_text())["last_action"] == "skip_paper_only_signal"


def test_explicit_sma_pilot_can_place_only_the_bounded_btc_sma_signal(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    import core.event_bus as event_bus
    import core.telegram_alerts as telegram_alerts
    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)
    monkeypatch.setattr(telegram_alerts, "notify_trade_opened", lambda _data: None)

    with patch.dict(os.environ, {
        "LIVE_PILOT": "true",
        "LIVE_AUTOBTC_SMA_PILOT": "true",
        "LIVE_AUTOBTC_CANDIDATES": "false",
    }):
        bot = AutoBTC(_AcceptedClient(calls), _FakeKillSwitch(), status_file=str(tmp_path / "status.json"))
        assert bot._live_sma_pilot is True
        assert bot._live_candidates is False
        assert bot._signal_win_probability("SMA5_15M_BTC") == 0.558
        assert bot._signal_win_probability("SMA5_15M_ETH") is None
        asyncio.run(bot._place_trade(
            "UP", "sma5-pilot", 0.50, 7.0, "Bitcoin Up or Down",
            "SMA5_15M_BTC", 100.0, False,
        ))

    assert [call[0] for call in calls[:2]] == ["reserve", "place_market_order"]
    assert bot._open_positions["sma5-pilot"]["stake"] == auto_btc.LIVE_CANDIDATE_STAKE


def test_paper_ledger_is_append_only_and_records_rejected_candidate(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    bot = AutoBTC(_AcceptedClient(calls), _FakeKillSwitch(), status_file=str(tmp_path / "status.json"))

    asyncio.run(bot._place_trade(
        "UP", "paper-reject", 0.90, 2.0, "Bitcoin Up or Down",
        "SMA5_15M_BTC", 100.0, False,
    ))

    rows = [json.loads(line) for line in (tmp_path / bot._paper_ledger_file).read_text().splitlines()]
    assert [row["event"] for row in rows] == ["candidate", "gate_decision"]
    assert rows[0]["candidate_id"] == rows[1]["candidate_id"]
    assert rows[0]["experiment_id"] == auto_btc.PAPER_EXPERIMENT_ID
    assert rows[1]["decision"] == "rejected"
    assert rows[1]["reason"] == "price_out_of_band"
    assert rows[1]["simulated_fok"] is False


def test_paper_snapshot_failure_releases_simulated_reservation_and_latches_incident(tmp_path, monkeypatch):
    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    monkeypatch.setattr(auto_btc, "_gb", _FakeBudget(calls))
    import core.event_bus as event_bus
    import core.telegram_alerts as telegram_alerts
    monkeypatch.setattr(event_bus.bus, "publish", _noop_publish)
    monkeypatch.setattr(telegram_alerts, "notify_trade_opened", lambda _data: None)
    bot = AutoBTC(_AcceptedClient(calls), _FakeKillSwitch(), status_file=str(tmp_path / "status.json"))
    monkeypatch.setattr(bot, "_save_positions", lambda: False)

    asyncio.run(bot._place_trade(
        "UP", "paper-incident", 0.50, 1.0, "Bitcoin Up or Down",
        "SMA5_15M_BTC", 100.0, False,
    ))

    assert bot._persistence_incident is True
    assert bot._open_positions == {}
    assert [call[0] for call in calls] == ["reserve", "release"]
    incident = json.loads((tmp_path / bot._journal_file).read_text().splitlines()[-1])
    assert incident["event"] == "persistence_incident"
    rows = [json.loads(line) for line in (tmp_path / bot._paper_ledger_file).read_text().splitlines()]
    assert rows[-1]["event"] == "gate_decision"
    assert rows[-1]["reason"] == "open_position_snapshot_failed"
