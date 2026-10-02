"""
bt_silver_self.py — Backtest: Technical indicators on Silver → Silver's own next move

Question: Can RSI, ADX, MAs and StochRSI predict XAG/USD direction on the next 1h bar?

This mirrors bt_gold_self.py so results are directly comparable:
  - Gold RSI(21)>50:           WR=54.28%  Z=2.43**
  - Gold Triple (ADX>25+RSI>52+EMA): WR=55.77%  Z=2.18**
  - Gold 15m:                  no significant edge (Z<0.5)

Silver is typically more volatile than Gold (higher beta, larger ATR%),
which could mean either more edge (stronger trends) or more noise (mean-reversion).

Data proxies used:
  - SLV  (iShares Silver Trust ETF)   — 1h, 2y  → primary analysis
  - SI=F (Silver Futures CME)          — 1h, 6mo → secondary check
  - GC=F (Gold Futures)               — for Silver/Gold correlation

Execution context:
  - OANDA XAG/USD spread: ~$0.02-0.04/oz → ~0.04-0.08% on $25 → ~0.06% avg
  - Polymarket: 2% fee at $0.55 entry → break-even WR = 56.10%
"""

import sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import warnings
import pandas as pd
import numpy as np
import yfinance as yf
from scipy import stats
from datetime import datetime, timedelta

warnings.filterwarnings('ignore')

# ── Break-even win rates ──────────────────────────────────────────────────────
# OANDA XAG/USD: spread ~0.06% round-trip (wider than XAU/USD)
SPREAD_PCT_SILVER = 0.0006          # 0.06% round-trip (XAG/USD is more illiquid)
BE_WR_OANDA       = 0.5 + SPREAD_PCT_SILVER / 2   # ~50.03%

# Polymarket: 2% taker fee, entry at $0.55
FEE_POLY   = 0.020
ENTRY_POLY = 0.55
BE_WR_POLY = ENTRY_POLY * (1 + FEE_POLY)   # 56.10%

# Known Gold benchmarks for direct comparison
GOLD_RSI21_WR    = 0.5428
GOLD_RSI21_Z     = 2.43
GOLD_TRIPLE_WR   = 0.5577
GOLD_TRIPLE_Z    = 2.18

print("=" * 65)
print("Silver Self-Prediction Backtest (mirrors bt_gold_self.py)")
print("=" * 65)
print(f"  Break-even WR — OANDA XAG/USD: {BE_WR_OANDA:.4%}")
print(f"  Break-even WR — Polymarket 2%:  {BE_WR_POLY:.4%}")
print(f"  Gold benchmark: RSI(21)>50 WR={GOLD_RSI21_WR:.2%} Z={GOLD_RSI21_Z}")
print()

# ── Download Silver data ──────────────────────────────────────────────────────
print("Downloading SLV 1h (2y)...")
slv1h = yf.download('SLV', period='2y', interval='1h',
                    auto_adjust=True, progress=False)
if isinstance(slv1h.columns, pd.MultiIndex):
    slv1h.columns = slv1h.columns.droplevel(1)
slv1h.index = (slv1h.index.tz_localize('UTC')
               if slv1h.index.tz is None
               else slv1h.index.tz_convert('UTC'))
slv1h = slv1h[['Open', 'High', 'Low', 'Close', 'Volume']].rename(
    columns={'Open': 'open', 'High': 'high', 'Low': 'low',
             'Close': 'close', 'Volume': 'volume'}).dropna()
print(f"  SLV 1h: {len(slv1h)} rows | "
      f"{slv1h.index[0].date()} -> {slv1h.index[-1].date()}")

# Silver Futures 1h (6 months) — secondary dataset
print("Downloading SI=F 1h (6mo)...")
sif1h = yf.download('SI=F', period='6mo', interval='1h',
                    auto_adjust=True, progress=False)
if isinstance(sif1h.columns, pd.MultiIndex):
    sif1h.columns = sif1h.columns.droplevel(1)
sif1h.index = (sif1h.index.tz_localize('UTC')
               if sif1h.index.tz is None
               else sif1h.index.tz_convert('UTC'))
sif1h = sif1h[['Open', 'High', 'Low', 'Close', 'Volume']].rename(
    columns={'Open': 'open', 'High': 'high', 'Low': 'low',
             'Close': 'close', 'Volume': 'volume'}).dropna()
