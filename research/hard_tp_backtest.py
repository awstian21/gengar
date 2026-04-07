"""
Hard Take-Profit Backtest for Polybot
Analyzes whether Hard TP at 0.80/0.85/0.90 would improve profitability
based on actual price history from Polymarket APIs.
"""

import json
import time
import sys
import requests
from pathlib import Path

# Fix Windows stdout encoding
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ── Load journal ──────────────────────────────────────────────────────────────
journal_path = Path(r"D:\claude\polybot\logs\journal.jsonl")
trades = []
with open(journal_path) as f:
    for line in f:
        line = line.strip()
        if line:
            trades.append(json.loads(line))

print(f"Loaded {len(trades)} trades from journal")
print()

# ── Helper: fetch price history ───────────────────────────────────────────────
def get_price_history(token_id: str, entry_ts: float) -> list[dict]:
    """
    Try two APIs to get price candles around a trade.
    Returns list of {t, p} or empty list.
    """
    # Window: 2 days around entry
    start_ts = int(entry_ts) - 3600        # 1h before
    end_ts   = int(entry_ts) + 2 * 86400   # 2 days after

    # API 1: clob prices-history
    url1 = (
        f"https://clob.polymarket.com/prices-history"
        f"?market={token_id}&startTs={start_ts}&endTs={end_ts}&fidelity=60"
    )
    try:
        r = requests.get(url1, timeout=10)
        if r.status_code == 200:
            data = r.json()
            history = data.get("history") or []
            if history:
                return history
    except Exception as e:
        print(f"  [CLOB prices-history error] {e}")

    # API 2: data-api activity
    url2 = (
        f"https://data-api.polymarket.com/activity"
        f"?token_id={token_id}&limit=500"
    )
    try:
        r = requests.get(url2, timeout=10)
        if r.status_code == 200:
            activities = r.json() or []
            # Convert activity to pseudo-candles: {t, p}
            candles = []
            for act in activities:
                ts  = act.get("timestamp") or act.get("ts") or 0
                price = act.get("price") or act.get("usdcPrice") or 0
                if ts and price:
                    candles.append({"t": int(ts), "p": float(price)})
            candles.sort(key=lambda x: x["t"])
            if candles:
                return candles
    except Exception as e:
        print(f"  [data-api activity error] {e}")

    return []


def max_price_reached(history: list[dict], entry_ts: float, entry_price: float) -> float:
    """
    Return the maximum price reached AFTER entry.
    """
    after = [c["p"] for c in history if c.get("t", 0) >= entry_ts and c.get("p", 0) > 0]
    if not after:
        return entry_price  # no data, assume flat
    return max(after)


def price_reached_threshold(history: list[dict], entry_ts: float, threshold: float) -> bool:
    """Did price reach `threshold` at any point after entry?"""
    after = [c["p"] for c in history if c.get("t", 0) >= entry_ts]
    return any(p >= threshold for p in after if p > 0)


# ── Analyze each trade ────────────────────────────────────────────────────────
print("=" * 70)
print("FETCHING PRICE HISTORY FOR ALL 24 TRADES")
print("=" * 70)
print()

trade_analysis = []

for i, t in enumerate(trades):
    token_id   = t["token_id"]
    entry_ts   = t["ts"]
    entry_price = t["entry_price"]
    exit_price  = t["exit_price"]
    pnl         = t["pnl"]
    won         = t["won"]
    size_usdc   = t["size_usdc"]
    title       = t.get("title", "")[:50]
    leader      = t.get("leader", "unknown")
    mtype       = t.get("market_type", "sports")

    print(f"[{i+1:02d}] {title}")
    print(f"     ep={entry_price:.2f}  exit={exit_price:.2f}  pnl={pnl:+.2f}  won={won}  leader={leader}")

    history = get_price_history(token_id, entry_ts)
    print(f"     price_history: {len(history)} candles", end="")

    if history:
        max_p = max_price_reached(history, entry_ts, entry_price)
        print(f"  max_after_entry={max_p:.3f}")
    else:
        max_p = exit_price  # fallback: use actual exit
        print(f"  (no data, using exit_price={exit_price:.2f})")

    trade_analysis.append({
        "idx": i + 1,
        "token_id": token_id,
        "title": title,
        "leader": leader,
        "market_type": mtype,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "pnl": pnl,
        "won": won,
        "size_usdc": size_usdc,
        "max_price_after_entry": max_p,
        "n_candles": len(history),
    })
    print()

