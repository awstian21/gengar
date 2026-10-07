"""Exploratory, long-only BTC trend test with a final untouched block."""
from __future__ import annotations
import json, math
from pathlib import Path
import numpy as np
import pandas as pd

DATA=Path(r'C:\Users\Usuario\Documents\Codex\2026-08-26\x20\data\cache\aster_BTCUSDT_60m.csv.gz')
OUT=Path('research/btc_long_only_4h_trend_results.json'); COST=.0013
RRS=(1.5,2.0,3.0); HOLDS=(24,42); LOOKBACKS=(20,40)

def stat(v):
 if not v:return {'n':0,'pf':0,'ev_pct':0,'t':0,'compound_pct':0}
 q=np.array(v); w=q[q>0].sum(); l=-q[q<=0].sum(); t=q.mean()/(q.std(ddof=1)/math.sqrt(len(q))) if q.std(ddof=1) else 0
 return {'n':len(q),'pf':round(float(w/l),3) if l else None,'ev_pct':round(float(q.mean()*100),4),'t':round(float(t),3),'compound_pct':round(float((np.prod(1+q)-1)*100),4)}

def run(x,a,b,lookback,rr,hold):
 out=[]; i=max(a,230)
 while i<min(b-hold-1,len(x)-hold-1):
  r=x.iloc[i]
  # Long only: broad bullish regime and a new N-bar high. No short exposure.
  if not(r.close>r.ema200 and r.ema50>r.ema200 and r.close>r.high_n): i+=1; continue
  entry=x.open.iat[i+1]; stop=entry-2*r.atr; target=entry+rr*2*r.atr; px=x.close.iat[i+hold]; exit_i=i+hold
  for j in range(i+1,i+hold+1):
   z=x.iloc[j]
   if z.low<=stop: px=stop; exit_i=j; break
   if z.high>=target: px=target; exit_i=j; break
  out.append(px/entry-1-COST); i=exit_i+1
 return out

def main():
 raw=pd.read_csv(DATA); raw['ts']=pd.to_datetime(raw.open_time,unit='ms',utc=True).dt.tz_convert(None).set_axis(raw.index)
 x=raw.set_index('ts').resample('4h').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last')).dropna().reset_index()
 pc=x.close.shift(); tr=pd.concat([x.high-x.low,(x.high-pc).abs(),(x.low-pc).abs()],axis=1).max(axis=1); x['atr']=tr.ewm(alpha=1/14,adjust=False).mean(); x['ema50']=x.close.ewm(span=50,adjust=False).mean(); x['ema200']=x.close.ewm(span=200,adjust=False).mean()
 e1=int(len(x)*.6); e2=int(len(x)*.8); rows=[]
 for lb in LOOKBACKS:
  x['high_n']=x.high.shift().rolling(lb).max()
  for rr in RRS:
   for hold in HOLDS:
    tr=stat(run(x,0,e1,lb,rr,hold)); va=stat(run(x,e1,e2,lb,rr,hold)); te=stat(run(x,e2,len(x),lb,rr,hold))
    rows.append({'lookback_4h':lb,'rr':rr,'hold_4h':hold,'train':tr,'validation':va,'test':te,'eligible_pre_test':tr['n']>=20 and va['n']>=10 and tr['pf']>1.1 and va['pf']>1.1 and tr['ev_pct']>0 and va['ev_pct']>0})
 result={'source':'Aster BTCUSDT 1h aggregated to 4h external proxy','cost_round_trip':COST,'rule':'long only: close>EMA200, EMA50>EMA200, N-bar breakout, stop 2 ATR','selection':'train+validation only; final 20 percent reserved','rows':rows}
 OUT.write_text(json.dumps(result,indent=2)); print(json.dumps(result,indent=2))
if __name__=='__main__':main()