print(f"  SI=F 1h: {len(sif1h)} rows | "
      f"{sif1h.index[0].date()} -> {sif1h.index[-1].date()}")

# Gold Futures — correlation reference
print("Downloading GC=F 1h (6mo) for correlation...")
gcf1h = yf.download('GC=F', period='6mo', interval='1h',
                    auto_adjust=True, progress=False)
if isinstance(gcf1h.columns, pd.MultiIndex):
    gcf1h.columns = gcf1h.columns.droplevel(1)
gcf1h.index = (gcf1h.index.tz_localize('UTC')
               if gcf1h.index.tz is None
               else gcf1h.index.tz_convert('UTC'))
gcf1h = gcf1h[['Close']].rename(columns={'Close': 'close_gold'}).dropna()
print(f"  GC=F 1h: {len(gcf1h)} rows | "
      f"{gcf1h.index[0].date()} -> {gcf1h.index[-1].date()}")

# SLV 15m (last 60 days) — granular analysis
print("Downloading SLV 15m (60d)...")
start_15m = (datetime.utcnow() - timedelta(days=59)).strftime('%Y-%m-%d')
slv15 = yf.download('SLV', start=start_15m, interval='15m',
                    auto_adjust=True, progress=False)
if isinstance(slv15.columns, pd.MultiIndex):
    slv15.columns = slv15.columns.droplevel(1)
slv15.index = (slv15.index.tz_localize('UTC')
               if slv15.index.tz is None
               else slv15.index.tz_convert('UTC'))
slv15 = slv15[['Open', 'High', 'Low', 'Close', 'Volume']].rename(
    columns={'Open': 'open', 'High': 'high', 'Low': 'low',
             'Close': 'close', 'Volume': 'volume'}).dropna()
print(f"  SLV 15m: {len(slv15)} rows | "
      f"{slv15.index[0].date()} -> {slv15.index[-1].date()}")
print()

# ── Indicator functions (same implementations as bt_gold_self.py) ─────────────
def calc_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Wilder-smoothed RSI using EWM (matches TradingView default)."""
    delta = series.diff()
    gain  = delta.clip(lower=0).ewm(alpha=1 / period, min_periods=period).mean()
    loss  = (-delta.clip(upper=0)).ewm(alpha=1 / period, min_periods=period).mean()
    rs    = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def calc_stochrsi(close: pd.Series,
                  rsi_p: int = 14, stoch_p: int = 14,
                  smooth_k: int = 3, smooth_d: int = 3):
    """StochRSI(14,3,3) — k and d lines."""
    rsi     = calc_rsi(close, rsi_p)
    rsi_min = rsi.rolling(stoch_p).min()
    rsi_max = rsi.rolling(stoch_p).max()
    stoch   = 100 * (rsi - rsi_min) / (rsi_max - rsi_min + 1e-9)
    k = stoch.rolling(smooth_k).mean()
    d = k.rolling(smooth_d).mean()
    return k, d


def calc_adx(high: pd.Series, low: pd.Series, close: pd.Series,
             period: int = 14):
    """ADX + DI+/DI- using Wilder EWM smoothing."""
    tr1 = high - low
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low  - close.shift(1)).abs()
    tr  = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, min_periods=period).mean()

    up   = high - high.shift(1)
    down = low.shift(1) - low
    dm_plus  = up.where((up > 0) & (up > down), 0.0)
    dm_minus = down.where((down > 0) & (down > up), 0.0)

    di_plus  = 100 * dm_plus.ewm(alpha=1 / period, min_periods=period).mean() / atr
    di_minus = 100 * dm_minus.ewm(alpha=1 / period, min_periods=period).mean() / atr
    dx  = 100 * (di_plus - di_minus).abs() / (di_plus + di_minus + 1e-9)
    adx = dx.ewm(alpha=1 / period, min_periods=period).mean()
    return adx, di_plus, di_minus


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Add all technical indicators + direction labels to df."""
    df = df.copy()

    # RSI variants
    df['rsi9']  = calc_rsi(df['close'], 9)
    df['rsi14'] = calc_rsi(df['close'], 14)
    df['rsi21'] = calc_rsi(df['close'], 21)

    # StochRSI(14,3,3)
    df['stochk'], df['stochd'] = calc_stochrsi(df['close'])

    # ADX(14) + DI lines
    df['adx14'], df['di_plus'], df['di_minus'] = calc_adx(
        df['high'], df['low'], df['close'], 14)

    # Moving averages
    df['ema9']  = df['close'].ewm(span=9).mean()
    df['ema21'] = df['close'].ewm(span=21).mean()
    df['ema55'] = df['close'].ewm(span=55).mean()
    df['sma20'] = df['close'].rolling(20).mean()
    df['sma50'] = df['close'].rolling(50).mean()

    # ATR(14) — for volatility comparison with Gold
    tr1 = df['high'] - df['low']
    tr2 = (df['high'] - df['close'].shift(1)).abs()
    tr3 = (df['low']  - df['close'].shift(1)).abs()
    df['atr14'] = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1).rolling(14).mean()
    df['atr_pct'] = df['atr14'] / df['close']   # normalised ATR for comparison

    # Direction labels — requirement §3
    df['next_ret'] = df['close'].pct_change().shift(-1)
    df['direction'] = (df['next_ret'] > 0).astype(int)
    df['dir_4h']    = (df['close'].shift(-4) > df['close']).astype(int)

    return df


