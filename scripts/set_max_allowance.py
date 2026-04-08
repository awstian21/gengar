"""
set_max_allowance.py — Aprueba al CTF Exchange gastar el maximo USDC del wallet.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from web3 import Web3
from eth_account import Account
from core.config import CONFIG

WALLET       = Web3.to_checksum_address("0x486a56e0d51ce8db9da40fcaadcd37d6b7a6e6c3")
USDC_ADDR    = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")
CTF_EXCHANGE = Web3.to_checksum_address("0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E")
MAX_UINT     = 2**256 - 1

USDC_ABI = [
    {"name":"balanceOf","type":"function","inputs":[{"name":"account","type":"address"}],"outputs":[{"type":"uint256"}],"stateMutability":"view"},
    {"name":"allowance","type":"function","inputs":[{"name":"owner","type":"address"},{"name":"spender","type":"address"}],"outputs":[{"type":"uint256"}],"stateMutability":"view"},
    {"name":"approve","type":"function","inputs":[{"name":"spender","type":"address"},{"name":"amount","type":"uint256"}],"outputs":[{"type":"bool"}],"stateMutability":"nonpayable"},
]

def get_w3():
    rpcs = ["https://rpc.ankr.com/polygon", "https://polygon-bor-rpc.publicnode.com", CONFIG.polygon_rpc_url]
    for rpc in rpcs:
        try:
            w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 12}))
            _ = w3.eth.block_number
            print(f"  RPC OK: {rpc[:45]}")
            return w3
        except Exception as e:
            print(f"  RPC fail ({rpc[:30]}): {e}")
    raise RuntimeError("No RPC available")

def main():
    print("Conectando a Polygon...")
    w3   = get_w3()
    acct = Account.from_key(CONFIG.poly_private_key)
    usdc = w3.eth.contract(address=USDC_ADDR, abi=USDC_ABI)

    bal = usdc.functions.balanceOf(WALLET).call()
    alw = usdc.functions.allowance(WALLET, CTF_EXCHANGE).call()
    print(f"\nUSDC wallet on-chain : ${bal/1e6:.4f}")
    print(f"Allowance CTF Exchange: ${alw/1e6:.4f}" + (" (UNLIMITED)" if alw > 10**30 else ""))

    if alw > 10**30:
        print("\nAllowance ya es ilimitada. No se necesita accion.")
        print("Si aun tienes poco balance en el CLOB, es porque el wallet tiene poco USDC.")
        return

    print(f"\nAprobando allowance ilimitada para CTF Exchange...")
    nonce     = w3.eth.get_transaction_count(acct.address)
    gas_price = int(w3.eth.gas_price * 1.3)

    tx = usdc.functions.approve(CTF_EXCHANGE, MAX_UINT).build_transaction({
        "from": acct.address, "nonce": nonce,
        "gas": 60_000, "gasPrice": gas_price, "chainId": 137,
    })
    signed   = acct.sign_transaction(tx)
    tx_hash  = w3.eth.send_raw_transaction(signed.raw_transaction)
    print(f"Tx: 0x{tx_hash.hex()}")
    receipt  = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
    status   = "OK" if receipt["status"] == 1 else "FALLO"
    print(f"Confirmado bloque {receipt['blockNumber']} — {status}")

    bal2 = usdc.functions.balanceOf(WALLET).call()
    alw2 = usdc.functions.allowance(WALLET, CTF_EXCHANGE).call()
    print(f"\nResultado final:")
    print(f"  USDC wallet : ${bal2/1e6:.4f}")
    print(f"  Allowance   : {'UNLIMITED' if alw2 > 10**30 else f'${alw2/1e6:.4f}'}")

if __name__ == "__main__":
    main()
