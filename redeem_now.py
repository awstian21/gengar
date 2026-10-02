"""
redeem_now.py — One-shot standalone redemption script.
Redeems 5 confirmed winning positions immediately, no MIN_BATCH gate.
"""

import os
import sys
import time
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout,
)

# Load env before any other local imports
from dotenv import load_dotenv
load_dotenv("D:/claude/polybot/.env")

from web3 import Web3
from eth_account import Account

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
PRIVATE_KEY = os.environ.get("POLY_PRIVATE_KEY", "").strip()
if not PRIVATE_KEY:
    sys.exit("[ERROR] POLY_PRIVATE_KEY not found in .env — aborting")

RPC_URL    = "https://polygon-bor-rpc.publicnode.com"
CTF_ADDR   = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"
COLLATERAL = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"

_CTF_ABI = [
    {
        "name": "redeemPositions",
        "type": "function",
        "inputs": [
            {"name": "collateralToken",    "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId",        "type": "bytes32"},
            {"name": "indexSets",          "type": "uint256[]"},
        ],
        "outputs": [],
        "stateMutability": "nonpayable",
    },
    {
        "name": "payoutDenominator",
        "type": "function",
        "inputs": [{"name": "conditionId", "type": "bytes32"}],
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
    },
]

# ---------------------------------------------------------------------------
# Positions to redeem (confirmed resolved, price=1.0)
# ---------------------------------------------------------------------------
POSITIONS = [
    {
        "title":        "BTC >$68k Apr 13",
        "conditionId":  "0x06111b1cdb7ec493e413a5691c410ce3423c86929d0b168f6078e341adbb6a46",
        "outcomeIndex": 0,
        "size":         14.5885,
    },
    {
        "title":        "BTC Apr12 8AM Down",
        "conditionId":  "0x3530e5f0a6ca9a12a51f435ba0b913ccc1530493014f09079ae062119bb4f009",
        "outcomeIndex": 1,
        "size":         9.6400,
    },
    {
        "title":        "SOL Apr12 8PM Up",
        "conditionId":  "0x0a944a05758249404776abf8412c4f2718f0429daaff429801508c80b5592183",
        "outcomeIndex": 0,
        "size":         8.6824,
    },
    {
        "title":        "BTC Apr14 11AM Up",
        "conditionId":  "0x084a8f7b3bf6625e9e1d6ad7252fa352d5e2a2b3f59b3f789d4f068ef4c4fd28",
        "outcomeIndex": 0,
        "size":         8.6824,
    },
    {
        "title":        "BTC >$66k Apr12",
        "conditionId":  "0x48cc5fc634e20282a932db85319437c3e4c2c33f84d5094a755fa349c6d901e5",
        "outcomeIndex": 0,
        "size":         3.1591,
    },
]


# ---------------------------------------------------------------------------
# Core redeem function
# ---------------------------------------------------------------------------

def redeem_one(
    w3: Web3,
    acct: Account,
    ctf,
    pos: dict,
) -> bool:
    title        = pos["title"]
    cond_id_hex  = pos["conditionId"]
    outcome_idx  = pos["outcomeIndex"]
    size         = pos["size"]

    cid       = bytes.fromhex(cond_id_hex.lstrip("0x").zfill(64))
    index_set = 2 ** outcome_idx

    # Confirm oracle resolved
    try:
        denom = ctf.functions.payoutDenominator(cid).call()
    except Exception as e:
        print(f"  [SKIP] payoutDenominator error: {e}")
        return False

    if denom == 0:
        print(f"  [SKIP] '{title}' — oracle not confirmed yet (denom=0)")
        return False

    print(f"  [OK]   oracle confirmed (denom={denom}), sending redeem...")

    gas_price = int(w3.eth.gas_price * 1.3)
    nonce     = w3.eth.get_transaction_count(acct.address)

    try:
        tx = ctf.functions.redeemPositions(
            Web3.to_checksum_address(COLLATERAL),
            b"\x00" * 32,
            cid,
            [index_set],
        ).build_transaction(
            {
                "from":     acct.address,
                "nonce":    nonce,
                "gas":      200_000,
                "gasPrice": gas_price,
                "chainId":  137,
            }
        )
    except Exception as e:
        print(f"  [ERR]  build_transaction failed: {e}")
        return False

    signed  = acct.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(f"  [TX]   0x{tx_hash.hex()}")

    # Poll receipt (up to 30s)
    for attempt in range(15):
        time.sleep(2)
        try:
            receipt = w3.eth.get_transaction_receipt(tx_hash)
        except Exception:
            continue
        if receipt is not None:
            status = "SUCCESS" if receipt.status == 1 else "REVERTED"
            print(f"  [{status}] block={receipt.blockNumber} gas={receipt.gasUsed}")
            return receipt.status == 1

    print(f"  [WARN] TX not confirmed after 30s — check manually: 0x{tx_hash.hex()}")
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    print("=" * 60)
    print("Polymarket SmartRedeemer — one-shot execution")
    print(f"Positions: {len(POSITIONS)}")
    print(f"Total value: ~${sum(p['size'] for p in POSITIONS):.2f} USDC")
    print("=" * 60)

    w3   = Web3(Web3.HTTPProvider(RPC_URL, request_kwargs={"timeout": 30}))
    acct = Account.from_key(PRIVATE_KEY)

    if not w3.is_connected():
        sys.exit(f"[ERROR] Cannot connect to RPC: {RPC_URL}")

    latest = w3.eth.block_number
    print(f"Connected to Polygon. Latest block: {latest}")
    print(f"Signer: {acct.address}")
    print()

    ctf = w3.eth.contract(
        address=Web3.to_checksum_address(CTF_ADDR),
        abi=_CTF_ABI,
    )

    results: list[tuple[str, bool]] = []

    for i, pos in enumerate(POSITIONS):
        print(f"[{i+1}/{len(POSITIONS)}] {pos['title']} — size={pos['size']:.4f} USDC")
        ok = redeem_one(w3, acct, ctf, pos)
        results.append((pos["title"], ok))

        if i < len(POSITIONS) - 1:
            print("  Waiting 10s before next redemption...")
            time.sleep(10)
        print()

    # Summary
    print("=" * 60)
    print("RESULTS")
    print("=" * 60)
    succeeded = sum(1 for _, ok in results if ok)
    for title, ok in results:
        mark = "OK  " if ok else "FAIL"
        print(f"  [{mark}] {title}")
    print(f"\n{succeeded}/{len(POSITIONS)} redeemed successfully.")
    print("=" * 60)


if __name__ == "__main__":
    main()
