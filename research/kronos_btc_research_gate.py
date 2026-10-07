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

def main() -> None:
    p=argparse.ArgumentParser(); p.add_argument('--kronos-root',type=Path,required=True); p.add_argument('--data',type=Path,default=DEFAULT_DATA); p.add_argument('--lookback',type=int,default=512); p.add_argument('--horizon',type=int,default=1); p.add_argument('--samples',type=int,default=32); p.add_argument('--windows',type=int,default=100); p.add_argument('--device',default='cpu'); p.add_argument('--out',type=Path,default=Path('research/kronos_btc_gate_results.json')); a=p.parse_args()
    sys.path.insert(0,str(a.kronos_root))
    from model import Kronos, KronosPredictor, KronosTokenizer
    x=load_rows(a.data)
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
        forecasts.append({'timestamp':hist.timestamp.iloc[-1].isoformat(),'forecast_mean':float(np.mean(paths)),'forecast_p05':float(np.quantile(paths,.05)),'forecast_p95':float(np.quantile(paths,.95)),'realized':realized})
    z=pd.DataFrame(forecasts); direction=np.sign(z.forecast_mean); net=direction*z.realized-.0013
    out={'model':'NeoQuasar/Kronos-mini','source':str(a.data),'horizon_bars':a.horizon,'samples_per_window':a.samples,'windows':len(z),'cost_round_trip':.0013,'direction_accuracy':float((np.sign(z.forecast_mean)==np.sign(z.realized)).mean()),'net_ev_pct':float(net.mean()*100),'net_positive_fraction':float((net>0).mean()),'forecast_realized_correlation':float(z.forecast_mean.corr(z.realized)),'forecasts':forecasts}
    a.out.write_text(json.dumps(out,indent=2),encoding='utf8'); print(json.dumps({k:v for k,v in out.items() if k!='forecasts'},indent=2))
if __name__=='__main__':main()
