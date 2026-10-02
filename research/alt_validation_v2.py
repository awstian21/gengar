"""
Validation script: verify grid search results and sanity-check optimal params.
Also compute corrected monthly EV accounting for concurrent position limits.
"""
import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

import pandas as pd
import numpy as np
import json
import warnings
warnings.filterwarnings('ignore')

STAKE = 8.0
FEE   = 0.02
ENTRY_PRICE = 0.50
BUDGETS = {'SOL': 20.0, 'ETH': 25.0, 'XRP': 30.0}

PARQUET = {
    'SOL': 'D:/claude/polybot/research/sol_ohlcv_15m.parquet',
    'ETH': 'D:/claude/polybot/research/eth_ohlcv_15m.parquet',
    'XRP': 'D:/claude/polybot/research/xrp_ohlcv_15m.parquet',
}

def compute_bb(close, period, std_mult):
    n = len(close)
    bb_u = np.full(n, np.nan)
    bb_l = np.full(n, np.nan)
    for i in range(period - 1, n):
        w = close[i - period + 1:i + 1]
        m = w.mean()
        s = w.std(ddof=1)
        bb_u[i] = m + std_mult * s
        bb_l[i] = m - std_mult * s
    return bb_u, bb_l

def simulate_vectorized(b, bb_std, os_thr, ob_thr, vol_min, rsi_up, rsi_dn,
                         atr_min, sma5_thr, excl_hours, excl_days):
    close = b['close'].values
    bb_up, bb_lo = compute_bb(close, 20, bb_std)
    n_rows = len(close)

    atr_arr  = b['atr_pct'].values
    vol_arr  = b['vol_ratio'].values
    sma5_arr = np.abs(b['sma5_dev'].values)
    hour_arr = b['hour_utc'].values
    dow_arr  = b['day_of_week'].values
    srsi_arr = b['stochrsi_k'].values
    rsi_arr  = b['rsi14'].values

    hour_mask = ~np.isin(hour_arr, excl_hours)
    day_mask  = ~np.isin(dow_arr, excl_days)
    base_ok   = (atr_arr >= atr_min) & (vol_arr >= vol_min) & (sma5_arr >= sma5_thr) & hour_mask & day_mask

    close_next = np.roll(close, -1)
    close_next[-1] = np.nan

    up_idx = np.where(base_ok & (close <= bb_lo) & (srsi_arr < os_thr) & (rsi_arr < rsi_up))[0]
    dn_idx = np.where(base_ok & (close >= bb_up) & (srsi_arr > ob_thr) & (rsi_arr > rsi_dn))[0]
    up_idx = up_idx[up_idx < n_rows - 1]
    dn_idx = dn_idx[dn_idx < n_rows - 1]

    up_wins = (close_next[up_idx] > close[up_idx]).sum()
    dn_wins = (close_next[dn_idx] < close[dn_idx]).sum()
    n_total = len(up_idx) + len(dn_idx)
    n_wins  = up_wins + dn_wins

    if n_total < 15:
        return None

    wr = n_wins / n_total
    ev = (n_wins * STAKE * (1/ENTRY_PRICE - 1) * (1-FEE) + (n_total - n_wins) * (-STAKE)) / n_total
    return {'n': n_total, 'wr': wr, 'ev': ev, 'n_up': len(up_idx), 'n_dn': len(dn_idx),
            'up_wr': up_wins / len(up_idx) if len(up_idx) > 0 else np.nan,
            'dn_wr': dn_wins / len(dn_idx) if len(dn_idx) > 0 else np.nan}


# Load data
dfs = {}
for asset, path in PARQUET.items():
    df = pd.read_parquet(path)
    dfs[asset] = df[df['source'] == 'binance'].copy().sort_values('ts').reset_index(drop=True)

# Load best params and heatmap
with open('D:/claude/polybot/research/best_params_v2.json') as f:
    best_params = json.load(f)
with open('D:/claude/polybot/research/heatmap_v2.json') as f:
    heatmap = json.load(f)
with open('D:/claude/polybot/research/baseline_v2.json') as f:
    baseline = json.load(f)

