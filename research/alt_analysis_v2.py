"""
Comprehensive analysis script for SOL/ETH/XRP Polymarket binary strategies.
Steps 1-4: Baseline simulation, hour/day heatmap, grid search, BTC filter validation.
"""
import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

import pandas as pd
import numpy as np
from itertools import product
import warnings
warnings.filterwarnings('ignore')

# ── Config ────────────────────────────────────────────────────────────────────
STAKE = 8.0
FEE   = 0.02
ENTRY_PRICE = 0.50  # neutral for simulation

PARQUET = {
    'SOL': 'D:/claude/polybot/research/sol_ohlcv_15m.parquet',
    'ETH': 'D:/claude/polybot/research/eth_ohlcv_15m.parquet',
    'XRP': 'D:/claude/polybot/research/xrp_ohlcv_15m.parquet',
}

# Current params (from task spec)
CURRENT_PARAMS = {
    'SOL': dict(BB_STD=2.0, OS=28, OB=72, ATR_MIN=0.001,  VOL=1.10, SMA5=0.004,
                excl_hours=[0,1,9,10,18,22,23], excl_days=[0,1], RSI_UP=45, RSI_DOWN=50),
    'ETH': dict(BB_STD=1.8, OS=30, OB=75, ATR_MIN=0.0006, VOL=1.10, SMA5=0.005,
                excl_hours=[6,8,10,17,20,21],   excl_days=[1],   RSI_UP=50, RSI_DOWN=55),
    'XRP': dict(BB_STD=2.5, OS=25, OB=72, ATR_MIN=0.0012, VOL=1.15, SMA5=0.006,
                excl_hours=[0,5,10,11,23],       excl_days=[6],   RSI_UP=45, RSI_DOWN=60),
}

# ── Helpers ───────────────────────────────────────────────────────────────────
def compute_pnl(win: bool) -> float:
    if win:
        return STAKE * (1/ENTRY_PRICE - 1) * (1 - FEE)
    else:
        return -STAKE

def simulate_signals(df: pd.DataFrame, p: dict, apply_hour_day_filter=True) -> pd.DataFrame:
    """Simulate UP/DOWN signals on df using params p. Returns rows that fired."""
    b = df[df['source'] == 'binance'].copy()
    b = b.sort_values('ts').reset_index(drop=True)

    # Precompute BB columns dynamically if needed
    # The parquet already has bb_upper/bb_lower based on its own BB_STD
    # We need to recompute BB with the given BB_STD
    # Since we have raw OHLCV, recompute Bollinger Bands
    close = b['close'].values
    n = len(close)
    bb_mid = np.full(n, np.nan)
    bb_upper = np.full(n, np.nan)
    bb_lower = np.full(n, np.nan)
    period = 20
    for i in range(period - 1, n):
        window = close[i - period + 1:i + 1]
        m = window.mean()
        s = window.std(ddof=1)
        bb_mid[i] = m
        bb_upper[i] = m + p['BB_STD'] * s
        bb_lower[i] = m - p['BB_STD'] * s

    b['bb_upper_calc'] = bb_upper
    b['bb_lower_calc'] = bb_lower

    # Base filters
    atr_ok    = b['atr_pct'] >= p['ATR_MIN']
    vol_ok    = b['vol_ratio'] >= p['VOL']
    sma5_ok   = b['sma5_dev'].abs() >= p['SMA5']

    hour_ok = ~b['hour_utc'].isin(p['excl_hours']) if apply_hour_day_filter else pd.Series(True, index=b.index)
    day_ok  = ~b['day_of_week'].isin(p['excl_days']) if apply_hour_day_filter else pd.Series(True, index=b.index)

    base_ok = atr_ok & vol_ok & sma5_ok & hour_ok & day_ok

    # UP signal
    up_sig = (
        base_ok &
        (b['close'] <= b['bb_lower_calc']) &
        (b['stochrsi_k'] < p['OS']) &
        (b['rsi14'] < p['RSI_UP'])
    )

    # DOWN signal
    down_sig = (
        base_ok &
        (b['close'] >= b['bb_upper_calc']) &
        (b['stochrsi_k'] > p['OB']) &
        (b['rsi14'] > p['RSI_DOWN'])
    )

    rows = []
    for idx in b.index[up_sig | down_sig]:
        if idx + 1 >= len(b):
            continue
        direction = 'UP' if up_sig[idx] else 'DOWN'
        c0 = b.loc[idx, 'close']
        c1 = b.loc[idx + 1, 'close']
        if direction == 'UP':
            win = c1 > c0
        else:
            win = c1 < c0
        rows.append({
            'ts': b.loc[idx, 'ts'],
            'hour_utc': b.loc[idx, 'hour_utc'],
            'day_of_week': b.loc[idx, 'day_of_week'],
            'direction': direction,
            'close': c0,
            'close_next': c1,
            'stochrsi_k': b.loc[idx, 'stochrsi_k'],
            'rsi14': b.loc[idx, 'rsi14'],
            'bb_pct': b.loc[idx, 'bb_pct'],
            'win': win,
            'pnl': compute_pnl(win),
        })
    return pd.DataFrame(rows)


