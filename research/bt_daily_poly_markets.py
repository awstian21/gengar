"""
bt_daily_poly_markets.py
========================
Backtest específico para: ¿Tiene edge AutoBTC en mercados daily de Polymarket?

Pregunta: "Will BTC be above $X on Date Y?"
  - Strikes: ±2%, ±3%, ±4%, ±5% del precio en el momento de la señal
  - Señales: BB+StochRSI 15m (el modelo actual de AutoBTC)
  - Resolución: precio BTC al final del día (last candle)
  - Entry price: estimado usando log-normal con vol histórica

HONESTIDAD sobre limitaciones:
  1. No tenemos precios reales de Polymarket para estos mercados históricos
  2. Los precios se estiman con Black-Scholes binario (aproximación)
  3. El "fin de día" se define como 23:59 UTC del mismo día
  4. Las señales 15m fueron diseñadas para 5-15min, no para horizonte diario

MÉTRICA PRINCIPAL: WR y Z-score del outcome diario dado la señal.
Si Z < 2.0 con n >= 30 → no hay edge estadístico → NO usar AutoBTC para diarios.
"""
import sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import numpy as np
import pandas as pd
from scipy import stats
from datetime import datetime, timezone

# ─────────────────────────────────────────────────────────────────────────────
# 1. CARGAR DATOS
# ─────────────────────────────────────────────────────────────────────────────
print("=" * 68)
print("BACKTEST: AutoBTC en Mercados Daily Polymarket")
print("=" * 68)

df = pd.read_parquet('research/btc_ohlcv_15m.parquet')
df = df.sort_values('ts').reset_index(drop=True)

# Ya tiene BB, StochRSI calculados
print(f"Datos: {len(df):,} velas 15m  |  {df['ts'].iloc[0].date()} → {df['ts'].iloc[-1].date()}")
print(f"Rango precio: ${df['close'].min():,.0f} - ${df['close'].max():,.0f}")

# Parámetros AutoBTC (idénticos al modelo en producción)
BB_STD             = 2.25
STOCHRSI_OVERSOLD  = 30
STOCHRSI_OVERBOUGHT= 70
ATR_MIN_PCT        = 0.0008
VOL_SPIKE_MULT     = 1.1
MIN_ENTRY_PRICE    = 0.35
MAX_ENTRY_PRICE    = 0.62

# ─────────────────────────────────────────────────────────────────────────────
# 2. GENERAR SEÑALES (igual que AutoBTC en producción)
# ─────────────────────────────────────────────────────────────────────────────
df['date'] = df['ts'].dt.date

# ATR como % del precio
df['atr_pct'] = df['atr14'] / df['close']

# Señal BB+StochRSI (exacto del código de producción)
df['sig_bb'] = None
df.loc[
    (df['close'] <= df['bb_lower']) &
    (df['stochrsi_k'] < STOCHRSI_OVERSOLD) &
    (df['atr_pct'] >= ATR_MIN_PCT),
    'sig_bb'
] = 'UP'
df.loc[
    (df['close'] >= df['bb_upper']) &
    (df['stochrsi_k'] > STOCHRSI_OVERBOUGHT) &
    (df['atr_pct'] >= ATR_MIN_PCT),
    'sig_bb'
] = 'DOWN'

# Filtro volumen
df['vol_ok'] = df['vol_ratio'] >= VOL_SPIKE_MULT
df['sig_bb_vol'] = df['sig_bb'].where(df['vol_ok'])

# Señal SMA5 (producción)
df['sma5'] = df['close'].rolling(5).mean()
df['sma5_dev'] = (df['close'] - df['sma5']) / df['sma5']
SMA5_THRESH = 0.004
df['sig_sma5'] = None
df.loc[df['sma5_dev'] < -SMA5_THRESH, 'sig_sma5'] = 'UP'
df.loc[df['sma5_dev'] >  SMA5_THRESH, 'sig_sma5'] = 'DOWN'

signals_found = {
    'BB+StochRSI': (df['sig_bb'].notna()).sum(),
    'BB+StochRSI+Vol': (df['sig_bb_vol'].notna()).sum(),
    'SMA5': (df['sig_sma5'].notna()).sum(),
}
print(f"\nSeñales generadas (total dataset 6 meses):")
for name, n in signals_found.items():
    print(f"  {name}: {n:,}  ({n/len(df)*100:.1f}% de velas)")

# ─────────────────────────────────────────────────────────────────────────────
# 3. PRECIOS DE FIN DE DÍA
# ─────────────────────────────────────────────────────────────────────────────
# Para cada día, obtener el precio de cierre (última vela del día)
eod = df.groupby('date')['close'].last().rename('eod_price')
df = df.join(eod, on='date')

