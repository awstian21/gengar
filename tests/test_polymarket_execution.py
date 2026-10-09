from types import SimpleNamespace
from unittest.mock import patch

import pytest

from polymarket import BuilderApiKey

from core.polymarket_execution import create_live_client, submit_fok_buy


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
        "max_spend": "1.00",
        "max_price": "0.57",
        "order_type": "FOK",
    }


def test_submit_fok_buy_returns_fill_amounts_for_accounting():
    class FilledClient(_AcceptedClient):
        def place_market_order(self, **kwargs):
            return SimpleNamespace(
                ok=True, order_id="filled", making_amount="0.96", taking_amount="1.92",
            )

    receipt = {}
    ok, order_id, reason = submit_fok_buy(
        FilledClient(), token_id="123", amount=1.0, max_price=0.57, receipt=receipt,
    )
    assert (ok, order_id, reason) == (True, "filled", "")
    assert receipt == {"making_amount": 0.96, "taking_amount": 1.92}


def test_submit_fok_buy_keeps_rejections_out_of_portfolio_state():
    ok, order_id, reason = submit_fok_buy(
        _RejectedClient(), token_id="123", amount=1.0, max_price=0.57
    )

    assert not ok
    assert order_id == ""
    assert reason == "no liquidity"


class _PyClobClient:
    def __init__(self):
        self.market_order = None
        self.posted = None

    def create_market_order(self, market_order):
        self.market_order = market_order
        return {"signed": True}

    def post_order(self, signed, order_type):
        self.posted = (signed, order_type)
        return {"success": True, "orderID": "pyclob-123"}


def test_submit_fok_buy_supports_py_clob_client_market_orders():
    pytest.importorskip("py_clob_client")
    client = _PyClobClient()

    ok, order_id, reason = submit_fok_buy(
        client, token_id="123", amount=1.0, max_price=0.57
    )

    assert (ok, order_id, reason) == (True, "pyclob-123", "")
    assert client.market_order.token_id == "123"
    assert client.market_order.amount == 1.0
    assert client.market_order.price == 0.57
    assert client.market_order.side == "BUY"
    assert str(client.market_order.order_type) == "FOK"
    assert str(client.posted[1]) == "FOK"


def test_live_client_uses_pilot_signer_and_builder_authentication():
    with patch("polymarket.SecureClient.create", return_value=object()) as create:
        client = create_live_client(
            private_key="0x" + "11" * 32,
            wallet="0xcA72912fBc17054bBA0e366189ea163689Ff1689",
            builder_key="builder-key",
            builder_secret="builder-secret",
            builder_passphrase="builder-passphrase",
            relayer_key="relayer-key",
            relayer_address="0x176fe77794c6C3FedDEA38F0baa4f431D5E83318",
        )

    assert client is not None
    kwargs = create.call_args.kwargs
    assert kwargs["private_key"] == "0x" + "11" * 32
    assert kwargs["wallet"] == "0xcA72912fBc17054bBA0e366189ea163689Ff1689"
    assert isinstance(kwargs["api_key"], BuilderApiKey)
