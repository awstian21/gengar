import sys, pandas as pd, numpy as np
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

df = pd.read_parquet('D:/claude/polybot/research/bt_joined_6mo.parquet')

def classify(title):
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

df['category'] = df['question'].apply(classify)
sports = df[(df['category']=='sports') & df['is_buy']].copy()

def sport_type(title):
    t = (title or '').lower()
    if any(k in t for k in ['nba','basketball','celtics','lakers','warriors','bulls','nets','heat']):
        return 'basketball'
    if any(k in t for k in ['nfl','super bowl','touchdown','quarterback','chiefs','eagles','cowboys']):
        return 'nfl'
    if any(k in t for k in ['nhl','hockey','puck','stanley']):
        return 'hockey'
    if any(k in t for k in ['mlb','baseball','world series','yankees','dodgers']):
        return 'baseball'
    if any(k in t for k in ['premier league','la liga','bundesliga','serie a','ligue 1','champions league',
                             'europa','j-league','j league','mls','eredivisie','soccer','goal','btts','both teams']):
        return 'soccer'
    if any(k in t for k in ['tennis','atp','wta','wimbledon','us open']):
        return 'tennis'
    if any(k in t for k in ['ufc','mma','boxing','fight','bout']):
        return 'combat'
    return 'other_sports'

def market_type(title):
    t = (title or '').lower()
    if any(k in t for k in ['btts','both teams to score']):
        return 'BTTS'
    if any(k in t for k in ['over','under','o/u','total goals','total points']):
        return 'over_under'
    if any(k in t for k in ['handicap','spread','asian handicap']):
        return 'handicap'
    if 'draw' in t:
        return 'draw'
    return 'moneyline'

sports['sport_type'] = sports['question'].apply(sport_type)
sports['market_type'] = sports['question'].apply(market_type)
sports['ts_approx'] = pd.to_datetime(sports['ts_approx'])
sports['hour'] = sports['ts_approx'].dt.hour
sports['dow'] = sports['ts_approx'].dt.dayofweek

print('=== DEEP ANALYSIS: TOP 20 SPORTS LEADERS ===')
top_leaders_csv = pd.read_csv('D:/claude/polybot/research/top_sports_traders.csv')
top_wallets = top_leaders_csv.head(20)['taker'].tolist()

leader_data = []
for wallet in top_wallets:
    sub = sports[sports['taker']==wallet]
    if len(sub) == 0: continue
    by_sport = sub.groupby('sport_type')['won'].agg(['count','mean'])
    by_mt = sub.groupby('market_type')['won'].agg(['count','mean'])
    top_sport = by_sport.sort_values('count', ascending=False).index[0] if len(by_sport) > 0 else 'none'
    top_mt = by_mt.sort_values('count', ascending=False).index[0] if len(by_mt) > 0 else 'none'
    leader_data.append({
        'wallet': wallet[:14]+'...',
        'n': len(sub),
        'wr': round(sub['won'].mean(), 3),
        'pnl': round(sub['pnl_net'].sum(), 0),
        'ev': round(sub['pnl_net'].mean(), 2),
        'avg_p': round(sub['price'].mean(), 3),
        'top_sport': top_sport,
        'top_mt': top_mt,
        'avg_sz': round(sub['usdc'].mean(), 0)
    })

ldf = pd.DataFrame(leader_data)
print(ldf.to_string(index=False))

print('\n=== Z-SCORE ANALYSIS (key filters) ===')
filters = [
    ('Bball ML 65-85%', (sports['sport_type']=='basketball') & (sports['market_type']=='moneyline') & (sports['price']>=0.65) & (sports['price']<0.85) & (sports['usdc']>=20)),
    ('Soccer ML 65-85%', (sports['sport_type']=='soccer') & (sports['market_type']=='moneyline') & (sports['price']>=0.65) & (sports['price']<0.85) & (sports['usdc']>=20)),
    ('NFL ML 75-85%', (sports['sport_type']=='nfl') & (sports['market_type']=='moneyline') & (sports['price']>=0.75) & (sports['price']<0.85)),
    ('O/U 15-35%', (sports['market_type']=='over_under') & (sports['price']>=0.15) & (sports['price']<0.35)),
    ('O/U 25-45%', (sports['market_type']=='over_under') & (sports['price']>=0.25) & (sports['price']<0.45)),
    ('Soccer 65-85%', (sports['sport_type']=='soccer') & (sports['price']>=0.65) & (sports['price']<0.85)),
    ('Sports 75-85%', (sports['price']>=0.75) & (sports['price']<0.85)),
    ('Sports 70-85%', (sports['price']>=0.70) & (sports['price']<0.85)),
    ('Sports 65-85% 50+', (sports['price']>=0.65) & (sports['price']<0.85) & (sports['usdc']>=50)),
    ('Bball+Soccer 70-85%', (sports['sport_type'].isin(['basketball','soccer'])) & (sports['price']>=0.70) & (sports['price']<0.85)),
    ('Leader 65-85%', (sports['taker'].isin(top_wallets)) & (sports['price']>=0.65) & (sports['price']<0.85)),
]

