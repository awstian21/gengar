"""
bt_stoploss_and_daily_validation.py
====================================
Responde dos preguntas críticas con datos reales del parquet:

PREGUNTA 1 — Stop-loss SOL/XRP:
  Para tokens de mercados SOL/XRP "Up or Down" (5m/15m) donde el precio
  de entrada fue 0.35-0.47, y el precio durante la vida del token tocó ≤ 0.22,
  ¿qué fracción eventualmente resolvió a YES (1.0)?
  → Si P(recover|touched 0.22) > 31.6%, el stop-loss DESTRUYE edge.
  → Si P(recover|touched 0.22) < 31.6%, el stop-loss AYUDA a P&L.

PREGUNTA 2 — Mercados diarios BTC:
  Comparar WR de mercados BTC "price target" con duración:
    - Corto (< 2h): mercados 5m/15m intraday
    - Largo (> 2h):  mercados diarios/semanales (ej: "Will BTC > 68k on April 17?")
  → Verifica si bloquear >2h es correcto para la estrategia calibrada en 5m/15m.

Run: python research/bt_stoploss_and_daily_validation.py
"""

import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import glob
import json
import re
import numpy as np
import pandas as pd
from pathlib import Path
from collections import defaultdict

# ─── CONFIG ──────────────────────────────────────────────────────────────────
TRADES_DIR   = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades")
MARKETS_DIR  = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/markets")
OUTPUT_DIR   = Path("D:/claude/polybot/research")

# Muestra representativa: cada 120 archivos ≈ 337 archivos, ~3.4M trades
STEP = 40
ENTRY_PRICE_MIN = 0.35
ENTRY_PRICE_MAX = 0.47
STOP_LOSS_PRICE = 0.22
BREAKEVEN_PROB  = 0.316  # P(recover) mínima para que stop-loss sea EV-negativo

print("=" * 70)
print("STOP-LOSS & DAILY MARKET VALIDATION BACKTEST")
print("=" * 70)

# ─── PASO 1: CARGAR MERCADOS ──────────────────────────────────────────────────
print("\n[1/5] Cargando mercados...")

market_files = sorted(MARKETS_DIR.glob("*.parquet"))
market_dfs = []
for f in market_files:
    try:
        df = pd.read_parquet(f)
        market_dfs.append(df)
    except Exception:
        pass

markets_df = pd.concat(market_dfs, ignore_index=True) if market_dfs else pd.DataFrame()
print(f"  Mercados cargados: {len(markets_df):,}")

# Intentar extraer columnas relevantes
market_cols = set(markets_df.columns.tolist()) if not markets_df.empty else set()
print(f"  Columnas: {sorted(market_cols)[:15]}")

# Identificar tokens SOL/XRP y BTC "up or down"
sol_tokens = set()
xrp_tokens = set()
btc_intraday_tokens   = set()
btc_daily_tokens      = set()
btc_daily_meta        = {}  # token_id -> {duration_h, question}
btc_intraday_meta     = {}

