"""
Entry point del engine — usa Orchestrator para gestionar todos los agentes.

Reemplaza main.py con lifecycle gestionado por Orchestrator.
Ejecutar con: python -m engine.main_orchestrated
"""
import asyncio
import logging
import sys
import os

os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/engine.log"),
    ],
)

from py_clob_client.client import ClobClient
from core.config import CONFIG
from engine.orchestrator import Orchestrator
from engine.modules.copy_trader import CopyTrader
from engine.modules.risk_manager import KillSwitch


async def main():
    orchestrator = Orchestrator()

    # Build CLOB client — credenciales desde CONFIG (env vars), nunca hardcodeadas
    client = ClobClient(
        "https://clob.polymarket.com",
        key=CONFIG.poly_private_key,
        chain_id=137,
    )
    client.set_api_creds(client.create_or_derive_api_creds())

    kill_switch = KillSwitch()

    # CopyTrader recibe referencia al memory agent para consultar contexto
    copy_trader = CopyTrader(
        client=client,
        bankroll=CONFIG.bankroll_usdc,
        kill_switch=kill_switch,
        memory=orchestrator.memory,  # inyectar memory agent
    )

    # Registrar agentes de trading (memory se gestiona internamente en orchestrator)
    orchestrator.register(copy_trader)

    mode = "SIMULACION" if CONFIG.dry_run else "LIVE"
    logging.info(f"[MAIN] Iniciando — modo {mode} | Bankroll: ${CONFIG.bankroll_usdc}")

    await orchestrator.run()


if __name__ == "__main__":
    asyncio.run(main())
