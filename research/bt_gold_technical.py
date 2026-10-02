"""
bt_gold_technical.py — Backtest: Indicadores Técnicos en Gold → dirección BTC

Objetivo: mejorar el baseline Gold 24h Z=8.18 (WR=62.63%) usando indicadores
técnicos sobre Gold (RSI, ADX, StochRSI, MAs) para refinar timing de entrada.

Estrategias testeadas:
  1. Gold RSI(14) + ADX(14): tendencia + momentum
  2. Gold RSI(14) + StochRSI(14,3,3): doble momentum
  3. Moving Averages: SMA20/50, EMA21/55 crossovers en Gold
  4. ADX solo: operar solo en tendencias fuertes (ADX > threshold)
  5. Composite: ADX + RSI + MA confluence
  6. Multi-TF: señal 1h + confirmacion 4h

Baseline para comparar: Gold 24h momentum >= 0.5% → WR=62.63% Z=8.18** n=1049
Break-even Polymarket: 56.10% (fee 2%, entry $0.55)

Datos: GLD 1h via yfinance (Oct 2025 - Apr 2026) + BTC 1h direction desde parquet
"""

import sys
import warnings
import pandas as pd
import numpy as np
import yfinance as yf
from scipy import stats

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
warnings.filterwarnings('ignore')

ENTRY_PRICE = 0.55
FEE         = 0.02
BE_WR       = ENTRY_PRICE * (1 + FEE)   # 0.561
STAKE       = 8.0

BASELINE_WR = 0.6263   # Gold 24h >= 0.5%
BASELINE_Z  = 8.18

START = "2025-10-12"
END   = "2026-04-14"

# ── Cargar BTC 1h ─────────────────────────────────────────────────────────────
print("Cargando BTC 15m parquet y agregando a 1h...")
btc15 = pd.read_parquet(r'D:\claude\polybot\research\btc_ohlcv_15m.parquet')
if 'source' in btc15.columns:
    btc15 = btc15[btc15['source'] == 'binance']
btc15 = btc15.sort_values('ts').set_index('ts')
btc15.index = pd.to_datetime(btc15.index, utc=True)

btc1h = pd.DataFrame({
    'close': btc15['close'].resample('1h').last(),
    'volume': btc15['volume'].resample('1h').sum(),
})
btc1h['ret'] = btc1h['close'].pct_change()
btc1h['next_ret'] = btc1h['ret'].shift(-1)
btc1h['direction'] = (btc1h['next_ret'] > 0).astype(int)
print(f"  BTC 1h: {len(btc1h)} filas")

# ── Descargar GLD 1h ──────────────────────────────────────────────────────────
print("Descargando GLD 1h via yfinance...")
gld = yf.download('GLD', start=START, end=END, interval='1h', auto_adjust=True, progress=False)
if isinstance(gld.columns, pd.MultiIndex):
    gld.columns = gld.columns.droplevel(1)
gld.index = gld.index.tz_localize('UTC') if gld.index.tz is None else gld.index.tz_convert('UTC')
gld = gld[['Open', 'High', 'Low', 'Close', 'Volume']].rename(
    columns={'Open':'open', 'High':'high', 'Low':'low', 'Close':'close', 'Volume':'volume'}
)
print(f"  GLD 1h: {len(gld)} filas")

# ── Indicadores técnicos en Gold ──────────────────────────────────────────────
print("Calculando indicadores tecnicos en Gold...")

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, min_periods=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def calc_stochrsi(close, rsi_period=14, stoch_period=14, smooth_k=3, smooth_d=3):
    rsi = calc_rsi(close, rsi_period)
    rsi_min = rsi.rolling(stoch_period).min()
    rsi_max = rsi.rolling(stoch_period).max()
    stoch = 100 * (rsi - rsi_min) / (rsi_max - rsi_min + 1e-9)
    k = stoch.rolling(smooth_k).mean()
    d = k.rolling(smooth_d).mean()
    return k, d

