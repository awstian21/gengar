"""Deep analysis for the 3 shadow-watch candidate wallets, mirroring phase2/phase2c."""
import json
from pathlib import Path
from collections import defaultdict, Counter
from datetime import datetime, timezone

RAW = Path("D:/claude/polybot/research/_raw")
OUT = Path("D:/claude/polybot/research")

WALLETS = [
    ("updownupdown",  "0xd5196bdf50199e195c58a6aff2114cc0e455932c"),
    ("joethemeteor",  "0x1838cca016850ac7185a9b149fe7d0bd2d6629b4"),
    ("cyphercapital", "0xffa6b3c90514d7b861c87d7e51cc35fff34530fe"),
]

CRYPTO_KW = ["bitcoin","btc","ethereum","eth","solana","sol","xrp","doge","bnb","dogecoin","up or down"]
SPORTS_KW = ["nba","nfl","nhl","mlb","ufc","nascar","f1","tennis","soccer","atp","wta","champions","premier","la liga","chiefs","lakers","warriors","mavericks","celtics","knicks","bruins","rangers","vs","ucla","ncaa","raptors","rockets","magic","hawks","jets","heat","mavs","bucks","suns","nets","clippers","thunder","pelicans","pistons","blazers","jazz","timberwolves","spurs","wizards","kings","grizzlies","hornets","cavs","76ers","sixers","dodgers","yankees","mets","cubs","red sox","giants","braves","astros","cardinals","padres","angels","tigers","twins","orioles","guardians","rays","pirates","brewers","rockies","marlins","reds","blue jays","white sox","nationals","athletics","diamondbacks","phillies","royals","mariners","vs.","game ","match"]
GEOPOL_KW = ["trump","biden","putin","zelensky","ukraine","israel","gaza","iran","china","taiwan","election","president","congress","senate","tariff","sanction","war","cease","nato","russia","north korea","mamdani","newsom","desantis","vance","kamala","harris"]
ECON_KW = ["fed","rate","cpi","ppi","jobs","unemployment","gdp","inflation","jerome powell","fomc","non-farm","payroll","hike","cut"]
WEATHER_KW = ["hurricane","storm","snow","rain","temperature","weather","hottest","coldest","warmer","cooler","degrees","paris","nyc","new york","london","tokyo","celsius","fahrenheit"]

def categorize(title, slug=""):
    t = (title or "").lower()
    s = (slug or "").lower()
    if "up or down" in t or "updown" in s:
        if "bitcoin" in t or "btc" in s: return "crypto_updown_btc"
        if "ethereum" in t or "eth" in s: return "crypto_updown_eth"
        if "solana" in t or "sol" in s: return "crypto_updown_sol"
        if "xrp" in s: return "crypto_updown_xrp"
        return "crypto_updown_other"
    if any(k in t for k in CRYPTO_KW): return "crypto_other"
    if any(k in t for k in WEATHER_KW): return "weather"
    if any(k in t for k in SPORTS_KW): return "sports"
    if any(k in t for k in GEOPOL_KW): return "geopolitical"
    if any(k in t for k in ECON_KW): return "economic"
    return "other"

def timeframe_from_slug(slug):
    if "updown-1h" in slug: return "1h"
    if "updown-15m" in slug: return "15m"
    if "updown-5m" in slug: return "5m"
    if "updown" in slug: return "other_tf"
    return "n/a"

def percentile(lst, p):
    if not lst: return None
    s = sorted(lst)
    i = max(0, min(len(s)-1, int(len(s)*p)))
    return s[i]

