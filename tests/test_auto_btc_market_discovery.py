from engine.modules.auto_btc import AutoBTC


def test_updown_slugs_track_current_five_minute_window():
    now = 1_787_035_857
    assert AutoBTC._updown_event_slugs(["btc", "bitcoin"], "5m", now) == [
        "btc-updown-5m-1787035500",
        "btc-updown-5m-1787035800",
        "btc-updown-5m-1787036100",
        "btc-updown-5m-1787036400",
    ]


def test_updown_slugs_use_asset_and_fifteen_minute_alignment():
    now = 1_787_035_857
    slugs = AutoBTC._updown_event_slugs(["eth", "ethereum"], "15m", now)
    assert slugs == [
        "eth-updown-15m-1787034600",
        "eth-updown-15m-1787035500",
        "eth-updown-15m-1787036400",
        "eth-updown-15m-1787037300",
    ]


def test_live_pilot_policy_does_not_fall_back_to_daily_btc_markets():
    assert AutoBTC.should_consider_daily_fallback() is False
