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
    relayer_key: str = "",
    relayer_address: str = "",
) -> Any:
    """Create the supported authenticated SDK client without exposing secrets."""
    from polymarket import SecureClient

    kwargs: dict[str, Any] = {
        "private_key": private_key,
        "wallet": wallet or None,
    }
    if relayer_key and relayer_address:
        try:
            from polymarket import RelayerApiKey
        except ImportError:
            pass
        else:
            kwargs["api_key"] = RelayerApiKey(key=relayer_key, address=relayer_address)

    return SecureClient.create(**kwargs)


def create_session_client(*, session_private_key: str, wallet: str) -> Any:
    """Create the current SDK client for an already-authorized CLOB session key.

    The session signer is intentionally the only private key present in the
    execution process.  Builder credentials are used once to authorize the
    session key; normal CLOB orders are then signed by this scoped key.
    """
    from polymarket import SecureClient

    if not session_private_key:
        raise ValueError("POLYMARKET_SESSION_PRIVATE_KEY is required for API execution")
    if not wallet:
        raise ValueError("POLYMARKET_WALLET_ADDRESS is required for API execution")
    return SecureClient.create(private_key=session_private_key, wallet=wallet)


def submit_fok_buy(
    client: Any,
    *,
    token_id: str,
    amount: float,
    max_price: float,
) -> tuple[bool, str, str]:
    """Submit an exact-spend buy that either fills entirely or does not trade."""
    if hasattr(client, "place_market_order"):
        response = client.place_market_order(
            token_id=token_id,
            side="BUY",
            amount=f"{amount:.2f}",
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
        return True, str(getattr(response, "order_id", "")), ""
    if isinstance(response, dict):
        success = bool(response.get("success") or response.get("ok"))
        if success:
            return True, str(response.get("orderID") or response.get("order_id") or ""), ""
        return False, "", str(
            response.get("errorMsg")
            or response.get("error")
            or response.get("message")
            or response.get("code")
            or "rejected"
        )
    return False, "", str(getattr(response, "message", getattr(response, "code", "rejected")))