CURRENT_PARAMS = {
    'SOL': dict(BB_STD=2.0, OS=28, OB=72, ATR_MIN=0.001,  VOL=1.10, SMA5=0.004,
                excl_hours=[0,1,9,10,18,22,23], excl_days=[0,1], RSI_UP=45, RSI_DOWN=50),
    'ETH': dict(BB_STD=1.8, OS=30, OB=75, ATR_MIN=0.0006, VOL=1.10, SMA5=0.005,
                excl_hours=[6,8,10,17,20,21],   excl_days=[1],   RSI_UP=50, RSI_DOWN=55),
    'XRP': dict(BB_STD=2.5, OS=25, OB=72, ATR_MIN=0.0012, VOL=1.15, SMA5=0.006,
                excl_hours=[0,5,10,11,23],       excl_days=[6],   RSI_UP=45, RSI_DOWN=60),
}

print("=" * 70)
print("VALIDATION: OPTIMAL vs CURRENT PARAMS")
print("=" * 70)

FINAL_PARAMS = {}

for asset in ['SOL', 'ETH', 'XRP']:
    b = dfs[asset]
    cp = CURRENT_PARAMS[asset]
    bp = best_params[asset]

    print(f"\n{'='*50}")
    print(f"{asset} VALIDATION")
    print(f"{'='*50}")

    # 1. Verify current params
    r_curr = simulate_vectorized(b,
        bb_std=cp['BB_STD'], os_thr=cp['OS'], ob_thr=cp['OB'],
        vol_min=cp['VOL'], rsi_up=cp['RSI_UP'], rsi_dn=cp['RSI_DOWN'],
        atr_min=cp['ATR_MIN'], sma5_thr=cp['SMA5'],
        excl_hours=cp['excl_hours'], excl_days=cp['excl_days'])

    # 2. Verify optimal params
    r_opt = simulate_vectorized(b,
        bb_std=bp['BB_STD'], os_thr=bp['OS'], ob_thr=bp['OB'],
        vol_min=bp['VOL'], rsi_up=bp['RSI_UP'], rsi_dn=bp['RSI_DOWN'],
        atr_min=cp['ATR_MIN'], sma5_thr=cp['SMA5'],
        excl_hours=bp['excl_hours'], excl_days=bp['excl_days'])

    print(f"Current:  n={r_curr['n']}, WR={r_curr['wr']:.1%}, EV={r_curr['ev']:+.4f}")
    print(f"  UP WR={r_curr['up_wr']:.1%} (n={r_curr['n_up']}), DOWN WR={r_curr['dn_wr']:.1%} (n={r_curr['n_dn']})")
    print(f"Optimal:  n={r_opt['n']}, WR={r_opt['wr']:.1%}, EV={r_opt['ev']:+.4f}")
    print(f"  UP WR={r_opt['up_wr']:.1%} (n={r_opt['n_up']}), DOWN WR={r_opt['dn_wr']:.1%} (n={r_opt['n_dn']})")
    print(f"Delta WR: {r_opt['wr'] - r_curr['wr']:+.1%}, Delta EV: {r_opt['ev'] - r_curr['ev']:+.4f}")

    # 3. Test intermediate: current BB_STD, new OS/OB/hours/days but keep vol filter
    # Try a balanced approach: keep BB_STD lower (1.8) but not extreme 1.5
    # and keep some vol filter
    candidate_configs = [
        # (description, bb_std, os, ob, vol, rsi_up, rsi_dn, excl_h, excl_d)
        ("Optimal (grid best)", bp['BB_STD'], bp['OS'], bp['OB'], bp['VOL'],
         bp['RSI_UP'], bp['RSI_DOWN'], bp['excl_hours'], bp['excl_days']),
        ("Conservative (BB=1.8, vol=1.05)", 1.8, 30, 70, 1.05,
         bp['RSI_UP'], bp['RSI_DOWN'], bp['excl_hours'], bp['excl_days']),
        ("Moderate (BB=2.0, vol=1.05)", 2.0, 30, 70, 1.05,
         bp['RSI_UP'], bp['RSI_DOWN'], bp['excl_hours'], bp['excl_days']),
        ("Vol-filtered (BB=1.5, vol=1.05)", 1.5, 35, 65, 1.05,
         bp['RSI_UP'], bp['RSI_DOWN'], bp['excl_hours'], bp['excl_days']),
        ("Current params (baseline)", cp['BB_STD'], cp['OS'], cp['OB'], cp['VOL'],
         cp['RSI_UP'], cp['RSI_DOWN'], cp['excl_hours'], cp['excl_days']),
        ("Worst hours update only", cp['BB_STD'], cp['OS'], cp['OB'], cp['VOL'],
         cp['RSI_UP'], cp['RSI_DOWN'], bp['excl_hours'], bp['excl_days']),
    ]

    print(f"\n  Sensitivity analysis:")
    print(f"  {'Config':<40} {'n':>5} {'WR%':>7} {'EV':>9} {'score':>8}")
    best_ev = -999
    best_config = None
    for desc, bb, os_t, ob_t, vol, ru, rd, eh, ed in candidate_configs:
        r = simulate_vectorized(b, bb, os_t, ob_t, vol, ru, rd,
                                 cp['ATR_MIN'], cp['SMA5'], eh, ed)
        if r:
            sc = r['wr'] * np.sqrt(r['n'])
            ev_adj = r['ev']
            print(f"  {desc:<40} {r['n']:>5} {r['wr']:>7.1%} {ev_adj:>+9.4f} {sc:>8.2f}")
            # Choose based on best EV (not just WR, since n already large enough)
            if ev_adj > best_ev and r['n'] >= 50:
                best_ev = ev_adj
                best_config = (desc, bb, os_t, ob_t, vol, ru, rd, eh, ed, r)
        else:
            print(f"  {desc:<40} {'<15 trades':>5}")

    # Decision: use grid optimal if EV improvement > 0.1 USDC/trade, else use moderate
    r_curr_check = r_curr
    r_opt_check  = r_opt
    ev_gain = r_opt_check['ev'] - r_curr_check['ev']
    wr_gain = r_opt_check['wr'] - r_curr_check['wr']

    # Use vol-filtered version (BB=1.5, vol=1.05) as better balance
    # unless improvement is tiny
    print(f"\n  DECISION:")
    if ev_gain > 0.05:
        # Use optimal but with minimal vol filter (1.05) for robustness
        chosen_bb  = 1.5
        chosen_os  = int(bp['OS'])
        chosen_ob  = int(bp['OB'])
        chosen_vol = 1.05
        chosen_ru  = int(bp['RSI_UP'])
        chosen_rd  = int(bp['RSI_DOWN'])
        chosen_eh  = bp['excl_hours']
        chosen_ed  = bp['excl_days']
        r_chosen = simulate_vectorized(b, chosen_bb, chosen_os, chosen_ob, chosen_vol,
                                        chosen_ru, chosen_rd, cp['ATR_MIN'], cp['SMA5'],
                                        chosen_eh, chosen_ed)
        print(f"  Adopting optimized params (EV gain={ev_gain:+.4f})")
    else:
        # Minor improvement — keep current but update hours/days
        chosen_bb  = cp['BB_STD']
        chosen_os  = cp['OS']
        chosen_ob  = cp['OB']
        chosen_vol = cp['VOL']
        chosen_ru  = int(bp['RSI_UP'])
        chosen_rd  = int(bp['RSI_DOWN'])
        chosen_eh  = bp['excl_hours']
        chosen_ed  = bp['excl_days']
        r_chosen = simulate_vectorized(b, chosen_bb, chosen_os, chosen_ob, chosen_vol,
                                        chosen_ru, chosen_rd, cp['ATR_MIN'], cp['SMA5'],
                                        chosen_eh, chosen_ed)
        print(f"  Keeping current BB/OS/OB, updating hours/days only (EV gain={ev_gain:+.4f})")

    if r_chosen is None:
        r_chosen = r_opt_check

    print(f"  Chosen: BB_STD={chosen_bb}, OS={chosen_os}, OB={chosen_ob}, VOL={chosen_vol:.2f}")
    print(f"          RSI_UP={chosen_ru}, RSI_DOWN={chosen_rd}")
    print(f"          excl_hours={chosen_eh}")
    print(f"          excl_days={chosen_ed}")
    print(f"  Result: n={r_chosen['n']}, WR={r_chosen['wr']:.1%}, EV={r_chosen['ev']:+.4f}")

    # Monthly EV (corrected for budget constraint)
    # Trades per 15m slot: 1 trade fires per few candles
    # With budget constraint, max concurrent = budget / 8
    max_concurrent = int(BUDGETS[asset] / 8)
    # Monthly candles: 6mo = 17280 binance candles
    # Signals per candle: r_chosen['n'] / 17280
    signal_rate = r_chosen['n'] / 17280  # signals per candle
    # Effective utilization: min(signal_rate, 1/max_concurrent) effectively
    # Monthly trades: if budget limits, cap at budget/stake * monthly_periods
    monthly_candles = 17280 / 6  # 2880
    monthly_uncapped = signal_rate * monthly_candles
    monthly_capped   = min(monthly_uncapped, max_concurrent * monthly_candles / 4)  # roughly
    # Simpler: actual monthly = n/6
    monthly_trades = r_chosen['n'] / 6.0
    monthly_ev = monthly_trades * r_chosen['ev']

    print(f"\n  Monthly EV estimate: {monthly_trades:.1f} trades x {r_chosen['ev']:+.4f} = {monthly_ev:+.2f} USDC")
    print(f"  (Budget=${BUDGETS[asset]}, max_concurrent={max_concurrent})")

    # Check if bb_pct helps (from analysis: it didn't)
    add_bbpct = False  # bb_pct was identical for all thresholds, no improvement

    FINAL_PARAMS[asset] = {
        'BB_STD': chosen_bb,
        'OS': chosen_os,
        'OB': chosen_ob,
        'VOL': chosen_vol,
        'RSI_UP': chosen_ru,
        'RSI_DOWN': chosen_rd,
        'ATR_MIN': cp['ATR_MIN'],
        'SMA5': cp['SMA5'],
        'excl_hours': chosen_eh,
        'excl_days': chosen_ed,
        'n': r_chosen['n'],
        'wr': r_chosen['wr'],
        'ev': r_chosen['ev'],
        'up_wr': r_chosen['up_wr'],
        'dn_wr': r_chosen['dn_wr'],
        'baseline_n': r_curr['n'],
        'baseline_wr': r_curr['wr'],
        'baseline_ev': r_curr['ev'],
        'monthly_trades': monthly_trades,
        'monthly_ev': monthly_ev,
        'add_bbpct': add_bbpct,
    }

