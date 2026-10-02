"""Correct WR inference: REDEEM.usdcSize > 0 means user had a winning position in that conditionId.
For each condition the user redeemed, tally their BUY usd in that cid and the redemption payout."""
import json
from pathlib import Path
from collections import defaultdict

RAW = Path("D:/claude/polybot/research/_raw")
OUT = Path("D:/claude/polybot/research")
NAMES = ["gengar_top1","gengar_top3","gengar_top6","gengar_top7","gengar_top5","gengar_top2","gengar_top4",
         "rank97","rank435","rank89","rank146","lucky","rank450"]

def cat_of(title, slug):
    t = (title or "").lower()
    if "updown" in (slug or ""):
        if "btc" in slug or "bitcoin" in t: return "updown_btc"
        if "eth" in slug or "ethereum" in t: return "updown_eth"
        if "sol" in slug or "solana" in t: return "updown_sol"
        if "xrp" in slug: return "updown_xrp"
        return "updown_other"
    SPORTS = ["nba","nfl","nhl","mlb","ufc","nascar","f1","tennis","soccer","atp","wta","champions","premier","la liga","chiefs","lakers","warriors","mavericks","celtics","knicks","bruins","rangers","vs","ucla","ncaa","raptors","rockets","magic","hawks","jets","heat","mavs","bucks","suns","nets","clippers","thunder","pelicans","pistons","blazers","jazz","timberwolves","spurs","wizards","kings","grizzlies","hornets","cavs","76ers","76ers","sixers","dodgers","yankees","mets","cubs","red sox","giants","braves","astros","cardinals","padres","rangers","angels","tigers","twins","orioles","guardians","rays","pirates","brewers","rockies","marlins","reds","blue jays","white sox","nationals","athletics","diamondbacks","phillies","royals","mariners","vs.","game ","match"]
    if any(k in t for k in SPORTS): return "sports"
    GEO = ["trump","biden","putin","zelensky","ukraine","israel","gaza","iran","china","taiwan","election","president","congress","senate","tariff","sanction","war","cease","nato","russia","north korea"]
    if any(k in t for k in GEO): return "geopolitical"
    ECON = ["fed","rate","cpi","ppi","jobs","unemployment","gdp","inflation","fomc","non-farm","payroll","hike","cut"]
    if any(k in t for k in ECON): return "economic"
    return "other"

def tf_of(slug):
    if "updown-1h" in slug: return "1h"
    if "updown-15m" in slug: return "15m"
    if "updown-5m" in slug: return "5m"
    return "n/a"

out = {}
for name in NAMES:
    acts = json.loads((RAW/name/"activity.json").read_text())
    # BUYs by conditionId
    buys_by_cid = defaultdict(list)
    for a in acts:
        if a.get("type")=="TRADE" and a.get("side")=="BUY":
            buys_by_cid[a.get("conditionId")].append(a)
    # Total redeemed per conditionId
    redeem_by_cid = defaultdict(float)
    for a in acts:
        if a.get("type")=="REDEEM":
            redeem_by_cid[a.get("conditionId")] += a.get("usdcSize") or 0

    # Aggregate per category
    stats = defaultdict(lambda: {
        "n_cids_entered":0,"n_cids_resolved":0,"n_cids_won":0,"n_cids_lost":0,
        "usd_bought":0.0,"usd_redeemed":0.0,"pnl":0.0,
    })
    for cid, buys in buys_by_cid.items():
        cat = cat_of(buys[0].get("title",""), buys[0].get("slug",""))
        tf = tf_of(buys[0].get("slug",""))
        key = f"{cat}/{tf}"
        bought = sum(b.get("usdcSize") or 0 for b in buys)
        redeemed = redeem_by_cid.get(cid, 0)
        s = stats[key]
        s["n_cids_entered"] += 1
        s["usd_bought"] += bought
        # Resolved iff any redeem OR we see a later buy's market past end — but we'll use only explicit redeems
        if cid in redeem_by_cid:
            s["n_cids_resolved"] += 1
            s["usd_redeemed"] += redeemed
            s["pnl"] += (redeemed - bought)
            if redeemed > 0:
                s["n_cids_won"] += 1
            else:
                s["n_cids_lost"] += 1
    for k,v in stats.items():
        v["wr_by_cid_pct"] = round(100*v["n_cids_won"]/v["n_cids_resolved"],1) if v["n_cids_resolved"] else None
        v["roi_pct"] = round(100*v["pnl"]/v["usd_bought"],1) if v["usd_bought"] else None
    out[name] = dict(stats)

(OUT/"phase1_inferred_wr.json").write_text(json.dumps(out, indent=2))
print("wrote phase1_inferred_wr.json")
for name, s in out.items():
    print(f"\n=== {name} ===")
    for k,v in sorted(s.items(), key=lambda x:-x[1]["n_cids_entered"])[:8]:
        if v["n_cids_resolved"] and v["n_cids_resolved"] >= 3:
            print(f"  {k:28s} cids={v['n_cids_entered']:>4} resolved={v['n_cids_resolved']:>4} "
                  f"wr={v['wr_by_cid_pct']}% bought=${v['usd_bought']:.0f} redeemed=${v['usd_redeemed']:.0f} pnl=${v['pnl']:.0f} roi={v['roi_pct']}%")
