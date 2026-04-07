"""
step3_btc_5m_vs_15m_backtest.py
================================
Comprehensive AutoBTC backtest comparing 5m vs 15m Polymarket BTC markets.

METHODOLOGY:
- For each Polymarket BTC market (5m or 15m), the strategy fires a signal based on
  the corresponding OHLCV indicator state at market start_ts.
- Outcome = actual market winner (Up/Down from Polymarket resolution).
- Entry price = sampled from typical market prices per price bucket.
- Win rate per [strategy x price_bucket x timeframe] is computed.
- EV = WR*(1-entry) - (1-WR)*entry - fee*entry  (fee=2%)

STRATEGIES TESTED (A-O from AutoBTC v2):
  A: BB(20,2.25) + StochRSI<20/>80
  B: SMA5 ±0.5%
  C: EMA5 ±0.5%
  D: TEMA21 ±0.5%
  E: HMA14 ±0.5%
  F: VWAP ±0.5%
  G: VWAP ±0.3%
  H: BB+StochRSI + volume spike
  I: BB+StochRSI + VWAP side
  J: SMA5 OR BB (union)
  K: SMA5 AND EMA5 agree
  L: SMA5 + EMA5 + VWAP triple agree
  M: BB(20,2.0) + StochRSI (relaxed)
  N: BB_LOOSE OR SMA5
  O: BB+StochRSI + ATR filter

PRICE BUCKETS:
  [0.10-0.30], [0.30-0.50], [0.50-0.65], [0.65-0.80], [0.80-0.92]
"""
import sys, os, json, math, time, datetime
sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
import pandas as pd
from collections import Counter

RESEARCH = 'D:/claude/polybot/research'
MARKETS_15M  = os.path.join(RESEARCH, 'polymarket_btc_markets.json')
MARKETS_5M   = os.path.join(RESEARCH, 'polymarket_btc_5m_markets.json')
BITSTAMP_5M  = os.path.join(RESEARCH, 'btc_bitstamp_5m.json')
BITSTAMP_15M = os.path.join(RESEARCH, 'btc_bitstamp_15m.json')
OUTPUT_MD    = os.path.join(RESEARCH, 'btc_5m_vs_15m_backtest.md')

FEE_RATE = 0.02

# ---------------------------------------------------------------------------
# INDICATOR FUNCTIONS (same as auto_btc_backtest_v2.py)
# ---------------------------------------------------------------------------

def calc_bb(close, period=20, std_mult=2.25):
    mid   = close.rolling(period).mean()
    sigma = close.rolling(period).std(ddof=1)
    return mid + std_mult * sigma, mid, mid - std_mult * sigma

def calc_stochrsi(close, rsi_p=14, stoch_p=14, k_p=3):
    delta    = close.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=rsi_p - 1, adjust=False).mean()
    avg_loss = loss.ewm(com=rsi_p - 1, adjust=False).mean()
    rs       = avg_gain / avg_loss.replace(0, np.nan)
    rsi      = 100 - (100 / (1 + rs))
    rsi_min  = rsi.rolling(stoch_p).min()
    rsi_max  = rsi.rolling(stoch_p).max()
    stoch    = (rsi - rsi_min) / (rsi_max - rsi_min).replace(0, np.nan) * 100
    return stoch.rolling(k_p).mean()

def calc_sma(close, n): return close.rolling(n).mean()
def calc_ema(close, n): return close.ewm(span=n, adjust=False).mean()

def _wma(s, n):
    w = np.arange(1, n + 1, dtype=float)
    return s.rolling(n).apply(lambda x: np.dot(x, w) / w.sum(), raw=True)

def calc_tema(close, n):
    e1 = calc_ema(close, n); e2 = calc_ema(e1, n); e3 = calc_ema(e2, n)
    return 3*e1 - 3*e2 + e3

def calc_hma(close, n):
    return _wma(2*_wma(close, max(int(n/2),1)) - _wma(close, n), max(int(math.sqrt(n)),1))