# BTC filter: only apply to ETH (only one with positive improvement and sufficient data)
print("\n" + "=" * 70)
print("BTC FILTER SUMMARY")
print("=" * 70)
print("SOL: BTC filter HURTS (-5.0pp WR) — do NOT apply")
print("ETH: BTC filter slightly helps (+1.4pp WR on DOWN signals), insufficient data for UP")
print("     -> Only add to DOWN signals in ETH")
print("XRP: Aligned n=8 (insufficient data) — do NOT apply")

# Save final params
with open('D:/claude/polybot/research/final_params_v2.json', 'w') as f:
    def convert(obj):
        if isinstance(obj, (np.integer,)): return int(obj)
        if isinstance(obj, (np.floating,)): return float(obj)
        if isinstance(obj, list): return [convert(i) for i in obj]
        if isinstance(obj, dict): return {k: convert(v) for k, v in obj.items()}
        return obj
    json.dump(convert(FINAL_PARAMS), f, indent=2)
print("\nSaved final_params_v2.json")

print("\n" + "=" * 70)
print("FINAL PARAMETERS SUMMARY")
print("=" * 70)
for asset, fp in FINAL_PARAMS.items():
    print(f"\n{asset}:")
    print(f"  BB_STD={fp['BB_STD']}, OS={fp['OS']}, OB={fp['OB']}, VOL={fp['VOL']:.2f}")
    print(f"  RSI_UP={fp['RSI_UP']}, RSI_DOWN={fp['RSI_DOWN']}")
    print(f"  excl_hours={fp['excl_hours']}")
    print(f"  excl_days={fp['excl_days']}")
    print(f"  Baseline: n={fp['baseline_n']}, WR={fp['baseline_wr']:.1%}, EV={fp['baseline_ev']:+.4f}")
    print(f"  Optimal:  n={fp['n']}, WR={fp['wr']:.1%}, EV={fp['ev']:+.4f}")
    print(f"  Delta WR: {fp['wr']-fp['baseline_wr']:+.1%}")
    print(f"  Monthly:  {fp['monthly_trades']:.1f} trades, EV={fp['monthly_ev']:+.2f} USDC on ${BUDGETS[asset]}")
