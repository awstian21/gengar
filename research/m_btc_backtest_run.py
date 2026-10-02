"""
m_btc_backtest_run.py — Self-contained BTC Gengar backtest that writes results
directly to files without stdout issues.
"""
import json
import math
import numpy as np
import pandas as pd
from pathlib import Path
import traceback

PARQUET = Path(r"D:\claude\polybot\research\btc_ohlcv_15m.parquet")
OUTPUT  = Path(r"D:\claude\polybot\research\m_btc_backtest_results.json")
LOGFILE = Path(r"D:\claude\polybot\research\bt_run_log.txt")

BB_WINDOW        = 20
BB_STD           = 2.25
STOCHRSI_OS      = 20
STOCHRSI_OB      = 80
VOL_SPIKE_MULT   = 1.05
PIVOT_WINDOW     = 5
VALUE_AREA_PCT   = 0.68
VAL_PROXIMITY    = 0.005
STAKE_NORMAL     = 2.0
STAKE_HIGH       = 3.0
MIN_ENTRY_PRICE  = 0.40
MAX_ENTRY_PRICE  = 0.65
FEE_RATE         = 0.020


def calculate_market_structure(df_window: pd.DataFrame, window: int = 5) -> str:
    df = df_window.copy().reset_index(drop=True)
    n = len(df)
    if n < window * 2 + 1:
        return 'RANGING'
    is_high_pivot = []
    is_low_pivot  = []
    for i in range(n):
        lo = max(0, i - window)
        hi = min(n - 1, i + window)
        is_high_pivot.append(bool(df['high'].iloc[i] == df['high'].iloc[lo:hi+1].max()))
        is_low_pivot.append(bool(df['low'].iloc[i]  == df['low'].iloc[lo:hi+1].min()))
    highs = df['high'][is_high_pivot].tail(2).values
    lows  = df['low'][is_low_pivot].tail(2).values
    if len(highs) < 2 or len(lows) < 2:
        return 'RANGING'
    higher_highs = highs[1] > highs[0]
    lower_highs  = highs[1] < highs[0]
    higher_lows  = lows[1] > lows[0]
    lower_lows   = lows[1] < lows[0]
    if higher_highs and higher_lows:
        return 'BULLISH'
    elif lower_highs and lower_lows:
        return 'BEARISH'
    else:
        return 'RANGING'


def calculate_volume_profile(df_window: pd.DataFrame, bins: int = 50,
                              value_area_pct: float = 0.68) -> dict:
    closes  = df_window['close'].values
    volumes = df_window['volume'].values
    hist, bin_edges = np.histogram(closes, bins=bins, weights=volumes)
    poc_idx   = int(np.argmax(hist))
    poc_price = (bin_edges[poc_idx] + bin_edges[poc_idx + 1]) / 2
    total_volume  = float(np.sum(hist))
    target_volume = total_volume * value_area_pct
    current_vol   = float(hist[poc_idx])
    lower_idx, upper_idx = poc_idx, poc_idx
    while current_vol < target_volume and (lower_idx > 0 or upper_idx < bins - 1):
        vol_below = float(hist[lower_idx - 1]) if lower_idx > 0 else 0.0
        vol_above = float(hist[upper_idx + 1]) if upper_idx < bins - 1 else 0.0
        if vol_above >= vol_below:
            upper_idx  += 1
            current_vol += vol_above
        else:
            lower_idx  -= 1
            current_vol += vol_below
    return {
        'POC': round(float(poc_price), 2),
        'VAH': round(float(bin_edges[upper_idx + 1]), 2),
        'VAL': round(float(bin_edges[lower_idx]), 2),
    }


