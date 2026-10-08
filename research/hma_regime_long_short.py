"""Regime-separated long/short HMA pullback research for BTC Perps proxy.

Long and short are measured as independent strategies.  The 4h HMA defines
regime; the 1h HMA pullback defines timing.  The final block is untouched.
"""
from __future__ import annotations
import gzip,json,math
from pathlib import Path
import numpy as np
import pandas as pd

DATA=Path('data/btcusdt_15m_binance_full.json.gz'); OUT=Path('research/hma_regime_long_short_results.json')
COST=.0013; HMA_PERIOD=55; STOP_ATR=1.25; RRS=(1.5,2.0); HOLDS=(6,12)

def wma(x,p):
 w=np.arange(1,p+1,dtype=float); return x.rolling(p).apply(lambda z:float(np.dot(z,w)/w.sum()),raw=True)
def hma(x,p): return wma(2*wma(x,p//2)-wma(x,p),int(np.sqrt(p)))
def stats(v):
 if not v:return {'n':0,'pf':0,'ev_pct':0,'t':0,'compound_pct':0}
 q=np.array(v); pos=q[q>0].sum(); neg=-q[q<=0].sum(); t=q.mean()/(q.std(ddof=1)/math.sqrt(len(q))) if q.std(ddof=1)>0 else 0
 return {'n':len(q),'pf':round(float(pos/neg),3) if neg else None,'ev_pct':round(float(q.mean()*100),4),'t':round(float(t),3),'wr':round(float((q>0).mean()),4),'compound_pct':round(float((np.prod(1+q)-1)*100),4)}
def execute(x,a,b,side,rr,hold):
 out=[]; i=max(a,260)
 while i<min(b-hold-1,len(x)-hold-1):
  r=x.iloc[i]
  regime=(r.hma4_slope>0 and r.close>r.hma4) if side==1 else (r.hma4_slope<0 and r.close<r.hma4)
  timing=(r.hma1_slope>0 and r.low<=r.hma1 and r.close>r.hma1) if side==1 else (r.hma1_slope<0 and r.high>=r.hma1 and r.close<r.hma1)
  if not(regime and timing): i+=1; continue
  entry=x.open.iat[i+1]; stop=entry-side*STOP_ATR*r.atr; target=entry+side*rr*STOP_ATR*r.atr; px=x.close.iat[i+hold]; exit_i=i+hold
  for j in range(i+1,i+hold+1):
   z=x.iloc[j]; stop_hit=(z.low<=stop) if side==1 else (z.high>=stop); target_hit=(z.high>=target) if side==1 else (z.low<=target)
   if stop_hit: px=stop; exit_i=j; break
   if target_hit: px=target; exit_i=j; break
  out.append(side*(px/entry-1)-COST); i=exit_i+1
 return out
def main():
 with gzip.open(DATA,'rt') as f: raw=json.load(f)
 x=pd.DataFrame(raw,columns=['open_time','open','high','low','close','volume','close_time','quote_volume','trades','tb','tq','ignore']); x['ts']=pd.to_datetime(x.open_time,unit='ms',utc=True).dt.tz_convert(None); x[['open','high','low','close']]=x[['open','high','low','close']].astype(float)
 one=x.set_index('ts').resample('1h').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last')).dropna(); four=one.resample('4h').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last')).dropna()
 one['hma1']=hma(one.close,HMA_PERIOD); four['hma4']=hma(four.close,HMA_PERIOD); four['hma4_slope']=four.hma4-four.hma4.shift(4); one['hma4']=four.hma4.reindex(one.index,method='ffill'); one['hma4_slope']=four.hma4_slope.reindex(one.index,method='ffill'); one['hma1_slope']=one.hma1-one.hma1.shift(4); pc=one.close.shift(); tr=pd.concat([one.high-one.low,(one.high-pc).abs(),(one.low-pc).abs()],axis=1).max(axis=1); one['atr']=tr.ewm(alpha=1/14,adjust=False).mean(); x=one.dropna().reset_index()
 a=int(len(x)*.6); b=int(len(x)*.8); rows=[]
 for name,side in [('long_only',1),('short_only',-1)]:
  for rr in RRS:
   for hold in HOLDS:
    tr=stats(execute(x,0,a,side,rr,hold)); va=stats(execute(x,a,b,side,rr,hold)); te=stats(execute(x,b,len(x),side,rr,hold)); eligible=tr['n']>=30 and va['n']>=15 and tr['pf']>1.1 and va['pf']>1.1 and tr['ev_pct']>0 and va['ev_pct']>0
    rows.append({'strategy':name,'rr':rr,'max_hold_hours':hold,'train':tr,'validation':va,'test':te,'eligible_pre_test':eligible})
 out={'source':'Binance BTCUSDT 15m resampled 1h/4h external proxy','period':[x.ts.iat[0].isoformat(),x.ts.iat[-1].isoformat()],'rule':'4h HMA55 regime and 1h HMA55 pullback/reclaim, isolated long/short books','cost_round_trip':COST,'selection':'train+validation only; test final untouched','rows':rows}; OUT.write_text(json.dumps(out,indent=2)); print(json.dumps(out,indent=2))
if __name__=='__main__':main()
