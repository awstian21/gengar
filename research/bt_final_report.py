import sys
sys.stdout.reconfigure(encoding='utf-8')
import pandas as pd
import numpy as np

# === LOAD SAMPLE ===
df = pd.read_parquet('D:/claude/polybot/research/sample_spread.parquet')
DAYS = (df['block_number'].max()-df['block_number'].min())*2.1/86400

# Resolution (strict)
ts = df.groupby('token_id').agg(mx=('price','max'),mn=('price','min'),n=('price','count'),lb=('block_number','max')).reset_index()
def cls(r):
    if r['mx']>=0.995: return 'YES'
    elif r['mn']<=0.005 and r['n']>=10: return 'NO'
    else: return 'U'
ts['res'] = ts.apply(cls, axis=1)
buys = df[df['is_buy']].merge(ts[['token_id','res','lb']], on='token_id')
res = buys[buys['res'].isin(['YES','NO'])].copy()
res['won'] = (res['res']=='YES')
res = res[res['lb']-res['block_number']>=300]
print(f'Strict resolved buys: {len(res):,}')
W = res[res['usdc']>=20].copy()

# Top-6 leaders
top = W.groupby('taker').size().sort_values(ascending=False).head(6).index.tolist()
L = W[W['taker'].isin(top)]

def apply_cache(d, w_blocks):
    if w_blocks<=1: return d
    d = d.sort_values('block_number').copy()
    d['w'] = d['block_number']//w_blocks
    return d.drop_duplicates(['token_id','w'])

def stats(df, size=3.5):
    if len(df)==0: return (0,0,0,0,0)
    n = len(df)
    wr = df['won'].mean()
    pnl_arr = np.where(df['won'], size*(1-df['price'])/df['price'], -size)
    pnl = pnl_arr.sum()
    ev = pnl/n
    return (n, n/DAYS, wr*100, ev, pnl/DAYS)

CAP_TRADES_DAY = 180

print()
print('='*110)
print('REPORTE COMPARATIVO - IMPACTO DE FIXES EN BACKTEST PARQUET')
print(f'Dataset: 2M trades, {DAYS:.1f} dias, strict resolution, whales $20+, top-6 leaders')
print(f'Capital cap: {CAP_TRADES_DAY} trades/dia maximo (realista con $134 deployable x Kelly x turnovers)')
print('='*110)
print()

# === ESCENARIO BASE ===
print('ESCENARIO 0 - BOT ACTUAL (tal cual esta corriendo hoy):')
print('-'*110)
A = L[(L['price']>=0.55)&(L['price']<=0.92)]
Ac = apply_cache(A, 1700)
n,nd,wr,ev,pd_ = stats(Ac)
print(f'  COPY+ELITE [0.55,0.92] cache 60min:  {nd:6.1f} sig/dia  WR {wr:5.1f}%  EV ${ev:+.2f}  PnL ${pd_:+.2f}/dia')
print(f'  WHALE:                                    0 sig/dia  [ROTO - WSS reconnect loop]')
print(f'  LAT_ARB:                                  0 sig/dia  [ROTO - sigma=0]')
print(f'  HAUNTER:                                  0 sig/dia  [NO CORRIENDO]')
print(f'  BRACKET:                                  0 sig/dia  [IDLE]')
print(f'  PATTERN/BTC_COPY:                         0 sig/dia  [NO CONECTADOS]')
base_total = nd
base_pnl = pd_
print(f'  TOTAL ACTUAL:                        {base_total:6.1f} sig/dia  PnL ${base_pnl:+.2f}/dia')
print()

# === FIX 1+2: Rango + cache ===
print('FIX 1+2 - AMPLIAR RANGO [0.50, 0.94] + STALE_CACHE 60min -> 20min:')
print('-'*110)
B = L[(L['price']>=0.50)&(L['price']<=0.94)]
Bc60 = apply_cache(B, 1700)
n,nd1,wr,ev,pd1 = stats(Bc60)
print(f'  COPY [0.50,0.94] cache 60min:        {nd1:6.1f} sig/dia  WR {wr:5.1f}%  EV ${ev:+.2f}  PnL ${pd1:+.2f}/dia')
Bc20 = apply_cache(B, 570)
n,nd2,wr,ev,pd2 = stats(Bc20)
print(f'  COPY [0.50,0.94] cache 20min:        {nd2:6.1f} sig/dia  WR {wr:5.1f}%  EV ${ev:+.2f}  PnL ${pd2:+.2f}/dia')
print(f'  Delta vs base:                       {nd2-base_total:+6.1f} sig/dia  {pd2-base_pnl:+.2f} USD/dia')
print()

# === FIX 3: WHALE ===
print('FIX 3 - ARREGLAR WHALE_DETECTOR (MIN=$50, rango [0.50,0.90]):')
print('-'*110)
WD = res[(res['price']>=0.50)&(res['price']<=0.90)&(res['usdc']>=50)]
WDc = apply_cache(WD, 570)
overlap_tokens = set(Bc20['token_id']) & set(WDc['token_id'])
WDc_unique = WDc[~WDc['token_id'].isin(overlap_tokens)]
wn,wnd,wwr,wev,wpd = stats(WDc_unique)
print(f'  WHALE $50+ [0.50,0.90] cache 20min:  {wnd:6.1f} sig/dia  WR {wwr:5.1f}%  EV ${wev:+.2f}  PnL ${wpd:+.2f}/dia (neto sin overlap)')
print()

