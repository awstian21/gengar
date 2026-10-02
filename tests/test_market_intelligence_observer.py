from engine.agents.market_intelligence_observer import _entry_record, _event_record


def test_observer_paths_follow_source_root_and_configured_vault(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    from engine.agents import market_intelligence_observer as observer

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GENGAR_VAULT_PATH", str(tmp_path / "vault"))
    spec = importlib.util.spec_from_file_location("observer_paths_test", observer.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = Path(observer.__file__).resolve().parents[2]
    assert module.ROOT == root / "research" / "market_intelligence"
    assert module.HEARTBEAT_PATH == root / "logs" / "market_intelligence_observer.heartbeat"
    assert module.RAG_PATH == tmp_path / "vault" / "80_ops" / "market_intelligence_observer.md"


def test_observer_records_new_btc_pool_and_deduplicates_entries(tmp_path, monkeypatch):
    import asyncio
    import json
    from engine.agents import market_intelligence_observer as observer

    monkeypatch.setattr(observer, "ROOT", tmp_path)
    for name, filename in (("STATE_PATH", "state.json"), ("EVENTS_PATH", "events.jsonl"),
                           ("ENTRIES_PATH", "entries.jsonl"), ("RAG_PATH", "rag.md")):
        monkeypatch.setattr(observer, name, tmp_path / filename)
    events = [{"id": "baseline", "slug": "btc-updown-5m-100"}]
    async def fake_events(session):
        return list(events)
    async def fake_trades(session, condition_id):
        return [{"proxyWallet": "0xabc", "asset": "yes", "side": "BUY", "timestamp": 100}]
    monkeypatch.setattr(observer, "fetch_events", fake_events)
    monkeypatch.setattr(observer, "fetch_market_trades", fake_trades)
    assert asyncio.run(observer.run_once()) == 0
    events.append({"id": "new", "slug": "btc-updown-5m-200", "title": "BTC test",
                   "markets": [{"conditionId": "condition", "clobTokenIds": '["yes", "no"]'}]})
    assert asyncio.run(observer.run_once()) == 1
    assert asyncio.run(observer.run_once()) == 0
    assert len(observer.EVENTS_PATH.read_text().splitlines()) == 1
    assert len(observer.ENTRIES_PATH.read_text().splitlines()) == 1
    assert "BTC test" in observer.RAG_PATH.read_text()
    assert set(json.loads(observer.STATE_PATH.read_text())["seen_event_ids"]) == {"baseline", "new"}


def test_event_record_decodes_gamma_string_token_ids():
    record = _event_record(
        {
            "id": "evt-1",
            "markets": [
                {
                    "conditionId": "condition-1",
                    "clobTokenIds": '["yes-token", "no-token"]',
                }
            ],
        }
    )

    assert record["condition_ids"] == ["condition-1"]
    assert record["token_ids"] == ["yes-token", "no-token"]


def test_entry_record_normalizes_public_trade_to_first_entry():
    record = _entry_record(
        {"event_id": "evt-1", "title": "BTC test"},
        "condition-1",
        {
            "proxyWallet": "0xabc",
            "side": "BUY",
            "asset": "yes-token",
            "price": "0.42",
            "size": "10",
            "timestamp": "1724450000",
        },
    )

    assert record["wallet"] == "0xabc"
    assert record["condition_id"] == "condition-1"
    assert record["entry_key"] == "condition-1|0xabc|yes-token|BUY|1724450000"


def test_btc_intraday_filter_rejects_non_btc_and_daily_events():
    from engine.agents.market_intelligence_observer import _is_btc_intraday_event

    assert _is_btc_intraday_event({"slug": "btc-updown-5m-123"}) is True
    assert _is_btc_intraday_event({"slug": "btc-updown-15m-123"}) is True
    assert _is_btc_intraday_event({"slug": "bitcoin-above-on-august-25"}) is False
    assert _is_btc_intraday_event({"slug": "eth-updown-5m-123"}) is False
