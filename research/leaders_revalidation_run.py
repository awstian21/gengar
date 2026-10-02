"""Re-audit gengar_top1/2/5/6/7 with FIXED slug-based resolution methodology.

Pulls fresh /activity 3000-event dump (data is >24h old in cache).
Applies the same fix as recompute_audit.py: 5m/15m markets resolve in
minutes, so use slug end_ts (not 7-day age) to determine resolution.
"""
import json
import re
import time
import sys
import os
from pathlib import Path
from collections import defaultdict
import urllib.request
import urllib.parse
import urllib.error

OUT = Path("D:/claude/polybot/research/_raw")
SLUG_RE = re.compile(r'^([a-z0-9]+)-updown-(5m|15m|1h)-(\d+)$')

LEADERS = [
    ("gengar_top1", "0x2055b6a642839e86644d381c619aabc0afec1d9d", 355.0),
    ("gengar_top2", "0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246", -1.2),
    ("gengar_top5", "0x0a67dce598eded48079fa02d3fa9745cd08988e2", 84.2),
    ("gengar_top6", "0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc", 171.0),
    ("gengar_top7", "0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7", 72.4),
]


def parse_slug(slug):
    m = SLUG_RE.match((slug or "").lower())
    if not m: return None
    asset = m.group(1).upper()
    win = m.group(2)
    if win == "5m": w = 300
    elif win == "15m": w = 900
    else: w = 3600
    start_ts = int(m.group(3))
    return asset, w, start_ts + w


def fetch_activity(wallet, max_offset=3000):
    events = []
    for offset in range(0, max_offset, 500):
        params = urllib.parse.urlencode({"user": wallet, "limit": 500, "offset": offset})
        url = f"https://data-api.polymarket.com/activity?{params}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status != 200:
                    print(f"  offset {offset}: status {r.status}", file=sys.stderr)
                    break
                batch = json.loads(r.read().decode())
            events.extend(batch)
            if len(batch) < 500:
                break
            time.sleep(0.3)
        except Exception as e:
            print(f"  offset {offset}: ERR {e}", file=sys.stderr)
            break
    return events


