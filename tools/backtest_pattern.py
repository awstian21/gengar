"""
backtest_pattern.py — Backtest histórico del PatternTrader

Escanea mercados CERRADOS de los últimos 30 días via Gamma API,
replica la lógica de clasificación y filtros de PatternTrader,
y calcula win rate + EV por categoría.

Uso:
    python polybot/tools/backtest_pattern.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import os
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from typing import Optional

import aiohttp

# ---------------------------------------------------------------------------
# Stdout UTF-8 (Windows fix)
# ---------------------------------------------------------------------------
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_GAMMA_API = "https://gamma-api.polymarket.com"

MIN_PRICE  = 0.40
MAX_PRICE  = 0.86
SIZE_USDC  = 3.00   # fixed size for EV calculation

MARKET_SCORES: dict[str, float] = {
    "team_win_negrisk": 0.95,
    "team_win_regular": 0.85,
    "btts":             0.75,
    "politics":         0.65,
    "over_under":       0.40,
    "crypto_5m":        0.00,
    "other":            0.00,
}

# ---------------------------------------------------------------------------
# Keyword classifiers — exact copy from pattern_trader.py
# ---------------------------------------------------------------------------
_CRYPTO_KW = (
    "bitcoin", "btc", "ethereum", "solana", "xrp",
    "up or down", "5-min",
)
_ECON_KW = (
    "gdp", "inflation", "interest rate", "fed rate", "cpi", "ppi",
    "unemployment", "nonfarm", "payroll", "housing", "retail sales",
    "q1", "q2", "q3", "q4", "quarterly", "annual", "y/y", "m/m",
    "basis points", "bps",
)
_OU_KW = (
    "over", "under", "o/u", "ou ", "total goals",
    "2.5", "1.5", "3.5", "0.5", "4.5", "5.5", "6.5", "7.5", "8.5",
)
_BTTS_KW = (
    "both teams to score", "btts",
)
_POLITICS_KW = (
    "president", "election", " congress", "senate seat", "senate race",
    "senate election", " vote ", "democrat", "republican", "trump", "biden",
    "harris", "prime minister", "parliament", "forces enter", "invade",
    "sanctions", "nuclear deal", "ceasefire", "peace deal", " nato ", " iran ",
    "russia ukraine", "us forces", "tariff",
)
_TEAM_WIN_KW = (
    "will ", "win on", "win their", "vs", "beat", "advance",
)
_NEGRISK_KW = (
    "j league", "j1 league", "j-league", "consadole",
    "sport boys", "alianza", "liga 1", "conmebol",
)


def classify(title: str, neg_risk: bool = False) -> str:
    t = title.lower()
    if any(k in t for k in _CRYPTO_KW):    return "crypto_5m"
    if any(k in t for k in _ECON_KW):      return "other"
    if any(k in t for k in _OU_KW):        return "over_under"
    if any(k in t for k in _BTTS_KW):      return "btts"
    if any(k in t for k in _POLITICS_KW):  return "politics"
    if any(k in t for k in _NEGRISK_KW) or neg_risk:
        return "team_win_negrisk"
    if any(k in t for k in _TEAM_WIN_KW):  return "team_win_regular"
    if " vs " in t or " vs." in t:         return "team_win_regular"
    return "other"


# ---------------------------------------------------------------------------
# Gamma API helpers
# ---------------------------------------------------------------------------
async def fetch_closed_markets(
    session: aiohttp.ClientSession,
    end_min: str,
    end_max: str,
    offset: int = 0,
    use_archived: bool = False,
) -> list[dict]:
    params: dict[str, str] = {
        "active":        "false",
        "closed":        "true",
        "limit":         "500",
        "offset":        str(offset),
        "end_date_min":  end_min,
        "end_date_max":  end_max,
        "order":         "end_date_iso",
        "ascending":     "false",
    }
    if use_archived:
        params["archived"] = "true"

    url = f"{_GAMMA_API}/markets"
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                print(f"  [WARN] HTTP {resp.status} offset={offset} archived={use_archived}")
                return []
            data = await resp.json()
            if isinstance(data, list):
                return data
            # Some responses wrap in {"markets": [...]}
            if isinstance(data, dict):
                return data.get("markets", data.get("results", []))
            return []
    except Exception as exc:
        print(f"  [ERROR] fetch offset={offset}: {exc}")
        return []


async def collect_all_markets(
    session: aiohttp.ClientSession,
    end_min: str,
    end_max: str,
) -> list[dict]:
    """Paginate through all closed markets in the date window."""
    all_markets: list[dict] = []
    seen_ids: set[str] = set()

    for use_archived in (False, True):
        label = "archived=true" if use_archived else "closed=true"
        for offset in range(0, 10001, 500):
            batch = await fetch_closed_markets(
                session, end_min, end_max, offset, use_archived
            )
            if not batch:
                print(f"  [{label}] offset={offset} → 0 results, stopping")
                break

            new = 0
            for m in batch:
                mid = m.get("id") or m.get("conditionId") or ""
                if mid and mid not in seen_ids:
                    seen_ids.add(mid)
                    all_markets.append(m)
                    new += 1

            print(f"  [{label}] offset={offset} → {len(batch)} fetched, {new} new (total: {len(all_markets)})")

            if len(batch) < 500:
                break  # last page

    return all_markets


# ---------------------------------------------------------------------------
# Market evaluation
# ---------------------------------------------------------------------------
def get_entry_price(market: dict) -> Optional[float]:
    """
    Return the YES lastTradePrice as the simulated entry price.

    This is the price at which PatternTrader would have entered the trade
    (the last traded price BEFORE market close, not the resolution value).
    We explicitly do NOT fall back to outcomePrices because that is 0 or 1
    post-resolution and would corrupt the price filter.
    """
    # Top-level lastTradePrice — primary source
    ltp = market.get("lastTradePrice")
    if ltp is not None:
        try:
            v = float(ltp)
            # Accept only reasonable trade prices (not post-resolution 0/1 extremes
            # that haven't been overwritten yet)
            if 0.01 < v < 0.99:
                return v
        except (ValueError, TypeError):
            pass

    # Token-level lastTradePrice for the YES token
    tokens = market.get("tokens") or []
    for tok in tokens:
        outcome = (tok.get("outcome") or "").upper()
        if outcome == "YES":
            for field in ("lastTradePrice", "price"):
                val = tok.get(field)
                if val is not None:
                    try:
                        v = float(val)
                        if 0.01 < v < 0.99:
                            return v
                    except (ValueError, TypeError):
                        pass

    return None


def get_resolution_price(market: dict) -> Optional[float]:
    """
    Return the YES resolution price (0.0 = NO won, 1.0 = YES won).

    Priority order:
    1. outcomePrices[0] if it is 0 or 1 (binary resolved)
    2. lastTradePrice if it is <= 0.05 or >= 0.95 (near-resolution)
    3. winsSharePrice
    4. None → ambiguous
    """
    # outcomePrices is the authoritative post-resolution field
    op = market.get("outcomePrices")
    if op:
        try:
            if isinstance(op, str):
                op = json.loads(op)
            yes_res = float(op[0])
            # Accept only clearly resolved values
            if yes_res <= 0.05 or yes_res >= 0.95:
                return yes_res
        except Exception:
            pass

    # Fall back to lastTradePrice as a proxy (e.g. markets settled at 0/1)
    ltp = market.get("lastTradePrice")
    if ltp is not None:
        try:
            v = float(ltp)
            if v <= 0.05 or v >= 0.95:
                return v
        except (ValueError, TypeError):
            pass

    # Token-level winSharePrice
    tokens = market.get("tokens") or []
    for tok in tokens:
        outcome = (tok.get("outcome") or "").upper()
        if outcome == "YES":
            wsp = tok.get("winSharePrice")
            if wsp is not None:
                try:
                    v = float(wsp)
                    if v <= 0.05 or v >= 0.95:
                        return v
                except (ValueError, TypeError):
                    pass

    # Top-level winsSharePrice
    wsp = market.get("winsSharePrice")
    if wsp is not None:
        try:
            v = float(wsp)
            if v <= 0.05 or v >= 0.95:
                return v
        except (ValueError, TypeError):
            pass

    return None   # truly ambiguous


def resolve_trade(
    side: str,
    market: dict,
) -> Optional[str]:
    """
    Returns 'WIN', 'LOSS', or None (ambiguous / not resolved).

    YES resolution price >= 0.95 → resolved YES
    YES resolution price <= 0.05 → resolved NO

    For side='YES': WIN if YES resolved, LOSS if NO resolved.
    For side='NO' : WIN if NO resolved, LOSS if YES resolved.
    """
    yes_res = get_resolution_price(market)
    if yes_res is None:
        return None

    yes_won = yes_res >= 0.95

    if side == "YES":
        return "WIN" if yes_won else "LOSS"
    else:  # side == "NO"
        return "WIN" if not yes_won else "LOSS"


# ---------------------------------------------------------------------------
# Main backtest logic
# ---------------------------------------------------------------------------
LOOKBACK_DAYS = 60   # extendemos para obtener más muestras

async def run_backtest() -> None:
    now      = datetime.now(timezone.utc)
    end_max  = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    end_min  = (now - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")

    print("=" * 60)
    print(f"BACKTEST PATTERNTRADER — ultimos {LOOKBACK_DAYS} dias")
    print(f"Ventana: {end_min}  →  {end_max}")
    print("=" * 60)
    print()
    print("Descargando mercados cerrados...")

    async with aiohttp.ClientSession() as session:
        markets = await collect_all_markets(session, end_min, end_max)

    print(f"\nTotal mercados obtenidos: {len(markets)}")
    print()

    # ------------------------------------------------------------------
    # Evaluate each market
    # ------------------------------------------------------------------
    # Results structure per category
    results: dict[str, dict] = defaultdict(lambda: {
        "trades": 0, "wins": 0, "losses": 0, "ev_list": [],
        "examples_win": [], "examples_loss": [],
    })

    total_resolved  = 0
    total_trades    = 0
    total_ambiguous = 0
    skipped_filter  = 0

    for mkt in markets:
        title    = mkt.get("question") or mkt.get("title") or mkt.get("slug") or ""
        neg_risk = bool(mkt.get("negRisk") or mkt.get("neg_risk"))

        mtype = classify(title, neg_risk)

        # Skip categories with score 0
        if MARKET_SCORES.get(mtype, 0.0) == 0.0:
            skipped_filter += 1
            continue

        # Determine side
        side = "NO" if mtype == "team_win_negrisk" else "YES"

        # Get YES entry price
        entry_price = get_entry_price(mkt)
        if entry_price is None:
            total_ambiguous += 1
            continue

        # For NO side, the effective price we pay is (1 - yes_price)
        effective_price = entry_price if side == "YES" else (1.0 - entry_price)

        # Apply price filter
        if not (MIN_PRICE <= effective_price <= MAX_PRICE):
            skipped_filter += 1
            continue

        total_resolved += 1

        # Resolve
        outcome = resolve_trade(side, mkt)
        if outcome is None:
            total_ambiguous += 1
            continue

        total_trades += 1

        # EV calculation
        if outcome == "WIN":
            profit = SIZE_USDC * (1.0 / effective_price - 1.0)
            results[mtype]["wins"] += 1
            results[mtype]["examples_win"].append(
                (mtype, title, side, effective_price)
            )
        else:
            profit = -SIZE_USDC
            results[mtype]["losses"] += 1
            results[mtype]["examples_loss"].append(
                (mtype, title, side, effective_price)
            )

        results[mtype]["trades"] += 1
        results[mtype]["ev_list"].append(profit)

    # ------------------------------------------------------------------
    # Print results
    # ------------------------------------------------------------------
    print(f"Mercados resueltos analizados (post-filtro precio): {total_resolved}")
    print(f"Trades simulados (pasaron filtros): {total_trades}")
    print(f"Ambiguos/sin resolucion clara: {total_ambiguous}")
    print(f"Descartados por categoria o precio: {skipped_filter}")
    print()

    category_order = [
        "team_win_regular", "team_win_negrisk",
        "btts", "politics", "over_under",
    ]

    header = f"{'Categoria':<22} {'Trades':>6} {'WIN':>5} {'LOSS':>5} {'WR':>7} {'EV/trade':>10}"
    sep    = "-" * 60
    print("RESULTADOS POR CATEGORIA:")
    print(sep)
    print(header)
    print(sep)

    grand_trades = grand_wins = grand_losses = 0
    grand_ev: list[float] = []
    output_rows = []

    for cat in category_order:
        if cat not in results:
            continue
        r  = results[cat]
        tr = r["trades"]
        w  = r["wins"]
        lo = r["losses"]
        ev_list = r["ev_list"]

        if tr == 0:
            continue

        wr  = 100.0 * w / tr
        avg_ev = sum(ev_list) / len(ev_list) if ev_list else 0.0
        ev_str = f"{'+' if avg_ev >= 0 else ''}${avg_ev:.2f}"

        print(f"{cat:<22} {tr:>6} {w:>5} {lo:>5} {wr:>6.1f}%  {ev_str:>10}")

        grand_trades  += tr
        grand_wins    += w
        grand_losses  += lo
        grand_ev      += ev_list
        output_rows.append({
            "category": cat, "trades": tr, "wins": w, "losses": lo,
            "win_rate_pct": round(wr, 2),
            "avg_ev_per_trade": round(avg_ev, 4),
        })

    print(sep)
    if grand_trades > 0:
        gwr    = 100.0 * grand_wins / grand_trades
        g_ev   = sum(grand_ev) / len(grand_ev) if grand_ev else 0.0
        g_ev_s = f"{'+' if g_ev >= 0 else ''}${g_ev:.2f}"
        print(f"{'TOTAL':<22} {grand_trades:>6} {grand_wins:>5} {grand_losses:>5} {gwr:>6.1f}%  {g_ev_s:>10}")
    print()

    # ------------------------------------------------------------------
    # Top examples
    # ------------------------------------------------------------------
    print("Top 5 mercados ganadores:")
    winners: list[tuple] = []
    for r in results.values():
        winners.extend(r["examples_win"])
    for cat, title, side, price in winners[:5]:
        short = title[:70] if len(title) > 70 else title
        print(f"  [{cat}] {short} {side} @ {price:.2f} -> WIN")

    print()
    print("Top 5 mercados perdedores:")
    losers: list[tuple] = []
    for r in results.values():
        losers.extend(r["examples_loss"])
    for cat, title, side, price in losers[:5]:
        short = title[:70] if len(title) > 70 else title
        print(f"  [{cat}] {short} {side} @ {price:.2f} -> LOSS")

    print()

    # ------------------------------------------------------------------
    # Save JSON
    # ------------------------------------------------------------------
    logs_dir = os.path.join(os.path.dirname(__file__), "..", "logs")
    os.makedirs(logs_dir, exist_ok=True)
    out_path = os.path.join(logs_dir, "backtest_pattern.json")

    json_out = {
        "run_at": now.isoformat(),
        "window_start": end_min,
        "window_end": end_max,
        "total_markets_fetched": len(markets),
        "total_resolved": total_resolved,
        "total_trades": total_trades,
        "total_ambiguous": total_ambiguous,
        "skipped_filter": skipped_filter,
        "grand_win_rate_pct": round(100.0 * grand_wins / grand_trades, 2) if grand_trades else 0,
        "grand_avg_ev": round(sum(grand_ev) / len(grand_ev), 4) if grand_ev else 0,
        "by_category": output_rows,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(json_out, f, indent=2, ensure_ascii=False)

    print(f"Resultados guardados en: {out_path}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    asyncio.run(run_backtest())
