"""
bt_eth_tier2.py — Backtest exacto de la hipótesis ETH Tier 2.

Pregunta: entre las señales ETH donde funding NO confirma dirección,
¿aquellas donde VWAP sí confirma tienen WR > break-even (56.1%)?

Tiers:
  Tier 1: funding confirma (< 0 para UP, > 0 para DOWN)
  Tier 2: funding NO confirma + VWAP confirma (precio < VWAP para UP, > para DOWN)
  Skip:   ninguno confirma

Parámetros: ETH v1.7 (BB_STD=1.5, OS=35, OB=65, VOL=1.05, RSI_UP=50, RSI_DOWN=55)
Datos: eth_ohlcv_15m.parquet (Binance, 51744 filas) + eth_micro_15m.parquet (funding)
Outcome: close[i+1] > close[i] → UP wins | close[i+1] < close[i] → DOWN wins
"""

import sys
import pandas as pd
import numpy as np
from scipy import stats

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

# ── Config ────────────────────────────────────────────────────────────────────
STAKE        = 8.0
FEE          = 0.02
ENTRY_PRICE  = 0.55    # ask tipico
BE_WR        = ENTRY_PRICE * (1 + FEE)  # break-even WR

TIER2_STAKE_MULT = 0.70  # tier 2 usa 70% del stake normal
TIER2_STAKE      = STAKE * TIER2_STAKE_MULT

# ETH v1.7 parámetros (del módulo en producción)
BB_STD      = 1.50
OS          = 35      # StochRSI oversold
OB          = 65      # StochRSI overbought
ATR_MIN_PCT = 0.0006  # 0.06%
VOL_MULT    = 1.05
RSI_UP_MAX  = 50      # RSI14 < 50 para UP
RSI_DOWN_MIN= 55      # RSI14 > 55 para DOWN
MAX_EP      = 0.52    # max entry price (ya filtrado en _place, no en señal)

EXCL_HOURS  = {22, 1, 19, 3, 13, 16}   # horas UTC excluidas
EXCL_DAYS   = {1}                        # martes (day_of_week=1)

# Thresholds
FUNDING_UP_MAX   = 0.0     # funding < 0 confirma UP  (ETH usa 0, no ±0.0001)
FUNDING_DOWN_MIN = 0.0     # funding > 0 confirma DOWN
VWAP_WINDOW      = 96      # velas 15m = 24h

# ── Load data ─────────────────────────────────────────────────────────────────
print("Cargando parquets...")
ohlcv  = pd.read_parquet(r'D:\claude\polybot\research\eth_ohlcv_15m.parquet')
micro  = pd.read_parquet(r'D:\claude\polybot\research\eth_micro_15m.parquet')

# Filtrar solo Binance para señales (fuente de datos del bot)
ohlcv = ohlcv[ohlcv['source'] == 'binance'].copy()
ohlcv = ohlcv.sort_values('ts').reset_index(drop=True)

# Merge microstructure
micro = micro.sort_values('ts').reset_index(drop=True)
df = ohlcv.merge(micro[['ts', 'funding_rate']], on='ts', how='left')
print(f"  OHLCV Binance: {len(df)} filas | funding notna: {df['funding_rate'].notna().sum()}")
print(f"  Rango: {df['ts'].iloc[0]} → {df['ts'].iloc[-1]}")
print()

# ── Recalcular BB si es necesario (parquet ya tiene bb_upper/bb_lower) ────────
# Verificar que los parámetros coinciden (BB_STD=1.5, periodo=20)
# Los parquet pre-calculados usan los params del bt_microstructure.py
# Necesitamos recalcular con BB_STD=1.5
close = df['close'].values
n = len(close)
bb_upper = np.full(n, np.nan)
bb_lower = np.full(n, np.nan)
for i in range(19, n):
    w = close[i-19:i+1]
    m = w.mean()
    s = w.std(ddof=1)
    bb_upper[i] = m + BB_STD * s
    bb_lower[i] = m - BB_STD * s

df['bb_upper_custom'] = bb_upper
df['bb_lower_custom'] = bb_lower

# ── VWAP rolling (96 velas = 24h) ────────────────────────────────────────────
tp  = (df['high'] + df['low'] + df['close']) / 3
vol = df['volume'].replace(0, 1)
# Rolling VWAP: sum(tp*vol, 96) / sum(vol, 96)
tp_vol = tp * vol
vwap = pd.Series(
    [tp_vol.iloc[max(0,i-95):i+1].sum() / vol.iloc[max(0,i-95):i+1].sum()
     for i in range(n)],
    index=df.index
)
df['vwap'] = vwap

# ── Señales ETH v1.7 ─────────────────────────────────────────────────────────
print("Generando señales ETH v1.7...")

