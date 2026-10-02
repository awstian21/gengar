"""
bt_microstructure.py — Backtest microstructure filters on top of v1.8/v1.5/v1.7 strategies.

Tests:
  A) Aggressor ratio filter (taker buy/sell flow)
  B) Open Interest change filter (futures positioning)
  C) Funding rate filter (market sentiment)
  D) N_trades activity filter (candle quality)
  E) Combined microstructure score (2 or 3 of 4 signals aligning)

Reports WR improvement vs baseline for each filter combination.
"""

import sys
import json
import pandas as pd
import numpy as np
import warnings
warnings.filterwarnings('ignore')

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# ── Config ────────────────────────────────────────────────────────────────────
STAKE       = 8.0
FEE         = 0.02
ENTRY_PRICE = 0.50
MIN_TRADES  = 20

BASELINES = {
    'SOL': {'wr': 0.537, 'label': 'v1.7'},
    'ETH': {'wr': 0.554, 'label': 'v1.4'},
    'XRP': {'wr': 0.585, 'label': 'v1.6'},
}

# v1.8/v1.5/v1.7 strategy parameters (latest versions)
PARAMS = {
    'SOL': dict(
        BB_STD=1.50, OS=35, OB=65, ATR_MIN=0.001, VOL=1.05, SMA5=0.004,
        excl_hours=[23, 8, 0, 15, 16, 14], excl_days=[0, 1],
        RSI_UP=50, RSI_DOWN=50,
        ASYM_DOWN=None,
    ),
    'ETH': dict(
        BB_STD=1.50, OS=35, OB=65, ATR_MIN=0.0006, VOL=1.05, SMA5=0.005,
        excl_hours=[22, 1, 19, 3, 13, 16], excl_days=[0, 1],
        RSI_UP=50, RSI_DOWN=55,
        ASYM_DOWN=None,
    ),
    'XRP': dict(
        BB_STD=2.50, OS=25, OB=72, ATR_MIN=0.0012, VOL=1.15, SMA5=0.006,
        excl_hours=[16, 13, 1, 14, 8, 15], excl_days=[6, 2],
        RSI_UP=40, RSI_DOWN=50,
        ASYM_DOWN=85,
    ),
}

PARQUETS = {
    'SOL': 'research/sol_ohlcv_15m.parquet',
    'ETH': 'research/eth_ohlcv_15m.parquet',
    'XRP': 'research/xrp_ohlcv_15m.parquet',
}

MICRO_PARQUETS = {
    'SOL': 'research/sol_micro_15m.parquet',
    'ETH': 'research/eth_micro_15m.parquet',
    'XRP': 'research/xrp_micro_15m.parquet',
}


def compute_pnl(win: bool) -> float:
    return STAKE * (1 / ENTRY_PRICE - 1) * (1 - FEE) if win else -STAKE


