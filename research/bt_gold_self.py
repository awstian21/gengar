"""
bt_gold_self.py — Backtest: Indicadores técnicos de Gold → siguiente movimiento de GOLD

Pregunta correcta: ¿sirven RSI+ADX, MAs y StochRSI para predecir la PROPIA
dirección del Gold en la siguiente hora/periodo?

ESTO ES DIFERENTE al backtest anterior (que buscaba Gold → BTC):
  - Antes: Gold signal → ¿BTC sube? → WR=50.96% (sin edge)
  - Ahora: Gold signal → ¿Gold sube? → debería tener más edge (autocorrelación)

Contexto:
  - Si hay mercados Gold en Polymarket → usar directamente
  - Si no → explorar OANDA (CFDs XAU/USD) o usar como señal para estrategia diferente
  - Actualmente: Polymarket NO tiene mercados XAU/Gold updown

Datos: GLD 1h via yfinance + GLD 15m (últimos 60 días)
Timeframes testados: 1h, 4h, 1d (trend following de mediano plazo)
"""

import sys
import warnings
import pandas as pd
import numpy as np
import yfinance as yf
from scipy import stats
from itertools import product

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
warnings.filterwarnings('ignore')

# Para estrategia directa sobre Gold (OANDA/CFD):
# Spread XAU/USD en OANDA demo: ~$0.3-0.5 por oz → ~0.01-0.015% sobre $2000
# Comision efectiva: ~0.02% round-trip (sin apalancamiento)
SPREAD_PCT   = 0.0002   # 0.02% round-trip spread (OANDA)
BE_WR_OANDA  = 0.5 + SPREAD_PCT / 2   # ~50.01% (casi 50/50, muy bajo umbral)

# Para Polymarket (si hubiese mercado Gold):
FEE_POLY     = 0.020    # 2% taker
ENTRY_POLY   = 0.55
BE_WR_POLY   = ENTRY_POLY * (1 + FEE_POLY)   # 56.1%

START = "2025-10-12"
END   = "2026-04-14"

# ── Descargar GLD datos ───────────────────────────────────────────────────────
print("Descargando GLD 1h via yfinance...")
gld1h = yf.download('GLD', start=START, end=END, interval='1h', auto_adjust=True, progress=False)
if isinstance(gld1h.columns, pd.MultiIndex):
    gld1h.columns = gld1h.columns.droplevel(1)
gld1h.index = gld1h.index.tz_localize('UTC') if gld1h.index.tz is None else gld1h.index.tz_convert('UTC')
gld1h = gld1h[['Open', 'High', 'Low', 'Close', 'Volume']].rename(
    columns={'Open':'open','High':'high','Low':'low','Close':'close','Volume':'volume'})
gld1h = gld1h.dropna()
print(f"  GLD 1h: {len(gld1h)} filas | {gld1h.index[0].date()} -> {gld1h.index[-1].date()}")

# GLD 15m (últimos 60 días)
print("Descargando GLD 15m (60 dias)...")
from datetime import datetime, timedelta
start_15m = (datetime(2026, 4, 14) - timedelta(days=59)).strftime("%Y-%m-%d")
gld15 = yf.download('GLD', start=start_15m, end="2026-04-14", interval='15m', auto_adjust=True, progress=False)
if isinstance(gld15.columns, pd.MultiIndex):
    gld15.columns = gld15.columns.droplevel(1)
gld15.index = gld15.index.tz_localize('UTC') if gld15.index.tz is None else gld15.index.tz_convert('UTC')
gld15 = gld15[['Open','High','Low','Close','Volume']].rename(
    columns={'Open':'open','High':'high','Low':'low','Close':'close','Volume':'volume'}).dropna()
print(f"  GLD 15m: {len(gld15)} filas | {gld15.index[0].date()} -> {gld15.index[-1].date()}")
print()

