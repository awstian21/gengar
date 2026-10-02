import sys
sys.stdout.reconfigure(encoding='utf-8')

"""
daily_tf_filter.py
==================
Backtest: does adding D-1 daily timeframe confirmators improve WR for XRP and SOL?

Two WIN definitions are tested:
  WIN_NEXT  : next candle close moves in signal direction (matches historical baselines)
  WIN_8C    : in next 8 candles (2h), price closes beyond BB midline (spec outcome)

Baselines:
  XRP v2.2  (with VP gate): historical n=113, WR=61.95%, Z=2.54  [WIN_NEXT basis]
  SOL v2.1              : historical n=657,  WR=56.6%,  Z=2.25   [WIN_NEXT basis]
  (Note: historical counts from longer/different dataset period)
  Current dataset: 6 months Binance 15m (2025-10-15 -> 2026-04-13)
"""

import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
from pathlib import Path

RESEARCH_DIR = Path("D:/claude/polybot/research")
REPORT_PATH  = RESEARCH_DIR / "daily_tf_report.txt"

# ─── TA helpers ───────────────────────────────────────────────────────────────

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def calc_bb(series, period=20, std=2.0):
    ma = series.rolling(period).mean()
    sd = series.rolling(period).std()
    return ma + std*sd, ma - std*sd  # upper, lower

def calc_stochrsi_k(series, rsi_p=14, stoch_p=14, k_p=3):
    rsi = calc_rsi(series, rsi_p)
    lo = rsi.rolling(stoch_p).min()
    hi = rsi.rolling(stoch_p).max()
    k_raw = 100 * (rsi - lo) / (hi - lo + 1e-9)
    return k_raw.rolling(k_p).mean()

def calc_atr(high, low, close, period=14):
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low  - close.shift()).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1/period, adjust=False).mean()

def calc_vol_ma(volume, period=20):
    return volume.rolling(period).mean()

def calc_poc_series(closes_arr, volumes_arr, window=200):
    """
    Rolling Volume Profile POC over `window` bars.
    Returns numpy array of POC values (NaN for first `window` bars).
    """
    n = len(closes_arr)
    poc = np.full(n, np.nan)
    for i in range(window, n):
        c = closes_arr[i-window:i]
        v = volumes_arr[i-window:i]
        lo, hi = c.min(), c.max()
        if hi <= lo:
            poc[i] = lo
            continue
        bins = np.linspace(lo, hi, 51)
        idx_ = np.searchsorted(bins, c, side='right') - 1
        idx_ = np.clip(idx_, 0, 49)
        vol_bins = np.zeros(50)
        for j in range(len(c)):
            vol_bins[idx_[j]] += v[j]
        best = np.argmax(vol_bins)
        poc[i] = (bins[best] + bins[best+1]) / 2.0
    return poc

# ─── Load & prep ──────────────────────────────────────────────────────────────

def load_asset(name):
    df = pd.read_parquet(RESEARCH_DIR / f"{name}_ohlcv_15m.parquet")
    df = df[df['source'] == 'binance'].copy()
    df = df.sort_values('ts').reset_index(drop=True)
    df['ts'] = pd.to_datetime(df['ts'])
    return df

# ─── Compute 15m signals ──────────────────────────────────────────────────────

