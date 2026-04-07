import sys
sys.stdout.reconfigure(encoding='utf-8')
import json, numpy as np, pandas as pd
from scipy import stats

def load_ohlcv(path):
    with open(path) as f:
        d = json.load(f)
    df = pd.DataFrame(d)
    df['timestamp'] = df['timestamp'].astype(int)
    for col in ['open','high','low','close','volume']:
        df[col] = df[col].astype(float)
    return df.sort_values('timestamp').reset_index(drop=True)

bn15 = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_15m_binance.json")
bn5  = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_5m_binance.json")

with open("D:/claude/polybot/research/polymarket_btc_markets.json") as f:
    markets = json.load(f)

outcome_map_15m = {}
for m in markets:
    if m.get('winner') in ('Up','Down'):
        outcome_map_15m[m['start_ts']] = 1 if m['winner'] == 'Up' else -1

WIN_NET = 0.4592
LOSS_NET = -0.5408
BREAKEVEN_WR = 0.52

def backtest_signals(signals_df, outcome_map, candle_period_s=900):
    wins = 0; losses = 0; trades = []
    for _, row in signals_df.iterrows():
        ts = int(row['timestamp'])
        sig = int(row['signal'])
        target_ts = ts + candle_period_s
        if target_ts in outcome_map:
            outcome = outcome_map[target_ts]
            won = (sig == outcome)
            trades.append({'ts': ts, 'won': won})
            if won: wins += 1
            else: losses += 1
    n = wins + losses
    if n == 0: return None
    wr = wins / n
    ev = wr * WIN_NET + (1-wr) * LOSS_NET
    z = (wr - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR*(1-BREAKEVEN_WR)/n)
    p_val_1t = 1 - stats.norm.cdf(z)
    return {'n': n, 'wr': wr, 'ev': ev, 'z': z, 'p_val': p_val_1t}

def stochrsi(close, rsi_p=14, stoch_p=14, k_p=3):
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=rsi_p-1, adjust=False).mean()
    avg_loss = loss.ewm(com=rsi_p-1, adjust=False).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100/(1+rs))
    rsi_min = rsi.rolling(stoch_p).min()
    rsi_max = rsi.rolling(stoch_p).max()
    k_raw = 100 * (rsi - rsi_min) / (rsi_max - rsi_min + 1e-10)
    return k_raw.rolling(k_p).mean()