def run_backtest(df: pd.DataFrame, use_structure: bool = False,
                 use_volume_profile: bool = False,
                 vol_spike: bool = True) -> dict:
    results = []
    struct_window  = 50
    profile_window = 200
    start_i = max(struct_window, profile_window)

    for i in range(start_i, len(df) - 1):
        row  = df.iloc[i]
        prev = df.iloc[i - 1]  # use closed candle for signal

        bb_lower = prev['bb_lower']
        bb_upper = prev['bb_upper']
        k        = prev['stochrsi_k']
        price    = prev['close']
        op       = prev['open']
        vol      = prev['volume']
        vol_ma   = prev['vol_ma20']

        if (bb_lower != bb_lower or bb_upper != bb_upper or k != k):  # NaN check
            continue

        if vol_spike:
            if (vol_ma != vol_ma or vol_ma <= 0 or vol < vol_ma * VOL_SPIKE_MULT):
                continue

        body_up   = price > op
        body_down = price < op

        direction = None
        if price <= bb_lower and k < STOCHRSI_OS and body_up:
            direction = 'UP'
        elif price >= bb_upper and k > STOCHRSI_OB and body_down:
            direction = 'DOWN'

        if direction is None:
            continue

        if use_structure:
            struct_df = df.iloc[i - struct_window: i].copy()
            structure = calculate_market_structure(struct_df, window=PIVOT_WINDOW)
            if direction == 'UP' and structure == 'BEARISH':
                continue
            if direction == 'DOWN' and structure == 'BULLISH':
                continue

        near_val = False
        if use_volume_profile:
            profile_df = df.iloc[i - profile_window: i].copy()
            vp = calculate_volume_profile(profile_df)
            val = vp['VAL']
            vah = vp['VAH']
            if direction == 'UP' and val > 0:
                near_val = abs(price - val) / val < VAL_PROXIMITY
            elif direction == 'DOWN' and vah > 0:
                near_val = abs(price - vah) / vah < VAL_PROXIMITY

        next_close = df.iloc[i + 1]['close']
        win = (next_close > price) if direction == 'UP' else (next_close < price)
        stake = STAKE_HIGH if near_val else STAKE_NORMAL

        results.append({
            'direction': direction,
            'price': float(price),
            'next_close': float(next_close),
            'win': bool(win),
            'stake': float(stake),
            'near_val': bool(near_val),
        })

    if not results:
        return {'n': 0, 'wr': 0.0, 'ev_per_trade': 0.0, 'total_pnl': 0.0,
                'wins': 0, 'losses': 0, 'wr_pct': 0.0, 'ev_theoretical': 0.0,
                'n_up': 0, 'n_down': 0, 'wins_up': 0, 'wins_down': 0,
                'n_near_val': 0, 'wins_near_val': 0}

    n    = len(results)
    wins = sum(1 for r in results if r['win'])
    wr   = wins / n

    total_pnl = 0.0
    for r in results:
        ep = 0.50
        if r['win']:
            pnl = r['stake'] * (1.0 - ep) - r['stake'] * FEE_RATE
        else:
            pnl = -r['stake']
        total_pnl += pnl

    ev_per_trade = total_pnl / n if n > 0 else 0.0
    fee = STAKE_NORMAL * FEE_RATE
    ev_theoretical = STAKE_NORMAL * (wr * (1.0 - 0.50) - (1.0 - wr) * 0.50) - fee

    n_up      = sum(1 for r in results if r['direction'] == 'UP')
    n_down    = sum(1 for r in results if r['direction'] == 'DOWN')
    wins_up   = sum(1 for r in results if r['direction'] == 'UP' and r['win'])
    wins_down = sum(1 for r in results if r['direction'] == 'DOWN' and r['win'])
    n_near    = sum(1 for r in results if r.get('near_val'))
    w_near    = sum(1 for r in results if r.get('near_val') and r['win'])

    return {
        'n': n,
        'wins': wins,
        'losses': n - wins,
        'wr': round(wr, 4),
        'wr_pct': round(wr * 100, 2),
        'ev_per_trade': round(ev_per_trade, 4),
        'ev_theoretical': round(ev_theoretical, 4),
        'total_pnl': round(total_pnl, 2),
        'n_up': n_up,
        'n_down': n_down,
        'wins_up': wins_up,
        'wins_down': wins_down,
        'n_near_val': n_near,
        'wins_near_val': w_near,
    }