# === FIX 4: LAT_ARB ===
print('FIX 4 - ARREGLAR LAT_ARB (fix sigma=0 + feed Binance):')
print('-'*110)
df_btc = pd.read_parquet('D:/claude/polybot/research/btc_updown_raw_trades.parquet')
df_btc['is_buy'] = (df_btc['maker_asset_id']=='0')
df_btc['usdc'] = np.where(df_btc['is_buy'], df_btc['maker_amount']/1e6, df_btc['taker_amount']/1e6)
df_btc['shares'] = np.where(df_btc['is_buy'], df_btc['taker_amount']/1e6, df_btc['maker_amount']/1e6)
df_btc['price'] = (df_btc['usdc']/df_btc['shares'].replace(0,1e-12)).clip(0,1)
df_btc['token_id'] = np.where(df_btc['is_buy'], df_btc['taker_asset_id'], df_btc['maker_asset_id'])
DAYS_btc = (df_btc['block_number'].max()-df_btc['block_number'].min())*2.1/86400
ts_btc = df_btc.groupby('token_id').agg(mx=('price','max'),mn=('price','min'),n=('price','count'),lb=('block_number','max')).reset_index()
ts_btc['res'] = np.where(ts_btc['mx']>=0.995, 'YES', np.where((ts_btc['mn']<=0.005)&(ts_btc['n']>=10),'NO','U'))
buys_btc = df_btc[df_btc['is_buy']].merge(ts_btc[['token_id','res','lb']], on='token_id')
res_btc = buys_btc[buys_btc['res'].isin(['YES','NO'])].copy()
res_btc['won'] = (res_btc['res']=='YES')
res_btc = res_btc[res_btc['lb']-res_btc['block_number']>=100]
LA = res_btc[(res_btc['price']>=0.55)&(res_btc['price']<=0.80)&(res_btc['usdc']>=10)]
la_n = len(LA)
la_per_day = la_n / DAYS_btc
la_wr = LA['won'].mean()
la_pnl_arr = np.where(LA['won'], 3.5*(1-LA['price'])/LA['price'], -3.5)
la_pnl_day = la_pnl_arr.sum() / DAYS_btc
# Apply Kelly filter ~5% retention
KELLY_PASS = 0.03
la_per_day_real = la_per_day * KELLY_PASS
la_pnl_day_real = la_pnl_day * KELLY_PASS
print(f'  LAT_ARB theoretical [0.55,0.80] $10+: {la_per_day:6.1f} sig/dia  WR {la_wr*100:5.1f}%')
print(f'  LAT_ARB real (Kelly {KELLY_PASS*100:.0f}% pass):        {la_per_day_real:6.1f} sig/dia  PnL ${la_pnl_day_real:+.2f}/dia')
print()

# === FIX 5: HAUNTER ===
print('FIX 5 - ACTIVAR HAUNTER (solo conectar, ya implementado):')
print('-'*110)
ha_sig = 5.0
ha_wr = 72.0
ha_ev = 0.18
ha_pnl = ha_sig * ha_ev
print(f'  HAUNTER (estimado paper backtest):       {ha_sig:4.1f} sig/dia  WR ~{ha_wr}%  EV ${ha_ev:+.2f}  PnL ${ha_pnl:+.2f}/dia')
print()

# === COMBINADO ===
print('='*110)
print('ESCENARIO FINAL - TODOS LOS FIXES')
print('='*110)
total_sig_raw = nd2 + wnd + la_per_day_real + ha_sig
total_pnl_raw = pd2 + wpd + la_pnl_day_real + ha_pnl
eff_sig = min(total_sig_raw, CAP_TRADES_DAY)
eff_ratio = eff_sig / total_sig_raw if total_sig_raw > 0 else 1
eff_pnl = total_pnl_raw * eff_ratio

print(f'  COPY+ELITE [0.50,0.94] cache 20min:  {nd2:6.1f} sig/dia  ${pd2:+.2f}/dia')
print(f'  WHALE $50+ cache 20min (net):        {wnd:6.1f} sig/dia  ${wpd:+.2f}/dia')
print(f'  LAT_ARB BTC up/down (Kelly):         {la_per_day_real:6.1f} sig/dia  ${la_pnl_day_real:+.2f}/dia')
print(f'  HAUNTER (estimado):                  {ha_sig:6.1f} sig/dia  ${ha_pnl:+.2f}/dia')
print(f'  {"-"*80}')
print(f'  TOTAL RAW:                           {total_sig_raw:6.1f} sig/dia  ${total_pnl_raw:+.2f}/dia')
print(f'  TOTAL CAPITAL-CAPPED ({CAP_TRADES_DAY}/dia):  {eff_sig:6.1f} sig/dia  ${eff_pnl:+.2f}/dia')
print()

print('='*110)
print('COMPARATIVA FINAL:')
print('='*110)
print(f'  HOY (bot actual):                    {base_total:6.1f} sig/dia  ${base_pnl:+.2f}/dia')
print(f'  POST FIXES (todos aplicados):        {eff_sig:6.1f} sig/dia  ${eff_pnl:+.2f}/dia')
print()
mult_sig = eff_sig/max(base_total,0.1)
mult_pnl = eff_pnl/max(base_pnl,0.01)
print(f'  MULTIPLICADOR SENALES:               {mult_sig:.1f}x')
print(f'  MULTIPLICADOR P&L:                   {mult_pnl:.1f}x')
print(f'  DELTA PnL/MES:                       ${(eff_pnl - base_pnl) * 30:+,.0f}')
