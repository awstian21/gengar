"""Pre-registered RR sweep for a BTC hourly trend-pullback proxy.

The final chronological block is never used to select RR. This is research
only; it cannot submit orders or read credentials.
"""
from __future__ import annotations
import json, math
from pathlib import Path
import numpy as np
import pandas as pd

DATA=Path(r'C:\Users\Usuario\Documents\Codex\2026-08-26\x20\data\cache\aster_BTCUSDT_60m.csv.gz')
OUT=Path('research/trend_pullback_rr_sweep_results.json')
COST=.0013; WARMUP=600; MAX_HOLD=12
RRS=(1.0,1.25,1.5,2.0,2.5,3.0)

def prep(x):
 x=x.copy(); prev=x.close.shift(); tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
 x['atr']=tr.ewm(alpha=1/14,adjust=False).mean(); x['ema20']=x.close.ewm(span=20,adjust=False).mean(); x['ema80']=x.close.ewm(span=80,adjust=False).mean()
 x['slope']=x.ema20-x.ema20.shift(8); return x

def run(x,a,b,rr):
 out=[]; i=max(a,WARMUP)
 while i<min(b-MAX_HOLD-1,len(x)-MAX_HOLD-1):
  r=x.iloc[i]; side=0
  # A pullback must touch/reclaim EMA20 within a confirmed, positively sloped trend.
  if r.ema20>r.ema80 and r.slope>0 and r.low<=r.ema20 and r.close>r.ema20: side=1
  elif r.ema20<r.ema80 and r.slope<0 and r.high>=r.ema20 and r.close<r.ema20: side=-1
  if not side or not np.isfinite(r.atr): i+=1; continue
  entry=x.open.iat[i+1]; stop=entry-side*1.25*r.atr; target=entry+side*rr*1.25*r.atr
  px=x.close.iat[i+MAX_HOLD]; exit_i=i+MAX_HOLD
  for j in range(i+1,i+MAX_HOLD+1):
   z=x.iloc[j]; stop_hit=(z.low<=stop) if side==1 else (z.high>=stop); target_hit=(z.high>=target) if side==1 else (z.low<=target)
   if stop_hit: px=stop; exit_i=j; break
   if target_hit: px=target; exit_i=j; break
  out.append(side*(px/entry-1)-COST); i=exit_i+1
 return out

def stat(v):
 if not v:return {'n':0,'pf':0,'ev_pct':0,'t':0,'compound_pct':0}
 q=np.array(v); pos=q[q>0].sum(); neg=-q[q<=0].sum(); t=q.mean()/(q.std(ddof=1)/math.sqrt(len(q))) if len(q)>1 and q.std(ddof=1)>0 else 0
 return {'n':len(q),'pf':round(float(pos/neg),3) if neg else None,'ev_pct':round(float(q.mean()*100),4),'t':round(float(t),3),'wr':round(float((q>0).mean()),4),'compound_pct':round(float((np.prod(1+q)-1)*100),4)}

def main():
 raw=pd.read_csv(DATA); raw['ts']=pd.to_datetime(raw.open_time,unit='ms',utc=True); x=prep(raw[['ts','open','high','low','close']])
 # Fixed chronological blocks: selection=train+validation, test=last 20%.
 e1=int(len(x)*.6); e2=int(len(x)*.8); rows=[]
 for rr in RRS:
  train=stat(run(x,0,e1,rr)); val=stat(run(x,e1,e2,rr)); test=stat(run(x,e2,len(x),rr))
  # Predefined selection criterion excluding the test block.
  eligible=train['n']>=100 and val['n']>=30 and train['ev_pct']>0 and val['ev_pct']>0 and train['pf']>1.10 and val['pf']>1.10
  rows.append({'rr':rr,'train':train,'validation':val,'test':test,'eligible_pre_test':eligible})
 result={'source':'Aster BTCUSDT 1h external proxy','range':[x.ts.iat[0].isoformat(),x.ts.iat[-1].isoformat()],'cost_round_trip':COST,'rule':'EMA20/80 trend + EMA20 pullback/reclaim; 1.25 ATR stop; 12h max hold','selection':'train and validation only; final test untouched','rr_results':rows}
 OUT.write_text(json.dumps(result,indent=2)); print(json.dumps(result,indent=2))
if __name__=='__main__':main()