if not markets_df.empty:
    # Buscar columnas de question/title
    q_col = next((c for c in ['question', 'title', 'description'] if c in market_cols), None)
    slug_col = next((c for c in ['slug', 'conditionId', 'market_slug'] if c in market_cols), None)
    token_col = next((c for c in ['clobTokenIds', 'clob_token_ids', 'token_ids'] if c in market_cols), None)
    end_col = next((c for c in ['endDateIso', 'end_date_iso', 'endDate', 'end_date'] if c in market_cols), None)
    start_col = next((c for c in ['startDateIso', 'start_date_iso', 'startDate', 'start_date'] if c in market_cols), None)

    print(f"  Cols clave: q={q_col} token={token_col} end={end_col}")

    for _, row in markets_df.iterrows():
        q    = str(row.get(q_col, "") if q_col else "").lower()
        slug = str(row.get(slug_col, "") if slug_col else "").lower()
        full = q + " " + slug

        # Extraer tokens
        tokens_raw = row.get(token_col, []) if token_col else []
        if isinstance(tokens_raw, str):
            try:
                tokens_raw = json.loads(tokens_raw)
            except Exception:
                tokens_raw = []
        if not isinstance(tokens_raw, list):
            tokens_raw = []
        tokens = [str(t) for t in tokens_raw if str(t) != '0']

        # Duración del mercado
        duration_h = None
        if end_col and start_col:
            try:
                end_ts   = pd.to_datetime(str(row.get(end_col, "")), utc=True, errors='coerce')
                start_ts = pd.to_datetime(str(row.get(start_col, "")), utc=True, errors='coerce')
                if pd.notna(end_ts) and pd.notna(start_ts):
                    duration_h = (end_ts - start_ts).total_seconds() / 3600
            except Exception:
                pass

        is_updown = "up or down" in full or "up-or-down" in full or "updown" in full
        is_sol = any(kw in full for kw in ["solana", "sol "])
        is_xrp = any(kw in full for kw in ["xrp", "ripple"])
        is_btc = any(kw in full for kw in ["bitcoin", "btc"])

        if is_updown:
            if is_sol:
                sol_tokens.update(tokens)
            if is_xrp:
                xrp_tokens.update(tokens)
            if is_btc:
                if duration_h is not None and duration_h <= 2:
                    btc_intraday_tokens.update(tokens)
                    for t in tokens:
                        btc_intraday_meta[t] = {"duration_h": duration_h, "q": q[:60]}
                elif duration_h is not None and duration_h > 2:
                    btc_daily_tokens.update(tokens)
                    for t in tokens:
                        btc_daily_meta[t] = {"duration_h": duration_h, "q": q[:60]}

print(f"  SOL tokens: {len(sol_tokens):,}")
print(f"  XRP tokens: {len(xrp_tokens):,}")
print(f"  BTC intraday (<2h) tokens: {len(btc_intraday_tokens):,}")
print(f"  BTC daily (>2h) tokens:   {len(btc_daily_tokens):,}")

target_tokens = sol_tokens | xrp_tokens | btc_intraday_tokens | btc_daily_tokens
print(f"  Total tokens de interés: {len(target_tokens):,}")

# ─── PASO 2: CARGAR TRADES ───────────────────────────────────────────────────
print("\n[2/5] Cargando trades (muestra)...")

all_trade_files = sorted(TRADES_DIR.glob("*.parquet"))
sample_files = all_trade_files[::STEP]
print(f"  Archivos totales: {len(all_trade_files):,} | Muestra (step={STEP}): {len(sample_files):,}")

trade_dfs = []
for i, f in enumerate(sample_files):
    if i % 50 == 0:
        print(f"  Cargando {i}/{len(sample_files)}...")
    try:
        df = pd.read_parquet(f, columns=[
            'block_number', 'maker_asset_id', 'taker_asset_id',
            'maker_amount', 'taker_amount', 'timestamp'
        ])
        trade_dfs.append(df)
    except Exception:
        pass

if not trade_dfs:
    print("ERROR: No se pudieron cargar trades")
    sys.exit(1)

trades_raw = pd.concat(trade_dfs, ignore_index=True)
print(f"  Total trades: {len(trades_raw):,}")

# ─── PASO 3: CALCULAR PRECIOS ────────────────────────────────────────────────
print("\n[3/5] Calculando precios y filtrando tokens de interés...")

def calc_price_token(df):
    results = []
    maker_usdc = df['maker_asset_id'].astype(str) == '0'
    taker_usdc = df['taker_asset_id'].astype(str) == '0'

    m = maker_usdc & (df['taker_amount'] > 0)
    df_m = df[m].copy()
    df_m['price']    = df_m['maker_amount'] / df_m['taker_amount']
    df_m['token_id'] = df_m['taker_asset_id'].astype(str)
    results.append(df_m[['timestamp', 'price', 'token_id', 'block_number']])

    t = taker_usdc & (df['maker_amount'] > 0)
    df_t = df[t].copy()
    df_t['price']    = df_t['taker_amount'] / df_t['maker_amount']
    df_t['token_id'] = df_t['maker_asset_id'].astype(str)
    results.append(df_t[['timestamp', 'price', 'token_id', 'block_number']])

    return pd.concat(results, ignore_index=True)

