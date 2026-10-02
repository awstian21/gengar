"""
bt_tradfi_validation.py — Validación del edge Gold 8h como filtro de dirección

Pregunta: cuando usamos Gold 8h momentum como FILTRO sobre señales BTC técnicas
(BB + StochRSI, mismo setup que auto_eth/auto_sol), ¿mejora el WR significativamente?

Compara:
  A. BTC señal técnica sola (BB oversold + StochRSI)
  B. BTC señal técnica + Gold 8h confirma misma dirección
  C. BTC señal técnica + NQ+DXY 4h confirma

También testa: ¿cuál es el trade count y WR por día de semana y hora UTC?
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

# ETH v1.7 / auto_btc parameters (replicated from auto modules)
BB_STD      = 1.5
OS          = 35   # StochRSI oversold
OB          = 65   # StochRSI overbought
VOL_MULT    = 1.05

GOLD_8H_THRESHOLD = 0.005    # 0.5% validado en backtest
NQ_4H_THRESHOLD   = 0.005
DXY_4H_THRESHOLD  = 0.001

# ── Cargar BTC 15m ────────────────────────────────────────────────────────────
print("Cargando BTC 15m parquet...")
btc = pd.read_parquet(r'D:\claude\polybot\research\btc_ohlcv_15m.parquet')
if 'source' in btc.columns:
    btc = btc[btc['source'] == 'binance']
btc = btc.sort_values('ts').reset_index(drop=True)
btc['ts'] = pd.to_datetime(btc['ts'], utc=True)
print(f"  {len(btc)} filas | {btc['ts'].iloc[0].date()} -> {btc['ts'].iloc[-1].date()}")

# ── Descargar TradFi 1h ───────────────────────────────────────────────────────
print("Descargando TradFi 1h...")
tickers = {'GLD': 'gold', 'QQQ': 'nasdaq', 'DX-Y.NYB': 'dxy'}
tradfi_1h = {}
for sym, name in tickers.items():
    df = yf.download(sym, start='2025-10-12', end='2026-04-14', interval='1h',
                     auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.droplevel(1)
    close = df['Close'].dropna()
    close.index = close.index.tz_localize('UTC') if close.index.tz is None else close.index.tz_convert('UTC')
    tradfi_1h[name] = close
    print(f"  {name}: {len(close)} filas 1h")

# ── Calcular señales TradFi (retorno rolling) ─────────────────────────────────
print("Calculando señales TradFi...")
# Resample TradFi a 15m (forward fill) para merge con BTC
btc_idx = btc.set_index('ts').index
for name, series in tradfi_1h.items():
    # Forward-fill a 15m
    series_15m = series.reindex(btc_idx, method='ffill')
    # Retorno sobre N horas = N*4 candles de 15m
    btc[f'{name}_ret4h']  = series_15m.pct_change(4 * 4).values    # 4h = 16 candles 15m
    btc[f'{name}_ret8h']  = series_15m.pct_change(8 * 4).values    # 8h = 32 candles 15m

# ── Señales técnicas BTC (BB + StochRSI como auto_eth/auto_sol) ───────────────
print("Generando señales tecnicas BTC...")
n = len(btc)
close = btc['close'].values

# BB custom (BB_STD=1.5)
bb_upper = np.full(n, np.nan)
bb_lower = np.full(n, np.nan)
for i in range(19, n):
    w = close[i-19:i+1]
    m = w.mean()
    s = w.std(ddof=1)
    bb_upper[i] = m + BB_STD * s
    bb_lower[i] = m - BB_STD * s

btc['bb_upper_c'] = bb_upper
btc['bb_lower_c'] = bb_lower

# Outcome: next candle direction
btc['next_close'] = btc['close'].shift(-1)
btc['direction']  = (btc['next_close'] > btc['close']).astype(int)

# Filtros base (horario + vol + ATR) — simplificados para análisis
btc['hour_utc'] = btc['ts'].dt.hour
EXCL_HOURS = {22, 1, 19, 3, 13, 16}

# ── Señales BB + StochRSI ─────────────────────────────────────────────────────
up_bb    = btc['close'] < btc['bb_lower_c']
down_bb  = btc['close'] > btc['bb_upper_c']
up_stoch = btc['stochrsi_k'] < OS
down_stoch = btc['stochrsi_k'] > OB
vol_ok   = btc['vol_ratio'] >= VOL_MULT
hour_ok  = ~btc['hour_utc'].isin(EXCL_HOURS)

up_sig   = up_bb & up_stoch & vol_ok & hour_ok
down_sig = down_bb & down_stoch & vol_ok & hour_ok
sig_any  = up_sig | down_sig
sig_clean = sig_any & ~(up_sig & down_sig)

# Dirección técnica
btc['tech_dir'] = 'NONE'
btc.loc[up_sig, 'tech_dir'] = 'UP'
btc.loc[down_sig & ~up_sig, 'tech_dir'] = 'DOWN'

# Señal correcta = dirección técnica == dirección del precio siguiente
btc['tech_win'] = (
    ((btc['tech_dir'] == 'UP') & (btc['direction'] == 1)) |
    ((btc['tech_dir'] == 'DOWN') & (btc['direction'] == 0))
)

# ── Filtros TradFi ────────────────────────────────────────────────────────────
# Gold 8h confirma misma dirección que señal técnica
def gold_confirms(row):
    if pd.isna(row['gold_ret8h']):
        return False
    if row['tech_dir'] == 'UP':
        return row['gold_ret8h'] > GOLD_8H_THRESHOLD    # gold sube -> BTC UP (POS corr)
    elif row['tech_dir'] == 'DOWN':
        return row['gold_ret8h'] < -GOLD_8H_THRESHOLD
    return False

def nq_dxy_confirms(row):
    if pd.isna(row['nasdaq_ret4h']) or pd.isna(row['dxy_ret4h']):
        return False
    if row['tech_dir'] == 'UP':
        return row['nasdaq_ret4h'] > NQ_4H_THRESHOLD and row['dxy_ret4h'] < -DXY_4H_THRESHOLD
    elif row['tech_dir'] == 'DOWN':
        return row['nasdaq_ret4h'] < -NQ_4H_THRESHOLD and row['dxy_ret4h'] > DXY_4H_THRESHOLD
    return False

print("  Calculando confirmaciones TradFi (puede tardar ~30s)...")
signals_df = btc[sig_clean & btc['tech_dir'].isin(['UP', 'DOWN'])].copy()
signals_df = signals_df.dropna(subset=['next_close', 'direction'])

signals_df['gold_ok']  = signals_df.apply(gold_confirms, axis=1)
signals_df['nq_dxy_ok'] = signals_df.apply(nq_dxy_confirms, axis=1)

print(f"  Total senales tecnicas validas: {len(signals_df)}")
print()

# ── Reporte ───────────────────────────────────────────────────────────────────
def report(label, df, stake=STAKE, be=BE_WR):
    if len(df) < 5:
        print(f"  {label}: n={len(df)} — insuficiente")
        return
    wr = df['tech_win'].mean()
    n  = len(df)
    z  = (wr - 0.5) / ((0.5 * 0.5 / n) ** 0.5)
    margin = wr - be
    ev_t = margin * (stake / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else ' ')
    wins = df['tech_win'].sum()
    up_n = (df['tech_dir'] == 'UP').sum()
    down_n = (df['tech_dir'] == 'DOWN').sum()
    up_wr = df[df['tech_dir'] == 'UP']['tech_win'].mean() if up_n > 0 else float('nan')
    down_wr = df[df['tech_dir'] == 'DOWN']['tech_win'].mean() if down_n > 0 else float('nan')
    print(f"  {label}:")
    print(f"    n={n} (W={wins}) | WR={wr:.2%} | Z={z:.2f}{sig} | margin={margin:+.2%}")
    print(f"    EV/trade={ev_t:+.3f} | EV/mes~{ev_m:+.1f} | stake=${stake}")
    print(f"    UP: n={up_n} WR={up_wr:.2%} | DOWN: n={down_n} WR={down_wr:.2%}")
    print()

print("=" * 65)
print("VALIDACION: Señal técnica BTC + Filtros TradFi")
print("=" * 65)
print(f"  Break-even WR: {BE_WR:.2%}")
print()

report("A. Técnica sola (BB+StochRSI+Vol)", signals_df)
report("B. Técnica + Gold 8h confirma",     signals_df[signals_df['gold_ok']])
report("C. Técnica + NQ+DXY 4h confirma",   signals_df[signals_df['nq_dxy_ok']])
report("D. Técnica + Gold ó NQ+DXY",        signals_df[signals_df['gold_ok'] | signals_df['nq_dxy_ok']])
report("E. Técnica + Gold AND NQ+DXY",      signals_df[signals_df['gold_ok'] & signals_df['nq_dxy_ok']])
report("F. Técnica + Gold contradice (skip)", signals_df[~signals_df['gold_ok'] & signals_df['gold_ret8h'].notna()])

# ── Análisis de impacto del filtro ────────────────────────────────────────────
print("=" * 65)
print("ANÁLISIS DE IMPACTO DEL FILTRO GOLD 8h")
print("=" * 65)
total = len(signals_df)
gold_ok_n = signals_df['gold_ok'].sum()
gold_skip_n = total - gold_ok_n
print(f"  Total señales técnicas: {total}")
print(f"  Gold confirma: {gold_ok_n} ({gold_ok_n/total:.1%}) — EJECUTAR")
print(f"  Gold no confirma/neutral: {gold_skip_n} ({gold_skip_n/total:.1%}) — EVALUAR SKIP")
print()

# ¿Cuándo Gold no confirma, qué WR tiene la señal técnica?
gold_neutral = signals_df[signals_df['gold_ret8h'].abs() < GOLD_8H_THRESHOLD]
gold_contradicts = signals_df[
    (signals_df['gold_ret8h'] > GOLD_8H_THRESHOLD) & (signals_df['tech_dir'] == 'DOWN') |
    (signals_df['gold_ret8h'] < -GOLD_8H_THRESHOLD) & (signals_df['tech_dir'] == 'UP')
]
report("  Gold neutral (sin señal clara)", gold_neutral)
report("  Gold contradice dirección", gold_contradicts)

# ── Análisis por hora y día ────────────────────────────────────────────────────
print("=" * 65)
print("ANÁLISIS POR HORA UTC (mejores y peores)")
print("=" * 65)
hour_stats = signals_df.groupby('hour_utc').agg(
    n=('tech_win', 'count'),
    wr=('tech_win', 'mean'),
).reset_index()
hour_stats['z'] = (hour_stats['wr'] - 0.5) / ((0.5 * 0.5 / hour_stats['n']) ** 0.5)
hour_stats = hour_stats[hour_stats['n'] >= 5].sort_values('wr', ascending=False)

print("  Top 5 horas (mayor WR):")
for _, row in hour_stats.head(5).iterrows():
    print(f"    {int(row['hour_utc']):02d}:00 UTC: n={int(row['n'])} WR={row['wr']:.2%} Z={row['z']:.2f}")

print("  Bottom 5 horas (peor WR):")
for _, row in hour_stats.tail(5).iterrows():
    print(f"    {int(row['hour_utc']):02d}:00 UTC: n={int(row['n'])} WR={row['wr']:.2%} Z={row['z']:.2f}")
print()

# ── Resumen de implementación ──────────────────────────────────────────────────
print("=" * 65)
print("PLAN DE IMPLEMENTACIÓN")
print("=" * 65)

base = signals_df
gold_filtered = signals_df[signals_df['gold_ok']]
base_wr = base['tech_win'].mean() if len(base) > 0 else 0
gold_wr = gold_filtered['tech_win'].mean() if len(gold_filtered) > 0 else 0

print(f"  Señal técnica sola:      WR={base_wr:.2%} ({len(base)} trades/6mo = {len(base)/6:.0f}/mes)")
print(f"  + Gold 8h filter:        WR={gold_wr:.2%} ({len(gold_filtered)} trades/6mo = {len(gold_filtered)/6:.0f}/mes)")
print()

improvement = gold_wr - base_wr
if improvement > 0.01:
    print(f"  MEJORA: +{improvement:.2%} en WR con filtro Gold")
    print(f"  El filtro reduce trades a {len(gold_filtered)/len(base):.1%} del total")
    ev_base = (base_wr - BE_WR) * (STAKE / ENTRY_PRICE) * (len(base) / 6)
    ev_gold = (gold_wr - BE_WR) * (STAKE / ENTRY_PRICE) * (len(gold_filtered) / 6)
    print(f"  EV mensual sin filtro:   ${ev_base:+.1f}/mes")
    print(f"  EV mensual con filtro:   ${ev_gold:+.1f}/mes")
    if ev_gold > ev_base:
        print(f"  -> Filtro MEJORA EV neto a pesar de reducir volumen")
    else:
        print(f"  -> Filtro REDUCE EV neto (WR sube pero trades caen demasiado)")
else:
    print(f"  MEJORA MARGINAL: +{improvement:.2%} — filtro no cambia mucho la ecuación")

print()
print("  FUENTE DE DATOS EN VIVO:")
print("  1. yfinance polling cada 10min (gratis, delay 15min OK para 8h signal)")
print("  2. OANDA WebSocket XAU/USD — latencia real, mejor para live trading")
print("     GET https://api-fxtrade.oanda.com/v3/accounts (requiere cuenta gratis)")
print("  3. Databento CME GC (Gold futures) — más preciso, costo ~$50/mes")
print()
print("  INTEGRACIÓN RECOMENDADA:")
print("  - tradfi_signal_engine.py ya creado (engine/modules/)")
print("  - Import: from engine.modules.tradfi_signal_engine import tradfi_engine")
print("  - En latency_arb._eval(): bias = tradfi_engine.get_bias(asset)")
print("    if bias.confirms(direction): p_true += bias.boost")
print("  - En auto_btc: usar como gate adicional (requiere Gold confirmar)")