def score_combo(n_trades, wr):
    if n_trades < 15:
        return 0.0
    return wr * np.sqrt(n_trades)


# ── Load data ─────────────────────────────────────────────────────────────────
print("=" * 70)
print("LOADING PARQUET FILES")
print("=" * 70)
dfs = {}
for asset, path in PARQUET.items():
    df = pd.read_parquet(path)
    # Ensure sma5_dev is absolute deviation percentage
    if 'sma5_dev' not in df.columns:
        df['sma5_dev'] = (df['close'] - df['sma5']) / df['sma5']
    print(f"  {asset}: {len(df)} rows, cols={list(df.columns)}")
    dfs[asset] = df

# Load ETH as BTC proxy for step 4
eth_df_full = dfs['ETH'][dfs['ETH']['source'] == 'binance'].copy().sort_values('ts').reset_index(drop=True)
eth_df_full['btc_return'] = eth_df_full['close'].pct_change()

# ── STEP 1: Baseline simulation ───────────────────────────────────────────────
print("\n" + "=" * 70)
print("STEP 1 — BASELINE SIGNAL SIMULATION")
print("=" * 70)

baseline_results = {}
for asset in ['SOL', 'ETH', 'XRP']:
    p = CURRENT_PARAMS[asset]
    df = dfs[asset]
    sigs = simulate_signals(df, p, apply_hour_day_filter=True)
    if len(sigs) == 0:
        print(f"\n{asset}: NO SIGNALS")
        continue
    wr = sigs['win'].mean()
    n  = len(sigs)
    total_pnl = sigs['pnl'].sum()
    ev = sigs['pnl'].mean()
    up_sigs = sigs[sigs['direction'] == 'UP']
    dn_sigs = sigs[sigs['direction'] == 'DOWN']
    up_wr = up_sigs['win'].mean() if len(up_sigs) > 0 else float('nan')
    dn_wr = dn_sigs['win'].mean() if len(dn_sigs) > 0 else float('nan')
    baseline_results[asset] = {'n': n, 'wr': wr, 'ev': ev, 'total_pnl': total_pnl,
                                'up_n': len(up_sigs), 'up_wr': up_wr,
                                'dn_n': len(dn_sigs), 'dn_wr': dn_wr,
                                'sigs': sigs}
    print(f"\n{asset} Baseline:")
    print(f"  n={n}, WR={wr:.1%}, EV={ev:+.4f}, Total PnL={total_pnl:+.2f}")
    print(f"  UP  signals: n={len(up_sigs)}, WR={up_wr:.1%}")
    print(f"  DOWN signals: n={len(dn_sigs)}, WR={dn_wr:.1%}")


