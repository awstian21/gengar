"""Phase 1-4: categorize trades, compute stats per wallet, run on-chain verification."""
import json, re, time
from pathlib import Path
from collections import defaultdict, Counter
from datetime import datetime, timezone
import httpx

RAW = Path("D:/claude/polybot/research/_raw")
OUT = Path("D:/claude/polybot/research")

WALLETS = [
    ("gengar_top1","0x2055b6a642839e86644d381c619aabc0afec1d9d","100%","+87.6%",41),
    ("gengar_top3","0xaf2ebcdfadc60f8c56549d2663ce05fc3d66dd28","100%","+81.7%",105),
    ("gengar_top6","0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc","100%","+76.1%",9),
    ("gengar_top7","0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7","100%","+73.1%",1332),
    ("gengar_top5","0x0a67dce598eded48079fa02d3fa9745cd08988e2","100%","+71.6%",158),
    ("gengar_top2","0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246","100%","+69.1%",25),
    ("gengar_top4","0x636a7413ab8cee5e5689c038aeb5abc432e41140","100%","+65.6%",29),
    ("rank97","0x5eeb2911bf927d7ded5fccf150293105ef7e01b2","100%","+60.6%",648),
    ("rank435","0xe6a3e2f9af2bc666692a6da98009659ad8aa04be","100%","+59.5%",519),
    ("rank89","0x9902cc1ffb582e079c902380b655fdc3afb534b3","100%","+43.8%",7515),
    ("rank146","0x38807741f9f8a18dd257286e7539b3175be5ab7d","98%","+35.0%",666),
    ("lucky","0xd4253cf046d1e7080c2bab443737710d55a9c0e4","68%","+26.3%",1852),
    ("rank450","0x50e9c0d387c3889eb457d0d0071fcd258e055efe","86%","+21.4%",776),
]

# ---------- categorization ----------
CRYPTO_KW = ["bitcoin","btc","ethereum","eth","solana","sol","xrp","doge","bnb","dogecoin","up or down"]
SPORTS_KW = ["nba","nfl","nhl","mlb","ufc","nascar","f1","tennis","soccer","atp","wta","champions","premier","la liga","chiefs","lakers","warriors","mavericks","celtics","knicks","bruins","rangers","vs","ucla","ncaa"]
GEOPOL_KW = ["trump","biden","putin","zelensky","ukraine","israel","gaza","iran","china","taiwan","election","president","congress","senate","tariff","sanction","war","cease","nato"]
ECON_KW = ["fed","rate","cpi","ppi","jobs","unemployment","gdp","inflation","jerome powell","fomc","non-farm","payroll","hike","cut"]
WEATHER_KW = ["hurricane","storm","snow","rain","temperature","weather"]

def categorize(title: str) -> str:
    t = (title or "").lower()
    if "up or down" in t or "updown" in t:
        if "bitcoin" in t or "btc" in t: return "crypto_updown_btc"
        if "ethereum" in t or "eth" in t: return "crypto_updown_eth"
        if "solana" in t or "sol" in t: return "crypto_updown_sol"
        if "xrp" in t: return "crypto_updown_xrp"
        return "crypto_updown_other"
    if any(k in t for k in CRYPTO_KW): return "crypto_other"
    if any(k in t for k in SPORTS_KW): return "sports"
    if any(k in t for k in GEOPOL_KW): return "geopolitical"
    if any(k in t for k in ECON_KW): return "economic"
    if any(k in t for k in WEATHER_KW): return "weather"
    return "other"

def timeframe_from_slug(slug: str) -> str:
    if "updown-1h" in slug: return "1h"
    if "updown-15m" in slug: return "15m"
    if "updown-5m" in slug: return "5m"
    if "updown" in slug: return "other_tf"
    return "n/a"

def price_bucket(p: float) -> str:
    if p < 0.20: return "longshot<20"
    if p < 0.60: return "mid20-60"
    if p < 0.85: return "high60-85"
    return "nearcert>85"

