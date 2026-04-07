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

bs15 = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_15m.json")
bn15 = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_15m_binance.json")
bs5  = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_5m.json")
bn5  = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_5m_binance.json")

with open("D:/claude/polybot/research/polymarket_btc_markets.json") as f:
    markets = json.load(f)

# Build outcome lookup: {start_ts: 1 (Up) or -1 (Down)}
outcome_map = {}
for m in markets:
    if m.get('winner') in ('Up','Down'):
        outcome_map[m['start_ts']] = 1 if m['winner'] == 'Up' else -1

print(f"Markets with known outcomes: {len(outcome_map)}")

# ---- MA computation functions ----
def sma(series, n):
    return series.rolling(n).mean()

def ema(series, n):
    return series.ewm(span=n, adjust=False).mean()

def wma(series, n):
    weights = np.arange(1, n+1)
    return series.rolling(n).apply(lambda x: np.dot(x, weights)/weights.sum(), raw=True)

def hma(series, n):
    half_n = max(int(n/2), 1)
    sqrt_n = max(int(np.sqrt(n)), 1)
    w1 = wma(series, half_n)
    w2 = wma(series, n)
    raw = 2*w1 - w2
    return wma(raw, sqrt_n)

def dema(series, n):
    e1 = ema(series, n)
    e2 = ema(e1, n)
    return 2*e1 - e2

def tema(series, n):
    e1 = ema(series, n)
    e2 = ema(e1, n)
    e3 = ema(e2, n)
    return 3*e1 - 3*e2 + e3

def vwap_daily(df):
    df = df.copy()
    df['date'] = pd.to_datetime(df['timestamp'], unit='s').dt.date
    df['tp'] = (df['high'] + df['low'] + df['close']) / 3
    df['tp_vol'] = df['tp'] * df['volume']
    df['cum_tpvol'] = df.groupby('date')['tp_vol'].cumsum()
    df['cum_vol'] = df.groupby('date')['volume'].cumsum()
    df['vwap'] = df['cum_tpvol'] / df['cum_vol']
    return df['vwap']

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
    k = k_raw.rolling(k_p).mean()
    return k

def bb_bands(close, period=20, std_mult=2.25):
    sma_v = close.rolling(period).mean()
    std_v = close.rolling(period).std()
    return sma_v + std_mult*std_v, sma_v - std_mult*std_v

WIN_NET = 0.4592
LOSS_NET = -0.5408
BREAKEVEN_WR = 0.52

def backtest_signals(signals_df, outcome_map, candle_period_s=900):
    wins = 0
    losses = 0
    trades = []
    for _, row in signals_df.iterrows():
        ts = int(row['timestamp'])
        sig = int(row['signal'])
        target_ts = ts + candle_period_s
        if target_ts in outcome_map:
            outcome = outcome_map[target_ts]
            won = (sig == outcome)
            trades.append({'ts': ts, 'signal': sig, 'outcome': outcome, 'won': won})
            if won:
                wins += 1
            else:
                losses += 1

    n = wins + losses
    if n == 0:
        return None

    wr = wins / n
    ev = wr * WIN_NET + (1-wr) * LOSS_NET
    z = (wr - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR*(1-BREAKEVEN_WR)/n)
    p_val_1t = 1 - stats.norm.cdf(z)
    pnl_stream = [WIN_NET if t['won'] else LOSS_NET for t in trades]
    sharpe = np.mean(pnl_stream) / (np.std(pnl_stream) + 1e-10) * np.sqrt(252 * 24 * 4)

    return {
        'n': n, 'wins': wins, 'losses': losses,
        'wr': wr, 'ev': ev, 'z': z, 'p_val': p_val_1t, 'sharpe': sharpe
    }

# ---- Build MA signals on Binance 15m ----
print("Computing MA signals on Binance 15m data...")
df = bn15.copy()
close = df['close']
df['vwap'] = vwap_daily(df)
vwap = df['vwap']

all_results = []

