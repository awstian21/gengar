"""Fixed-rule MIBR test on the full external XAUUSDT hourly history.

This is a robustness proxy, not a claim about Polymarket Perps execution.  The
15-minute candidate is mapped to the same clock horizon: 20-hour breakout,
20/80-hour EMAs, 15-hour realised-volatility measure, 20-day causal volatility
percentiles, and a 6-hour maximum hold (24 * 15m).
"""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
import numpy as np
import pandas as pd

OUT=Path("research/mibr_external_hourly_results.json")
COST=.0013; SEED=20261007; WARMUP=600; HOLD=6

def prepare(x):
    x=x.copy(); p=x.close.shift()
    tr=pd.concat([x.high-x.low,(x.high-p).abs(),(x.low-p).abs()],axis=1).max(axis=1)
    x['atr']=tr.ewm(alpha=1/14,adjust=False).mean()
    x['ema20']=x.close.ewm(span=20,adjust=False).mean(); x['ema80']=x.close.ewm(span=80,adjust=False).mean()
    x['hi20']=x.high.shift().rolling(20).max(); x['lo20']=x.low.shift().rolling(20).min()
    x['ret']=x.close.pct_change(); x['rv15']=x.ret.rolling(15).std()
    # 20 days x 24 hourly bars. All thresholds are shifted, so causal.
    base=x.rv15.shift(1).rolling(480,min_periods=300)
    x['rv_low']=base.quantile(.35); x['rv_high']=base.quantile(.85); x['rv_spike']=base.quantile(.95)
    x['spike_lock']=(x.rv15>x.rv_spike).rolling(2,min_periods=1).max().shift(1).fillna(0).astype(bool)
    return x

def run(x,a,b):
    out=[]; i=max(a,WARMUP)
    while i<min(b-HOLD-1,len(x)-HOLD-1):
        r=x.iloc[i]; side=0
        valid=pd.notna(r.rv_low) and r.rv_low<=r.rv15<=r.rv_high and not r.spike_lock
        impulse=(r.close-x.open.iat[i])
        if valid and r.close>r.hi20 and r.ema20>r.ema80 and impulse>=.35*r.atr: side=1
        elif valid and r.close<r.lo20 and r.ema20<r.ema80 and -impulse>=.35*r.atr: side=-1
        if not side: i+=1; continue
        entry=x.open.iat[i+1]; stop=entry-side*1.5*r.atr; target=entry+side*3*r.atr
        exitp=x.close.iat[i+HOLD]; exit_i=i+HOLD
        for j in range(i+1,i+HOLD+1):
            z=x.iloc[j]; hit_stop=(z.low<=stop) if side==1 else (z.high>=stop)
            hit_target=(z.high>=target) if side==1 else (z.low<=target)
            if hit_stop: exitp=stop; exit_i=j; break
            if hit_target: exitp=target; exit_i=j; break
        out.append(side*(exitp/entry-1)-COST); i=exit_i+1
    return out

def stats(v):
    if not v:return {'n':0}
    q=np.array(v); w=q[q>0].sum(); l=-q[q<=0].sum()
    t=q.mean()/(q.std(ddof=1)/math.sqrt(len(q))) if len(q)>1 and q.std(ddof=1)>0 else 0
    return {'n':len(q),'ev_pct':round(float(q.mean()*100),4),'pf':round(float(w/l),3) if l else None,'t':round(float(t),3),'wr':round(float((q>0).mean()),4),'compound_pct':round(float((np.prod(1+q)-1)*100),4)}

def mc(v):
    if len(v)<2:return {'paths':0}
    q=np.array(v); paths=np.random.default_rng(SEED).choice(q,(10000,len(q)),replace=True)
    f=np.prod(1+paths,axis=1)-1
    return {'paths':10000,'p_positive':round(float((f>0).mean()),4),'median_pct':round(float(np.median(f)*100),4),'p05_pct':round(float(np.quantile(f,.05)*100),4)}

def main(data: Path, label='external hourly proxy', output_path=OUT):
    raw=pd.read_csv(data); raw['ts']=pd.to_datetime(raw.open_time,unit='ms',utc=True)
    x=prepare(raw[['ts','open','high','low','close','volume']])
    # Three untouched chronological OOS segments. Indicator history remains causal.
    usable=len(x)-WARMUP; edges=[WARMUP,WARMUP+usable//3,WARMUP+2*usable//3,len(x)]
    folds=[]; all_oos=[]
    for n,(a,b) in enumerate(zip(edges[:-1],edges[1:]),1):
        r=run(x,a,b); all_oos.extend(r); folds.append({'fold':n,'start':x.ts.iat[a].isoformat(),'end':x.ts.iat[b-1].isoformat(),'result':stats(r),'monte_carlo':mc(r)})
    out={'source':label,'range':[x.ts.iat[0].isoformat(),x.ts.iat[-1].isoformat()],'bars':len(x),'rule':'fixed MIBR observable price core, mapped from 15m to equivalent 1h clock horizon','cost_round_trip':COST,'folds':folds,'pooled_oos':stats(all_oos),'pooled_monte_carlo':mc(all_oos)}
    Path(output_path).write_text(json.dumps(out,indent=2),encoding='utf8'); print(json.dumps(out,indent=2))
if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--data',type=Path,required=True); ap.add_argument('--label',default='external hourly proxy'); ap.add_argument('--out',type=Path,default=OUT); z=ap.parse_args(); main(z.data,z.label,z.out)