priced = calc_price_token(trades_raw)
priced = priced[(priced['price'] >= 0.01) & (priced['price'] <= 0.99)]

# Filter to target tokens only (if we found them from markets)
if target_tokens:
    priced = priced[priced['token_id'].isin(target_tokens)]
    print(f"  Trades filtrados a tokens de interés: {len(priced):,}")
else:
    print("  WARNING: No se encontraron tokens de mercados. Usando keywords en trades.")

print(f"  Tokens únicos con trades: {priced['token_id'].nunique():,}")

# ─── PASO 4: RECONSTRUIR TRAYECTORIAS ────────────────────────────────────────
print("\n[4/5] Reconstruyendo trayectorias de precio por token...")

priced = priced.sort_values(['token_id', 'block_number'])

# Acumuladores para análisis
stoploss_analysis = {
    'sol': {'total': 0, 'hit_stop': 0, 'recovered': 0, 'entry_range': 0},
    'xrp': {'total': 0, 'hit_stop': 0, 'recovered': 0, 'entry_range': 0},
}
btc_analysis = {
    'intraday': {'yes': 0, 'no': 0, 'entry_count': 0, 'stake_wins': 0, 'stake_total': 0},
    'daily':    {'yes': 0, 'no': 0, 'entry_count': 0, 'stake_wins': 0, 'stake_total': 0},
}

# Samples for debugging
stoploss_samples = []
btc_samples      = []

for token_id, group in priced.groupby('token_id'):
    prices = group['price'].tolist()
    if len(prices) < 5:
        continue

    # First 3 prices → entry estimate
    entry_est = float(np.median(prices[:3]))
    final_px  = float(prices[-1])
    min_px    = float(min(prices))
    max_px    = float(max(prices))

    outcome = 'YES' if final_px >= 0.95 else ('NO' if final_px <= 0.05 else 'OPEN')

    # Skip open (unresolved) markets
    if outcome == 'OPEN':
        continue

    # ── SOL/XRP stop-loss analysis ────────────────────────────────────────
    asset = None
    if token_id in sol_tokens:
        asset = 'sol'
    elif token_id in xrp_tokens:
        asset = 'xrp'

    if asset:
        stoploss_analysis[asset]['total'] += 1
        if ENTRY_PRICE_MIN <= entry_est <= ENTRY_PRICE_MAX:
            stoploss_analysis[asset]['entry_range'] += 1
            # Did price ever touch the stop-loss level?
            if min_px <= STOP_LOSS_PRICE:
                stoploss_analysis[asset]['hit_stop'] += 1
                if outcome == 'YES':
                    stoploss_analysis[asset]['recovered'] += 1
                    if len(stoploss_samples) < 10:
                        stoploss_samples.append({
                            'token': token_id[:20],
                            'asset': asset.upper(),
                            'entry': round(entry_est, 3),
                            'min': round(min_px, 3),
                            'final': round(final_px, 3),
                            'outcome': outcome,
                            'n_trades': len(prices),
                        })

    # ── BTC duration analysis ─────────────────────────────────────────────
    bucket = None
    if token_id in btc_intraday_tokens:
        bucket = 'intraday'
    elif token_id in btc_daily_tokens:
        bucket = 'daily'

    if bucket and ENTRY_PRICE_MIN <= entry_est <= ENTRY_PRICE_MAX:
        btc_analysis[bucket]['entry_count'] += 1
        if outcome == 'YES':
            btc_analysis[bucket]['yes'] += 1
        elif outcome == 'NO':
            btc_analysis[bucket]['no'] += 1

        if len(btc_samples) < 5 and bucket == 'daily':
            meta = btc_daily_meta.get(token_id, {})
            btc_samples.append({
                'token': token_id[:20],
                'dur_h': round(meta.get('duration_h', 0), 1),
                'q': meta.get('q', '')[:60],
                'entry': round(entry_est, 3),
                'outcome': outcome,
            })

