"""Read-only BTC Perps microstructure capture for research.

Writes public Polymarket Perps snapshots only.  It has no signer, credentials,
order builder, or execution dependency.  It is intentionally separate from
AutoBTC and cannot place an order.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import signal
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from time import monotonic

REQUEST_TIMEOUT_SECONDS = 30.0
from typing import Any

from polymarket import AsyncPublicClient

BTC_INSTRUMENT_ID = 6
DEFAULT_OUTPUT = Path("data/perps_microstructure")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_float(value: Decimal | float | int | None) -> float | None:
    return float(value) if value is not None else None


def book_metrics(book: Any) -> dict[str, float | int | None]:
    bids = [(float(x.price), float(x.quantity)) for x in book.bids]
    asks = [(float(x.price), float(x.quantity)) for x in book.asks]
    best_bid = bids[0][0] if bids else None
    best_ask = asks[0][0] if asks else None
    mid = (best_bid + best_ask) / 2 if best_bid is not None and best_ask is not None else None
    bid_usd = sum(price * qty for price, qty in bids)
    ask_usd = sum(price * qty for price, qty in asks)
    total = bid_usd + ask_usd
    return {
        "sequence": int(book.sequence),
        "book_timestamp": book.timestamp.isoformat(),
        "best_bid": best_bid,
        "best_ask": best_ask,
        "mid": mid,
        "spread": (best_ask - best_bid) if mid is not None else None,
        "spread_bps": ((best_ask - best_bid) / mid * 10_000) if mid else None,
        "bid_depth_usd_top10": bid_usd,
        "ask_depth_usd_top10": ask_usd,
        "imbalance_top10": ((bid_usd - ask_usd) / total) if total else None,
        "bid_levels": len(bids),
        "ask_levels": len(asks),
    }


@dataclass
class CaptureStats:
    snapshots: int = 0
    trades: int = 0
    errors: int = 0


class Capture:
    def __init__(self, output_dir: Path, interval_seconds: float) -> None:
        self.output_dir = output_dir
        self.interval_seconds = interval_seconds
        self.seen_trade_ids: set[int] = set()
        self.stop = asyncio.Event()
        self.stats = CaptureStats()
        self.last_trade_poll = 0.0

    def path_for(self, at: datetime) -> Path:
        folder = self.output_dir / at.strftime("%Y-%m-%d")
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "BTC-USD.jsonl"

    def append(self, record: dict[str, Any], at: datetime) -> None:
        with self.path_for(at).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")

    async def newest_trades(self, client: AsyncPublicClient) -> list[dict[str, Any]]:
        # The first page is newest-first. Sampling faster than the page size avoids
        # an unbounded historical request; ids provide idempotent deduplication.
        rows: list[dict[str, Any]] = []
        async for page in client.list_perps_trades(instrument_id=BTC_INSTRUMENT_ID):
            for trade in page.items:
                if trade.trade_id in self.seen_trade_ids:
                    continue
                self.seen_trade_ids.add(trade.trade_id)
                rows.append({
                    "trade_id": trade.trade_id,
                    "side": trade.side,
                    "price": as_float(trade.price),
                    "quantity": as_float(trade.quantity),
                    "timestamp": trade.timestamp.isoformat(),
                })
            break
        # Bound memory while retaining enough ids to reject a repeated first page.
        if len(self.seen_trade_ids) > 200_000:
            self.seen_trade_ids = set(sorted(self.seen_trade_ids)[-100_000:])
        return rows

    async def one_snapshot(self, client: AsyncPublicClient) -> None:
        received = utc_now()
        book_task = client.fetch_perps_book(instrument_id=BTC_INSTRUMENT_ID, depth=10)
        tickers_task = client.fetch_perps_tickers()
        book, tickers = await asyncio.wait_for(
            asyncio.gather(book_task, tickers_task), timeout=REQUEST_TIMEOUT_SECONDS
        )
        trades: list[dict[str, Any]] = []
        if monotonic() - self.last_trade_poll >= 60:
            self.last_trade_poll = monotonic()
            try:
                trades = await asyncio.wait_for(self.newest_trades(client), timeout=15.0)
            except (asyncio.TimeoutError, OSError):
                self.stats.errors += 1
        ticker = next((item for item in tickers if item.instrument_id == BTC_INSTRUMENT_ID), None)
        if ticker is None:
            raise RuntimeError("BTC-USD ticker absent from public ticker list")
        record = {
            "schema": "gengar.perps-microstructure.v1",
            "received_at": received.isoformat(),
            "instrument_id": BTC_INSTRUMENT_ID,
            "symbol": "BTC-USD",
            "book": book_metrics(book),
            "ticker": {
                "index_price": as_float(ticker.index_price),
                "mark_price": as_float(ticker.mark_price),
                "last_price": as_float(ticker.last_price),
                "mid_price": as_float(ticker.mid_price),
                "open_interest": as_float(ticker.open_interest),
                "funding_rate": as_float(ticker.funding_rate),
                "next_funding": ticker.next_funding.isoformat(),
                "ticker_timestamp": ticker.timestamp.isoformat(),
                "volume_24h": as_float(ticker.volume_24h),
            },
            "trades": trades,
        }
        self.append(record, received)
        self.stats.snapshots += 1
        self.stats.trades += len(trades)

    async def run(self, duration_seconds: float) -> None:
        started = monotonic(); last_report = started
        async with AsyncPublicClient() as client:
            while not self.stop.is_set() and (duration_seconds <= 0 or monotonic() - started < duration_seconds):
                cycle_start = monotonic()
                try:
                    await self.one_snapshot(client)
                except Exception as exc:  # Public endpoint resilience; preserve capture process.
                    self.stats.errors += 1
                    print(f"capture_error={type(exc).__name__}")
                if monotonic() - last_report >= 60:
                    print(json.dumps({"capture": asdict(self.stats), "elapsed_seconds": round(monotonic() - started, 1)}))
                    last_report = monotonic()
                remaining = self.interval_seconds - (monotonic() - cycle_start)
                if remaining > 0:
                    try:
                        await asyncio.wait_for(self.stop.wait(), timeout=remaining)
                    except asyncio.TimeoutError:
                        pass
        print(json.dumps({"capture_complete": asdict(self.stats), "elapsed_seconds": round(monotonic() - started, 1)}))


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture public BTC-USD Perps microstructure without execution.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    parser.add_argument("--duration-seconds", type=float, default=0.0, help="0 runs until interrupted")
    args = parser.parse_args()
    if args.interval_seconds < 1:
        parser.error("--interval-seconds must be at least 1")
    capture = Capture(args.output_dir, args.interval_seconds)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: capture.stop.set())
        except (ValueError, AttributeError):
            pass
    asyncio.run(capture.run(args.duration_seconds))


if __name__ == "__main__":
    main()
