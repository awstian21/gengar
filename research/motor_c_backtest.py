import pandas as pd, numpy as np, warnings, json, glob
warnings.filterwarnings('ignore')

B1, T1 = 66_323_698, pd.Timestamp('2024-10-28 00:49:25', tz='UTC')
B2b, T2b = 81_378_319, pd.Timestamp('2026-01-08 12:40:00', tz='UTC')
bps = (B2b - B1) / (T2b - T1).total_seconds()

# Load resolved markets
rm = pd.read_parquet('D:/claude/polybot/research/resolved_markets.parquet')
mask = rm['slug'].str.contains('updown', na=False)
updown_rm = rm[mask].copy()
asset_mask = updown_rm['slug'].str.startswith(tuple(['btc-updown','eth-updown','sol-updown','xrp-updown']))
updown_rm = updown_rm[asset_mask].copy()
updown_rm['end_date_ts'] = pd.to_datetime(updown_rm['end_date'], utc=True)
updown_rm['block_at_close'] = (B1 + (updown_rm['end_date_ts'] - T1).dt.total_seconds() * bps).astype(int)
updown_rm['tf'] = updown_rm['slug'].str.extract(r'updown-(5m|15m)-')
updown_rm['asset'] = updown_rm['slug'].str.extract(r'^(btc|eth|sol|xrp)')

def get_res(pp):
    try:
        if hasattr(pp, '__iter__') and len(pp) >= 2:
            v0, v1 = float(pp[0]), float(pp[1])
            if v0 == 1.0: return 'up_won'
            if v1 == 1.0: return 'down_won'
    except: pass
    return 'unresolved'

updown_rm['result'] = updown_rm['parsed_prices'].apply(get_res)
slug_to_block = dict(zip(updown_rm['slug'], updown_rm['block_at_close']))

# Load 382K sample trades
trades = pd.read_parquet('D:/claude/polybot/research/updown_sample_trades.parquet')
trades['block_at_close'] = trades['slug'].map(slug_to_block)
trades['blocks_to_close'] = trades['block_at_close'] - trades['block_number']
trades['secs_to_close'] = trades['blocks_to_close'] / bps
trades['asset'] = trades['slug'].str.extract(r'^(btc|eth|sol|xrp)')
trades['tf'] = trades['slug'].str.extract(r'updown-(5m|15m)-')

# Valid pre-close window
valid = trades[trades['secs_to_close'].between(0, 900)].copy()
print(f"Valid pre-close trades: {len(valid)}")
print(f"Unique market windows: {valid['slug'].nunique()}")
print(f"Asset distribution:\n{valid['asset'].value_counts()}")
print(f"TF distribution:\n{valid['tf'].value_counts()}")
print()

FEE = 0.02
STAKE = 1.0

results = []