def calc_adx(high, low, close, period=14):
    """Average Directional Index."""
    tr1 = high - low
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low - close.shift(1)).abs()
    tr  = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/period, min_periods=period).mean()

    up   = high - high.shift(1)
    down = low.shift(1) - low
    dm_plus  = up.where((up > 0) & (up > down), 0.0)
    dm_minus = down.where((down > 0) & (down > up), 0.0)

    di_plus  = 100 * dm_plus.ewm(alpha=1/period, min_periods=period).mean()  / atr
    di_minus = 100 * dm_minus.ewm(alpha=1/period, min_periods=period).mean() / atr

    dx  = 100 * (di_plus - di_minus).abs() / (di_plus + di_minus + 1e-9)
    adx = dx.ewm(alpha=1/period, min_periods=period).mean()
    return adx, di_plus, di_minus

# Calcular todos los indicadores
gld['rsi14']  = calc_rsi(gld['close'], 14)
gld['rsi9']   = calc_rsi(gld['close'], 9)
gld['rsi21']  = calc_rsi(gld['close'], 21)

gld['stochk'], gld['stochd'] = calc_stochrsi(gld['close'])
gld['adx14'], gld['di_plus'], gld['di_minus'] = calc_adx(gld['high'], gld['low'], gld['close'], 14)
gld['adx9'],  _,             _              = calc_adx(gld['high'], gld['low'], gld['close'], 9)

# Moving averages
gld['sma20']  = gld['close'].rolling(20).mean()
gld['sma50']  = gld['close'].rolling(50).mean()
gld['sma100'] = gld['close'].rolling(100).mean()
gld['ema21']  = gld['close'].ewm(span=21).mean()
gld['ema55']  = gld['close'].ewm(span=55).mean()
gld['ema200'] = gld['close'].ewm(span=200).mean()

# Retornos multi-ventana (para baseline comparación)
for h in [8, 12, 24]:
    gld[f'ret{h}h'] = gld['close'].pct_change(h)

# Señales de dirección por indicador
gld['rsi_bull']  = gld['rsi14'] > 50
gld['rsi_bear']  = gld['rsi14'] < 50
gld['stoch_bull'] = gld['stochk'] > 50
gld['stoch_bear'] = gld['stochk'] < 50
gld['adx_trend']  = gld['adx14'] > 25
gld['adx_strong'] = gld['adx14'] > 30
gld['di_bull']    = gld['di_plus'] > gld['di_minus']
gld['di_bear']    = gld['di_minus'] > gld['di_plus']
gld['ma_bull']    = (gld['close'] > gld['sma20']) & (gld['sma20'] > gld['sma50'])
gld['ma_bear']    = (gld['close'] < gld['sma20']) & (gld['sma20'] < gld['sma50'])
gld['ema_bull']   = (gld['close'] > gld['ema21']) & (gld['ema21'] > gld['ema55'])
gld['ema_bear']   = (gld['close'] < gld['ema21']) & (gld['ema21'] < gld['ema55'])

# ── Merge con BTC ─────────────────────────────────────────────────────────────
print("Mergeando con BTC 1h...")
df = btc1h.copy()
for col in gld.columns:
    df[col] = gld[col].reindex(df.index, method='ffill')

df = df.dropna(subset=['direction', 'ret', 'rsi14', 'adx14', 'sma20', 'stochk'])
print(f"Dataset final: {len(df)} filas ({df.index[0].date()} -> {df.index[-1].date()})")
print()