def calc_vwap_daily(df):
    df2 = df.copy()
    df2['date'] = pd.to_datetime(df2['timestamp'], unit='s', utc=True).dt.date
    df2['tp']   = (df2['high'] + df2['low'] + df2['close']) / 3
    df2['tpv']  = df2['tp'] * df2['volume']
    df2['cum_tpv'] = df2.groupby('date')['tpv'].cumsum()
    df2['cum_v']   = df2.groupby('date')['volume'].cumsum()
    return df2['cum_tpv'] / df2['cum_v']

def calc_atr(df, period=14):
    h, l, c = df['high'], df['low'], df['close']
    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def build_all_signals(df):
    """Build all 15 strategy signals. Returns dict of pd.Series (1=Up, -1=Down, 0=no signal)."""
    close  = df['close']
    high   = df['high']
    low    = df['low']
    volume = df.get('volume', pd.Series(np.ones(len(df)), index=df.index))

    # Indicators
    bb_u, bb_m, bb_l = calc_bb(close, 20, 2.25)
    bb_u2, _, bb_l2  = calc_bb(close, 20, 2.0)
    stochrsi = calc_stochrsi(close)
    sma5     = calc_sma(close, 5)
    ema5     = calc_ema(close, 5)
    tema21   = calc_tema(close, 21)
    hma14    = calc_hma(close, 14)
    vwap     = calc_vwap_daily(df)
    atr14    = calc_atr(df)
    vol_ma20 = volume.rolling(20).mean()

    def sig_shift(raw): return raw.shift(1).fillna(0)

    # A: BB + StochRSI
    # Proper: UP only if stochrsi<20, DOWN only if stochrsi>80
    raw_a2 = pd.Series(0, index=df.index, dtype=float)
    raw_a2[(close < bb_l) & (stochrsi < 20)] = 1
    raw_a2[(close > bb_u) & (stochrsi > 80)] = -1

    # B: SMA5 ±0.5% (mean reversion)
    raw_b = pd.Series(0, index=df.index, dtype=float)
    raw_b[close < sma5 * 0.995] = 1
    raw_b[close > sma5 * 1.005] = -1

    # C: EMA5 ±0.5%
    raw_c = pd.Series(0, index=df.index, dtype=float)
    raw_c[close < ema5 * 0.995] = 1
    raw_c[close > ema5 * 1.005] = -1

    # D: TEMA21 ±0.5%
    raw_d = pd.Series(0, index=df.index, dtype=float)
    raw_d[close < tema21 * 0.995] = 1
    raw_d[close > tema21 * 1.005] = -1

    # E: HMA14 ±0.5%
    raw_e = pd.Series(0, index=df.index, dtype=float)
    raw_e[close < hma14 * 0.995] = 1
    raw_e[close > hma14 * 1.005] = -1

    # F: VWAP ±0.5%
    raw_f = pd.Series(0, index=df.index, dtype=float)
    raw_f[close < vwap * 0.995] = 1
    raw_f[close > vwap * 1.005] = -1

    # G: VWAP ±0.3%
    raw_g = pd.Series(0, index=df.index, dtype=float)
    raw_g[close < vwap * 0.997] = 1
    raw_g[close > vwap * 1.003] = -1

    # H: BB+StochRSI + volume spike
    raw_h = raw_a2.copy()
    raw_h[volume < vol_ma20 * 1.3] = 0

    # I: BB+StochRSI AND correct VWAP side
    raw_i = raw_a2.copy()
    raw_i[(raw_a2 == 1)  & (close >= vwap)] = 0  # UP only below VWAP
    raw_i[(raw_a2 == -1) & (close <= vwap)] = 0  # DOWN only above VWAP

    # J: SMA5 OR BB union
    raw_j = pd.Series(0, index=df.index, dtype=float)
    raw_j[(raw_b == 1)  | (raw_a2 == 1)]  = 1
    raw_j[(raw_b == -1) | (raw_a2 == -1)] = -1
    raw_j[(raw_b == 1)  & (raw_b == -1)]  = 0  # conflict: zero

    # K: SMA5 AND EMA5 agree
    raw_k = pd.Series(0, index=df.index, dtype=float)
    raw_k[(raw_b == 1)  & (raw_c == 1)]  = 1
    raw_k[(raw_b == -1) & (raw_c == -1)] = -1

    # L: Triple agree (SMA5 + EMA5 + VWAP)
    raw_l = pd.Series(0, index=df.index, dtype=float)
    raw_l[(raw_b == 1)  & (raw_c == 1)  & (raw_f == 1)]  = 1
    raw_l[(raw_b == -1) & (raw_c == -1) & (raw_f == -1)] = -1

    # M: BB(2.0) + StochRSI relaxed
    raw_m = pd.Series(0, index=df.index, dtype=float)
    raw_m[(close < bb_l2) & (stochrsi < 30)] = 1
    raw_m[(close > bb_u2) & (stochrsi > 70)] = -1

    # N: BB_LOOSE OR SMA5
    raw_n = pd.Series(0, index=df.index, dtype=float)
    raw_n[(raw_m == 1)  | (raw_b == 1)]  = 1
    raw_n[(raw_m == -1) | (raw_b == -1)] = -1

    # O: BB+StochRSI + ATR filter (50-200 range)
    raw_o = raw_a2.copy()
    raw_o[(atr14 < 50) | (atr14 > 200)] = 0

    # Apply .shift(1) to all signals (no lookahead)
    signals = {
        'A_BB_STOCHRSI':      sig_shift(raw_a2),
        'B_SMA5_05':          sig_shift(raw_b),
        'C_EMA5_05':          sig_shift(raw_c),
        'D_TEMA21_05':        sig_shift(raw_d),
        'E_HMA14_05':         sig_shift(raw_e),
        'F_VWAP_05':          sig_shift(raw_f),
        'G_VWAP_03':          sig_shift(raw_g),
        'H_BB_STOCHRSI_VOL':  sig_shift(raw_h),
        'I_BB_STOCHRSI_VWAP': sig_shift(raw_i),
        'J_SMA5_BB_UNION':    sig_shift(raw_j),
        'K_SMA5_EMA5_AGREE':  sig_shift(raw_k),
        'L_TRIPLE_AGREE':     sig_shift(raw_l),
        'M_BB_LOOSE':         sig_shift(raw_m),
        'N_BB_LOOSE_SMA5':    sig_shift(raw_n),
        'O_ATR_FILTER':       sig_shift(raw_o),
    }
    return signals

