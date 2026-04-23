"""
clob_factory.py — Version-agnostic adapter for py-clob-client V1 / V2.

Usage:
    from core.clob_factory import get_clob_client, make_order_args, make_create_order_options, VERSION

Environment variables:
    CLOB_VERSION       "v1" (default) or "v2"
    CLOB_BUILDER_CODE  bytes32 hex string for builder attribution (default: BYTES32_ZERO)
"""

import os
import logging

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Resolve active version once at import time
# ---------------------------------------------------------------------------
_RAW_VERSION = os.getenv("CLOB_VERSION", "v1").strip().lower()
if _RAW_VERSION not in ("v1", "v2"):
    log.warning("CLOB_VERSION=%r is not recognised; falling back to v1", _RAW_VERSION)
    _RAW_VERSION = "v1"

VERSION: str = _RAW_VERSION  # export for callers to log

_BYTES32_ZERO = "0x0000000000000000000000000000000000000000000000000000000000000000"
_BUILDER_CODE: str = os.getenv("CLOB_BUILDER_CODE", _BYTES32_ZERO).strip()

log.info("clob_factory: VERSION=%s  BUILDER_CODE=%s", VERSION, _BUILDER_CODE)


# ---------------------------------------------------------------------------
# Client factory
# ---------------------------------------------------------------------------
def get_clob_client(host: str, key: str, chain_id: int = 137):
    """Return a ClobClient for the active CLOB_VERSION."""
    if VERSION == "v2":
        from py_clob_client_v2.client import ClobClient as ClobClientV2
        from py_clob_client_v2.clob_types import BuilderConfig

        builder_cfg = BuilderConfig(builder_code=_BUILDER_CODE) if _BUILDER_CODE != _BYTES32_ZERO else None
        return ClobClientV2(host, chain_id=chain_id, key=key, builder_config=builder_cfg)

    # default: v1
    from py_clob_client.client import ClobClient as ClobClientV1
    return ClobClientV1(host, key=key, chain_id=chain_id)


# ---------------------------------------------------------------------------
# OrderArgs factory
# ---------------------------------------------------------------------------
def make_order_args(token_id: str, price: float, size: float, side: str):
    """Return OrderArgs (V1) or OrderArgsV2 (V2) for the active version."""
    if VERSION == "v2":
        from py_clob_client_v2.clob_types import OrderArgsV2
        return OrderArgsV2(
            token_id=token_id,
            price=price,
            size=size,
            side=side,
            builder_code=_BUILDER_CODE,
        )

    from py_clob_client.clob_types import OrderArgs
    return OrderArgs(token_id=token_id, price=price, size=size, side=side)


# ---------------------------------------------------------------------------
# CreateOrderOptions factory
# ---------------------------------------------------------------------------
def make_create_order_options(tick_size: str = "0.01"):
    """Return PartialCreateOrderOptions for the active version."""
    if VERSION == "v2":
        from py_clob_client_v2.clob_types import PartialCreateOrderOptions
        return PartialCreateOrderOptions(tick_size=tick_size)

    from py_clob_client.clob_types import PartialCreateOrderOptions
    return PartialCreateOrderOptions(tick_size=tick_size)
