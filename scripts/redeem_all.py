"""
Redime TODAS las posiciones ganadas (redeemable=True, curPrice~1.0) en una sola pasada.
Usa publicnode RPC para no consumir cuota de Alchemy.
"""
import sys, os, time, requests
sys.path.insert(0, 'D:/claude/polybot')
from dotenv import load_dotenv
load_dotenv('D:/claude/polybot/.env')

from web3 import Web3
from eth_account import Account
from core.config import CONFIG

# ── Contratos ────────────────────────────────────────────────────────────────
_COLLATERAL  = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")
_CTF_ADDR    = Web3.to_checksum_address("0x4D97DCd97eC945f40cF65F87097ACe5EA0476045")
_NEG_RISK    = Web3.to_checksum_address("0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296")

_CTF_ABI = [{
    "name": "redeemPositions", "type": "function",
    "inputs": [
        {"name": "collateralToken",    "type": "address"},
        {"name": "parentCollectionId", "type": "bytes32"},
        {"name": "conditionId",        "type": "bytes32"},
        {"name": "indexSets",          "type": "uint256[]"},
    ],
    "outputs": [], "stateMutability": "nonpayable",
}, {
    "name": "payoutDenominator", "type": "function",
    "inputs": [{"name": "conditionId", "type": "bytes32"}],
    "outputs": [{"type": "uint256"}], "stateMutability": "view",
}]

_NEG_ABI = [{
    "name": "redeemPositions", "type": "function",
    "inputs": [
        {"name": "conditionId", "type": "bytes32"},
        {"name": "amounts",     "type": "uint256[]"},
    ],
    "outputs": [], "stateMutability": "nonpayable",
}]

# ── Setup ─────────────────────────────────────────────────────────────────────
w3   = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com", request_kwargs={"timeout": 30}))
acct = Account.from_key(CONFIG.poly_private_key)
ctf  = w3.eth.contract(address=_CTF_ADDR, abi=_CTF_ABI)
neg  = w3.eth.contract(address=_NEG_RISK, abi=_NEG_ABI)

print(f"Wallet: {acct.address}")
print(f"Connected: {w3.is_connected()}")

# ── Fetch positions ───────────────────────────────────────────────────────────
wallet = acct.address
r = requests.get(f'https://data-api.polymarket.com/positions?user={wallet}&limit=100', timeout=15)
positions = r.json()

redeemable = [
    p for p in positions
    if p.get('redeemable') and float(p.get('curPrice', 0) or 0) >= 0.95
]

print(f"\nPosiciones a redimir: {len(redeemable)}")
total_expected = sum(float(p.get('size', 0) or 0) for p in redeemable)
print(f"Total esperado: ${total_expected:.2f} USDC\n")

if not redeemable:
    print("Nada que redimir.")
    sys.exit(0)

# ── Redimir una a una ─────────────────────────────────────────────────────────
redeemed_count = 0
redeemed_total = 0.0

for p in redeemable:
    title      = (p.get('title') or p.get('market', '?'))[:55]
    size       = float(p.get('size', 0) or 0)
    cid_raw    = p.get('conditionId', '')
    o_idx      = int(p.get('outcomeIndex', 0) or 0)
    neg_risk   = p.get('negativeRisk', False)
    cur_price  = float(p.get('curPrice', 0) or 0)

    print(f"[REDEEM] {title}")
    print(f"         size={size:.2f} cid={cid_raw[:16]}... outcomeIdx={o_idx} negRisk={neg_risk}")

    if not cid_raw:
        print("         SKIP — sin conditionId\n")
        continue

    try:
        _hex = cid_raw[2:] if cid_raw.startswith(('0x','0X')) else cid_raw
        cid  = bytes.fromhex(_hex.zfill(64))

        # Verificar que el oracle resolvió
        denom = ctf.functions.payoutDenominator(cid).call()
        if denom == 0:
            print(f"         SKIP — oracle aún no resolvió (denom=0)\n")
            continue

        gas_price = int(w3.eth.gas_price * 1.4)
        nonce     = w3.eth.get_transaction_count(acct.address, 'pending')

        if neg_risk:
            # NegRiskAdapter
            amounts = [0, int(size * 1e6)] if o_idx == 1 else [int(size * 1e6), 0]
            tx = neg.functions.redeemPositions(cid, amounts).build_transaction({
                "from": acct.address, "nonce": nonce,
                "gas": 300_000, "gasPrice": gas_price, "chainId": 137,
            })
        else:
            # CTF estándar
            index_set = 2 ** o_idx
            tx = ctf.functions.redeemPositions(
                _COLLATERAL, b"\x00" * 32, cid, [index_set]
            ).build_transaction({
                "from": acct.address, "nonce": nonce,
                "gas": 200_000, "gasPrice": gas_price, "chainId": 137,
            })

        signed  = acct.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        print(f"         TX enviada: 0x{tx_hash.hex()[:16]}...")

        # Esperar confirmación
        for _ in range(20):
            time.sleep(2)
            receipt = w3.eth.get_transaction_receipt(tx_hash)
            if receipt:
                status = "✓ OK" if receipt.status == 1 else "✗ FAIL"
                print(f"         {status} (block={receipt.blockNumber})")
                if receipt.status == 1:
                    redeemed_count += 1
                    redeemed_total += size
                break
        else:
            print("         TIMEOUT — sin confirmación en 40s")

    except Exception as e:
        print(f"         ERROR: {e}")

    print()
    time.sleep(1)  # pausa entre txs

# ── Resultado final ───────────────────────────────────────────────────────────
print("=" * 55)
print(f"COMPLETADO: {redeemed_count}/{len(redeemable)} posiciones redimidas")
print(f"TOTAL RECUPERADO: ~${redeemed_total:.2f} USDC")

# Verificar balance final en CLOB
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
client = ClobClient("https://clob.polymarket.com", key=CONFIG.poly_private_key, chain_id=137)
client.set_api_creds(client.create_or_derive_api_creds())

# Sync balance first
client.update_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
time.sleep(3)

bal = client.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
clob_bal = float(bal.get('balance', 0)) / 1e6
print(f"CLOB balance ahora: ${clob_bal:.4f} USDC")
