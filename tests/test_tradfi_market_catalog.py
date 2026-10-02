from datetime import date, datetime, timezone

from core.tradfi_market_catalog import (
    TradFiAssetSpec,
    parse_daily_contract,
    slug_candidates,
    in_et_window,
)


def _market(question: str, end_date: str, *, tick: float = 0.001) -> dict:
    return {
        "question": question,
        "active": True,
        "closed": False,
        "acceptingOrders": True,
        "endDate": end_date,
        "outcomes": '["Up", "Down"]',
        "clobTokenIds": '["up-token", "down-token"]',
        "orderPriceMinTickSize": tick,
        "liquidity": "8772.43",
    }


def test_slug_candidates_include_current_xauusd_format():
    spec = TradFiAssetSpec("GOLD", ("gold", "xauusd"), ("xauusd", "gold"))

    assert slug_candidates(spec, date(2026, 8, 18))[0] == (
        "xauusd-up-or-down-on-august-18-2026"
    )


def test_parse_daily_contract_maps_tokens_and_dynamic_tick():
    spec = TradFiAssetSpec("GOLD", ("gold", "xauusd"), ("xauusd", "gold"))
    event = {
        "slug": "xauusd-up-or-down-on-august-18-2026",
        "markets": [_market("Gold (XAUUSD) Up or Down on August 18?", "2026-08-18T21:00:00Z")],
    }

    contract = parse_daily_contract(event, spec, date(2026, 8, 18))

    assert contract is not None
    assert contract.token_up == "up-token"
    assert contract.token_down == "down-token"
    assert contract.tick_size == "0.001"
    assert contract.liquidity == 8772.43


def test_parse_daily_contract_rejects_weekly_and_wrong_date():
    spec = TradFiAssetSpec("TSLA", ("tsla", "tesla"), ("tsla",))
    weekly = {
        "slug": "will-tsla-hit-week-of-august-17-2026",
        "markets": [_market("What will TSLA hit Week of August 17?", "2026-08-21T20:00:00Z")],
    }
    tomorrow = {
        "slug": "tsla-up-or-down-on-august-19-2026",
        "markets": [_market("Tesla (TSLA) Up or Down on August 19?", "2026-08-19T20:00:00Z")],
    }

    assert parse_daily_contract(weekly, spec, date(2026, 8, 18)) is None
    assert parse_daily_contract(tomorrow, spec, date(2026, 8, 18)) is None


def test_et_window_handles_daylight_saving_time():
    summer_11_et = datetime(2026, 8, 21, 15, 15, tzinfo=timezone.utc)
    winter_11_et = datetime(2026, 12, 21, 16, 15, tzinfo=timezone.utc)

    assert in_et_window(summer_11_et, 11, 15)
    assert in_et_window(winter_11_et, 11, 15)