# ── Función de reporte ────────────────────────────────────────────────────────
def report(label, up_mask, down_mask=None, stake=STAKE, be=BE_WR, verbose=True):
    """Evalua señal: up_mask son las horas donde predicemos BTC UP (y ganamos si BTC sube),
    down_mask son las horas donde predicemos BTC DOWN (y ganamos si BTC baja)."""
    if down_mask is None:
        down_mask = ~up_mask  # complemento

    wins  = (up_mask & (df['direction'] == 1)).sum() + (down_mask & (df['direction'] == 0)).sum()
    n     = up_mask.sum() + down_mask.sum()
    if n < 10:
        if verbose:
            print(f"  {label}: n={n} — insuficiente")
        return None

    wr = wins / n
    z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    ev_t = (wr - be) * (stake / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    if verbose:
        sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else ' ')
        imp = f"[MEJORA vs baseline]" if wr > BASELINE_WR else ""
        print(f"  {label}:")
        print(f"    n={n} | WR={wr:.2%} | Z={z:.2f}{sig} | EV/mes={ev_m:+.1f} {imp}")
    return {'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m}

def report2(label, mask_all, correct_col='direction', stake=STAKE, be=BE_WR, verbose=True):
    """Versión simplificada: mask_all son las horas con señal activa,
    correct_col indica si el trade fue correcto (ya asumido en mask)."""
    sub = df[mask_all]
    if len(sub) < 10:
        if verbose:
            print(f"  {label}: n={len(sub)} — insuficiente")
        return None
    wr = sub[correct_col].mean()
    n  = len(sub)
    z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    ev_t = (wr - be) * (stake / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    if verbose:
        sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else ' ')
        marker = " << MEJORA BASELINE" if wr > BASELINE_WR and z > BASELINE_Z else ""
        print(f"  {label}: n={n} WR={wr:.2%} Z={z:.2f}{sig} EV/mes={ev_m:+.1f}{marker}")
    return {'label': label, 'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m}

# ── BASELINE ──────────────────────────────────────────────────────────────────
print("=" * 65)
print("BASELINE: Gold 24h >= 0.5% (referencia)")
print("=" * 65)
up_mask   = df['ret24h'] > 0.005
down_mask = df['ret24h'] < -0.005
report("Gold 24h >= 0.5% (BASELINE)", up_mask, down_mask)
print(f"  Baseline WR={BASELINE_WR:.2%} Z={BASELINE_Z:.2f}** (referencia para mejorar)")
print()

# ── ESTRATEGIA 1: RSI + ADX ───────────────────────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 1: Gold RSI(14) + ADX(14)")
print("=" * 65)
print("  Logica: ADX > thresh (tendencia fuerte) + RSI > 50 (direccion alcista)")
print()

results_rsi_adx = []
for adx_th in [20, 25, 30, 35]:
    for rsi_th_up in [50, 52, 55]:
        rsi_th_down = 100 - rsi_th_up
        # UP: ADX trending + RSI bull + DI+ dominante
        up   = df['adx_trend'] & (df['adx14'] > adx_th) & (df['rsi14'] > rsi_th_up) & df['di_bull']
        down = df['adx_trend'] & (df['adx14'] > adx_th) & (df['rsi14'] < rsi_th_down) & df['di_bear']

        # Calcular WR bidireccional
        wins_up   = (up & (df['direction'] == 1)).sum()
        wins_down = (down & (df['direction'] == 0)).sum()
        n = up.sum() + down.sum()
        if n < 10:
            continue
        wr = (wins_up + wins_down) / n
        z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
        ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
        ev_m = ev_t * (n / 6)
        results_rsi_adx.append({
            'label': f"ADX>{adx_th} RSI{'>'}{rsi_th_up}",
            'adx_th': adx_th, 'rsi_th': rsi_th_up,
            'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m
        })

df_ra = pd.DataFrame(results_rsi_adx).sort_values('z', ascending=False)
print("  Top 8 RSI+ADX:")
for _, row in df_ra.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    imp = " << SUPERA BASELINE" if row['wr'] > BASELINE_WR else ""
    print(f"    {row['label']:25s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig} EV/mes={row['ev_month']:+.1f}{imp}")
print()

# ── ESTRATEGIA 2: RSI + StochRSI ─────────────────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 2: Gold RSI(14) + StochRSI(14)")
print("=" * 65)
print("  Logica: cuando ambos momentums apuntan en la misma direccion")
print()

results_stoch = []
for rsi_th in [48, 50, 52]:
    for stoch_th in [40, 50, 60]:
        up   = (df['rsi14'] > rsi_th) & (df['stochk'] > stoch_th)
        down = (df['rsi14'] < (100-rsi_th)) & (df['stochk'] < (100-stoch_th))

        wins = (up & (df['direction'] == 1)).sum() + (down & (df['direction'] == 0)).sum()
        n = up.sum() + down.sum()
        if n < 10:
            continue
        wr = wins / n
        z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
        ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
        ev_m = ev_t * (n / 6)
        results_stoch.append({
            'label': f"RSI>{rsi_th} Stoch>{stoch_th}",
            'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m
        })

df_stoch = pd.DataFrame(results_stoch).sort_values('z', ascending=False)
print("  Top 8 RSI+StochRSI:")
for _, row in df_stoch.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    print(f"    {row['label']:25s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig} EV/mes={row['ev_month']:+.1f}")
print()

# ── ESTRATEGIA 3: Moving Averages (trend riding) ──────────────────────────────
print("=" * 65)
print("ESTRATEGIA 3: Moving Averages — Subirse a la Tendencia")
print("=" * 65)
print("  Logica: precio > MA rapida > MA lenta = tendencia bullish solida")
print()

ma_results = []
ma_combos = [
    ('SMA20/50',    df['ma_bull'],    df['ma_bear']),
    ('EMA21/55',    df['ema_bull'],   df['ema_bear']),
    ('EMA>SMA20',   df['close'] > df['ema21'],  df['close'] < df['ema21']),
    ('SMA20>100',   (df['sma20'] > df['sma100']) & (df['close'] > df['sma20']),
                    (df['sma20'] < df['sma100']) & (df['close'] < df['sma20'])),
]

for label, up_m, down_m in ma_combos:
    wins = (up_m & (df['direction'] == 1)).sum() + (down_m & (df['direction'] == 0)).sum()
    n = up_m.sum() + down_m.sum()
    if n < 10:
        continue
    wr = wins / n
    z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else ' ')
    print(f"  Gold {label}: n={n} WR={wr:.2%} Z={z:.2f}{sig} EV/mes={ev_m:+.1f}")
    ma_results.append({'label': label, 'wr': wr, 'z': z, 'n': n, 'ev_month': ev_m})

print()

# ── ESTRATEGIA 4: ADX puro — operar solo en tendencias fuertes ───────────────
print("=" * 65)
print("ESTRATEGIA 4: ADX puro — Filtro de Fuerza de Tendencia")
print("=" * 65)
print("  Gold ADX > X + DI+/- direccion -> predecir BTC en esa direccion")
print()

for adx_th in [20, 25, 30, 35, 40]:
    up   = df['di_bull'] & (df['adx14'] > adx_th)
    down = df['di_bear'] & (df['adx14'] > adx_th)
    wins = (up & (df['direction'] == 1)).sum() + (down & (df['direction'] == 0)).sum()
    n = up.sum() + down.sum()
    if n < 10:
        continue
    wr = wins / n
    z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else ' ')
    print(f"  Gold ADX>{adx_th}: n={n} WR={wr:.2%} Z={z:.2f}{sig} EV/mes={ev_m:+.1f}")

