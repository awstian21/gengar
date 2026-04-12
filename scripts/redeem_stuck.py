"""
redeem_stuck.py — Redención manual de posiciones ganadas atascadas.

Problema: profit_monitor procesó estas posiciones y las marcó como cerradas
en monitor_closed.json, pero las transacciones blockchain fallaron
("Transaction not found" en PublicNode). Los tokens siguen en el wallet.

Solución: este script hace la redención directamente, sin tocar el estado del bot.
Fetch fresco de la API → filtra redeemable=true y curPrice=1 → redime cada una.
"""

import asyncio
import json
import logging
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

import aiohttp
from web3 import Web3
from eth_account import Account

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger(__name__)

# ── Constantes ──────────────────────────────────────────────────────────────
PRIVATE_KEY  = os.environ["POLY_PRIVATE_KEY"]
WALLET       = Account.from_key(PRIVATE_KEY).address
DATA_API     = "https://data-api.polymarket.com"

CTF_ADDR     = Web3.to_checksum_address("0x4D97DCd97eC945f40cF65F87097ACe5EA0476045")
COLLATERAL   = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")

CTF_ABI = [
    {
        "name": "redeemPositions", "type": "function",
        "inputs": [
            {"name": "collateralToken",    "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId",        "type": "bytes32"},
            {"name": "indexSets",          "type": "uint256[]"},
        ],
        "outputs": [], "stateMutability": "nonpayable",
    },
    {
        "name": "payoutDenominator", "type": "function",
        "inputs": [{"name": "conditionId", "type": "bytes32"}],
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
    },
]

# Jerarquía RPC HTTP: dRPC (gratis, bueno) → Ankr → PublicNode
RPC_CANDIDATES = [
    ("dRPC",       "https://polygon.drpc.org"),
    ("Ankr",       os.environ.get("POLYGON_RPC_FALLBACK", "")),
    ("PublicNode", "https://polygon-bor-rpc.publicnode.com"),
]
# Alchemy si está configurado
_alchemy_url = os.environ.get("POLYGON_RPC_URL", "")
if "alchemy.com" in _alchemy_url:
    RPC_CANDIDATES.insert(0, ("Alchemy", _alchemy_url))


def _get_w3() -> tuple[str, Web3]:
    """Devuelve el primer RPC funcional."""
    for name, url in RPC_CANDIDATES:
        if not url:
            continue
        try:
            w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 15}))
            bn = w3.eth.block_number
            log.info(f"  RPC: {name} OK (bloque #{bn:,})")
            return name, w3
        except Exception as e:
            log.warning(f"  RPC: {name} fallo ({e}), probando siguiente...")
    raise RuntimeError("Todos los RPC fallaron")


async def fetch_positions(session: aiohttp.ClientSession) -> list[dict]:
    url = f"{DATA_API}/positions?user={WALLET}&sizeThreshold=0&limit=100"
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
        r.raise_for_status()
        return await r.json()


def redeem_position(w3: Web3, cid_hex: str, outcome_index: int, title: str) -> bool:
    """
    Redime una posición CTF. Devuelve True si la TX fue confirmada con éxito.
    """
    acct    = Account.from_key(PRIVATE_KEY)
    ctf     = w3.eth.contract(address=CTF_ADDR, abi=CTF_ABI)
    _hex    = cid_hex.lstrip("0x").zfill(64)
    cid     = bytes.fromhex(_hex)

    # Verificar que el oracle ya resolvió
    try:
        denom = ctf.functions.payoutDenominator(cid).call()
    except Exception as e:
        log.error(f"  [ERROR] payoutDenominator falló: {e}")
        return False

    if denom == 0:
        log.warning(f"  [SKIP] Oracle no resuelto aún: {title[:40]}")
        return False

    index_set = 2 ** outcome_index
    gas_price = int(w3.eth.gas_price * 1.4)   # +40% para prioridad
    nonce     = w3.eth.get_transaction_count(acct.address, "latest")

    tx = ctf.functions.redeemPositions(
        COLLATERAL, b"\x00" * 32, cid, [index_set]
    ).build_transaction({
        "from":     acct.address,
        "nonce":    nonce,
        "gas":      250_000,
        "gasPrice": gas_price,
        "chainId":  137,
    })

    signed  = acct.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    log.info(f"  TX enviada: 0x{tx_hash.hex()[:16]}...")

    # Esperar confirmación — hasta 90s (más tolerante que el bot)
    for attempt in range(45):
        time.sleep(2)
        try:
            receipt = w3.eth.get_transaction_receipt(tx_hash)
            if receipt:
                if receipt.status == 1:
                    log.info(f"  [OK] Redención confirmada en bloque #{receipt.blockNumber}")
                    return True
                else:
                    log.error(f"  [FAIL] TX revertida en bloque #{receipt.blockNumber}")
                    return False
        except Exception:
            pass  # Receipt aún no disponible — seguir esperando

    log.warning(f"  [TIMEOUT] TX no confirmada en 90s — puede estar en mempool")
    return False   # No confirmado, pero puede confirmar luego


async def main():
    log.info("=" * 60)
    log.info("REDEEM STUCK — Redención de posiciones ganadas")
    log.info(f"Wallet: {WALLET}")
    log.info("=" * 60)

    # 1. Obtener RPC
    log.info("\n[1/3] Conectando a Polygon RPC...")
    rpc_name, w3 = _get_w3()

    # 2. Fetch posiciones
    log.info("\n[2/3] Obteniendo posiciones de la API...")
    async with aiohttp.ClientSession() as session:
        positions = await fetch_positions(session)

    # 3. Filtrar: redeemable=true, curPrice=1, NO negativeRisk
    wins = [
        p for p in (positions or [])
        if p.get("redeemable")
        and float(p.get("curPrice") or 0) >= 0.99
        and not p.get("negativeRisk")
        and p.get("conditionId")
    ]

    if not wins:
        log.info("\nNo hay posiciones ganadas pendientes de redención.")
        return

    total_value = sum(float(p.get("size", 0)) for p in wins)
    log.info(f"\n[3/3] {len(wins)} posiciones a redimir | Valor total: ${total_value:.2f} USDC")
    log.info("-" * 60)

    # 4. Redimir cada una
    succeeded = 0
    failed    = 0

    for i, p in enumerate(wins, 1):
        title   = p.get("title", "")[:45]
        cid     = p.get("conditionId", "")
        o_idx   = int(p.get("outcomeIndex") or 0)
        size    = float(p.get("size") or 0)
        outcome = p.get("outcome", "?")

        log.info(f"\n[{i}/{len(wins)}] {title}")
        log.info(f"  Outcome: {outcome} (idx={o_idx}) | Size: {size:.4f} | CID: {cid[:14]}...")

        try:
            ok = redeem_position(w3, cid, o_idx, title)
            if ok:
                succeeded += 1
                log.info(f"  Redención exitosa — ${size:.2f} USDC liberados")
            else:
                failed += 1
        except Exception as e:
            log.error(f"  Excepción: {e}")
            failed += 1

        # Espaciar para evitar nonce conflicts y rate limits
        if i < len(wins):
            log.info("  Esperando 5s antes de la próxima...")
            time.sleep(5)

    log.info("\n" + "=" * 60)
    log.info(f"RESULTADO: {succeeded} OK / {failed} fallidas / {len(wins)} total")
    if succeeded > 0:
        value_ok = sum(
            float(p.get("size", 0)) for p in wins[:succeeded]
        )
        log.info(f"Aproximadamente ${total_value:.2f} USDC desbloqueados.")
    log.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