signals = []
for i in range(19, n - 1):  # -1 porque necesitamos el cierre siguiente para outcome
    row = df.iloc[i]

    # Filtros de hora y día
    if row['hour_utc'] in EXCL_HOURS:
        continue
    if row['day_of_week'] in EXCL_DAYS:
        continue

    # ATR filter
    if pd.isna(row['atr_pct']) or row['atr_pct'] < ATR_MIN_PCT:
        continue

    # VOL filter
    if pd.isna(row['vol_ratio']) or row['vol_ratio'] < VOL_MULT:
        continue

    # BB signal
    up_bb   = (not pd.isna(row['bb_lower_custom'])) and row['close'] < row['bb_lower_custom']
    down_bb = (not pd.isna(row['bb_upper_custom'])) and row['close'] > row['bb_upper_custom']

    # StochRSI
    up_stoch   = (not pd.isna(row['stochrsi_k'])) and row['stochrsi_k'] < OS
    down_stoch = (not pd.isna(row['stochrsi_k'])) and row['stochrsi_k'] > OB

    # RSI14
    up_rsi   = (not pd.isna(row['rsi14'])) and row['rsi14'] < RSI_UP_MAX
    down_rsi = (not pd.isna(row['rsi14'])) and row['rsi14'] > RSI_DOWN_MIN

    up_sig   = up_bb   and up_stoch   and up_rsi
    down_sig = down_bb and down_stoch and down_rsi

    if not up_sig and not down_sig:
        continue
    if up_sig and down_sig:
        continue  # ambiguedad

    direction = 'UP' if up_sig else 'DOWN'

    # Outcome: next close vs current close
    next_close = df.iloc[i + 1]['close']
    win = (next_close > row['close']) if direction == 'UP' else (next_close < row['close'])

    # Funding confirma?
    fr = row['funding_rate']
    funding_ok = False
    if not pd.isna(fr):
        funding_ok = (direction == 'UP' and fr < FUNDING_UP_MAX) or \
                     (direction == 'DOWN' and fr > FUNDING_DOWN_MIN)

    # VWAP confirma?
    vwap_ok = (direction == 'UP' and row['close'] < row['vwap']) or \
              (direction == 'DOWN' and row['close'] > row['vwap'])

    # Tier assignment
    if funding_ok:
        tier = 1
    elif vwap_ok and not pd.isna(fr):  # funding disponible pero no confirma, VWAP si
        tier = 2
    elif pd.isna(fr) and vwap_ok:      # no hay dato de funding, VWAP si → tier 2
        tier = 2
    else:
        tier = 0  # skip

    signals.append({
        'ts':         row['ts'],
        'direction':  direction,
        'close':      row['close'],
        'funding':    fr,
        'vwap':       row['vwap'],
        'funding_ok': funding_ok,
        'vwap_ok':    vwap_ok,
        'tier':       tier,
        'win':        win,
    })

df_s = pd.DataFrame(signals)
print(f"  Total señales generadas: {len(df_s)}")
print()

# ── Resultados ────────────────────────────────────────────────────────────────
def report(label, sub, stake, be):
    if len(sub) < 5:
        print(f"  {label}: n={len(sub)} — insuficiente")
        return
    wr = sub['win'].mean()
    margin = wr - be
    ev_per_trade = (wr - be) * (stake / ENTRY_PRICE)
    ev_month = ev_per_trade * (len(sub) / 6)  # 6 meses de datos
    z = (wr - 0.5) / ((0.5 * 0.5 / len(sub)) ** 0.5)
    wins = sub['win'].sum()
    losses = len(sub) - wins
    # UP vs DOWN breakdown
    up_wr   = sub[sub['direction']=='UP']['win'].mean()   if (sub['direction']=='UP').any()   else float('nan')
    down_wr = sub[sub['direction']=='DOWN']['win'].mean() if (sub['direction']=='DOWN').any() else float('nan')
    n_up    = (sub['direction']=='UP').sum()
    n_down  = (sub['direction']=='DOWN').sum()
    print(f"  {label}:")
    print(f"    n={len(sub)} (W={wins} L={losses}) | WR={wr:.2%} | margen={margin:+.2%} sobre BE={be:.2%}")
    print(f"    Z={z:.2f} | EV/trade=+${ev_per_trade:.3f} | EV/mes≈+${ev_month:.2f} (stake=${stake})")
    print(f"    UP:   n={n_up},  WR={up_wr:.2%}")
    print(f"    DOWN: n={n_down}, WR={down_wr:.2%}")
    print()

print("=" * 60)
print("RESULTADOS ETH TIER BACKTEST (v1.7 params, 6 meses)")
print("=" * 60)
print()

all_sigs = df_s[df_s['tier'].isin([1, 2])]
t1 = df_s[df_s['tier'] == 1]
t2 = df_s[df_s['tier'] == 2]
t0 = df_s[df_s['tier'] == 0]

report("BASELINE (todas las señales v1.7 sin gate)", df_s, STAKE, BE_WR)
report("TIER 1 — funding confirma", t1, STAKE, BE_WR)
report("TIER 2 — NO funding + VWAP confirma", t2, TIER2_STAKE, BE_WR)
report("SKIP   — ni funding ni VWAP", t0, STAKE, BE_WR)

# Comparación final
print("=" * 60)
print("PROYECCIÓN MENSUAL COMBINADA")
print("=" * 60)
t1_month = len(t1) / 6
t2_month = len(t2) / 6

if len(t1) >= 5:
    ev_t1 = (t1['win'].mean() - BE_WR) * (STAKE / ENTRY_PRICE)
    ev_t2 = (t2['win'].mean() - BE_WR) * (TIER2_STAKE / ENTRY_PRICE) if len(t2) >= 5 else 0
    print(f"  Tier 1: {t1_month:.0f} trades/mes × ${ev_t1:+.3f}/trade = ${t1_month*ev_t1:+.2f}/mes")
    print(f"  Tier 2: {t2_month:.0f} trades/mes × ${ev_t2:+.3f}/trade = ${t2_month*ev_t2:+.2f}/mes")
    print(f"  TOTAL:  {t1_month+t2_month:.0f} trades/mes = ${t1_month*ev_t1 + t2_month*ev_t2:+.2f}/mes")
    print()
    print(f"  Solo Tier 1 (actual v1.7):     {t1_month:.0f}/mes = ${t1_month*ev_t1:+.2f}/mes")
    delta = t2_month * ev_t2
    if len(t2) >= 5 and t2['win'].mean() > BE_WR:
        print(f"  Con Tier 2:                    +{delta:+.2f}/mes adicional [VALE LA PENA]")
    else:
        print(f"  Con Tier 2:                    {delta:+.2f}/mes [NO VALE — WR bajo BE o n insuficiente]")