# ── Funciones de indicadores ──────────────────────────────────────────────────
def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def calc_stochrsi(close, rsi_p=14, stoch_p=14, smooth_k=3, smooth_d=3):
    rsi = calc_rsi(close, rsi_p)
    rsi_min = rsi.rolling(stoch_p).min()
    rsi_max = rsi.rolling(stoch_p).max()
    stoch = 100 * (rsi - rsi_min) / (rsi_max - rsi_min + 1e-9)
    k = stoch.rolling(smooth_k).mean()
    d = k.rolling(smooth_d).mean()
    return k, d

def calc_adx(high, low, close, period=14):
    tr1 = high - low
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low - close.shift(1)).abs()
    tr  = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/period, min_periods=period).mean()
    up   = high - high.shift(1)
    down = low.shift(1) - low
    dm_plus  = up.where((up > 0) & (up > down), 0.0)
    dm_minus = down.where((down > 0) & (down > up), 0.0)
    di_plus  = 100 * dm_plus.ewm(alpha=1/period, min_periods=period).mean() / atr
    di_minus = 100 * dm_minus.ewm(alpha=1/period, min_periods=period).mean() / atr
    dx  = 100 * (di_plus - di_minus).abs() / (di_plus + di_minus + 1e-9)
    adx = dx.ewm(alpha=1/period, min_periods=period).mean()
    return adx, di_plus, di_minus

def add_indicators(df):
    df = df.copy()
    df['rsi14'] = calc_rsi(df['close'], 14)
    df['rsi9']  = calc_rsi(df['close'], 9)
    df['rsi21'] = calc_rsi(df['close'], 21)
    df['stochk'], df['stochd'] = calc_stochrsi(df['close'])
    df['adx14'], df['di_plus'], df['di_minus'] = calc_adx(df['high'], df['low'], df['close'], 14)
    df['adx9'],  _, _ = calc_adx(df['high'], df['low'], df['close'], 9)
    # MAs
    df['sma10']  = df['close'].rolling(10).mean()
    df['sma20']  = df['close'].rolling(20).mean()
    df['sma50']  = df['close'].rolling(50).mean()
    df['ema9']   = df['close'].ewm(span=9).mean()
    df['ema21']  = df['close'].ewm(span=21).mean()
    df['ema55']  = df['close'].ewm(span=55).mean()
    df['ema200'] = df['close'].ewm(span=200).mean()
    # ATR para sizing
    tr1 = df['high'] - df['low']
    tr2 = (df['high'] - df['close'].shift(1)).abs()
    tr3 = (df['low']  - df['close'].shift(1)).abs()
    df['atr14'] = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1).rolling(14).mean()
    # Retorno siguiente periodo
    df['next_ret'] = df['close'].pct_change().shift(-1)
    df['direction'] = (df['next_ret'] > 0).astype(int)
    # Retorno siguiente N periodos (para holding mayor)
    df['dir_4p'] = (df['close'].shift(-4) > df['close']).astype(int)
    df['dir_8p'] = (df['close'].shift(-8) > df['close']).astype(int)
    return df

print("Calculando indicadores...")
gld1h = add_indicators(gld1h)
gld15 = add_indicators(gld15)
gld1h = gld1h.dropna()
gld15 = gld15.dropna()
print(f"  GLD 1h con indicadores: {len(gld1h)} filas")
print(f"  GLD 15m con indicadores: {len(gld15)} filas")
print()

# ── Función de reporte ────────────────────────────────────────────────────────
def report(label, up_mask, down_mask, df, stake=10, be=BE_WR_OANDA, period='1h', verbose=True):
    """Evalua señal sobre el PROPIO GOLD (no sobre BTC)."""
    wins = (up_mask & (df['direction'] == 1)).sum() + \
           (down_mask & (df['direction'] == 0)).sum()
    n    = up_mask.sum() + down_mask.sum()
    if n < 10:
        if verbose:
            print(f"  {label}: n={n} — insuficiente")
        return None
    wr  = wins / n
    z   = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    ev_oanda = (wr - BE_WR_OANDA) * stake    # EV por trade en OANDA (spread muy bajo)
    ev_poly  = (wr - BE_WR_POLY)  * (stake / ENTRY_POLY)  # EV si fuera Polymarket

    if verbose:
        sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
        print(f"  {label}:")
        print(f"    n={n} | WR={wr:.2%} | Z={z:.2f}{sig}")
        print(f"    EV/trade OANDA={ev_oanda:+.3f} | EV/trade Poly={ev_poly:+.3f} | "
              f"n/mes={n/6:.0f}" if period=='1h' else "")
    return {'label': label, 'wr': wr, 'z': z, 'n': n,
            'ev_oanda': ev_oanda, 'ev_poly': ev_poly}

