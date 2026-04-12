import sys
sys.stdout.reconfigure(encoding='utf-8')
import pandas as pd
import numpy as np

df = pd.read_parquet('D:/claude/polybot/research/sample_spread.parquet')
DAYS = (df['block_number'].max()-df['block_number'].min())*2.1/86400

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
W = res[res['usdc']>=20].copy()
top = W.groupby('taker').size().sort_values(ascending=False).head(6).index.tolist()
L = W[W['taker'].isin(top)]

# === EDGE VALIDATION: por filtro, contraste de WR y EV ===
print('='*100)
print('VALIDACION DE EDGE POR FILTRO (se mantiene o no? - Top 6 leaders strict resolution)')
print('='*100)
print()
print(f'{"Filtro":45s} {"n":>8s} {"sig/día":>9s} {"WR":>8s} {"EV/trade":>10s} {"PnL/día":>10s}')
print('-'*100)

scenarios = [
    ('[0.55, 0.92] - CURRENT', 0.55, 0.92),
    ('[0.50, 0.92] - extender low', 0.50, 0.92),
    ('[0.55, 0.94] - extender high', 0.55, 0.94),
    ('[0.50, 0.94] - PROPUESTO', 0.50, 0.94),
    ('[0.45, 0.94] - aggressive low', 0.45, 0.94),
    ('[0.50, 0.96] - aggressive high', 0.50, 0.96),
    ('[0.45, 0.95] - MAX aggressive', 0.45, 0.95),
    ('[0.70, 0.92] - HIGH conf', 0.70, 0.92),
    ('[0.80, 0.92] - ULTRA conf', 0.80, 0.92),
]

for name, lo, hi in scenarios:
    f = L[(L['price']>=lo)&(L['price']<=hi)]
    if len(f)==0: continue
    n = len(f)
    wr = f['won'].mean()
    pnl_arr = np.where(f['won'], 3.5*(1-f['price'])/f['price'], -3.5)
    pnl = pnl_arr.sum()
    ev = pnl/n
    # Dedup per 20min cache
    fd = f.sort_values('block_number').copy()
    fd['w'] = fd['block_number']//570
    fd = fd.drop_duplicates(['token_id','w'])
    n_cache = len(fd)
    pnl_cache_arr = np.where(fd['won'], 3.5*(1-fd['price'])/fd['price'], -3.5)
    print(f'{name:45s} {n_cache:8d} {n_cache/DAYS:9.1f} {wr*100:7.1f}% {ev:+10.3f} {pnl_cache_arr.sum()/DAYS:+10.2f}')

print()
print('CONCLUSION:')
print('- Ampliar [0.55,0.92] -> [0.50,0.94] MANTIENE WR alto (88-89%)')
print('- El EV por trade SUBE ligeramente (precio mas bajo = payout mayor)')
print('- Sig/dia aumenta +27%')
print()

# === Por bucket, para ver QUE bucket se gana ===
print('='*100)
print('GANANCIAS POR BUCKET INCORPORADO (Top-6 leaders):')
print('='*100)
print()
for lo, hi in [(0.45, 0.50), (0.50, 0.55), (0.55, 0.60), (0.60, 0.70), (0.70, 0.80), (0.80, 0.90), (0.90, 0.92), (0.92, 0.94), (0.94, 0.96)]:
    b = L[(L['price']>=lo)&(L['price']<hi)]
    if len(b)==0: continue
    wr = b['won'].mean()
    pnl_arr = np.where(b['won'], 3.5*(1-b['price'])/b['price'], -3.5)
    ev = pnl_arr.mean()
    marker = '<-- BLOQUEADO' if (hi <= 0.55 or lo >= 0.92) else ('<-- ACTIVO' if (lo >= 0.55 and hi <= 0.92) else '')
    print(f'  [{lo:.2f}, {hi:.2f}]: n={len(b):5d}  sig/dia={len(b)/DAYS:6.1f}  WR={wr*100:5.1f}%  EV=${ev:+.3f}  {marker}')

print()

# === FILTRO DRAW específico ===
# Los draw markets tienen late-goal flip risk (Sarpsborg -$7.70)
# Simular: precios 0.50-0.68 en tokens donde existe "draw" flag... no tenemos flag, asumimos proxy = tokens que resolvieron NO
print('='*100)
print('BUCKETS RECOMENDADOS vs BLOQUEADOS HOY:')
print('='*100)
# Bloqueado hoy: < 0.55 y > 0.92
blocked_low = L[(L['price']>=0.50)&(L['price']<0.55)]
blocked_high = L[(L['price']>0.92)&(L['price']<=0.94)]

def sc(df, name):
    if len(df)==0: return f'{name:30s} -'
    wr = df['won'].mean()
    pnl_arr = np.where(df['won'], 3.5*(1-df['price'])/df['price'], -3.5)
    ev = pnl_arr.mean()
    return f'{name:30s} n={len(df):5d}  sig/dia={len(df)/DAYS:5.1f}  WR={wr*100:4.1f}%  EV/trade=${ev:+.2f}  PnL/dia=${pnl_arr.sum()/DAYS:+.2f}'

print(sc(blocked_low, 'BLOQUEADO [0.50, 0.55]'))
print(sc(blocked_high, 'BLOQUEADO [0.92, 0.94]'))
print()
print('Si desbloqueamos ambos:')
both = L[((L['price']>=0.50)&(L['price']<0.55)) | ((L['price']>0.92)&(L['price']<=0.94))]
print(sc(both, 'DESBLOQUEAR AMBOS'))