def main():
    log_lines = []

    def log(msg):
        log_lines.append(msg)

    try:
        log(f"Loading parquet: {PARQUET}")
        df = pd.read_parquet(PARQUET)
        log(f"  {len(df)} rows loaded")

        configs = {
            'baseline': {
                'desc': 'BB(20,2.25)+StochRSI(<20/>80)+body confirm+vol(1.05x)',
                'use_structure': False, 'use_volume_profile': False, 'vol_spike': True,
            },
            'no_vol_filter': {
                'desc': 'BB+StochRSI+body (no volume filter)',
                'use_structure': False, 'use_volume_profile': False, 'vol_spike': False,
            },
            'with_structure': {
                'desc': 'Baseline + Dow Theory market structure filter',
                'use_structure': True, 'use_volume_profile': False, 'vol_spike': True,
            },
            'with_volume_profile': {
                'desc': 'Baseline + Volume Profile (VAL/VAH proximity)',
                'use_structure': False, 'use_volume_profile': True, 'vol_spike': True,
            },
            'full_gengar': {
                'desc': 'Full Gengar: Baseline + Structure + Volume Profile',
                'use_structure': True, 'use_volume_profile': True, 'vol_spike': True,
            },
        }

        all_results = {}
        for name, cfg in configs.items():
            log(f"Running: {name}")
            result = run_backtest(
                df,
                use_structure=cfg['use_structure'],
                use_volume_profile=cfg['use_volume_profile'],
                vol_spike=cfg['vol_spike'],
            )
            result['desc'] = cfg['desc']
            all_results[name] = result
            log(f"  n={result['n']}, WR={result['wr_pct']:.1f}%, "
                f"EV/trade=${result['ev_per_trade']:.4f}, "
                f"total_pnl=${result['total_pnl']:.2f}")
            if result['n'] > 0:
                log(f"  UP: {result['wins_up']}/{result['n_up']}  "
                    f"DOWN: {result['wins_down']}/{result['n_down']}")
                if result.get('n_near_val', 0) > 0:
                    nv_wr = result['wins_near_val'] / result['n_near_val'] * 100
                    log(f"  Near VAL/VAH: {result['wins_near_val']}/{result['n_near_val']} "
                        f"WR={nv_wr:.1f}%")

        days_in_data   = 183.0
        months_in_data = days_in_data / 30.0

        log("\n=== Filter Impact Table ===")
        log(f"{'Config':<25} {'n':>6} {'WR%':>7} {'EV/trade':>10} {'Total PnL':>11}")
        log("-" * 65)
        for name, r in all_results.items():
            log(f"{name:<25} {r['n']:>6} {r['wr_pct']:>7.1f}% "
                f"{r['ev_per_trade']:>10.4f} ${r['total_pnl']:>10.2f}")

        log("\n=== Monthly Projections ===")
        for name, r in all_results.items():
            if r['n'] > 0:
                mt = r['n'] / months_in_data
                me = r['total_pnl'] / months_in_data
                log(f"  {name}: ~{mt:.0f} trades/month, ~${me:.2f}/month EV")

        summary = {
            'dataset': {
                'rows': len(df),
                'start': str(df['ts'].min()),
                'end':   str(df['ts'].max()),
                'months': round(months_in_data, 1),
            },
            'parameters': {
                'BB_WINDOW': BB_WINDOW, 'BB_STD': BB_STD,
                'STOCHRSI_OS': STOCHRSI_OS, 'STOCHRSI_OB': STOCHRSI_OB,
                'VOL_SPIKE_MULT': VOL_SPIKE_MULT, 'PIVOT_WINDOW': PIVOT_WINDOW,
                'VALUE_AREA_PCT': VALUE_AREA_PCT, 'VAL_PROXIMITY': VAL_PROXIMITY,
                'STAKE_NORMAL': STAKE_NORMAL, 'STAKE_HIGH': STAKE_HIGH,
            },
            'results': all_results,
            'monthly_projections': {
                name: {
                    'trades_per_month': round(r['n'] / months_in_data, 1),
                    'ev_per_month': round(r['total_pnl'] / months_in_data, 2),
                }
                for name, r in all_results.items() if r['n'] > 0
            },
        }

        with open(OUTPUT, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2)
        log(f"Saved to {OUTPUT}")

    except Exception:
        log(f"ERROR: {traceback.format_exc()}")

    with open(LOGFILE, 'w', encoding='utf-8') as f:
        f.write('\n'.join(log_lines))


if __name__ == "__main__":
    main()