# ── ANÁLISIS 1: Autocorrelación base del Gold ─────────────────────────────────
print("=" * 65)
print("ANÁLISIS 1: Autocorrelación del Gold (baseline)")
print("=" * 65)
print("  ¿Gold tiene memoria? ¿el retorno pasado predice el siguiente?")
print()

for h in [1, 2, 4, 8, 24]:
    gld1h[f'past_{h}h'] = gld1h['close'].pct_change(h)
    clean = gld1h[[f'past_{h}h', 'next_ret']].dropna()
    r, p = stats.pearsonr(clean[f'past_{h}h'], clean['next_ret'])
    print(f"  Gold {h}h previo -> siguiente 1h: r={r:+.4f} (p={p:.3f}{'*' if p<0.05 else ''})")

print()

# ── ANÁLISIS 2: RSI en Gold → siguiente hora Gold ─────────────────────────────
print("=" * 65)
print("ANÁLISIS 2: RSI en Gold → siguiente 1h de Gold")
print("=" * 65)
print("  Señal: cuando RSI > 60 (trending UP), predecir Gold UP")
print("         cuando RSI < 40 (trending DOWN), predecir Gold DOWN")
print()

rsi_results = []
for rsi_p in [9, 14, 21]:
    rsi_col = f'rsi{rsi_p}'
    if rsi_col not in gld1h.columns:
        gld1h[rsi_col] = calc_rsi(gld1h['close'], rsi_p)
    for up_th in [50, 55, 60, 65]:
        down_th = 100 - up_th
        up_mask   = gld1h[rsi_col] > up_th
        down_mask = gld1h[rsi_col] < down_th
        r = report(f"RSI({rsi_p}) >{up_th}/<{down_th}", up_mask, down_mask, gld1h, verbose=False)
        if r:
            rsi_results.append({'signal': f"RSI({rsi_p})>{up_th}", 'rsi_p': rsi_p, 'th': up_th, **r})

df_rsi = pd.DataFrame(rsi_results).sort_values('z', ascending=False)
print("  Top 8 RSI sobre Gold:")
for _, row in df_rsi.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"    {row['signal']:20s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── ANÁLISIS 3: ADX + DI direction en Gold ────────────────────────────────────
print("=" * 65)
print("ANÁLISIS 3: ADX + DI Momentum en Gold")
print("=" * 65)
print("  Señal: ADX>X (tendencia fuerte) + DI+ > DI- (alcista)")
print()

adx_results = []
for adx_th in [20, 25, 30, 35, 40]:
    up_mask   = (gld1h['adx14'] > adx_th) & (gld1h['di_plus'] > gld1h['di_minus'])
    down_mask = (gld1h['adx14'] > adx_th) & (gld1h['di_minus'] > gld1h['di_plus'])
    r = report(f"ADX14>{adx_th}", up_mask, down_mask, gld1h, verbose=False)
    if r:
        adx_results.append({'signal': f"ADX14>{adx_th}", 'adx_th': adx_th, **r})

df_adx = pd.DataFrame(adx_results).sort_values('z', ascending=False)
for _, row in df_adx.iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:15s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── ANÁLISIS 4: RSI + ADX combinados en Gold ──────────────────────────────────
print("=" * 65)
print("ANÁLISIS 4: RSI + ADX combinados en Gold (estrategia principal)")
print("=" * 65)