# ── STEP 2: Hour/Day heatmap ──────────────────────────────────────────────────
print("\n" + "=" * 70)
print("STEP 2 — HOUR/DAY HEATMAP (no hour/day filter)")
print("=" * 70)

heatmap_results = {}
for asset in ['SOL', 'ETH', 'XRP']:
    p = CURRENT_PARAMS[asset].copy()
    p_nofilt = dict(p)
    p_nofilt['excl_hours'] = []
    p_nofilt['excl_days'] = []
    df = dfs[asset]
    sigs = simulate_signals(df, p_nofilt, apply_hour_day_filter=False)
    heatmap_results[asset] = sigs

    print(f"\n{'─'*50}")
    print(f"{asset} — Hour-by-hour WR (all hours, no filters)")
    print(f"{'Hour':>4} {'n':>6} {'WR%':>7} {'EV/trade':>10} {'flag'}")
    hour_stats = []
    for h in range(24):
        hdf = sigs[sigs['hour_utc'] == h]
        n_h = len(hdf)
        wr_h = hdf['win'].mean() if n_h > 0 else float('nan')
        ev_h = hdf['pnl'].mean() if n_h > 0 else float('nan')
        flag = '' if n_h >= 15 else '(insuf data)'
        hour_stats.append({'hour': h, 'n': n_h, 'wr': wr_h, 'ev': ev_h})
        wr_str = f"{wr_h:.1%}" if not np.isnan(wr_h) else "N/A"
        ev_str = f"{ev_h:+.4f}" if not np.isnan(ev_h) else "N/A"
        print(f"{h:>4} {n_h:>6} {wr_str:>7} {ev_str:>10} {flag}")

    print(f"\n{asset} — Day-of-week WR")
    days = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun']
    day_stats = []
    for d in range(7):
        ddf = sigs[sigs['day_of_week'] == d]
        n_d = len(ddf)
        wr_d = ddf['win'].mean() if n_d > 0 else float('nan')
        ev_d = ddf['pnl'].mean() if n_d > 0 else float('nan')
        flag = '' if n_d >= 15 else '(insuf data)'
        day_stats.append({'day': d, 'name': days[d], 'n': n_d, 'wr': wr_d, 'ev': ev_d})
        wr_str = f"{wr_d:.1%}" if not np.isnan(wr_d) else "N/A"
        ev_str = f"{ev_d:+.4f}" if not np.isnan(ev_d) else "N/A"
        print(f"  {days[d]}: n={n_d:>4}, WR={wr_str:>7}, EV={ev_str:>10} {flag}")

    # Find worst 6 hours (by WR, with n>=15)
    valid_hours = [(s['hour'], s['wr']) for s in hour_stats if s['n'] >= 15]
    valid_hours.sort(key=lambda x: x[1])
    worst6 = [h for h, _ in valid_hours[:6]]
    best_hours = [h for h, _ in valid_hours[-6:]]
    print(f"\n  Worst 6 hours (n>=15): {worst6}")
    print(f"  Best 6 hours  (n>=15): {best_hours}")

    valid_days = [(s['day'], s['wr']) for s in day_stats if s['n'] >= 15]
    valid_days.sort(key=lambda x: x[1])
    worst_days = [d for d, _ in valid_days[:2]]
    print(f"  Worst 2 days  (n>=15): {worst_days} ({[days[d] for d in worst_days]})")

    heatmap_results[asset] = {
        'sigs': sigs,
        'hour_stats': hour_stats,
        'day_stats': day_stats,
        'worst6_hours': worst6,
        'worst2_days': worst_days,
    }


# ── STEP 3: Grid search ───────────────────────────────────────────────────────
print("\n" + "=" * 70)
print("STEP 3 — DEEP GRID SEARCH")
print("=" * 70)