def simulate_signals(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Generate base signals using v1.8/v1.5/v1.7 parameters."""
    b = df[df['source'] == 'binance'].copy()
    b = b.sort_values('ts').reset_index(drop=True)

    # Recompute Bollinger Bands with given BB_STD
    close = b['close'].values
    n = len(close)
    bb_upper = np.full(n, np.nan)
    bb_lower = np.full(n, np.nan)
    period = 20
    for i in range(period - 1, n):
        window = close[i - period + 1:i + 1]
        m = window.mean()
        s = window.std(ddof=1)
        bb_upper[i] = m + p['BB_STD'] * s
        bb_lower[i] = m - p['BB_STD'] * s

    b['bb_upper_calc'] = bb_upper
    b['bb_lower_calc'] = bb_lower

    atr_ok  = b['atr_pct'] >= p['ATR_MIN']
    vol_ok  = b['vol_ratio'] >= p['VOL']
    sma5_ok = b['sma5_dev'].abs() >= p['SMA5']
    hour_ok = ~b['hour_utc'].isin(p['excl_hours'])
    day_ok  = ~b['day_of_week'].isin(p['excl_days'])
    base_ok = atr_ok & vol_ok & sma5_ok & hour_ok & day_ok

    up_sig = (
        base_ok &
        (b['close'] <= b['bb_lower_calc']) &
        (b['stochrsi_k'] < p['OS']) &
        (b['rsi14'] < p['RSI_UP'])
    )

    # DOWN signal — with optional asymmetric StochRSI threshold for XRP
    if p.get('ASYM_DOWN') is not None:
        down_sig = (
            base_ok &
            (b['close'] >= b['bb_upper_calc']) &
            (b['stochrsi_k'] > p['ASYM_DOWN']) &
            (b['rsi14'] > p['RSI_DOWN'])
        )
    else:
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
        win = (c1 > c0) if direction == 'UP' else (c1 < c0)
        rows.append({
            'ts':          b.loc[idx, 'ts'],
            'ts_ms':       b.loc[idx, 'ts_ms'] if 'ts_ms' in b.columns else 0,
            'hour_utc':    b.loc[idx, 'hour_utc'],
            'day_of_week': b.loc[idx, 'day_of_week'],
            'direction':   direction,
            'close':       c0,
            'close_next':  c1,
            'stochrsi_k':  b.loc[idx, 'stochrsi_k'],
            'rsi14':       b.loc[idx, 'rsi14'],
            'vol_ratio':   b.loc[idx, 'vol_ratio'],
            'n_trades_raw': b.loc[idx, 'vol_ma20'],  # placeholder; will override from micro
            'win':         win,
            'pnl':         compute_pnl(win),
            'idx':         idx,
        })
    return pd.DataFrame(rows)


def merge_micro(signals: pd.DataFrame, micro: pd.DataFrame) -> pd.DataFrame:
    """Merge microstructure data into signals by timestamp."""
    if signals.empty:
        return signals

    # Floor timestamps to 15m for alignment
    sig = signals.copy()
    sig['ts_floor'] = pd.to_datetime(sig['ts']).dt.floor('15min')

    micro_c = micro.copy()
    micro_c['ts_floor'] = pd.to_datetime(micro_c['ts']).dt.floor('15min')
    micro_c = micro_c.drop_duplicates('ts_floor')

    merged = pd.merge(
        sig,
        micro_c[['ts_floor', 'aggr_ratio', 'n_trades', 'oi_change', 'funding_rate']],
        on='ts_floor',
        how='left'
    )
    return merged.drop(columns=['ts_floor'])


def compute_n_trades_rolling_p40(signals: pd.DataFrame, micro: pd.DataFrame) -> pd.Series:
    """Compute rolling 20-candle p40 of n_trades for each signal candle."""
    # Get full micro series sorted by time
    micro_sorted = micro.sort_values('ts').copy()
    micro_sorted['ts_floor'] = pd.to_datetime(micro_sorted['ts']).dt.floor('15min')

    # For each signal, find its position in micro and compute rolling p40
    sig_floors = pd.to_datetime(signals['ts']).dt.floor('15min')
    micro_arr = micro_sorted[['ts_floor', 'n_trades']].drop_duplicates('ts_floor').reset_index(drop=True)

    p40_values = []
    for ts_f in sig_floors:
        pos = micro_arr.index[micro_arr['ts_floor'] <= ts_f]
        if len(pos) == 0:
            p40_values.append(np.nan)
            continue
        last_pos = pos[-1]
        start_pos = max(0, last_pos - 19)  # 20 candles rolling
        window_trades = micro_arr.loc[start_pos:last_pos, 'n_trades']
        p40_values.append(np.nanpercentile(window_trades, 40) if len(window_trades) > 0 else np.nan)

    return pd.Series(p40_values, index=signals.index)


def evaluate_filter(signals: pd.DataFrame, mask: pd.Series, label: str, baseline_wr: float):
    """Evaluate a filter mask and return stats dict."""
    filtered = signals[mask]
    n = len(filtered)
    if n < MIN_TRADES:
        return {
            'label': label,
            'n': n,
            'wr': np.nan,
            'ev': np.nan,
            'wr_improvement': np.nan,
            'valid': False,
        }
    wr = filtered['win'].mean()
    ev = filtered['pnl'].mean()
    improvement = wr - baseline_wr
    return {
        'label': label,
        'n': n,
        'wr': wr,
        'ev': ev,
        'wr_improvement': improvement,
        'valid': True,
        'meets_threshold': improvement >= 0.015,
    }


def run_asset(asset: str) -> dict:
    print(f"\n{'='*65}")
    print(f"ASSET: {asset}")
    print(f"{'='*65}")

    # Load data
    df_base = pd.read_parquet(PARQUETS[asset])
    df_micro = pd.read_parquet(MICRO_PARQUETS[asset])
    baseline_wr = BASELINES[asset]['wr']
    p = PARAMS[asset]

    print(f"  Base parquet: {len(df_base[df_base['source']=='binance'])} binance rows")
    print(f"  Micro parquet: {len(df_micro)} rows")

    # Generate base signals
    signals_raw = simulate_signals(df_base, p)
    print(f"\n  Base signals generated: {len(signals_raw)}")
    if signals_raw.empty:
        print("  ERROR: No signals generated!")
        return {}

    # Merge microstructure
    signals = merge_micro(signals_raw, df_micro)

    # Check coverage
    aggr_cov = signals['aggr_ratio'].notna().sum()
    oi_cov   = signals['oi_change'].notna().sum()
    fr_cov   = signals['funding_rate'].notna().sum()
    nt_cov   = signals['n_trades'].notna().sum()

    print(f"\n  Microstructure coverage in signals:")
    print(f"    aggr_ratio: {aggr_cov}/{len(signals)} ({aggr_cov/len(signals):.1%})")
    print(f"    oi_change:  {oi_cov}/{len(signals)} ({oi_cov/len(signals):.1%}) [Binance 30-day limit]")
    print(f"    funding:    {fr_cov}/{len(signals)} ({fr_cov/len(signals):.1%})")
    print(f"    n_trades:   {nt_cov}/{len(signals)} ({nt_cov/len(signals):.1%})")

    # Actual baseline from current params
    actual_n  = len(signals)
    actual_wr = signals['win'].mean()
    actual_ev = signals['pnl'].mean()
    print(f"\n  Actual backtest baseline (v1.8/v1.5/v1.7 params):")
    print(f"    n={actual_n}, WR={actual_wr:.1%}, EV={actual_ev:+.4f}")
    print(f"    Reference baseline (task spec): WR={baseline_wr:.1%}")

    # Use actual WR as the reference for improvements
    ref_wr = actual_wr

    results = {
        'asset':        asset,
        'baseline_wr':  baseline_wr,
        'actual_wr':    actual_wr,
        'actual_n':     actual_n,
        'actual_ev':    actual_ev,
        'coverage':     {'aggr': aggr_cov, 'oi': oi_cov, 'funding': fr_cov, 'n_trades': nt_cov},
        'filters':      [],
    }

    # ── A) Aggressor Ratio Filter ─────────────────────────────────────────────
    print(f"\n  A) AGGRESSOR RATIO FILTER:")
    thresholds = [0.48, 0.50, 0.52, 0.54, 0.55]
    best_aggr = None
    has_aggr = signals['aggr_ratio'].notna()

    for thr in thresholds:
        # UP signals: aggr_ratio > thr (buyers in control)
        # DOWN signals: aggr_ratio < thr (sellers in control)
        up_mask   = (signals['direction'] == 'UP') & has_aggr & (signals['aggr_ratio'] > thr)
        down_mask = (signals['direction'] == 'DOWN') & has_aggr & (signals['aggr_ratio'] < thr)
        mask = up_mask | down_mask

        res = evaluate_filter(signals, mask, f'aggr_thr={thr}', ref_wr)
        results['filters'].append({'type': 'A_aggr', **res})
        marker = ' ***' if res.get('meets_threshold') else ''
        print(f"    aggr UP>{thr} / DOWN<{thr}: n={res['n']}, WR={res['wr']:.1%} ({res['wr_improvement']:+.1%}){marker}")

        if res['valid'] and res.get('meets_threshold'):
            if best_aggr is None or res['wr'] > best_aggr['wr']:
                best_aggr = {'threshold': thr, **res}

    # Also test UP-only and DOWN-only separately
    for thr in [0.50, 0.52]:
        up_mask = (signals['direction'] == 'UP') & has_aggr & (signals['aggr_ratio'] > thr)
        up_all  = (signals['direction'] == 'DOWN') | ((signals['direction'] == 'UP') & has_aggr & (signals['aggr_ratio'] > thr))
        res_up = evaluate_filter(signals[signals['direction']=='UP'], (signals[signals['direction']=='UP']['aggr_ratio'] > thr) & has_aggr[signals.index[signals['direction']=='UP']], f'aggr_UP>{thr}_only', ref_wr)

        # Use combined signals subset for cleaner evaluation
        up_only_sigs = signals[(signals['direction']=='UP') & has_aggr]
        if len(up_only_sigs) > 0:
            mask_up = up_only_sigs['aggr_ratio'] > thr
            r = evaluate_filter(up_only_sigs, mask_up, f'aggr_UP>{thr}', up_only_sigs['win'].mean())
            print(f"    [UP-only] aggr>{thr}: n={r['n']}, WR={r['wr']:.1%} (vs UP baseline {up_only_sigs['win'].mean():.1%})")

        down_only_sigs = signals[(signals['direction']=='DOWN') & has_aggr]
        if len(down_only_sigs) > 0:
            mask_dn = down_only_sigs['aggr_ratio'] < thr
            r = evaluate_filter(down_only_sigs, mask_dn, f'aggr_DOWN<{thr}', down_only_sigs['win'].mean())
            print(f"    [DOWN-only] aggr<{thr}: n={r['n']}, WR={r['wr']:.1%} (vs DOWN baseline {down_only_sigs['win'].mean():.1%})")

    results['best_aggr'] = best_aggr

    # ── B) OI Change Filter ──────────────────────────────────────────────────
    print(f"\n  B) OPEN INTEREST CHANGE FILTER:")
    has_oi = signals['oi_change'].notna()
    oi_count = has_oi.sum()

    if oi_count < MIN_TRADES:
        print(f"    SKIP — only {oi_count} signals have OI data (Binance 30-day limit)")
        results['oi_note'] = f"OI data limited: only {oi_count} signals matched (Binance Futures history limited to 30 days)"
    else:
        oi_thresholds = [-0.01, -0.005, 0, 0.005, 0.01]
        best_oi = None
        for thr in oi_thresholds:
            up_mask   = (signals['direction'] == 'UP') & has_oi & (signals['oi_change'] > thr)
            down_mask = (signals['direction'] == 'DOWN') & has_oi & (signals['oi_change'] < abs(thr))
            mask = up_mask | down_mask
            res = evaluate_filter(signals, mask, f'oi_thr={thr}', ref_wr)
            results['filters'].append({'type': 'B_oi', **res})
            marker = ' ***' if res.get('meets_threshold') else ''
            print(f"    OI UP>{thr} / DOWN<{abs(thr)}: n={res['n']}, WR={res['wr']:.1%} ({res['wr_improvement']:+.1%}){marker}")

    # ── C) Funding Rate Filter ────────────────────────────────────────────────
    print(f"\n  C) FUNDING RATE FILTER:")
    has_fr = signals['funding_rate'].notna()
    fr_thresholds = [-0.0002, -0.0001, 0, 0.0001, 0.0002]
    best_fr = None

    for thr in fr_thresholds:
        # UP signals: funding < thr (shorts paying or neutral → market not overbought)
        # DOWN signals: funding > -thr (longs paying or neutral)
        up_mask   = (signals['direction'] == 'UP') & has_fr & (signals['funding_rate'] < thr)
        down_mask = (signals['direction'] == 'DOWN') & has_fr & (signals['funding_rate'] > -thr)
        mask = up_mask | down_mask

        res = evaluate_filter(signals, mask, f'fr_thr={thr}', ref_wr)
        results['filters'].append({'type': 'C_funding', **res})
        marker = ' ***' if res.get('meets_threshold') else ''
        print(f"    FR UP<{thr} / DOWN>{-thr}: n={res['n']}, WR={res['wr']:.1%} ({res['wr_improvement']:+.1%}){marker}")

        if res['valid'] and res.get('meets_threshold'):
            if best_fr is None or res['wr'] > best_fr['wr']:
                best_fr = {'threshold': thr, **res}

    results['best_fr'] = best_fr

    # ── D) N_trades Activity Filter ──────────────────────────────────────────
    print(f"\n  D) N_TRADES ACTIVITY FILTER:")
    has_nt = signals['n_trades'].notna()

    if has_nt.sum() < MIN_TRADES:
        print(f"    SKIP — not enough n_trades data")
        results['activity_note'] = "n_trades data unavailable"
    else:
        # Compute rolling 20-candle p40 for the signals subset
        n_trades_p40_rolling = compute_n_trades_rolling_p40(signals, df_micro)
        signals['n_trades_p40_rolling'] = n_trades_p40_rolling

        activity_mask = has_nt & (signals['n_trades'] >= signals['n_trades_p40_rolling'])
        res = evaluate_filter(signals, activity_mask, 'activity_p40', ref_wr)
        results['filters'].append({'type': 'D_activity', **res})
        marker = ' ***' if res.get('meets_threshold') else ''
        print(f"    n_trades >= rolling_p40: n={res['n']}, WR={res['wr']:.1%} ({res['wr_improvement']:+.1%}){marker}")
        results['best_activity'] = res if res.get('meets_threshold') else None

        # Also test with global percentiles
        for pct in [0.40, 0.50, 0.60]:
            global_p = signals['n_trades'].quantile(pct)
            mask = has_nt & (signals['n_trades'] >= global_p)
            res2 = evaluate_filter(signals, mask, f'activity_global_p{int(pct*100)}', ref_wr)
            results['filters'].append({'type': 'D_activity_global', **res2})
            marker = ' ***' if res2.get('meets_threshold') else ''
            print(f"    n_trades >= global_p{int(pct*100)} ({global_p:.0f}): n={res2['n']}, WR={res2['wr']:.1%} ({res2['wr_improvement']:+.1%}){marker}")

    # ── E) Combined Microstructure Score ─────────────────────────────────────
    print(f"\n  E) COMBINED MICROSTRUCTURE SCORE:")
    has_all = has_aggr & has_fr

    if has_all.sum() < MIN_TRADES:
        print(f"    SKIP — insufficient overlap of micro signals")
    else:
        # Compute per-signal component scores
        # Use best single-filter thresholds found, or defaults
        aggr_thr = 0.50
        fr_thr   = 0.0001

        def score_signal(row):
            score = 0
            direction = row['direction']
            # Component 1: aggr_ratio
            if not pd.isna(row.get('aggr_ratio')):
                if direction == 'UP' and row['aggr_ratio'] > aggr_thr:
                    score += 1
                elif direction == 'DOWN' and row['aggr_ratio'] < aggr_thr:
                    score += 1
            # Component 2: OI (skip if no data)
            if not pd.isna(row.get('oi_change')):
                if direction == 'UP' and row['oi_change'] > -0.005:
                    score += 1
                elif direction == 'DOWN' and row['oi_change'] < 0.005:
                    score += 1
            # Component 3: funding_rate
            if not pd.isna(row.get('funding_rate')):
                if direction == 'UP' and row['funding_rate'] < fr_thr:
                    score += 1
                elif direction == 'DOWN' and row['funding_rate'] > -fr_thr:
                    score += 1
            # Component 4: activity
            if 'n_trades_p40_rolling' in row and not pd.isna(row.get('n_trades')) and not pd.isna(row.get('n_trades_p40_rolling')):
                if row['n_trades'] >= row['n_trades_p40_rolling']:
                    score += 1
            return score

        signals['micro_score'] = signals.apply(score_signal, axis=1)
        print(f"    Score distribution: {dict(signals['micro_score'].value_counts().sort_index())}")

        # What's the max achievable score?
        max_components = 0
        if has_aggr.any():  max_components += 1
        if has_oi.any():    max_components += 1
        if has_fr.any():    max_components += 1
        if has_nt.any():    max_components += 1
        print(f"    Max components available: {max_components}")

        for min_score in [1, 2, 3]:
            mask = signals['micro_score'] >= min_score
            res = evaluate_filter(signals, mask, f'score>={min_score}', ref_wr)
            results['filters'].append({'type': 'E_combined', 'min_score': min_score, **res})
            marker = ' ***' if res.get('meets_threshold') else ''
            print(f"    Score >= {min_score}: n={res['n']}, WR={res['wr']:.1%} ({res['wr_improvement']:+.1%}){marker}")

    # ── Summary of best filters ──────────────────────────────────────────────
    print(f"\n  BEST FILTERS (>= 1.5pp improvement):")
    winning_filters = [f for f in results['filters'] if f.get('meets_threshold') and f['valid']]
    if winning_filters:
        winning_filters.sort(key=lambda x: x['wr_improvement'], reverse=True)
        for f in winning_filters[:5]:
            print(f"    {f['label']}: WR={f['wr']:.1%} (n={f['n']}, +{f['wr_improvement']:.1%})")
    else:
        print("    None found >= 1.5pp improvement with n >= 20")

    results['winning_filters'] = winning_filters
    return results


def run_journal_validation(all_results: dict):
    """Cross-validate with actual journal trades (Task 4 done inline here)."""
    print(f"\n{'='*65}")
    print("JOURNAL VALIDATION")
    print(f"{'='*65}")

    journal_files = {
        'SOL': 'logs/auto_sol_journal.jsonl',
        'XRP': 'logs/auto_xrp_journal.jsonl',
    }

    journal_results = {}

    for asset, journal_path in journal_files.items():
        print(f"\n  {asset} journal: {journal_path}")
        try:
            with open(journal_path, 'r', encoding='utf-8') as f:
                lines = [json.loads(l) for l in f if l.strip()]
        except Exception as e:
            print(f"    ERROR loading journal: {e}")
            continue

        closed = [t for t in lines if t.get('outcome') in ('WIN', 'LOSS')]
        print(f"    Closed trades: {len(closed)} (WIN={sum(1 for t in closed if t['outcome']=='WIN')}, LOSS={sum(1 for t in closed if t['outcome']=='LOSS')})")

        if not closed:
            continue

        # Load micro parquet for matching
        try:
            micro = pd.read_parquet(f'research/{asset.lower()}_micro_15m.parquet')
            micro['ts_ms'] = micro['ts_ms'].astype(int)
        except Exception as e:
            print(f"    ERROR loading micro parquet: {e}")
            continue

        matched = []
        for trade in closed:
            trade_ts = trade.get('ts', 0)
            # Find matching candle within ±300s (±300000ms)
            trade_ts_ms = trade_ts * 1000
            candidates = micro[abs(micro['ts_ms'] - trade_ts_ms) <= 300_000]
            if candidates.empty:
                continue

            best = candidates.iloc[(candidates['ts_ms'] - trade_ts_ms).abs().argsort().iloc[0]]
            matched.append({
                'outcome': trade['outcome'],
                'direction': trade.get('direction', 'UP'),
                'aggr_ratio': best['aggr_ratio'],
                'funding_rate': best['funding_rate'],
                'n_trades': best['n_trades'],
                'oi_change': best.get('oi_change', np.nan),
            })

        if not matched:
            print(f"    No matching candles found in micro parquet")
            continue

        df_matched = pd.DataFrame(matched)
        wins = df_matched[df_matched['outcome'] == 'WIN']
        losses = df_matched[df_matched['outcome'] == 'LOSS']

        print(f"    Matched {len(matched)}/{len(closed)} trades to micro candles")

        if len(wins) > 0 and len(losses) > 0:
            print(f"\n    Aggressor ratio analysis:")
            print(f"      WIN  avg aggr_ratio: {wins['aggr_ratio'].mean():.4f} (n={len(wins)})")
            print(f"      LOSS avg aggr_ratio: {losses['aggr_ratio'].mean():.4f} (n={len(losses)})")

            # How many losses would aggr filter remove?
            aggr_thr = 0.50
            for direction in ['UP', 'DOWN']:
                dir_losses = losses[losses['direction'] == direction]
                if len(dir_losses) > 0:
                    if direction == 'UP':
                        filtered_losses = dir_losses[dir_losses['aggr_ratio'] <= aggr_thr]
                    else:
                        filtered_losses = dir_losses[dir_losses['aggr_ratio'] >= aggr_thr]
                    pct = len(filtered_losses) / len(dir_losses)
                    print(f"      {direction} losses: {len(dir_losses)} total, {len(filtered_losses)} ({pct:.0%}) would be filtered by aggr>0.50")

            print(f"\n    Funding rate analysis:")
            if wins['funding_rate'].notna().any():
                print(f"      WIN  avg funding_rate: {wins['funding_rate'].mean():.6f}")
            if losses['funding_rate'].notna().any():
                print(f"      LOSS avg funding_rate: {losses['funding_rate'].mean():.6f}")

        journal_results[asset] = {
            'total_closed': len(closed),
            'matched': len(matched),
            'wins_avg_aggr': float(wins['aggr_ratio'].mean()) if len(wins) > 0 else None,
            'losses_avg_aggr': float(losses['aggr_ratio'].mean()) if len(losses) > 0 else None,
            'wins_avg_fr': float(wins['funding_rate'].mean()) if len(wins) > 0 else None,
            'losses_avg_fr': float(losses['funding_rate'].mean()) if len(losses) > 0 else None,
        }

    return journal_results


def main():
    print("=" * 65)
    print("MICROSTRUCTURE BACKTEST — bt_microstructure.py")
    print("=" * 65)
    print("Baseline WRs: SOL=53.7% (v1.7), ETH=55.4% (v1.4), XRP=58.5% (v1.6)")
    print("Testing v1.8/v1.5/v1.7 params + microstructure filters")
    print()

    all_results = {}

    for asset in ['SOL', 'ETH', 'XRP']:
        res = run_asset(asset)
        all_results[asset] = res

    # Journal validation
    journal_results = run_journal_validation(all_results)
    for asset, jr in journal_results.items():
        if asset in all_results:
            all_results[asset]['journal'] = jr

    # Save results to JSON for report
    out_path = 'research/bt_microstructure_results.json'
    def serialize(obj):
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return None if np.isnan(obj) else float(obj)
        if isinstance(obj, (np.ndarray,)):
            return obj.tolist()
        if isinstance(obj, pd.Series):
            return obj.tolist()
        return str(obj)

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, indent=2, default=serialize)

    print(f"\n\nResults saved to {out_path}")

    # Final summary
    print("\n" + "=" * 65)
    print("FINAL SUMMARY")
    print("=" * 65)
    for asset, res in all_results.items():
        if not res:
            continue
        print(f"\n{asset}:")
        print(f"  Actual backtest WR (latest params): {res.get('actual_wr', 0):.1%}  (n={res.get('actual_n', 0)})")
        print(f"  Reference baseline (task spec):     {res.get('baseline_wr', 0):.1%}")
        wf = res.get('winning_filters', [])
        if wf:
            best = max(wf, key=lambda x: x['wr_improvement'])
            print(f"  Best filter: {best['label']}  WR={best['wr']:.1%} (+{best['wr_improvement']:.1%}) n={best['n']}")
        else:
            print(f"  No filter reached >= 1.5pp improvement")

    return all_results


if __name__ == "__main__":
    main()
