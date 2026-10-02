"""
bt_tradfi_oracle_arb.py — Backtest: TradFi Cross-Asset Oracle Lag Arbitrage

Hipotesis central:
  Los movimientos de activos TradFi (NASDAQ/Gold/Oil/DXY) PRECEDEN los movimientos
  de BTC/ETH en Polymarket, porque:
  (a) El mercado cripto tarda 5-60 minutos en absorber shocks macro
  (b) Los mercados UP/DOWN de Polymarket tardan aun mas (oracle lag + liquidez fina)

  Usar TradFi como FILTRO de confirmacion sobre las seniales existentes de latency_arb
  para mejorar WR de ~53% -> 58%+.

Estrategias testeadas:
  1. BASELINE: BTC 1h puro (random ~50%)
  2. NASDAQ-BTC: cuando NQ_ret > threshold en misma hora -> predecir BTC direccion
  3. GOLD-BTC: gold como contra-indicador (risk-off)
  4. DXY-BTC: dollar inverse correlation
  5. MULTI-TF: combinacion de seniales TradFi multi-temporales
  6. US_HOURS: filtro por horario (9:30-16:00 ET, correlacion maxima)
  7. MOMENTUM-REGIME: solo operar cuando ambos activos tienen momentum > umbral

Datos TradFi: yfinance 1h (QQQ, GLD, USO, DXY) — Oct 2025 a Apr 2026
Datos BTC: parquet 15m (Binance) — agregado a 1h

Break-even WR con fee 2%: BE = entry_price * 1.02
  Para precio tipico de entrada $0.52: BE = 53.0%
  Para precio tipico de entrada $0.55: BE = 56.1%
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

# ── Config ────────────────────────────────────────────────────────────────────
ENTRY_PRICE   = 0.55    # ask tipico en Polymarket UP/DOWN
FEE           = 0.02    # 2% taker fee
BE_WR         = ENTRY_PRICE * (1 + FEE)   # 0.561

STAKE         = 8.0     # USDC por trade
MIN_Z         = 1.96    # z-score minimo para validacion estadistica

# Fechas alineadas con el parquet BTC
START         = "2025-10-12"
END           = "2026-04-14"

# ── Load BTC 15m, aggregate to 1h ─────────────────────────────────────────────
print("Cargando BTC 15m parquet...")
btc15 = pd.read_parquet(r'D:\claude\polybot\research\btc_ohlcv_15m.parquet')
if 'source' in btc15.columns:
    btc15 = btc15[btc15['source'] == 'binance']
btc15 = btc15.sort_values('ts').reset_index(drop=True)

# Convertir ts a datetime con timezone UTC
btc15['ts'] = pd.to_datetime(btc15['ts'], utc=True)
btc15 = btc15.set_index('ts')

# Agregar a 1h: usar cierre de cada hora
btc1h = btc15['close'].resample('1h').last().dropna()
btc1h_open = btc15['open'].resample('1h').first().dropna()
btc1h_vol = btc15['volume'].resample('1h').sum().dropna()

# Datos de 1h en DataFrame
btc = pd.DataFrame({
    'close': btc1h,
    'open': btc1h_open,
    'volume': btc1h_vol,
})
btc['ret'] = btc['close'].pct_change()
btc['next_ret'] = btc['ret'].shift(-1)
btc['direction'] = (btc['next_ret'] > 0).astype(int)  # 1=UP, 0=DOWN

print(f"  BTC 1h: {len(btc)} filas | {btc.index[0].date()} -> {btc.index[-1].date()}")
print()

# ── Load TradFi 1h data ────────────────────────────────────────────────────────
print("Descargando datos TradFi via yfinance...")
tickers = {
    'QQQ':       'nasdaq',     # NASDAQ proxy (QQQ ETF)
    'GLD':       'gold',       # Gold (GLD ETF)
    'USO':       'oil',        # WTI Oil proxy (USO ETF)
    'DX-Y.NYB':  'dxy',        # US Dollar Index
    'TLT':       'bonds',      # 20yr Treasuries (risk barometer)
}

tradfi = {}
for sym, name in tickers.items():
    try:
        df = yf.download(sym, start=START, end=END, interval='1h',
                         auto_adjust=True, progress=False)
        if len(df) > 0:
            # yfinance returns MultiIndex columns when downloading single ticker
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            close = df['Close'].copy()
            close.index = close.index.tz_localize('UTC') if close.index.tz is None else close.index.tz_convert('UTC')
            tradfi[name] = close
            print(f"  {name:7s} ({sym}): {len(close)} filas")
        else:
            print(f"  {name:7s} ({sym}): 0 filas — skip")
    except Exception as e:
        print(f"  {name:7s} ({sym}): ERROR {e}")
print()

# ── Merge all on BTC index ─────────────────────────────────────────────────────
# Forward-fill TradFi (mercados cerrados en fines de semana)
for name, series in tradfi.items():
    btc[name] = series.reindex(btc.index, method='ffill')

# Calcular retornos TradFi 1h
for name in tradfi.keys():
    btc[f'{name}_ret']  = btc[name].pct_change()
    btc[f'{name}_ret4'] = btc[name].pct_change(4)   # retorno 4h
    btc[f'{name}_ret8'] = btc[name].pct_change(8)   # retorno 8h (dia)

# Alinear con horario US (9:30-16:00 ET = 13:30-20:00 UTC)
btc['hour_utc'] = btc.index.hour
btc['is_us_hours'] = btc['hour_utc'].isin(range(14, 21))  # 14-20 UTC = 9:30-16:00 ET

# Eliminar filas sin datos completos
btc_full = btc.dropna(subset=['direction', 'ret', 'nasdaq_ret', 'gold_ret', 'dxy_ret']).copy()
print(f"Dataset completo (post-merge): {len(btc_full)} filas")
print(f"  Periodo: {btc_full.index[0].date()} -> {btc_full.index[-1].date()}")
print(f"  US hours: {btc_full['is_us_hours'].sum()} filas ({btc_full['is_us_hours'].mean():.1%})")
print()

# ── Analisis de correlacion ───────────────────────────────────────────────────
print("=" * 65)
print("CORRELACIONES TradFi -> BTC (siguiente hora)")
print("=" * 65)

def correlation_analysis(df, tradfi_col, btc_next_col='next_ret'):
    """Correlacion de Pearson y Spearman entre signal TradFi y BTC siguiente."""
    clean = df[[tradfi_col, btc_next_col]].dropna()
    if len(clean) < 20:
        return {}
    pearson_r, pearson_p = stats.pearsonr(clean[tradfi_col], clean[btc_next_col])
    spearman_r, spearman_p = stats.spearmanr(clean[tradfi_col], clean[btc_next_col])
    return {
        'n': len(clean),
        'pearson_r': pearson_r, 'pearson_p': pearson_p,
        'spearman_r': spearman_r, 'spearman_p': spearman_p,
    }

for name in tradfi.keys():
    for lag in ['_ret', '_ret4', '_ret8']:
        col = f'{name}{lag}'
        if col not in btc_full.columns:
            continue
        res = correlation_analysis(btc_full, col)
        if not res:
            continue
        sig_mark = '*' if res['pearson_p'] < 0.05 else ' '
        lag_label = {'_ret': '1h', '_ret4': '4h', '_ret8': '8h'}[lag]
        print(f"  {name:7s} {lag_label}: r={res['pearson_r']:+.3f} (p={res['pearson_p']:.3f}{sig_mark}) | "
              f"spearman={res['spearman_r']:+.3f} | n={res['n']}")
print()

# ── Funcion de reporte de estrategia ──────────────────────────────────────────
def report_strategy(label, subset, stake=STAKE, be=BE_WR, verbose=True):
    """Evalua WR, Z-score, EV de un subconjunto de trades."""
    if len(subset) < 10:
        if verbose:
            print(f"  {label}: n={len(subset)} — insuficiente")
        return None
    wr = subset['direction'].mean()
    n  = len(subset)
    se = (0.5 * 0.5 / n) ** 0.5
    z  = (wr - 0.5) / se
    margin = wr - be
    ev_trade = margin * (stake / ENTRY_PRICE)
    ev_month_est = ev_trade * (n / 6)  # 6 meses de datos
    wins = subset['direction'].sum()

    if verbose:
        sig = '**' if abs(z) >= MIN_Z else ('*' if abs(z) >= 1.645 else '')
        print(f"  {label}:")
        print(f"    n={n} (W={wins} L={n-wins}) | WR={wr:.2%} | margin={margin:+.2%} sobre BE={be:.2%}")
        print(f"    Z={z:.2f}{sig} | EV/trade={ev_trade:+.3f} | EV/mes~{ev_month_est:+.1f}")
    return {'wr': wr, 'z': z, 'n': n, 'ev_trade': ev_trade, 'ev_month': ev_month_est}

# ── BASELINE: BTC sin filtro ──────────────────────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 1: BASELINE (BTC 1h sin filtro)")
print("=" * 65)
report_strategy("BTC 1h puro (todos)", btc_full)
report_strategy("BTC 1h puro — US hours", btc_full[btc_full['is_us_hours']])
report_strategy("BTC 1h puro — fuera US hours", btc_full[~btc_full['is_us_hours']])
print()

# ── ESTRATEGIA 2: NASDAQ momentum filter ──────────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 2: NASDAQ-BTC Momentum Alignment")
print("=" * 65)
print("  Logica: cuando NQ sube X%, predecir BTC UP en siguiente hora")
print("          cuando NQ baja X%, predecir BTC DOWN en siguiente hora")
print()

results_nasdaq = []
for threshold in [0.002, 0.003, 0.005, 0.008, 0.010, 0.015]:
    for lookback in ['nasdaq_ret', 'nasdaq_ret4', 'nasdaq_ret8']:
        # Filtrar: solo cuando NQ tuvo movimiento fuerte
        strong_up   = btc_full[(btc_full[lookback] >  threshold) & (btc_full['direction'] == 1)]
        strong_down = btc_full[(btc_full[lookback] < -threshold) & (btc_full['direction'] == 0)]
        aligned = pd.concat([strong_up, strong_down])

        res = report_strategy(
            f"NQ {lookback.replace('nasdaq_ret','').replace('_','')+'1h' if lookback=='nasdaq_ret' else lookback.replace('nasdaq_ret','NQ_')} >= {threshold:.1%}",
            aligned, verbose=False
        )
        if res:
            results_nasdaq.append({
                'signal': f"NQ {lookback} >= {threshold:.1%}",
                'threshold': threshold,
                'lookback': lookback,
                **res
            })

# Mostrar top 5 por z-score
df_res = pd.DataFrame(results_nasdaq).sort_values('z', ascending=False)
print("  Top 5 combinaciones por Z-score:")
for _, row in df_res.head(5).iterrows():
    sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else '')
    print(f"    {row['signal']:40s}: n={row['n']:4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig} EV/trade={row['ev_trade']:+.3f}")
print()

# Mejor configuracion NASDAQ
best_nq = df_res.iloc[0] if len(df_res) > 0 else None
if best_nq is not None:
    print(f"  MEJOR NQ: {best_nq['signal']} -> WR={best_nq['wr']:.2%} Z={best_nq['z']:.2f}")
    print()

# ── ESTRATEGIA 3: GOLD como contra-indicador ──────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 3: GOLD como Contra-Indicador (Risk-Off)")
print("=" * 65)
print("  Logica: cuando Gold sube, BTC tiende a ser risk-off (DOWN)")
print("          cuando Gold baja, BTC tiende a ser risk-on (UP)")
print()

results_gold = []
for threshold in [0.001, 0.002, 0.003, 0.005, 0.008]:
    for lookback in ['gold_ret', 'gold_ret4', 'gold_ret8']:
        # Gold sube -> predecir BTC DOWN (correlacion inversa)
        gold_up_btc_down = btc_full[(btc_full[lookback] >  threshold) & (btc_full['direction'] == 0)]
        gold_down_btc_up = btc_full[(btc_full[lookback] < -threshold) & (btc_full['direction'] == 1)]
        anti_corr = pd.concat([gold_up_btc_down, gold_down_btc_up])

        # Gold sube -> predecir BTC UP (correlacion positiva)
        gold_up_btc_up = btc_full[(btc_full[lookback] > threshold) & (btc_full['direction'] == 1)]
        gold_down_btc_down = btc_full[(btc_full[lookback] < -threshold) & (btc_full['direction'] == 0)]
        pos_corr = pd.concat([gold_up_btc_up, gold_down_btc_down])

        for mode, subset in [('ANTI', anti_corr), ('POS', pos_corr)]:
            res = report_strategy(
                f"Gold {lookback.replace('gold_ret','').replace('_','')+'1h' if lookback=='gold_ret' else lookback.replace('gold_ret','GOLD_')} {mode} >= {threshold:.1%}",
                subset, verbose=False
            )
            if res:
                results_gold.append({'signal': f"Gold {lookback} {mode} {threshold:.1%}", **res})

df_gold = pd.DataFrame(results_gold).sort_values('z', ascending=False)
print("  Top 5 combinaciones Gold:")
for _, row in df_gold.head(5).iterrows():
    sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else '')
    print(f"    {row['signal']:45s}: n={row['n']:4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── ESTRATEGIA 4: DXY como contra-indicador ───────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 4: DXY Inverse (Dollar sube -> BTC baja)")
print("=" * 65)

results_dxy = []
for threshold in [0.001, 0.002, 0.003, 0.005]:
    for lookback in ['dxy_ret', 'dxy_ret4', 'dxy_ret8']:
        # DXY sube -> BTC DOWN (correlacion inversa)
        dxy_up_btc_down = btc_full[(btc_full[lookback] >  threshold) & (btc_full['direction'] == 0)]
        dxy_down_btc_up = btc_full[(btc_full[lookback] < -threshold) & (btc_full['direction'] == 1)]
        anti_dxy = pd.concat([dxy_up_btc_down, dxy_down_btc_up])

        res = report_strategy(f"DXY {lookback} ANTI {threshold:.1%}", anti_dxy, verbose=False)
        if res:
            results_dxy.append({'signal': f"DXY {lookback} ANTI {threshold:.1%}", **res})

df_dxy = pd.DataFrame(results_dxy).sort_values('z', ascending=False)
print("  Top 5 combinaciones DXY:")
for _, row in df_dxy.head(5).iterrows():
    sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else '')
    print(f"    {row['signal']:40s}: n={row['n']:4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── ESTRATEGIA 5: Combinacion multi-activo ────────────────────────────────────
print("=" * 65)
print("ESTRATEGIA 5: TradFi Multi-Asset Confirmation")
print("=" * 65)
print("  Logica: NQ sube + DXY baja -> fuerte senal BTC UP")
print("          NQ baja + DXY sube -> fuerte senal BTC DOWN")
print()

results_multi = []

for nq_th in [0.002, 0.005, 0.008]:
    for dxy_th in [0.001, 0.002, 0.003]:
        for nq_lb, dxy_lb in [('nasdaq_ret', 'dxy_ret'), ('nasdaq_ret4', 'dxy_ret4')]:
            # NQ UP + DXY DOWN -> BTC UP
            combo_up = btc_full[
                (btc_full[nq_lb] > nq_th) &
                (btc_full[dxy_lb] < -dxy_th) &
                (btc_full['direction'] == 1)
            ]
            # NQ DOWN + DXY UP -> BTC DOWN
            combo_down = btc_full[
                (btc_full[nq_lb] < -nq_th) &
                (btc_full[dxy_lb] > dxy_th) &
                (btc_full['direction'] == 0)
            ]
            combo = pd.concat([combo_up, combo_down])

            res = report_strategy(
                f"NQ+DXY nq={nq_th:.1%} dxy={dxy_th:.1%} lb={nq_lb.replace('nasdaq_ret','')}",
                combo, verbose=False
            )
            if res:
                results_multi.append({'signal': f"NQ+DXY nq={nq_th:.1%} dxy={dxy_th:.1%} {nq_lb}", **res})

        # Con filtro horario
        for nq_lb, dxy_lb in [('nasdaq_ret', 'dxy_ret')]:
            us = btc_full[btc_full['is_us_hours']]
            combo_up = us[(us[nq_lb] > nq_th) & (us[dxy_lb] < -dxy_th) & (us['direction'] == 1)]
            combo_down = us[(us[nq_lb] < -nq_th) & (us[dxy_lb] > dxy_th) & (us['direction'] == 0)]
            combo = pd.concat([combo_up, combo_down])
            res = report_strategy(f"NQ+DXY+US nq={nq_th:.1%} dxy={dxy_th:.1%}", combo, verbose=False)
            if res:
                results_multi.append({'signal': f"NQ+DXY+US nq={nq_th:.1%} dxy={dxy_th:.1%}", **res})

df_multi = pd.DataFrame(results_multi).sort_values('z', ascending=False)
print("  Top 8 combinaciones multi-activo:")
for _, row in df_multi.head(8).iterrows():
    sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else '')
    print(f"    {row['signal']:50s}: n={row['n']:4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig} EV/mes={row['ev_month']:+.1f}")
print()

# ── ESTRATEGIA 6: BTC momentum + TradFi confirmation ─────────────────────────
print("=" * 65)
print("ESTRATEGIA 6: BTC Momentum + TradFi Confirmation")
print("=" * 65)
print("  Logica: BTC ya tiene momentum propio, TradFi confirma = mayor conviction")
print()

# BTC momentum: retorno de las ultimas 1-4 horas
btc_full['btc_mom1'] = btc_full['ret']       # retorno ultima 1h
btc_full['btc_mom4'] = btc_full['close'].pct_change(4)

results_btc_tf = []
for btc_mom_col in ['btc_mom1', 'btc_mom4']:
    for btc_th in [0.003, 0.005, 0.008]:
        for nq_th in [0.002, 0.005]:
            for nq_lb in ['nasdaq_ret', 'nasdaq_ret4']:
                # BTC UP momentum + NQ UP confirmation
                btc_up = btc_full[
                    (btc_full[btc_mom_col] > btc_th) &
                    (btc_full[nq_lb] > nq_th) &
                    (btc_full['direction'] == 1)
                ]
                # BTC DOWN momentum + NQ DOWN confirmation
                btc_down = btc_full[
                    (btc_full[btc_mom_col] < -btc_th) &
                    (btc_full[nq_lb] < -nq_th) &
                    (btc_full['direction'] == 0)
                ]
                combo = pd.concat([btc_up, btc_down])
                res = report_strategy(
                    f"BTC+NQ btc={btc_th:.1%} nq={nq_th:.1%}",
                    combo, verbose=False
                )
                if res:
                    results_btc_tf.append({
                        'signal': f"BTC+NQ btc={btc_th:.1%} nq={nq_th:.1%} btc_mom={btc_mom_col} nq_lb={nq_lb}",
                        **res
                    })

df_btc_tf = pd.DataFrame(results_btc_tf).sort_values('z', ascending=False)
print("  Top 8 BTC momentum + TradFi:")
for _, row in df_btc_tf.head(8).iterrows():
    sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else '')
    print(f"    {row['signal']:60s}: n={row['n']:4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
print()

# ── ESTRATEGIA 7: Regime filter (solo en mercados trending) ───────────────────
print("=" * 65)
print("ESTRATEGIA 7: BTC Volatility Regime + TradFi Filter")
print("=" * 65)
print("  Logica: en regimenes de alta volatilidad, las correlaciones son mas fuertes")
print()

# Calcular volatilidad rolling (desviacion estandar de retornos)
btc_full['btc_vol_24h'] = btc_full['ret'].rolling(24).std()
vol_high = btc_full['btc_vol_24h'] > btc_full['btc_vol_24h'].quantile(0.60)

# Test principal: alta volatilidad + NQ confirmation
for nq_th in [0.003, 0.005, 0.008]:
    df_hv = btc_full[vol_high]
    up   = df_hv[(df_hv['nasdaq_ret'] >  nq_th) & (df_hv['direction'] == 1)]
    down = df_hv[(df_hv['nasdaq_ret'] < -nq_th) & (df_hv['direction'] == 0)]
    combo = pd.concat([up, down])
    res = report_strategy(f"HIGH_VOL + NQ {nq_th:.1%}", combo)
print()

# ── ANALISIS: Oracle Lag Timing ───────────────────────────────────────────────
print("=" * 65)
print("ANALISIS: Ventana de lag optima (TradFi -> BTC en Polymarket)")
print("=" * 65)
print()
print("  Cadena de propagacion de precio:")
print("  TradFi move -> Binance -> Polymarket oracle -> CLOB reprice")
print()
print("  Tiempos aproximados:")
print("  - TradFi (OANDA/Databento) -> Binance: 0.1 - 2 segundos")
print("  - Binance -> Pyth oracle: 0.4 segundos (SSE stream)")
print("  - Binance -> Chainlink oracle: 1 - 10 segundos (heartbeat)")
print("  - Oracle -> Polymarket CLOB reprice: 1 - 30 segundos (LPs)")
print()
print("  VENTANA TOTAL DE OPORTUNIDAD: 2 - 42 segundos")
print()

# Calcular cual es la ventana de prediccion optima
# Testar si el retorno de X horas previas predice la proxima 1h vs 4h
print("  Correlacion segun horizonte de prediccion:")
for pred_h in [1, 2, 4, 8]:
    btc_full[f'future_{pred_h}h'] = btc_full['close'].pct_change(pred_h).shift(-pred_h)
    btc_full[f'dir_{pred_h}h'] = (btc_full[f'future_{pred_h}h'] > 0).astype(float)

    # Mejor signal: NQ 1h momentum
    clean = btc_full[['nasdaq_ret', f'dir_{pred_h}h']].dropna()
    if len(clean) > 20:
        r, p = stats.pearsonr(clean['nasdaq_ret'], clean[f'dir_{pred_h}h'])
        print(f"    NQ 1h momentum -> BTC direction en {pred_h}h: r={r:+.3f} (p={p:.3f})")
print()

# ── RESUMEN EJECUTIVO ──────────────────────────────────────────────────────────
print("=" * 65)
print("RESUMEN EJECUTIVO")
print("=" * 65)
print()

all_results = []
for df_res_all, name in [
    (df_res, 'NASDAQ'),
    (df_gold, 'GOLD'),
    (df_dxy, 'DXY'),
    (df_multi, 'MULTI'),
    (df_btc_tf, 'BTC+NQ'),
]:
    if len(df_res_all) > 0:
        best = df_res_all.iloc[0]
        all_results.append({'category': name, **best})

all_df = pd.DataFrame(all_results).sort_values('z', ascending=False)

print("  Mejores seniales TradFi por categoria (mayor Z):")
print(f"  {'Categoria':<10} {'Signal':<55} {'n':>5} {'WR':>7} {'Z':>6} {'EV/mes':>8}")
print("  " + "-" * 95)
for _, row in all_df.iterrows():
    sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else ' ')
    print(f"  {row['category']:<10} {row['signal']:<55} {int(row['n']):>5} "
          f"{row['wr']:>7.2%} {row['z']:>6.2f}{sig} {row['ev_month']:>+8.1f}")

print()
print()
print("  INTERPRETACION:")
print()

best_overall = all_df.iloc[0] if len(all_df) > 0 else None
if best_overall is not None and best_overall['z'] >= 1.645:
    print(f"  EDGE ENCONTRADO: {best_overall['signal']}")
    print(f"    WR={best_overall['wr']:.2%} vs BE={BE_WR:.2%}")
    print(f"    Z={best_overall['z']:.2f} -> estadisticamente significativo a 90%+")
    print(f"    EV estimado/mes: ${best_overall['ev_month']:+.1f}")
    print()
    print("  IMPLEMENTACION SUGERIDA:")
    print("  -> Anadir TradFi signal como CONFIRMATION BOOST en latency_arb.py")
    print("  -> Usar OANDA WebSocket (XAU, NAS100) para seniales en tiempo real")
    print("  -> Integrar en _eval(): si TradFi confirma -> p_true += 0.03")
    print("  -> Separar de Pyth (ya integrado) -> no redundar")
else:
    print("  EDGE INSUFICIENTE: ninguna combinacion TradFi alcanza Z >= 1.645")
    print("  Posibles causas:")
    print("  -> Datos 1h son demasiado gruesos (la correlacion es mas fuerte en 5-15min)")
    print("  -> El periodo analizado (182 dias) puede ser un regimen atipico")
    print("  -> La correlacion NASDAQ-BTC puede estar diluid por btc 24/7 vs NQ 6.5h/dia")
    print()
    print("  PROXIMOS PASOS:")
    print("  -> Backtest con datos 15m (QQQ solo ultimos 60 dias via yfinance)")
    print("  -> Analizar regimenes especificos: alta volatilidad, crisis, etc.")
    print("  -> Considerar como FILTRO NEGATIVO (cuando NQ contradice, skip trade)")

print()
print("  NOTA SOBRE IMPLEMENTACION EN VIVO:")
print("  - OANDA WebSocket: CFDs XAU/USD, NAS100/USD, WTICO/USD — latencia <100ms")
print("  - Databento: CME futures GC, NQ, CL tick-by-tick — coste ~$50/mes")
print("  - Polygon.io: NASDAQ cash I:NDX — $29/mes starter")
print("  - Recomendacion: empezar con OANDA (gratis hasta cierto limite)")
print("  - No duplicar: Pyth cubre BTC/ETH/SOL. TradFi cubre NASDAQ/Gold/Oil")

# ── ANALISIS GRANULAR: 15m con datos disponibles (ultimos 60 dias) ─────────────
print()
print("=" * 65)
print("ANALISIS GRANULAR: BTC 15m + TradFi 15m (ultimos 60 dias)")
print("=" * 65)
print()

# yfinance permite 15m hasta 60 dias
try:
    from datetime import datetime, timedelta
    end_dt = datetime(2026, 4, 14)
    start_dt = end_dt - timedelta(days=59)
    start_str = start_dt.strftime("%Y-%m-%d")

    print(f"  Descargando TradFi 15m desde {start_str}...")
    tradfi_15m = {}
    for sym, name in [('QQQ', 'nasdaq'), ('GLD', 'gold'), ('DX-Y.NYB', 'dxy')]:
        df = yf.download(sym, start=start_str, end="2026-04-14", interval='15m',
                         auto_adjust=True, progress=False)
        if len(df) > 0:
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.droplevel(1)
            close = df['Close'].copy()
            close.index = close.index.tz_localize('UTC') if close.index.tz is None else close.index.tz_convert('UTC')
            tradfi_15m[name] = close
            print(f"    {name}: {len(close)} filas")

    # Filtrar BTC 15m al mismo periodo
    btc15_recent = btc15[btc15.index >= pd.Timestamp(start_str, tz='UTC')].copy()
    btc15_recent['ret'] = btc15_recent['close'].pct_change()
    btc15_recent['next_ret'] = btc15_recent['close'].pct_change().shift(-1)
    btc15_recent['direction'] = (btc15_recent['next_ret'] > 0).astype(int)

    for name, series in tradfi_15m.items():
        btc15_recent[name] = series.reindex(btc15_recent.index, method='ffill')
        btc15_recent[f'{name}_ret'] = btc15_recent[name].pct_change()
        btc15_recent[f'{name}_ret4'] = btc15_recent[name].pct_change(4)   # 1h

    btc15_clean = btc15_recent.dropna(subset=['direction', 'nasdaq_ret', 'gold_ret'])
    print(f"  BTC 15m merged: {len(btc15_clean)} filas")
    print()

    # Correlaciones 15m
    print("  Correlaciones TradFi 15m -> BTC next 15m:")
    for name in tradfi_15m.keys():
        for lb in ['_ret', '_ret4']:
            col = f'{name}{lb}'
            clean = btc15_clean[[col, 'next_ret']].dropna()
            if len(clean) < 20:
                continue
            r, p = stats.pearsonr(clean[col], clean['next_ret'])
            lb_label = '15m' if lb == '_ret' else '1h'
            sig = '*' if p < 0.05 else ''
            print(f"    {name:7s} {lb_label}: r={r:+.3f} (p={p:.3f}{sig})")
    print()

    # Test granular: NQ 15m momentum -> BTC 15m direction
    print("  Grid search 15m (NQ threshold x lookback):")
    results_15m = []
    for nq_th in [0.001, 0.002, 0.003, 0.005]:
        for nq_lb in ['nasdaq_ret', 'nasdaq_ret4']:
            up   = btc15_clean[(btc15_clean[nq_lb] >  nq_th) & (btc15_clean['direction'] == 1)]
            down = btc15_clean[(btc15_clean[nq_lb] < -nq_th) & (btc15_clean['direction'] == 0)]
            combo = pd.concat([up, down])
            res = report_strategy(
                f"NQ15m {nq_lb.replace('nasdaq_ret','').replace('_','')+'15m' if nq_lb=='nasdaq_ret' else '1h'} >= {nq_th:.1%}",
                combo, verbose=False
            )
            if res:
                results_15m.append({'signal': f"NQ {nq_lb} {nq_th:.1%}", **res})

    df_15m = pd.DataFrame(results_15m).sort_values('z', ascending=False)
    print("  Top 5 (15m granular):")
    for _, row in df_15m.head(5).iterrows():
        sig = '**' if row['z'] >= MIN_Z else ('*' if row['z'] >= 1.645 else ' ')
        print(f"    {row['signal']:45s}: n={row['n']:4d} WR={row['wr']:.2%} Z={row['z']:.2f}{sig}")
    print()

    if len(df_15m) > 0 and df_15m.iloc[0]['z'] >= 1.645:
        best_15m = df_15m.iloc[0]
        print(f"  [OK] Edge encontrado en 15m: {best_15m['signal']}")
        print(f"       WR={best_15m['wr']:.2%} Z={best_15m['z']:.2f} n={best_15m['n']}")
    else:
        print("  [--] Edge no significativo en granularidad 15m")

except Exception as e:
    print(f"  ERROR en analisis 15m: {e}")

print()
print("=" * 65)
print("FIN DEL BACKTEST")
print("=" * 65)
