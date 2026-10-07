"""Read-only falsification of the observable MIBR Perps core.

Historical order-book snapshots are unavailable, so imbalance/spread/funding
filters are deliberately NOT approximated.  A positive result would only
justify collecting them; a negative result rejects the candidate early.
"""
from __future__ import annotations
import asyncio, json, math
from datetime import datetime, timezone, timedelta
from pathlib import Path
import numpy as np
import pandas as pd
from polymarket import AsyncPublicClient

ASSETS = {"BTC-USD": 6, "GOLD-USD": 2}
DAYS, COST, SEED = 45, 0.0013, 20261007  # 0.045% taker + 0.02% slippage each side

async def fetch(iid: int) -> pd.DataFrame:
    end=datetime.now(timezone.utc); start=end-timedelta(days=DAYS); rows=[]
    async with AsyncPublicClient() as c:
        async for page in c.list_perps_candles(instrument_id=iid, interval="15m", start=start, end=end):
            rows += [{"ts":x.timestamp,"open":float(x.open),"high":float(x.high),"low":float(x.low),"close":float(x.close),"volume":float(x.volume)} for x in page.items]
    return pd.DataFrame(rows).drop_duplicates("ts").sort_values("ts").reset_index(drop=True)

def prep(x: pd.DataFrame) -> pd.DataFrame:
    x=x.copy(); pc=x.close.shift(); tr=pd.concat([x.high-x.low,(x.high-pc).abs(),(x.low-pc).abs()],axis=1).max(axis=1)
    x["atr"]=tr.ewm(alpha=1/14,adjust=False).mean(); x["ema20"]=x.close.ewm(span=20,adjust=False).mean(); x["ema80"]=x.close.ewm(span=80,adjust=False).mean()
    x["hi20"]=x.high.shift(1).rolling(20).max(); x["lo20"]=x.low.shift(1).rolling(20).min()
    x["ret"]=x.close.pct_change(); x["rv15"]=x.ret.rolling(15).std(); x["rv_low"]=x.rv15.shift(1).rolling(1920,min_periods=300).quantile(.35); x["rv_high"]=x.rv15.shift(1).rolling(1920,min_periods=300).quantile(.85); x["rv_spike"]=x.rv15.shift(1).rolling(1920,min_periods=300).quantile(.95)
    x["spike_lock"]= (x.rv15 > x.rv_spike).rolling(3,min_periods=1).max().shift(1).fillna(0).astype(bool)
    return x

def trades(x: pd.DataFrame, a:int,b:int) -> list[float]:
    out=[]; i=max(a,2020)
    while i<min(b-26,len(x)-26):
        r=x.iloc[i]; direction=0
        goodvol=pd.notna(r.rv_low) and r.rv_low<=r.rv15<=r.rv_high and not r.spike_lock
        if goodvol and r.close>r.hi20 and r.ema20>r.ema80 and (r.close-x.open.iat[i])>=.35*r.atr: direction=1
        if goodvol and r.close<r.lo20 and r.ema20<r.ema80 and (x.open.iat[i]-r.close)>=.35*r.atr: direction=-1
        if not direction: i+=1; continue
        entry=x.open.iat[i+1]; stop=entry-direction*1.5*r.atr; target=entry+direction*3*r.atr; exitp=x.close.iat[i+25]; exit_i=i+25
        for j in range(i+1,i+26):
            z=x.iloc[j]; hs=(z.low<=stop) if direction==1 else (z.high>=stop); ht=(z.high>=target) if direction==1 else (z.low<=target)
            if hs: exitp=stop; exit_i=j; break
            if ht: exitp=target; exit_i=j; break
        out.append(direction*(exitp/entry-1)-COST); i=exit_i+1
    return out

def summary(r:list[float])->dict:
    if not r:return {"n":0,"ev":0,"pf":0,"t":0,"return_pct":0}
    q=np.array(r); win=q[q>0].sum(); loss=-q[q<=0].sum(); t=q.mean()/(q.std(ddof=1)/math.sqrt(len(q))) if len(q)>1 and q.std(ddof=1)>0 else 0
    return {"n":len(q),"ev":round(float(q.mean()*100),4),"pf":round(float(win/loss),3) if loss else None,"t":round(float(t),3),"return_pct":round(float((np.prod(1+q)-1)*100),4),"wr":round(float((q>0).mean()),4)}

def mc(r:list[float])->dict:
    if len(r)<2:return {"paths":0,"note":"insufficient trades"}
    q=np.array(r); d=np.random.default_rng(SEED).choice(q,(10000,len(q)),replace=True); f=np.prod(1+d,axis=1)-1
    return {"paths":10000,"p_positive":round(float((f>0).mean()),4),"median_pct":round(float(np.median(f)*100),4),"p05_pct":round(float(np.quantile(f,.05)*100),4)}

async def main():
    res={"method":"MIBR observable core only; no historical book, spread, or funding gate","cost_round_trip":COST,"assets":{}}
    for name,iid in ASSETS.items():
        x=prep(await fetch(iid)); cut=int(len(x)*.7); tr=trades(x,0,cut); te=trades(x,cut,len(x)); res["assets"][name]={"bars":len(x),"train":summary(tr),"oos":summary(te),"monte_carlo_oos":mc(te)}
    Path("research/mibr_native_skeleton_results.json").write_text(json.dumps(res,indent=2),encoding="utf-8"); print(json.dumps(res,indent=2))
if __name__=="__main__":asyncio.run(main())
