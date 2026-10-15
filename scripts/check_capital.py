"""
check_capital.py — Audit real del capital disponible.

Fuentes de capital consultadas:
  1. CLOB collateral       → Cash autenticado y disponible para trading
  2. pUSD account wallet   → Efectivo que muestra la cuenta Polymarket
  3. Open positions value  → Valor de shares YES/NO abiertas (Data API)
  4. Redeemable value      → Posiciones resueltas pendientes de redención (subset de #3)
  5. POL nativo            → Para gas

Corre:  python scripts/check_capital.py
        python scripts/check_capital.py --json     # machine-readable
        python scripts/check_capital.py --update-env   # escribe BANKROLL_USDC en .env
"""
from __future__ import annotations

import json
import os
import sys
import io
import argparse
import urllib.request
from pathlib import Path

# UTF-8 stdout para Windows
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

EOA = (
    os.getenv("POLYMARKET_WALLET_ADDRESS")
    or os.getenv("POLY_ACCOUNT_WALLET_ADDRESS")
    or os.getenv("POLY_FUNDER_ADDRESS")
    or "0x76622FF6E56d831337c781305772004440980B03"
)
FUNDER = os.getenv("POLY_FUNDER_ADDRESS") or EOA
SIGNATURE_TYPE = int(os.getenv("POLY_SIGNATURE_TYPE", "0"))
PUSD = "0xC011a7E12a19f7B1f670d46F03B03f3342E82DFB"
USDC_E = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"
USDC_NATIVE = "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359"

# Fallback public RPCs (used if Alchemy rate-limited)
# UA-restricted nodes need browser-like headers
PUBLIC_RPCS = [
    "https://polygon-rpc.com",
    "https://polygon.drpc.org",
    "https://1rpc.io/matic",
    "https://polygon.llamarpc.com",
    "https://polygon-bor-rpc.publicnode.com",
]

UA = "Mozilla/5.0 (polybot-capital-audit/1.0)"