ma_configs = [
    ('SMA5',  sma(close, 5)),
    ('SMA8',  sma(close, 8)),
    ('SMA10', sma(close, 10)),
    ('SMA13', sma(close, 13)),
    ('SMA20', sma(close, 20)),
    ('SMA21', sma(close, 21)),
    ('SMA50', sma(close, 50)),
    ('EMA5',  ema(close, 5)),
    ('EMA8',  ema(close, 8)),
    ('EMA9',  ema(close, 9)),
    ('EMA13', ema(close, 13)),
    ('EMA20', ema(close, 20)),
    ('EMA21', ema(close, 21)),
    ('EMA34', ema(close, 34)),
    ('EMA50', ema(close, 50)),
    ('WMA5',  wma(close, 5)),
    ('WMA10', wma(close, 10)),
    ('WMA20', wma(close, 20)),
    ('HMA9',  hma(close, 9)),
    ('HMA14', hma(close, 14)),
    ('HMA21', hma(close, 21)),
    ('DEMA9',  dema(close, 9)),
    ('DEMA14', dema(close, 14)),
    ('DEMA21', dema(close, 21)),
    ('TEMA9',  tema(close, 9)),
    ('TEMA14', tema(close, 14)),
    ('TEMA21', tema(close, 21)),
    ('VWAP',  vwap),
]

# Price vs MA with threshold
for thresh in [0.001, 0.002, 0.005]:
    for ma_name, ma_series in ma_configs:
        sig = pd.DataFrame({'timestamp': df['timestamp']})
        sig['signal'] = 0
        sig.loc[close < ma_series * (1 - thresh), 'signal'] = 1
        sig.loc[close > ma_series * (1 + thresh), 'signal'] = -1
        sig = sig[sig['signal'] != 0].copy()
        result = backtest_signals(sig, outcome_map)
        if result and result['n'] >= 10:
            all_results.append({
                'type': 'PriceVsMA',
                'signal_name': f'{ma_name}_vs_price_t{thresh}',
                **result
            })

print(f"  PriceVsMA done: {len(all_results)} entries")

# MA slope + price position
for ma_name, ma_series in ma_configs:
    slope = ma_series.diff()
    for thres in [0.001, 0.002]:
        sig = pd.DataFrame({'timestamp': df['timestamp']})
        sig['signal'] = 0
        sig.loc[(slope > 0) & (close < ma_series * (1-thres)), 'signal'] = 1
        sig.loc[(slope < 0) & (close > ma_series * (1+thres)), 'signal'] = -1
        sig = sig[sig['signal'] != 0].copy()
        result = backtest_signals(sig, outcome_map)
        if result and result['n'] >= 10:
            all_results.append({
                'type': 'SlopeMA',
                'signal_name': f'{ma_name}_slope_t{thres}',
                **result
            })

print(f"  SlopeMA done: {len(all_results)} entries")

# MA cross signals
crosses = [
    ("EMA5", ema(close,5), "EMA20", ema(close,20)),
    ("EMA8", ema(close,8), "EMA21", ema(close,21)),
    ("EMA9", ema(close,9), "EMA21", ema(close,21)),
    ("EMA13", ema(close,13), "EMA50", ema(close,50)),
    ("SMA5", sma(close,5), "SMA20", sma(close,20)),
    ("HMA9", hma(close,9), "HMA21", hma(close,21)),
    ("EMA5", ema(close,5), "VWAP", vwap),
    ("close", close, "VWAP", vwap),
    ("EMA9", ema(close,9), "EMA34", ema(close,34)),
    ("EMA8", ema(close,8), "EMA34", ema(close,34)),
    ("DEMA9", dema(close,9), "DEMA21", dema(close,21)),
    ("TEMA9", tema(close,9), "TEMA21", tema(close,21)),
    ("WMA10", wma(close,10), "WMA20", wma(close,20)),
]

for fast_name, fast_series, slow_name, slow_series in crosses:
    cross_up = (fast_series > slow_series) & (fast_series.shift(1) <= slow_series.shift(1))
    cross_dn = (fast_series < slow_series) & (fast_series.shift(1) >= slow_series.shift(1))
    sig = pd.DataFrame({'timestamp': df['timestamp']})
    sig['signal'] = 0
    sig.loc[cross_up, 'signal'] = 1
    sig.loc[cross_dn, 'signal'] = -1
    sig = sig[sig['signal'] != 0].copy()
    result = backtest_signals(sig, outcome_map)
    if result and result['n'] >= 5:
        all_results.append({
            'type': 'MACross',
            'signal_name': f'{fast_name}x{slow_name}_cross',
            **result
        })