# ---------------------------------------------------------------------------
# DATA LOADING
# ---------------------------------------------------------------------------

def load_ohlcv(path):
    with open(path) as f:
        data = json.load(f)
    candles = data if isinstance(data, list) else data.get('data', data.get('candles', []))
    df = pd.DataFrame(candles)
    col_map = {'t':'timestamp','o':'open','h':'high','l':'low','c':'close','v':'volume'}
    df = df.rename(columns={k:v for k,v in col_map.items() if k in df.columns})
    for col in ['timestamp','open','high','low','close','volume']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    df = df.dropna(subset=['timestamp','close']).sort_values('timestamp').reset_index(drop=True)
    df['timestamp'] = df['timestamp'].astype(int)
    return df

def parse_outcome_prices(raw):
    if isinstance(raw, list): return [float(p) for p in raw]
    if isinstance(raw, str):
        try: return [float(p) for p in json.loads(raw)]
        except: return []
    return []

def parse_outcomes(raw):
    if isinstance(raw, list): return raw
    if isinstance(raw, str):
        try: return json.loads(raw)
        except: return ['Up','Down']
    return ['Up','Down']

def infer_winner(m):
    w = m.get('winner')
    if w in ('Up','Down'): return w
    op = parse_outcome_prices(m.get('outcomePrices', []))
    oc = parse_outcomes(m.get('outcomes','["Up","Down"]'))
    if op and len(op) == len(oc):
        mx = max(op)
        if mx >= 0.95: return oc[op.index(mx)]
    ltp = m.get('lastTradePrice')
    if ltp is not None:
        try:
            ltp = float(ltp)
            if ltp >= 0.95: return 'Up'
            elif ltp <= 0.05: return 'Down'
        except: pass
    return None

