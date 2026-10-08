"""Regime-first validation for BTC research.

Classifies a closed 1h bar using only preceding/current data, then measures the
next six-hour return by state across chronological train/validation/test blocks.
This module does not emit a trading signal or import execution code.
"""
from __future__ import annotations
import gzip,json,math
from pathlib import Path
import numpy as np
import pandas as pd

DATA=Path('data/btcusdt_15m_binance_full.json.gz'); OUT=Path('research/regime_first_validation_results.json')
HMA_PERIOD=55; FORWARD_HOURS=6

def wma(x,p):
 w=np.arange(1,p+1,dtype=float); return x.rolling(p).apply(lambda z:float(np.dot(z,w)/w.sum()),raw=True)
def hma(x,p): return wma(2*wma(x,p//2)-wma(x,p),int(np.sqrt(p)))
def describe(x):
 if len(x)<20:return {'n':len(x),'mean_forward_pct':None,'t':None,'positive_rate':None}
 m=x.forward.mean(); s=x.forward.std(ddof=1); t=m/(s/math.sqrt(len(x))) if s else 0
 return {'n':len(x),'mean_forward_pct':round(float(m*100),4),'t':round(float(t),3),'positive_rate':round(float((x.forward>0).mean()),4)}
def main():
 with gzip.open(DATA,'rt') as f: raw=json.load(f)
 x=pd.DataFrame(raw,columns=['open_time','open','high','low','close','volume','close_time','qv','trades','tb','tq','ignore']); x['ts']=pd.to_datetime(x.open_time,unit='ms',utc=True).dt.tz_convert(None); x[['open','high','low','close']]=x[['open','high','low','close']].astype(float)
 one=x.set_index('ts').resample('1h').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last')).dropna(); four=one.resample('4h').agg(close=('close','last')).dropna()
 one['hma1']=hma(one.close,HMA_PERIOD); four['hma4']=hma(four.close,HMA_PERIOD); four['slope4']=four.hma4-four.hma4.shift(4); one['hma4']=four.hma4.reindex(one.index,method='ffill'); one['slope4']=four.slope4.reindex(one.index,method='ffill')
 ret=one.close.pct_change(); one['rv']=ret.rolling(24).std(); one['rv_p95']=one.rv.shift(1).rolling(720,min_periods=240).quantile(.95); one['eff']=one.close.diff(12).abs()/one.close.diff().abs().rolling(12).sum(); one['slope1']=one.hma1-one.hma1.shift(4); one['forward']=one.close.shift(-FORWARD_HOURS)/one.close-1
 # Fixed causal definition. Hazard takes priority and blocks all strategies.
 one['regime']='range'; one.loc[one.rv>one.rv_p95,'regime']='hazard'
 up=(one.close>one.hma4)&(one.slope4>0)&(one.slope1>0); down=(one.close<one.hma4)&(one.slope4<0)&(one.slope1<0)
 one.loc[(one.regime!='hazard')&up&(one.eff>=.45),'regime']='expansion_up'; one.loc[(one.regime!='hazard')&down&(one.eff>=.45),'regime']='expansion_down'
 one.loc[(one.regime!='hazard')&up&(one.eff<.45),'regime']='trend_up'; one.loc[(one.regime!='hazard')&down&(one.eff<.45),'regime']='trend_down'
 one=one.dropna().reset_index(); a=int(len(one)*.6); b=int(len(one)*.8); parts={'train':one.iloc[:a],'validation':one.iloc[a:b],'test':one.iloc[b:]}; labels=['range','hazard','trend_up','trend_down','expansion_up','expansion_down']; report={}
 for label in labels: report[label]={name:describe(part[part.regime==label]) for name,part in parts.items()}
 # A directional state is only admissible if its expected direction matches in every block.
 admissible={
  'long_trend':all(report[k][p]['n']>=20 and report[k][p]['mean_forward_pct'] is not None and report[k][p]['mean_forward_pct']>0 for k in ('trend_up','expansion_up') for p in parts),
  'short_trend':all(report[k][p]['n']>=20 and report[k][p]['mean_forward_pct'] is not None and report[k][p]['mean_forward_pct']<0 for k in ('trend_down','expansion_down') for p in parts),
  'range_reversion':False,
 }
 out={'source':'Binance BTCUSDT 15m reaggregated to 1h/4h proxy','horizon_hours':FORWARD_HOURS,'definition':'HMA55 4h/1h direction, 12h efficiency, causal 30d RV p95 hazard gate','splits':{k:[v.ts.iloc[0].isoformat(),v.ts.iloc[-1].isoformat()] for k,v in parts.items()},'states':report,'strategy_admissibility':admissible}; OUT.write_text(json.dumps(out,indent=2)); print(json.dumps(out,indent=2))
if __name__=='__main__':main()
