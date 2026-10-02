"""
One-time script: approve CTF token allowance for CTF Exchange.
Needed so the bot can SELL tokens (limit orders).

Runs: ctf.setApprovalForAll(exchange, true)
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env_path = ROOT / ".env"
for line in env_path.read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, _, v = line.partition("=")
    k = k.strip()
    v = v.strip().strip("'\"")
    if k and k not in os.environ:
        os.environ[k] = v

from web3 import Web3
from eth_account import Account

pk = os.environ["POLY_PRIVATE_KEY"]
acct = Account.from_key(pk)

RPC_URL    = "https://polygon-bor-rpc.publicnode.com"
CTF_ADDR   = "0x4D97DCd97eC945f40cF65F87097ACe5EA0476045"
EXCHANGE   = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"   # CTF Exchange
NEG_RISK_EXCHANGE = "0xC5d563A36AE78145C45a50134d48A1215220f80a"  # Neg-Risk CTF Exchange

_CTF_ABI = [
    {
        "name": "setApprovalForAll",
        "type": "function",
        "inputs": [
            {"name": "operator", "type": "address"},
            {"name": "approved", "type": "bool"},
        ],
        "outputs": [],
        "stateMutability": "nonpayable",
    },
    {
        "name": "isApprovedForAll",
        "type": "function",
        "inputs": [
            {"name": "owner",    "type": "address"},
            {"name": "operator", "type": "address"},
        ],
        "outputs": [{"type": "bool"}],
        "stateMutability": "view",
    },
]

w3 = Web3(Web3.HTTPProvider(RPC_URL, request_kwargs={"timeout": 30}))
ctf = w3.eth.contract(address=Web3.to_checksum_address(CTF_ADDR), abi=_CTF_ABI)

print(f"Wallet: {acct.address}")

for exchange in [EXCHANGE, NEG_RISK_EXCHANGE]:
    name = "CTF Exchange" if exchange == EXCHANGE else "NegRisk Exchange"
    try:
        already = ctf.functions.isApprovedForAll(acct.address, Web3.to_checksum_address(exchange)).call()
        print(f"\n{name}: allowance = {already}")
        if already:
            print(f"  -> already approved, skip")
            continue
        # Build + send tx
        nonce = w3.eth.get_transaction_count(acct.address)
        gas_price = int(w3.eth.gas_price * 1.3)
        tx = ctf.functions.setApprovalForAll(
            Web3.to_checksum_address(exchange), True
        ).build_transaction({
            "from":     acct.address,
            "nonce":    nonce,
            "gas":      100_000,
            "gasPrice": gas_price,
            "chainId":  137,
        })
        signed = acct.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        print(f"  -> TX sent: 0x{tx_hash.hex()}")
        print(f"  -> Waiting for receipt...")
        for i in range(30):
            import time
            time.sleep(2)
            try:
                rec = w3.eth.get_transaction_receipt(tx_hash)
                if rec:
                    if rec.status == 1:
                        print(f"  -> OK approved! gas_used={rec.gasUsed}")
                    else:
                        print(f"  -> FAIL! status={rec.status}")
                    break
            except Exception:
                continue
        else:
            print(f"  -> Not mined in 60s. Check polygonscan.com/tx/0x{tx_hash.hex()}")
    except Exception as e:
        print(f"{name}: ERROR {e}")