def compute_signals(df, cfg):
    """
    Compute UP/DOWN signals using production params in cfg.
    Returns signal DataFrame with columns: idx, ts, direction, close, bb_mid,
                                           win_next, win_8c
    cfg keys:
      BB_STD, OS (oversold), OB (overbought), OB_ASYM (for down),
      VOL_MULT, SMA5_THRESH, ATR_MIN, RSI_UP_MAX, RSI_DN_MIN,
      EXCL_HOURS, EXCL_DAYS, USE_VP (bool)
    """
    s      = df['close']
    h      = df['high']
    lo_col = df['low']
    v      = df['volume']
    hour   = df['hour_utc']
    dow    = df['day_of_week']
    n      = len(df)

    # Indicators (recompute with correct params)
    bb_upper, bb_lower = calc_bb(s, 20, cfg['BB_STD'])
    bb_mid = s.rolling(20).mean()
    stochrsi_k = calc_stochrsi_k(s, 14, 14, 3)
    rsi14 = calc_rsi(s, 14)
    sma5 = s.rolling(5).mean()
    atr = calc_atr(h, lo_col, s, 14)
    vol_ma = calc_vol_ma(v, 20)

    atr_pct  = atr / s
    sma5_pct = (sma5 - s).abs() / s
    vol_ok   = v > vol_ma * cfg['VOL_MULT']

    base_ok = (
        vol_ok &
        (sma5_pct < cfg['SMA5_THRESH']) &
        (atr_pct  > cfg['ATR_MIN']) &
        ~hour.isin(cfg['EXCL_HOURS']) &
        ~dow.isin(cfg['EXCL_DAYS'])
    )

    sig_up = base_ok & (s < bb_lower) & (stochrsi_k < cfg['OS'])     & (rsi14 < cfg['RSI_UP_MAX'])
    sig_dn = base_ok & (s > bb_upper) & (stochrsi_k > cfg['OB_ASYM']) & (rsi14 > cfg['RSI_DN_MIN'])

    # VP gate (XRP only)
    if cfg.get('USE_VP', False):
        poc = calc_poc_series(s.values, v.values, 200)
        poc_s = pd.Series(poc)
        vp_ok = (s - poc_s).abs() / poc_s.replace(0, np.nan) < 0.005
        sig_up = sig_up & vp_ok
        sig_dn = sig_dn & vp_ok

    # Build signals with outcome
    s_arr   = s.values
    mid_arr = bb_mid.values
    ts_arr  = df['ts'].values

    rows = []
    for i in range(n - 8):  # need 8 future candles for win_8c
        if not (sig_up.iloc[i] or sig_dn.iloc[i]):
            continue
        direction = 'UP' if sig_up.iloc[i] else 'DOWN'
        entry = s_arr[i]
        mid   = mid_arr[i]
        fut   = s_arr[i+1:i+9]

        # WIN_NEXT: next candle direction
        if direction == 'UP':
            win_next = bool(s_arr[i+1] > entry)
            win_8c   = bool(np.any(fut >= mid))
        else:
            win_next = bool(s_arr[i+1] < entry)
            win_8c   = bool(np.any(fut <= mid))

        rows.append({
            'idx'      : i,
            'ts'       : ts_arr[i],
            'direction': direction,
            'close'    : entry,
            'bb_mid'   : mid,
            'win_next' : win_next,
            'win_8c'   : win_8c,
        })

    return pd.DataFrame(rows)

# ─── Compute daily indicators ─────────────────────────────────────────────────

def compute_daily(df_15m):
    """
    Resample binance 15m to daily OHLCV, compute indicators.
    Returns DataFrame indexed by UTC date with columns:
      d_rsi14, d_bb_pos, d_trend, d_atr_pct, d_vol_ratio, d_atr_high
    """
    df = df_15m.set_index('ts')
    daily = df.resample('D').agg(
        open   = ('open',   'first'),
        high   = ('high',   'max'),
        low    = ('low',    'min'),
        close  = ('close',  'last'),
        volume = ('volume', 'sum'),
    ).dropna(subset=['close'])

    s = daily['close']
    daily['d_rsi14'] = calc_rsi(s, 14)

    bb_up, bb_lo = calc_bb(s, 20, 2.0)
    daily['d_bb_pos'] = (s - bb_lo) / (bb_up - bb_lo + 1e-9)

    sma20 = s.rolling(20).mean()
    daily['d_trend'] = s > sma20  # True = bullish

    atr_d = calc_atr(daily['high'], daily['low'], daily['close'], 14)
    daily['d_atr_pct'] = atr_d / daily['close']

    vol_ma_d = calc_vol_ma(daily['volume'], 20)
    daily['d_vol_ratio'] = daily['volume'] / (vol_ma_d + 1e-9)

    # ATR 66th percentile gate
    atr_p66 = daily['d_atr_pct'].dropna().quantile(0.66)
    daily['d_atr_high'] = daily['d_atr_pct'] > atr_p66

    return daily[['d_rsi14','d_bb_pos','d_trend','d_atr_pct','d_vol_ratio','d_atr_high']].copy()

