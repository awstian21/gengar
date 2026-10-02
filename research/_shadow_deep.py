"""Deeper drill-down: top positions by PnL, single-trade concentration, entry price histogram."""
import json
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timezone

RAW = Path("D:/claude/polybot/research/_raw")

WALLETS = [
    ("updownupdown",  "0xd5196bdf50199e195c58a6aff2114cc0e455932c"),
    ("joethemeteor",  "0x1838cca016850ac7185a9b149fe7d0bd2d6629b4"),
    ("cyphercapital", "0xffa6b3c90514d7b861c87d7e51cc35fff34530fe"),
]

def deep(name, addr):
    w = RAW/name
    acts = json.loads((w/"activity.json").read_text())
    closed = json.loads((w/"closed.json").read_text())

    buys = [a for a in acts if a.get("type")=="TRADE" and a.get("side")=="BUY"]
    sells = [a for a in acts if a.get("type")=="TRADE" and a.get("side")=="SELL"]
    redeems = [a for a in acts if a.get("type")=="REDEEM"]

    # Aggregate by conditionId
    by_cid = defaultdict(lambda: {"bought":0.0,"sold":0.0,"redeemed":0.0,"title":"","slug":"","first_ts":None,"last_ts":None,"n_buys":0,"avg_price":0.0})
    for b in buys:
        cid = b.get("conditionId")
        if not cid: continue
        r = by_cid[cid]
        r["bought"] += b.get("usdcSize") or 0
        r["title"] = r["title"] or b.get("title","")
        r["slug"] = r["slug"] or b.get("slug","")
        r["n_buys"] += 1
        ts = b.get("timestamp")
        if ts:
            r["first_ts"] = ts if r["first_ts"] is None else min(r["first_ts"], ts)
            r["last_ts"] = ts if r["last_ts"] is None else max(r["last_ts"], ts)
        # price-weighted
        r["_price_sum"] = r.get("_price_sum",0) + (b.get("price") or 0) * (b.get("usdcSize") or 0)
    for s in sells:
        cid = s.get("conditionId")
        if not cid: continue
        by_cid[cid]["sold"] += s.get("usdcSize") or 0
    for rd in redeems:
        cid = rd.get("conditionId")
        if not cid: continue
        by_cid[cid]["redeemed"] += rd.get("usdcSize") or 0

    # Compute PnL per cid
    rows = []
    for cid, v in by_cid.items():
        payout = v["redeemed"] + v["sold"]
        bought = v["bought"]
        pnl = payout - bought
        resolved = v["redeemed"] > 0 or v["sold"] > 0
        price = (v["_price_sum"]/bought) if bought else 0
        rows.append({"cid":cid, "title":v["title"][:70], "slug":v["slug"][:50],
                     "bought":round(bought,2), "payout":round(payout,2), "pnl":round(pnl,2),
                     "resolved":resolved, "n_buys":v["n_buys"], "avg_price":round(price,3),
                     "first_dt":datetime.fromtimestamp(v["first_ts"],tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if v["first_ts"] else None,
                     "last_dt":datetime.fromtimestamp(v["last_ts"],tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if v["last_ts"] else None})

    # Top 10 winners by pnl
    rows_sorted = sorted(rows, key=lambda r:-r["pnl"])
    print(f"\n=== {name} — TOP 10 POSITIONS BY PNL ===")
    for r in rows_sorted[:10]:
        flag = "WIN" if r["pnl"]>0 else ("LOSS" if r["pnl"]<0 else "?")
        print(f"  {flag} pnl=${r['pnl']:>10} bought=${r['bought']:>8} price={r['avg_price']} n={r['n_buys']:>3}  {r['title']}")
    print(f"  ... BOTTOM 5 ...")
    for r in rows_sorted[-5:]:
        flag = "WIN" if r["pnl"]>0 else ("LOSS" if r["pnl"]<0 else "?")
        print(f"  {flag} pnl=${r['pnl']:>10} bought=${r['bought']:>8} price={r['avg_price']} n={r['n_buys']:>3}  {r['title']}")

    # How concentrated is the PnL?
    total_pnl = sum(r["pnl"] for r in rows)
    print(f"\n  Total PnL (cross-ref): ${total_pnl:.2f}")
    # top 1 / top 3 / top 5 contribution
    top1 = rows_sorted[0]["pnl"] if rows_sorted else 0
    top3 = sum(r["pnl"] for r in rows_sorted[:3])
    top5 = sum(r["pnl"] for r in rows_sorted[:5])
    print(f"  Top 1 contributes ${top1:.2f} ({top1/total_pnl*100:.1f}% if positive)" if total_pnl>0 else f"  Top 1: ${top1:.2f}")
    print(f"  Top 3 contribute ${top3:.2f} ({top3/total_pnl*100:.1f}%)" if total_pnl>0 else f"  Top 3: ${top3:.2f}")
    print(f"  Top 5 contribute ${top5:.2f} ({top5/total_pnl*100:.1f}%)" if total_pnl>0 else f"  Top 5: ${top5:.2f}")

    # Count of winning vs losing positions
    w_cnt = sum(1 for r in rows if r["pnl"]>0 and r["resolved"])
    l_cnt = sum(1 for r in rows if r["pnl"]<0 and r["resolved"])
    pend = sum(1 for r in rows if not r["resolved"])
    print(f"  CIDs: winners={w_cnt}, losers={l_cnt}, pending={pend}")

    # Price histogram
    prices = [b.get("price") for b in buys if 0 < (b.get("price") or 0) < 1]
    bins = [0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.60, 0.75, 1.01]
    hist = [0]*(len(bins)-1)
    for p in prices:
        for i in range(len(bins)-1):
            if bins[i] <= p < bins[i+1]:
                hist[i] += 1; break
    print(f"  Price histogram (n={len(prices)}):")
    for i in range(len(bins)-1):
        pct = hist[i]/len(prices)*100 if prices else 0
        print(f"    {bins[i]:.2f}-{bins[i+1]:.2f}: {hist[i]:>5} ({pct:>5.1f}%)")

    # Market types: unique slugs
    slugs_root = defaultdict(int)
    for b in buys:
        s = b.get("slug","")
        root = s.split("-")[0] if s else "no_slug"
        # Use first 3 tokens
        toks = s.split("-")[:3]
        slugs_root["-".join(toks)] += b.get("usdcSize") or 0
    top_slugs = sorted(slugs_root.items(), key=lambda x:-x[1])[:10]
    print(f"  Top slug families by $ bought:")
    for s, amt in top_slugs:
        print(f"    ${amt:>10.0f}  {s}")

    # Per-month volume
    by_month = defaultdict(lambda: {"bought":0.0,"n":0})
    for b in buys:
        ts = b.get("timestamp")
        if ts:
            mo = datetime.fromtimestamp(ts,tz=timezone.utc).strftime("%Y-%m")
            by_month[mo]["bought"] += b.get("usdcSize") or 0
            by_month[mo]["n"] += 1
    print(f"  Volume by month:")
    for mo in sorted(by_month.keys()):
        print(f"    {mo}  n={by_month[mo]['n']:>5}  $bought={by_month[mo]['bought']:>10.0f}")

for name, addr in WALLETS:
    deep(name, addr)
