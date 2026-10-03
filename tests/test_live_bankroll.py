from core import live_bankroll


def test_refresh_keeps_account_pusd_out_of_tradeable_total(monkeypatch):
    monkeypatch.setattr(live_bankroll, "_query_clob_cash", lambda: 1.0)
    monkeypatch.setattr(live_bankroll, "_query_native_usdc", lambda: 0.5)
    monkeypatch.setattr(live_bankroll, "_query_positions_value", lambda: 0.5)
    monkeypatch.setattr(live_bankroll, "_query_account_pusd", lambda: 16.850295)

    snapshot = live_bankroll.refresh()

    assert snapshot.total == 2.0
    assert snapshot.account_pusd == 16.850295
    assert snapshot.account_wallet == live_bankroll.ACCOUNT_WALLET