grid_bb_std    = [1.5, 1.8, 2.0, 2.2, 2.5, 2.8, 3.0]
grid_os        = [20, 25, 28, 30, 35]
grid_ob        = [65, 70, 72, 75, 80]
grid_vol       = [1.0, 1.05, 1.10, 1.15, 1.20, 1.30]
grid_rsi_up    = [35, 40, 45, 50]
grid_rsi_down  = [50, 55, 60, 65, 70]

total_combos = (len(grid_bb_std) * len(grid_os) * len(grid_ob) *
                len(grid_vol) * len(grid_rsi_up) * len(grid_rsi_down))
print(f"Total combinations per asset: {total_combos:,}")

best_params = {}

for asset in ['SOL', 'ETH', 'XRP']:
    print(f"\n{asset} grid search...")
    p_base = CURRENT_PARAMS[asset]
    df = dfs[asset]
    b = df[df['source'] == 'binance'].copy().sort_values('ts').reset_index(drop=True)

    # Use worst6_hours and worst2_days from Step 2
    excl_h = heatmap_results[asset]['worst6_hours']
    excl_d = heatmap_results[asset]['worst2_days']

    # Pre-compute close array for BB
    close = b['close'].values
    n_rows = len(close)
    period = 20

    # Pre-compute BB for each bb_std value
    bb_cache = {}
    for bb_std in grid_bb_std:
        bb_up = np.full(n_rows, np.nan)
        bb_lo = np.full(n_rows, np.nan)
        for i in range(period - 1, n_rows):
            window = close[i - period + 1:i + 1]
            m = window.mean()
            s = window.std(ddof=1)
            bb_up[i] = m + bb_std * s
            bb_lo[i] = m - bb_std * s
        bb_cache[bb_std] = (bb_up, bb_lo)

    # Pre-compute base masks
    atr_arr  = b['atr_pct'].values
    vol_arr  = b['vol_ratio'].values
    sma5_arr = b['sma5_dev'].abs().values
    hour_arr = b['hour_utc'].values
    dow_arr  = b['day_of_week'].values
    srsi_arr = b['stochrsi_k'].values
    rsi_arr  = b['rsi14'].values
    close_arr = close

    # Hour/day masks
    hour_mask = ~np.isin(hour_arr, excl_h)
    day_mask  = ~np.isin(dow_arr, excl_d)
    base_time_mask = hour_mask & day_mask

    # Next close (shift -1)
    close_next = np.roll(close_arr, -1)
    close_next[-1] = np.nan

    results = []
    cnt = 0
    for bb_std in grid_bb_std:
        bb_up, bb_lo = bb_cache[bb_std]
        for os_thr in grid_os:
            for ob_thr in grid_ob:
                for vol_min in grid_vol:
                    for rsi_up in grid_rsi_up:
                        for rsi_dn in grid_rsi_down:
                            # Base filter
                            atr_ok  = atr_arr >= p_base['ATR_MIN']
                            vol_ok  = vol_arr >= vol_min
                            sma5_ok = sma5_arr >= p_base['SMA5']
                            base_ok = atr_ok & vol_ok & sma5_ok & base_time_mask

                            # UP signal
                            up_idx = np.where(
                                base_ok &
                                (close_arr <= bb_lo) &
                                (srsi_arr < os_thr) &
                                (rsi_arr < rsi_up)
                            )[0]
                            up_idx = up_idx[up_idx < n_rows - 1]

                            # DOWN signal
                            dn_idx = np.where(
                                base_ok &
                                (close_arr >= bb_up) &
                                (srsi_arr > ob_thr) &
                                (rsi_arr > rsi_dn)
                            )[0]
                            dn_idx = dn_idx[dn_idx < n_rows - 1]

                            # Wins
                            up_wins = (close_next[up_idx] > close_arr[up_idx]).sum()
                            dn_wins = (close_next[dn_idx] < close_arr[dn_idx]).sum()
                            n_up = len(up_idx)
                            n_dn = len(dn_idx)
                            n_total = n_up + n_dn
                            n_wins = up_wins + dn_wins

                            if n_total < 15:
                                continue

                            wr = n_wins / n_total
                            # PnL per trade
                            ev = (n_wins * STAKE * (1/ENTRY_PRICE - 1) * (1 - FEE) +
                                  (n_total - n_wins) * (-STAKE)) / n_total
                            sc = score_combo(n_total, wr)

                            results.append({
                                'bb_std': bb_std, 'os': os_thr, 'ob': ob_thr,
                                'vol': vol_min, 'rsi_up': rsi_up, 'rsi_dn': rsi_dn,
                                'n': n_total, 'wr': wr, 'ev': ev, 'score': sc,
                            })
                            cnt += 1

    print(f"  {cnt} valid combinations evaluated")
    if not results:
        print(f"  No valid results!")
        continue

    res_df = pd.DataFrame(results).sort_values('score', ascending=False)
    top5 = res_df.head(5)
    print(f"\n  Top 5 combinations:")
    print(f"  {'BB_STD':>6} {'OS':>4} {'OB':>4} {'VOL':>6} {'RSI_UP':>7} {'RSI_DN':>7} {'n':>5} {'WR':>7} {'EV/trade':>10} {'Score':>8}")
    for _, row in top5.iterrows():
        print(f"  {row['bb_std']:>6.1f} {row['os']:>4.0f} {row['ob']:>4.0f} {row['vol']:>6.2f} {row['rsi_up']:>7.0f} {row['rsi_dn']:>7.0f} {row['n']:>5.0f} {row['wr']:>7.1%} {row['ev']:>+10.4f} {row['score']:>8.2f}")

    best = top5.iloc[0]
    best_params[asset] = {
        'BB_STD': best['bb_std'],
        'OS': int(best['os']),
        'OB': int(best['ob']),
        'VOL': best['vol'],
        'RSI_UP': int(best['rsi_up']),
        'RSI_DOWN': int(best['rsi_dn']),
        'excl_hours': excl_h,
        'excl_days': excl_d,
        'n': int(best['n']),
        'wr': best['wr'],
        'ev': best['ev'],
        'score': best['score'],
        'ATR_MIN': p_base['ATR_MIN'],
        'SMA5': p_base['SMA5'],
    }
    print(f"\n  BEST: BB_STD={best['bb_std']}, OS={best['os']:.0f}, OB={best['ob']:.0f}, "
          f"VOL={best['vol']:.2f}, RSI_UP={best['rsi_up']:.0f}, RSI_DN={best['rsi_dn']:.0f}")
    print(f"  WR={best['wr']:.1%}, n={best['n']:.0f}, EV={best['ev']:+.4f}/trade")


