"""
Smoke test for Polymarket CLOB V2.

Reads PK from .env (PRIVATE_KEY).  Does NOT post any orders.
Run: python tools/test_clob_v2.py

Set CONDITION_ID env var to override the default test market.
"""

import os
import sys
import json

# ── load .env manually (no python-dotenv dependency assumption) ──────────────
_env_path = os.path.join(os.path.dirname(__file__), "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

V2_HOST = "https://clob-v2.polymarket.com"
CHAIN_ID = 137

# Known active market used only for read-only info call (BTC price end-2025)
DEFAULT_CONDITION_ID = os.getenv(
    "CONDITION_ID",
    "0xdd22472e552920b8438158ea7238bfadfa4f736aa62cdc4a1f02a5f7e45f81a8",
)

# ── import V2 SDK ────────────────────────────────────────────────────────────
try:
    from py_clob_client_v2.client import ClobClient
    from py_clob_client_v2.clob_types import BuilderConfig
    from py_clob_client_v2.constants import BYTES32_ZERO
except ImportError as exc:
    print(f"[ERROR] py_clob_client_v2 not installed: {exc}")
    sys.exit(1)

# ── private key ──────────────────────────────────────────────────────────────
PK = os.getenv("PRIVATE_KEY") or os.getenv("PK")
if not PK:
    print("[ERROR] PRIVATE_KEY not set in environment or .env")
    sys.exit(1)


def _pprint(label: str, data) -> None:
    if isinstance(data, (dict, list)):
        print(f"\n--- {label} ---")
        print(json.dumps(data, indent=2, default=str)[:2000])
    else:
        print(f"\n--- {label} ---")
        print(repr(data)[:500])


def main() -> None:
    print(f"[INFO] Connecting to V2 CLOB at {V2_HOST}")

    client = ClobClient(
        V2_HOST,
        chain_id=CHAIN_ID,
        key=PK,
        builder_config=BuilderConfig(builder_code=BYTES32_ZERO),
    )
    print("[OK]  ClobClient instantiated")

    # 1. derive_api_key (L1 auth, read-only effect)
    try:
        creds = client.derive_api_key()
        _pprint("derive_api_key", {
            "api_key": creds.api_key,
            "api_secret": "[redacted]",
            "api_passphrase": "[redacted]",
        })
        print("[OK]  derive_api_key returned ApiCreds")
    except Exception as exc:
        print(f"[WARN] derive_api_key failed: {exc}")

    # 2. get_markets
    try:
        markets_resp = client.get_markets()
        items = markets_resp if isinstance(markets_resp, list) else markets_resp.get("data", markets_resp)
        _pprint("get_markets (first 3)", items[:3] if isinstance(items, list) else items)
        print(f"[OK]  get_markets returned {len(items) if isinstance(items, list) else '?'} items")
    except Exception as exc:
        print(f"[FAIL] get_markets: {exc}")

    # 3. get_market (condition_id → fee format check)
    try:
        market_info = client.get_market(DEFAULT_CONDITION_ID)
        _pprint(f"get_market ({DEFAULT_CONDITION_ID[:12]}…)", market_info)
        # V2 markets expose fee_details / fee_rate instead of V1 feeRateBps in order
        has_fee_field = (
            isinstance(market_info, dict) and
            ("fee_details" in market_info or "feeRateBps" not in market_info)
        )
        print(f"[OK]  get_market returned data  |  v2-fee-format={has_fee_field}")
    except Exception as exc:
        print(f"[FAIL] get_market: {exc}")

    print("\n[DONE] Smoke test complete — no orders placed.")


if __name__ == "__main__":
    main()