print("Calculating indicators...")
slv1h = add_indicators(slv1h)
sif1h = add_indicators(sif1h)
slv15 = add_indicators(slv15)
slv1h = slv1h.dropna()
sif1h = sif1h.dropna()
slv15 = slv15.dropna()
print(f"  SLV 1h with indicators: {len(slv1h)} rows")
print(f"  SI=F 1h with indicators: {len(sif1h)} rows")
print(f"  SLV 15m with indicators: {len(slv15)} rows")
print()

# ── Core reporting function ───────────────────────────────────────────────────
def report(label: str,
           up_mask: pd.Series, down_mask: pd.Series,
           df: pd.DataFrame,
           dir_col: str = 'direction',
           verbose: bool = True) -> dict | None:
    """
    CORRECT win-rate calculation.

    Counts:
      - up signals that resolved UP   (direction==1)
      - down signals that resolved DOWN (direction==0)
    Then WR = wins / total_signals.

    Do NOT do: df[mask]['direction'].mean() — that only looks at up signals,
    giving a plain up-bar probability not a two-sided win rate.
    """
    up_mask   = up_mask.reindex(df.index, fill_value=False)
    down_mask = down_mask.reindex(df.index, fill_value=False)

    wins = ((up_mask) & (df[dir_col] == 1)).sum() + \
           ((down_mask) & (df[dir_col] == 0)).sum()
    n    = up_mask.sum() + down_mask.sum()

    if n < 10:
        if verbose:
            print(f"  {label}: n={n} — insufficient sample")
        return None

    wr = wins / n
    z  = (wr - 0.5) / (0.5 / (n ** 0.5))

    ev_oanda = (wr - BE_WR_OANDA) * 10     # EV per $10 stake on OANDA
    ev_poly  = (wr - BE_WR_POLY) * (10 / ENTRY_POLY)  # hypothetical Polymarket EV

    if verbose:
        sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
        print(f"  {label}:")
        print(f"    n={n} | WR={wr:.2%} | Z={z:.2f}{sig}")
        print(f"    EV/trade OANDA={ev_oanda:+.4f}  EV/trade Poly={ev_poly:+.4f}")

    return {'label': label, 'wr': wr, 'z': z, 'n': n,
            'ev_oanda': ev_oanda, 'ev_poly': ev_poly,
            'bull_n': int(up_mask.sum()), 'bear_n': int(down_mask.sum())}


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 1: Silver autocorrelation baseline
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 1: Silver autocorrelation (baseline)")
print("=" * 65)
print("  Does Silver's past return predict its next 1h return?")
print("  (Higher Pearson r = more autocorrelation = more predictable)")
print()

autocorr_results = []
for h in [1, 2, 4, 8, 24]:
    col = f'past_{h}h'
    slv1h[col] = slv1h['close'].pct_change(h)
    clean = slv1h[[col, 'next_ret']].dropna()
    r, p  = stats.pearsonr(clean[col], clean['next_ret'])
    sig   = '*' if p < 0.05 else ''
    print(f"  Silver {h}h prev -> next 1h: r={r:+.4f}  p={p:.3f}{sig}")
    autocorr_results.append({'lag': h, 'r': r, 'p': p})

