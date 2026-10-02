from types import SimpleNamespace

from core.polymarket_execution import submit_fok_buy


class _AcceptedClient:
    def __init__(self):
        self.kwargs = None

    def place_market_order(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(ok=True, order_id="order-123")


class _RejectedClient:
    def place_market_order(self, **kwargs):
        return SimpleNamespace(ok=False, code="fok_not_filled", message="no liquidity")


def test_submit_fok_buy_uses_exact_amount_price_cap_and_fok():
    client = _AcceptedClient()

    ok, order_id, reason = submit_fok_buy(
        client, token_id="123", amount=1.0, max_price=0.57
    )

    assert (ok, order_id, reason) == (True, "order-123", "")
    assert client.kwargs == {
        "token_id": "123",
        "side": "BUY",
        "amount": "1.00",
        "max_price": "0.57",
        "order_type": "FOK",
    }


def test_submit_fok_buy_keeps_rejections_out_of_portfolio_state():
    ok, order_id, reason = submit_fok_buy(
        _RejectedClient(), token_id="123", amount=1.0, max_price=0.57
    )

    assert not ok
    assert order_id == ""
    assert reason == "no liquidity"
