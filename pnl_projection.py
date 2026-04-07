#!/usr/bin/env python3
"""
P&L Projection Script — PolyBot
Reads journal.jsonl, deduplicates by token_id, computes real observed metrics,
then projects EV daily/weekly/monthly/annual and sends to Telegram.
Falls back to portfolio_backtest_results.json if < 10 unique trades.
"""
import json
import math
import time
import urllib.request
import urllib.parse
from pathlib import Path
from collections import defaultdict

import os
from dotenv import load_dotenv
load_dotenv()
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT  = int(os.environ.get("TELEGRAM_CHAT_ID", "0"))

BASE     = Path(__file__).parent
JOURNAL  = BASE / "logs" / "journal.jsonl"
BACKTEST = BASE / "logs" / "portfolio_backtest_results.json"


# ── Helpers ──────────────────────────────────────────────────────────────────

def tg_send(msg: str) -> None:
    url  = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": TG_CHAT,
        "text":    msg,
        "parse_mode": "HTML",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        resp = json.loads(r.read())
    if not resp.get("ok"):
        raise RuntimeError(f"Telegram error: {resp}")


def load_journal_unique() -> list[dict]:
    """Load journal and deduplicate: keep the latest entry per token_id."""
    if not JOURNAL.exists():
        return []
    best: dict[str, dict] = {}
    with JOURNAL.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            tid = entry.get("token_id", "")
            if not tid:
                continue
            # Keep highest-ts entry per token_id (most recent close)
            if tid not in best or entry["ts"] > best[tid]["ts"]:
                best[tid] = entry
    return list(best.values())


def load_backtest() -> dict:
    if not BACKTEST.exists():
        return {}
    with BACKTEST.open() as f:
        return json.load(f)


# ── Core computation ──────────────────────────────────────────────────────────

def compute_from_journal(trades: list[dict]) -> dict:
    wins   = [t for t in trades if t.get("won")]
    losses = [t for t in trades if not t.get("won")]

    n_total = len(trades)
    n_wins  = len(wins)
    n_loss  = len(losses)

    win_rate       = n_wins / n_total if n_total else 0.0
    avg_pnl_win    = sum(t["pnl"] for t in wins)  / max(n_wins, 1)
    avg_pnl_loss   = sum(t["pnl"] for t in losses) / max(n_loss, 1)
    avg_pnl_trade  = sum(t["pnl"] for t in trades) / max(n_total, 1)
    total_staked   = sum(t.get("size_usdc", 0) for t in trades)
    avg_stake      = total_staked / max(n_total, 1)

    # Time span
    ts_list = [t["ts"] for t in trades if "ts" in t]
    if len(ts_list) >= 2:
        span_days = (max(ts_list) - min(ts_list)) / 86400
        # floor to at least 1 day so we don't divide by zero
        span_days = max(span_days, 1.0)
    else:
        span_days = 1.0

    trades_per_day = n_total / span_days
    ev_per_day     = trades_per_day * avg_pnl_trade

    # Profit factor
    gross_win  = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    profit_factor = gross_win / max(gross_loss, 0.0001)

    # ROI per trade (pnl / staked)
    roi_trades = [(t["pnl"] / t["size_usdc"]) for t in trades if t.get("size_usdc", 0) > 0]
    avg_roi    = sum(roi_trades) / len(roi_trades) if roi_trades else 0.0

    return {
        "source":         "journal",
        "n_total":        n_total,
        "n_wins":         n_wins,
        "n_losses":       n_loss,
        "win_rate":       win_rate,
        "avg_pnl_win":    avg_pnl_win,
        "avg_pnl_loss":   avg_pnl_loss,
        "avg_pnl_trade":  avg_pnl_trade,
        "avg_stake":      avg_stake,
        "avg_roi_trade":  avg_roi,
        "profit_factor":  profit_factor,
        "trades_per_day": trades_per_day,
        "span_days":      span_days,
        "ev_per_day":     ev_per_day,
    }


def compute_from_backtest(bt: dict) -> dict:
    m = bt.get("winner_metrics", {})
    ev_day = m.get("ev_day", 0.0)
    # Approximate from backtest solo copy_trading entry
    solo_ct = bt.get("solo_analysis", {}).get("copy_trading", {})
    ev_trade = solo_ct.get("ev_trade", 0.0)
    # Assume ~2.5 trades/day for copy_trading from 90-day window context
    trades_per_day = ev_day / max(ev_trade, 0.0001) if ev_trade else 2.5

    return {
        "source":         "backtest",
        "n_total":        0,
        "win_rate":       None,
        "avg_pnl_trade":  ev_trade,
        "trades_per_day": trades_per_day,
        "ev_per_day":     ev_day,
        "max_dd_pct":     m.get("max_dd", 35.0),
        "calmar":         m.get("calmar", 0.0),
        "sortino":        m.get("sortino", 0.0),
        "p5_90d":         m.get("p5", 0.0),
        "median_90d":     m.get("median", 0.0),
    }