def atr(df, period=14):
    high = df['high']; low = df['low']; close = df['close']
    tr = pd.concat([
        high - low,
        (high - close.shift(1)).abs(),
        (low - close.shift(1)).abs()
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean()

# 15min baseline
close_15 = bn15['close']
sma_15 = close_15.rolling(20).mean()
std_15 = close_15.rolling(20).std()
bb_upper_15 = sma_15 + 2.25 * std_15
bb_lower_15 = sma_15 - 2.25 * std_15
k_15 = stochrsi(close_15)
sig_15m = bn15[['timestamp']].copy()
sig_15m['signal'] = 0
sig_15m.loc[(close_15 <= bb_lower_15) & (k_15 < 20), 'signal'] = 1
sig_15m.loc[(close_15 >= bb_upper_15) & (k_15 > 80), 'signal'] = -1
sig_15m = sig_15m[sig_15m['signal'] != 0].copy()

r_15m = backtest_signals(sig_15m, outcome_map_15m, 900)
print("=== 15min BB+StochRSI signal (Binance) ===")
print(f"N={r_15m['n']}, WR={r_15m['wr']*100:.1f}%, EV={r_15m['ev']:+.4f}, p={r_15m['p_val']:.4f}")

# 5min signal on Binance 5m data
df5 = bn5.copy()
close5 = df5['close']
sma5 = close5.rolling(20).mean()
std5 = close5.rolling(20).std()
bb5_upper = sma5 + 2.25 * std5
bb5_lower = sma5 - 2.25 * std5
k5 = stochrsi(close5)
df5['signal'] = 0
df5.loc[(close5 <= bb5_lower) & (k5 < 20), 'signal'] = 1
df5.loc[(close5 >= bb5_upper) & (k5 > 80), 'signal'] = -1
signals_5m = df5[df5['signal'] != 0][['timestamp','signal']].copy()

print(f"\n5min signals generated: {len(signals_5m)}")

def next_15m(ts):
    return (ts // 900 + 1) * 900

signals_5m['target_ts'] = signals_5m['timestamp'].apply(next_15m)
signals_5m['has_outcome'] = signals_5m['target_ts'].isin(outcome_map_15m)
print(f"With 15m outcome: {signals_5m['has_outcome'].sum()}")

wins = losses = 0
for _, row in signals_5m[signals_5m['has_outcome']].iterrows():
    outcome = outcome_map_15m[row['target_ts']]
    won = (int(row['signal']) == outcome)
    if won: wins += 1
    else: losses += 1

n_5m = wins + losses
wr_5m = ev_5m = z_5m = p_5m = None
if n_5m > 0:
    wr_5m = wins / n_5m
    ev_5m = wr_5m * WIN_NET + (1-wr_5m) * LOSS_NET
    z_5m = (wr_5m - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR*(1-BREAKEVEN_WR)/n_5m)
    p_5m = 1 - stats.norm.cdf(z_5m)
    print(f"\n=== 5min BB+StochRSI -> 15min market ===")
    print(f"N={n_5m}, WR={wr_5m*100:.1f}%, EV={ev_5m:+.4f}, Z={z_5m:.2f}, p={p_5m:.4f}")

# ATR segmentation on 5min
df5_with_atr = df5.copy()
df5_with_atr['atr_val'] = atr(df5_with_atr)
atr_map = df5_with_atr.set_index('timestamp')['atr_val']
signals_valid = signals_5m[signals_5m['has_outcome']].copy()
signals_valid['atr'] = signals_valid['timestamp'].map(atr_map)

print("\n=== 5min signals by ATR ===")
for lo, hi, label in [(0, 30, 'ATR<30 (low)'), (30, 80, 'ATR 30-80 (mid)'), (80, 9999, 'ATR>80 (high)')]:
    seg = signals_valid[(signals_valid['atr'] >= lo) & (signals_valid['atr'] < hi)]
    if len(seg) == 0:
        print(f"{label}: N=0")
        continue
    w = sum(1 for _, r in seg.iterrows() if outcome_map_15m.get(r['target_ts'], 0) == int(r['signal']))
    wr_seg = w / len(seg)
    print(f"{label}: N={len(seg)}, WR={wr_seg*100:.1f}%")

# Combined: 15m + 5m same direction
print("\n=== Combined: 15min AND 5min both fire same direction ===")
combined = []
for _, row_15 in sig_15m.iterrows():
    ts_15 = int(row_15['timestamp'])
    sig_15 = int(row_15['signal'])
    window_5m = signals_5m[(signals_5m['timestamp'] >= ts_15 - 600) &
                           (signals_5m['timestamp'] <= ts_15)]
    if len(window_5m) > 0 and (window_5m['signal'] == sig_15).any():
        combined.append({'timestamp': ts_15, 'signal': sig_15})

combined_df = pd.DataFrame(combined)
if len(combined_df) > 0:
    r_combined = backtest_signals(combined_df, outcome_map_15m, 900)
    print(f"Dual TF signals: {len(combined_df)}, with outcomes: {r_combined['n'] if r_combined else 0}")
    if r_combined:
        print(f"WR={r_combined['wr']*100:.1f}%, EV={r_combined['ev']:+.4f}, p={r_combined['p_val']:.4f}")
else:
    print("No dual-TF signals")

# Contradictions: 15m says one direction, 5m says opposite
contradictions = []
for _, row_15 in sig_15m.iterrows():
    ts_15 = int(row_15['timestamp'])
    sig_15 = int(row_15['signal'])
    window_5m = signals_5m[(signals_5m['timestamp'] >= ts_15 - 600) &
                           (signals_5m['timestamp'] <= ts_15)]
    if len(window_5m) > 0 and (window_5m['signal'] == -sig_15).any():
        contradictions.append({'timestamp': ts_15, 'signal_15': sig_15})

print(f"\nContradictions (15m vs 5m opposite): {len(contradictions)}")

print("\n=== Final Summary ===")
print(f"15min BB+StochRSI: N={r_15m['n']}, WR={r_15m['wr']*100:.1f}%, EV={r_15m['ev']:+.4f}")
if n_5m:
    print(f"5min  BB+StochRSI (->15m market): N={n_5m}, WR={wr_5m*100:.1f}%, EV={ev_5m:+.4f}")
if combined_df is not None and len(combined_df) > 0 and r_combined:
    print(f"Dual TF agreement: N={r_combined['n']}, WR={r_combined['wr']*100:.1f}%, EV={r_combined['ev']:+.4f}")
