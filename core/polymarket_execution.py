"""Small execution boundary for the official Polymarket Python SDK.

Only AutoBTC calls this module in the live pilot. Keeping it here prevents an
SDK migration from leaking into signal generation or the paper strategies.
"""

from __future__ import annotations

from typing import Any


def create_live_client(
    *,
    private_key: str,
    wallet: str | None,
    builder_key: str = "",
    builder_secret: str = "",
    builder_passphrase: str = "",
    relayer_key: str = "",
    relayer_address: str = "",
) -> Any:
    """Build orders with a pilot-wallet signer and Builder/Relayer credentials.

    ``private_key`` is supplied only by ``POLYMARKET_PRIVATE_KEY`` through the
    runtime configuration.  It is never logged, persisted, or returned.
    """
    from polymarket import SecureClient

    kwargs: dict[str, Any] = {
        "private_key": private_key,
        "wallet": wallet or None,
    }
    if builder_key and builder_secret and builder_passphrase:
        from polymarket import BuilderApiKey

        kwargs["api_key"] = BuilderApiKey(
            key=builder_key,
            secret=builder_secret,
            passphrase=builder_passphrase,
        )
    elif relayer_key and relayer_address:
        try:
            from polymarket import RelayerApiKey
        except ImportError:
            pass
        else:
            kwargs["api_key"] = RelayerApiKey(key=relayer_key, address=relayer_address)

    return SecureClient.create(**kwargs)


def submit_fok_buy(
    client: Any,
    *,
    token_id: str,
    amount: float,
    max_price: float,
    receipt: dict[str, float] | None = None,
) -> tuple[bool, str, str]:
    """Submit a FOK buy with the SDK's estimated all-in spend cap."""
    if hasattr(client, "place_market_order"):
        response = client.place_market_order(
            token_id=token_id,
            side="BUY",
            amount=f"{amount:.2f}",
            max_spend=f"{amount:.2f}",
            max_price=f"{max_price:.2f}",
            order_type="FOK",
        )
    elif hasattr(client, "create_market_order") and hasattr(client, "post_order"):
        from py_clob_client.clob_types import MarketOrderArgs, OrderType

        signed = client.create_market_order(
            MarketOrderArgs(
                token_id=token_id,
                amount=float(f"{amount:.2f}"),
                side="BUY",
                price=float(f"{max_price:.2f}"),
                order_type=OrderType.FOK,
            )
        )
        response = client.post_order(signed, OrderType.FOK)
    else:
        raise TypeError("unsupported Polymarket client: no market order method")

    if bool(getattr(response, "ok", False)):
        if receipt is not None:
            making = float(getattr(response, "making_amount", 0) or 0)
            taking = float(getattr(response, "taking_amount", 0) or 0)
            if making > 0 and taking > 0:
                receipt.update(making_amount=making, taking_amount=taking)
        return True, str(getattr(response, "order_id", "")), ""
    if isinstance(response, dict):
        success = bool(response.get("success") or response.get("ok"))
        if success:
            if receipt is not None:
                making = float(response.get("makingAmount") or response.get("making_amount") or 0)
                taking = float(response.get("takingAmount") or response.get("taking_amount") or 0)
                if making > 0 and taking > 0:
                    receipt.update(making_amount=making, taking_amount=taking)
            return True, str(response.get("orderID") or response.get("order_id") or ""), ""
        return False, "", str(
            response.get("errorMsg")
            or response.get("error")
            or response.get("message")
            or response.get("code")
            or "rejected"
        )
    return False, "", str(getattr(response, "message", getattr(response, "code", "rejected")))