print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 2: RSI alone → Silver next 1h
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 2: RSI → Silver next 1h")
print("=" * 65)
print("  Signal: RSI > threshold → predict Silver UP")
print("          RSI < (100 - threshold) → predict Silver DOWN")
print()

rsi_results = []
for rsi_p in [9, 14, 21]:
    rsi_col = f'rsi{rsi_p}'
    for up_th in [50, 55, 60, 65]:
        down_th   = 100 - up_th
        up_mask   = slv1h[rsi_col] > up_th
        down_mask = slv1h[rsi_col] < down_th
        r = report(f"RSI({rsi_p}) >{up_th}/<{down_th}", up_mask, down_mask,
                   slv1h, verbose=False)
        if r:
            rsi_results.append({
                'signal': f"RSI({rsi_p})>{up_th}",
                'rsi_p': rsi_p, 'th': up_th, **r
            })

df_rsi = pd.DataFrame(rsi_results).sort_values('z', ascending=False)
print(f"  {'Signal':22s} {'n':>5} {'WR':>7} {'Z':>6}   vs Gold RSI(21)>50: WR={GOLD_RSI21_WR:.2%} Z={GOLD_RSI21_Z}")
print("  " + "-" * 55)
for _, row in df_rsi.head(10).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:22s} {int(row['n']):>5} {row['wr']:>7.2%} {row['z']:>6.2f}{sig}")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 3: ADX + DI direction → Silver
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 3: ADX + DI momentum → Silver")
print("=" * 65)
print("  Signal: ADX > X (strong trend) + DI+ > DI- (bullish bias)")
print()

adx_results = []
for adx_th in [20, 25, 30, 35, 40]:
    up_mask   = (slv1h['adx14'] > adx_th) & (slv1h['di_plus'] > slv1h['di_minus'])
    down_mask = (slv1h['adx14'] > adx_th) & (slv1h['di_minus'] > slv1h['di_plus'])
    r = report(f"ADX14>{adx_th}", up_mask, down_mask, slv1h, verbose=False)
    if r:
        adx_results.append({'signal': f"ADX14>{adx_th}", 'adx_th': adx_th, **r})

df_adx = pd.DataFrame(adx_results).sort_values('z', ascending=False)
for _, row in df_adx.iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:15s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 4: RSI + ADX combined → Silver
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 4: RSI + ADX combined → Silver (main strategy)")
print("=" * 65)

rsi_adx_results = []
for adx_th in [20, 25, 30]:
    for rsi_th in [50, 55, 60]:
        up_mask   = ((slv1h['adx14'] > adx_th) &
                     (slv1h['di_plus'] > slv1h['di_minus']) &
                     (slv1h['rsi14'] > rsi_th))
        down_mask = ((slv1h['adx14'] > adx_th) &
                     (slv1h['di_minus'] > slv1h['di_plus']) &
                     (slv1h['rsi14'] < 100 - rsi_th))

        for dir_col, horizon in [('direction', '1h'), ('dir_4h', '4h')]:
            wins = ((up_mask) & (slv1h[dir_col] == 1)).sum() + \
                   ((down_mask) & (slv1h[dir_col] == 0)).sum()
            n    = up_mask.sum() + down_mask.sum()
            if n < 10:
                continue
            wr  = wins / n
            z   = (wr - 0.5) / (0.5 / (n ** 0.5))
            ev  = (wr - BE_WR_OANDA) * 10
            rsi_adx_results.append({
                'signal': f"ADX>{adx_th}+RSI>{rsi_th} next{horizon}",
                'adx_th': adx_th, 'rsi_th': rsi_th,
                'wr': wr, 'z': z, 'n': n, 'ev': ev
            })

df_ra = pd.DataFrame(rsi_adx_results).sort_values('z', ascending=False)
print(f"\n  {'Signal':45s} {'n':>5} {'WR':>7} {'Z':>6}")
print("  " + "-" * 65)
for _, row in df_ra.head(12).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:45s} {int(row['n']):>5} {row['wr']:>7.2%} {row['z']:>6.2f}{sig}")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 5: Moving Averages — trend following
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 5: Moving Averages — trend following (Silver)")
print("=" * 65)
print("  Fast EMA > Slow EMA = active trend → bet on continuation")
print()