def audit(alias, wallet, claimed_roi):
    wdir = OUT / alias
    wdir.mkdir(parents=True, exist_ok=True)
    act_path = wdir / "activity_v2.json"

    print(f"\n=== {alias} {wallet} ===", flush=True)
    print(f"  Pulling fresh /activity (3000)...", flush=True)
    events = fetch_activity(wallet)
    print(f"  Fetched {len(events)} events", flush=True)
    act_path.write_text(json.dumps(events, indent=2))

    by_cid = defaultdict(lambda: {
        "spent": 0.0, "got_sell": 0.0, "redeemed": 0.0,
        "slug": "", "oi": set(), "n_buys": 0,
        "last_buy_ts": 0,
    })
    for e in events:
        c = e.get("conditionId", "")
        if not c: continue
        slug = e.get("slug", "")
        ts = int(e.get("timestamp") or 0)
        t, side = e.get("type"), e.get("side")
        if t == "TRADE" and side == "BUY":
            p = float(e.get("price") or 0); s = float(e.get("size") or 0)
            r = by_cid[c]
            r["spent"] += p * s
            r["slug"] = slug or r["slug"]
            r["oi"].add(e.get("outcomeIndex", -1))
            r["n_buys"] += 1
            r["last_buy_ts"] = max(r["last_buy_ts"], ts)
        elif t == "TRADE" and side == "SELL":
            p = float(e.get("price") or 0); s = float(e.get("size") or 0)
            by_cid[c]["got_sell"] += p * s
        elif t == "REDEEM":
            amt = float(e.get("usdcSize") or e.get("size") or 0)
            by_cid[c]["redeemed"] += amt

    now = int(time.time())
    resolved, pending = [], []
    for cid, r in by_cid.items():
        r["pnl"] = r["redeemed"] + r["got_sell"] - r["spent"]
        slug = r["slug"]
        parsed = parse_slug(slug)
        is_resolved = False
        if parsed:
            _, _, end_ts = parsed
            if (now - end_ts) > 60:
                is_resolved = True
        elif r["redeemed"] > 0:
            is_resolved = True
        elif r["last_buy_ts"] > 0 and (now - r["last_buy_ts"]) > 7 * 86400:
            is_resolved = True
        (resolved if is_resolved else pending).append((cid, r))

    # Bucket by 5m/15m
    n_5m_res = sum(1 for _, r in resolved if (parse_slug(r["slug"]) or (None, 0, 0))[1] == 300)
    n_15m_res = sum(1 for _, r in resolved if (parse_slug(r["slug"]) or (None, 0, 0))[1] == 900)
    n_1h_res = sum(1 for _, r in resolved if (parse_slug(r["slug"]) or (None, 0, 0))[1] == 3600)
    n_other_res = len(resolved) - n_5m_res - n_15m_res - n_1h_res

    # All resolved
    spent_res = sum(r["spent"] for _, r in resolved)
    red_res = sum(r["redeemed"] for _, r in resolved)
    sell_res = sum(r["got_sell"] for _, r in resolved)
    pnl_res = red_res + sell_res - spent_res
    roi_res = pnl_res / spent_res * 100 if spent_res > 0 else 0
    phantom = sum(r["redeemed"] for _, r in resolved if r["spent"] == 0)
    pnl_clean = pnl_res - phantom
    roi_clean = pnl_clean / spent_res * 100 if spent_res > 0 else 0

    # CU only (5m+15m+1h that match our slug pattern)
    cu_res = [(c, r) for c, r in resolved if parse_slug(r["slug"])]
    cu_spent = sum(r["spent"] for _, r in cu_res)
    cu_red = sum(r["redeemed"] for _, r in cu_res)
    cu_sell = sum(r["got_sell"] for _, r in cu_res)
    cu_pnl = cu_red + cu_sell - cu_spent
    cu_roi = cu_pnl / cu_spent * 100 if cu_spent > 0 else 0
    cu_phantom = sum(r["redeemed"] for _, r in cu_res if r["spent"] == 0)
    cu_clean_pnl = cu_pnl - cu_phantom
    cu_clean_roi = cu_clean_pnl / cu_spent * 100 if cu_spent > 0 else 0

    # CU directional only (no hedge: oi has 1 unique value)
    cu_dir = [(c, r) for c, r in cu_res if len(r["oi"]) == 1]
    cu_dir_spent = sum(r["spent"] for _, r in cu_dir)
    cu_dir_red = sum(r["redeemed"] for _, r in cu_dir)
    cu_dir_sell = sum(r["got_sell"] for _, r in cu_dir)
    cu_dir_pnl = cu_dir_red + cu_dir_sell - cu_dir_spent
    cu_dir_roi = cu_dir_pnl / cu_dir_spent * 100 if cu_dir_spent > 0 else 0
    cu_dir_phantom = sum(r["redeemed"] for _, r in cu_dir if r["spent"] == 0)
    cu_dir_clean_pnl = cu_dir_pnl - cu_dir_phantom
    cu_dir_clean_roi = cu_dir_clean_pnl / cu_dir_spent * 100 if cu_dir_spent > 0 else 0

    # WR (CU resolved)
    cu_wins = sum(1 for _, r in cu_res if r["pnl"] > 0)
    cu_losses = sum(1 for _, r in cu_res if r["pnl"] < 0)
    cu_pushes = sum(1 for _, r in cu_res if r["pnl"] == 0)
    cu_wr = cu_wins / max(1, cu_wins + cu_losses) * 100

    # CU directional WR
    cu_dir_wins = sum(1 for _, r in cu_dir if r["pnl"] > 0)
    cu_dir_losses = sum(1 for _, r in cu_dir if r["pnl"] < 0)
    cu_dir_wr = cu_dir_wins / max(1, cu_dir_wins + cu_dir_losses) * 100

    # Hedge ratio
    n_hedge = sum(1 for _, r in cu_res if len(r["oi"]) > 1)
    hedge_pct = n_hedge / max(1, len(cu_res)) * 100

    # Avg ticket size (from BUYs in resolved CU directional cids)
    tickets = []
    for _, r in cu_dir:
        # spent / n_buys gives avg per-buy USDC for this cid
        if r["n_buys"] > 0:
            tickets.append(r["spent"] / r["n_buys"])
    avg_ticket = sum(tickets) / len(tickets) if tickets else 0
    tickets.sort()
    median_ticket = tickets[len(tickets) // 2] if tickets else 0

    # Top1 contribution to CU directional pnl (concentration risk)
    abs_pnls = sorted([abs(r["pnl"]) for _, r in cu_dir if r["pnl"] != 0], reverse=True)
    total_abs = sum(abs_pnls) if abs_pnls else 1
    top1 = abs_pnls[0] / total_abs * 100 if abs_pnls else 0
    top5 = sum(abs_pnls[:5]) / total_abs * 100 if abs_pnls else 0

    # Statistical significance: standard error of WR
    n_cu = cu_wins + cu_losses
    if n_cu > 0:
        p = cu_wins / n_cu
        se_wr = (p * (1 - p) / n_cu) ** 0.5 * 100
    else:
        se_wr = 0
    n_dir = cu_dir_wins + cu_dir_losses
    if n_dir > 0:
        p_dir = cu_dir_wins / n_dir
        se_wr_dir = (p_dir * (1 - p_dir) / n_dir) ** 0.5 * 100
    else:
        se_wr_dir = 0

    summary = {
        "alias": alias,
        "wallet": wallet,
        "claimed_old_roi": claimed_roi,
        "n_events": len(events),
        "n_unique_cids": len(by_cid),
        "n_resolved_total": len(resolved),
        "n_pending": len(pending),
        "n_5m_res": n_5m_res,
        "n_15m_res": n_15m_res,
        "n_1h_res": n_1h_res,
        "n_other_res": n_other_res,
        "spent_res": round(spent_res, 2),
        "redeemed_res": round(red_res, 2),
        "got_sell_res": round(sell_res, 2),
        "pnl_res": round(pnl_res, 2),
        "roi_res_pct": round(roi_res, 2),
        "phantom_value": round(phantom, 2),
        "pnl_clean": round(pnl_clean, 2),
        "roi_clean_pct": round(roi_clean, 2),
        # CU only
        "cu_n_res": len(cu_res),
        "cu_spent": round(cu_spent, 2),
        "cu_pnl": round(cu_pnl, 2),
        "cu_roi_pct": round(cu_roi, 2),
        "cu_clean_roi_pct": round(cu_clean_roi, 2),
        "cu_wr_pct": round(cu_wr, 2),
        "cu_wins": cu_wins,
        "cu_losses": cu_losses,
        "cu_pushes": cu_pushes,
        "cu_wr_se_pct": round(se_wr, 2),
        "hedge_pct": round(hedge_pct, 2),
        # CU directional
        "cu_dir_n_res": len(cu_dir),
        "cu_dir_spent": round(cu_dir_spent, 2),
        "cu_dir_pnl": round(cu_dir_pnl, 2),
        "cu_dir_roi_pct": round(cu_dir_roi, 2),
        "cu_dir_clean_roi_pct": round(cu_dir_clean_roi, 2),
        "cu_dir_wr_pct": round(cu_dir_wr, 2),
        "cu_dir_wins": cu_dir_wins,
        "cu_dir_losses": cu_dir_losses,
        "cu_dir_wr_se_pct": round(se_wr_dir, 2),
        "avg_ticket_usd": round(avg_ticket, 2),
        "median_ticket_usd": round(median_ticket, 2),
        "top1_dir_pnl_pct": round(top1, 2),
        "top5_dir_pnl_pct": round(top5, 2),
    }
    print(json.dumps(summary, indent=2), flush=True)
    (wdir / "summary_v2_2026-04-27.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    aliases_arg = sys.argv[1:] if len(sys.argv) > 1 else [a for a, _, _ in LEADERS]
    out = []
    for alias, wallet, claimed in LEADERS:
        if alias not in aliases_arg:
            continue
        try:
            r = audit(alias, wallet, claimed)
            out.append(r)
        except Exception as e:
            print(f"!! {alias} FAILED: {e}", file=sys.stderr)
            import traceback; traceback.print_exc()
    Path("D:/claude/polybot/research/_raw/gengar_revalidation_2026-04-27.json").write_text(
        json.dumps(out, indent=2)
    )
    # Pretty table
    print(f"\n\n{'Alias':<14}{'CU N':>6}{'CU ROI%':>10}{'CU WR%':>9}{'Hedge%':>9}"
          f"{'Dir N':>7}{'Dir ROI%':>10}{'Dir WR%':>9}{'Avg$':>9}{'OldClaim%':>11}")
    print("-" * 105)
    for r in out:
        print(f"{r['alias']:<14}{r['cu_n_res']:>6}{r['cu_roi_pct']:>10.1f}"
              f"{r['cu_wr_pct']:>9.1f}{r['hedge_pct']:>9.1f}"
              f"{r['cu_dir_n_res']:>7}{r['cu_dir_roi_pct']:>10.1f}"
              f"{r['cu_dir_wr_pct']:>9.1f}{r['avg_ticket_usd']:>9.1f}"
              f"{r['claimed_old_roi']:>11.1f}")
