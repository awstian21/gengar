"""
redeem_all_now.py — Cobra TODAS las posiciones ganadoras inmediatamente.

Standalone, no requiere engine corriendo. Bypasea MIN_BATCH gate.
Detecta posiciones con curPrice >= 0.99 y las redime via CTF contract.

Uso: python scripts/redeem_all_now.py
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Load env first
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

# UTF-8 stdout for Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    stream=sys.stdout,
)

from engine.modules.smart_redeemer import SmartRedeemer  # noqa: E402


async def main():
    print("=" * 70)
    print("REDEEM ALL NOW — cobrando posiciones ganadoras")
    print("=" * 70)

    redeemer = SmartRedeemer()
    await redeemer.redeem_now()

    print()
    print("=" * 70)
    print("Cobro completo. Revisa tu balance de USDC en Polygon.")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
