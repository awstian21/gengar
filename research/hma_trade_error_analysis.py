"""Trade-level error analysis for the HMA regime candidates (research only)."""
from __future__ import annotations
import gzip,json
from pathlib import Path
import numpy as np
import pandas as pd
DATA=Path('data/btcusdt_15m_binance_full.json.gz'); OUT=Path('research/hma_trade_error_analysis.json'); CSV=Path('research/hma_trade_error_ledger.csv')
COST=.0013; HMA=55; STOP=1.25; RR=1.5; HOLD=6

def wma(x,p):
 w=np.arange(1,p+1,dtype=float); return x.rolling(p).apply(lambda z:float(np.dot(z,w)/w.sum()),raw=True)
def hma(x,p): return wma(2*wma(x,p//2)-wma(x,p),int(np.sqrt(p)))
def prepare():
 with gzip.open(DATA,'rt') as f: raw=json.load(f)
 x=pd.DataFrame(raw,columns=['open_time','open','high','low','close','volume','close_time','qv','trades','tb','tq','ignore']); x['ts']=pd.to_datetime(x.open_time,unit='ms',utc=True).dt.tz_convert(None); x[['open','high','low','close']]=x[['open','high','low','close']].astype(float)
 one=x.set_index('ts').resample('1h').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last')).dropna(); four=one.resample('4h').agg(close=('close','last')).dropna(); one['hma1']=hma(one.close,HMA); four['hma4']=hma(four.close,HMA); four['s4']=four.hma4-four.hma4.shift(4); one['hma4']=four.hma4.reindex(one.index,method='ffill'); one['s4']=four.s4.reindex(one.index,method='ffill'); one['s1']=one.hma1-one.hma1.shift(4); one['eff']=one.close.diff(12).abs()/one.close.diff().abs().rolling(12).sum(); one['rv']=one.close.pct_change().rolling(24).std(); one['rv95']=one.rv.shift().rolling(720,min_periods=240).quantile(.95); one=one.dropna().reset_index(); n=len(one); one['split']=np.where(one.index<int(n*.6),'train',np.where(one.index<int(n*.8),'validation','test'))
 one['entry_state']=np.select([one.rv>one.rv95,(one.s4>0)&(one.s1>0)&(one.eff>=.45),(one.s4<0)&(one.s1<0)&(one.eff>=.45),(one.s4>0)&(one.s1>0),(one.s4<0)&(one.s1<0)],['hazard','expansion_up','expansion_down','trend_up','trend_down'],default='range')
 return one
def trades(x,side):
 rows=[]; i=260
 while i<len(x)-HOLD-1:
  r=x.iloc[i]; regime=(r.s4>0 and r.close>r.hma4) if side==1 else (r.s4<0 and r.close<r.hma4); timing=(r.s1>0 and r.low<=r.hma1 and r.close>r.hma1) if side==1 else (r.s1<0 and r.high>=r.hma1 and r.close<r.hma1)
  if not(regime and timing): i+=1; continue
  entry=x.open.iat[i+1]; stop=entry-side*STOP*r.atr if 'atr' in x else None
  # ATR recomputed locally from existing expanded series below.
  stop=entry-side*STOP*r.atr; target=entry+side*RR*STOP*r.atr; exit_i=i+HOLD; exitp=x.close.iat[exit_i]; reason='time'; path=x.iloc[i+1:exit_i+1]
  for j in range(i+1,exit_i+1):
   z=x.iloc[j]; hs=(z.low<=stop) if side==1 else (z.high>=stop); ht=(z.high>=target) if side==1 else (z.low<=target)
   if hs: exit_i=j; exitp=stop; reason='stop'; break
   if ht: exit_i=j; exitp=target; reason='target'; break
  observed=x.iloc[i+1:exit_i+1]; mae=(observed.low.min()/entry-1) if side==1 else (entry/observed.high.max()-1); mfe=(observed.high.max()/entry-1) if side==1 else (entry/observed.low.min()-1); gross=side*(exitp/entry-1); net=gross-COST
  error='target_captured' if reason=='target' else ('stop_out' if reason=='stop' else ('cost_dominated' if gross>0 and net<=0 else 'no_follow_through'))
  rows.append({'side':'long' if side==1 else 'short','entry_time':r.ts.isoformat(),'split':r.split,'entry_state':r.entry_state,'exit_reason':reason,'error_class':error,'gross_pct':gross*100,'net_pct':net*100,'mae_pct':mae*100,'mfe_pct':mfe*100,'bars_held':exit_i-i,'efficiency':r.eff,'rv':r.rv}); i=exit_i+1
 return rows
def main():
 x=prepare(); pc=x.close.shift(); tr=pd.concat([x.high-x.low,(x.high-pc).abs(),(x.low-pc).abs()],axis=1).max(axis=1); x['atr']=tr.ewm(alpha=1/14,adjust=False).mean(); ledger=pd.DataFrame(trades(x,1)+trades(x,-1)); ledger.to_csv(CSV,index=False)
 def group(cols):
  y=ledger.groupby(cols,dropna=False).agg(n=('net_pct','size'),net_ev_pct=('net_pct','mean'),gross_ev_pct=('gross_pct','mean'),win_rate=('net_pct',lambda s:(s>0).mean()),mae_pct=('mae_pct','mean'),mfe_pct=('mfe_pct','mean')).reset_index(); return y.round(4).to_dict(orient='records')
 out={'method':'HMA regime 4h + HMA pullback 1h, RR1.5, 6h maximum, 13bp round-trip cost','trades':len(ledger),'by_side_split':group(['side','split']),'by_error':group(['side','split','error_class']),'by_state':group(['side','split','entry_state'])}; OUT.write_text(json.dumps(out,indent=2)); print(json.dumps(out,indent=2))
if __name__=='__main__':main()
