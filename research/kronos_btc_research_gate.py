"""Kronos BTC research gate, isolated from Gengar execution.

It produces forecast distributions from external BTC OHLCV and reports
calibration plus net directional expectancy. It never imports bot execution,
credentials, or order code.
"""
from __future__ import annotations
import argparse, gzip, json, sys
from pathlib import Path
import numpy as np
import pandas as pd

DEFAULT_DATA=Path('data/btcusdt_15m_binance_full.json.gz')
HMA_PERIOD=55
COST=0.0013
FORECAST_HURDLE=1.5*COST

def load_rows(path: Path) -> pd.DataFrame:
    with gzip.open(path,'rt',encoding='utf8') as f: raw=json.load(f)
    # Binance kline archives are arrays; named OHLCV rows are also accepted.
    if raw and isinstance(raw[0], list):
        x=pd.DataFrame(raw, columns=['open_time','open','high','low','close','volume','close_time','quote_volume','trades','taker_base','taker_quote','ignore'])
        ts='open_time'
    else:
        x=pd.DataFrame(raw)
        ts=next(c for c in ('timestamp','open_time','ts','time') if c in x.columns)
    x['timestamp']=pd.to_datetime(x[ts],unit='ms',utc=True,errors='coerce')
    for c in ('open','high','low','close','volume'): x[c]=pd.to_numeric(x[c],errors='coerce')
    return x.dropna(subset=['timestamp','open','high','low','close']).sort_values('timestamp').reset_index(drop=True)

def wma(x: pd.Series, period: int) -> pd.Series:
    weights=np.arange(1,period+1,dtype=float)
    return x.rolling(period).apply(lambda z: float(np.dot(z,weights)/weights.sum()),raw=True)

def hma(x: pd.Series, period: int) -> pd.Series:
    return wma(2*wma(x,period//2)-wma(x,period),int(np.sqrt(period)))

def main() -> None:
    p=argparse.ArgumentParser(); p.add_argument('--kronos-root',type=Path,required=True); p.add_argument('--data',type=Path,default=DEFAULT_DATA); p.add_argument('--lookback',type=int,default=512); p.add_argument('--horizon',type=int,default=1); p.add_argument('--samples',type=int,default=32); p.add_argument('--windows',type=int,default=100); p.add_argument('--device',default='cpu'); p.add_argument('--out',type=Path,default=Path('research/kronos_btc_gate_results.json')); a=p.parse_args()
    sys.path.insert(0,str(a.kronos_root))
    from model import Kronos, KronosPredictor, KronosTokenizer
    x=load_rows(a.data)
    x['hma55']=hma(x.close,HMA_PERIOD)
    tokenizer=KronosTokenizer.from_pretrained('NeoQuasar/Kronos-Tokenizer-2k')
    model=Kronos.from_pretrained('NeoQuasar/Kronos-mini')
    predictor=KronosPredictor(model,tokenizer,device=a.device,max_context=min(a.lookback,2048))
    # Fixed, evenly spaced final-history windows. No threshold selection occurs here.
    start=max(a.lookback, len(x)-a.windows*max(1,(len(x)-a.lookback)//a.windows)); points=np.linspace(start,len(x)-a.horizon-1,a.windows,dtype=int)
    forecasts=[]
    for i in points:
        hist=x.iloc[i-a.lookback:i]
        future=x.iloc[i:i+a.horizon]
        paths=[]
        for _ in range(a.samples):
            pred=predictor.predict(hist[['open','high','low','close','volume']],hist.timestamp,future.timestamp,a.horizon,T=1.0,top_p=.9,sample_count=1,verbose=False)
            paths.append(float(pred.close.iloc[-1]/hist.close.iloc[-1]-1))
        realized=float(future.close.iloc[-1]/hist.close.iloc[-1]-1)
        hma_slope=float(x.hma55.iloc[i-1]-x.hma55.iloc[i-5])
        forecasts.append({'timestamp':hist.timestamp.iloc[-1].isoformat(),'forecast_mean':float(np.mean(paths)),'forecast_p05':float(np.quantile(paths,.05)),'forecast_p95':float(np.quantile(paths,.95)),'realized':realized,'hma_slope':hma_slope})
    z=pd.DataFrame(forecasts); direction=np.sign(z.forecast_mean); net=direction*z.realized-COST
    # Fixed HMA+Kronos rule: trade only when both indicate the same direction and expected move clears 1.5x cost.
    gate=(np.sign(z.forecast_mean)==np.sign(z.hma_slope)) & (z.forecast_mean.abs()>FORECAST_HURDLE)
    gate_net=net[gate]
    out={'model':'NeoQuasar/Kronos-mini','source':str(a.data),'horizon_bars':a.horizon,'samples_per_window':a.samples,'windows':len(z),'cost_round_trip':COST,'hma_period':HMA_PERIOD,'forecast_hurdle':FORECAST_HURDLE,'direction_accuracy':float((np.sign(z.forecast_mean)==np.sign(z.realized)).mean()),'net_ev_pct':float(net.mean()*100),'net_positive_fraction':float((net>0).mean()),'forecast_realized_correlation':float(z.forecast_mean.corr(z.realized)),'hma_kronos':{'trades':int(gate.sum()),'net_ev_pct':float(gate_net.mean()*100) if len(gate_net) else None,'positive_fraction':float((gate_net>0).mean()) if len(gate_net) else None},'forecasts':forecasts}
    a.out.write_text(json.dumps(out,indent=2),encoding='utf8'); print(json.dumps({k:v for k,v in out.items() if k!='forecasts'},indent=2))
if __name__=='__main__':main()