def attach_daily(signals, daily_df):
    """
    For each signal row, attach D-1 daily indicators (no lookahead).
    """
    signals = signals.copy()
    ts = pd.to_datetime(signals['ts'])
    prev_dates = ts.dt.normalize() - pd.Timedelta(days=1)

    cols = daily_df.columns.tolist()
    data = {c: [] for c in cols}
    for d in prev_dates:
        if d in daily_df.index:
            row = daily_df.loc[d]
            for c in cols:
                data[c].append(row[c])
        else:
            for c in cols:
                data[c].append(np.nan)

    for c in cols:
        signals[c] = data[c]

    return signals.dropna(subset=['d_rsi14', 'd_bb_pos', 'd_trend'])

# ─── Stats ────────────────────────────────────────────────────────────────────

def stats(n_win, n):
    if n == 0:
        return 0.0, 0.0, 0.0
    wr = n_win / n
    z  = (wr - 0.5) / np.sqrt(0.25 / n)
    ev_norm = wr * z  # combined quality × significance
    return wr, z, ev_norm

# ─── Main ─────────────────────────────────────────────────────────────────────

def run_backtest():
    lines = []
    def log(s=""):
        print(s)
        lines.append(str(s))

    log("=" * 70)
    log("DAILY TIMEFRAME FILTER BACKTEST")
    log("XRP v2.2  +  SOL v2.1  |  D-1 confirmators")
    log("=" * 70)

    # ── XRP v2.2 config ───────────────────────────────────────────────────────
    XRP_CFG = dict(
        BB_STD=2.50, OS=25, OB=72, OB_ASYM=85,
        VOL_MULT=1.15, SMA5_THRESH=0.006, ATR_MIN=0.0012,
        RSI_UP_MAX=40, RSI_DN_MIN=50,
        EXCL_HOURS=[16,13,1,14,8,15], EXCL_DAYS=[1,3,6],
        USE_VP=True,
    )
    # ── SOL v2.1 config ───────────────────────────────────────────────────────
    SOL_CFG = dict(
        BB_STD=1.50, OS=35, OB=65, OB_ASYM=65,
        VOL_MULT=1.05, SMA5_THRESH=0.004, ATR_MIN=0.0010,
        RSI_UP_MAX=50, RSI_DN_MIN=50,
        EXCL_HOURS=[23,8,0,15,16,14], EXCL_DAYS=[0,1],
        USE_VP=False,
    )

    log("\n[LOADING DATA]")
    xrp_raw = load_asset("xrp")
    sol_raw = load_asset("sol")
    log(f"  XRP 15m candles (binance): {len(xrp_raw)}")
    log(f"  SOL 15m candles (binance): {len(sol_raw)}")
    log(f"  Date range: {xrp_raw['ts'].min().date()} -> {xrp_raw['ts'].max().date()}")

    log("\n[COMPUTING SIGNALS  (VP POC for XRP may take ~30s)]")
    xrp_sigs_raw = compute_signals(xrp_raw, XRP_CFG)
    sol_sigs_raw = compute_signals(sol_raw, SOL_CFG)
    log(f"  XRP signals (with VP gate): {len(xrp_sigs_raw)}")
    log(f"  SOL signals              : {len(sol_sigs_raw)}")

    log("\n[COMPUTING DAILY INDICATORS]")
    xrp_daily = compute_daily(xrp_raw)
    sol_daily = compute_daily(sol_raw)

    xrp_sigs = attach_daily(xrp_sigs_raw, xrp_daily)
    sol_sigs = attach_daily(sol_sigs_raw, sol_daily)
    log(f"  XRP signals with D-1 data: {len(xrp_sigs)}")
    log(f"  SOL signals with D-1 data: {len(sol_sigs)}")

    # ── Baselines ─────────────────────────────────────────────────────────────
    log("\n" + "=" * 70)
    log("BASELINES (current dataset, 6 months)")
    log("=" * 70)

    for label, sigs, n_min in [("XRP", xrp_sigs, 30), ("SOL", sol_sigs, 50)]:
        n = len(sigs)
        for win_col, win_label in [("win_next", "WIN_NEXT (next-candle)"),
                                   ("win_8c",   "WIN_8C  (reach BB mid in 8c)")]:
            wins = sigs[win_col].sum()
            wr, z, ev = stats(wins, n)
            sig = "*" if z >= 2.0 else " "
            log(f"  {label} {win_label}: n={n}, WR={wr*100:.2f}%, Z={z:.2f}{sig}, EV_norm={ev:.3f}")

        # Breakdown by direction
        for dir_ in ['UP', 'DOWN']:
            sub = sigs[sigs['direction'] == dir_]
            if len(sub) == 0:
                continue
            wn, zn, _ = stats(sub['win_next'].sum(), len(sub))
            w8, z8, _ = stats(sub['win_8c'].sum(),   len(sub))
            log(f"    {label} {dir_}: n={len(sub)}, "
                f"WR_next={wn*100:.2f}%(Z={zn:.2f}), WR_8c={w8*100:.2f}%(Z={z8:.2f})")

    xrp_n_base = len(xrp_sigs)
    sol_n_base = len(sol_sigs)

    # Baselines for deltas
    def base_wr(sigs, col):
        return sigs[col].sum() / len(sigs) if len(sigs) > 0 else 0.5

    xrp_wr_base_next = base_wr(xrp_sigs, 'win_next')
    xrp_wr_base_8c   = base_wr(xrp_sigs, 'win_8c')
    sol_wr_base_next = base_wr(sol_sigs, 'win_next')
    sol_wr_base_8c   = base_wr(sol_sigs, 'win_8c')

    # ── Filter definitions ────────────────────────────────────────────────────

    def D_RSI_UP(sigs):
        up = sigs['direction'] == 'UP'
        dn = sigs['direction'] == 'DOWN'
        return (up & (sigs['d_rsi14'] < 50)) | (dn & (sigs['d_rsi14'] > 50))

    def D_TREND_CONTRA(sigs):
        up = sigs['direction'] == 'UP'
        dn = sigs['direction'] == 'DOWN'
        return (up & (sigs['d_trend'] == False)) | (dn & (sigs['d_trend'] == True))

    def D_TREND_WITH(sigs):
        up = sigs['direction'] == 'UP'
        dn = sigs['direction'] == 'DOWN'
        return (up & (sigs['d_trend'] == True)) | (dn & (sigs['d_trend'] == False))

    def D_BB_POS(sigs):
        up = sigs['direction'] == 'UP'
        dn = sigs['direction'] == 'DOWN'
        return (up & (sigs['d_bb_pos'] < 0.35)) | (dn & (sigs['d_bb_pos'] > 0.65))

    def D_ATR_HIGH(sigs):
        return sigs['d_atr_high'] == True

    def D_VOL_HIGH(sigs):
        return sigs['d_vol_ratio'] > 1.2

    def COMBO_1(sigs):
        return D_RSI_UP(sigs) & D_BB_POS(sigs)

    def COMBO_2(sigs):
        return D_TREND_CONTRA(sigs) & D_RSI_UP(sigs)

    def COMBO_3(sigs):
        return D_ATR_HIGH(sigs) & D_RSI_UP(sigs)

    FILTERS = [
        ("D_RSI_UP",                   D_RSI_UP),
        ("D_TREND_CONTRA",             D_TREND_CONTRA),
        ("D_TREND_WITH",               D_TREND_WITH),
        ("D_BB_POS_UP",                D_BB_POS),
        ("D_ATR_HIGH",                 D_ATR_HIGH),
        ("D_VOL_HIGH",                 D_VOL_HIGH),
        ("COMBO_1 (D_RSI+D_BB_POS)",   COMBO_1),
        ("COMBO_2 (D_TREND_C+D_RSI)",  COMBO_2),
        ("COMBO_3 (D_ATR+D_RSI)",      COMBO_3),
    ]

    # ── Run filters ───────────────────────────────────────────────────────────
    log("\n" + "=" * 70)
    log("FILTER RESULTS  [primary: WIN_NEXT to match production baselines]")
    log("=" * 70)

    summary = []

    for fname, ffn in FILTERS:
        xrp_f = xrp_sigs[ffn(xrp_sigs)]
        sol_f = sol_sigs[ffn(sol_sigs)]

        xn, sn = len(xrp_f), len(sol_f)
        xrp_ok = xn >= 30
        sol_ok = sn >= 50

        # Compute both WIN variants
        def row_stats(filt, col, base_wr_val, n_base):
            n  = len(filt)
            if n == 0:
                return dict(n=n, wr=0, z=0, ev=0, dwr=float('nan'), pct_filt=100.0)
            wins    = filt[col].sum()
            wr, z, ev = stats(wins, n)
            dwr    = (wr - base_wr_val) * 100
            pct_f  = (1 - n / n_base) * 100
            return dict(n=n, wr=wr, z=z, ev=ev, dwr=dwr, pct_filt=pct_f)

        xrp_next = row_stats(xrp_f, 'win_next', xrp_wr_base_next, xrp_n_base)
        xrp_8c   = row_stats(xrp_f, 'win_8c',   xrp_wr_base_8c,   xrp_n_base)
        sol_next = row_stats(sol_f, 'win_next', sol_wr_base_next, sol_n_base)
        sol_8c   = row_stats(sol_f, 'win_8c',   sol_wr_base_8c,   sol_n_base)

        log(f"\nFilter: {fname}")

        if xrp_ok:
            sx = "*" if xrp_next['z'] >= 2.0 else " "
            log(f"  XRP {sx}: n={xn} ({xrp_next['pct_filt']:.1f}% filtered)")
            log(f"    WIN_NEXT: WR={xrp_next['wr']*100:.2f}% (delta={xrp_next['dwr']:+.2f}pp)"
                f"  Z={xrp_next['z']:.2f}  EV={xrp_next['ev']:.3f}")
            log(f"    WIN_8C  : WR={xrp_8c['wr']*100:.2f}% (delta={xrp_8c['dwr']:+.2f}pp)"
                f"  Z={xrp_8c['z']:.2f}  EV={xrp_8c['ev']:.3f}")
            # Direction breakdown
            for dir_ in ['UP', 'DOWN']:
                sub = xrp_f[xrp_f['direction'] == dir_]
                if len(sub) >= 5:
                    wn2, zn2, _ = stats(sub['win_next'].sum(), len(sub))
                    log(f"    XRP {dir_}: n={len(sub)}, WR_next={wn2*100:.2f}%, Z={zn2:.2f}")
        else:
            log(f"  XRP: n={xn} < 30 — SKIP (insufficient)")

        if sol_ok:
            ss = "*" if sol_next['z'] >= 2.0 else " "
            log(f"  SOL {ss}: n={sn} ({sol_next['pct_filt']:.1f}% filtered)")
            log(f"    WIN_NEXT: WR={sol_next['wr']*100:.2f}% (delta={sol_next['dwr']:+.2f}pp)"
                f"  Z={sol_next['z']:.2f}  EV={sol_next['ev']:.3f}")
            log(f"    WIN_8C  : WR={sol_8c['wr']*100:.2f}% (delta={sol_8c['dwr']:+.2f}pp)"
                f"  Z={sol_8c['z']:.2f}  EV={sol_8c['ev']:.3f}")
            for dir_ in ['UP', 'DOWN']:
                sub = sol_f[sol_f['direction'] == dir_]
                if len(sub) >= 15:
                    wn2, zn2, _ = stats(sub['win_next'].sum(), len(sub))
                    log(f"    SOL {dir_}: n={len(sub)}, WR_next={wn2*100:.2f}%, Z={zn2:.2f}")
        else:
            log(f"  SOL: n={sn} < 50 — SKIP (insufficient)")

        summary.append(dict(
            filter=fname,
            xrp_n=xn, xrp_ok=xrp_ok,
            xrp_wr_next=xrp_next['wr'], xrp_z_next=xrp_next['z'],
            xrp_dwr_next=xrp_next['dwr'], xrp_ev_next=xrp_next['ev'],
            xrp_wr_8c=xrp_8c['wr'], xrp_z_8c=xrp_8c['z'],
            xrp_pct_filt=xrp_next['pct_filt'],
            sol_n=sn, sol_ok=sol_ok,
            sol_wr_next=sol_next['wr'], sol_z_next=sol_next['z'],
            sol_dwr_next=sol_next['dwr'], sol_ev_next=sol_next['ev'],
            sol_wr_8c=sol_8c['wr'], sol_z_8c=sol_8c['z'],
            sol_pct_filt=sol_next['pct_filt'],
        ))

    # ── Summary table ─────────────────────────────────────────────────────────
    log("\n" + "=" * 70)
    log("SUMMARY TABLE — WIN_NEXT  (primary, matches production baselines)")
    log("Sorted by SOL EV_norm desc")
    log("=" * 70)
    hdr = (f"{'Filter':<36} "
           f"{'XRP_n':>5} {'XRP_WR':>7} {'XRP_Z':>6} {'XRP_d':>7} | "
           f"{'SOL_n':>5} {'SOL_WR':>7} {'SOL_Z':>6} {'SOL_d':>7}")
    log(hdr)
    log("-" * len(hdr))

    valid = [r for r in summary if r['sol_ok']]
    sorted_rows = sorted(valid, key=lambda r: r['sol_ev_next'], reverse=True)

    for r in sorted_rows:
        xs = "*" if r['xrp_z_next'] >= 2.0 and r['xrp_ok'] else " "
        ss = "*" if r['sol_z_next'] >= 2.0 else " "
        xrp_wr = f"{r['xrp_wr_next']*100:.2f}%{xs}" if r['xrp_ok'] else "  n/a  "
        xrp_z  = f"{r['xrp_z_next']:.2f}" if r['xrp_ok'] else " n/a"
        xrp_d  = f"{r['xrp_dwr_next']:+.2f}pp" if r['xrp_ok'] and not np.isnan(r['xrp_dwr_next']) else "  n/a"
        log(f"{r['filter']:<36} "
            f"{r['xrp_n']:>5} {xrp_wr:>8} {xrp_z:>6} {xrp_d:>7} | "
            f"{r['sol_n']:>5} {r['sol_wr_next']*100:.2f}%{ss} {r['sol_z_next']:>6.2f} "
            f"{r['sol_dwr_next']:>+7.2f}pp")

    log("\n* = Z >= 2.0 (p<0.05 one-tailed)")

    # ── Summary table 8C ──────────────────────────────────────────────────────
    log("\n" + "=" * 70)
    log("SUMMARY TABLE — WIN_8C  (reach BB midline in 8 candles)")
    log("=" * 70)
    log(hdr)
    log("-" * len(hdr))

    valid_8c = [r for r in summary if r['sol_ok']]
    sorted_8c = sorted(valid_8c, key=lambda r: r['sol_z_8c'], reverse=True)

    for r in sorted_8c:
        xs = "*" if r['xrp_z_8c'] >= 2.0 and r['xrp_ok'] else " "
        ss = "*" if r['sol_z_8c'] >= 2.0 else " "
        xrp_wr = f"{r['xrp_wr_8c']*100:.2f}%{xs}" if r['xrp_ok'] else "  n/a  "
        xrp_z  = f"{r['xrp_z_8c']:.2f}" if r['xrp_ok'] else " n/a"
        # delta for 8c
        xrp_d8 = (r['xrp_wr_8c'] - xrp_wr_base_8c) * 100 if r['xrp_ok'] else float('nan')
        sol_d8 = (r['sol_wr_8c'] - sol_wr_base_8c) * 100
        xrp_ds = f"{xrp_d8:+.2f}pp" if r['xrp_ok'] else "  n/a"
        log(f"{r['filter']:<36} "
            f"{r['xrp_n']:>5} {xrp_wr:>8} {xrp_z:>6} {xrp_ds:>7} | "
            f"{r['sol_n']:>5} {r['sol_wr_8c']*100:.2f}%{ss} {r['sol_z_8c']:>6.2f} "
            f"{sol_d8:>+7.2f}pp")

    log("\n* = Z >= 2.0 (p<0.05 one-tailed)")

    # ── Baselines summary ─────────────────────────────────────────────────────
    log("\n" + "=" * 70)
    log("BASELINE REFERENCE")
    log("=" * 70)
    xrp_wn, xrp_zn, _ = stats(xrp_sigs['win_next'].sum(), xrp_n_base)
    xrp_w8, xrp_z8, _ = stats(xrp_sigs['win_8c'].sum(),   xrp_n_base)
    sol_wn, sol_zn, _ = stats(sol_sigs['win_next'].sum(), sol_n_base)
    sol_w8, sol_z8, _ = stats(sol_sigs['win_8c'].sum(),   sol_n_base)
    log(f"  XRP (n={xrp_n_base}):  WIN_NEXT WR={xrp_wn*100:.2f}% Z={xrp_zn:.2f}"
        f"  |  WIN_8C WR={xrp_w8*100:.2f}% Z={xrp_z8:.2f}")
    log(f"  SOL (n={sol_n_base}):  WIN_NEXT WR={sol_wn*100:.2f}% Z={sol_zn:.2f}"
        f"  |  WIN_8C WR={sol_w8*100:.2f}% Z={sol_z8:.2f}")
    log(f"  Historical XRP baseline: n=113,  WR=61.95%, Z=2.54  (deep_opt VP gate, longer dataset)")
    log(f"  Historical SOL baseline: n=657,  WR=56.60%, Z=2.25  (alt_strategy_v2, all 6mo)")
    log(f"  Note: Historical counts differ due to different outcome (next-candle, no 8c)")
    log(f"        and exact parameter set used in each prior backtest script.")

    # ── Recommendations ───────────────────────────────────────────────────────
    log("\n" + "=" * 70)
    log("RECOMMENDATIONS")
    log("=" * 70)

    # Best WIN_NEXT filters
    xrp_candidates = [r for r in summary if r['xrp_ok'] and r['xrp_z_next'] >= 2.0]
    sol_candidates = [r for r in summary if r['sol_ok'] and r['sol_z_next'] >= 2.0]

    xrp_best = sorted(xrp_candidates, key=lambda r: r['xrp_ev_next'], reverse=True)
    sol_best = sorted(sol_candidates, key=lambda r: r['sol_ev_next'], reverse=True)

    if xrp_best:
        r = xrp_best[0]
        log(f"\n  XRP best filter (WIN_NEXT): {r['filter']}")
        log(f"    n={r['xrp_n']}, WR={r['xrp_wr_next']*100:.2f}%, Z={r['xrp_z_next']:.2f}, "
            f"delta={r['xrp_dwr_next']:+.2f}pp, filtered={r['xrp_pct_filt']:.1f}%")
    else:
        log(f"\n  XRP: no filter reached Z>=2.0 with n>=30")
        # Show best near-miss
        near = sorted([r for r in summary if r['xrp_ok']],
                      key=lambda r: r['xrp_z_next'], reverse=True)
        if near:
            r = near[0]
            log(f"    Best attempt: {r['filter']}, n={r['xrp_n']}, "
                f"WR={r['xrp_wr_next']*100:.2f}%, Z={r['xrp_z_next']:.2f}")

    if sol_best:
        r = sol_best[0]
        log(f"\n  SOL best filter (WIN_NEXT): {r['filter']}")
        log(f"    n={r['sol_n']}, WR={r['sol_wr_next']*100:.2f}%, Z={r['sol_z_next']:.2f}, "
            f"delta={r['sol_dwr_next']:+.2f}pp, filtered={r['sol_pct_filt']:.1f}%")
    else:
        log(f"\n  SOL: no filter reached Z>=2.0 with n>=50")
        near = sorted([r for r in summary if r['sol_ok']],
                      key=lambda r: r['sol_z_next'], reverse=True)
        if near:
            r = near[0]
            log(f"    Best attempt: {r['filter']}, n={r['sol_n']}, "
                f"WR={r['sol_wr_next']*100:.2f}%, Z={r['sol_z_next']:.2f}")

    # 8c outcome best
    xrp_best_8c = sorted([r for r in summary if r['xrp_ok'] and r['xrp_z_8c'] >= 2.0],
                          key=lambda r: r['xrp_z_8c'], reverse=True)
    sol_best_8c = sorted([r for r in summary if r['sol_ok'] and r['sol_z_8c'] >= 2.0],
                          key=lambda r: r['sol_z_8c'], reverse=True)

    if xrp_best_8c:
        r = xrp_best_8c[0]
        log(f"\n  XRP best filter (WIN_8C): {r['filter']}")
        log(f"    n={r['xrp_n']}, WR={r['xrp_wr_8c']*100:.2f}%, Z={r['xrp_z_8c']:.2f}")
    if sol_best_8c:
        r = sol_best_8c[0]
        log(f"\n  SOL best filter (WIN_8C): {r['filter']}")
        log(f"    n={r['sol_n']}, WR={r['sol_wr_8c']*100:.2f}%, Z={r['sol_z_8c']:.2f}")

    log("\n" + "=" * 70)
    log("END OF REPORT")
    log("=" * 70)

    # Save report
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\n[Report saved to {REPORT_PATH}]")

if __name__ == "__main__":
    run_backtest()
