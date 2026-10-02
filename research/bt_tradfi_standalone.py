"""
bt_tradfi_standalone.py — Gold como señal INDEPENDIENTE (sin combinación con BB)

Hallazgo clave de bt_tradfi_validation.py:
  - Gold 8h SOLA:                      WR=60.82% Z=4.53** (n=439, 1h)
  - Gold + BB mean-reversion:          WR=51.63% Z=0.40  (n=153) — PEOR
  - BB sola, Gold NEUTRAL:             WR=56.74% Z=4.94** (n=1343)

Conclusión: Gold funciona como señal independiente de BTC 1h dirección,
pero DEGRADA las señales BB de mean-reversion (lógica: si BB dice oversold
pero Gold ha subido 8h, el oversold es parte de una tendencia macro, no un bounce).

Este script backtesteará Gold como señal STANDALONE aplicada a los mercados
BTC UP/DOWN de Polymarket, buscando la ventana de tiempo y parámetros óptimos.

Adicionalmente, testea Gold como NEGATIVO filter para latency_arb:
  - Gap Binance UP + Gold 8h UP: ejecutar (momentum alineado)
  - Gap Binance UP + Gold 8h DOWN: skip (momentum contradice)
  - Estimación de mejora WR en latency_arb (simulado)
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
BE_WR       = ENTRY_PRICE * (1 + FEE)
STAKE       = 8.0
STAKE_GOLD  = 6.0   # stake más conservador para estrategia nueva

START = "2025-10-12"
END   = "2026-04-14"

# ── Cargar BTC 1h y TradFi ────────────────────────────────────────────────────
print("Cargando datos...")
btc15 = pd.read_parquet(r'D:\claude\polybot\research\btc_ohlcv_15m.parquet')
if 'source' in btc15.columns:
    btc15 = btc15[btc15['source'] == 'binance']
btc15 = btc15.sort_values('ts').set_index('ts')
btc15.index = pd.to_datetime(btc15.index, utc=True)

# BTC 1h aggregated
btc1h = pd.DataFrame({
    'close': btc15['close'].resample('1h').last(),
    'volume': btc15['volume'].resample('1h').sum(),
    'vol_ratio': btc15['vol_ratio'].resample('1h').mean(),
    'rsi14': btc15['rsi14'].resample('1h').last(),
})
btc1h['ret'] = btc1h['close'].pct_change()
btc1h['next_ret'] = btc1h['ret'].shift(-1)
btc1h['direction'] = (btc1h['next_ret'] > 0).astype(int)
btc1h['hour_utc'] = btc1h.index.hour
btc1h['dow'] = btc1h.index.dayofweek  # 0=Mon, 6=Sun

# TradFi 1h
print("Descargando TradFi...")
tickers = {'GLD': 'gold', 'QQQ': 'nasdaq', 'DX-Y.NYB': 'dxy', 'TLT': 'bonds'}
for sym, name in tickers.items():
    df = yf.download(sym, start=START, end=END, interval='1h', auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.droplevel(1)
    close = df['Close'].dropna()
    close.index = close.index.tz_localize('UTC') if close.index.tz is None else close.index.tz_convert('UTC')
    btc1h[name] = close.reindex(btc1h.index, method='ffill')

# Retornos TradFi en múltiples ventanas
for name in ['gold', 'nasdaq', 'dxy', 'bonds']:
    for h in [1, 2, 4, 8, 12, 24]:
        btc1h[f'{name}_ret{h}h'] = btc1h[name].pct_change(h)

btc1h = btc1h.dropna(subset=['direction', 'ret', 'gold_ret8h', 'nasdaq_ret4h'])
print(f"Dataset: {len(btc1h)} filas 1h | {btc1h.index[0].date()} -> {btc1h.index[-1].date()}")
print()

# ── Función de reporte ────────────────────────────────────────────────────────
def report(label, sub, stake=STAKE_GOLD, be=BE_WR, verbose=True):
    if len(sub) < 10:
        if verbose:
            print(f"  {label}: n={len(sub)} — insuficiente")
        return None
    wr = sub['direction'].mean()
    n = len(sub)
    z = (wr - 0.5) / (0.5 * 0.5 / n) ** 0.5
    ev_t = (wr - be) * (stake / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    if verbose:
        sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
        print(f"  {label}: n={n} WR={wr:.2%} Z={z:.2f}{sig} EV/trade={ev_t:+.3f} EV/mes={ev_m:+.1f}")
    return {'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t, 'ev_month': ev_m}

# ── PARTE 1: Gold puro, múltiples ventanas ────────────────────────────────────
print("=" * 65)
print("PARTE 1: Gold standalone — ventana óptima")
print("=" * 65)
print("  Señal: cuando Gold sube X% en T horas, predecir BTC UP siguiente hora")
print()

best_gold = []
for h in [1, 2, 4, 6, 8, 12, 16, 24]:
    col = f'gold_ret{h}h'
    if col not in btc1h.columns:
        continue
    for th in [0.002, 0.003, 0.005, 0.008, 0.010]:
        up   = btc1h[(btc1h[col] >  th) & (btc1h['direction'] == 1)]
        down = btc1h[(btc1h[col] < -th) & (btc1h['direction'] == 0)]
        combo = pd.concat([up, down])
        r = report(f"Gold {h}h>={th:.1%}", combo, verbose=False)
        if r:
            best_gold.append({'h': h, 'th': th, 'col': col, **r})

gold_df = pd.DataFrame(best_gold).sort_values('z', ascending=False)
print("  Top 10 combinaciones Gold puro:")
print(f"  {'Ventana':8s} {'Threshold':10s} {'n':>5} {'WR':>7} {'Z':>6} {'EV/mes':>8}")
print("  " + "-" * 50)
for _, row in gold_df.head(10).iterrows():
    sig = '**' if row['z'] >= 1.96 else ('*' if row['z'] >= 1.645 else ' ')
    print(f"  Gold {int(row['h']):2d}h  {row['th']:9.1%}  {int(row['n']):>5} "
          f"{row['wr']:>7.2%} {row['z']:>6.2f}{sig} {row['ev_month']:>+8.1f}")
print()

# ── PARTE 2: Gold + horario US ────────────────────────────────────────────────
print("=" * 65)
print("PARTE 2: Gold puro filtrado por horario US vs no-US")
print("=" * 65)
us_hours = range(14, 21)  # 14-20 UTC = 9:30-16:00 ET
btc_us  = btc1h[btc1h['hour_utc'].isin(us_hours)]
btc_nus = btc1h[~btc1h['hour_utc'].isin(us_hours)]

# Mejor gold de parte 1
best_row = gold_df.iloc[0]
best_h, best_th = int(best_row['h']), best_row['th']
best_col = f'gold_ret{best_h}h'

for label, subset in [("US hours (14-20 UTC)", btc_us), ("Fuera US hours", btc_nus), ("Todos", btc1h)]:
    up   = subset[(subset[best_col] >  best_th) & (subset['direction'] == 1)]
    down = subset[(subset[best_col] < -best_th) & (subset['direction'] == 0)]
    combo = pd.concat([up, down])
    report(f"Gold {best_h}h>={best_th:.1%} — {label}", combo)
print()

# ── PARTE 3: Gold como filtro para latency_arb simulado ──────────────────────
print("=" * 65)
print("PARTE 3: Gold como filtro para latency_arb (simulado)")
print("=" * 65)
print()
print("  latency_arb detecta gaps Binance vs oracle en periodos 5-min.")
print("  Simulamos con BTC 1h momentum como proxy del gap signal:")
print("  - Momentum 1h > 0.3% -> señal UP latency_arb")
print("  - Momentum 1h < -0.3% -> señal DOWN latency_arb")
print("  (el momentum de Binance a 1h es proxy del gap de 5s en latency_arb)")
print()

# Simulacion latency_arb: BTC momentum 1h
btc1h['mom_sig'] = ''
btc1h.loc[btc1h['ret'] > 0.003, 'mom_sig'] = 'UP'
btc1h.loc[btc1h['ret'] < -0.003, 'mom_sig'] = 'DOWN'

mom_valid = btc1h[btc1h['mom_sig'].isin(['UP', 'DOWN'])].copy()
# Corrección de dirección: cuando el CLOB compra en dip, WR es dirección CONTRARIA del momento
# latency_arb entra EN DIRECCIÓN del gap (momento)
mom_valid['arb_win'] = (
    ((mom_valid['mom_sig'] == 'UP') & (mom_valid['direction'] == 1)) |
    ((mom_valid['mom_sig'] == 'DOWN') & (mom_valid['direction'] == 0))
)

print(f"  Señales latency_arb simuladas: {len(mom_valid)}")

def report_arb(label, sub, be=BE_WR, stake=STAKE):
    if len(sub) < 10:
        print(f"  {label}: n={len(sub)} — insuficiente")
        return None
    wr = sub['arb_win'].mean()
    n = len(sub)
    z = (wr - 0.5) / (0.5 * 0.5 / n) ** 0.5
    ev_t = (wr - be) * (stake / ENTRY_PRICE)
    ev_m = ev_t * (n / 6)
    sig = '**' if abs(z) >= 1.96 else ('*' if abs(z) >= 1.645 else '')
    print(f"  {label}: n={n} WR={wr:.2%} Z={z:.2f}{sig} EV/trade={ev_t:+.3f} EV/mes={ev_m:+.1f}")
    return {'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_t}

report_arb("Arb simulado — SIN filtro Gold", mom_valid)

# Con filtro Gold: solo ejecutar cuando Gold confirma dirección del gap
gold_confirms_arb = mom_valid[
    ((mom_valid['mom_sig'] == 'UP')   & (mom_valid[best_col] >  best_th)) |
    ((mom_valid['mom_sig'] == 'DOWN') & (mom_valid[best_col] < -best_th))
]
gold_neutral_arb = mom_valid[mom_valid[best_col].abs() < best_th]
gold_contradicts_arb = mom_valid[
    ((mom_valid['mom_sig'] == 'UP')   & (mom_valid[best_col] < -best_th)) |
    ((mom_valid['mom_sig'] == 'DOWN') & (mom_valid[best_col] >  best_th))
]

report_arb(f"Arb + Gold {best_h}h confirma", gold_confirms_arb)
report_arb(f"Arb + Gold neutral", gold_neutral_arb)
report_arb(f"Arb + Gold contradice", gold_contradicts_arb)
print()

# ── PARTE 4: Comparación regimes ──────────────────────────────────────────────
print("=" * 65)
print("PARTE 4: Análisis de régimen macro (Gold + Bonds correlation)")
print("=" * 65)
# Cuando Gold y Bonds suben juntos: risk-off general
# Cuando Gold sube y Bonds bajan: stagflation/inflation hedge
# Cuando ambos caen: liquidity crisis
btc1h['gold_dir_8h'] = (btc1h['gold_ret8h'] > 0).astype(int)
btc1h['bonds_dir_8h'] = (btc1h['bonds_ret8h'] > 0).astype(int)

for g_up, b_up, label in [
    (1, 1, "Risk-OFF: Gold UP + Bonds UP"),
    (1, 0, "Inflacion: Gold UP + Bonds DOWN"),
    (0, 1, "Deflacion: Gold DOWN + Bonds UP"),
    (0, 0, "Risk-ON: Gold DOWN + Bonds DOWN"),
]:
    subset = btc1h[(btc1h['gold_dir_8h'] == g_up) & (btc1h['bonds_dir_8h'] == b_up)]
    report(f"  Regimen {label}", subset, stake=STAKE, verbose=True)
print()

# ── RESUMEN FINAL ─────────────────────────────────────────────────────────────
print("=" * 65)
print("CONCLUSIONES Y RECOMENDACIONES")
print("=" * 65)
print()

top_gold = gold_df.iloc[0]
print(f"  [1] MEJOR SEÑAL GOLD STANDALONE:")
print(f"      Gold {int(top_gold['h'])}h >= {top_gold['th']:.1%}: WR={top_gold['wr']:.2%} Z={top_gold['z']:.2f}** n={int(top_gold['n'])}")
print()

# Compara arb con y sin filtro
arb_base = report_arb("  Arb sin filtro", mom_valid, be=BE_WR) if len(mom_valid) > 10 else None
arb_gold = report_arb("  Arb + Gold confirmando", gold_confirms_arb, be=BE_WR) if len(gold_confirms_arb) > 10 else None

if arb_base and arb_gold and arb_gold['wr'] > arb_base['wr']:
    print(f"  [2] FILTRO GOLD MEJORA LATENCY_ARB:")
    print(f"      WR mejora de {arb_base['wr']:.2%} -> {arb_gold['wr']:.2%} (+{arb_gold['wr']-arb_base['wr']:.2%})")
    print(f"      Reduce trades a {len(gold_confirms_arb)/len(mom_valid):.1%}, pero WR compensa")
elif arb_base and arb_gold:
    print(f"  [2] FILTRO GOLD NO MEJORA ARB: {arb_base['wr']:.2%} -> {arb_gold['wr']:.2%}")
    print(f"      Usar Gold como señal STANDALONE en lugar de filtro")

print()
print("  [3] IMPLEMENTACIÓN ÓPTIMA:")
print()
print("  A. tradfi_signal_engine.py (CREADO) — monitoreo continuo de GLD/QQQ/DXY")
print()
print("  B. Para latency_arb.py (momentun, no mean-reversion):")
print("     -> integrar como confirmation boost: p_true += bias.boost cuando Gold confirma")
print()
print("  C. Para auto_eth/auto_sol (mean-reversion BB):")
print("     -> NO aplicar Gold como filtro (empeora WR)")
print("     -> USAR como anti-filtro: skip cuando |gold_ret8h| > 1% y confirma dir técnica")
print()
print("  D. Estrategia STANDALONE (nueva, isolada):")
print(f"     -> 'auto_gold_btc.py': usar Gold {int(top_gold['h'])}h>={top_gold['th']:.1%}")
print(f"     -> Entra en mercados BTC UP/DOWN cuando Gold señal es activa")
print(f"     -> Budget separado: $20-25 USDC")
print(f"     -> ~{int(top_gold['n'])//6}/mes trades, WR={top_gold['wr']:.2%}, EV/mes={top_gold['ev_month']:+.1f}")