# ─── PASO 5: RESULTADOS ──────────────────────────────────────────────────────
print("\n[5/5] RESULTADOS")
print("=" * 70)

# ── STOP-LOSS SOL/XRP ─────────────────────────────────────────────────────────
print("\n>>> PREGUNTA 1: Stop-loss SOL/XRP (entry 0.35-0.47, stop 0.22)")
print("-" * 50)

for asset in ['sol', 'xrp']:
    d = stoploss_analysis[asset]
    total     = d['total']
    in_range  = d['entry_range']
    hit       = d['hit_stop']
    recovered = d['recovered']

    if hit > 0:
        p_recover = recovered / hit
        # EV comparison
        # Stop EV: -51% of stake (entry=0.45, sell@0.22 → recover 0.22/0.45 = 49%)
        # Hold EV = P_recover*(+55%) - (1-P_recover)*(-100%)
        # Stop is better if P_recover < 0.316
        stop_better = p_recover < BREAKEVEN_PROB
        verdict = "STOP-LOSS AYUDA" if stop_better else "STOP-LOSS DESTRUYE EDGE"
    else:
        p_recover = None
        verdict = "DATOS INSUFICIENTES"

    print(f"\n  {asset.upper()}:")
    print(f"    Tokens totales {asset.upper()}: {total:,}")
    print(f"    En rango de entrada (0.35-0.47): {in_range:,}")
    print(f"    Que tocaron ≤ {STOP_LOSS_PRICE}: {hit:,}")
    if hit > 0:
        print(f"    Que recuperaron a YES (1.0): {recovered:,} ({p_recover:.1%})")
        print(f"    Breakeven P(recover) para EV-neutral: {BREAKEVEN_PROB:.1%}")
        print(f"    >> VEREDICTO: {verdict}")
        if p_recover is not None:
            delta = p_recover - BREAKEVEN_PROB
            if stop_better:
                # Stop saves: -51% vs (p_recover*55% - (1-p_recover)*100%)
                ev_hold  = p_recover * 0.55 - (1 - p_recover) * 1.0
                ev_stop  = -0.51
                ev_gain  = ev_stop - ev_hold  # negative = stop saves money
                print(f"    EV(hold)  = {ev_hold:+.3f} × stake")
                print(f"    EV(stop)  = {ev_stop:+.3f} × stake")
                print(f"    Stop save = {-ev_gain:+.3f} × stake per triggered stop")
            else:
                ev_hold  = p_recover * 0.55 - (1 - p_recover) * 1.0
                ev_stop  = -0.51
                print(f"    EV(hold)  = {ev_hold:+.3f} × stake  ← mejor que stop")
                print(f"    EV(stop)  = {ev_stop:+.3f} × stake")
                print(f"    >> RECOMENDACIÓN: subir stop a 0.12 o DESACTIVAR")

if stoploss_samples:
    print(f"\n  Ejemplos de FALSAS alarmas (tocó 0.22 pero recuperó a YES):")
    for s in stoploss_samples[:5]:
        print(f"    {s['asset']} entry={s['entry']} min={s['min']} final={s['final']} "
              f"trades={s['n_trades']} → {s['outcome']}")

# ── BTC INTRADAY vs DAILY ──────────────────────────────────────────────────────
print("\n>>> PREGUNTA 2: BTC intraday (<2h) vs daily (>2h) — entry 0.35-0.47")
print("-" * 50)