ma_results = []
ma_combos = [
    ("EMA9>EMA21",
     slv1h['ema9'] > slv1h['ema21'],
     slv1h['ema9'] < slv1h['ema21']),

    ("EMA21>EMA55",
     slv1h['ema21'] > slv1h['ema55'],
     slv1h['ema21'] < slv1h['ema55']),

    ("Close>EMA21>EMA55",
     (slv1h['close'] > slv1h['ema21']) & (slv1h['ema21'] > slv1h['ema55']),
     (slv1h['close'] < slv1h['ema21']) & (slv1h['ema21'] < slv1h['ema55'])),

    ("Close>SMA20>SMA50",
     (slv1h['close'] > slv1h['sma20']) & (slv1h['sma20'] > slv1h['sma50']),
     (slv1h['close'] < slv1h['sma20']) & (slv1h['sma20'] < slv1h['sma50'])),

    ("EMA9>EMA21>EMA55",
     (slv1h['ema9'] > slv1h['ema21']) & (slv1h['ema21'] > slv1h['ema55']),
     (slv1h['ema9'] < slv1h['ema21']) & (slv1h['ema21'] < slv1h['ema55'])),
]

for label, up_m, down_m in ma_combos:
    wins = ((up_m) & (slv1h['direction'] == 1)).sum() + \
           ((down_m) & (slv1h['direction'] == 0)).sum()
    n    = up_m.sum() + down_m.sum()
    if n < 10:
        continue
    wr  = wins / n
    z   = (wr - 0.5) / (0.5 / (n ** 0.5))
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
    print(f"  {label:25s}: n={n:4d} WR={wr:.2%} Z={z:.2f}{sig}")
    ma_results.append({'label': label, 'wr': wr, 'z': z, 'n': n})
print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 6: RSI + StochRSI double momentum
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 6: RSI + StochRSI double momentum (Silver)")
print("=" * 65)

stoch_results = []
for rsi_th in [50, 55]:
    for stoch_th in [50, 60]:
        up_mask   = (slv1h['rsi14'] > rsi_th) & (slv1h['stochk'] > stoch_th)
        down_mask = (slv1h['rsi14'] < 100 - rsi_th) & (slv1h['stochk'] < 100 - stoch_th)
        wins = ((up_mask) & (slv1h['direction'] == 1)).sum() + \
               ((down_mask) & (slv1h['direction'] == 0)).sum()
        n    = up_mask.sum() + down_mask.sum()
        if n < 10:
            continue
        wr  = wins / n
        z   = (wr - 0.5) / (0.5 / (n ** 0.5))
        sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
        print(f"  RSI>{rsi_th}+StochK>{stoch_th}: n={n:4d} WR={wr:.2%} Z={z:.2f}{sig}")
        stoch_results.append({
            'label': f"RSI>{rsi_th}+Stoch>{stoch_th}",
            'wr': wr, 'z': z, 'n': n,
            'rsi_th': rsi_th, 'stoch_th': stoch_th
        })
print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 7: Triple confirmation (ADX + RSI + MA aligned)
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 7: TRIPLE CONFIRMATION (ADX + RSI + EMA) — Silver")
print("=" * 65)
print("  All 3 indicators must agree. Fewer signals, but higher conviction.")
print(f"  Gold benchmark: ADX>25+RSI>52+EMA WR={GOLD_TRIPLE_WR:.2%} Z={GOLD_TRIPLE_Z}")
print()

triple_results = []
for adx_th in [20, 25]:
    for rsi_th in [52, 55]:
        triple_up = (
            (slv1h['adx14'] > adx_th) &
            (slv1h['di_plus'] > slv1h['di_minus']) &
            (slv1h['rsi14'] > rsi_th) &
            (slv1h['close'] > slv1h['ema21']) &
            (slv1h['ema21'] > slv1h['ema55'])
        )
        triple_down = (
            (slv1h['adx14'] > adx_th) &
            (slv1h['di_minus'] > slv1h['di_plus']) &
            (slv1h['rsi14'] < 100 - rsi_th) &
            (slv1h['close'] < slv1h['ema21']) &
            (slv1h['ema21'] < slv1h['ema55'])
        )
        for dir_col, horizon in [('direction', '1h'), ('dir_4h', '4h')]:
            wins = ((triple_up) & (slv1h[dir_col] == 1)).sum() + \
                   ((triple_down) & (slv1h[dir_col] == 0)).sum()
            n    = triple_up.sum() + triple_down.sum()
            if n < 10:
                continue
            wr  = wins / n
            z   = (wr - 0.5) / (0.5 / (n ** 0.5))
            triple_results.append({
                'signal': f"ADX>{adx_th}+RSI>{rsi_th}+EMA next{horizon}",
                'adx_th': adx_th, 'rsi_th': rsi_th, 'horizon': horizon,
                'wr': wr, 'z': z, 'n': n,
                'bull_n': int(triple_up.sum()),
                'bear_n': int(triple_down.sum())
            })

