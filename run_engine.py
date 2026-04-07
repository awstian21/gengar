import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import asyncio
import logging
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
from core.event_bus import bus
from core.block_monitor import block_monitor
from engine.modules.latency_arb import LatencyArbEngine
from engine.modules.market_maker import MarketMaker
from engine.modules.risk_manager import KillSwitch


async def main():
    await bus.connect()

    # ── 1. Block monitor arranca primero y establece checkpoint ──
    # Lanza el monitor en background y espera primer bloque
    asyncio.create_task(block_monitor.run())
    try:
        await block_monitor.wait_ready(timeout=10.0)
        logging.info(
            f"[ENGINE] Block monitor listo | "
            f"Checkpoint: #{block_monitor.start_block:,} | "
            f"Latencia Polygon: {block_monitor.latency_ms:.0f}ms"
        )
    except asyncio.TimeoutError:
        logging.warning("[ENGINE] Block monitor tardó en arrancar — continuando")

    # ── 2. Autenticar en Polymarket ──────────────────────────────
    client = ClobClient(
        "https://clob.polymarket.com",
        key=CONFIG.poly_private_key,
        chain_id=137,
    )
    client.set_api_creds(client.create_or_derive_api_creds())

    bankroll    = CONFIG.bankroll_usdc
    kill_switch = KillSwitch()

    arb_engine = LatencyArbEngine(client, bankroll, kill_switch)
    mm_engine  = MarketMaker(client, bankroll, kill_switch, token_ids=[])

    mode = "SIMULACION" if CONFIG.dry_run else "LIVE"
    logging.info(f"[ENGINE] Iniciado — modo {mode} | Bankroll: ${bankroll}")
    await bus.publish("ALERT", {
        "message": (
            f"Engine iniciado — {mode} | "
            f"Bankroll: ${bankroll} | "
            f"Bloque Polygon: #{block_monitor.start_block:,}"
        )
    })

    # ── 3. Todos los módulos en paralelo ─────────────────────────
    await asyncio.gather(
        arb_engine.run(),
        mm_engine.run(),
    )


if __name__ == "__main__":
    asyncio.run(main())