print(f"  MACross done: {len(all_results)} entries")

# VWAP specific signals
for vwap_thresh in [0.001, 0.002, 0.003, 0.005]:
    sig = pd.DataFrame({'timestamp': df['timestamp']})
    sig['signal'] = 0
    sig.loc[close < vwap * (1-vwap_thresh), 'signal'] = 1
    sig.loc[close > vwap * (1+vwap_thresh), 'signal'] = -1
    sig = sig[sig['signal'] != 0].copy()
    result = backtest_signals(sig, outcome_map)
    if result and result['n'] >= 5:
        all_results.append({
            'type': 'VWAP_only',
            'signal_name': f'VWAP_t{vwap_thresh}',
            **result
        })

# BB + StochRSI (baseline v2)
bb_upper, bb_lower = bb_bands(close, 20, 2.25)
stochrsi_k = stochrsi(close)

sig_v2 = pd.DataFrame({'timestamp': df['timestamp']})
sig_v2['signal'] = 0
sig_v2.loc[(close <= bb_lower) & (stochrsi_k < 20), 'signal'] = 1
sig_v2.loc[(close >= bb_upper) & (stochrsi_k > 80), 'signal'] = -1
sig_v2 = sig_v2[sig_v2['signal'] != 0].copy()
result_v2 = backtest_signals(sig_v2, outcome_map)
print(f"\nBaseline BB+StochRSI (Binance data): N={result_v2['n']}, WR={result_v2['wr']*100:.1f}%")
all_results.append({
    'type': 'BASELINE_v2',
    'signal_name': 'BB_StochRSI_v2_binance',
    **result_v2
})

# BB + MA filters
for ma_name, ma_series in ma_configs:
    sig = pd.DataFrame({'timestamp': df['timestamp']})
    sig['signal'] = 0
    sig.loc[(close <= bb_lower) & (stochrsi_k < 20) & (close < ma_series), 'signal'] = 1
    sig.loc[(close >= bb_upper) & (stochrsi_k > 80) & (close > ma_series), 'signal'] = -1
    sig = sig[sig['signal'] != 0].copy()
    result = backtest_signals(sig, outcome_map)
    if result and result['n'] >= 5:
        all_results.append({
            'type': 'BB_StochRSI_MA_filter',
            'signal_name': f'BB_StochRSI+{ma_name}_filter',
            **result
        })

print(f"  BB+MA filter done: {len(all_results)} entries")

# Convert to DataFrame
results_df = pd.DataFrame(all_results)
results_df = results_df.sort_values('wr', ascending=False)

print(f"\n=== TOP 20 MA Signals by WR (N>=10) ===")
top = results_df[results_df['n'] >= 10].head(20)
print(f"{'Signal':<50} {'N':>5} {'WR%':>7} {'EV':>8} {'Z':>6} {'p':>7} {'Sh':>6}")
for _, r in top.iterrows():
    sig_str = '*' if r['p_val'] < 0.05 else ' '
    print(f"{r['signal_name'][:50]:<50} {r['n']:>5} {r['wr']*100:>6.1f}% {r['ev']:>+8.4f} {r['z']:>6.2f} {r['p_val']:>7.4f} {r['sharpe']:>6.3f} {sig_str}")

results_df.to_csv("D:/claude/polybot/research/ma_backtest_full.csv", index=False)
print(f"\nSaved ma_backtest_full.csv ({len(results_df)} rows)")

# Best signal overall
best_sig = results_df[(results_df['n'] >= 15) & (results_df['p_val'] < 0.05)].head(1)
print(f"\nBest significant signal (N>=15):")
for _, r in best_sig.iterrows():
    print(f"  {r['signal_name']}: N={r['n']}, WR={r['wr']*100:.1f}%, EV={r['ev']:+.4f}, p={r['p_val']:.4f}")

print("\nDone MA analysis.")