print()

# ── ESTRATEGIA 5: Composite — ADX + RSI + MA confluencia ─────────────────────
print("=" * 65)
print("ESTRATEGIA 5: COMPOSITE — ADX + RSI + MA confluence")
print("=" * 65)
print("  Logica: todos los indicadores apuntan en la misma direccion")
print()

composite_results = []
for adx_th in [20, 25, 30]:
    for rsi_th in [48, 50, 52]:
        # TORO: ADX trending + DI+ > DI- + RSI > thresh + precio sobre MA
        bull = (
            (df['adx14'] > adx_th) &
            df['di_bull'] &
            (df['rsi14'] > rsi_th) &
            (df['close'] > df['sma20'])
        )
        # OSO: ADX trending + DI- > DI+ + RSI < (100-thresh) + precio bajo MA
        bear = (
            (df['adx14'] > adx_th) &
            df['di_bear'] &
            (df['rsi14'] < (100 - rsi_th)) &
            (df['close'] < df['sma20'])
        )

        wins = (bull & (df['direction'] == 1)).sum() + (bear & (df['direction'] == 0)).sum()
        n = bull.sum() + bear.sum()
        if n < 10:
            continue
        wr = wins / n
        z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
        ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
        ev_m = ev_t * (n / 6)
        composite_results.append({
            'label': f"ADX>{adx_th} RSI>{rsi_th} MA",
            'adx_th': adx_th, 'rsi_th': rsi_th,
            'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m,
            'bull_n': bull.sum(), 'bear_n': bear.sum()
        })

df_comp = pd.DataFrame(composite_results).sort_values('z', ascending=False)
print("  Top 8 Composite:")
for _, row in df_comp.head(8).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    imp = " << SUPERA BASELINE" if row['wr'] > BASELINE_WR and row['z'] > BASELINE_Z else ""
    print(f"    {row['label']:25s}: n={int(row['n']):4d} (B={int(row['bull_n'])} S={int(row['bear_n'])}) "
          f"WR={row['wr']:.2%} Z={row['z']:.2f}{sig} EV/mes={row['ev_month']:+.1f}{imp}")
print()