print(f'{"Filter":<28} {"n":>6} {"WR":>7} {"z":>7} {"EV/t":>9} {"PnL":>12}')
print('-'*74)
for name, mask in filters:
    sub = sports[mask]
    n = len(sub)
    if n < 30: continue
    wr = sub['won'].mean()
    z = (wr - 0.5) / np.sqrt(0.5*0.5/n)
    ev = sub['pnl_net'].mean()
    pnl = sub['pnl_net'].sum()
    print(f'{name:<28} {n:>6} {wr:>7.1%} {z:>7.2f} {ev:>+9.2f} ${pnl:>11,.0f}')

print('\n=== WINNING STRATEGY: TIME OF DAY ANALYSIS ===')
best_filter = (sports['price']>=0.65) & (sports['price']<0.85) & (sports['usdc']>=50)
filtered = sports[best_filter]
print(f'Filter 65-85% / $50+: n={len(filtered)}, WR={filtered["won"].mean():.1%}')
print('\nBy hour of day:')
hourly = filtered.groupby('hour').agg(n=('price','size'), wr=('won','mean'), ev=('pnl_net','mean'))
hourly = hourly[hourly['n'] >= 10]
for h, row in hourly.iterrows():
    print(f'  {h:02d}:00  n={row["n"]:>4}  WR={row["wr"]:.1%}  EV=${row["ev"]:+.2f}')

print('\nBy day of week:')
dow_names = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun']
dowly = filtered.groupby('dow').agg(n=('price','size'), wr=('won','mean'), ev=('pnl_net','mean'))
for d, row in dowly.iterrows():
    print(f'  {dow_names[d]}  n={row["n"]:>4}  WR={row["wr"]:.1%}  EV=${row["ev"]:+.2f}')

print('\n=== SIZE BUCKET ANALYSIS (sports 65-85%) ===')
base = sports[(sports['price']>=0.65) & (sports['price']<0.85)]
size_bins = [(0,5),(5,20),(20,50),(50,100),(100,250),(250,500),(500,1000),(1000,999999)]
for lo, hi in size_bins:
    sub = base[(base['usdc']>=lo) & (base['usdc']<hi)]
    if len(sub) < 10: continue
    z = (sub['won'].mean() - 0.5) / np.sqrt(0.5*0.5/len(sub))
    hi_str = str(hi) if hi < 999999 else 'inf'
    print(f'  ${lo}-${hi_str:<7}  n={len(sub):>5}  WR={sub["won"].mean():.1%}  z={z:.2f}  EV=${sub["pnl_net"].mean():+.2f}')

print('\n=== COMBINED: LEADER x PRICE FILTER (out-of-sample) ===')
split_block = sports['block'].median()
train = sports[sports['block'] <= split_block]
test = sports[sports['block'] > split_block]

train_leaders = train.groupby('taker').agg(
    trades=('price','size'),
    wr=('won','mean'),
    pnl=('pnl_net','sum'),
    avg_price=('price','mean')
).reset_index()
train_leaders = train_leaders[(train_leaders['trades'] >= 10) & (train_leaders['pnl'] > 500)].copy()
train_leader_wallets = set(train_leaders['taker'].tolist())
print(f'Train leaders identified: {len(train_leader_wallets)}')

test_leader = test[test['taker'].isin(train_leader_wallets)]
test_fav = test_leader[(test_leader['price']>=0.65) & (test_leader['price']<0.85)]
test_und = test_leader[(test_leader['price']>=0.15) & (test_leader['price']<0.50)]
test_all = test_leader

def summarize(name, sub):
    if len(sub) == 0:
        print(f'  {name}: no trades')
        return
    wr = sub['won'].mean()
    z = (wr-0.5)/np.sqrt(0.5*0.5/len(sub))
    print(f'  {name:<30} n={len(sub):>5}  WR={wr:.1%}  z={z:.2f}  EV=${sub["pnl_net"].mean():+.2f}  PnL=${sub["pnl_net"].sum():+,.0f}')

summarize('Leader any price', test_all)
summarize('Leader fav 65-85%', test_fav)
summarize('Leader und 15-50%', test_und)
test_base = test[(test['price']>=0.65) & (test['price']<0.85)]
summarize('Baseline 65-85%', test_base)