def analyze(name, addr):
    w = RAW / name
    closed = json.loads((w/"closed.json").read_text())
    acts = json.loads((w/"activity.json").read_text())
    positions = json.loads((w/"positions.json").read_text())
    value = json.loads((w/"value.json").read_text())
    trades = [a for a in acts if a.get("type")=="TRADE"]
    buys = [t for t in trades if t.get("side")=="BUY"]
    sells = [t for t in trades if t.get("side")=="SELL"]
    redeems = [a for a in acts if a.get("type")=="REDEEM"]

    cats = Counter(categorize(b.get("title",""), b.get("slug","")) for b in buys)
    tfs = Counter(timeframe_from_slug(b.get("slug","")) for b in buys)

    prices = [b["price"] for b in buys if 0 < (b.get("price") or 0) < 1]
    avg_buy_price = sum(prices)/len(prices) if prices else None

    sizes_usd = [b.get("usdcSize") for b in buys if b.get("usdcSize")]
    size_stats = {}
    if sizes_usd:
        mean = sum(sizes_usd)/len(sizes_usd)
        sizes_sorted = sorted(sizes_usd)
        size_stats = {
            "n": len(sizes_usd),
            "mean": round(mean,2),
            "median": round(sizes_sorted[len(sizes_sorted)//2],2),
            "p10": round(percentile(sizes_usd, 0.1),2),
            "p90": round(percentile(sizes_usd, 0.9),2),
            "max": round(sizes_sorted[-1],2),
            "min": round(sizes_sorted[0],2),
            "cv": round((sum((x-mean)**2 for x in sizes_usd)/len(sizes_usd))**0.5/mean,3) if mean else 0,
        }

    # Cross-ref BUY/REDEEM by conditionId — the TRUTH OF THE MATTER
    buys_by_cid = defaultdict(list)
    for b in buys:
        cid = b.get("conditionId")
        if cid: buys_by_cid[cid].append(b)
    sells_by_cid = defaultdict(list)
    for s in sells:
        cid = s.get("conditionId")
        if cid: sells_by_cid[cid].append(s)
    redeem_usd = defaultdict(float)
    redeem_count = defaultdict(int)
    for r in redeems:
        cid = r.get("conditionId")
        if cid:
            redeem_usd[cid] += r.get("usdcSize") or 0
            redeem_count[cid] += 1

    # Aggregate TRUE ROI across full activity
    total_bought = 0.0
    total_sold = 0.0  # USDC received from mid-market sells
    total_redeemed = 0.0  # USDC received from redemptions
    cids_resolved = 0
    cids_won = 0
    cids_lost = 0
    cids_pending = 0

    cat_breakdown = defaultdict(lambda: {"n_cids":0, "resolved":0, "won":0,
                                         "bought":0.0, "sold":0.0, "redeemed":0.0, "pnl":0.0})
    for cid, bs in buys_by_cid.items():
        cat = categorize(bs[0].get("title",""), bs[0].get("slug",""))
        bought = sum(b.get("usdcSize") or 0 for b in bs)
        sold = sum(s.get("usdcSize") or 0 for s in sells_by_cid.get(cid,[]))
        redeemed = redeem_usd.get(cid, 0)
        total_bought += bought
        total_sold += sold
        total_redeemed += redeemed
        cat_breakdown[cat]["n_cids"] += 1
        cat_breakdown[cat]["bought"] += bought
        cat_breakdown[cat]["sold"] += sold
        cat_breakdown[cat]["redeemed"] += redeemed
        if cid in redeem_usd or cid in sells_by_cid:
            cids_resolved += 1
            cat_breakdown[cat]["resolved"] += 1
            payout = redeemed + sold
            pnl = payout - bought
            cat_breakdown[cat]["pnl"] += pnl
            if redeemed > 0:
                cids_won += 1
                cat_breakdown[cat]["won"] += 1
            elif sold > 0 and sold >= bought:
                cids_won += 1
                cat_breakdown[cat]["won"] += 1
            else:
                cids_lost += 1
        else:
            cids_pending += 1

    net_pnl = (total_redeemed + total_sold) - total_bought
    roi_pct = (net_pnl / total_bought * 100) if total_bought else None
    roi_resolved_only_bought = sum(
        sum(b.get("usdcSize") or 0 for b in bs) for cid, bs in buys_by_cid.items()
        if cid in redeem_usd or cid in sells_by_cid
    )
    roi_resolved_only_payout = total_redeemed + total_sold
    roi_resolved_pct = ((roi_resolved_only_payout - roi_resolved_only_bought) / roi_resolved_only_bought * 100) if roi_resolved_only_bought else None

    # time windowing
    timestamps = [b.get("timestamp") for b in buys if b.get("timestamp")]
    first_ts = min(timestamps) if timestamps else None
    last_ts = max(timestamps) if timestamps else None
    days = (last_ts - first_ts)/86400 if (first_ts and last_ts) else 0
    trades_per_week = len(buys)/(days/7) if days>0 else 0

    # concentration
    cid_usd = defaultdict(float)
    for b in buys:
        cid_usd[b.get("conditionId")] += b.get("usdcSize") or 0
    top10 = sorted(cid_usd.values(), reverse=True)[:10]
    top10_pct = sum(top10)/total_bought*100 if total_bought else 0

    # CLOSED positions PnL (for the "claimed" ROI)
    closed_pnl = sum((c.get("realizedPnl") or 0) for c in closed)
    closed_bought = sum((c.get("totalBought") or 0) for c in closed)
    closed_roi = closed_pnl/closed_bought*100 if closed_bought else None

    # Entry timing for updown markets: seconds before close
    ttr_secs = []
    for b in buys:
        slug = b.get("slug","")
        if "updown" in slug:
            # try slug timestamp: "btc-updown-5m-1777008000" → start_ts, resolve_ts = start + window
            parts = slug.split("-")
            win = None
            try:
                if "5m" in slug: win = 300
                elif "15m" in slug: win = 900
                elif "1h" in slug: win = 3600
            except: pass
            try:
                start_ts = int(parts[-1])
                ts = b.get("timestamp")
                if win and ts:
                    resolve_ts = start_ts + win
                    ttr = resolve_ts - ts
                    if -60 < ttr < 3700:
                        ttr_secs.append(ttr)
            except: pass
    ttr_stats = {}
    if ttr_secs:
        ttr_stats = {
            "n": len(ttr_secs),
            "median_s": percentile(ttr_secs, 0.5),
            "p10_s": percentile(ttr_secs, 0.1),
            "p90_s": percentile(ttr_secs, 0.9),
            "mean_s": sum(ttr_secs)/len(ttr_secs),
        }

    # Sample titles
    sample_titles = []
    seen = set()
    for b in buys:
        t = b.get("title","")
        if t and t not in seen:
            seen.add(t); sample_titles.append(t)
            if len(sample_titles) >= 10: break

    return {
        "name": name, "addr": addr,
        "n_buys": len(buys), "n_sells": len(sells), "n_redeems": len(redeems),
        "n_positions_open": len(positions),
        "current_value_usdc": value[0].get("value") if isinstance(value, list) and value else None,
        "categories": dict(cats.most_common()),
        "timeframes_updown": dict(tfs.most_common()),
        "avg_buy_price": round(avg_buy_price,3) if avg_buy_price else None,
        "size_stats_usd": size_stats,
        "ttr_stats_secs_before_close": ttr_stats,
        "trades_per_week_avg": round(trades_per_week,1),
        "days_spanned": round(days,1),
        "first_ts": first_ts, "last_ts": last_ts,

        "closed_cherry_pick": {
            "n": len(closed),
            "pnl": round(closed_pnl,2),
            "bought": round(closed_bought,2),
            "roi_pct_claimed": round(closed_roi,1) if closed_roi else None,
        },

        "true_cross_ref": {
            "total_bought": round(total_bought,2),
            "total_redeemed": round(total_redeemed,2),
            "total_sold_mid_mkt": round(total_sold,2),
            "net_pnl": round(net_pnl,2),
            "roi_pct_all_cids_including_pending": round(roi_pct,2) if roi_pct is not None else None,
            "roi_pct_resolved_only": round(roi_resolved_pct,2) if roi_resolved_pct is not None else None,
            "cids_entered": len(buys_by_cid),
            "cids_resolved": cids_resolved,
            "cids_won": cids_won,
            "cids_lost": cids_lost,
            "cids_pending": cids_pending,
            "wr_pct_resolved": round(100*cids_won/cids_resolved,1) if cids_resolved else None,
        },
        "top10_cid_concentration_pct_of_bought": round(top10_pct,1),
        "category_breakdown": {k:{kk:round(vv,2) if isinstance(vv,float) else vv for kk,vv in v.items()} for k,v in cat_breakdown.items()},
        "sample_titles": sample_titles,
    }

def main():
    out = {}
    for name, addr in WALLETS:
        print(f"analyzing {name}...")
        out[name] = analyze(name, addr)
    (OUT / "_shadow_wallet_stats.json").write_text(json.dumps(out, indent=2, default=str))
    print(f"wrote {OUT}/_shadow_wallet_stats.json")
    for name, d in out.items():
        print(f"\n=== {name} ({d['addr']}) ===")
        print(f"  buys={d['n_buys']} sells={d['n_sells']} redeems={d['n_redeems']} pending={d['n_positions_open']} value=${d['current_value_usdc']}")
        cats = d["categories"]
        print(f"  categories: {cats}")
        print(f"  avg_buy_price={d['avg_buy_price']} size_mean={d['size_stats_usd'].get('mean')} p90={d['size_stats_usd'].get('p90')}")
        tcr = d["true_cross_ref"]
        print(f"  CLAIMED closed ROI: {d['closed_cherry_pick']['roi_pct_claimed']}% on ${d['closed_cherry_pick']['bought']} (n={d['closed_cherry_pick']['n']})")
        print(f"  TRUE  ROI all  : {tcr['roi_pct_all_cids_including_pending']}% net=${tcr['net_pnl']} bought=${tcr['total_bought']}")
        print(f"  TRUE  ROI resolved-only : {tcr['roi_pct_resolved_only']}%")
        print(f"  WR resolved: {tcr['wr_pct_resolved']}% ({tcr['cids_won']}/{tcr['cids_resolved']}), pending cids={tcr['cids_pending']}")
        for c, cb in sorted(d["category_breakdown"].items(), key=lambda x:-x[1]["bought"])[:6]:
            roi = (cb["pnl"]/cb["bought"]*100) if cb["bought"] else None
            print(f"    {c:25s} cids={cb['n_cids']} resolved={cb['resolved']} won={cb['won']} bought=${cb['bought']} pnl=${cb['pnl']} roi={round(roi,1) if roi is not None else '?'}%")

if __name__ == "__main__":
    main()