df_triple = pd.DataFrame(triple_results).sort_values('z', ascending=False)
for _, row in df_triple.iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:42s}: n={int(row['n']):4d} "
          f"(B={int(row['bull_n'])} S={int(row['bear_n'])}) "
          f"WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# ANALYSIS 8: SLV 15m — more granular (mirrors Gold 15m analysis)
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("ANALYSIS 8: SLV 15m — granular intraday (mirrors Gold 15m)")
print("=" * 65)
print("  Gold 15m finding: no significant edge (Z < 0.5)")
print("  Silver is more volatile — does noise dominate even more at 15m?")
print()

results_15m = []
for adx_th in [20, 25, 30]:
    for rsi_th in [50, 55]:
        up_mask   = ((slv15['adx14'] > adx_th) &
                     (slv15['di_plus'] > slv15['di_minus']) &
                     (slv15['rsi14'] > rsi_th))
        down_mask = ((slv15['adx14'] > adx_th) &
                     (slv15['di_minus'] > slv15['di_plus']) &
                     (slv15['rsi14'] < 100 - rsi_th))

        for dir_col, horizon in [('direction', '15m'), ('dir_4h', '1h')]:
            wins = ((up_mask) & (slv15[dir_col] == 1)).sum() + \
                   ((down_mask) & (slv15[dir_col] == 0)).sum()
            n    = up_mask.sum() + down_mask.sum()
            if n < 10:
                continue
            wr  = wins / n
            z   = (wr - 0.5) / (0.5 / (n ** 0.5))
            results_15m.append({
                'signal': f"ADX>{adx_th}+RSI>{rsi_th} next{horizon}",
                'wr': wr, 'z': z, 'n': n,
                'ev_oanda': (wr - BE_WR_OANDA) * 10
            })

df_15m = pd.DataFrame(results_15m).sort_values('z', ascending=False)
for _, row in df_15m.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:42s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# BONUS: Silver vs Gold correlation and volatility comparison
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("BONUS: Silver vs Gold — correlation & volatility comparison")
print("=" * 65)

# Align SLV and GC=F on common timestamps
try:
    combined = slv1h[['close', 'atr_pct']].copy()
    combined = combined.join(gcf1h[['close_gold']], how='inner')
    combined = combined.dropna()

    if len(combined) > 20:
        # Pearson correlation on returns
        slv_ret  = combined['close'].pct_change().dropna()
        gold_ret = combined['close_gold'].pct_change().dropna()
        clean    = pd.DataFrame({'slv': slv_ret, 'gold': gold_ret}).dropna()
        r_corr, p_corr = stats.pearsonr(clean['slv'], clean['gold'])
        print(f"  SLV vs GC=F return correlation: r={r_corr:+.4f}  p={p_corr:.4f}")

        # ATR% comparison (Silver vs Gold)
        # Gold ATR% is typically ~0.6-0.9% per 1h bar
        slv_atr_pct  = slv1h['atr_pct'].median() * 100
        # Compute Gold ATR% from GC=F directly if available in sif1h
        sif_atr_pct  = sif1h['atr_pct'].median() * 100
        print(f"  SLV  median ATR%/bar: {slv_atr_pct:.4f}%")
        print(f"  SI=F median ATR%/bar: {sif_atr_pct:.4f}%")
        print(f"  (Gold benchmark ATR%: ~0.60-0.90% per 1h bar)")
        print(f"  Silver/Gold volatility ratio: {slv_atr_pct / 0.75:.2f}x  "
              f"(assuming Gold ATR%=0.75%)")
    else:
        print("  Insufficient overlapping data for correlation.")
except Exception as e:
    print(f"  Correlation analysis skipped: {e}")

print()