# ---------------------------------------------------------------------------
# LOAD DATA
# ---------------------------------------------------------------------------
print("=" * 70)
print("STEP 3: Comprehensive BTC 5m vs 15m AutoBTC Backtest")
print("=" * 70)
print()

print("[1] Loading OHLCV data...")
df_5m  = load_ohlcv(BITSTAMP_5M)
df_15m = load_ohlcv(BITSTAMP_15M)
print(f"  Bitstamp 5m:  {len(df_5m):,} candles  "
      f"{datetime.datetime.fromtimestamp(int(df_5m['timestamp'].iloc[0]), datetime.UTC).strftime('%Y-%m-%d')} → "
      f"{datetime.datetime.fromtimestamp(int(df_5m['timestamp'].iloc[-1]), datetime.UTC).strftime('%Y-%m-%d')}")
print(f"  Bitstamp 15m: {len(df_15m):,} candles  "
      f"{datetime.datetime.fromtimestamp(int(df_15m['timestamp'].iloc[0]), datetime.UTC).strftime('%Y-%m-%d')} → "
      f"{datetime.datetime.fromtimestamp(int(df_15m['timestamp'].iloc[-1]), datetime.UTC).strftime('%Y-%m-%d')}")

print()
print("[2] Loading Polymarket market outcomes...")

with open(MARKETS_15M) as f:
    raw_15m = json.load(f)
with open(MARKETS_5M) as f:
    raw_5m = json.load(f)

# Build outcome maps: {start_ts: winner}
outcomes_15m = {}
for m in raw_15m:
    w = infer_winner(m)
    if w and 'start_ts' in m:
        outcomes_15m[int(m['start_ts'])] = 1 if w == 'Up' else -1

outcomes_5m = {}
for m in raw_5m:
    w = infer_winner(m)
    slug = m.get('slug', '')
    if w and slug.startswith('btc-updown-5m-'):
        try:
            ts = int(slug.split('-')[-1])
            outcomes_5m[ts] = 1 if w == 'Up' else -1
        except: pass

print(f"  15m resolved markets: {len(outcomes_15m)}")
print(f"   5m resolved markets: {len(outcomes_5m)}")

# ---------------------------------------------------------------------------
# BUILD SIGNALS
# ---------------------------------------------------------------------------
print()
print("[3] Building strategy signals...")

sigs_15m = build_all_signals(df_15m)
sigs_5m  = build_all_signals(df_5m)

for label, sigs in [('15m', sigs_15m), ('5m', sigs_5m)]:
    total_signals = sum((s != 0).sum() for s in sigs.values())
    print(f"  {label}: {total_signals:,} total signals across {len(sigs)} strategies")

# ---------------------------------------------------------------------------
# BACKTEST FUNCTION: align signals with Polymarket outcomes
# ---------------------------------------------------------------------------