for slug, grp in valid.groupby('slug'):
    up_grp = grp[grp['token_side'] == 'up']
    down_grp = grp[grp['token_side'] == 'down']

    # Entry window candidates
    up_entries = up_grp[
        up_grp['secs_to_close'].between(90, 200) &
        up_grp['is_buy'] &
        up_grp['price'].between(0.01, 0.04)
    ]

    if len(up_entries) == 0:
        continue

    # Check DOWN price for OPP_MIN filter
    down_in_window = down_grp[
        down_grp['secs_to_close'].between(90, 200) & down_grp['is_buy']
    ]
    opp_price = None
    if len(down_in_window) > 0:
        opp_price = down_in_window['price'].median()
        if opp_price < 0.95:
            continue

    entry_price = up_entries['price'].min()
    asset = up_grp['asset'].iloc[0]
    tf = up_grp['tf'].iloc[0]
    up_won = bool(up_grp['up_won'].iloc[0])
    market_result = up_grp['market_result'].iloc[0]

    # Post-entry trades
    post_up_buys = up_grp[
        (up_grp['secs_to_close'] < 90) & up_grp['is_buy']
    ]
    max_post_price = post_up_buys['price'].max() if len(post_up_buys) > 0 else entry_price

    # Tier exit simulation
    shares = STAKE * (1 - FEE) / entry_price
    remaining_shares = shares
    revenue = 0.0
    tp1_hit = tp2_hit = tp3_hit = False

    # TP1: 2x
    tp1_price = 2 * entry_price
    if max_post_price >= tp1_price:
        sell = 0.50 * remaining_shares
        revenue += sell * tp1_price * (1 - FEE)
        remaining_shares -= sell
        tp1_hit = True

    # TP2: 3x
    tp2_price = 3 * entry_price
    if tp1_hit and max_post_price >= tp2_price:
        sell = min(0.60 * shares, remaining_shares)
        revenue += sell * tp2_price * (1 - FEE)
        remaining_shares -= sell
        tp2_hit = True

    # TP3: 5x or $0.50
    tp3_price = min(max(5 * entry_price, 0.50), 1.00)
    if tp2_hit and max_post_price >= tp3_price:
        revenue += remaining_shares * tp3_price * (1 - FEE)
        remaining_shares = 0
        tp3_hit = True

    # Resolution
    if up_won and remaining_shares > 0:
        revenue += remaining_shares * 1.00

    net_pnl = revenue - STAKE

    # Momentum
    pre_entry = up_grp[
        up_grp['secs_to_close'].between(200, 260) & up_grp['is_buy']
    ]
    momentum_rising = False
    if len(pre_entry) > 0:
        pre_price = pre_entry['price'].mean()
        momentum_rising = entry_price >= pre_price

    entry_bucket = '0.01-0.02' if entry_price < 0.02 else ('0.02-0.03' if entry_price < 0.03 else '0.03-0.04')
    timing = 'T200-150' if up_entries['secs_to_close'].mean() > 150 else 'T150-90'

    results.append({
        'slug': slug, 'asset': asset, 'tf': tf,
        'entry_price': entry_price, 'opp_price': opp_price,
        'max_post_price': max_post_price,
        'up_won': up_won, 'market_result': market_result,
        'tp1': tp1_hit, 'tp2': tp2_hit, 'tp3': tp3_hit,
        'revenue': revenue, 'pnl': net_pnl,
        'shares': shares, 'remaining_shares': remaining_shares,
        'n_entry_trades': len(up_entries),
        'n_post_trades': len(post_up_buys),
        'momentum_rising': momentum_rising,
        'opp_filtered': opp_price is not None,
        'entry_bucket': entry_bucket,
        'timing': timing,
    })

df_r = pd.DataFrame(results)
print("="*60)
print("MOTOR C BACKTEST RESULTS")
print("="*60)
print(f"Total simulated trades: {len(df_r)}")
print(f"With OPP_MIN filter: {df_r['opp_filtered'].sum()}")

if len(df_r) > 0:
    print(f"\nWIN RATE: {df_r['up_won'].mean():.3f} ({100*df_r['up_won'].mean():.1f}%)")
    print(f"TP1 hit rate: {df_r['tp1'].mean():.3f} ({100*df_r['tp1'].mean():.1f}%)")
    print(f"TP2 hit rate: {df_r['tp2'].mean():.3f} ({100*df_r['tp2'].mean():.1f}%)")
    print(f"TP3 hit rate: {df_r['tp3'].mean():.3f} ({100*df_r['tp3'].mean():.1f}%)")
    print(f"\nAvg P&L per trade: ${df_r['pnl'].mean():.4f}")
    print(f"Total P&L ({len(df_r)} trades): ${df_r['pnl'].sum():.4f}")
    print()
    print("By asset:")
    for a in ['btc','eth','sol','xrp']:
        sub = df_r[df_r['asset']==a]
        if len(sub) > 0:
            print(f"  {a}: n={len(sub)}, WR={sub['up_won'].mean():.3f}, TP1={sub['tp1'].mean():.3f}, avg_pnl=${sub['pnl'].mean():.4f}")
    print()
    print("Per-trade details:")
    print(df_r[['slug','asset','entry_price','opp_price','max_post_price','up_won','tp1','tp2','tp3','pnl']].to_string())