# ── ESTRATEGIA 6: Gold 24h + ADX Confirm (combinado) ─────────────────────────
print("=" * 65)
print("ESTRATEGIA 6: Gold 24h momentum + ADX confirmation (COMBO)")
print("=" * 65)
print("  Baseline: Gold 24h >=0.5% (Z=8.18)")
print("  Mejora: solo operar cuando ADX confirma la tendencia de 24h")
print()

combo_results = []
for adx_th in [20, 25, 30]:
    for ret_th in [0.003, 0.005, 0.008, 0.010]:
        # Gold subio 24h Y ADX confirma tendencia alcista
        up_24h_adx = (df['ret24h'] > ret_th) & (df['adx14'] > adx_th) & df['di_bull']
        down_24h_adx = (df['ret24h'] < -ret_th) & (df['adx14'] > adx_th) & df['di_bear']

        wins = (up_24h_adx & (df['direction'] == 1)).sum() + \
               (down_24h_adx & (df['direction'] == 0)).sum()
        n = up_24h_adx.sum() + down_24h_adx.sum()
        if n < 10:
            continue
        wr = wins / n
        z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
        ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
        ev_m = ev_t * (n / 6)
        combo_results.append({
            'label': f"G24h>={ret_th:.1%} ADX>{adx_th}+DI",
            'ret_th': ret_th, 'adx_th': adx_th,
            'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m
        })

df_combo = pd.DataFrame(combo_results).sort_values('z', ascending=False)
print("  Top 10 Gold 24h + ADX:")
for _, row in df_combo.head(10).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    vs_base = f"({(row['wr']-BASELINE_WR)*100:+.2f}pp vs base)" if row['wr'] != BASELINE_WR else ""
    print(f"    {row['label']:30s}: n={int(row['n']):4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig} "
          f"EV/mes={row['ev_month']:+.1f} {vs_base}")
print()

# ── ESTRATEGIA 7: EMA Ribbon — trend riding en Gold ──────────────────────────
print("=" * 65)
print("ESTRATEGIA 7: EMA Ribbon — trend riding en Gold")
print("=" * 65)
print("  Cuando EMA rapida > EMA lenta Y precio > ambas = tendencia solida")
print("  Subirse a la tendencia de Gold como proxy del regimen macro BTC")
print()

# EMA ribbon signals
ema_combos = [
    ('EMA21>EMA55', (df['ema21'] > df['ema55']), (df['ema21'] < df['ema55'])),
    ('Close>EMA21>EMA55', (df['close'] > df['ema21']) & (df['ema21'] > df['ema55']),
                          (df['close'] < df['ema21']) & (df['ema21'] < df['ema55'])),
    ('Close>SMA20 + EMA21>EMA55',
     (df['close'] > df['sma20']) & (df['ema21'] > df['ema55']),
     (df['close'] < df['sma20']) & (df['ema21'] < df['ema55'])),
]

ema_results = []
for label, up_m, down_m in ema_combos:
    wins = (up_m & (df['direction'] == 1)).sum() + (down_m & (df['direction'] == 0)).sum()
    n = up_m.sum() + down_m.sum()
    if n < 10:
        continue
    wr = wins / n
    z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    ev_t = (wr - BE_WR) * (STAKE / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else ' ')
    print(f"  Gold {label}: n={n} WR={wr:.2%} Z={z:.2f}{sig} EV/mes={ev_m:+.1f}")
    ema_results.append({'label': label, 'wr': wr, 'z': z, 'n': n, 'ev_month': ev_m})
print()

# ── ESTRATEGIA 8: El sistema completo (el mejor de todo) ─────────────────────
print("=" * 65)
print("ESTRATEGIA 8: MEJOR COMBINACION ENCONTRADA")
print("=" * 65)
print()

# Reunir todos los resultados
all_res = []
for df_res, cat in [
    (df_ra, 'RSI+ADX'),
    (df_stoch, 'RSI+Stoch'),
    (pd.DataFrame(ma_results), 'MA'),
    (df_comp, 'Composite'),
    (df_combo, 'G24h+ADX'),
    (pd.DataFrame(ema_results), 'EMA'),
]:
    if len(df_res) > 0:
        best = df_res.iloc[0].to_dict()
        best['cat'] = cat
        all_res.append(best)

