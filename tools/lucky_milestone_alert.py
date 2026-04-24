"""
Lucky milestone alert — alerta automática cuando Lucky alcance N=30 trades resueltos.

Computa stats + WR por bucket de precio + decisión recomendada y envía vía Telegram.
Escribe flag file para no re-alertar. Diseñado para correr como cron/scheduled task
cada 5-10 min.

Uso:
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\lucky_milestone_alert.py

Umbrales:
    - N=30: alerta de revisión obligatoria (configurable via THRESHOLD env var)
    - N=10: alerta informativa intermedia (configurable)
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.config import CONFIG

JOURNAL    = "D:/claude/polybot/logs/journal.jsonl"
FLAGS_DIR  = Path("D:/claude/polybot/logs/alerts")
FLAGS_DIR.mkdir(exist_ok=True, parents=True)

MILESTONES = [
    # (N, flag_name, severity)
    (10, "lucky_n10",  "info"),
    (20, "lucky_n20",  "info"),
    (30, "lucky_n30",  "critical"),  # revisión obligatoria
    (50, "lucky_n50",  "critical"),
    (100, "lucky_n100", "info"),
]


def load_lucky_trades() -> list[dict]:
    """Read journal.jsonl and filter LUCKY_EXP resolved trades."""
    if not os.path.exists(JOURNAL):
        return []
    out = []
    with open(JOURNAL, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                t = json.loads(line)
            except Exception:
                continue
            strat = (t.get("strategy") or "").upper()
            if "LUCKY" not in strat:
                continue
            # Only resolved (has won field explicit)
            if t.get("won") is None:
                continue
            out.append(t)
    return out


def compute_stats(trades: list[dict]) -> dict:
    n = len(trades)
    if n == 0:
        return {"n": 0}
    wins = sum(1 for t in trades if t.get("won"))
    pnl  = sum(t.get("pnl", 0) or 0 for t in trades)
    cost = sum(t.get("size_usdc", 0) or 0 for t in trades)
    roi  = (pnl / cost * 100) if cost else 0.0

    # Bucket by entry price
    buckets = {
        "0.15-0.30": [], "0.30-0.45": [], "0.45-0.55": [],
        "0.55-0.70": [], "0.70-0.85": [],
    }
    for t in trades:
        p = t.get("entry_price", 0) or 0
        for k in buckets:
            lo, hi = [float(x) for x in k.split("-")]
            if lo <= p < hi:
                buckets[k].append(t)
                break

    bucket_stats = {}
    for k, b in buckets.items():
        if not b:
            continue
        w = sum(1 for t in b if t.get("won"))
        p_pnl = sum(t.get("pnl", 0) or 0 for t in b)
        bucket_stats[k] = {
            "n": len(b), "wr": w / len(b),
            "pnl": round(p_pnl, 2),
        }

    # Consecutive loss streak
    consec_loss = 0
    max_consec_loss = 0
    for t in trades:
        if t.get("won"):
            consec_loss = 0
        else:
            consec_loss += 1
            max_consec_loss = max(max_consec_loss, consec_loss)

    return {
        "n": n,
        "wins": wins,
        "losses": n - wins,
        "wr": wins / n,
        "pnl": round(pnl, 2),
        "cost": round(cost, 2),
        "roi_pct": round(roi, 1),
        "max_consec_loss": max_consec_loss,
        "buckets": bucket_stats,
    }


def format_alert(stats: dict, threshold: int, severity: str) -> str:
    lines = []
    sev_icon = "[CRITICAL]" if severity == "critical" else "[INFO]"
    lines.append(f"{sev_icon} LUCKY N={stats['n']} milestone alcanzado")
    lines.append(f"")
    lines.append(f"WR: {stats['wins']}W/{stats['losses']}L = {stats['wr']*100:.0f}%")
    lines.append(f"PnL: ${stats['pnl']:+.2f}  Cost: ${stats['cost']:.2f}")
    lines.append(f"ROI: {stats['roi_pct']:+.1f}%")
    lines.append(f"Max consecutive losses: {stats['max_consec_loss']}")
    lines.append(f"")
    lines.append(f"Por bucket precio entrada:")
    for k, b in sorted(stats["buckets"].items()):
        lines.append(f"  {k}: n={b['n']}  WR={b['wr']*100:.0f}%  PnL=${b['pnl']:+.2f}")
    lines.append(f"")

    # Recommendation
    if severity == "critical":
        wr = stats["wr"]
        roi = stats["roi_pct"]
        if wr >= 0.55 and roi >= 10:
            rec = "ESCALAR: budget $3 -> $6-8, mantener KS proporcional"
        elif wr >= 0.48 and roi >= 0:
            rec = "MANTENER: edge marginal, seguir acumulando datos"
        elif wr < 0.45 or roi < -10:
            rec = "DESACTIVAR: budget a $0.01 (paper). Edge no se materializa"
        else:
            rec = "REVISAR MANUAL: WR/ROI mixtos, analisis por bucket"
        lines.append(f"RECOMENDACION: {rec}")
    return "\n".join(lines)


def send_telegram(msg: str) -> bool:
    token = CONFIG.telegram_token
    chat  = CONFIG.telegram_chat_id
    if not token or not chat:
        print("[ALERT] No Telegram config, printing to console only")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": msg},
            timeout=10,
        )
        return r.status_code == 200
    except Exception as e:
        print(f"[ALERT] Telegram error: {e}")
        return False


def main() -> int:
    trades = load_lucky_trades()
    stats = compute_stats(trades)
    n = stats.get("n", 0)

    print(f"[LUCKY-ALERT] N={n} resolved trades in journal")
    if n == 0:
        return 0

    # Check milestones
    for threshold, flag_name, severity in MILESTONES:
        if n < threshold:
            continue
        flag_file = FLAGS_DIR / f"{flag_name}.done"
        if flag_file.exists():
            continue  # already alerted

        # Fire alert
        msg = format_alert(stats, threshold, severity)
        print(msg)
        print()
        sent = send_telegram(msg)
        # Write flag (even if Telegram failed — avoid spam)
        flag_file.write_text(
            json.dumps({
                "n": n, "ts": time.time(),
                "threshold": threshold,
                "severity": severity,
                "sent": sent,
                "stats": stats,
            }, indent=2)
        )
        print(f"[ALERT] Milestone {threshold} written to {flag_file}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