# ── Save raw analysis ─────────────────────────────────────────────────────────
out_path = Path(r"D:\claude\polybot\research\hard_tp_raw.json")
with open(out_path, "w") as f:
    json.dump(trade_analysis, f, indent=2)
print(f"Raw analysis saved to {out_path}")
print()

# ── Simulation helper ─────────────────────────────────────────────────────────
def simulate_pnl(size_usdc: float, entry_price: float, exit_price_sim: float) -> float:
    """Calc P&L for given entry, size, and exit price."""
    shares = size_usdc / entry_price
    proceeds = shares * exit_price_sim
    return round(proceeds - size_usdc, 2)


def run_hard_tp_sim(trades_data: list[dict], tp_thresh: float) -> dict:
    """
    Simulate Hard TP at `tp_thresh` across all trades.
    Logic:
      - If max_price_after_entry >= tp_thresh: exit at tp_thresh (regardless of actual outcome)
      - Otherwise: same as actual outcome

    Returns dict with per-trade results and aggregate stats.
    """
    actual_pnl_total = 0.0
    sim_pnl_total    = 0.0
    results = []

    for tr in trades_data:
        ep     = tr["entry_price"]
        max_p  = tr["max_price_after_entry"]
        actual = tr["pnl"]
        size   = tr["size_usdc"]
        won    = tr["won"]
        n_c    = tr["n_candles"]

        # Compute simulated PnL
        if max_p >= tp_thresh:
            sim_exit = tp_thresh
            sim_p    = simulate_pnl(size, ep, sim_exit)
            triggered = True
        else:
            sim_exit  = tr["exit_price"]
            sim_p     = actual
            triggered = False

        delta = round(sim_p - actual, 2)

        results.append({
            "title":     tr["title"],
            "ep":        ep,
            "won":       won,
            "max_p":     max_p,
            "actual":    actual,
            "sim":       sim_p,
            "delta":     delta,
            "triggered": triggered,
            "n_candles": n_c,
        })

        actual_pnl_total += actual
        sim_pnl_total    += sim_p

    return {
        "tp_thresh":     tp_thresh,
        "actual_total":  round(actual_pnl_total, 2),
        "sim_total":     round(sim_pnl_total, 2),
        "improvement":   round(sim_pnl_total - actual_pnl_total, 2),
        "per_trade":     results,
    }


# ── Run simulations ───────────────────────────────────────────────────────────
print("=" * 70)
print("HARD TP SIMULATION RESULTS")
print("=" * 70)
print()

thresholds = [0.80, 0.85, 0.90, 0.95]
sim_results = {}

for thresh in thresholds:
    res = run_hard_tp_sim(trade_analysis, thresh)
    sim_results[thresh] = res
    triggered = [r for r in res["per_trade"] if r["triggered"]]

    print(f"Hard TP @ {thresh:.2f}:")
    print(f"  Trades triggered: {len(triggered)}")
    print(f"  Actual total PnL:    ${res['actual_total']:+.2f}")
    print(f"  Simulated total PnL: ${res['sim_total']:+.2f}")
    print(f"  Net improvement:     ${res['improvement']:+.2f}")
    if triggered:
        print(f"  Triggered trades:")
        for r in triggered:
            flag = "LOSER→SAVED" if not r["won"] else "WINNER→CAPPED"
            print(f"    [{flag}] {r['title'][:40]}")
            print(f"      ep={r['ep']:.2f}  max={r['max_p']:.2f}  actual={r['actual']:+.2f}  sim={r['sim']:+.2f}  delta={r['delta']:+.2f}")
    print()

# ── Focus: 0.65-0.80 entry range ─────────────────────────────────────────────
print("=" * 70)
print("FOCUS: 0.65-0.80 ENTRY PRICE RANGE (9 trades)")
print("=" * 70)
print()

range_trades = [t for t in trade_analysis if 0.65 <= t["entry_price"] <= 0.80]
print(f"Trades in 0.65-0.80 range: {len(range_trades)}")
print()

for thresh in [0.80, 0.85, 0.90]:
    res = run_hard_tp_sim(range_trades, thresh)
    triggered = [r for r in res["per_trade"] if r["triggered"]]
    losers_saved = [r for r in triggered if not r["won"]]
    winners_capped = [r for r in triggered if r["won"]]

    print(f"Hard TP @ {thresh:.2f} (0.65-0.80 range only):")
    print(f"  Actual PnL:    ${res['actual_total']:+.2f}")
    print(f"  Simulated PnL: ${res['sim_total']:+.2f}")
    print(f"  Improvement:   ${res['improvement']:+.2f}")
    print(f"  Losers saved: {len(losers_saved)} | Winners capped: {len(winners_capped)}")
    print()

