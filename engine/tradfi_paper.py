"""Credential-free paper runner for Gold, WTI and US equity daily models."""

import asyncio
import logging
import sys
from pathlib import Path

from core.clob_book_cache import get_clob_book_cache
from core.demo_guard import DemoKillSwitch
from engine.modules import auto_gold, auto_oil, auto_stocks
from engine.modules.auto_gold import AutoGoldEngine
from engine.modules.auto_oil import AutoOilEngine
from engine.modules.auto_stocks import AutoStocksEngine

HEARTBEAT_PATH = Path("logs/tradfi_paper.heartbeat")


async def _heartbeat() -> None:
    while True:
        HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_PATH.touch()
        await asyncio.sleep(30)


def _assert_paper_locks() -> None:
    if not auto_gold._PAPER_LOCKED:
        raise RuntimeError("AutoGold paper lock is disabled")
    if not auto_oil._PAPER_LOCKED:
        raise RuntimeError("AutoOil paper lock is disabled")
    if not auto_stocks.STOCKS_LOG_ONLY:
        raise RuntimeError("AutoStocks paper lock is disabled")


async def main() -> None:
    _assert_paper_locks()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    kill_switch = DemoKillSwitch()
    models = (
        AutoGoldEngine(client=None, kill_switch=kill_switch),
        AutoOilEngine(client=None, kill_switch=kill_switch),
        AutoStocksEngine(client=None, kill_switch=kill_switch),
    )
    logging.critical(
        "[TRADFI_PAPER] ACTIVE | no authenticated client | Gold+WTI+Stocks"
    )
    await asyncio.gather(
        _heartbeat(),
        get_clob_book_cache().run(),
        *(model.run() for model in models),
    )


if __name__ == "__main__":
    asyncio.run(main())
