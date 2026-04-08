"""
Sincroniza el balance del wallet con el CLOB contract.
Llama update_balance_allowance para que el CLOB reconozca el USDC
que está en el wallet on-chain (después de redenciones).
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
from core.config import CONFIG

def main():
    client = ClobClient(
        "https://clob.polymarket.com",
        key=CONFIG.poly_private_key,
        chain_id=137,
    )
    client.set_api_creds(client.create_or_derive_api_creds())

    # Check balance BEFORE
    before = client.get_balance_allowance(
        BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
    )
    bal_before = float(before.get("balance", 0)) / 1e6
    print(f"Balance ANTES: ${bal_before:.4f}")

    # Sync — tells CLOB to re-read wallet ERC-20 balance
    result = client.update_balance_allowance(
        BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
    )
    print(f"Update result: {result}")

    # Check balance AFTER
    after = client.get_balance_allowance(
        BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
    )
    bal_after = float(after.get("balance", 0)) / 1e6
    print(f"Balance DESPUES: ${bal_after:.4f}")
    print(f"Diferencia: +${bal_after - bal_before:.4f}")

if __name__ == "__main__":
    main()