def _rpc_call(rpc: str, method: str, params: list) -> dict | None:
    try:
        req = urllib.request.Request(
            rpc,
            data=json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": UA, "Accept": "*/*"},
        )
        return json.loads(urllib.request.urlopen(req, timeout=10).read())
    except Exception:
        return None


def erc20_balance(rpc: str, token: str, owner: str) -> float | None:
    data = "0x70a08231" + "0" * 24 + owner.lower().replace("0x", "")
    res = _rpc_call(rpc, "eth_call", [{"to": token, "data": data}, "latest"])
    if not res or "result" not in res:
        return None
    try:
        return int(res["result"], 16) / 1e6
    except Exception:
        return None


def native_balance(rpc: str, owner: str) -> float | None:
    res = _rpc_call(rpc, "eth_getBalance", [owner, "latest"])
    if not res or "result" not in res:
        return None
    try:
        return int(res["result"], 16) / 1e18
    except Exception:
        return None


def get_clob_collateral() -> float | None:
    """Query CLOB collateral via py_clob_client — authoritative cash balance."""
    # The current Deposit Wallet flow uses POLYMARKET_PRIVATE_KEY.  Keep the
    # older names as read-only compatibility fallbacks for existing setups.
    private_key = (
        os.getenv("POLYMARKET_PRIVATE_KEY")
        or os.getenv("SIGNER_PRIVATE_KEY")
        or os.getenv("POLY_PRIVATE_KEY")
    )
    if not private_key:
        print("[info] CLOB query skipped: signer private key is not configured", file=sys.stderr)
        return None
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
        client = ClobClient(
            "https://clob.polymarket.com",
            key=private_key,
            chain_id=137,
            signature_type=SIGNATURE_TYPE,
            funder=FUNDER,
        )
        client.set_api_creds(client.create_or_derive_api_creds())
        bal = client.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
        return float(bal.get("balance", 0)) / 1e6
    except Exception as e:
        print(f"[warn] CLOB query failed: {e}", file=sys.stderr)
        return None


def get_onchain_balances() -> dict:
    """
    Cash balance via CLOB (authoritative), plus pUSD/native USDC from the
    configured account wallet and POL from the configured funder.
    """
    out = {"usdc_e": None, "usdc_native": 0.0, "pusd": 0.0, "pol": 0.0, "source": None}

    # Primary: CLOB — this is the cash the engine actually sees
    clob_bal = get_clob_collateral()
    if clob_bal is not None:
        out["usdc_e"] = clob_bal
        out["source"] = "clob_api"

    # Secondary: direct RPC (for POL gas + native USDC + verify USDC.e)
    rpcs = [os.getenv("POLYGON_RPC_URL")] if os.getenv("POLYGON_RPC_URL") else []
    rpcs += PUBLIC_RPCS

    for rpc in rpcs:
        if not rpc:
            continue
        pol = native_balance(rpc, FUNDER)
        if pol is None:
            continue
        out["pol"] = pol
        out["pusd"] = erc20_balance(rpc, PUSD, EOA) or 0.0
        out["usdc_native"] = erc20_balance(rpc, USDC_NATIVE, EOA) or 0.0
        # If CLOB failed, use raw USDC.e as fallback
        if out["usdc_e"] is None:
            out["usdc_e"] = erc20_balance(rpc, USDC_E, EOA) or 0.0
            out["source"] = f"rpc:{rpc}"
        break

    return out


def get_positions() -> dict:
    """Query Polymarket Data API for open + redeemable positions."""
    url = f"https://data-api.polymarket.com/positions?user={EOA.lower()}&sizeThreshold=0.01"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "polybot-capital-check/1.0"})
        raw = urllib.request.urlopen(req, timeout=15).read()
        positions = json.loads(raw)
    except Exception as e:
        return {"error": str(e), "open_value": 0, "redeemable_value": 0, "count": 0}

    open_value = 0.0
    redeem_value = 0.0
    open_positions = []
    for p in positions:
        cur = float(p.get("currentValue", 0) or 0)
        if cur <= 0.01:
            continue
        open_value += cur
        if p.get("redeemable"):
            redeem_value += cur
        open_positions.append({
            "title": p.get("title", "")[:60],
            "value": round(cur, 4),
            "redeemable": bool(p.get("redeemable")),
            "size": float(p.get("size", 0) or 0),
            "price": float(p.get("curPrice", 0) or 0),
        })

    open_positions.sort(key=lambda x: -x["value"])
    return {
        "open_value": round(open_value, 4),
        "redeemable_value": round(redeem_value, 4),
        "count": len(open_positions),
        "positions": open_positions,
    }


def aggregate() -> dict:
    chain = get_onchain_balances()
    positions = get_positions()

    clob_collateral = chain.get("usdc_e") or 0.0
    native_usdc = chain.get("usdc_native") or 0.0
    account_pusd = chain.get("pusd") or 0.0
    open_val = positions.get("open_value", 0.0)
    redeem_val = positions.get("redeemable_value", 0.0)
    pol_balance = chain.get("pol") or 0.0

    # Tradeable capital stays conservative: pUSD is reported separately until
    # the signer/funder pair is aligned and the CLOB exposes its allowance.
    # Redeemables are a subset of open positions, counted once.
    tradeable_total = clob_collateral + native_usdc + open_val
    total = tradeable_total + account_pusd

    return {
        "total": round(total, 2),
        "tradeable_total": round(tradeable_total, 2),
        "breakdown": {
            "clob_collateral_usdc": round(clob_collateral, 4),
            "account_pusd": round(account_pusd, 4),
            "native_usdc": round(native_usdc, 4),
            "open_positions_value": round(open_val, 4),
            "redeemable_value": round(redeem_val, 4),  # informational subset
            "pol_for_gas": round(pol_balance, 6),
        },
        "positions_count": positions.get("count", 0),
        "positions": positions.get("positions", []),
        "source": chain.get("source"),
    }


def update_env(total: float) -> None:
    env_path = ROOT / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines()
    new_lines = []
    updated = False
    for line in lines:
        if line.strip().startswith("BANKROLL_USDC="):
            new_lines.append(f"BANKROLL_USDC='{total:.2f}'")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"BANKROLL_USDC='{total:.2f}'")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    print(f"[.env] BANKROLL_USDC -> ${total:.2f}")


def print_report(data: dict) -> None:
    b = data["breakdown"]
    print("=" * 60)
    print("CAPITAL AUDIT — POLYBOT")
    print("=" * 60)
    print(f"Funder wallet:  {FUNDER}")
    print(f"Account wallet: {EOA}")
    print(f"Cash source: {data.get('source', 'n/a')}")
    print()
    print("-- Cash (tradeable) ---------------------------")
    print(f"  CLOB collateral (USDC.e):  ${b['clob_collateral_usdc']:>10.4f}")
    print(f"  Account pUSD (UI cash):     ${b['account_pusd']:>10.4f}")
    print(f"  Native USDC:               ${b['native_usdc']:>10.4f}")
    print()
    print("-- Positions ----------------------------------")
    print(f"  Open positions value:      ${b['open_positions_value']:>10.4f}")
    print(f"  └─ redeemable (subset):    ${b['redeemable_value']:>10.4f}")
    print(f"  Position count:            {data['positions_count']}")
    print()
    print("-- Gas ----------------------------------------")
    print(f"  POL balance:               {b['pol_for_gas']:>10.6f}")
    print()
    print("=" * 60)
    print(f"  TRADEABLE CAPITAL:         ${data['tradeable_total']:>10.2f}")
    print(f"  TOTAL ACCOUNT CAPITAL:     ${data['total']:>10.2f}")
    print("=" * 60)

    if data.get("positions"):
        print("\nOpen positions (top 10):")
        for p in data["positions"][:10]:
            flag = "R" if p["redeemable"] else " "
            title = p["title"].encode("ascii", "ignore").decode()
            print(f"  [{flag}] ${p['value']:>7.2f}  @ {p['price']:.3f}  {title}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Polybot capital across all sources")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    parser.add_argument("--update-env", action="store_true", help="Update BANKROLL_USDC in .env")
    args = parser.parse_args()

    data = aggregate()

    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print_report(data)

    if args.update_env:
        update_env(data["tradeable_total"])

    return 0


if __name__ == "__main__":
    sys.exit(main())