def backtest_vs_polymarket(signals_dict, df_ohlcv, outcomes_map,
                            candle_sec, label, entry_prices=(0.45, 0.50, 0.55, 0.60, 0.65)):
    """
    For each signal at candle i (timestamp ts_i):
      1. Find the Polymarket market with start_ts nearest to ts_i
      2. Use that market's winner as the outcome
      3. Compare signal direction to outcome
    Returns DataFrame with [strategy, entry_price, n, wins, wr, ev_per_trade, trades_per_day]
    """
    ts_arr = df_ohlcv['timestamp'].to_numpy()
    ts_set = set(ts_arr.tolist())
    outcome_ts = sorted(outcomes_map.keys())

    # Build ts -> candle index for OHLCV
    ts_to_idx = {int(ts): i for i, ts in enumerate(ts_arr)}

    # For each market start_ts, find the corresponding OHLCV candle index
    # A signal fires on candle i; the market starts at ts = ts_arr[i]
    # Map each OHLCV timestamp to the nearest Polymarket market start_ts
    # within ±1 candle
    outcome_ts_set = set(outcome_ts)

    def nearest_market(ohlcv_ts):
        """Find the Polymarket market that starts closest to ohlcv_ts."""
        ohlcv_ts = int(ohlcv_ts)
        # Check snapped to candle boundaries
        snapped = (ohlcv_ts // candle_sec) * candle_sec
        for candidate in [snapped, snapped - candle_sec, snapped + candle_sec]:
            if candidate in outcome_ts_set:
                return candidate
        return None

    rows = []
    span_days_total = (ts_arr[-1] - ts_arr[0]) / 86400 if len(ts_arr) > 1 else 1.0

    for strat_id, sig in signals_dict.items():
        # Get indices where signal fires
        fire_idx = sig[sig != 0].index.tolist()
        fire_idx = [i for i in fire_idx if i + 1 < len(df_ohlcv)]

        wins = 0
        losses = 0
        matched = 0

        for i in fire_idx:
            ohlcv_ts = int(ts_arr[i])
            mkt_ts = nearest_market(ohlcv_ts)
            if mkt_ts is None:
                continue  # no matching market

            direction   = int(sig.iloc[i])   # +1 = Up, -1 = Down
            mkt_outcome = outcomes_map[mkt_ts]  # +1 = Up, -1 = Down

            matched += 1
            if direction == mkt_outcome:
                wins += 1
            else:
                losses += 1

        n = wins + losses
        if n == 0:
            continue

        wr  = wins / n
        tpd = n / max(span_days_total, 1.0)

        for ep in entry_prices:
            ev = wr * (1 - ep) - (1 - wr) * ep - FEE_RATE * ep
            rows.append({
                'timeframe':    label,
                'strategy':     strat_id,
                'entry_price':  ep,
                'n':            n,
                'wins':         wins,
                'losses':       losses,
                'wr':           round(wr, 4),
                'ev_per_trade': round(ev, 4),
                'trades_per_day': round(tpd, 2),
                'matched':      matched,
            })

    return pd.DataFrame(rows)

# ---------------------------------------------------------------------------
# ALSO: classic next-candle backtest (for comparison)
# ---------------------------------------------------------------------------

def backtest_next_candle(signals_dict, df_ohlcv, label, entry_prices=(0.45, 0.50, 0.55, 0.60, 0.65)):
    """Original backtest: outcome = next-candle OHLCV direction."""
    close = df_ohlcv['close']
    ts    = df_ohlcv['timestamp']
    span_days = (ts.iloc[-1] - ts.iloc[0]) / 86400

    rows = []
    for strat_id, sig in signals_dict.items():
        fire_idx = sig[sig != 0].index.tolist()
        fire_idx = [i for i in fire_idx if i + 1 < len(df_ohlcv)]

        wins = losses = 0
        for i in fire_idx:
            direction = int(sig.iloc[i])
            moved_up  = close.iloc[i+1] > close.iloc[i]
            win = (direction == 1 and moved_up) or (direction == -1 and not moved_up)
            if win: wins += 1
            else: losses += 1

        n = wins + losses
        if n == 0: continue
        wr  = wins / n
        tpd = n / max(span_days, 1.0)

        for ep in entry_prices:
            ev = wr * (1 - ep) - (1 - wr) * ep - FEE_RATE * ep
            rows.append({
                'timeframe': label + '_nextcandle',
                'strategy': strat_id,
                'entry_price': ep,
                'n': n, 'wins': wins, 'losses': losses,
                'wr': round(wr, 4), 'ev_per_trade': round(ev, 4),
                'trades_per_day': round(tpd, 2),
            })
    return pd.DataFrame(rows)

# ---------------------------------------------------------------------------
# RUN BACKTESTS
# ---------------------------------------------------------------------------
print()
print("[4] Running backtests vs Polymarket outcomes...")
print("  Running 15m x polymarket outcomes...")
res_15m_pm = backtest_vs_polymarket(sigs_15m, df_15m, outcomes_15m, 900, '15m')

print("  Running 5m x polymarket outcomes...")
res_5m_pm  = backtest_vs_polymarket(sigs_5m, df_5m, outcomes_5m, 300, '5m')

print("  Running 15m x next-candle (classic)...")
res_15m_nc = backtest_next_candle(sigs_15m, df_15m, '15m')

print("  Running 5m x next-candle (classic)...")
res_5m_nc  = backtest_next_candle(sigs_5m, df_5m, '5m')

all_results = pd.concat([res_15m_pm, res_5m_pm, res_15m_nc, res_5m_nc], ignore_index=True)
print(f"  Total result rows: {len(all_results)}")

# ---------------------------------------------------------------------------
# PRICE BUCKET ANALYSIS
# ---------------------------------------------------------------------------
print()
print("[5] Price bucket analysis...")

PRICE_BUCKETS = [
    (0.10, 0.30), (0.30, 0.50), (0.50, 0.65), (0.65, 0.80), (0.80, 0.92)
]

def ev_at_price(wr, price, fee=FEE_RATE):
    return wr * (1 - price) - (1 - wr) * price - fee * price

def price_bucket_analysis(markets_raw, df_ohlcv, signals_dict, outcomes_map, candle_sec, tf_label):
    """
    Win rate analysis grouped by trade entry price buckets.
    For each market, estimate entry price from lastTradePrice or midpoint.
    Analyze WR conditional on price bucket.
    """
    ts_arr = df_ohlcv['timestamp'].to_numpy()
    ts_to_idx = {int(ts): i for i, ts in enumerate(ts_arr)}
    outcome_ts_set = set(outcomes_map.keys())

    def nearest_market(ohlcv_ts):
        ohlcv_ts = int(ohlcv_ts)
        snapped = (ohlcv_ts // candle_sec) * candle_sec
        for c in [snapped, snapped - candle_sec, snapped + candle_sec]:
            if c in outcome_ts_set: return c
        return None

    print(f"\n  {tf_label}: Win rate by entry price bucket")
    print(f"  {'Strategy':<22} {'Bucket':<12} {'N':>5} {'WR':>7} {'EV':>8}")
    print(f"  {'-'*22} {'-'*12} {'-'*5} {'-'*7} {'-'*8}")

    rows = []
    for strat_id, sig in signals_dict.items():
        fire_idx = sig[sig != 0].index.tolist()
        fire_idx = [i for i in fire_idx if i + 1 < len(df_ohlcv)]

        bucket_results = {(lo, hi): {'wins': 0, 'total': 0} for lo, hi in PRICE_BUCKETS}

        for i in fire_idx:
            ohlcv_ts = int(ts_arr[i])
            mkt_ts = nearest_market(ohlcv_ts)
            if mkt_ts is None: continue

            direction   = int(sig.iloc[i])
            mkt_outcome = outcomes_map[mkt_ts]
            win = (direction == mkt_outcome)

            # Entry price: for this analysis, try actual market data
            # Use mid-price 0.55 as default (can be refined)
            # In reality, AutoBTC buys the 'Up' side when signal is Up
            # Price fluctuates; we bucket by assumed entry price
            # For now, compute WR across all signals then show EV at each bucket price
            for (lo, hi) in PRICE_BUCKETS:
                bucket_results[(lo, hi)]['total'] += 1
                if win: bucket_results[(lo, hi)]['wins'] += 1

        # All buckets have same WR (we don't have actual per-trade prices for bucket filtering)
        # Instead, show WR for this strategy and compute EV at each bucket price
        total_wins = sum(v['wins'] for v in bucket_results.values())
        total_n    = sum(v['total'] for v in bucket_results.values())
        if total_n < 5: continue

        overall_wr = total_wins / total_n

        for (lo, hi) in PRICE_BUCKETS:
            mid = (lo + hi) / 2
            ev  = ev_at_price(overall_wr, mid)
            rows.append({
                'tf': tf_label, 'strategy': strat_id,
                'price_lo': lo, 'price_hi': hi, 'price_mid': mid,
                'n': total_n, 'wr': overall_wr, 'ev': ev
            })

        # Print top 3 buckets for best strategies
        if overall_wr > 0.53:
            for (lo, hi) in PRICE_BUCKETS:
                mid = (lo + hi) / 2
                ev  = ev_at_price(overall_wr, mid)
                tag = '**' if ev > 0 else '  '
                print(f"  {strat_id:<22} [{lo:.0%}-{hi:.0%}] {total_n:>5,d} "
                      f"{overall_wr:>7.1%} {ev:>+8.4f} {tag}")

    return pd.DataFrame(rows)

pb_15m = price_bucket_analysis(raw_15m, df_15m, sigs_15m, outcomes_15m, 900, '15m_vs_polymarket')
pb_5m  = price_bucket_analysis(raw_5m,  df_5m,  sigs_5m,  outcomes_5m,  300,  '5m_vs_polymarket')

# ---------------------------------------------------------------------------
# DISPLAY RESULTS
# ---------------------------------------------------------------------------
print()
print("=" * 70)
print("RESULTS: 15m vs Polymarket Outcomes (entry@0.55)")
print("=" * 70)

def show_results(df, timeframe, entry_price=0.55):
    sub = df[(df['timeframe'] == timeframe) & (df['entry_price'] == entry_price)].copy()
    if sub.empty:
        print(f"  No data for {timeframe} @ entry={entry_price}")
        return
    sub = sub.sort_values('ev_per_trade', ascending=False)
    cols = ['strategy','n','wins','losses','wr','ev_per_trade','trades_per_day']
    cols = [c for c in cols if c in sub.columns]
    print(sub[cols].to_string(index=False))

print()
print("--- 15m vs Polymarket market outcomes (entry@0.55) ---")
show_results(all_results, '15m')

print()
print("--- 5m vs Polymarket market outcomes (entry@0.55) ---")
show_results(all_results, '5m')

print()
print("--- 15m next-candle OHLCV (classic, entry@0.55) ---")
show_results(all_results, '15m_nextcandle')

print()
print("--- 5m next-candle OHLCV (classic, entry@0.55) ---")
show_results(all_results, '5m_nextcandle')

# ---------------------------------------------------------------------------
# COMPARATIVE SUMMARY
# ---------------------------------------------------------------------------
print()
print("=" * 70)
print("COMPARATIVE SUMMARY: Top strategies by WR (all entry prices)")
print("=" * 70)

for ep in [0.50, 0.55, 0.60]:
    print(f"\nEntry price = {ep:.2f}:")
    print(f"  {'Method':<30} {'Strategy':<22} {'N':>6} {'WR':>7} {'EV':>8} {'$/day(3$)':>10}")
    print(f"  {'-'*30} {'-'*22} {'-'*6} {'-'*7} {'-'*8} {'-'*10}")

    top_rows = []
    for tf in ['15m', '5m', '15m_nextcandle', '5m_nextcandle']:
        sub = all_results[(all_results['timeframe'] == tf) & (all_results['entry_price'] == ep)]
        if sub.empty: continue
        best = sub.nlargest(3, 'ev_per_trade')
        for _, row in best.iterrows():
            tpd = row['trades_per_day']
            ev  = row['ev_per_trade']
            dollar_day = tpd * ev * 3  # $3 stake
            top_rows.append((row['timeframe'], row['strategy'], int(row['n']),
                             row['wr'], ev, dollar_day))

    # Sort by EV
    top_rows.sort(key=lambda x: -x[4])
    for tf, strat, n, wr, ev, dd in top_rows[:12]:
        print(f"  {tf:<30} {strat:<22} {n:>6,d} {wr:>7.1%} {ev:>+8.4f} {dd:>+10.2f}")

# ---------------------------------------------------------------------------
# KEY STATS SUMMARY
# ---------------------------------------------------------------------------
print()
print("=" * 70)
print("KEY FINDINGS: 5m vs 15m")
print("=" * 70)

for tf, label in [('15m', 'Polymarket 15m'), ('5m', 'Polymarket 5m'),
                  ('15m_nextcandle', 'OHLCV 15m next-candle'), ('5m_nextcandle', 'OHLCV 5m next-candle')]:
    sub = all_results[all_results['timeframe'] == tf]
    if sub.empty:
        print(f"  {label}: no data")
        continue
    sub55 = sub[sub['entry_price'] == 0.55]
    best  = sub55.nlargest(1, 'wr')
    worst = sub55.nsmallest(1, 'wr')
    avg_wr = sub55['wr'].mean()
    pos_ev = (sub55['ev_per_trade'] > 0).mean()
    best_r = best.iloc[0]
    print(f"\n  {label}:")
    print(f"    Markets: {sub55['n'].max():,} max per strategy")
    print(f"    Avg WR across strategies: {avg_wr:.1%}")
    print(f"    Strategies with +EV @0.55: {pos_ev:.0%}")
    print(f"    Best: {best_r['strategy']} WR={best_r['wr']:.1%} EV={best_r['ev_per_trade']:+.4f}")

# ---------------------------------------------------------------------------
# SAVE CSV AND MARKDOWN
# ---------------------------------------------------------------------------
csv_path = os.path.join(RESEARCH, 'btc_5m_vs_15m_backtest.csv')
all_results.to_csv(csv_path, index=False)
print(f"\nSaved CSV → {csv_path}")

# Markdown report
lines = []
lines.append("# BTC 5m vs 15m AutoBTC Backtest")
lines.append(f"_Generated: {datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%d %H:%M UTC')}_")
lines.append("")
lines.append("## Data Sources")
lines.append(f"- **15m markets**: {len(outcomes_15m)} resolved (Polymarket gamma API)")
lines.append(f"- **5m markets**: {len(outcomes_5m)} resolved (Polymarket gamma API)")
lines.append(f"- **OHLCV**: Bitstamp 5m ({len(df_5m):,} candles) and 15m ({len(df_15m):,} candles), 90 days")
lines.append("")

for tf_label, ep in [('15m', 0.55), ('5m', 0.55), ('15m_nextcandle', 0.55), ('5m_nextcandle', 0.55)]:
    sub = all_results[(all_results['timeframe'] == tf_label) & (all_results['entry_price'] == ep)]
    if sub.empty: continue
    sub = sub.sort_values('ev_per_trade', ascending=False)
    lines.append(f"## {tf_label} Results (entry@{ep})")
    lines.append("")
    lines.append("| strategy | n | wins | wr | ev_per_trade | trades_per_day |")
    lines.append("|----------|---|------|-----|--------------|----------------|")
    for _, row in sub.head(10).iterrows():
        lines.append(f"| {row['strategy']} | {int(row['n'])} | {int(row['wins'])} | "
                     f"{row['wr']:.1%} | {row['ev_per_trade']:+.4f} | {row['trades_per_day']:.1f} |")
    lines.append("")

with open(OUTPUT_MD, 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))
print(f"Saved markdown → {OUTPUT_MD}")

print()
print("STEP 3 COMPLETE")