# ── STEP 4: BTC momentum filter validation ────────────────────────────────────
print("\n" + "=" * 70)
print("STEP 4 — BTC MOMENTUM FILTER VALIDATION (ETH as BTC proxy)")
print("=" * 70)

# ETH return in same candle as BTC proxy
eth_ts_return = eth_df_full.set_index('ts')['btc_return']

for asset in ['SOL', 'ETH', 'XRP']:
    sigs = baseline_results.get(asset, {}).get('sigs', pd.DataFrame())
    if len(sigs) == 0:
        continue

    # Align by timestamp
    sigs2 = sigs.copy()
    sigs2['btc_return'] = sigs2['ts'].map(eth_ts_return)

    THRESH = 0.0005  # 0.05%
    sigs2['btc_dir'] = 'neutral'
    sigs2.loc[sigs2['btc_return'] >  THRESH, 'btc_dir'] = 'UP'
    sigs2.loc[sigs2['btc_return'] < -THRESH, 'btc_dir'] = 'DOWN'

    print(f"\n{asset} BTC filter analysis:")
    print(f"  {'Signal':>5} {'BTC_dir':>8} {'n':>5} {'WR':>7} {'EV':>9}")

    for direction in ['UP', 'DOWN']:
        subset = sigs2[sigs2['direction'] == direction]
        for btc_dir in ['UP', 'DOWN', 'neutral']:
            s = subset[subset['btc_dir'] == btc_dir]
            n = len(s)
            wr = s['win'].mean() if n > 0 else float('nan')
            ev = s['pnl'].mean() if n > 0 else float('nan')
            aligned = (direction == 'UP' and btc_dir == 'UP') or \
                      (direction == 'DOWN' and btc_dir == 'DOWN')
            tag = ' <- aligned' if aligned else ''
            flag = '(insuf)' if n < 15 else ''
            wr_str = f"{wr:.1%}" if not np.isnan(wr) else "N/A"
            ev_str = f"{ev:+.4f}" if not np.isnan(ev) else "N/A"
            print(f"  {direction:>5} {btc_dir:>8} {n:>5} {wr_str:>7} {ev_str:>9} {tag} {flag}")

    # Overall: aligned vs misaligned
    aligned_mask = (
        ((sigs2['direction'] == 'UP') & (sigs2['btc_dir'] == 'UP')) |
        ((sigs2['direction'] == 'DOWN') & (sigs2['btc_dir'] == 'DOWN'))
    )
    misaligned_mask = (
        ((sigs2['direction'] == 'UP') & (sigs2['btc_dir'] == 'DOWN')) |
        ((sigs2['direction'] == 'DOWN') & (sigs2['btc_dir'] == 'UP'))
    )
    a = sigs2[aligned_mask]
    m = sigs2[misaligned_mask]
    neutral = sigs2[sigs2['btc_dir'] == 'neutral']
    a_wr = a['win'].mean() if len(a) > 0 else float('nan')
    m_wr = m['win'].mean() if len(m) > 0 else float('nan')
    n_wr = neutral['win'].mean() if len(neutral) > 0 else float('nan')
    print(f"\n  ALIGNED   (n={len(a):>4}): WR={a_wr:.1%}" if not np.isnan(a_wr) else f"  ALIGNED   (n=0): N/A")
    print(f"  MISALIGNED(n={len(m):>4}): WR={m_wr:.1%}" if not np.isnan(m_wr) else f"  MISALIGNED(n=0): N/A")
    print(f"  NEUTRAL   (n={len(neutral):>4}): WR={n_wr:.1%}" if not np.isnan(n_wr) else f"  NEUTRAL   (n=0): N/A")
    improvement = a_wr - baseline_results[asset]['wr'] if not np.isnan(a_wr) else float('nan')
    print(f"  BTC filter improvement (aligned vs baseline): {improvement:+.1%}")


