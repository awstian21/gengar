"""
m_btc_backtest.py — Backtest Gengar signals on BTC/USDT 15m parquet.

Tests:
  1. Baseline: BB(20,2.25) + StochRSI(<20 UP / >80 DOWN) + candle body confirm
  2. + Market structure filter (Dow Theory)
  3. + Volume profile (VAL/VAH proximity)
  4. + Both filters combined (Full Gengar)

Also computes filter impact table.
Writes results to research/m_btc_backtest_results.json
"""
import sys
import json
import math
import numpy as np
import pandas as pd
from pathlib import Path

PARQUET = Path(__file__).parent / "btc_ohlcv_15m.parquet"
OUTPUT  = Path(__file__).parent / "m_btc_backtest_results.json"

# ── Strategy parameters ────────────────────────────────────────────────────────
BB_WINDOW        = 20
BB_STD           = 2.25
STOCHRSI_OS      = 20
STOCHRSI_OB      = 80
VOL_SPIKE_MULT   = 1.05
PIVOT_WINDOW     = 5
VALUE_AREA_PCT   = 0.68
VAL_PROXIMITY    = 0.005   # 0.5% threshold
STAKE_NORMAL     = 2.0
STAKE_HIGH       = 3.0
MIN_ENTRY_PRICE  = 0.40
MAX_ENTRY_PRICE  = 0.65
FEE_RATE         = 0.020
# Win probability estimate for BTC Up/Down 15m binary (from existing backtests)
# Baseline ~56% WR seen in SOL/ETH/XRP; BTC typically slightly lower due to efficiency
# We'll compute actual WR from backtest and use that

# Funding rate thresholds (matching the spec)
FUNDING_UP_MAX   = -0.0001
FUNDING_DOWN_MIN =  0.0001

# ── Market structure (Dow Theory) ─────────────────────────────────────────────
def calculate_market_structure(df_window: pd.DataFrame, window: int = 5) -> str:
    df = df_window.copy().reset_index(drop=True)
    n = len(df)
    if n < window * 2 + 1:
        return 'RANGING'

    # Find pivot highs/lows using rolling window
    is_high_pivot = []
    is_low_pivot  = []
    for i in range(n):
        lo = max(0, i - window)
        hi = min(n - 1, i + window)
        is_high_pivot.append(df['high'].iloc[i] == df['high'].iloc[lo:hi+1].max())
        is_low_pivot.append(df['low'].iloc[i]  == df['low'].iloc[lo:hi+1].min())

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


# ── Volume profile ─────────────────────────────────────────────────────────────
def calculate_volume_profile(df_window: pd.DataFrame, bins: int = 50,
                              value_area_pct: float = 0.68) -> dict:
    closes  = df_window['close'].values
    volumes = df_window['volume'].values

    hist, bin_edges = np.histogram(closes, bins=bins, weights=volumes)
    poc_idx   = np.argmax(hist)
    poc_price = (bin_edges[poc_idx] + bin_edges[poc_idx + 1]) / 2

    total_volume  = np.sum(hist)
    target_volume = total_volume * value_area_pct
    current_vol   = hist[poc_idx]
    lower_idx, upper_idx = poc_idx, poc_idx

    while current_vol < target_volume and (lower_idx > 0 or upper_idx < bins - 1):
        vol_below = hist[lower_idx - 1] if lower_idx > 0 else 0
        vol_above = hist[upper_idx + 1] if upper_idx < bins - 1 else 0
        if vol_above >= vol_below:
            upper_idx  += 1
            current_vol += vol_above
        else:
            lower_idx  -= 1
            current_vol += vol_below

    return {
        'POC': round(poc_price, 2),
        'VAH': round(bin_edges[upper_idx + 1], 2),
        'VAL': round(bin_edges[lower_idx], 2),
    }


# ── EV calculation ─────────────────────────────────────────────────────────────
def calc_ev(wr: float, stake: float, entry_price: float) -> float:
    """EV per trade for a binary at entry_price with given WR."""
    fee = stake * FEE_RATE
    return stake * (wr * (1.0 - entry_price) - (1.0 - wr) * entry_price) - fee


