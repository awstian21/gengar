"""Validate the current Polymarket Builder + Relayer credential set.

This script is read-only. It never submits orders or relayer transactions and
it never prints secret values.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.parse
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)

ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
PUSD = "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB"
RELAYER_URL = "https://relayer-v2.polymarket.com"
LEGACY_KEYS = (
    "POLY_API_KEY",
    "POLY_API_SECRET",
    "POLY_API_PASSPHRASE",
    "POLY_PRIVATE_KEY",
    "POLY_FUNDER_ADDRESS",
)
REQUIRED_KEYS = (
    "RELAYER_API_KEY",
    "RELAYER_API_KEY_ADDRESS",
    "POLY_BUILDER_API_KEY",
    "POLY_BUILDER_API_SECRET",
    "POLY_BUILDER_API_PASSPHRASE",
    "POLYMARKET_WALLET_ADDRESS",
)
PUBLIC_RPCS = (
    os.getenv("POLYGON_RPC_URL", ""),
    "https://polygon-rpc.com",
    "https://polygon.drpc.org",
    "https://1rpc.io/matic",
    "https://polygon.llamarpc.com",
)


def _env(name: str) -> str:
    return os.getenv(name, "").strip().strip("'\"")


def _erc20_balance(token: str, owner: str) -> float | None:
    data = "0x70a08231" + "0" * 24 + owner.lower().replace("0x", "")
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "method": "eth_call",
            "params": [{"to": token, "data": data}, "latest"],
            "id": 1,
        }
    ).encode()
    for rpc in PUBLIC_RPCS:
        if not rpc:
            continue
        try:
            req = urllib.request.Request(
                rpc,
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "polybot-preflight/1.0"},
            )
            result = json.loads(urllib.request.urlopen(req, timeout=8).read()).get("result")
            if result:
                return int(result, 16) / 1e6
        except Exception:
            continue
    return None


def _relayer_readonly_params(address: str) -> dict | None:
    if not ADDRESS_RE.match(address):
        return None
    relayer_key = _env("RELAYER_API_KEY")
    relayer_address = _env("RELAYER_API_KEY_ADDRESS")
    if not relayer_key or not ADDRESS_RE.match(relayer_address):
        return None

    query = urllib.parse.urlencode({"address": address, "type": "WALLET"})
    req = urllib.request.Request(
        f"{RELAYER_URL}/v1/account/transactions/params?{query}",
        headers={
            "User-Agent": "polybot-preflight/1.0",
            "Accept": "application/json",
            "RELAYER_API_KEY": relayer_key,
            "RELAYER_API_KEY_ADDRESS": relayer_address,
        },
    )
    try:
        payload = json.loads(urllib.request.urlopen(req, timeout=10).read())
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return {
        "address": payload.get("address"),
        "nonce": payload.get("nonce"),
    }


def _signer_address(private_key: str) -> str | None:
    if not private_key:
        return None
    try:
        from eth_account import Account

        return Account.from_key(private_key).address
    except Exception:
        return None


def build_report() -> tuple[dict, list[str]]:
    missing = [name for name in REQUIRED_KEYS if not _env(name)]
    legacy_active = [name for name in LEGACY_KEYS if _env(name)]
    builder_missing = [name for name in missing if name.startswith("POLY_BUILDER_")]
    relayer_missing = [name for name in missing if name.startswith("RELAYER_")]

    relayer_address = _env("RELAYER_API_KEY_ADDRESS")
    wallet_address = _env("POLYMARKET_WALLET_ADDRESS")
    signature_type = _env("POLY_SIGNATURE_TYPE") or "0"
    signer_private_key = _env("SIGNER_PRIVATE_KEY")
    signer_address = _signer_address(signer_private_key)
    pusd_balance = _erc20_balance(PUSD, wallet_address) if ADDRESS_RE.match(wallet_address) else None
    relayer_readonly = _relayer_readonly_params(wallet_address)

    errors: list[str] = []
    if missing:
        errors.append("missing new credentials: " + ", ".join(missing))
    if legacy_active:
        errors.append("legacy credentials still active: " + ", ".join(legacy_active))
    if relayer_address and not ADDRESS_RE.match(relayer_address):
        errors.append("RELAYER_API_KEY_ADDRESS is not a valid EVM address")
    if wallet_address and not ADDRESS_RE.match(wallet_address):
        errors.append("POLYMARKET_WALLET_ADDRESS is not a valid EVM address")
    if signature_type != "3":
        errors.append("POLY_SIGNATURE_TYPE must be 3 for Deposit Wallet flow")
    if signer_private_key and not signer_address:
        errors.append("SIGNER_PRIVATE_KEY is present but cannot be parsed")
    if signer_address and relayer_address and signer_address.lower() != relayer_address.lower():
        errors.append("SIGNER_PRIVATE_KEY does not match RELAYER_API_KEY_ADDRESS")
    if pusd_balance is None:
        errors.append("pUSD balance could not be read for POLYMARKET_WALLET_ADDRESS")
    if relayer_readonly is None:
        errors.append("Relayer read-only transaction params could not be fetched")

    report = {
        "ok": not errors,
        "live_order_ready": bool(
            not errors
            and signer_address
            and relayer_address
            and signer_address.lower() == relayer_address.lower()
        ),
        "builder_credentials": "configured" if not builder_missing else "incomplete",
        "relayer_credentials": "configured"
        if not relayer_missing and ADDRESS_RE.match(relayer_address)
        else "incomplete",
        "relayer_readonly": "ok" if relayer_readonly is not None else "failed",
        "relayer_nonce": relayer_readonly.get("nonce") if relayer_readonly else None,
        "legacy_credentials": "clear" if not legacy_active else "active",
        "signature_type": signature_type,
        "relayer_address": relayer_address,
        "polymarket_wallet_address": wallet_address,
        "signer_private_key": "configured" if signer_private_key else "not_configured",
        "signer_matches_relayer": bool(
            signer_address and relayer_address and signer_address.lower() == relayer_address.lower()
        ),
        "pusd_balance": pusd_balance,
    }
    return report, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="print machine-readable output")
    args = parser.parse_args()
    report, errors = build_report()

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("Polymarket new credential preflight")
        print(f"ok: {report['ok']}")
        print(f"builder_credentials: {report['builder_credentials']}")
        print(f"relayer_credentials: {report['relayer_credentials']}")
        print(f"relayer_readonly: {report['relayer_readonly']}")
        print(f"relayer_nonce: {report['relayer_nonce']}")
        print(f"legacy_credentials: {report['legacy_credentials']}")
        print(f"signature_type: {report['signature_type']}")
        print(f"wallet: {report['polymarket_wallet_address']}")
        print(f"pUSD balance: {report['pusd_balance']}")
        print(f"live_order_ready: {report['live_order_ready']}")
        if errors:
            print("errors:")
            for error in errors:
                print(f"- {error}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
