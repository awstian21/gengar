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

def classify_sport(title):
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
    return 'other_sports'

df['category'] = df['question'].apply(classify_category)
df['sport_type'] = df['question'].apply(classify_sport)

sports = df[(df['category']=='sports') & df['is_buy']].copy()

# Exclude the market maker / bot wallet (0xC5d563 - 161K trades, negative PnL)
# This wallet is clearly a copy bot or AMM that generates noise
EXCLUDE_WALLETS = {
    '0xC5d563A36AE78145C45a50134d48A1215220f80a'  # suspected bot/AMM, -$481K PnL
}

sports_clean = sports[~sports['taker'].isin(EXCLUDE_WALLETS)].copy()
print(f'Sports trades (excl. bots): {len(sports_clean):,}')

# Find top wallets with strict quality criteria
MIN_TRADES = 20
MIN_PNL = 500

grp = sports_clean.groupby('taker').agg(
    n=('price','size'),
    wr=('won','mean'),
    pnl=('pnl_net','sum'),
    pnl_gross=('pnl_gross','sum'),
    fee=('fee_cost','sum'),
    avg_price=('price','mean'),
    avg_size=('usdc','mean'),
    ev=('pnl_net','mean'),
    tot_volume=('usdc','sum'),
).reset_index()

grp = grp[(grp['n'] >= MIN_TRADES) & (grp['pnl'] > MIN_PNL)].copy()

# Quality score: Sharpe-like metric combining WR z-score and profitability
grp['z_wr'] = (grp['wr'] - 0.5) / np.sqrt(0.5 * 0.5 / grp['n'])
grp['quality'] = grp['z_wr'] * np.log1p(grp['pnl'])
grp = grp.sort_values('quality', ascending=False)

print(f'Profitable traders (>={MIN_TRADES} trades, PnL>$500): {len(grp)}')

print('\n=== TOP 15 SPORTS WALLETS (cleaned, by quality score) ===')
print(f'{"Rank":<5} {"Wallet":<20} {"n":>5} {"WR":>7} {"z":>6} {"EV/t":>9} {"PnL":>11} {"avg_p":>7} {"style":>10}')
print('-'*90)

top15_wallets = []
for rank, (_, row) in enumerate(grp.head(15).iterrows(), 1):
    style = 'underdog' if row['avg_price'] < 0.40 else ('favorite' if row['avg_price'] > 0.60 else 'balanced')
    top15_wallets.append(row['taker'])
    print(f'{rank:<5} {row["taker"][:18]+"..":>20} {row["n"]:>5} '
          f'{row["wr"]:>7.1%} {row["z_wr"]:>6.2f} {row["ev"]:>+9.2f} '
          f'${row["pnl"]:>10,.0f} {row["avg_price"]:>7.3f} {style:>10}')

print('\n=== SPORT BREAKDOWN for top 15 wallets ===')
for i, wallet in enumerate(top15_wallets):
    sub = sports_clean[sports_clean['taker']==wallet]
    by_sport = sub.groupby('sport_type').agg(n=('price','size'), wr=('won','mean'), pnl=('pnl_net','sum'))
    by_sport = by_sport.sort_values('n', ascending=False)
    top_sports_str = ', '.join([f'{s}({r["n"]:.0f}/{r["wr"]:.0%})' for s, r in by_sport.head(3).iterrows()])
    print(f'  {i+1}. {wallet[:20]}.. price=[{sub["price"].quantile(0.25):.2f},{sub["price"].quantile(0.75):.2f}]  {top_sports_str}')

print('\n=== COPY-TRADE STRATEGY RECOMMENDED WALLETS ===')
print()
# For each wallet, determine copy strategy
for i, wallet in enumerate(top15_wallets[:10]):
    sub = sports_clean[sports_clean['taker']==wallet]
    by_sport = sub.groupby('sport_type').agg(n=('price','size'), wr=('won','mean'))
    top_sport = by_sport.sort_values('n', ascending=False).index[0]
    avg_p = sub['price'].mean()
    wr = sub['won'].mean()
    pnl = sub['pnl_net'].sum()
    n = len(sub)

    if avg_p > 0.60:
        strategy = 'FAVORITE SPECIALIST — copy at 65-85% price range'
        copy_when = 'price 0.65-0.85, size >= $20'
    elif avg_p < 0.30:
        strategy = 'UNDERDOG SPECIALIST — copy at 15-40% price range'
        copy_when = 'price 0.15-0.40, size >= $20'
    else:
        strategy = 'BALANCED — copy at 30-70% price range'
        copy_when = 'price 0.30-0.70, size >= $20'

    print(f'  WALLET {i+1}: {wallet}')
    print(f'    Strategy: {strategy}')
    print(f'    Copy when: {copy_when}')
    print(f'    Specialization: {top_sport}')
    print(f'    Stats: n={n}, WR={wr:.1%}, PnL=${pnl:+,.0f}')
    print()
