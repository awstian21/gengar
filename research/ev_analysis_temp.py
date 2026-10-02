import sys, pandas as pd, numpy as np
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

df = pd.read_parquet('D:/claude/polybot/research/bt_joined_6mo.parquet')

def classify_category(title):
    t = (title or '').lower()
    if any(k in t for k in ['bitcoin','btc','ethereum','eth','crypto','solana','sol','xrp','doge','bnb']):
        return 'crypto'
    if any(k in t for k in ['president','election','republican','democrat','senate','congress','vote']):
        return 'politics'
    if any(k in t for k in ['war','ceasefire','treaty','iran','russia','ukraine','nato']):
        return 'geopolitics'
    if any(k in t for k in ['goal','score','win','vs ','match','game','cup','league','btts','both teams',
                             'over','under','nba','nfl','nhl','mlb','ufc','boxing','tennis','cricket',
                             'soccer','football','basketball','baseball','super bowl','world series',
                             'champions league','premier league','la liga','bundesliga','series a',
                             'j-league','j league','mls','formula','f1','golf','olympic']):
        return 'sports'
    return 'other'

df['category'] = df['question'].apply(classify_category)
sports = df[(df['category']=='sports') & df['is_buy']].copy()

fav = sports[(sports['price']>=0.70) & (sports['price']<0.85)]
print('=== EXPLAINING THE EV GAP: 70-85% sports ===')
print(f'  Trades: {len(fav):,}')
print(f'  WR: {fav["won"].mean():.1%}')
print(f'  Avg pnl_gross: ${fav["pnl_gross"].mean():+.4f}')
print(f'  Avg fee_cost: ${fav["fee_cost"].mean():+.4f}')
print(f'  Avg pnl_net: ${fav["pnl_net"].mean():+.4f}')
print(f'  Total pnl_gross: ${fav["pnl_gross"].sum():+,.0f}')
print(f'  Total fee_cost: ${fav["fee_cost"].sum():+,.0f}')
print(f'  Total pnl_net: ${fav["pnl_net"].sum():+,.0f}')

print()
print('=== EV ANALYSIS BY PRICE SUBRANGE (70-85%) ===')
for lo in [0.70, 0.72, 0.74, 0.76, 0.78, 0.80, 0.82]:
    hi = lo + 0.02
    sub = fav[(fav['price']>=lo) & (fav['price']<hi)]
    if len(sub) < 50: continue
    ev_pct = sub['pnl_net'].mean() / sub['usdc'].mean() * 100 if sub['usdc'].mean() > 0 else 0
    print(f'  [{lo:.2f}-{hi:.2f}) n={len(sub):>4}  WR={sub["won"].mean():.1%}  '
          f'EV=${sub["pnl_net"].mean():+.4f}  EV%={ev_pct:+.2f}%  '
          f'avg_sz=${sub["usdc"].mean():.0f}')

print()
print('=== SIZE DISTRIBUTION 70-85% ===')
size_buckets = [(0,1),(1,5),(5,20),(20,100),(100,500),(500,99999)]
for lo, hi in size_buckets:
    sub = fav[(fav['usdc']>=lo) & (fav['usdc']<hi)]
    if len(sub) < 10: continue
    ev_pct = sub['pnl_net'].mean() / sub['usdc'].mean() * 100 if sub['usdc'].mean() > 0 else 0
    hi_str = str(hi) if hi < 99999 else 'inf'
    print(f'  ${lo}-${hi_str}: n={len(sub):>5}  WR={sub["won"].mean():.1%}  '
          f'EV%={ev_pct:+.2f}%  total_PnL=${sub["pnl_net"].sum():+,.0f}')

# CRUCIAL: Big size trades in the band
print()
print('=== HIGH-VALUE TRADES 70-85% ($100+) ===')
whales = fav[fav['usdc'] >= 100]
print(f'n={len(whales)}, WR={whales["won"].mean():.1%}, EV=${whales["pnl_net"].mean():+.2f}')
print('Top 10 by PnL:')
print(whales.nlargest(10, 'pnl_net')[['taker','question','price','usdc','pnl_net','won']].to_string())

# The key: WR is high but the pnl on a "winning" 0.80 bet is small
# If you bet $100 at 0.80: you get ~125 shares. If wins, gain = 25. Fee = 2% = 2.50. Net = +22.50
# If you bet $100 at 0.70: you get ~143 shares. If wins, gain = 43. Fee = 2.5. Net = +40.50
print()
print('=== THEORETICAL ROI AT DIFFERENT PRICES ===')
print('Price   WR(empirical)  WR_needed  Kelly_f  ROI_if_edge')
for p in [0.65, 0.70, 0.75, 0.80, 0.85, 0.90]:
    sub = sports[(sports['price']>=p-0.025) & (sports['price']<p+0.025)]
    if len(sub) < 50: continue
    wr_emp = sub['won'].mean()
    # Win: +((1-p)/p) per unit, loss: -1 per unit
    b = (1.0 - p) / p   # odds in decimal format
    # Kelly: f = (b*wr - (1-wr)) / b
    kelly = (b * wr_emp - (1 - wr_emp)) / b
    roi = b * wr_emp - (1 - wr_emp)   # EV per unit
    wr_needed = 1 / (1 + b)   # break-even WR at this price
    print(f'  {p:.2f}    {wr_emp:.1%}          {wr_needed:.1%}      {kelly:.3f}    {roi*100:+.1f}%')