rsi_adx_results = []
for adx_th in [20, 25, 30]:
    for rsi_th in [50, 55, 60]:
        up_mask   = (gld1h['adx14'] > adx_th) & (gld1h['di_plus'] > gld1h['di_minus']) & (gld1h['rsi14'] > rsi_th)
        down_mask = (gld1h['adx14'] > adx_th) & (gld1h['di_minus'] > gld1h['di_plus']) & (gld1h['rsi14'] < 100-rsi_th)

        # También testar: horizonte 4h (subirse a la tendencia en 4 velas)
        up_4h   = (gld1h['adx14'] > adx_th) & (gld1h['di_plus'] > gld1h['di_minus']) & (gld1h['rsi14'] > rsi_th)
        down_4h = (gld1h['adx14'] > adx_th) & (gld1h['di_minus'] > gld1h['di_plus']) & (gld1h['rsi14'] < 100-rsi_th)

        for label, up_m, down_m, dir_col in [
            (f"ADX>{adx_th}+RSI>{rsi_th} next1h", up_mask, down_mask, 'direction'),
            (f"ADX>{adx_th}+RSI>{rsi_th} next4h", up_4h, down_4h, 'dir_4p'),
        ]:
            wins = (up_m & (gld1h[dir_col] == 1)).sum() + (down_m & (gld1h[dir_col] == 0)).sum()
            n    = up_m.sum() + down_m.sum()
            if n < 10: continue
            wr  = wins / n
            z   = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
            ev  = (wr - BE_WR_OANDA) * 10
            rsi_adx_results.append({
                'signal': label, 'adx_th': adx_th, 'rsi_th': rsi_th,
                'wr': wr, 'z': z, 'n': n, 'ev': ev
            })

df_ra = pd.DataFrame(rsi_adx_results).sort_values('z', ascending=False)
print(f"\n  {'Señal':45s} {'n':>5} {'WR':>7} {'Z':>6}")
print("  " + "-" * 65)
for _, row in df_ra.head(12).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:45s} {int(row['n']):>5} {row['wr']:>7.2%} {row['z']:>6.2f}{sig}")
print()

# ── ANÁLISIS 5: Moving Averages — Subirse a la Tendencia ─────────────────────
print("=" * 65)
print("ANÁLISIS 5: Moving Averages — Subirse a la tendencia (Gold)")
print("=" * 65)
print("  EMA rápida > EMA lenta = tendencia activa → continuar en esa dirección")
print()

ma_results = []
ma_combos = [
    ("EMA9>EMA21",         gld1h['ema9'] > gld1h['ema21'],     gld1h['ema9'] < gld1h['ema21']),
    ("EMA21>EMA55",        gld1h['ema21'] > gld1h['ema55'],    gld1h['ema21'] < gld1h['ema55']),
    ("Close>EMA21>EMA55",  (gld1h['close'] > gld1h['ema21']) & (gld1h['ema21'] > gld1h['ema55']),
                           (gld1h['close'] < gld1h['ema21']) & (gld1h['ema21'] < gld1h['ema55'])),
    ("Close>SMA20>SMA50",  (gld1h['close'] > gld1h['sma20']) & (gld1h['sma20'] > gld1h['sma50']),
                           (gld1h['close'] < gld1h['sma20']) & (gld1h['sma20'] < gld1h['sma50'])),
    ("EMA9>EMA21>EMA55",   (gld1h['ema9'] > gld1h['ema21']) & (gld1h['ema21'] > gld1h['ema55']),
                           (gld1h['ema9'] < gld1h['ema21']) & (gld1h['ema21'] < gld1h['ema55'])),
]

for label, up_m, down_m in ma_combos:
    wins = (up_m & (gld1h['direction'] == 1)).sum() + (down_m & (gld1h['direction'] == 0)).sum()
    n    = up_m.sum() + down_m.sum()
    if n < 10: continue
    wr  = wins / n
    z   = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
    print(f"  {label:25s}: n={n:4d} WR={wr:.2%} Z={z:.2f}{sig}")
    ma_results.append({'label': label, 'wr': wr, 'z': z, 'n': n})