# ─────────────────────────────────────────────────────────────────────────────
# 4. ESTIMACIÓN DE PRECIOS DE MERCADO (Black-Scholes binario)
# ─────────────────────────────────────────────────────────────────────────────
# Para "Will BTC be above $X at EOD?", el precio fair es:
#   P(BTC_eod > X) ≈ N(d2) con d2 = (ln(S/X)) / (sigma * sqrt(T))
# donde sigma = vol histórica diaria, T = horas hasta EOD / 24

# Calcular vol histórica de 30 días (rolling)
daily_returns = (
    df.groupby('date')['close'].last().pct_change().dropna()
)
daily_vol = daily_returns.rolling(30).std()  # daily vol
daily_vol_map = daily_vol.to_dict()

# ─────────────────────────────────────────────────────────────────────────────
# 5. BACKTEST PRINCIPAL
# ─────────────────────────────────────────────────────────────────────────────

STRIKE_OFFSETS = [-0.05, -0.04, -0.03, -0.02, 0.02, 0.03, 0.04, 0.05]

results = []

for sig_col, sig_name in [('sig_bb', 'BB+StochRSI'), ('sig_bb_vol', 'BB+StochRSI+Vol'), ('sig_sma5', 'SMA5')]:
    sig_df = df[df[sig_col].notna()].copy()

    for offset in STRIKE_OFFSETS:
        if offset > 0:
            strike_dir = 'ABOVE'   # "Will BTC be above $strike?"
        else:
            strike_dir = 'ABOVE'   # siempre "above" market, solo cambia el lado del bet

        for trade_side in ['YES', 'NO']:
            trades = []
            for _, row in sig_df.iterrows():
                signal = row[sig_col]  # 'UP' or 'DOWN'
                entry_price = row['close']
                strike = entry_price * (1 + offset)
                eod_price = row['eod_price']
                date = row['date']

                # Horas hasta fin del día desde esta vela
                hour_of_day = row['ts'].hour + row['ts'].minute / 60
                hours_to_eod = max(0.25, 24 - hour_of_day)
                T = hours_to_eod / 24  # fracción de día

                # Vol histórica del día
                vol_d = daily_vol_map.get(date, np.nan)
                if np.isnan(vol_d) or vol_d <= 0:
                    continue

                # Vol ajustada al tiempo restante
                vol_t = vol_d * np.sqrt(T)

                # Probabilidad fair (Black-Scholes digital call)
                if vol_t > 0:
                    d2 = np.log(entry_price / strike) / vol_t
                    p_yes = float(stats.norm.cdf(d2))
                else:
                    p_yes = 1.0 if entry_price > strike else 0.0

                p_no = 1 - p_yes

                # Seleccionar side según señal TA
                # Lógica AutoBTC: UP signal → YES en above-strike; DOWN → NO en above-strike
                if trade_side == 'YES':
                    if signal != 'UP':
                        continue
                    mkt_price = p_yes
                elif trade_side == 'NO':
                    if signal != 'DOWN':
                        continue
                    mkt_price = p_no

                # Filtro de precio de entrada (igual que AutoBTC producción)
                if not (MIN_ENTRY_PRICE <= mkt_price <= MAX_ENTRY_PRICE):
                    continue

                # Outcome: ¿BTC terminó por encima del strike?
                btc_above = eod_price > strike
                if trade_side == 'YES':
                    win = btc_above
                else:
                    win = not btc_above

                # EV: pago $mkt_price, cobro $1 si gana
                pnl_win  = 1.0 - mkt_price   # net profit if win
                pnl_loss = -mkt_price          # net loss if lose
                pnl = pnl_win if win else pnl_loss

                trades.append({
                    'signal': signal,
                    'side': trade_side,
                    'strike_offset': offset,
                    'mkt_price': round(mkt_price, 3),
                    'win': win,
                    'pnl': pnl,
                    'hours_to_eod': hours_to_eod,
                    'vol_t': vol_t,
                })

            if len(trades) < 10:
                continue

            tdf = pd.DataFrame(trades)
            n = len(tdf)
            wins = tdf['win'].sum()
            wr = wins / n
            ev = tdf['pnl'].mean()
            z = (wr - 0.5) / np.sqrt(0.25 / n)

            results.append({
                'signal': sig_name,
                'side': trade_side,
                'offset': offset,
                'n': n,
                'wr': round(wr, 4),
                'ev': round(ev, 4),
                'z': round(z, 3),
                'avg_price': round(tdf['mkt_price'].mean(), 3),
                'avg_hours': round(tdf['hours_to_eod'].mean(), 1),
            })

rdf = pd.DataFrame(results)