summary = pd.DataFrame(all_res).sort_values('z', ascending=False)
print(f"  BASELINE: Gold 24h>=0.5% WR={BASELINE_WR:.2%} Z={BASELINE_Z:.2f}** n=1049")
print()
print(f"  {'Cat':12s} {'Señal':30s} {'n':>5} {'WR':>7} {'Z':>6} {'EV/mes':>8}")
print("  " + "-" * 75)
for _, row in summary.iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    beat = " << MEJOR" if row['wr'] > BASELINE_WR and row.get('z', 0) > BASELINE_Z else ""
    print(f"  {row['cat']:12s} {row['label']:30s} {int(row['n']):>5} "
          f"{row['wr']:>7.2%} {row['z']:>6.2f}{sig} {row['ev_month']:>+8.1f}{beat}")

print()
print("=" * 65)
print("ANALISIS DETALLADO: MEJOR ESTRATEGIA")
print("=" * 65)
print()

best_all = summary.iloc[0]
print(f"  Categoria: {best_all['cat']}")
print(f"  Señal: {best_all['label']}")
print(f"  WR={best_all['wr']:.2%} vs BE={BE_WR:.2%} (margin {(best_all['wr']-BE_WR)*100:+.2f}pp)")
print(f"  Z={best_all['z']:.2f} vs baseline Z={BASELINE_Z:.2f}")
print(f"  n={int(best_all['n'])} trades en 6 meses = {int(best_all['n'])/6:.0f}/mes")
print(f"  EV/mes estimado: ${best_all['ev_month']:+.1f}")
print()

# Análisis directional de la mejor señal
print("  DESGLOSE UP vs DOWN para la mejor estrategia:")
if best_all['cat'] == 'G24h+ADX':
    ret_th = best_all['ret_th']
    adx_th = best_all['adx_th']
    up_m   = (df['ret24h'] > ret_th) & (df['adx14'] > adx_th) & df['di_bull']
    down_m = (df['ret24h'] < -ret_th) & (df['adx14'] > adx_th) & df['di_bear']
    up_wr  = (up_m & (df['direction'] == 1)).sum() / up_m.sum() if up_m.sum() > 0 else 0
    dw_wr  = (down_m & (df['direction'] == 0)).sum() / down_m.sum() if down_m.sum() > 0 else 0
    print(f"    Gold 24h UP + ADX>{adx_th}: n={up_m.sum()} WR={up_wr:.2%}")
    print(f"    Gold 24h DOWN + ADX>{adx_th}: n={down_m.sum()} WR={dw_wr:.2%}")
elif best_all['cat'] == 'Composite':
    adx_th = best_all['adx_th']
    rsi_th = best_all['rsi_th']
    bull = (df['adx14'] > adx_th) & df['di_bull'] & (df['rsi14'] > rsi_th) & (df['close'] > df['sma20'])
    bear = (df['adx14'] > adx_th) & df['di_bear'] & (df['rsi14'] < (100-rsi_th)) & (df['close'] < df['sma20'])
    up_wr = (bull & (df['direction'] == 1)).sum() / bull.sum() if bull.sum() > 0 else 0
    dw_wr = (bear & (df['direction'] == 0)).sum() / bear.sum() if bear.sum() > 0 else 0
    print(f"    Gold ADX>{adx_th} RSI>{rsi_th} MA bull: n={bull.sum()} WR={up_wr:.2%}")
    print(f"    Gold ADX>{adx_th} RSI>{rsi_th} MA bear: n={bear.sum()} WR={dw_wr:.2%}")

print()
print("=" * 65)
print("IMPLEMENTACION EN VIVO")
print("=" * 65)
print()
print("  Datos necesarios para cada poll (cada 10 min):")
print("  -> GLD 1h OHLCV (5 dias): RSI(14), ADX(14,14), SMA(20,50), EMA(21,55)")
print("  -> GLD 24h return: pct_change(24)")
print()
print("  Actualizar tradfi_signal_engine.py:")
print("  -> Añadir RSI + ADX computation sobre GLD data")
print("  -> Nueva logica _compute_bias(): incluir ADX confirmation")
print("  -> Boost condicional: gold_24h + ADX = mayor confianza")
print()
print("  Fuente en vivo:")
print("  -> yfinance 1h GLD (delay 15min, OK para señal 24h)")
print("  -> OANDA XAU/USD (upgrade futuro, real-time)")
