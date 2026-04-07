"""
cli_price_history.py — Fetch BTC 1m price history via polymarket-cli
Saves to research/btc_1m_price_history.parquet for backtesting

Usage:
  python research/cli_price_history.py
  python research/cli_price_history.py --interval 1h --limit 500

Requires:
  polymarket-cli installed in PATH (https://github.com/Polymarket/polymarket-cli)
  pandas, pyarrow: pip install pandas pyarrow

Output:
  research/btc_1m_price_history.parquet
  Columns: token_id, market_title, t (unix timestamp), p (price 0-1), interval
"""

import argparse
import asyncio
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

# ── Configure stdout for Windows ──────────────────────────────────────────────
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ── Paths ─────────────────────────────────────────────────────────────────────
RESEARCH_DIR = Path(__file__).parent
OUT_PARQUET  = RESEARCH_DIR / "btc_1m_price_history.parquet"

# ── BTC market keywords (matches auto_btc.py logic) ───────────────────────────
BTC_KEYWORDS = ["btc", "bitcoin"]

# ── Gamma API (no auth needed) ────────────────────────────────────────────────
GAMMA_MARKETS_URL = "https://gamma-api.polymarket.com/markets"
GAMMA_LIMIT       = 100


async def fetch_open_btc_markets() -> list[dict]:
    """Fetch open BTC Up/Down markets from Gamma API."""
    import aiohttp

    log.info("Fetching open BTC markets from Gamma API...")
    markets = []
    offset  = 0

    async with aiohttp.ClientSession() as session:
        while True:
            params = {
                "closed":    "false",
                "active":    "true",
                "limit":     str(GAMMA_LIMIT),
                "offset":    str(offset),
            }
            try:
                async with session.get(
                    GAMMA_MARKETS_URL,
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status != 200:
                        log.warning(f"Gamma API HTTP {resp.status}")
                        break
                    page = await resp.json()
            except Exception as e:
                log.error(f"Gamma API error: {e}")
                break

            if not page:
                break

            for m in page:
                title  = (m.get("question") or m.get("title") or "").lower()
                tokens = m.get("tokens") or m.get("clobTokenIds") or []
                if not any(kw in title for kw in BTC_KEYWORDS):
                    continue
                if not tokens:
                    continue
                markets.append({
                    "title":    m.get("question") or m.get("title") or "",
                    "token_id": tokens[0] if isinstance(tokens[0], str) else tokens[0].get("token_id", ""),
                })

            if len(page) < GAMMA_LIMIT:
                break
            offset += GAMMA_LIMIT

    log.info(f"Found {len(markets)} open BTC markets")
    return markets


async def fetch_price_history_via_cli(
    token_id: str,
    interval: str,
    fidelity: int,
) -> list[dict]:
    """
    Fetch price history using polymarket-cli.
    Returns list of {"t": int, "p": float} or empty list on failure.
    """
    # Import here to avoid circular deps if run standalone
    sys.path.insert(0, str(RESEARCH_DIR.parent))
    from engine.modules.poly_cli import poly_cli  # noqa: PLC0415

    if not poly_cli.is_available():
        log.error(
            "polymarket-cli is not installed or not in PATH.\n"
            "Install from: https://github.com/Polymarket/polymarket-cli/releases\n"
            "Or build with: cargo install --git https://github.com/Polymarket/polymarket-cli"
        )
        return []

    result = await poly_cli.price_history(token_id, interval=interval, fidelity=fidelity)
    if result is None:
        log.warning(f"  No history returned for {token_id[:20]}...")
        return []
    return result


def save_parquet(rows: list[dict], out_path: Path) -> None:
    """Save rows to parquet. Appends to existing file if present."""
    try:
        import pandas as pd
    except ImportError:
        log.error("pandas not installed — pip install pandas pyarrow")
        return

    df_new = pd.DataFrame(rows)
    if df_new.empty:
        log.warning("No rows to save.")
        return

    df_new["t"] = pd.to_numeric(df_new["t"], errors="coerce")
    df_new["p"] = pd.to_numeric(df_new["p"], errors="coerce")
    df_new.dropna(subset=["t", "p"], inplace=True)

    if out_path.exists():
        df_existing = pd.read_parquet(out_path)
        # Deduplicate on (token_id, t)
        df_combined = pd.concat([df_existing, df_new], ignore_index=True)
        df_combined.drop_duplicates(subset=["token_id", "t"], inplace=True)
        df_combined.sort_values(["token_id", "t"], inplace=True)
        df_combined.to_parquet(out_path, index=False)
        log.info(
            f"Updated {out_path.name}: "
            f"{len(df_existing)} existing + {len(df_new)} new = {len(df_combined)} rows"
        )
    else:
        df_new.sort_values(["token_id", "t"], inplace=True)
        df_new.to_parquet(out_path, index=False)
        log.info(f"Created {out_path.name}: {len(df_new)} rows")


async def main(interval: str, fidelity: int, token_ids: list[str]) -> None:
    # If specific token_ids provided, skip market discovery
    if token_ids:
        markets = [{"title": tid[:20], "token_id": tid} for tid in token_ids]
    else:
        markets = await fetch_open_btc_markets()

    if not markets:
        log.error("No BTC markets found — nothing to fetch.")
        return

    all_rows: list[dict] = []
    for i, m in enumerate(markets, 1):
        tid   = m["token_id"]
        title = m["title"]
        log.info(f"[{i}/{len(markets)}] {title[:60]} | token={tid[:20]}...")

        history = await fetch_price_history_via_cli(tid, interval=interval, fidelity=fidelity)
        if not history:
            continue

        for point in history:
            all_rows.append({
                "token_id":    tid,
                "market_title": title,
                "t":           point.get("t"),
                "p":           point.get("p"),
                "interval":    interval,
            })
        log.info(f"  -> {len(history)} data points")

        # Small pause to avoid hammering the CLI
        await asyncio.sleep(0.5)

    if all_rows:
        save_parquet(all_rows, OUT_PARQUET)
        log.info(f"Done. Total rows collected: {len(all_rows)}")
        log.info(f"Output: {OUT_PARQUET.resolve()}")
    else:
        log.warning("No data collected.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Fetch BTC 1m price history via polymarket-cli"
    )
    parser.add_argument(
        "--interval",
        default="1m",
        choices=["1m", "1h", "6h", "1d", "1w", "max"],
        help="Price history interval (default: 1m)",
    )
    parser.add_argument(
        "--fidelity",
        type=int,
        default=100,
        help="Number of data points per token (default: 100)",
    )
    parser.add_argument(
        "--token-id",
        dest="token_ids",
        nargs="+",
        default=[],
        help="Optional: specific token IDs to fetch (skips market discovery)",
    )
    args = parser.parse_args()

    asyncio.run(main(interval=args.interval, fidelity=args.fidelity, token_ids=args.token_ids))
