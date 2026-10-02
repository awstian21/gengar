"""
Test 1 — Block→Timestamp backfill.

Maps every unique block_number in research/btc_updown_raw_trades.parquet
to its Polygon block timestamp via Alchemy RPC, then re-runs the LSE
entry-price analysis with real seconds-to-resolution.

Output:
  research/block_timestamps.parquet   (block_number, timestamp)
  research/lse_clob_analysis.md       (report)

Rate-limited batch RPC (25 req/batch, ~5 req/s) to stay under Alchemy free tier.
"""

from __future__ import annotations

import os
import sys
import json
import time
import logging
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

import pandas as pd
import numpy as np
import requests
import ast

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("BLOCK_BF")

ALCHEMY_URL = os.environ.get("ALCHEMY_URL")
# Fallback to CONFIG if env var not set — try to load from core.config
if not ALCHEMY_URL:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from core.config import CONFIG
        ALCHEMY_URL = CONFIG.polygon_rpc_url
    except Exception as e:
        log.warning(f"No ALCHEMY_URL env var and CONFIG import failed: {e}")
        ALCHEMY_URL = "https://polygon-rpc.com"   # public fallback, rate-limited

log.info(f"RPC: {ALCHEMY_URL.split('?')[0] if '?' in ALCHEMY_URL else ALCHEMY_URL[:60]}...")

RESEARCH = Path(__file__).resolve().parents[1] / "research"
TRADES_PARQUET   = RESEARCH / "btc_updown_raw_trades.parquet"
OUT_BLOCK_TS     = RESEARCH / "block_timestamps.parquet"
OUT_REPORT       = RESEARCH / "lse_clob_analysis.md"

BATCH_SIZE = 25
SLEEP_BETWEEN_BATCHES = 0.2


def load_existing_timestamps() -> dict[int, int]:
    if OUT_BLOCK_TS.exists():
        df = pd.read_parquet(OUT_BLOCK_TS)
        return dict(zip(df["block_number"].astype(int), df["timestamp"].astype(int)))
    return {}


def save_timestamps(mapping: dict[int, int]):
    df = pd.DataFrame([{"block_number": k, "timestamp": v} for k, v in mapping.items()])
    df.to_parquet(OUT_BLOCK_TS, index=False)