# ── BB_PCT analysis ───────────────────────────────────────────────────────────
print("\n" + "=" * 70)
print("BB_PCT FILTER ANALYSIS")
print("=" * 70)

for asset in ['SOL', 'ETH', 'XRP']:
    sigs = baseline_results.get(asset, {}).get('sigs', pd.DataFrame())
    if len(sigs) == 0 or 'bb_pct' not in sigs.columns:
        continue
    print(f"\n{asset} bb_pct quantiles for UP signals:")
    up_sigs = sigs[sigs['direction'] == 'UP']
    dn_sigs = sigs[sigs['direction'] == 'DOWN']
    if len(up_sigs) > 10:
        q = up_sigs['bb_pct'].quantile([0.1, 0.25, 0.5, 0.75])
        print(f"  q10={q[0.10]:.3f}, q25={q[0.25]:.3f}, q50={q[0.50]:.3f}, q75={q[0.75]:.3f}")
        # Test bb_pct thresholds
        for thr in [0.05, 0.10, 0.15, 0.20]:
            s = up_sigs[up_sigs['bb_pct'] < thr]
            if len(s) >= 15:
                print(f"  bb_pct<{thr}: n={len(s)}, WR={s['win'].mean():.1%}")
    if len(dn_sigs) > 10:
        print(f"  DOWN signals bb_pct quantiles:")
        q = dn_sigs['bb_pct'].quantile([0.25, 0.5, 0.75, 0.9])
        print(f"  q25={q[0.25]:.3f}, q50={q[0.50]:.3f}, q75={q[0.75]:.3f}, q90={q[0.90]:.3f}")
        for thr in [0.80, 0.85, 0.90, 0.95]:
            s = dn_sigs[dn_sigs['bb_pct'] > thr]
            if len(s) >= 15:
                print(f"  bb_pct>{thr}: n={len(s)}, WR={s['win'].mean():.1%}")