# ── Main backtest ──────────────────────────────────────────────────────────────
def run_backtest(df: pd.DataFrame, use_structure: bool = False,
                 use_volume_profile: bool = False,
                 vol_spike: bool = True) -> dict:
    """
    Simulate signals. Win = next_close > current_close for UP (and vice versa).
    Returns dict with stats.
    """
    results = []

    # Pre-compute structure and profile windows for speed
    struct_window  = 50
    profile_window = 200

    for i in range(max(struct_window, profile_window), len(df) - 1):
        row = df.iloc[i]
        prev = df.iloc[i - 1]  # closed candle for signal computation

        # ── Use prior closed candle for signal (avoid lookahead) ──────────────
        # BB + StochRSI already computed in parquet on the candle itself
        bb_lower = prev['bb_lower']
        bb_upper = prev['bb_upper']
        k        = prev['stochrsi_k']
        price    = prev['close']
        op       = prev['open']
        vol      = prev['volume']
        vol_ma   = prev['vol_ma20']

        if pd.isna(bb_lower) or pd.isna(bb_upper) or pd.isna(k):
            continue

        # Volume filter
        if vol_spike and (pd.isna(vol_ma) or vol_ma <= 0 or vol < vol_ma * VOL_SPIKE_MULT):
            continue

        # Candle body confirmation (momentum trigger)
        body_up   = price > op     # close > open = bullish body
        body_down = price < op     # close < open = bearish body

        # ── Signal detection ───────────────────────────────────────────────────
        direction = None
        if price <= bb_lower and k < STOCHRSI_OS and body_up:
            direction = 'UP'
        elif price >= bb_upper and k > STOCHRSI_OB and body_down:
            direction = 'DOWN'

        if direction is None:
            continue

        # ── Market structure filter ────────────────────────────────────────────
        if use_structure:
            struct_df = df.iloc[i - struct_window: i]
            structure = calculate_market_structure(struct_df, window=PIVOT_WINDOW)
            if direction == 'UP' and structure == 'BEARISH':
                continue
            if direction == 'DOWN' and structure == 'BULLISH':
                continue

        # ── Volume profile (VAL/VAH proximity) ────────────────────────────────
        near_val = False
        if use_volume_profile:
            profile_df = df.iloc[i - profile_window: i]
            vp = calculate_volume_profile(profile_df)
            val = vp['VAL']
            vah = vp['VAH']
            if direction == 'UP':
                near_val = abs(price - val) / val < VAL_PROXIMITY
            else:
                near_val = abs(price - vah) / vah < VAL_PROXIMITY

        # ── Win determination ──────────────────────────────────────────────────
        next_close = df.iloc[i + 1]['close']
        if direction == 'UP':
            win = next_close > price
        else:
            win = next_close < price

        # Stake
        stake = STAKE_HIGH if near_val else STAKE_NORMAL

        results.append({
            'ts': str(row['ts']),
            'direction': direction,
            'price': price,
            'next_close': next_close,
            'win': win,
            'stake': stake,
            'near_val': near_val,
        })

    if not results:
        return {'n': 0, 'wr': 0.0, 'ev_per_trade': 0.0, 'total_pnl': 0.0}

    n    = len(results)
    wins = sum(1 for r in results if r['win'])
    wr   = wins / n

    # Compute P&L assuming ~50¢ entry price (BTC binary at fair value)
    # Use actual price range 0.40-0.65 from parameters
    total_pnl = 0.0
    valid_trades = []
    for r in results:
        # Entry price approximation: binary market fair value = ~0.50 at signal
        # We assume entry at 0.50 (fair mid) — conservative estimate
        # Real entry will depend on market price at trade time
        ep = 0.50
        if MIN_ENTRY_PRICE <= ep <= MAX_ENTRY_PRICE:
            if r['win']:
                pnl = r['stake'] * (1.0 - ep) - r['stake'] * FEE_RATE
            else:
                pnl = -r['stake']
            total_pnl += pnl
            valid_trades.append(pnl)

    ev_per_trade = total_pnl / n if n > 0 else 0.0
    # Recalc with actual WR
    ev_theoretical = calc_ev(wr, STAKE_NORMAL, 0.50)

    return {
        'n': n,
        'wins': wins,
        'losses': n - wins,
        'wr': round(wr, 4),
        'wr_pct': round(wr * 100, 2),
        'ev_per_trade': round(ev_per_trade, 4),
        'ev_theoretical': round(ev_theoretical, 4),
        'total_pnl': round(total_pnl, 2),
        'n_up': sum(1 for r in results if r['direction'] == 'UP'),
        'n_down': sum(1 for r in results if r['direction'] == 'DOWN'),
        'wins_up': sum(1 for r in results if r['direction'] == 'UP' and r['win']),
        'wins_down': sum(1 for r in results if r['direction'] == 'DOWN' and r['win']),
        'n_near_val': sum(1 for r in results if r.get('near_val')),
        'wins_near_val': sum(1 for r in results if r.get('near_val') and r['win']),
    }


