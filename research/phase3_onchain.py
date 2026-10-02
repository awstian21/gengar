"""Phase 3: on-chain verification - USDC balance on Polygon + tx history count via Polygonscan."""
import json, time
from pathlib import Path
import httpx

OUT = Path("D:/claude/polybot/research")
WALLETS = [
    ("gengar_top1","0x2055b6a642839e86644d381c619aabc0afec1d9d"),
    ("gengar_top3","0xaf2ebcdfadc60f8c56549d2663ce05fc3d66dd28"),
    ("gengar_top6","0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc"),
    ("gengar_top7","0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7"),
    ("gengar_top5","0x0a67dce598eded48079fa02d3fa9745cd08988e2"),
    ("gengar_top2","0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246"),
    ("gengar_top4","0x636a7413ab8cee5e5689c038aeb5abc432e41140"),
    ("rank97","0x5eeb2911bf927d7ded5fccf150293105ef7e01b2"),
    ("rank435","0xe6a3e2f9af2bc666692a6da98009659ad8aa04be"),
    ("rank89","0x9902cc1ffb582e079c902380b655fdc3afb534b3"),
    ("rank146","0x38807741f9f8a18dd257286e7539b3175be5ab7d"),
    ("lucky","0xd4253cf046d1e7080c2bab443737710d55a9c0e4"),
    ("rank450","0x50e9c0d387c3889eb457d0d0071fcd258e055efe"),
]

# USDC (PoS) on Polygon - legacy
USDC_LEGACY = "0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174"
# USDC native Polygon (newer)
USDC_NATIVE = "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359"
RPC = "https://polygon-bor-rpc.publicnode.com"

def rpc_call(client, method, params):
    r = client.post(RPC, json={"jsonrpc":"2.0","id":1,"method":method,"params":params}, timeout=20)
    return r.json().get("result")

def balance_erc20(client, addr, token):
    # balanceOf(address) selector 0x70a08231 + padded address
    data = "0x70a08231" + "000000000000000000000000" + addr[2:].lower()
    hex_res = rpc_call(client, "eth_call", [{"to": token, "data": data}, "latest"])
    if not hex_res or hex_res == "0x":
        return 0
    return int(hex_res, 16) / 1e6

def polygonscan_txcount(client, addr):
    """Total tx count via polygonscan (no key) — count of last 10000 outgoing normal tx"""
    try:
        r = client.get("https://api.polygonscan.com/api", params={
            "module": "account","action":"txlist","address": addr,
            "startblock":0,"endblock":99999999,"page":1,"offset":5000,"sort":"desc"
        }, timeout=30)
        j = r.json()
        if j.get("status") in ("1","0"):
            txs = j.get("result",[]) or []
            return {"n_tx_sampled": len(txs) if isinstance(txs,list) else 0,
                    "message": j.get("message")}
    except Exception as e:
        return {"error": str(e)}
    return {}

def main():
    out = {}
    with httpx.Client(headers={"User-Agent":"polybot-research/1.0"}) as c:
        for name, addr in WALLETS:
            print(f"\n=== {name} {addr} ===")
            try:
                bal_legacy = balance_erc20(c, addr, USDC_LEGACY)
            except Exception as e:
                bal_legacy = None; print(f"  legacy err {e}")
            try:
                bal_native = balance_erc20(c, addr, USDC_NATIVE)
            except Exception as e:
                bal_native = None; print(f"  native err {e}")
            # MATIC balance
            try:
                hex_res = rpc_call(c, "eth_getBalance", [addr, "latest"])
                matic = int(hex_res,16)/1e18 if hex_res else 0
            except Exception:
                matic = None
            try:
                nonce_hex = rpc_call(c, "eth_getTransactionCount", [addr, "latest"])
                nonce = int(nonce_hex, 16) if nonce_hex else None
            except Exception:
                nonce = None

            txc = polygonscan_txcount(c, addr)
            out[name] = {
                "addr": addr,
                "usdc_legacy": bal_legacy,
                "usdc_native": bal_native,
                "matic": matic,
                "nonce_outgoing_tx_count": nonce,
                "polygonscan_last_5000_sample": txc,
            }
            print(f"  USDC legacy={bal_legacy}  native={bal_native}  MATIC={matic}  nonce={nonce}  {txc}")
            time.sleep(0.4)
    (OUT / "phase3_onchain.json").write_text(json.dumps(out, indent=2))
    print("\nwrote phase3_onchain.json")

if __name__ == "__main__":
    main()