def batch_fetch_block_timestamps(blocks: list[int], existing: dict[int, int]) -> dict[int, int]:
    todo = [b for b in blocks if b not in existing]
    total = len(todo)
    log.info(f"Blocks to fetch: {total:,} (cached: {len(existing):,})")
    if not total:
        return existing

    result = dict(existing)
    sess = requests.Session()

    for i in range(0, total, BATCH_SIZE):
        chunk = todo[i:i + BATCH_SIZE]
        payload = [
            {
                "jsonrpc": "2.0",
                "method": "eth_getBlockByNumber",
                "params": [hex(b), False],
                "id": b,
            }
            for b in chunk
        ]
        try:
            r = sess.post(ALCHEMY_URL, json=payload, timeout=20)
            if r.status_code != 200:
                log.warning(f"HTTP {r.status_code}: {r.text[:200]}")
                time.sleep(2.0)
                continue
            data = r.json()
            if not isinstance(data, list):
                log.warning(f"unexpected response: {str(data)[:200]}")
                continue
            for entry in data:
                bid = entry.get("id")
                res = entry.get("result")
                if res and "timestamp" in res:
                    try:
                        result[int(bid)] = int(res["timestamp"], 16)
                    except Exception:
                        pass
        except Exception as e:
            log.warning(f"batch err @ offset {i}: {e}")
            time.sleep(2.0)
            continue

        if (i // BATCH_SIZE) % 20 == 0 and i > 0:
            pct = (i + BATCH_SIZE) / total * 100
            log.info(f"progress: {i+BATCH_SIZE}/{total} ({pct:.1f}%) mapped={len(result):,}")
            save_timestamps(result)          # checkpoint

        time.sleep(SLEEP_BETWEEN_BATCHES)

    save_timestamps(result)
    log.info(f"Final mapping size: {len(result):,}")
    return result


def run_analysis(ts_map: dict[int, int]):
    log.info("Loading trades + markets...")
    trades = pd.read_parquet(TRADES_PARQUET)
    mkts   = pd.read_parquet(RESEARCH / "resolved_markets.parquet")

    trades["block_ts"] = trades["block_number"].map(ts_map)
    trades = trades[trades["block_ts"].notna()].copy()
    trades["block_ts"] = trades["block_ts"].astype("int64")

    trades["m_int"] = pd.to_numeric(trades["maker_asset_id"], errors="coerce").fillna(-1)
    trades["t_int"] = pd.to_numeric(trades["taker_asset_id"], errors="coerce").fillna(-1)
    is_buy  = (trades.m_int == 0) & (trades.t_int > 0)
    is_sell = (trades.t_int == 0) & (trades.m_int > 0)
    trades["price"] = np.nan
    trades.loc[is_buy,  "price"] = trades.loc[is_buy,  "maker_amount"] / trades.loc[is_buy,  "taker_amount"]
    trades.loc[is_sell, "price"] = trades.loc[is_sell, "taker_amount"] / trades.loc[is_sell, "maker_amount"]
    trades["price"] = trades["price"].clip(0.001, 0.999)
    trades["outcome_token"] = np.where(
        is_buy, trades["taker_asset_id"].astype(str),
        np.where(is_sell, trades["maker_asset_id"].astype(str), None),
    )
    trades = trades.dropna(subset=["price", "outcome_token"])

    btc = mkts[mkts["slug"].str.contains("bitcoin-up-or-down|btc-up-or-down", case=False, na=False)].copy()
    btc["tokens"] = btc["clob_token_ids"].apply(lambda x: ast.literal_eval(x) if isinstance(x, str) else x)
    end_dt = pd.to_datetime(btc["end_date"], utc=True, errors="coerce")
    btc["end_ts_int"] = end_dt.astype("int64") // 10**9
    btc = btc[btc["end_ts_int"] > 0]

    tok2end = {}
    for _, r in btc.iterrows():
        for t in r["tokens"]:
            tok2end[str(t)] = r["end_ts_int"]
    trades["end_ts"] = trades["outcome_token"].map(tok2end)
    m = trades.dropna(subset=["end_ts"]).copy()
    m["secs_to_end"] = m["end_ts"].astype("int64") - m["block_ts"]

    in_win = m[(m.secs_to_end >= 0) & (m.secs_to_end <= 3600)]
    log.info(f"Trades with time-to-resolution: {len(in_win):,}")

    # Build the report
    lines = [
        "# LSE CLOB Entry-Price Analysis",
        f"Generated: {pd.Timestamp.utcnow().isoformat()}",
        f"Source: {TRADES_PARQUET.name} ({len(trades):,} priced trades)",
        f"Matched to BTC markets: {len(m):,} trades across {m.outcome_token.map(tok2end).count()} token→end mappings",
        f"In-window (0-3600s to resolution): {len(in_win):,}",
        "",
        "## Winner-side ask price by time-to-resolution",
        "",
        "| Window (s) | N | p25 | p50 | p75 | %<$0.60 | %<$0.75 | %>=$0.90 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for lo, hi in [(0, 5), (5, 10), (10, 30), (30, 60), (60, 120), (120, 300), (300, 600), (600, 1800)]:
        s = in_win[(in_win.secs_to_end >= lo) & (in_win.secs_to_end < hi)]
        ws = s[s.price >= 0.5]
        if len(ws) >= 10:
            lines.append(
                f"| T-[{lo}-{hi}] | {len(ws):,} | {ws.price.quantile(.25):.3f} | "
                f"{ws.price.quantile(.5):.3f} | {ws.price.quantile(.75):.3f} | "
                f"{(ws.price < .60).mean()*100:.1f}% | {(ws.price < .75).mean()*100:.1f}% | "
                f"{(ws.price >= .9).mean()*100:.1f}% |"
            )

    # Zero-activity in last N seconds
    lines.append("")
    lines.append("## Markets with zero trades in last N seconds (LSE sweet spot)")
    lines.append("")
    total_mkts = m.outcome_token.map({k: 1 for k in tok2end}).count()
    # Count unique (token, end_ts) combos
    unique_mkts = m[["outcome_token", "end_ts"]].drop_duplicates()
    total = len(unique_mkts)
    lines.append(f"Total markets with any trades: {total}")
    for last_n in [10, 30, 60, 120]:
        sub = in_win[in_win.secs_to_end <= last_n]
        mkts_late = sub[["outcome_token", "end_ts"]].drop_duplicates()
        pct_with = len(mkts_late) / total * 100 if total else 0
        lines.append(f"- Markets with activity in last {last_n}s: {len(mkts_late)} ({pct_with:.1f}%) — "
                     f"without: {total - len(mkts_late)} ({100-pct_with:.1f}%)")

    # Critical LSE verdict
    lines.append("")
    lines.append("## LSE Verdict")
    last30 = in_win[in_win.secs_to_end <= 30]
    ws30   = last30[last30.price >= 0.5]
    if len(ws30) > 20:
        p_under_75 = (ws30.price < .75).mean() * 100
        p_under_60 = (ws30.price < .60).mean() * 100
        p_over_90  = (ws30.price >= .9).mean() * 100
        lines.append(f"- In last 30s, winner-side trades: N={len(ws30):,}")
        lines.append(f"- Entering at < \\$0.75: {p_under_75:.1f}% of opportunities")
        lines.append(f"- Entering at < \\$0.60: {p_under_60:.1f}% of opportunities")
        lines.append(f"- Already priced >=\\$0.90: {p_over_90:.1f}% (LSE dead zone)")
        if p_under_75 >= 25:
            lines.append("- **VIABLE**: LSE Motor A has sufficient entry opportunities.")
        elif p_under_75 >= 10:
            lines.append("- **MARGINAL**: needs zero-volume filter to be profitable.")
        else:
            lines.append("- **DEAD**: MMs already priced at resolution; no edge available.")

    OUT_REPORT.write_text("\n".join(lines), encoding="utf-8")
    log.info(f"Report written to {OUT_REPORT}")
    print("\n".join(lines[:40]))


def main():
    if not TRADES_PARQUET.exists():
        log.error(f"Missing {TRADES_PARQUET}")
        return
    trades = pd.read_parquet(TRADES_PARQUET, columns=["block_number"])
    blocks = sorted(set(trades["block_number"].astype(int).tolist()))
    log.info(f"Unique blocks to map: {len(blocks):,}")

    existing = load_existing_timestamps()
    ts_map = batch_fetch_block_timestamps(blocks, existing)
    run_analysis(ts_map)


if __name__ == "__main__":
    main()
