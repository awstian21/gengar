"""Run AutoBTC BTC-only against live market data in paper mode."""

from __future__ import annotations

import asyncio
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, ROOT)

# Force paper mode before importing CONFIG through AutoBTC.
os.environ["DRY_RUN"] = "true"
os.environ["AUTO_BTC_ONLY"] = "true"
os.environ["LIVE_PILOT"] = "false"

from engine.modules import auto_btc as auto_btc_mod
from engine.modules.auto_btc import AutoBTC
from engine.modules.risk_manager import KillSwitch


async def main() -> None:
    os.makedirs("logs", exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler("logs/auto_btc_btc_paper_runner.log", encoding="utf-8"),
        ],
    )

    btc_cfg = dict(auto_btc_mod.SUPPORTED_ASSETS["BTC"])
    auto_btc_mod.SUPPORTED_ASSETS.clear()
    auto_btc_mod.SUPPORTED_ASSETS.update({"BTC": btc_cfg})
    auto_btc_mod.POSITIONS_FILE = "logs/auto_btc_btc_paper_positions.json"
    auto_btc_mod.JOURNAL_FILE = "logs/auto_btc_btc_paper_journal.jsonl"

    kill_switch = KillSwitch()
    bot = AutoBTC(
        client=None,
        kill_switch=kill_switch,
        status_file="logs/auto_btc_btc_paper_status.json",
    )

    logging.info("[AUTO_BTC_PAPER] BTC-only paper runner active; live data, no real orders")
    await bot.run()


if __name__ == "__main__":
    asyncio.run(main())
