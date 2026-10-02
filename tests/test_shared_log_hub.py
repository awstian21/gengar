from engine.modules.shared_log_hub import SharedLogHub


def test_filtered_subscription_accepts_events_from_maker_or_taker_channel():
    hub = SharedLogHub.__new__(SharedLogHub)
    hub._subscription_ids = {"maker-channel", "taker-channel"}

    assert hub._is_active_subscription("maker-channel") is True
    assert hub._is_active_subscription("taker-channel") is True
    assert hub._is_active_subscription("other-channel") is False