print()

# ── ANÁLISIS 6: RSI + StochRSI en Gold ───────────────────────────────────────
print("=" * 65)
print("ANÁLISIS 6: RSI + StochRSI (doble momentum) en Gold")
print("=" * 65)

stoch_results = []
for rsi_th in [50, 55]:
    for stoch_th in [50, 60]:
        up_mask   = (gld1h['rsi14'] > rsi_th) & (gld1h['stochk'] > stoch_th)
        down_mask = (gld1h['rsi14'] < 100-rsi_th) & (gld1h['stochk'] < 100-stoch_th)
        wins = (up_mask & (gld1h['direction'] == 1)).sum() + (down_mask & (gld1h['direction'] == 0)).sum()
        n    = up_mask.sum() + down_mask.sum()
        if n < 10: continue
        wr   = wins / n
        z    = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
        sig  = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
        print(f"  RSI>{rsi_th}+Stoch>{stoch_th}: n={n:4d} WR={wr:.2%} Z={z:.2f}{sig}")
        stoch_results.append({'wr': wr, 'z': z, 'n': n, 'rsi_th': rsi_th, 'stoch_th': stoch_th})
print()

# ── ANÁLISIS 7: Sistema completo — Triple confirmación ───────────────────────
print("=" * 65)
print("ANÁLISIS 7: TRIPLE CONFIRMACIÓN (ADX + RSI + MA) en Gold")
print("=" * 65)
print("  La más exigente: los 3 indicadores alineados en la misma dirección")
print()

triple_results = []
for adx_th in [20, 25]:
    for rsi_th in [52, 55]:
        # TRIPLE UP: ADX trending + DI+ bull + RSI > thresh + precio > EMA21 > EMA55
        triple_up = (
            (gld1h['adx14'] > adx_th) &
            (gld1h['di_plus'] > gld1h['di_minus']) &
            (gld1h['rsi14'] > rsi_th) &
            (gld1h['close'] > gld1h['ema21']) &
            (gld1h['ema21'] > gld1h['ema55'])
        )
        triple_down = (
            (gld1h['adx14'] > adx_th) &
            (gld1h['di_minus'] > gld1h['di_plus']) &
            (gld1h['rsi14'] < 100 - rsi_th) &
            (gld1h['close'] < gld1h['ema21']) &
            (gld1h['ema21'] < gld1h['ema55'])
        )
        for dir_col, horizon in [('direction', '1h'), ('dir_4p', '4h')]:
            wins = (triple_up & (gld1h[dir_col] == 1)).sum() + \
                   (triple_down & (gld1h[dir_col] == 0)).sum()
            n    = triple_up.sum() + triple_down.sum()
            if n < 10: continue
            wr   = wins / n
            z    = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
            triple_results.append({
                'signal': f"ADX>{adx_th}+RSI>{rsi_th}+EMA next{horizon}",
                'adx_th': adx_th, 'rsi_th': rsi_th, 'horizon': horizon,
                'wr': wr, 'z': z, 'n': n,
                'bull_n': triple_up.sum(), 'bear_n': triple_down.sum()
            })

df_triple = pd.DataFrame(triple_results).sort_values('z', ascending=False)
for _, row in df_triple.iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:40s}: n={int(row['n']):4d} "
          f"(B={int(row['bull_n'])} S={int(row['bear_n'])}) "
          f"WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── ANÁLISIS 8: Granular en 15m ───────────────────────────────────────────────
print("=" * 65)
print("ANÁLISIS 8: MEJOR SISTEMA aplicado a Gold 15m (más granular)")
print("=" * 65)
print("  Gold 15m: más señales, más ruido. Ideal para intraday en OANDA.")
print()

