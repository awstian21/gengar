"""
test_clob_ws.py — Live benchmark for ClobBookCache WebSocket feed.

Usage:
    python tools/test_clob_ws.py [token_id_1] [token_id_2] ...

Defaults to 3 known active Polymarket token IDs if none provided.
Runs for 60 seconds, then prints stats.
"""

import asyncio
import logging
import sys
import time

# ── Default tokens: active Polymarket binary markets (verified 2026-04-23) ─
# YES token IDs from top-volume markets. Refresh via:
#   curl "https://gamma-api.polymarket.com/markets?active=true&closed=false&limit=5&order=volume&ascending=false"
_DEFAULT_TOKEN_IDS = [
    "73197441127256680134600821323583356037261213281680365433623681075249556019477",
    "95197048915914444139100959570928798251674306414768378831214836654422028099834",
    "90148834919448695717968607028095873608574616221390467034817796919902975832224",
]

RUN_SECONDS = 60
FRESH_THRESHOLD_MS = 1000

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)


async def main() -> None:
    token_ids = sys.argv[1:] or _DEFAULT_TOKEN_IDS
    print(f"\n[TEST] Subscribing to {len(token_ids)} token(s) for {RUN_SECONDS}s\n")

    # Import here so cwd doesn't matter
    sys.path.insert(0, ".")
    from core.clob_book_cache import ClobBookCache

    cache = ClobBookCache()
    cache.subscribe(token_ids)

    # Stats counters
    msg_count: dict[str, int] = {t: 0 for t in token_ids}
    age_samples: list[int] = []

    async def stats_loop() -> None:
        """Poll cache every second and collect stats."""
        deadline = time.time() + RUN_SECONDS
        while time.time() < deadline:
            await asyncio.sleep(1)
            for tid in token_ids:
                book = cache.get_book(tid)
                if book:
                    msg_count[tid] += 1
                    age_samples.append(book["age_ms"])
                    print(
                        f"  {tid[:16]}...  ask=${book['ask']:.4f}  bid=${book['bid']:.4f}"
                        f"  depth=${book['depth_usdc']:.0f}  age={book['age_ms']}ms"
                    )

    # Run cache + stats loop concurrently
    run_task = asyncio.create_task(cache.run())
    try:
        await asyncio.wait_for(stats_loop(), timeout=RUN_SECONDS + 2)
    except asyncio.TimeoutError:
        pass
    finally:
        run_task.cancel()

    # Final stats
    total_msgs = sum(msg_count.values())
    fresh_count = sum(1 for a in age_samples if a < FRESH_THRESHOLD_MS)
    avg_age = sum(age_samples) / len(age_samples) if age_samples else 0

    print(f"\n{'─' * 55}")
    print(f"  Tokens monitored:       {len(token_ids)}")
    print(f"  Total poll hits:        {total_msgs}")
    print(f"  Fresh (<{FRESH_THRESHOLD_MS}ms) samples:    {fresh_count}/{len(age_samples)}")
    print(f"  Avg cache age:          {avg_age:.0f}ms")
    print(f"  Tokens with data:       {sum(1 for t in token_ids if cache.get_book(t) is not None)}/{len(token_ids)}")
    for tid, cnt in msg_count.items():
        fresh = cache.is_fresh(tid, FRESH_THRESHOLD_MS)
        print(f"    {tid[:20]}...  polls={cnt}  fresh={fresh}")
    print(f"{'─' * 55}\n")


if __name__ == "__main__":
    asyncio.run(main())
