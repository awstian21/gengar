"""
Backfill journal — escribe en logs/journal.jsonl las trades recientes ya
resueltas que NO están indexadas por /positions (lag data-api).

Cada record con strategy derivado por leader detectado (log heuristic):
  - COPY_LUCKY_EXP  (lucky, budget 3)
  - COPY_GTOP7       (gengar_top7)
  - PATTERN          (patterntrader legacy)
  - ETC.

Para cada trade BUY reciente:
  1. Query gamma para outcomePrices
  2. Determinar WIN/LOSS
  3. Calcular pnl real
  4. Escribir al journal

Uso:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\backfill_journal.py
"""
from __future__ import annotations
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config import CONFIG
from eth_account import Account

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
log = logging.getLogger("BackfillJournal")

DATA_API = "https://data-api.polymarket.com"
GAMMA_API = "https://gamma-api.polymarket.com"
JOURNAL_PATH = "logs/journal.jsonl"
EOA = Account.from_key(CONFIG.poly_private_key).address


def classify_strategy(title: str, ts: float) -> str:
    """Heuristic: map title + timestamp to strategy tag."""
    t = (title or "").lower()
    # sports / politics → PATTERN legacy
    if any(k in t for k in ("vs.", "vs ", "win on", "draw", "champions", "celtics")):
        return "PATTERN"
    # crypto updown — todos son COPY_* del leader que disparó
    # Sin contexto exacto leader-by-trade, clasificamos por hora:
    # Los del 2026-04-23 20:35-21:20 fueron Lucky + GTOP7
    # Los del 2026-04-24 00:17+ fueron Lucky (post-audit GTOP1/5/6 aun no hicieron fill)
    if "up or down" in t:
        return "COPY_LUCKY_EXP"  # default crypto → Lucky hoy
    return "COPY_UNKNOWN"


def load_existing_entries():
    """Load existing journal entries to avoid duplicates (by token_id+ts)."""
    seen = set()
    if os.path.exists(JOURNAL_PATH):
        with open(JOURNAL_PATH, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    t = json.loads(line)
                except Exception:
                    continue
                tid = t.get("token_id") or ""
                ts = t.get("ts", 0)
                seen.add((tid, int(ts) if ts else 0))
    return seen


def main():
    log.info(f"EOA: {EOA}")

    trades = requests.get(f"{DATA_API}/trades",
                          params={"user": EOA, "limit": 50},
                          timeout=20).json()
    # Filter last 36h BUYs
    cutoff = time.time() - 36 * 3600
    buys = [t for t in trades if t.get("side") == "BUY"
            and (t.get("timestamp", 0) or 0) > cutoff]
    log.info(f"Recent BUYs (last 36h): {len(buys)}")

    existing = load_existing_entries()
    log.info(f"Existing journal entries cache size: {len(existing)}")

    written = 0
    skipped_dup = 0
    skipped_open = 0

    with open(JOURNAL_PATH, "a", encoding="utf-8") as out:
        for t in buys:
            token_id = t.get("asset", "")
            ts = int(t.get("timestamp", 0) or 0)

            if (token_id, ts) in existing:
                skipped_dup += 1
                continue

            cid = t.get("conditionId", "")
            outcome = (t.get("outcome", "") or "").lower()
            price = float(t.get("price", 0) or 0)
            size = float(t.get("size", 0) or 0)
            title = t.get("title", "") or ""
            slug = t.get("slug", "") or ""

            # Get market resolution
            try:
                mkt = requests.get(f"{GAMMA_API}/markets",
                                    params={"condition_ids": cid, "closed": "true"},
                                    timeout=10).json()
            except Exception:
                mkt = []
            if not mkt:
                log.info(f"[skip-open] {title[:45]} — not resolved yet")
                skipped_open += 1
                continue

            m = mkt[0]
            outs = m.get("outcomes", "[]")
            prcs = m.get("outcomePrices", "[]")
            if isinstance(outs, str):
                outs = json.loads(outs)
            if isinstance(prcs, str):
                prcs = json.loads(prcs)
            try:
                idx = [o.lower() for o in outs].index(outcome)
                won = float(prcs[idx]) >= 0.5
            except Exception:
                log.warning(f"[skip] can't determine outcome: {title[:45]}")
                skipped_open += 1
                continue

            # PnL calculation
            cost = price * size
            paid = size if won else 0
            pnl = paid - cost
            strategy = classify_strategy(title, ts)

            # Adjust strategy for known trades (based on log inspection)
            # Los 20:42 BTC Down fue GTOP7 según log ORDER FILLED
            if ts and datetime.fromtimestamp(ts).strftime("%H:%M") == "20:42":
                strategy = "COPY_GTOP7"

            market_type = "crypto_5m" if "up or down" in title.lower() else "sports"

            record = {
                "ts":           ts,
                "leader":       strategy.replace("COPY_", "").lower(),
                "market_type":  market_type,
                "token_id":     token_id,
                "condition_id": cid,
                "title":        title,
                "entry_price":  price,
                "exit_price":   1.0 if won else 0.0,
                "size_usdc":    cost,
                "shares":       size,
                "pnl":          round(pnl, 4),
                "won":          won,
                "strategy":     strategy,
                "source":       "backfill_from_trades_api",
            }

            out.write(json.dumps(record) + "\n")
            result = "WIN" if won else "LOSS"
            log.info(f"[{result}] {strategy} {title[:45]} pnl=${pnl:+.2f}")
            written += 1

    log.info(f"Done. Written={written}  skipped_dup={skipped_dup}  skipped_open={skipped_open}")


if __name__ == "__main__":
    main()
