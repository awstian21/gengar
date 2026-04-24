"""
Latency benchmark — mide /book y /markets con los 3 transports:
  1. py_clob_client  (HTTP/1.1 sync, via requests, run_in_executor)
  2. aiohttp         (HTTP/1.1 async, keep-alive)
  3. httpx HTTP/2    (multiplex, 0-RTT TLS 1.3)

Uso:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\latency_benchmark.py
"""
from __future__ import annotations
import asyncio
import os
import sys
import time
import statistics
from typing import List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Real BTC-updown market token_id de Polymarket — ventana actual activa
# Usamos un token conocido y activo del CLOB para evitar cold-start anomalies
TOKEN_ID = "95197048915914444139100959570928798251674306414768378831214836654422028099834"  # will-disguised-qualify-for-ewc-2026 (active)
BOOK_URL   = "https://clob.polymarket.com/book"
GAMMA_URL  = "https://gamma-api.polymarket.com/markets"

N_WARMUP = 3
N_RUNS   = 15


def pct(vals: List[float], p: float) -> float:
    if not vals: return 0.0
    idx = int(len(vals) * p / 100)
    return sorted(vals)[min(idx, len(vals)-1)]


def stats(name: str, vals: List[float]) -> None:
    if not vals:
        print(f"  {name:<30} — no data")
        return
    print(f"  {name:<30}  n={len(vals):>2}  "
          f"p50={pct(vals,50)*1000:>6.1f}ms  "
          f"p90={pct(vals,90)*1000:>6.1f}ms  "
          f"mean={statistics.mean(vals)*1000:>6.1f}ms  "
          f"min={min(vals)*1000:>6.1f}ms  "
          f"max={max(vals)*1000:>6.1f}ms")


async def bench_py_clob():
    from py_clob_client.client import ClobClient
    import dotenv
    dotenv.load_dotenv()
    pk = os.getenv("PK") or os.getenv("POLY_PRIVATE_KEY") or ""
    cli = ClobClient("https://clob.polymarket.com", key=pk, chain_id=137)
    cli.set_api_creds(cli.create_or_derive_api_creds())
    loop = asyncio.get_event_loop()
    times = []
    # warmup
    for _ in range(N_WARMUP):
        await loop.run_in_executor(None, lambda: cli.get_order_book(TOKEN_ID))
    for _ in range(N_RUNS):
        t0 = time.perf_counter()
        try:
            await loop.run_in_executor(None, lambda: cli.get_order_book(TOKEN_ID))
            times.append(time.perf_counter() - t0)
        except Exception as e:
            print(f"  py_clob error: {e}")
    return times


async def bench_aiohttp():
    import aiohttp
    connector = aiohttp.TCPConnector(limit=30, keepalive_timeout=60, ttl_dns_cache=300)
    timeout = aiohttp.ClientTimeout(total=5)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as s:
        # warmup
        for _ in range(N_WARMUP):
            async with s.get(BOOK_URL, params={"token_id": TOKEN_ID}) as r:
                await r.read()
        times = []
        for _ in range(N_RUNS):
            t0 = time.perf_counter()
            async with s.get(BOOK_URL, params={"token_id": TOKEN_ID}) as r:
                await r.read()
            times.append(time.perf_counter() - t0)
        return times


async def bench_httpx_h1():
    import httpx
    async with httpx.AsyncClient(http2=False, timeout=5.0) as c:
        for _ in range(N_WARMUP):
            await c.get(BOOK_URL, params={"token_id": TOKEN_ID})
        times = []
        for _ in range(N_RUNS):
            t0 = time.perf_counter()
            await c.get(BOOK_URL, params={"token_id": TOKEN_ID})
            times.append(time.perf_counter() - t0)
        return times


async def bench_httpx_h2():
    import httpx
    async with httpx.AsyncClient(http2=True, timeout=5.0) as c:
        for _ in range(N_WARMUP):
            await c.get(BOOK_URL, params={"token_id": TOKEN_ID})
        times = []
        for _ in range(N_RUNS):
            t0 = time.perf_counter()
            await c.get(BOOK_URL, params={"token_id": TOKEN_ID})
            times.append(time.perf_counter() - t0)
        return times


async def bench_httpx_h2_gamma():
    import httpx
    async with httpx.AsyncClient(http2=True, timeout=5.0) as c:
        for _ in range(N_WARMUP):
            await c.get(GAMMA_URL, params={"clob_token_ids": TOKEN_ID})
        times = []
        for _ in range(N_RUNS):
            t0 = time.perf_counter()
            await c.get(GAMMA_URL, params={"clob_token_ids": TOKEN_ID})
            times.append(time.perf_counter() - t0)
        return times


async def bench_parallel_h2():
    """Book + gamma paralelos con HTTP/2 multiplex (MISMA sesión httpx)."""
    import httpx
    async with httpx.AsyncClient(http2=True, timeout=5.0) as c:
        for _ in range(N_WARMUP):
            await asyncio.gather(
                c.get(BOOK_URL,  params={"token_id": TOKEN_ID}),
                c.get(GAMMA_URL, params={"clob_token_ids": TOKEN_ID}),
            )
        times = []
        for _ in range(N_RUNS):
            t0 = time.perf_counter()
            await asyncio.gather(
                c.get(BOOK_URL,  params={"token_id": TOKEN_ID}),
                c.get(GAMMA_URL, params={"clob_token_ids": TOKEN_ID}),
            )
            times.append(time.perf_counter() - t0)
        return times


async def bench_parallel_aiohttp():
    """Book + gamma paralelos con aiohttp (HTTP/1.1 multi-session)."""
    import aiohttp
    async with aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(keepalive_timeout=60, ttl_dns_cache=300),
        timeout=aiohttp.ClientTimeout(total=5),
    ) as s:
        for _ in range(N_WARMUP):
            await asyncio.gather(
                s.get(BOOK_URL,  params={"token_id": TOKEN_ID}),
                s.get(GAMMA_URL, params={"clob_token_ids": TOKEN_ID}),
            )
        times = []
        for _ in range(N_RUNS):
            t0 = time.perf_counter()
            r1, r2 = await asyncio.gather(
                s.get(BOOK_URL,  params={"token_id": TOKEN_ID}),
                s.get(GAMMA_URL, params={"clob_token_ids": TOKEN_ID}),
            )
            await r1.read(); await r2.read()
            times.append(time.perf_counter() - t0)
        return times


async def main():
    print("=" * 78)
    print("Latency benchmark — polybot book+markets ({}W + {}R)".format(N_WARMUP, N_RUNS))
    print("=" * 78)
    print()
    print("Single /book:")
    stats("py_clob_client (HTTP/1.1 sync)", await bench_py_clob())
    stats("aiohttp (HTTP/1.1 async)",       await bench_aiohttp())
    stats("httpx HTTP/1.1",                 await bench_httpx_h1())
    stats("httpx HTTP/2",                   await bench_httpx_h2())
    print()
    print("Single /markets (gamma):")
    stats("httpx HTTP/2",                   await bench_httpx_h2_gamma())
    print()
    print("Parallel /book + /markets (lo que hace copy_trade):")
    stats("aiohttp parallel",               await bench_parallel_aiohttp())
    stats("httpx H2 multiplex",             await bench_parallel_h2())
    print()
    print("=" * 78)


if __name__ == "__main__":
    asyncio.run(main())