# ── Sarpsborg deep dive ───────────────────────────────────────────────────────
print("=" * 70)
print("SARPSBORG TRADE DEEP DIVE (ep=0.77, pnl=-7.70)")
print("=" * 70)
print()

sarps = next((t for t in trade_analysis if "Sarpsborg" in t["title"] or t["entry_price"] == 0.77 and not t["won"]), None)

if sarps:
    print(f"Title:      {sarps['title']}")
    print(f"Token ID:   {sarps['token_id']}")
    print(f"Entry:      {sarps['entry_price']:.2f}")
    print(f"Exit:       {sarps['exit_price']:.2f}")
    print(f"PnL:        {sarps['pnl']:+.2f}")
    print(f"Max price after entry: {sarps['max_price_after_entry']:.3f}")
    print(f"Price candles fetched: {sarps['n_candles']}")
    print()

    if sarps["max_price_after_entry"] >= 0.85:
        saved_85 = simulate_pnl(sarps["size_usdc"], sarps["entry_price"], 0.85)
        print(f"  CONCLUSION: Price DID reach 0.85+")
        print(f"  Hard TP @ 0.85 would have exited at $0.85")
        print(f"  Simulated PnL @ 0.85: ${saved_85:+.2f}  (vs actual ${sarps['pnl']:+.2f})")
        print(f"  BENEFIT: ${saved_85 - sarps['pnl']:+.2f} improvement")
    else:
        print(f"  CONCLUSION: Price did NOT reach 0.85 (max={sarps['max_price_after_entry']:.3f})")
        print(f"  Hard TP @ 0.85 would NOT have helped this trade")
        print(f"  Price went from {sarps['entry_price']:.2f} directly toward 0 without reaching 0.85")
else:
    print("Sarpsborg trade not found in analysis")

print()

# ── Key insight analysis ──────────────────────────────────────────────────────
print("=" * 70)
print("KEY INSIGHT: HARD TP FUNDAMENTALS")
print("=" * 70)
print()

total_wins  = sum(1 for t in trades if t["won"])
total_loss  = sum(1 for t in trades if not t["won"])
total_pnl   = sum(t["pnl"] for t in trades)

print(f"Total trades: {len(trades)} | Wins: {total_wins} | Losses: {total_loss}")
print(f"Total PnL: ${total_pnl:+.2f}")
print()

# For hard TP to help, a LOSING trade must have BRIEFLY reached the TP level
losers = [t for t in trade_analysis if not t["won"]]
print(f"Analyzing {len(losers)} losing trades for whether price briefly reached TP levels:")
print()

for thresh in [0.80, 0.85, 0.90]:
    losers_that_reached = [t for t in losers if t["max_price_after_entry"] >= thresh]
    losers_no_data = [t for t in losers if t["n_candles"] == 0]
    print(f"  @ {thresh:.2f}: {len(losers_that_reached)}/{len(losers)} losers reached {thresh}")
    for t in losers_that_reached:
        saved = simulate_pnl(t["size_usdc"], t["entry_price"], thresh)
        print(f"    {t['title'][:45]}  max={t['max_price_after_entry']:.3f}  actual={t['pnl']:+.2f}  saved={saved:+.2f}")
    if not losers_that_reached:
        print(f"    (none reached {thresh})")
    print()

print(f"Losers with NO price data: {len(losers_no_data)}")
for t in losers_no_data:
    print(f"  {t['title'][:50]}  ep={t['entry_price']:.2f}")
print()

# ── Winners analysis: what TP would cost ─────────────────────────────────────
print("=" * 70)
print("COST ANALYSIS: WINNERS THAT WOULD BE CAPPED BY HARD TP")
print("=" * 70)
print()

winners = [t for t in trade_analysis if t["won"]]

for thresh in [0.80, 0.85, 0.90]:
    winners_capped = [t for t in winners
                      if t["entry_price"] < thresh  # only makes sense if entered below TP
                      and t["max_price_after_entry"] >= thresh]
    cost_total = 0.0
    for w in winners_capped:
        sim_pnl = simulate_pnl(w["size_usdc"], w["entry_price"], thresh)
        cost = sim_pnl - w["pnl"]  # negative = capping reduces profit
        cost_total += cost
    print(f"  @ {thresh:.2f}: {len(winners_capped)} winners capped | Total cost: ${cost_total:+.2f}")

print()
print("=" * 70)
print("SIMULATION COMPLETE")
print("=" * 70)
