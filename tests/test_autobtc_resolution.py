import asyncio
import json
from dataclasses import replace

import pytest

from core.autobtc_resolution import legacy_market_slug, market_asset_ids, resolved_token_won
from engine.modules import auto_btc
from research.audit_autobtc_paper_evidence import pair_quote_captured_btc


def test_resolution_requires_closed_binary_market_and_matching_token():
    market = {
        "version": "v1",
        "closed": True,
        "clobTokenIds": '["up", "down"]',
        "outcomePrices": '["1", "0"]',
    }
    assert resolved_token_won(market, "up") is True
    assert resolved_token_won(market, "down") is False
    assert resolved_token_won(market, "other") is None
    assert resolved_token_won({**market, "closed": False}, "up") is None
    assert resolved_token_won({**market, "outcomePrices": '["0.98", "0.02"]'}, "up") is None
    assert resolved_token_won({**market, "outcomePrices": '["1", "1"]'}, "up") is None
    v2 = {**market, "version": "v2", "positionIds": ["v2-up", "v2-down"]}
    assert market_asset_ids(v2) == ["v2-up", "v2-down"]
    assert resolved_token_won(v2, "v2-down") is False
    assert resolved_token_won({**market, "version": "v3"}, "up") is None


def test_legacy_slug_uses_entry_window_and_signal_asset():
    position = {"signal_name": "RSI_15M_BTC", "ts": 1791491728}
    assert legacy_market_slug(position) == "btc-updown-15m-1791491400"
    assert legacy_market_slug({"signal_name": "DAILY_BTC", "ts": 1791491728}) is None


class _Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def json(self):
        return self.payload


class _Session:
    def __init__(self, payload):
        self.payload = payload
        self.urls = []

    def get(self, url, **_kwargs):
        self.urls.append(url)
        return _Response(self.payload)


class _KillSwitch:
    async def check(self, *_args):
        return False


def test_monitor_waits_for_final_result_even_if_book_price_extreme(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    bot = auto_btc.AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status.json"))
    bot._open_positions = {"up": {
        "title": "BTC market", "direction": "UP", "signal_name": "RSI_15M_BTC",
        "entry_price": 0.50, "stake": 1.0, "size": 0.0, "ts": 1791491728,
        "market_slug": "btc-updown-15m-1791491400", "atr": 100,
    }}
    session = _Session({"markets": [{
        "version": "v1", "closed": False, "clobTokenIds": '["up", "down"]',
        "outcomePrices": '["0.99", "0.01"]',
    }]})
    async def get_session():
        return session
    async def extreme_quote(_token):
        raise AssertionError("book price must not determine settlement")
    monkeypatch.setattr(bot, "_get_session", get_session)
    monkeypatch.setattr(bot, "_get_market_price", extreme_quote)

    asyncio.run(bot._monitor_positions())

    assert "up" in bot._open_positions
    assert not (tmp_path / bot._journal_file).exists()
    assert session.urls == ["https://gamma-api.polymarket.com/events/slug/btc-updown-15m-1791491400"]


def test_book_quote_records_minimum_and_depth_at_fok_cap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    bot = auto_btc.AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status.json"))
    session = _Session({
        "asks": [
            {"price": "0.53", "size": "100"},
            {"price": "0.51", "size": "10"},
            {"price": "0.50", "size": "8"},
        ],
        "bids": [{"price": "0.49", "size": "9"}],
        "min_order_size": "5",
    })
    async def get_session():
        return session
    monkeypatch.setattr(bot, "_get_session", get_session)

    quote = asyncio.run(bot._get_market_quote("up"))

    assert quote["best_ask"] == 0.50
    assert quote["depth_price_cap"] == 0.51
    assert quote["ask_depth_usdc_at_cap"] == pytest.approx(9.1)
    assert quote["min_order_size"] == 5.0


def test_monitor_retains_settled_position_when_journal_write_fails(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    bot = auto_btc.AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status.json"))
    bot._open_positions = {"up": {
        "title": "BTC market", "direction": "UP", "signal_name": "RSI_15M_BTC",
        "entry_price": 0.50, "stake": 1.0, "size": 0.0, "ts": 1791491728,
        "market_slug": "btc-updown-15m-1791491400", "atr": 100,
    }}
    async def resolved(*_args):
        return True, "gamma_closed_binary_outcome"
    monkeypatch.setattr(bot, "_get_final_outcome", resolved)
    monkeypatch.setattr(bot, "_journal_write", lambda _entry: False)

    asyncio.run(bot._monitor_positions())

    assert "up" in bot._open_positions
    assert bot._total_trades == 0
    assert bot._journaled_resolved == set()


def test_journal_dedup_uses_matching_live_file_and_token(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    monkeypatch.setenv("LIVE_PILOT", "true")
    path = tmp_path / "logs" / "auto_btc_journal_live_pilot.jsonl"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"title": "same title", "token_id": "token-a", "outcome": "WIN"}) + "\n"
        + json.dumps({"title": "same title", "token_id": "token-b", "outcome": "LOSS"}) + "\n"
        + json.dumps({"title": "same title", "signal": "SMA5_15M_SOL", "direction": "DOWN", "outcome": "LOSS"}) + "\n",
        encoding="utf-8",
    )
    bot = auto_btc.AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status.json"))
    assert bot._journaled_resolved == {
        "token:token-a", "token:token-b", "legacy:same title:SMA5_15M_SOL:DOWN",
    }
    assert "legacy:same title:RSI_15M_SOL:UP" not in bot._journaled_resolved