# ── Summary for Step 5 ────────────────────────────────────────────────────────
print("\n" + "=" * 70)
print("SUMMARY — OPTIMAL PARAMETERS PER ASSET")
print("=" * 70)

BUDGETS = {'SOL': 20.0, 'ETH': 25.0, 'XRP': 30.0}
# Approximate trades per month: ~96 candles/day * 30 days = 2880 candles
# Signals are sparse — use baseline rate

for asset in ['SOL', 'ETH', 'XRP']:
    bl = baseline_results.get(asset, {})
    bp = best_params.get(asset, {})
    budget = BUDGETS[asset]
    print(f"\n{asset}:")
    if bl:
        print(f"  Baseline: n={bl['n']}, WR={bl['wr']:.1%}, EV={bl['ev']:+.4f}/trade, PnL={bl['total_pnl']:+.2f}")
    if bp:
        print(f"  Optimal:  n={bp['n']}, WR={bp['wr']:.1%}, EV={bp['ev']:+.4f}/trade")
        print(f"  Params: BB_STD={bp['BB_STD']}, OS={bp['OS']}, OB={bp['OB']}, VOL={bp['VOL']:.2f}")
        print(f"          RSI_UP={bp['RSI_UP']}, RSI_DOWN={bp['RSI_DOWN']}")
        print(f"          excl_hours={bp['excl_hours']}")
        print(f"          excl_days={bp['excl_days']}")

        # Monthly EV estimate
        # Dataset is 6 months, so monthly = n/6 trades
        monthly_trades = bp['n'] / 6.0
        monthly_ev = monthly_trades * bp['ev']
        roi = monthly_ev / budget * 100
        print(f"  Monthly: ~{monthly_trades:.1f} trades, EV={monthly_ev:+.2f} USDC, ROI={roi:+.1f}% on ${budget}")

print("\n" + "=" * 70)
print("ANALYSIS COMPLETE")
print("=" * 70)

# Save best_params for Step 5
import json
with open('D:/claude/polybot/research/best_params_v2.json', 'w') as f:
    # Convert numpy types
    def convert(obj):
        if isinstance(obj, (np.integer,)): return int(obj)
        if isinstance(obj, (np.floating,)): return float(obj)
        if isinstance(obj, list): return [convert(i) for i in obj]
        if isinstance(obj, dict): return {k: convert(v) for k, v in obj.items()}
        return obj
    json.dump(convert(best_params), f, indent=2)
print("Saved best_params_v2.json")

# Save heatmap stats
heatmap_export = {}
for asset in ['SOL', 'ETH', 'XRP']:
    if asset in heatmap_results:
        hr = heatmap_results[asset]
        heatmap_export[asset] = {
            'hour_stats': hr['hour_stats'],
            'day_stats': [{k: v for k, v in d.items() if k != 'wr' or True} for d in hr['day_stats']],
            'worst6_hours': hr['worst6_hours'],
            'worst2_days': hr['worst2_days'],
        }
with open('D:/claude/polybot/research/heatmap_v2.json', 'w') as f:
    json.dump(convert(heatmap_export), f, indent=2)
print("Saved heatmap_v2.json")

# Save baseline results (without sigs df)
baseline_export = {}
for asset, bl in baseline_results.items():
    baseline_export[asset] = {k: v for k, v in bl.items() if k != 'sigs'}
with open('D:/claude/polybot/research/baseline_v2.json', 'w') as f:
    json.dump(convert(baseline_export), f, indent=2)
print("Saved baseline_v2.json")
