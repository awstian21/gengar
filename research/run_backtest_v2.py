import json, sys, math, csv, datetime
import numpy as np
from scipy import stats
sys.stdout.reconfigure(encoding='utf-8')

# =========================================================
# LOAD DATA
# =========================================================
with open(r'D:\claude\polybot\research\btc_ohlcv_15m.json') as f:
    raw15 = json.load(f)
with open(r'D:\claude\polybot\research\btc_ohlcv_1h_binance.json') as f:
    raw1h = json.load(f)
with open(r'D:\claude\polybot\research\oi_data_15m.json') as f:
    raw_oi = json.load(f)
with open(r'D:\claude\polybot\research\longshort_ratio.json') as f:
    raw_ls = json.load(f)
with open(r'D:\claude\polybot\research\liquidations_data.json') as f:
    raw_taker = json.load(f)

# Parse 15m
ts15 = [int(x['timestamp']) for x in raw15]
c15 = np.array([float(x['close']) for x in raw15])
h15 = np.array([float(x['high']) for x in raw15])
l15 = np.array([float(x['low']) for x in raw15])
o15 = np.array([float(x['open']) for x in raw15])
v15 = np.array([float(x['volume']) for x in raw15])
N15 = len(c15)

# Parse 1h Binance
ts1h = [int(x[0])//1000 for x in raw1h]
c1h = np.array([float(x[4]) for x in raw1h])
N1h = len(c1h)

# Parse OI
oi_ts = [x['timestamp']//1000 for x in raw_oi]
oi_val = [float(x['sumOpenInterestValue']) for x in raw_oi]
oi_contracts = [float(x['sumOpenInterest']) for x in raw_oi]

# Parse L/S ratio
ls_ts = [x['timestamp']//1000 for x in raw_ls]
ls_ratio = [float(x['longShortRatio']) for x in raw_ls]
ls_long = [float(x['longAccount']) for x in raw_ls]

# Parse taker ratio
taker_data = raw_taker['data']
taker_ts = [x['timestamp']//1000 for x in taker_data]
taker_ratio = [float(x['buySellRatio']) for x in taker_data]

print(f"15m: {N15} candles | 1h: {N1h} candles | OI: {len(oi_ts)} | L/S: {len(ls_ts)} | Taker: {len(taker_ts)}")

# =========================================================
# CONSTANTS
# =========================================================
ENTRY = 0.52
FEE = 0.04 * ENTRY  # 0.0208 round trip
WIN_NET = (1 - ENTRY) - FEE   # 0.4592
LOSS_NET = -ENTRY - FEE        # -0.5408
BREAKEVEN_WR = 0.52

def compute_stats(wins, n_total):
    if n_total == 0:
        return {'n': 0, 'wr': 0.0, 'ev': 0.0, 'p': 1.0, 'sig': False, 'z': 0.0}
    wr = wins / n_total
    ev = wr * WIN_NET + (1 - wr) * LOSS_NET
    z = (wr - BREAKEVEN_WR) / math.sqrt(BREAKEVEN_WR * (1 - BREAKEVEN_WR) / n_total)
    p = 1 - stats.norm.cdf(z)
    return {'n': n_total, 'wr': wr, 'ev': ev, 'p': p, 'sig': p < 0.05, 'z': z}

# =========================================================
# INDICATOR FUNCTIONS
# =========================================================
def sma(arr, n):
    result = np.full(len(arr), np.nan)
    for i in range(n-1, len(arr)):
        result[i] = np.mean(arr[i-n+1:i+1])
    return result

def compute_rsi(arr, n=14):
    delta = np.diff(arr, prepend=arr[0])
    up = np.where(delta > 0, delta, 0.0)
    down = np.where(delta < 0, -delta, 0.0)
    result = np.full(len(arr), np.nan)
    if len(arr) < n + 1:
        return result
    avg_up = np.mean(up[1:n+1])
    avg_down = np.mean(down[1:n+1])
    if avg_down == 0:
        result[n] = 100
    else:
        rs = avg_up / avg_down
        result[n] = 100 - 100 / (1 + rs)
    for i in range(n+1, len(arr)):
        avg_up = (avg_up * (n-1) + up[i]) / n
        avg_down = (avg_down * (n-1) + down[i]) / n
        if avg_down == 0:
            result[i] = 100
        else:
            rs = avg_up / avg_down
            result[i] = 100 - 100 / (1 + rs)
    return result

def bollinger_bands(arr, n=20, std_mult=2.0):
    mid = sma(arr, n)
    std = np.full(len(arr), np.nan)
    for i in range(n-1, len(arr)):
        std[i] = np.std(arr[i-n+1:i+1], ddof=0)
    upper = mid + std_mult * std
    lower = mid - std_mult * std
    return upper, mid, lower

def stochrsi(arr, rsi_period=14, stoch_period=14, k_period=3, d_period=3):
    rsi_vals = compute_rsi(arr, rsi_period)
    srsi = np.full(len(arr), np.nan)
    for i in range(rsi_period + stoch_period - 1, len(arr)):
        window = rsi_vals[i-stoch_period+1:i+1]
        valid = window[~np.isnan(window)]
        if len(valid) == 0:
            continue
        mn = np.min(valid)
        mx = np.max(valid)
        if mx - mn == 0:
            srsi[i] = 50.0
        else:
            srsi[i] = (rsi_vals[i] - mn) / (mx - mn) * 100
    k = sma(srsi, k_period)
    d = sma(k, d_period)
    return srsi, k, d

def williams_r(high, low, close, period=14):
    result = np.full(len(close), np.nan)
    for i in range(period-1, len(close)):
        hh = np.max(high[i-period+1:i+1])
        ll = np.min(low[i-period+1:i+1])
        if hh - ll == 0:
            result[i] = -50
        else:
            result[i] = (hh - close[i]) / (hh - ll) * -100
    return result

def compute_cci(high, low, close, period=14):
    result = np.full(len(close), np.nan)
    for i in range(period-1, len(close)):
        tp = (high[i-period+1:i+1] + low[i-period+1:i+1] + close[i-period+1:i+1]) / 3
        tp_mean = np.mean(tp)
        mad = np.mean(np.abs(tp - tp_mean))
        if mad == 0:
            result[i] = 0
        else:
            tp_cur = (high[i] + low[i] + close[i]) / 3
            result[i] = (tp_cur - tp_mean) / (0.015 * mad)
    return result

def donchian(high, low, period=20):
    upper = np.full(len(high), np.nan)
    lower_dc = np.full(len(low), np.nan)
    for i in range(period-1, len(high)):
        upper[i] = np.max(high[i-period+1:i+1])
        lower_dc[i] = np.min(low[i-period+1:i+1])
    return upper, lower_dc

# =========================================================
# COMPUTE INDICATORS ON 15m
# =========================================================
print("Computing indicators...")
bb_upper, bb_mid, bb_lower = bollinger_bands(c15, 20, 2.0)
rsi14 = compute_rsi(c15, 14)
srsi_raw, srsi_k, srsi_d = stochrsi(c15, 14, 14, 3, 3)
willr = williams_r(h15, l15, c15, 14)
cci14 = compute_cci(h15, l15, c15, 14)
dc_upper, dc_lower = donchian(h15, l15, 20)

# Also compute 1h RSI for multi-timeframe
rsi1h = compute_rsi(c1h, 14)

print("Done computing indicators.")

# =========================================================
# BACKTEST SIMULATOR
# =========================================================
def simulate_signals(signal_up, signal_down, close_arr=None, ts_arr=None):
    if close_arr is None:
        close_arr = c15
    if ts_arr is None:
        ts_arr = ts15
    wins = 0
    total = 0
    N = len(close_arr)
    for i in range(30, N-1):
        if signal_up[i]:
            if close_arr[i+1] > close_arr[i]:
                wins += 1
            total += 1
        if signal_down[i]:
            if close_arr[i+1] < close_arr[i]:
                wins += 1
            total += 1
    return wins, total

# =========================================================
# BASELINE
# =========================================================
sig_up_bb = (c15 <= bb_lower) & ~np.isnan(bb_lower)
sig_dn_bb = (c15 >= bb_upper) & ~np.isnan(bb_upper)
w, n = simulate_signals(sig_up_bb, sig_dn_bb)
baseline = compute_stats(w, n)
print(f"\nBaseline BB(20,2): N={baseline['n']}, WR={baseline['wr']:.1%}, EV={baseline['ev']:.4f}, p={baseline['p']:.4f}")

all_results = [("BB(20,2) baseline", baseline)]

# =========================================================
# STOCHRSI SIGNALS
# =========================================================
sig_up_srsi = (srsi_k < 20) & ~np.isnan(srsi_k)
sig_dn_srsi = (srsi_k > 80) & ~np.isnan(srsi_k)
w, n = simulate_signals(sig_up_srsi, sig_dn_srsi)
sr1 = compute_stats(w, n)
print(f"StochRSI K<20/>80: N={sr1['n']}, WR={sr1['wr']:.1%}, EV={sr1['ev']:.4f}, p={sr1['p']:.4f}")
all_results.append(("StochRSI K<20/>80", sr1))

# StochRSI + BB
sig_up_srsi_bb = sig_up_srsi & sig_up_bb
sig_dn_srsi_bb = sig_dn_srsi & sig_dn_bb
w, n = simulate_signals(sig_up_srsi_bb, sig_dn_srsi_bb)
sr_bb = compute_stats(w, n)
print(f"StochRSI+BB: N={sr_bb['n']}, WR={sr_bb['wr']:.1%}, EV={sr_bb['ev']:.4f}, p={sr_bb['p']:.4f}")
all_results.append(("StochRSI+BB combo", sr_bb))

# =========================================================
# RSI DIVERGENCE
# =========================================================
lookback = 5
div_up = np.zeros(N15, dtype=bool)
div_dn = np.zeros(N15, dtype=bool)
for i in range(lookback, N15):
    if np.isnan(rsi14[i]):
        continue
    prev_c = c15[i-lookback:i]
    prev_r = rsi14[i-lookback:i]
    prev_r_valid = prev_r[~np.isnan(prev_r)]
    if len(prev_r_valid) == 0:
        continue
    # Bullish: price lower low, rsi higher low
    if c15[i] < np.min(prev_c) and rsi14[i] > np.min(prev_r_valid):
        div_up[i] = True
    # Bearish: price higher high, rsi lower high
    if c15[i] > np.max(prev_c) and rsi14[i] < np.max(prev_r_valid):
        div_dn[i] = True

w, n = simulate_signals(div_up, div_dn)
div_stats = compute_stats(w, n)
print(f"RSI Divergence(5): N={div_stats['n']}, WR={div_stats['wr']:.1%}, EV={div_stats['ev']:.4f}, p={div_stats['p']:.4f}")
all_results.append(("RSI Divergence(5)", div_stats))

# =========================================================
# WILLIAMS %R
# =========================================================
sig_up_willr = (willr < -80) & ~np.isnan(willr)
sig_dn_willr = (willr > -20) & ~np.isnan(willr)
w, n = simulate_signals(sig_up_willr, sig_dn_willr)
willr_stats = compute_stats(w, n)
print(f"Williams%R <-80/>-20: N={willr_stats['n']}, WR={willr_stats['wr']:.1%}, EV={willr_stats['ev']:.4f}, p={willr_stats['p']:.4f}")
all_results.append(("Williams %R <-80/>-20", willr_stats))

sig_up_willr_bb = sig_up_willr & sig_up_bb
sig_dn_willr_bb = sig_dn_willr & sig_dn_bb
w, n = simulate_signals(sig_up_willr_bb, sig_dn_willr_bb)
willr_bb = compute_stats(w, n)
print(f"Williams%R+BB: N={willr_bb['n']}, WR={willr_bb['wr']:.1%}, EV={willr_bb['ev']:.4f}, p={willr_bb['p']:.4f}")
all_results.append(("Williams%R+BB", willr_bb))

# =========================================================
# CCI
# =========================================================
sig_up_cci = (cci14 < -100) & ~np.isnan(cci14)
sig_dn_cci = (cci14 > 100) & ~np.isnan(cci14)
w, n = simulate_signals(sig_up_cci, sig_dn_cci)
cci_stats = compute_stats(w, n)
print(f"CCI <-100/>+100: N={cci_stats['n']}, WR={cci_stats['wr']:.1%}, EV={cci_stats['ev']:.4f}, p={cci_stats['p']:.4f}")
all_results.append(("CCI <-100/>+100", cci_stats))

sig_up_cci_bb = sig_up_cci & sig_up_bb
sig_dn_cci_bb = sig_dn_cci & sig_dn_bb
w, n = simulate_signals(sig_up_cci_bb, sig_dn_cci_bb)
cci_bb = compute_stats(w, n)
print(f"CCI+BB: N={cci_bb['n']}, WR={cci_bb['wr']:.1%}, EV={cci_bb['ev']:.4f}, p={cci_bb['p']:.4f}")
all_results.append(("CCI+BB", cci_bb))

# =========================================================
# DONCHIAN REVERSAL
# =========================================================
sig_up_dc = (c15 <= dc_lower) & ~np.isnan(dc_lower)
sig_dn_dc = (c15 >= dc_upper) & ~np.isnan(dc_upper)
w, n = simulate_signals(sig_up_dc, sig_dn_dc)
dc_stats = compute_stats(w, n)
print(f"Donchian(20): N={dc_stats['n']}, WR={dc_stats['wr']:.1%}, EV={dc_stats['ev']:.4f}, p={dc_stats['p']:.4f}")
all_results.append(("Donchian Channel(20)", dc_stats))

# =========================================================
# VOLUME + REVERSAL CANDLES + BB
# =========================================================
candle_range = h15 - l15
candle_body = np.abs(c15 - o15)
body_ratio = np.where(candle_range > 0, candle_body / candle_range, 0.0)

sig_up_vol = (body_ratio > 0.7) & (c15 > o15) & sig_up_bb
sig_dn_vol = (body_ratio > 0.7) & (c15 < o15) & sig_dn_bb
w, n = simulate_signals(sig_up_vol, sig_dn_vol)
vol_stats = compute_stats(w, n)
print(f"Reversal Candle+BB: N={vol_stats['n']}, WR={vol_stats['wr']:.1%}, EV={vol_stats['ev']:.4f}, p={vol_stats['p']:.4f}")
all_results.append(("Reversal Candle+BB", vol_stats))

# =========================================================
# RSI(14) STRICT THRESHOLDS (vs baseline ensemble)
# =========================================================
sig_up_rsi30 = (rsi14 < 30) & ~np.isnan(rsi14)
sig_dn_rsi70 = (rsi14 > 70) & ~np.isnan(rsi14)
w, n = simulate_signals(sig_up_rsi30, sig_dn_rsi70)
rsi30_stats = compute_stats(w, n)
print(f"RSI(14) <30/>70: N={rsi30_stats['n']}, WR={rsi30_stats['wr']:.1%}, EV={rsi30_stats['ev']:.4f}, p={rsi30_stats['p']:.4f}")
all_results.append(("RSI(14) <30/>70", rsi30_stats))

# RSI(14) strict + BB
sig_up_rsi30_bb = sig_up_rsi30 & sig_up_bb
sig_dn_rsi70_bb = sig_dn_rsi70 & sig_dn_bb
w, n = simulate_signals(sig_up_rsi30_bb, sig_dn_rsi70_bb)
rsi30_bb = compute_stats(w, n)
print(f"RSI<30/>70+BB: N={rsi30_bb['n']}, WR={rsi30_bb['wr']:.1%}, EV={rsi30_bb['ev']:.4f}, p={rsi30_bb['p']:.4f}")
all_results.append(("RSI<30/>70 + BB", rsi30_bb))

print("\n=== PHASE 1 DONE ===")

# =========================================================
# BB GRID SEARCH
# =========================================================
print("\n=== BB GRID SEARCH ===")
bb_periods = [10, 14, 20, 25, 30]
bb_stds = [1.5, 1.75, 2.0, 2.25, 2.5]

grid_results = {}
for p in bb_periods:
    for s in bb_stds:
        u, m, lo = bollinger_bands(c15, p, s)
        su = (c15 <= lo) & ~np.isnan(lo)
        sd = (c15 >= u) & ~np.isnan(u)
        ww, nn = simulate_signals(su, sd)
        st = compute_stats(ww, nn)
        grid_results[(p, s)] = st
        print(f"  BB({p},{s}): N={st['n']:3d}, WR={st['wr']:.1%}, EV={st['ev']:.4f}, p={st['p']:.4f} {'***' if st['sig'] else ''}")

best_ev = max(grid_results.items(), key=lambda x: x[1]['ev'])
best_wr = max(grid_results.items(), key=lambda x: x[1]['wr'])
print(f"\nBest EV: BB({best_ev[0][0]},{best_ev[0][1]}) WR={best_ev[1]['wr']:.1%}, EV={best_ev[1]['ev']:.4f}")
print(f"Best WR: BB({best_wr[0][0]},{best_wr[0][1]}) WR={best_wr[1]['wr']:.1%}, EV={best_wr[1]['ev']:.4f}")

print("\n=== PHASE 2 (GRID) DONE ===")

# =========================================================
# HOURLY ANALYSIS
# =========================================================
print("\n=== HOURLY BB SIGNAL WIN RATE ===")
hours_arr = np.array([datetime.datetime.utcfromtimestamp(t).hour for t in ts15])
hour_results = []
for h in range(24):
    mask = (hours_arr == h)
    su_h = sig_up_bb & mask
    sd_h = sig_dn_bb & mask
    ww, nn = simulate_signals(su_h, sd_h)
    if nn >= 5:
        st = compute_stats(ww, nn)
        hour_results.append((h, st['n'], st['wr'], st['ev'], st['p']))
        print(f"  {h:02d}:00 UTC: N={st['n']:3d}, WR={st['wr']:.1%}, EV={st['ev']:.4f}")

print("\n=== PHASE 3 (HOURLY) DONE ===")

# =========================================================
# MULTI-TIMEFRAME: 1h RSI CONFIRMATION
# =========================================================
print("\n=== MULTI-TIMEFRAME 1h CONFIRMATION ===")

# Build 1h RSI lookup for each 15m candle
# Map each 15m timestamp to closest preceding 1h candle
def get_1h_rsi_for_15m(ts15_list, ts1h_list, rsi1h_arr):
    result = np.full(len(ts15_list), np.nan)
    j = 0
    for i, t in enumerate(ts15_list):
        # advance j as long as ts1h[j+1] <= t
        while j < len(ts1h_list) - 1 and ts1h_list[j+1] <= t:
            j += 1
        if ts1h_list[j] <= t:
            result[i] = rsi1h_arr[j]
    return result

rsi1h_mapped = get_1h_rsi_for_15m(ts15, ts1h, rsi1h)

# Multi-TF: BB signal + 1h RSI confirms direction
# UP: BB lower touch + 1h RSI < 50 (bearish momentum on 1h = oversold context)
sig_up_mtf = sig_up_bb & (rsi1h_mapped < 50) & ~np.isnan(rsi1h_mapped)
sig_dn_mtf = sig_dn_bb & (rsi1h_mapped > 50) & ~np.isnan(rsi1h_mapped)
w, n = simulate_signals(sig_up_mtf, sig_dn_mtf)
mtf_stats = compute_stats(w, n)
print(f"BB + 1h RSI direction filter: N={mtf_stats['n']}, WR={mtf_stats['wr']:.1%}, EV={mtf_stats['ev']:.4f}, p={mtf_stats['p']:.4f}")
all_results.append(("BB+1h RSI confirm", mtf_stats))

# Stricter: 1h RSI < 40 for UP, > 60 for DOWN
sig_up_mtf2 = sig_up_bb & (rsi1h_mapped < 40) & ~np.isnan(rsi1h_mapped)
sig_dn_mtf2 = sig_dn_bb & (rsi1h_mapped > 60) & ~np.isnan(rsi1h_mapped)
w, n = simulate_signals(sig_up_mtf2, sig_dn_mtf2)
mtf2_stats = compute_stats(w, n)
print(f"BB + 1h RSI strict(<40/>60): N={mtf2_stats['n']}, WR={mtf2_stats['wr']:.1%}, EV={mtf2_stats['ev']:.4f}, p={mtf2_stats['p']:.4f}")
all_results.append(("BB+1h RSI strict", mtf2_stats))

print("\n=== PHASE 4 (MTF) DONE ===")

# =========================================================
# OI + LONG/SHORT SIGNALS
# =========================================================
print("\n=== OI + LONG/SHORT SIGNALS ===")

def map_series_to_15m(ts15_list, ext_ts, ext_vals):
    """Map external time series to 15m timestamps"""
    result = np.full(len(ts15_list), np.nan)
    j = 0
    for i, t in enumerate(ts15_list):
        while j < len(ext_ts) - 1 and ext_ts[j+1] <= t:
            j += 1
        if j < len(ext_ts) and abs(ext_ts[j] - t) < 3600:  # within 1h
            result[i] = ext_vals[j]
    return result

oi_mapped = map_series_to_15m(ts15, oi_ts, oi_val)
ls_mapped = map_series_to_15m(ts15, ls_ts, ls_long)  # long account fraction
taker_mapped = map_series_to_15m(ts15, taker_ts, taker_ratio)

# OI change: pct change from previous bar
oi_chg = np.full(N15, np.nan)
for i in range(1, N15):
    if not np.isnan(oi_mapped[i]) and not np.isnan(oi_mapped[i-1]) and oi_mapped[i-1] != 0:
        oi_chg[i] = (oi_mapped[i] - oi_mapped[i-1]) / oi_mapped[i-1]

# OI spike + BB (OI rising + BB touch = confirmation)
OI_THRESHOLD = 0.02  # 2%
sig_up_oi = sig_up_bb & (oi_chg > OI_THRESHOLD) & ~np.isnan(oi_chg)
sig_dn_oi = sig_dn_bb & (oi_chg > OI_THRESHOLD) & ~np.isnan(oi_chg)
w, n = simulate_signals(sig_up_oi, sig_dn_oi)
oi_spike = compute_stats(w, n)
print(f"OI Spike(>2%)+BB: N={oi_spike['n']}, WR={oi_spike['wr']:.1%}, EV={oi_spike['ev']:.4f}, p={oi_spike['p']:.4f}")
all_results.append(("OI Spike+BB", oi_spike))

# OI decrease + BB (unwinding)
sig_up_oi_dec = sig_up_bb & (oi_chg < -0.01) & ~np.isnan(oi_chg)
sig_dn_oi_dec = sig_dn_bb & (oi_chg < -0.01) & ~np.isnan(oi_chg)
w, n = simulate_signals(sig_up_oi_dec, sig_dn_oi_dec)
oi_dec = compute_stats(w, n)
print(f"OI Decrease(<-1%)+BB: N={oi_dec['n']}, WR={oi_dec['wr']:.1%}, EV={oi_dec['ev']:.4f}, p={oi_dec['p']:.4f}")
all_results.append(("OI Decrease+BB", oi_dec))

# Long/Short extreme + BB
# ls_mapped = fraction long (0-1), high = many longs = bearish
sig_up_ls = sig_up_bb & (ls_mapped < 0.45) & ~np.isnan(ls_mapped)
sig_dn_ls = sig_dn_bb & (ls_mapped > 0.60) & ~np.isnan(ls_mapped)
w, n = simulate_signals(sig_up_ls, sig_dn_ls)
ls_stats = compute_stats(w, n)
print(f"L/S extreme+BB (<0.45/>0.60): N={ls_stats['n']}, WR={ls_stats['wr']:.1%}, EV={ls_stats['ev']:.4f}, p={ls_stats['p']:.4f}")
all_results.append(("L/S extreme+BB", ls_stats))

# Taker ratio + BB (high buy volume at BB lower = UP confirming)
sig_up_taker = sig_up_bb & (taker_mapped > 1.2) & ~np.isnan(taker_mapped)
sig_dn_taker = sig_dn_bb & (taker_mapped < 0.85) & ~np.isnan(taker_mapped)
w, n = simulate_signals(sig_up_taker, sig_dn_taker)
taker_stats = compute_stats(w, n)
print(f"Taker ratio+BB: N={taker_stats['n']}, WR={taker_stats['wr']:.1%}, EV={taker_stats['ev']:.4f}, p={taker_stats['p']:.4f}")
all_results.append(("Taker ratio+BB", taker_stats))

print("\n=== PHASE 5 (OI/LS) DONE ===")

# =========================================================
# ENSEMBLE VOTING
# =========================================================
print("\n=== ENSEMBLE SIGNALS ===")

# Each additional signal as bool array
conf_up = [
    ("StochRSI_K<20", sig_up_srsi),
    ("Williams%R<-80", sig_up_willr),
    ("CCI<-100", sig_up_cci),
    ("1h_RSI<50", (rsi1h_mapped < 50) & ~np.isnan(rsi1h_mapped)),
    ("TakerRatio>1.2", (taker_mapped > 1.2) & ~np.isnan(taker_mapped)),
    ("RSI14<30", sig_up_rsi30),
    ("OI_inc", (oi_chg > 0.005) & ~np.isnan(oi_chg)),
]
conf_dn = [
    ("StochRSI_K>80", sig_dn_srsi),
    ("Williams%R>-20", sig_dn_willr),
    ("CCI>+100", sig_dn_cci),
    ("1h_RSI>50", (rsi1h_mapped > 50) & ~np.isnan(rsi1h_mapped)),
    ("TakerRatio<0.85", (taker_mapped < 0.85) & ~np.isnan(taker_mapped)),
    ("RSI14>70", sig_dn_rsi70),
    ("OI_inc", (oi_chg > 0.005) & ~np.isnan(oi_chg)),
]

# Ensemble: BB required + at least N confirmations
for min_conf in [1, 2, 3]:
    up_score = np.zeros(N15, dtype=int)
    dn_score = np.zeros(N15, dtype=int)
    for _, arr in conf_up:
        up_score += arr.astype(int)
    for _, arr in conf_dn:
        dn_score += arr.astype(int)

    ens_up = sig_up_bb & (up_score >= min_conf)
    ens_dn = sig_dn_bb & (dn_score >= min_conf)
    w, n = simulate_signals(ens_up, ens_dn)
    ens_stats = compute_stats(w, n)
    print(f"Ensemble BB+{min_conf}conf: N={ens_stats['n']}, WR={ens_stats['wr']:.1%}, EV={ens_stats['ev']:.4f}, p={ens_stats['p']:.4f}")
    all_results.append((f"Ensemble BB+{min_conf}conf", ens_stats))

# Best performing individual combo for final ensemble
best_ens_1 = sig_up_bb & (up_score >= 1)
best_ens_1_dn = sig_dn_bb & (dn_score >= 1)

print("\n=== PHASE 6 (ENSEMBLE) DONE ===")

# =========================================================
# MONTE CARLO V2
# =========================================================
print("\n=== MONTE CARLO V2 ===")
np.random.seed(42)
N_SIM = 10000
N_TRADES = 200
BANKROLL = 64.0
STAKE = 1.50

def monte_carlo(wr, n_sim=10000, n_trades=200, bankroll=64.0, stake=1.50):
    finals = []
    ruin = 0
    for _ in range(n_sim):
        rolls = np.random.random(n_trades)
        outcomes = np.where(rolls < wr, WIN_NET * stake, LOSS_NET * stake)
        pnl = np.sum(outcomes)
        finals.append(pnl)
        if bankroll + pnl < 30:
            ruin += 1
    finals = np.array(finals)
    return {
        'median': np.median(finals),
        'p5': np.percentile(finals, 5),
        'p95': np.percentile(finals, 95),
        'pct_pos': np.mean(finals > 0),
        'ruin_pct': ruin / n_sim * 100
    }

mc_baseline = monte_carlo(0.612)
print(f"Baseline BB(20,2) WR=61.2%: median={mc_baseline['median']:+.2f}, p5={mc_baseline['p5']:+.2f}, pos={mc_baseline['pct_pos']:.1%}, ruin={mc_baseline['ruin_pct']:.2f}%")

# Find best ensemble WR for MC
best_ens_stats = None
best_ens_name = ""
for name, st in all_results:
    if st['n'] >= 30 and (best_ens_stats is None or st['wr'] > best_ens_stats['wr']):
        best_ens_stats = st
        best_ens_name = name

print(f"Best signal (N>=30): {best_ens_name} WR={best_ens_stats['wr']:.1%}")
mc_best = monte_carlo(best_ens_stats['wr'])
print(f"MC Best signal: median={mc_best['median']:+.2f}, p5={mc_best['p5']:+.2f}, pos={mc_best['pct_pos']:.1%}, ruin={mc_best['ruin_pct']:.2f}%")

# Ensemble with 1 confirmation
up_score = np.zeros(N15, dtype=int)
dn_score = np.zeros(N15, dtype=int)
for _, arr in conf_up:
    up_score += arr.astype(int)
for _, arr in conf_dn:
    dn_score += arr.astype(int)
ens_up_1 = sig_up_bb & (up_score >= 1)
ens_dn_1 = sig_dn_bb & (dn_score >= 1)
w_ens1, n_ens1 = simulate_signals(ens_up_1, ens_dn_1)
ens1_stats = compute_stats(w_ens1, n_ens1)
mc_ens1 = monte_carlo(ens1_stats['wr'])
print(f"Ensemble BB+1conf (WR={ens1_stats['wr']:.1%}, N={ens1_stats['n']}): median={mc_ens1['median']:+.2f}, p5={mc_ens1['p5']:+.2f}, pos={mc_ens1['pct_pos']:.1%}")

print("\n=== ALL PHASES DONE ===")

# =========================================================
# SAVE CSV
# =========================================================
with open(r'D:\claude\polybot\research\backtest_v2_full.csv', 'w', newline='') as f:
    writer = csv.writer(f)
    writer.writerow(['Signal', 'N', 'WR%', 'EV/trade', 'Z', 'p-value', 'Significant'])
    for name, st in all_results:
        writer.writerow([name, st['n'], f"{st['wr']:.4f}", f"{st['ev']:.4f}",
                        f"{st['z']:.3f}", f"{st['p']:.4f}", 'YES' if st['sig'] else 'no'])

print("CSV saved.")

# =========================================================
# STORE ALL DATA FOR REPORT
# =========================================================
report_data = {
    'all_results': all_results,
    'grid_results': grid_results,
    'hour_results': hour_results,
    'baseline': baseline,
    'mc_baseline': mc_baseline,
    'mc_ens1': mc_ens1,
    'mc_best': mc_best,
    'best_ens_name': best_ens_name,
    'best_ens_stats': best_ens_stats,
    'ens1_stats': ens1_stats,
    'sr_bb': sr_bb,
    'mtf_stats': mtf_stats,
    'mtf2_stats': mtf2_stats,
    'oi_spike': oi_spike,
    'oi_dec': oi_dec,
    'ls_stats': ls_stats,
    'taker_stats': taker_stats,
}

import pickle
with open(r'D:\claude\polybot\research\backtest_v2_data.pkl', 'wb') as f:
    pickle.dump(report_data, f)

print("All data saved.")
print("\n=== FINAL RESULTS SUMMARY ===")
for name, st in sorted(all_results, key=lambda x: -x[1]['wr']):
    sig_flag = '*** SIG' if st['sig'] else ''
    print(f"  {name:35s}: N={st['n']:4d}, WR={st['wr']:.1%}, EV={st['ev']:.4f}, p={st['p']:.4f} {sig_flag}")