# Hurst exponent estimate (simple R/S method) — is Silver trending or mean-reverting?
def hurst_rs(series: pd.Series, max_lags: int = 50) -> float:
    """Simplified R/S Hurst exponent. H>0.5=trending, H<0.5=mean-reverting."""
    lags   = range(2, min(max_lags, len(series) // 4))
    rs_list = []
    for lag in lags:
        ts = series.iloc[:lag * (len(series) // lag)]
        chunks = np.array_split(ts.values, len(ts) // lag)
        rs_chunk = []
        for chunk in chunks:
            if len(chunk) < 2:
                continue
            mean_c = chunk.mean()
            dev    = np.cumsum(chunk - mean_c)
            r      = dev.max() - dev.min()
            s      = chunk.std(ddof=1)
            if s > 0:
                rs_chunk.append(r / s)
        if rs_chunk:
            rs_list.append((lag, np.mean(rs_chunk)))
    if len(rs_list) < 3:
        return float('nan')
    lags_arr  = np.log([x[0] for x in rs_list])
    rs_arr    = np.log([x[1] for x in rs_list])
    slope, *_ = np.polyfit(lags_arr, rs_arr, 1)
    return slope

print("  Hurst exponent estimates (H>0.5=trend-persistent, H<0.5=mean-reverting):")
h_slv  = hurst_rs(slv1h['close'].iloc[-500:])
h_sif  = hurst_rs(sif1h['close'].iloc[-500:]) if len(sif1h) >= 50 else float('nan')
print(f"  SLV  1h Hurst (last 500 bars): {h_slv:.4f}")
if not np.isnan(h_sif):
    print(f"  SI=F 1h Hurst (last 500 bars): {h_sif:.4f}")
print(f"  (Gold 1h Hurst is typically 0.52-0.56 — slight trend persistence)")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# SECONDARY CHECK: same analysis on SI=F (Silver Futures)
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("SECONDARY: RSI analysis on SI=F (Silver Futures, 6mo)")
print("=" * 65)

sif_rsi_results = []
for rsi_p in [9, 14, 21]:
    rsi_col = f'rsi{rsi_p}'
    for up_th in [50, 55, 60]:
        down_th   = 100 - up_th
        up_mask   = sif1h[rsi_col] > up_th
        down_mask = sif1h[rsi_col] < down_th
        r = report(f"RSI({rsi_p})>{up_th}", up_mask, down_mask,
                   sif1h, verbose=False)
        if r:
            sif_rsi_results.append({
                'signal': f"RSI({rsi_p})>{up_th}",
                'rsi_p': rsi_p, 'th': up_th, **r
            })

df_sif = pd.DataFrame(sif_rsi_results).sort_values('z', ascending=False)
for _, row in df_sif.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:22s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ═══════════════════════════════════════════════════════════════════════════════
# FINAL SUMMARY — Silver vs Gold direct comparison
# ═══════════════════════════════════════════════════════════════════════════════
print("=" * 65)
print("FINAL SUMMARY: Silver vs Gold comparison")
print("=" * 65)

# Collect best result per category
all_results = []
categories = [
    (rsi_results,    'RSI'),
    (adx_results,    'ADX'),
    (ma_results,     'MA'),
    (stoch_results,  'Stoch'),
    (triple_results, 'Triple'),
]
for lst, cat in categories:
    if lst:
        best = max(lst, key=lambda x: x.get('z', 0))
        best = dict(best)   # copy so we can add cat
        best['cat'] = cat
        all_results.append(best)

all_df = pd.DataFrame(all_results).sort_values('z', ascending=False)

print(f"\n  {'Cat':8s} {'Signal':42s} {'n':>5} {'WR':>7} {'Z':>6}")
print("  " + "-" * 72)
for _, row in all_df.iterrows():
    sig      = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    cat_str  = str(row.get('cat', ''))
    lbl_str  = str(row.get('label', row.get('signal', '')))
    print(f"  {cat_str:8s} {lbl_str:42s} {int(row['n']):>5} {row['wr']:>7.2%} {row['z']:>6.2f}{sig}")

# Direct Gold vs Silver comparison table
print()
print("  ── Silver vs Gold head-to-head ─────────────────────────────")
print(f"  {'Metric':40s} {'Silver':>10} {'Gold':>10}")
print("  " + "-" * 62)

# Best RSI result for Silver
best_rsi_slv = df_rsi.iloc[0] if len(df_rsi) > 0 else None
if best_rsi_slv is not None:
    slv_sig = '**' if best_rsi_slv['z'] >= 1.96 else ('*' if best_rsi_slv['z'] >= 1.645 else '')
    print(f"  {'Best RSI WR':40s} {best_rsi_slv['wr']:>9.2%}{slv_sig} {'54.28%**':>10}")
    print(f"  {'Best RSI Z':40s} {best_rsi_slv['z']:>10.2f} {'2.43':>10}")

# Best Triple for Silver
best_triple_slv = df_triple.iloc[0] if len(df_triple) > 0 else None
if best_triple_slv is not None:
    tri_sig = '**' if best_triple_slv['z'] >= 1.96 else ('*' if best_triple_slv['z'] >= 1.645 else '')
    print(f"  {'Triple Confirm WR':40s} {best_triple_slv['wr']:>9.2%}{tri_sig} {'55.77%**':>10}")
    print(f"  {'Triple Confirm Z':40s} {best_triple_slv['z']:>10.2f} {'2.18':>10}")

print()
print(f"  Break-even WR (OANDA XAG/USD ~0.06% spread): {BE_WR_OANDA:.4%}")
print(f"  Break-even WR (OANDA XAU/USD ~0.02% spread): 50.01%")
print(f"  Break-even WR (Polymarket 2% fee @ $0.55):   {BE_WR_POLY:.4%}")
print()

# ── Final interpretation ───────────────────────────────────────────────────────
print("  INTERPRETATION:")
best_overall = all_df.iloc[0] if len(all_df) > 0 else None

if best_overall is not None and best_overall.get('z', 0) >= 1.96:
    lbl = str(best_overall.get('label', best_overall.get('signal', '?')))
    print(f"  EDGE FOUND in Silver self-prediction (SLV 1h):")
    print(f"    Best: {lbl}")
    print(f"    WR={best_overall['wr']:.2%}  Z={best_overall['z']:.2f}**")
    print()
    is_better = best_overall['wr'] > GOLD_RSI21_WR
    print(f"    Silver edge vs Gold RSI(21): "
          f"{'STRONGER' if is_better else 'WEAKER'} "
          f"(Silver {best_overall['wr']:.2%} vs Gold {GOLD_RSI21_WR:.2%})")
    print()
    print("  EXECUTION (OANDA XAG/USD):")
    print("    Spread: ~$0.02-0.04/oz on XAG/USD (wider than XAU/USD)")
    print("    Signal: ADX>25 + RSI aligned + DI confirms")
    print("    SL: ATR(14) x 1.5 | TP: ATR(14) x 2.0")
    print()
    print("  POLYMARKET assessment:")
    print(f"    Required WR: {BE_WR_POLY:.2%}  |  Achieved: {best_overall['wr']:.2%}")
    if best_overall['wr'] > BE_WR_POLY:
        print("    VIABLE for Polymarket if Silver market exists.")
    else:
        print("    INSUFFICIENT for Polymarket (2% fee too high).")

elif best_overall is not None and best_overall.get('z', 0) >= 1.645:
    lbl = str(best_overall.get('label', best_overall.get('signal', '?')))
    print(f"  MARGINAL EDGE (* p<0.10) in Silver — weaker than Gold:")
    print(f"    Best: {lbl}  WR={best_overall['wr']:.2%}  Z={best_overall['z']:.2f}*")
    print(f"    Gold had Z=2.43** on RSI(21)>50 — Silver is noisier.")
    print()
    print("  RECOMMENDATION: Use Gold signals for OANDA (better edge).")
    print("  Silver can be traded on OANDA but at lower conviction.")

else:
    print("  NO SIGNIFICANT EDGE in Silver 1h with these indicators.")
    print(f"    Best Z={best_overall.get('z', 0):.2f} (need >= 1.645 for p<0.10)")
    print()
    print("  Silver is MORE VOLATILE than Gold but also more random at 1h.")
    print("  Higher ATR% means larger moves, but also higher noise ratio.")
    print()
    print("  vs Gold: RSI(21)>50 gave Z=2.43** on Gold 1h.")
    print("  Silver's additional volatility may destroy any trend signal.")
    print()
    print("  ALTERNATIVES:")
    print("  1. Use Gold signals (proven edge) for XAU/USD on OANDA")
    print("  2. Test Silver on longer timeframes (4h, daily)")
    print("  3. Use Silver/Gold ratio for mean-reversion (separate backtest)")