def main():
    print(f"Loading parquet: {PARQUET}")
    df = pd.read_parquet(PARQUET)
    print(f"  {len(df):,} rows | {df['ts'].min()} to {df['ts'].max()}")

    configs = {
        'baseline': {
            'desc': 'BB(20,2.25)+StochRSI(<20/>80)+body confirm+vol(1.05x)',
            'use_structure': False,
            'use_volume_profile': False,
            'vol_spike': True,
        },
        'no_vol_filter': {
            'desc': 'BB+StochRSI+body (no volume filter)',
            'use_structure': False,
            'use_volume_profile': False,
            'vol_spike': False,
        },
        'with_structure': {
            'desc': 'Baseline + Dow Theory market structure filter',
            'use_structure': True,
            'use_volume_profile': False,
            'vol_spike': True,
        },
        'with_volume_profile': {
            'desc': 'Baseline + Volume Profile (VAL/VAH proximity)',
            'use_structure': False,
            'use_volume_profile': True,
            'vol_spike': True,
        },
        'full_gengar': {
            'desc': 'Full Gengar: Baseline + Structure + Volume Profile',
            'use_structure': True,
            'use_volume_profile': True,
            'vol_spike': True,
        },
    }

    all_results = {}
    for name, cfg in configs.items():
        print(f"\nRunning: {name} ({cfg['desc']})")
        result = run_backtest(
            df,
            use_structure=cfg['use_structure'],
            use_volume_profile=cfg['use_volume_profile'],
            vol_spike=cfg['vol_spike'],
        )
        result['desc'] = cfg['desc']
        all_results[name] = result
        print(f"  n={result['n']}, WR={result['wr_pct']:.1f}%, "
              f"EV/trade=${result['ev_per_trade']:.4f}, "
              f"total_pnl=${result['total_pnl']:.2f}")
        if result['n'] > 0:
            print(f"  UP: {result['wins_up']}/{result['n_up']}  "
                  f"DOWN: {result['wins_down']}/{result['n_down']}")

    # ── Filter impact analysis ─────────────────────────────────────────────────
    print("\n\n=== Filter Impact Table ===")
    print(f"{'Config':<25} {'n':>6} {'WR%':>7} {'EV/trade':>10} {'Total PnL':>11}")
    print("-" * 65)
    for name, r in all_results.items():
        print(f"{name:<25} {r['n']:>6} {r['wr_pct']:>7.1f}% "
              f"{r['ev_per_trade']:>10.4f} ${r['total_pnl']:>10.2f}")

    # ── Monthly projection ─────────────────────────────────────────────────────
    # 17,568 rows = ~183 days = ~95.9 days per month (6 months of 15m)
    days_in_data = 183.0
    months_in_data = days_in_data / 30.0

    print("\n=== Monthly Projections ===")
    for name, r in all_results.items():
        if r['n'] > 0:
            monthly_trades = r['n'] / months_in_data
            monthly_ev     = r['total_pnl'] / months_in_data
            print(f"  {name}: ~{monthly_trades:.0f} trades/month, ~${monthly_ev:.2f}/month EV")

    # Save results
    summary = {
        'dataset': {
            'rows': len(df),
            'start': str(df['ts'].min()),
            'end':   str(df['ts'].max()),
            'months': round(months_in_data, 1),
        },
        'parameters': {
            'BB_WINDOW': BB_WINDOW,
            'BB_STD': BB_STD,
            'STOCHRSI_OS': STOCHRSI_OS,
            'STOCHRSI_OB': STOCHRSI_OB,
            'VOL_SPIKE_MULT': VOL_SPIKE_MULT,
            'PIVOT_WINDOW': PIVOT_WINDOW,
            'VALUE_AREA_PCT': VALUE_AREA_PCT,
            'VAL_PROXIMITY': VAL_PROXIMITY,
            'STAKE_NORMAL': STAKE_NORMAL,
            'STAKE_HIGH': STAKE_HIGH,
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

    with open(OUTPUT, 'w', encoding='utf-8', errors='replace') as f:
        json.dump(summary, f, indent=2)
    print(f"\nSaved results to {OUTPUT}")


if __name__ == "__main__":
    main()