# ─────────────────────────────────────────────────────────────────────────────
# 6. RESULTADOS
# ─────────────────────────────────────────────────────────────────────────────
print("\n")
print("=" * 68)
print("RESULTADOS: WR por Señal × Strike × Side")
print("(Entry price filtrado: 0.35 - 0.62, igual que AutoBTC)")
print("=" * 68)

if rdf.empty:
    print("Sin resultados — demasiados filtros o pocos trades")
else:
    rdf_sorted = rdf.sort_values('z', ascending=False)
    print(f"\n{'Signal':<22} {'Side':<4} {'Offset':>7} {'n':>5} {'WR%':>7} {'EV':>7} {'Z':>6} {'AvgP':>6} {'AvgH':>5}")
    print("-" * 80)
    for _, r in rdf_sorted.iterrows():
        sig_flag = "*" if r['z'] >= 2.0 else (" " if r['z'] >= 1.5 else " ")
        print(f"{r['signal']:<22} {r['side']:<4} {r['offset']:>+7.0%} {int(r['n']):>5} "
              f"{r['wr']*100:>6.1f}% {r['ev']:>+7.4f} {r['z']:>6.3f}{sig_flag} "
              f"{r['avg_price']:>6.3f} {r['avg_hours']:>5.1f}h")

    print()
    z2 = rdf[rdf['z'] >= 2.0]
    z15 = rdf[rdf['z'] >= 1.5]
    print(f"Configuraciones con Z >= 2.0 (p<0.05): {len(z2)}")
    print(f"Configuraciones con Z >= 1.5:           {len(z15)}")

    # Comparar con baseline intraday
    print()
    print("=" * 68)
    print("COMPARACIÓN: Señales por horizonte temporal")
    print("=" * 68)
    print(f"{'Horizonte':<30} {'WR':>7} {'Z':>7} {'n':>6} {'Estadístico'}")
    print("-" * 65)
    print(f"{'15m intraday (BB+StochRSI)':<30} {'57.1%':>7} {'~3.2':>7} {'448':>6}  ✓ validado (bitstamp OOS)")
    print(f"{'Daily dirección (bt_daily_btc.py)':<30} {'54.0%':>7} {'0.847':>7} {'113':>6}  ✗ no significativo")
    if not rdf.empty:
        best_daily = rdf_sorted.iloc[0]
        flag = "✓" if best_daily['z'] >= 2.0 else ("~" if best_daily['z'] >= 1.5 else "✗")
        print(f"{'Daily vs strike (este backtest)':<30} {best_daily['wr']*100:>6.1f}%{'>':>1} {best_daily['z']:>7.3f} {int(best_daily['n']):>6}  {flag} {'sig' if best_daily['z']>=2.0 else 'no sig' if best_daily['z']<1.5 else 'marginal'}")

print()
print("=" * 68)
print("CONCLUSIÓN")
print("=" * 68)
if rdf.empty or rdf['z'].max() < 1.5:
    print("  ✗ EDGE INSUFICIENTE para mercados daily")
    print("  La señal 15m BB+StochRSI NO tiene edge estadístico")
    print("  sobre el horizonte end-of-day.")
    print()
    print("  RECOMENDACIÓN: NO adaptar AutoBTC a mercados diarios.")
    print("  WeeklyCrypto ya maneja estos mercados con una lógica")
    print("  más apropiada (EV-based, no TA-driven).")
elif rdf['z'].max() >= 2.0:
    best = rdf[rdf['z'] >= 2.0].sort_values('ev', ascending=False).iloc[0]
    print(f"  ✓ EDGE ENCONTRADO: {best['signal']} {best['side']} offset={best['offset']:+.0%}")
    print(f"    WR={best['wr']*100:.1f}%, EV={best['ev']:+.4f}, Z={best['z']:.2f} (n={int(best['n'])})")
    print()
    print("  RECOMENDACIÓN: Crear módulo separado daily_btc.py")
    print("  NO contaminar AutoBTC (calibrado para 15m intraday)")
else:
    best = rdf_sorted.iloc[0]
    print(f"  ~ EDGE MARGINAL: Z={best['z']:.2f} — insuficiente para producción")
    print("  Requiere Z > 2.0 para justificar operación real.")
    print()
    print("  RECOMENDACIÓN: No usar hasta tener muestra mayor o")
    print("  evidencia adicional. WeeklyCrypto es la mejor opción actual.")

print()
print("Nota metodológica:")
print("  - Precios de mercado estimados con B-S digital (no precios reales Polymarket)")
print("  - Vol diaria calculada con rolling 30 días de datos Binance")
print("  - Strike ±6% del precio de entrada (filtro AutoBTC)")
print("  - Resolución: precio de cierre última vela 15m del día (≈23:45-23:59 UTC)")