def build_projection(metrics: dict) -> dict:
    ev_day     = metrics["ev_per_day"]
    ev_week    = ev_day * 7
    ev_month   = ev_day * 30
    ev_annual  = ev_day * 365

    # Bear case: -30% drawdown from observed/backtest
    bear_factor = 0.70
    bear_day    = ev_day   * bear_factor
    bear_week   = ev_week  * bear_factor
    bear_month  = ev_month * bear_factor
    bear_annual = ev_annual * bear_factor

    # Bull case: +20% regime
    bull_factor = 1.20
    bull_annual = ev_annual * bull_factor

    return {
        "ev_day":     ev_day,
        "ev_week":    ev_week,
        "ev_month":   ev_month,
        "ev_annual":  ev_annual,
        "bear_day":   bear_day,
        "bear_week":  bear_week,
        "bear_month": bear_month,
        "bear_annual":bear_annual,
        "bull_annual":bull_annual,
    }


# ── Telegram message builder ─────────────────────────────────────────────────

def build_message(metrics: dict, proj: dict) -> str:
    source_label = {
        "journal":  "Live Journal (deduplicated)",
        "backtest": "Portfolio Backtest (sim)",
    }.get(metrics["source"], metrics["source"])

    lines = [
        "<b>PolyBot P&amp;L Projection</b>",
        f"Source: {source_label}",
        f"Generated: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}",
        "",
        "<b>Observed Metrics</b>",
    ]

    if metrics["source"] == "journal":
        wr = metrics["win_rate"] * 100
        lines += [
            f"  Trades (unique): {metrics['n_total']}  ({metrics['n_wins']}W / {metrics['n_losses']}L)",
            f"  Win Rate:        {wr:.1f}%",
            f"  Avg PnL/trade:   ${metrics['avg_pnl_trade']:.3f}",
            f"  Avg Stake:       ${metrics['avg_stake']:.2f}",
            f"  Avg ROI/trade:   {metrics['avg_roi_trade']*100:.1f}%",
            f"  Profit Factor:   {metrics['profit_factor']:.2f}x",
            f"  Trades/day:      {metrics['trades_per_day']:.1f}",
            f"  Span:            {metrics['span_days']:.1f} days",
        ]
    else:
        lines += [
            f"  Backtest EV/day: ${metrics['ev_per_day']:.4f}",
            f"  Max DD:          {metrics.get('max_dd_pct', 0):.1f}%",
            f"  Calmar:          {metrics.get('calmar', 0):.1f}",
            f"  Sortino:         {metrics.get('sortino', 0):.2f}",
            f"  P5 (90d):        ${metrics.get('p5_90d', 0):.2f}",
            f"  Median (90d):    ${metrics.get('median_90d', 0):.2f}",
        ]

    lines += [
        "",
        "<b>EV Projection — Base Case</b>",
        f"  Daily:   ${proj['ev_day']:.2f}",
        f"  Weekly:  ${proj['ev_week']:.2f}",
        f"  Monthly: ${proj['ev_month']:.2f}",
        f"  Annual:  ${proj['ev_annual']:.2f}",
        "",
        "<b>EV Projection — Bear Case (-30%)</b>",
        f"  Daily:   ${proj['bear_day']:.2f}",
        f"  Weekly:  ${proj['bear_week']:.2f}",
        f"  Monthly: ${proj['bear_month']:.2f}",
        f"  Annual:  ${proj['bear_annual']:.2f}",
        "",
        "<b>EV Projection — Bull Case (+20%)</b>",
        f"  Annual:  ${proj['bull_annual']:.2f}",
        "",
        "<b>Current Regime</b>",
        "  Strategy: COPY_TRADE (sports binary markets)",
        "  Regime:   Live / active leaders tracked",
    ]

    if metrics["source"] == "journal" and metrics.get("trades_per_day", 0) > 0:
        # Append note about data quality
        n = metrics["n_total"]
        if n < 20:
            lines.append(f"\n  NOTE: Only {n} unique closed trades — projections will improve with more data.")

    return "\n".join(lines)


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    print("Loading journal...")
    trades = load_journal_unique()
    print(f"  Unique closed trades: {len(trades)}")

    if len(trades) >= 10:
        metrics = compute_from_journal(trades)
        print(f"  Source: journal  |  win_rate={metrics['win_rate']:.2%}  ev/day=${metrics['ev_per_day']:.4f}")
    else:
        print(f"  < 10 unique trades, falling back to backtest")
        bt = load_backtest()
        if not bt:
            print("ERROR: No backtest results found either. Aborting.")
            return
        metrics = compute_from_backtest(bt)
        print(f"  Source: backtest  |  ev/day=${metrics['ev_per_day']:.4f}")

    proj = build_projection(metrics)
    msg  = build_message(metrics, proj)

    print("\n--- Message preview ---")
    # Strip HTML tags for console readability
    import re
    print(re.sub(r"<[^>]+>", "", msg))
    print("-----------------------\n")

    print("Sending to Telegram...")
    tg_send(msg)
    print("Sent.")


if __name__ == "__main__":
    main()
