"""Public, read-only detector for newly opened Polymarket events.

This process deliberately has no imports from execution, config, wallets, or Redis.
It establishes a Gamma baseline once, then records only subsequently discovered pools.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import time
from pathlib import Path

import aiohttp

GAMMA_KEYSET_URL = "https://gamma-api.polymarket.com/events/keyset"
DATA_TRADES_URL = "https://data-api.polymarket.com/trades"
POLL_SECONDS = 30
EARLY_ENTRY_WINDOW_SECONDS = 30 * 60
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = PROJECT_ROOT / "research" / "market_intelligence"
STATE_PATH = ROOT / "pool_detector_state.json"
EVENTS_PATH = ROOT / "new_pools.jsonl"
ENTRIES_PATH = ROOT / "first_entries.jsonl"
HEARTBEAT_PATH = PROJECT_ROOT / "logs" / "market_intelligence_observer.heartbeat"
RAG_PATH = Path(os.environ.get("GENGAR_VAULT_PATH", "C:/Obsidian/GengarVault")) / "80_ops" / "market_intelligence_observer.md"


def _load_state() -> dict:
    try:
        value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = int(time.time())
    STATE_PATH.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


def _as_list(value: object) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except ValueError:
            return []
        return decoded if isinstance(decoded, list) else []
    return []


def _is_btc_intraday_event(event: dict) -> bool:
    slug = str(event.get("slug", ""))
    return "btc-updown-5m-" in slug or "btc-updown-15m-" in slug


def _event_record(event: dict) -> dict:
    markets = event.get("markets") or []
    return {
        "observed_at": time.time(),
        "event_id": str(event.get("id", "")),
        "title": event.get("title", ""),
        "slug": event.get("slug", ""),
        "creation_date": event.get("creationDate") or event.get("createdAt"),
        "market_count": len(markets),
        "condition_ids": [m.get("conditionId") for m in markets if m.get("conditionId")],
        "token_ids": [token for m in markets for token in _as_list(m.get("clobTokenIds"))],
        "verdict": "observe",
        "source": "gamma_events_keyset",
        "paper_only": True,
    }


def _entry_record(event: dict, condition_id: str, trade: dict) -> dict:
    wallet = str(trade.get("proxyWallet") or trade.get("wallet") or "")
    asset = str(trade.get("asset") or "")
    side = str(trade.get("side") or "")
    timestamp = str(trade.get("timestamp") or "")
    return {
        "observed_at": time.time(),
        "event_id": event["event_id"],
        "event_title": event["title"],
        "condition_id": condition_id,
        "wallet": wallet,
        "asset": asset,
        "side": side,
        "price": trade.get("price"),
        "size": trade.get("size"),
        "timestamp": timestamp,
        "entry_key": "|".join((condition_id, wallet, asset, side, timestamp)),
        "source": "data_api_public_trades",
        "paper_only": True,
    }


async def fetch_events(session: aiohttp.ClientSession) -> list[dict]:
    params = {"limit": 100, "order": "createdAt", "ascending": "false", "closed": "false"}
    async with session.get(GAMMA_KEYSET_URL, params=params) as response:
        response.raise_for_status()
        payload = await response.json()
    return payload.get("events", []) if isinstance(payload, dict) else payload


async def fetch_market_trades(session: aiohttp.ClientSession, condition_id: str) -> list[dict]:
    params = {"market": condition_id, "limit": 100, "filterType": "CASH"}
    async with session.get(DATA_TRADES_URL, params=params) as response:
        response.raise_for_status()
        payload = await response.json()
    return payload if isinstance(payload, list) else []


def append_rag(records: list[dict]) -> None:
    if not records:
        return
    RAG_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Market Intelligence Observer\n", "\n", "## New Pools\n"]
    for row in records:
        lines.append(f"- {row['observed_at']:.0f} | `{row['event_id']}` | {row['title']} | observe\n")
    with RAG_PATH.open("a", encoding="utf-8") as handle:
        handle.writelines(lines)


async def run_once() -> int:
    ROOT.mkdir(parents=True, exist_ok=True)
    state = _load_state()
    seen = set(state.get("seen_event_ids", []))
    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        events = await fetch_events(session)
    current = {str(event.get("id", "")) for event in events if event.get("id") is not None}
    if not seen:
        _save_state({"seen_event_ids": sorted(current), "tracked_pools": {}, "seen_entry_keys": []})
        logging.info("[MARKET_INTEL] baseline established: %d active events", len(current))
        return 0
    new_records = [_event_record(event) for event in events if str(event.get("id", "")) not in seen and _is_btc_intraday_event(event)]
    if new_records:
        with EVENTS_PATH.open("a", encoding="utf-8") as handle:
            for record in new_records:
                handle.write(json.dumps(record) + "\n")
        append_rag(new_records)
        logging.info("[MARKET_INTEL] %d new pools recorded", len(new_records))
    now = time.time()
    tracked = {
        pool_id: tracked_pool
        for pool_id, tracked_pool in state.get("tracked_pools", {}).items()
        if _is_btc_intraday_event(tracked_pool.get("event", {}))
    }
    for record in new_records:
        tracked[record["event_id"]] = {"event": record, "expires_at": now + EARLY_ENTRY_WINDOW_SECONDS}

    seen_entry_keys = set(state.get("seen_entry_keys", []))
    entries: list[dict] = []
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for pool_id, tracked_pool in list(tracked.items()):
            if float(tracked_pool.get("expires_at", 0)) < now:
                tracked.pop(pool_id, None)
                continue
            event = tracked_pool["event"]
            for condition_id in event.get("condition_ids", []):
                try:
                    trades = await fetch_market_trades(session, condition_id)
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    continue
                for trade in sorted(trades, key=lambda row: int(row.get("timestamp") or 0)):
                    entry = _entry_record(event, condition_id, trade)
                    if entry["wallet"] and entry["entry_key"] not in seen_entry_keys:
                        seen_entry_keys.add(entry["entry_key"])
                        entries.append(entry)
    if entries:
        with ENTRIES_PATH.open("a", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(json.dumps(entry) + "\n")
        logging.info("[MARKET_INTEL] %d early public entries recorded", len(entries))
    _save_state({
        "seen_event_ids": sorted(seen | current),
        "tracked_pools": tracked,
        "seen_entry_keys": sorted(seen_entry_keys)[-10000:],
    })
    return len(new_records)


async def run_forever() -> None:
    while True:
        try:
            await run_once()
            HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
            HEARTBEAT_PATH.touch()
        except Exception as error:
            logging.warning("[MARKET_INTEL] poll failed: %s", type(error).__name__)
        await asyncio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_once() if args.once else run_forever())
