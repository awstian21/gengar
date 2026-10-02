"""Credential-free paper observer for selected Polymarket wallets."""

import asyncio
import json
import logging
import sys
import time
from pathlib import Path

import aiohttp

from core.copy_observer_metrics import (
    assess_copy_executability,
    best_book_price,
    copy_slippage,
    is_weather_market,
)
from engine.modules.chain_watcher import ChainWatcher
from engine.modules.shared_log_hub import SharedLogHub


WALLETS = {
    "coldmath": "0x594edb9112f526fa6a80b8f858a6379c8a2c1c11",
    "hymolu": "0x17e313bb9173febb23c865a2ef8a4e8e0eaf9ba5",
    "ascetic0x": "0xfcbecc7e5186e88e03445b81f593685d62828f44",
    "hondacivic": "0x15ceffed7bf820cd2d90f90ea24ae9909f5cd5fa",
    # Weather-only shadow source. Its sports activity is explicitly excluded
    # from future candidate analysis because the historical sub-book lost money.
    "joemeteorologist": "0x1838cca016850ac7185a9b149fe7d0bd2d6629b4",
}
DATA_API = "https://data-api.polymarket.com/activity"
CLOB_BOOK = "https://clob.polymarket.com/book"
POLL_SECONDS = 4
JOURNAL_PATH = Path("logs/copy_observer_journal.jsonl")
HEARTBEAT_PATH = Path("logs/copy_observer.heartbeat")
WEATHER_ONLY_LEADERS = {"joemeteorologist"}


def _trade_key(row: dict) -> str:
    return "|".join(
        str(row.get(key, ""))
        for key in ("transactionHash", "asset", "side", "timestamp", "price", "size")
    )


async def _activity(session: aiohttp.ClientSession, wallet: str) -> list[dict]:
    params = {"user": wallet, "limit": "30", "type": "TRADE"}
    async with session.get(DATA_API, params=params, timeout=8) as response:
        if response.status != 200:
            return []
        data = await response.json()
        return data if isinstance(data, list) else []


async def _book_price(session: aiohttp.ClientSession, token_id: str, side: str):
    if not token_id:
        return None
    try:
        async with session.get(
            CLOB_BOOK, params={"token_id": token_id}, timeout=5
        ) as response:
            if response.status != 200:
                return None
            return best_book_price(await response.json(), side)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None


async def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    if JOURNAL_PATH.exists():
        for raw in JOURNAL_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                seen.add(json.loads(raw)["key"])
            except (ValueError, KeyError, TypeError):
                continue

    async with aiohttp.ClientSession() as session:
        # Seed current activity so startup never reports old trades as fresh copies.
        initial = await asyncio.gather(*(_activity(session, w) for w in WALLETS.values()))
        for rows in initial:
            seen.update(_trade_key(row) for row in rows)
        logging.critical(
            "[COPY_OBSERVER] ACTIVE PAPER | wallets=%s | poll=%ss | seeded=%s",
            ",".join(WALLETS), POLL_SECONDS, len(seen),
        )

        async def onchain_signal(
            token_id: str, leader_price: float, leader_name: str, leader: dict
        ) -> None:
            observed_at = time.time()
            copy_price = await _book_price(session, token_id, "BUY")
            quote_latency = time.time() - observed_at
            slippage = (
                copy_slippage("BUY", leader_price, copy_price)
                if copy_price is not None else None
            )
            key = (
                f"onchain|{leader_name}|{token_id}|"
                f"{int(observed_at // 2)}|{leader_price:.6f}"
            )
            record = {
                "key": key,
                "observed_at": observed_at,
                "source": "polygon_order_filled_wss",
                "leader": leader_name,
                "wallet": leader.get("wallet", ""),
                "side": "BUY",
                "title": "",
                "outcome": "",
                "token_id": token_id,
                "leader_price": leader_price,
                "copy_price": copy_price,
                "slippage": slippage,
                "latency_s": quote_latency,
                "latency_kind": "wss_event_to_book_quote",
                "executability": assess_copy_executability(
                    source="polygon_order_filled_wss",
                    latency_s=quote_latency,
                    slippage=slippage,
                ),
                "leader_size": None,
                "transaction_hash": "",
                "paper_only": True,
            }
            with JOURNAL_PATH.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=True) + "\n")
            logging.info(
                "[COPY_OBSERVER:CHAIN] %s BUY @ %.3f | copy=%s quote=%.2fs slip=%s",
                leader_name,
                leader_price,
                f"{copy_price:.3f}" if copy_price is not None else "N/A",
                quote_latency,
                f"{slippage:.1%}" if slippage is not None else "N/A",
            )

        chain_watcher = ChainWatcher(
            [
                {"name": name, "wallet": wallet}
                for name, wallet in WALLETS.items()
            ],
            onchain_signal,
        )
        log_hub = SharedLogHub(list(WALLETS.values()))
        log_hub.register(chain_watcher._handle_log)
        chain_task = asyncio.create_task(log_hub.run())

        try:
            while True:
                HEARTBEAT_PATH.touch()
                snapshots = await asyncio.gather(
                    *(_activity(session, wallet) for wallet in WALLETS.values()),
                    return_exceptions=True,
                )
                now = time.time()
                for (name, wallet), rows in zip(WALLETS.items(), snapshots):
                    if isinstance(rows, Exception):
                        logging.warning("[COPY_OBSERVER] %s activity error: %s", name, rows)
                        continue
                    for trade in reversed(rows):
                        key = _trade_key(trade)
                        if key in seen:
                            continue
                        seen.add(key)
                        title = str(trade.get("title", ""))
                        if name in WEATHER_ONLY_LEADERS and not is_weather_market(title):
                            logging.info(
                                "[COPY_OBSERVER] %s non-weather observation ignored", name
                            )
                            continue
                        side = str(trade.get("side", "BUY")).upper()
                        leader_price = float(trade.get("price") or 0)
                        copy_price = await _book_price(session, str(trade.get("asset", "")), side)
                        latency = max(0.0, now - float(trade.get("timestamp") or now))
                        slippage = (
                            copy_slippage(side, leader_price, copy_price)
                            if copy_price is not None else None
                        )
                        record = {
                            "key": key,
                            "observed_at": now,
                            "source": "data_api_poll",
                            "leader": name,
                            "wallet": wallet,
                            "side": side,
                            "title": title,
                            "outcome": trade.get("outcome", ""),
                            "token_id": trade.get("asset", ""),
                            "leader_price": leader_price,
                            "copy_price": copy_price,
                            "slippage": slippage,
                            "latency_s": latency,
                            "latency_kind": "data_api_timestamp_to_book_quote",
                            "executability": assess_copy_executability(
                                source="data_api_poll", latency_s=latency, slippage=slippage
                            ),
                            "leader_size": float(trade.get("size") or 0),
                            "transaction_hash": trade.get("transactionHash", ""),
                            "paper_only": True,
                        }
                        with JOURNAL_PATH.open("a", encoding="utf-8") as handle:
                            handle.write(json.dumps(record, ensure_ascii=True) + "\n")
                        logging.info(
                            "[COPY_OBSERVER:REST] %s %s %s @ %.3f | copy=%s latency=%.1fs slip=%s",
                            name, side, str(trade.get("outcome", "?")), leader_price,
                            f"{copy_price:.3f}" if copy_price is not None else "N/A",
                            latency,
                            f"{slippage:.1%}" if slippage is not None else "N/A",
                        )
                await asyncio.sleep(POLL_SECONDS)
        finally:
            chain_task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