def test_same_title_positions_each_get_a_resolution_row(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    import core.telegram_alerts as telegram_alerts
    import core.event_bus as event_bus
    monkeypatch.setattr(telegram_alerts, "notify_trade_closed", lambda _event: None)
    async def publish(*_args):
        return None
    async def release(_token):
        return None
    monkeypatch.setattr(event_bus.bus, "publish", publish)
    monkeypatch.setattr(auto_btc._gb, "release", release)
    bot = auto_btc.AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status.json"))
    bot._open_positions = {
        token: {
            "title": "same title", "direction": "UP", "signal_name": "SMA5_15M_BTC",
            "entry_price": 0.5, "stake": 1.0, "size": 0.0, "ts": 1791491728,
            "market_slug": "btc-updown-15m-1791491400", "atr": 100,
            "experiment_id": auto_btc.PAPER_EXPERIMENT_ID,
            "candidate_id": f"candidate-{token}",
            "rsi_oi_context": {"label": "flush_candidate", "shadow_decision": "ALLOW"},
            "market_pain_context": {
                "perps": {"crowded_side": "LONGS"},
                "options": {"expiries": [{"max_pain_usd": 83_000}]},
            },
        }
        for token in ("token-a", "token-b")
    }
    async def resolved(*_args):
        return True, "gamma_closed_binary_outcome"
    monkeypatch.setattr(bot, "_get_final_outcome", resolved)

    asyncio.run(bot._monitor_positions())

    journal = [json.loads(line) for line in (tmp_path / bot._journal_file).read_text().splitlines()]
    assert {row["token_id"] for row in journal} == {"token-a", "token-b"}
    assert all(row["resolution_source"] == "gamma_closed_binary_outcome" for row in journal)
    assert all(row["rsi_oi_context"]["label"] == "flush_candidate" for row in journal)
    assert all(row["market_pain_context"]["perps"]["crowded_side"] == "LONGS" for row in journal)
    ledger = [json.loads(line) for line in (tmp_path / bot._paper_ledger_file).read_text().splitlines()]
    assert {row["candidate_id"] for row in ledger} == {"candidate-token-a", "candidate-token-b"}
    assert all(row["event"] == "resolved" for row in ledger)
    assert bot._open_positions == {}


def test_rsi_oi_fetch_uses_closed_candle_and_binance_futures_endpoint(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    monkeypatch.setattr(auto_btc.time, "time", lambda: 1800.1)
    bot = auto_btc.AutoBTC(None, _KillSwitch(), status_file=str(tmp_path / "status.json"))
    payload = [
        {"timestamp": 900_000, "sumOpenInterest": "100"},
        {"timestamp": 1_800_000, "sumOpenInterest": "99"},
        {"timestamp": 2_700_000, "sumOpenInterest": "50"},
    ]
    session = _Session(payload)
    async def get_session():
        return session
    monkeypatch.setattr(bot, "_get_session", get_session)
    candles = [
        {"ts": 0, "close": 100},
        {"ts": 900_000, "close": 99},
        {"ts": 1_800_000, "close": 98},  # still-open candle must not affect the signal
    ]

    context = asyncio.run(bot._fetch_rsi_oi_context("BTCUSDT", "UP", candles))

    assert session.urls == [auto_btc.BINANCE_OI_HIST_URL]
    assert context["label"] == "flush_candidate"
    assert context["oi_period_end_ms"] == 1_800_000
    assert context["price_change_pct"] == -0.01


def test_evidence_audit_pairs_open_and_close_without_counting_other_assets():
    opened = {"ts": 10, "signal": "RSI_15M_BTC", "title": "market-a", "direction": "DOWN", "quote_best_ask": 0.5, "outcome": None}
    closed = {**opened, "ts": 20, "outcome": "WIN"}
    eth = {**opened, "signal": "RSI_15M_ETH"}
    assert pair_quote_captured_btc([closed, eth, opened]) == [(opened, closed)]
