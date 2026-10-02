"""Extract entry timing from slug end-timestamps (more reliable than closed-positions cross-ref)."""
import json, re
from pathlib import Path
from collections import Counter, defaultdict

RAW = Path("D:/claude/polybot/research/_raw")
OUT = Path("D:/claude/polybot/research")

WALLET_NAMES = ["gengar_top1","gengar_top3","gengar_top6","gengar_top7","gengar_top5","gengar_top2","gengar_top4",
                "rank97","rank435","rank89","rank146","lucky","rank450"]

SLUG_END_RE = re.compile(r"updown-\d+m?h?-(\d{10})$")

def end_ts_from_slug(slug):
    m = SLUG_END_RE.search(slug or "")
    if m:
        return int(m.group(1))
    # try generic hour/minute suffix
    m = re.search(r"-(\d{10})$", slug or "")
    if m:
        return int(m.group(1))
    return None

def tf_from_slug(slug):
    if "updown-1h" in slug: return "1h"
    if "updown-15m" in slug: return "15m"
    if "updown-5m" in slug: return "5m"
    return "other"

def window_s(tf):
    return {"5m":300,"15m":900,"1h":3600}.get(tf, None)

out = {}
for name in WALLET_NAMES:
    acts = json.loads((RAW/name/"activity.json").read_text())
    buys = [a for a in acts if a.get("type")=="TRADE" and a.get("side")=="BUY"]
    ud_buys = [b for b in buys if "updown" in (b.get("slug") or "")]
    ttr_by_tf = defaultdict(list)
    price_vs_ttr = defaultdict(list)  # tf -> list of (ttr, price, side, usd)
    for b in ud_buys:
        slug = b.get("slug","")
        end = end_ts_from_slug(slug)
        ts = b.get("timestamp")
        tf = tf_from_slug(slug)
        w = window_s(tf)
        if end and ts and w:
            # slug timestamp = START of window; market resolves at start + window
            market_end = end + w
            ttr = market_end - ts  # seconds until market close
            if -60 <= ttr <= w + 60:
                ttr_by_tf[tf].append(ttr)
                price_vs_ttr[tf].append((ttr, b.get("price") or 0, b.get("outcome",""), b.get("usdcSize") or 0))
    stats = {}
    for tf, lst in ttr_by_tf.items():
        if not lst: continue
        lst.sort()
        n = len(lst)
        # Also % of buys in first 20% of window vs last 20%
        w = window_s(tf)
        early = sum(1 for x in lst if x > 0.8*w)  # more than 80% of window remaining = early
        late = sum(1 for x in lst if x < 0.2*w)
        stats[tf] = {
            "n": n,
            "median_ttr_s": lst[n//2],
            "p10_ttr_s": lst[n//10],
            "p90_ttr_s": lst[9*n//10],
            "mean_ttr_s": sum(lst)/n,
            "pct_early_>80pct_remaining": round(100*early/n,1),
            "pct_late_<20pct_remaining": round(100*late/n,1),
        }
    # Price bucket x TTR-bucket matrix
    ttr_price_hist = {}
    for tf, lst in price_vs_ttr.items():
        w = window_s(tf)
        # 5 ttr bins: 0-20%, 20-40%, ..., 80-100% of window (remaining)
        bins = defaultdict(lambda: {"n":0,"avg_price":[],"avg_usd":[],"up":0,"down":0})
        for ttr, p, oc, usd in lst:
            frac = ttr / w
            b = min(4, max(0, int(frac*5)))
            label = f"bin{b}_{int(b*20)}-{int((b+1)*20)}pct_remaining"
            bins[label]["n"] += 1
            bins[label]["avg_price"].append(p)
            bins[label]["avg_usd"].append(usd)
            if oc == "Up": bins[label]["up"] += 1
            elif oc == "Down": bins[label]["down"] += 1
        for k,v in bins.items():
            v["avg_price"] = round(sum(v["avg_price"])/len(v["avg_price"]), 3) if v["avg_price"] else 0
            v["avg_usd"] = round(sum(v["avg_usd"])/len(v["avg_usd"]), 2) if v["avg_usd"] else 0
        ttr_price_hist[tf] = dict(sorted(bins.items()))
    out[name] = {"ttr_stats_by_tf": stats, "ttr_price_hist": ttr_price_hist}

(OUT/"phase1_entry_timing.json").write_text(json.dumps(out, indent=2))
print("wrote phase1_entry_timing.json")
# print summary
for name, a in out.items():
    print(f"\n=== {name} ===")
    for tf, s in a["ttr_stats_by_tf"].items():
        print(f"  {tf}: n={s['n']} median_ttr={s['median_ttr_s']}s mean={s['mean_ttr_s']:.0f}s  "
              f"p10={s['p10_ttr_s']}s p90={s['p90_ttr_s']}s  early%={s['pct_early_>80pct_remaining']} late%={s['pct_late_<20pct_remaining']}")
