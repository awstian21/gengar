"""
Force manual redeem — bypass MIN_BATCH check.
Llama a SmartRedeemer.redeem_now() directamente.

Uso:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\force_redeem.py
"""
from __future__ import annotations
import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
)

from engine.modules.smart_redeemer import SmartRedeemer


async def main():
    logging.info("Starting force redeem")
    r = SmartRedeemer()
    await r.redeem_now()
    logging.info("Done.")


if __name__ == "__main__":
    asyncio.run(main())