# Aplicar la mejor combinación de 1h al 15m
best_results_15m = []
for adx_th in [20, 25, 30]:
    for rsi_th in [50, 55]:
        up_mask   = (gld15['adx14'] > adx_th) & (gld15['di_plus'] > gld15['di_minus']) & (gld15['rsi14'] > rsi_th)
        down_mask = (gld15['adx14'] > adx_th) & (gld15['di_minus'] > gld15['di_plus']) & (gld15['rsi14'] < 100-rsi_th)

        for dir_col, horizon in [('direction', '15m'), ('dir_4p', '1h')]:
            wins = (up_mask & (gld15[dir_col] == 1)).sum() + (down_mask & (gld15[dir_col] == 0)).sum()
            n    = up_mask.sum() + down_mask.sum()
            if n < 10: continue
            wr   = wins / n
            z    = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
            best_results_15m.append({
                'signal': f"ADX>{adx_th}+RSI>{rsi_th} next{horizon}",
                'wr': wr, 'z': z, 'n': n,
                'ev_oanda': (wr - BE_WR_OANDA) * 10
            })

df_15m = pd.DataFrame(best_results_15m).sort_values('z', ascending=False)
for _, row in df_15m.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else '')
    print(f"  {row['signal']:40s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── RESUMEN FINAL ─────────────────────────────────────────────────────────────
print("=" * 65)
print("RESUMEN EJECUTIVO")
print("=" * 65)
print()

all_res = []
for lst, cat in [(rsi_results, 'RSI'), (adx_results, 'ADX'),
                 (ma_results, 'MA'), (stoch_results, 'Stoch'),
                 (triple_results, 'Triple')]:
    if lst:
        best = max(lst, key=lambda x: x.get('z', 0))
        best['cat'] = cat
        all_res.append(best)

all_df = pd.DataFrame(all_res).sort_values('z', ascending=False)
print(f"  {'Cat':10s} {'Señal':40s} {'n':>5} {'WR':>7} {'Z':>6}")
print("  " + "-" * 70)
for _, row in all_df.iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    cat_str   = str(row.get('cat', ''))
    label_str = str(row.get('label', row.get('signal', '')))
    print(f"  {cat_str:10s} {label_str:40s} {int(row['n']):>5} {row['wr']:>7.2%} {row['z']:>6.2f}{sig}")

print()
print("  INTERPRETACION:")
best = all_df.iloc[0] if len(all_df) > 0 else None
if best is not None and best.get('z', 0) >= 1.645:
    print(f"  EDGE ENCONTRADO en Gold self-prediction:")
    print(f"    Mejor: {best.get('label', best.get('signal', '?'))}")
    print(f"    WR={best['wr']:.2%} Z={best['z']:.2f}")
    print()
    print("  IMPLEMENTACION:")
    print("  - OANDA demo: abrir cuenta gratuita, trade XAU/USD")
    print("  - Señal: cuando ADX>25 + RSI>55 (o <45) + DI confirma")
    print("  - Entrada: market order en OANDA (spread ~$0.30-0.50/oz)")
    print("  - SL: ATR(14) * 1.5 abajo del entry")
    print("  - TP: ATR(14) * 2.0 arriba (ratio 1:1.3)")
    print()
    print("  POLYMARKET (si existiesen mercados Gold):")
    print(f"    Break-even WR requerido: {BE_WR_POLY:.2%}")
    print(f"    WR encontrado: {best['wr']:.2%} — {'VIABLE' if best['wr'] > BE_WR_POLY else 'insuficiente para Polymarket (fee 2%)'}")
else:
    print("  EDGE MARGINAL: los indicadores técnicos sobre Gold 1h tienen")
    print("  autocorrelación baja — Gold es cercano a random walk a 1h.")
    print()
    print("  MEJOR ENFOQUE: usar timeframes más largos (4h/1d) donde la")
    print("  tendencia del Gold es más persistente (Hurst > 0.5).")
    print()
    print("  ALTERNATIVA: aplicar la estrategia a OANDA directamente")
    print("  (comisión 0.02% vs 2% Polymarket → 100x más viable)")