for bucket, label in [('intraday', 'INTRADAY <2h'), ('daily', 'DAILY >2h')]:
    d = btc_analysis[bucket]
    n = d['yes'] + d['no']
    wr = d['yes'] / n if n > 0 else 0
    print(f"\n  {label}:")
    print(f"    Tokens en rango entrada: {d['entry_count']:,}")
    print(f"    Resueltos (YES+NO): {n:,}")
    print(f"    YES: {d['yes']:,} | NO: {d['no']:,} | WR: {wr:.1%}")
    if n > 0:
        # EV at entry 0.41 avg (midpoint of 0.35-0.47)
        ep = 0.41
        ev = wr * (1 - ep) - (1 - wr) * ep - ep * 0.02
        print(f"    EV @ ep=0.41: {ev:+.4f} per USDC staked")
        if wr > 0.5:
            print(f"    >> ESTRATEGIA FUNCIONA en {label}")
        else:
            print(f"    >> EDGE NEGATIVO o insuficiente en {label}")

if btc_samples:
    print(f"\n  Ejemplos BTC daily tokens:")
    for s in btc_samples[:3]:
        print(f"    dur={s['dur_h']}h | entry={s['entry']} | {s['outcome']} | {s['q'][:55]}")

# ── RESUMEN EJECUTIVO ─────────────────────────────────────────────────────────
print("\n" + "=" * 70)
print("RESUMEN EJECUTIVO")
print("=" * 70)

for asset in ['sol', 'xrp']:
    d  = stoploss_analysis[asset]
    hit = d['hit_stop']
    if hit > 0:
        p = d['recovered'] / hit
        if p < BREAKEVEN_PROB:
            print(f"[{asset.upper()}] ✓ Stop-loss 0.22 CORRECTO — P(recover|touched 0.22)={p:.1%} < {BREAKEVEN_PROB:.1%}")
        else:
            print(f"[{asset.upper()}] ✗ Stop-loss 0.22 INCORRECTO — P(recover|touched 0.22)={p:.1%} > {BREAKEVEN_PROB:.1%}")
            print(f"       Bajar stop a ≤ 0.12 o desactivar")
    else:
        print(f"[{asset.upper()}] ⚠  Sin datos suficientes para {asset.upper()} en rango de entrada")

btc_in = btc_analysis['intraday']
btc_da = btc_analysis['daily']
n_in = btc_in['yes'] + btc_in['no']
n_da = btc_da['yes'] + btc_da['no']
if n_in > 0 and n_da > 0:
    wr_in = btc_in['yes'] / n_in
    wr_da = btc_da['yes'] / n_da
    print(f"[BTC] Intraday WR={wr_in:.1%} | Daily WR={wr_da:.1%}")
    diff = wr_in - wr_da
    if abs(diff) < 0.05:
        print(f"[BTC] ⚠ WR similar — bloqueo >2h podría ser innecesario (diff={diff:+.1%})")
    elif wr_in > wr_da:
        print(f"[BTC] ✓ Intraday > Daily ({diff:+.1%}) — bloqueo >2h CORRECTO")
    else:
        print(f"[BTC] ⚠ Daily > Intraday ({diff:+.1%}) — revisar si la estrategia aplica a daily")
elif n_in > 0:
    wr_in = btc_in['yes'] / n_in
    print(f"[BTC] Solo intraday con datos: WR={wr_in:.1%} — no hay suficientes daily para comparar")
else:
    print(f"[BTC] Insuficientes datos para comparar intraday vs daily")

print("\nScript completado.")

# Save results
results = {
    'stoploss_sol': stoploss_analysis['sol'],
    'stoploss_xrp': stoploss_analysis['xrp'],
    'btc_intraday': btc_analysis['intraday'],
    'btc_daily':    btc_analysis['daily'],
    'stoploss_samples': stoploss_samples,
    'btc_daily_samples': btc_samples,
}
import json
output_path = OUTPUT_DIR / "bt_stoploss_validation_results.json"
with open(output_path, 'w') as f:
    json.dump(results, f, indent=2)
print(f"Resultados guardados en {output_path}")