# ---------- analyze one wallet ----------
def analyze(name, addr):
    w = RAW / name
    closed = json.loads((w/"closed.json").read_text())
    acts = json.loads((w/"activity.json").read_text())
    trades = [a for a in acts if a.get("type")=="TRADE"]
    redeems = [a for a in acts if a.get("type")=="REDEEM"]

    # category from BUY trades (richer sample than 50 closed positions)
    buys = [t for t in trades if t.get("side")=="BUY"]
    cats = Counter(categorize(t.get("title","")) for t in buys)
    tfs = Counter(timeframe_from_slug(t.get("slug","")) for t in buys)

    # price bucket distribution at BUY
    price_buckets = Counter()
    for t in buys:
        p = t.get("price") or 0
        if 0 < p < 1:
            # For binary markets only; if outcome is losing side (Down), store as Down-side price
            price_buckets[price_bucket(p)] += 1

    # avg buy price
    prices = [t["price"] for t in buys if 0 < (t.get("price") or 0) < 1]
    avg_buy = sum(prices)/len(prices) if prices else None

    # size distribution
    sizes_usd = [t.get("usdcSize") for t in buys if t.get("usdcSize")]
    sizes_usd = [s for s in sizes_usd if s]
    if sizes_usd:
        sizes_sorted = sorted(sizes_usd)
        n = len(sizes_sorted)
        size_stats = {
            "n": n,
            "mean": sum(sizes_usd)/n,
            "median": sizes_sorted[n//2],
            "p10": sizes_sorted[max(0,n//10)],
            "p90": sizes_sorted[min(n-1,9*n//10)],
            "max": sizes_sorted[-1],
            "min": sizes_sorted[0],
            "cv": (sum((x-sum(sizes_usd)/n)**2 for x in sizes_usd)/n)**0.5 / (sum(sizes_usd)/n) if sum(sizes_usd)>0 else 0
        }
    else:
        size_stats = {}

    # holding period: use closed positions — need first buy timestamp per conditionId vs endDate
    # Map condition -> first buy timestamp
    first_buy = {}
    for t in buys:
        cid = t.get("conditionId")
        ts = t.get("timestamp")
        if cid and ts and (cid not in first_buy or ts < first_buy[cid]):
            first_buy[cid] = ts
    holds_sec = []
    closed_by_cat = defaultdict(lambda: {"n":0,"pnl":0.0,"bought":0.0})
    for c in closed:
        cid = c.get("conditionId")
        endTs = None
        try:
            endTs = int(datetime.fromisoformat(c["endDate"].replace("Z","+00:00")).timestamp())
        except Exception:
            pass
        fb = first_buy.get(cid)
        if fb and endTs:
            holds_sec.append(max(0, endTs - fb))
        cat = categorize(c.get("title",""))
        closed_by_cat[cat]["n"] += 1
        closed_by_cat[cat]["pnl"] += c.get("realizedPnl",0) or 0
        closed_by_cat[cat]["bought"] += c.get("totalBought",0) or 0

    hold_stats = {}
    if holds_sec:
        h = sorted(holds_sec)
        hold_stats = {"n": len(h), "median_s": h[len(h)//2], "p10_s": h[len(h)//10], "p90_s": h[9*len(h)//10], "mean_s": sum(h)/len(h)}

    # Time-to-resolve at buy: how long before endDate was buy placed? — need market endDate
    # For closed positions we have endDate; for each buy that matches a closed cid, compute
    end_by_cid = {}
    for c in closed:
        try:
            end_by_cid[c["conditionId"]] = int(datetime.fromisoformat(c["endDate"].replace("Z","+00:00")).timestamp())
        except Exception:
            pass
    ttr_by_tf = defaultdict(list)
    for t in buys:
        cid = t.get("conditionId"); ts = t.get("timestamp")
        end = end_by_cid.get(cid)
        if end and ts:
            ttr_by_tf[timeframe_from_slug(t.get("slug",""))].append(end - ts)
    ttr_stats = {}
    for tf, lst in ttr_by_tf.items():
        lst = sorted(lst)
        if lst:
            ttr_stats[tf] = {"n":len(lst),"median_s":lst[len(lst)//2],"p10_s":lst[len(lst)//10],"p90_s":lst[9*len(lst)//10]}

    # Day-of-week / hour of buy (UTC)
    dow = Counter(); hr = Counter()
    for t in buys:
        ts = t.get("timestamp")
        if ts:
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            dow[dt.weekday()] += 1
            hr[dt.hour] += 1

    # Outcome analysis on updown: percentage betting UP vs DOWN
    ud = Counter()
    for t in buys:
        if "updown" in t.get("slug",""):
            ud[t.get("outcome","?")] += 1

    # Sequence / per-event concurrency: how many distinct cids bought per day
    buys_by_day = defaultdict(set)
    for t in buys:
        ts = t.get("timestamp")
        if ts:
            day = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
            buys_by_day[day].add(t.get("conditionId"))
    concur = [len(v) for v in buys_by_day.values()]
    concur_stats = {}
    if concur:
        concur.sort()
        concur_stats = {"days": len(concur), "median": concur[len(concur)//2], "p90": concur[9*len(concur)//10], "max": concur[-1]}

    return {
        "name": name,
        "addr": addr,
        "n_buys": len(buys),
        "n_redeems": len(redeems),
        "categories": dict(cats.most_common(10)),
        "timeframes_updown": dict(tfs.most_common(10)),
        "price_buckets_buy": dict(price_buckets.most_common()),
        "avg_buy_price": avg_buy,
        "size_stats_usd": size_stats,
        "hold_stats": hold_stats,
        "ttr_by_tf": ttr_stats,
        "updown_outcome_mix": dict(ud.most_common()),
        "dow_utc": dict(dow.most_common()),
        "hour_utc": dict(hr.most_common()),
        "concur_per_day": concur_stats,
        "closed_by_category": {k:dict(v) for k,v in closed_by_cat.items()},
        "first_buy_ts": min((t.get("timestamp") for t in buys if t.get("timestamp")), default=None),
        "last_buy_ts": max((t.get("timestamp") for t in buys if t.get("timestamp")), default=None),
    }

def main():
    out = {}
    for name, addr, wr, roi, avgsize in WALLETS:
        print(f"analyzing {name}...")
        a = analyze(name, addr)
        a["stated_wr"] = wr; a["stated_roi"] = roi; a["stated_avg_size"] = avgsize
        out[name] = a
    (OUT / "phase1_wallet_stats.json").write_text(json.dumps(out, indent=2, default=str))
    print(f"wrote {OUT}/phase1_wallet_stats.json")

if __name__ == "__main__":
    main()
