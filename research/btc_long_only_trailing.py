"""Long-only BTC breakout with a trailing ATR exit; final test remains untouched."""
from __future__ import annotations
import json, math
from pathlib import Path
import numpy as np
import pandas as pd
DATA=Path(r'C:\Users\Usuario\Documents\Codex\2026-08-26\x20\data\cache\aster_BTCUSDT_60m.csv.gz'); OUT=Path('research/btc_long_only_trailing_results.json'); COST=.0013
MULTS=(2.5,3.0,4.0); LOOKBACKS=(20,40); MAX_HOLD=180 # 30 days of 4h bars

def stat(v):
 if not v:return {'n':0,'pf':0,'ev_pct':0,'t':0,'compound_pct':0}
 q=np.array(v); w=q[q>0].sum(); l=-q[q<=0].sum(); t=q.mean()/(q.std(ddof=1)/math.sqrt(len(q))) if q.std(ddof=1) else 0
 return {'n':len(q),'pf':round(float(w/l),3) if l else None,'ev_pct':round(float(q.mean()*100),4),'t':round(float(t),3),'compound_pct':round(float((np.prod(1+q)-1)*100),4)}
def run(x,a,b,lb,mult):
 out=[]; i=max(a,230)
 while i<min(b-MAX_HOLD-1,len(x)-MAX_HOLD-1):
  r=x.iloc[i]
  if not(r.close>r.ema200 and r.ema50>r.ema200 and r.close>r.high_n): i+=1; continue
  entry=x.open.iat[i+1]; high=entry; px=x.close.iat[min(i+MAX_HOLD,b-1)]; exit_i=min(i+MAX_HOLD,b-1)
  for j in range(i+1,min(i+MAX_HOLD+1,b)):
   z=x.iloc[j]; high=max(high,z.high); stop=high-mult*z.atr
   if z.low<=stop: px=stop; exit_i=j; break
  out.append(px/entry-1-COST); i=exit_i+1
 return out
def main():
 raw=pd.read_csv(DATA); raw['ts']=pd.to_datetime(raw.open_time,unit='ms',utc=True).dt.tz_convert(None).set_axis(raw.index)
 x=raw.set_index('ts').resample('4h').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last')).dropna().reset_index(); pc=x.close.shift(); tr=pd.concat([x.high-x.low,(x.high-pc).abs(),(x.low-pc).abs()],axis=1).max(axis=1); x['atr']=tr.ewm(alpha=1/14,adjust=False).mean(); x['ema50']=x.close.ewm(span=50,adjust=False).mean(); x['ema200']=x.close.ewm(span=200,adjust=False).mean(); e1=int(len(x)*.6); e2=int(len(x)*.8); rows=[]
 for lb in LOOKBACKS:
  x['high_n']=x.high.shift().rolling(lb).max()
  for mult in MULTS:
   tr=stat(run(x,0,e1,lb,mult)); va=stat(run(x,e1,e2,lb,mult)); te=stat(run(x,e2,len(x),lb,mult)); rows.append({'lookback_4h':lb,'trailing_atr':mult,'train':tr,'validation':va,'test':te,'eligible_pre_test':tr['n']>=15 and va['n']>=8 and tr['pf']>1.1 and va['pf']>1.1 and tr['ev_pct']>0 and va['ev_pct']>0})
 result={'source':'Aster BTCUSDT 1h aggregated to 4h external proxy','cost_round_trip':COST,'rule':'long only broad EMA trend + N-bar breakout; Chandelier trailing stop; 30d maximum hold','selection':'train+validation only; final 20 percent reserved','rows':rows}; OUT.write_text(json.dumps(result,indent=2)); print(json.dumps(result,indent=2))
if __name__=='__main__':main()
