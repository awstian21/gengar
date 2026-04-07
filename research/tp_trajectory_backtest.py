import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

"""
tp_trajectory_backtest.py

Profit-Taking Trajectory Backtest for Polymarket
=================================================
Analiza si hacer TP parcial/total tiene EV positivo cuando ya estás en ganancia.

El problema: entraste a 0.10, el precio subió a 0.80.
- Upside restante: +$0.20 (25%)
- Downside desde aquí: -$0.80 (100%)
- Risk/Reward ratio = 4:1 en contra

¿Vale la pena hacer TP?
"""

import glob
import os
import sys
import json
import pandas as pd
import numpy as np
from collections import defaultdict
import warnings
warnings.filterwarnings('ignore')

# ─── CONFIG ────────────────────────────────────────────────────────────────────
BASE = r'C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades'
OUTPUT_DIR = r'D:/claude/polybot/research'
PYTHON = r'C:/Users/W10/gengar-haunter/prediction-market-analysis/.venv/Scripts/python.exe'

# Muestra: cada 81 archivos → ~500 archivos de 40,454
STEP = 81

# ─── PASO 1: CARGAR DATOS ───────────────────────────────────────────────────────
print("=" * 70)
print("PASO 1: Cargando datos...")
print("=" * 70)

all_files = sorted(glob.glob(BASE + '/*.parquet'))
sample_files = all_files[::STEP]
print(f"Total archivos: {len(all_files):,}")
print(f"Archivos muestra (step={STEP}): {len(sample_files):,}")

dfs = []
for i, f in enumerate(sample_files):
    if i % 50 == 0:
        print(f"  Cargando archivo {i}/{len(sample_files)}...")
    try:
        df = pd.read_parquet(f, columns=[
            'block_number', 'maker_asset_id', 'taker_asset_id',
            'maker_amount', 'taker_amount', 'timestamp'
        ])
        dfs.append(df)
    except Exception as e:
        pass

trades_df = pd.concat(dfs, ignore_index=True)
print(f"Total trades cargados: {len(trades_df):,}")

# ─── PASO 2: CALCULAR PRECIO Y TOKEN_ID ──────────────────────────────────────
print("\nPASO 2: Calculando precios...")

def calc_price_and_token(df):
    """
    Si maker_asset_id == '0': USDC es el maker_asset → el maker vende USDC por tokens
        price = maker_amount (USDC) / taker_amount (tokens)  → precio por token
        token_id = taker_asset_id
    Si taker_asset_id == '0': USDC es el taker_asset → el maker vende tokens por USDC
        price = taker_amount (USDC) / maker_amount (tokens)  → precio por token
        token_id = maker_asset_id
    """
    results = []
    maker_is_usdc = df['maker_asset_id'].astype(str) == '0'
    taker_is_usdc = df['taker_asset_id'].astype(str) == '0'

    # Case 1: maker_asset = USDC, taker_asset = token
    m = maker_is_usdc & (df['taker_amount'] > 0)
    df_m = df[m].copy()
    df_m['price'] = df_m['maker_amount'] / df_m['taker_amount']
    df_m['token_id'] = df_m['taker_asset_id'].astype(str)
    results.append(df_m[['block_number', 'timestamp', 'price', 'token_id']])

    # Case 2: taker_asset = USDC, maker_asset = token
    t = taker_is_usdc & (df['maker_amount'] > 0)
    df_t = df[t].copy()
    df_t['price'] = df_t['taker_amount'] / df_t['maker_amount']
    df_t['token_id'] = df_t['maker_asset_id'].astype(str)
    results.append(df_t[['block_number', 'timestamp', 'price', 'token_id']])

    return pd.concat(results, ignore_index=True)

priced = calc_price_and_token(trades_df)

# Filtrar precios razonables [0.01, 0.99]
priced = priced[(priced['price'] >= 0.01) & (priced['price'] <= 0.99)]
print(f"Trades con precio válido: {len(priced):,}")
print(f"Tokens únicos: {priced['token_id'].nunique():,}")

# ─── PASO 3: RECONSTRUIR TRAYECTORIAS POR TOKEN ─────────────────────────────
print("\nPASO 3: Reconstruyendo trayectorias por token...")

# Ordenar por block_number
priced = priced.sort_values(['token_id', 'block_number'])

token_trajectories = {}
skipped = 0

for token_id, group in priced.groupby('token_id'):
    prices = group['price'].tolist()
    blocks = group['block_number'].tolist()

    if len(prices) < 5:
        skipped += 1
        continue

    # Precio de entrada: mediana de los primeros 3 trades
    first_prices = prices[:3]
    entry_price = float(np.median(first_prices))

    # Precio máximo alcanzado
    max_price = float(max(prices))

    # Precio final (resolución)
    last_price = float(prices[-1])

    # Determinar outcome
    if last_price >= 0.95:
        outcome = 'YES'
    elif last_price <= 0.05:
        outcome = 'NO'
    else:
        outcome = 'OPEN'

    # Guardar toda la trayectoria (hasta 100 puntos)
    trajectory = list(zip(blocks[:100], prices[:100]))

    token_trajectories[token_id] = {
        'entry_price': entry_price,
        'max_price': max_price,
        'last_price': last_price,
        'outcome': outcome,
        'n_trades': len(prices),
        'trajectory': trajectory,
        'prices': prices  # lista completa para simulación
    }

print(f"Tokens con trayectoria válida: {len(token_trajectories):,}")
print(f"Tokens descartados (< 5 trades): {skipped:,}")

# Distribución de outcomes
outcomes = [v['outcome'] for v in token_trajectories.values()]
from collections import Counter
oc = Counter(outcomes)
print(f"Outcomes: YES={oc['YES']:,} ({100*oc['YES']/len(outcomes):.1f}%), "
      f"NO={oc['NO']:,} ({100*oc['NO']/len(outcomes):.1f}%), "
      f"OPEN={oc['OPEN']:,} ({100*oc['OPEN']/len(outcomes):.1f}%)")

# ─── PASO 4: CLASIFICAR POR CATEGORÍA (heurístico) ────────────────────────────
print("\nPASO 4: Clasificando tokens por categoría...")

# Para clasificar, intentamos Gamma API con una muestra pequeña
# luego usamos heurísticos basados en token_id si la API falla

def classify_by_question(question: str) -> str:
    q = question.lower()
    if any(k in q for k in ['soccer', 'football', 'nba', 'nfl', 'match', 'game', 'win',
                              'goal', 'score', 'over', 'under', 'btts', 'league',
                              'cup', 'champion', 'player', 'team', 'sport']):
        return 'sports'
    if any(k in q for k in ['bitcoin', 'btc', 'eth', 'ethereum', 'crypto', 'price',
                              'token', 'coin', 'defi', 'nft', 'blockchain']):
        return 'crypto'
    if any(k in q for k in ['election', 'president', 'vote', 'political', 'party',
                              'senate', 'house', 'congress', 'government', 'democrat',
                              'republican', 'trump', 'biden', 'poll']):
        return 'politics'
    if any(k in q for k in ['award', 'oscar', 'grammy', 'celebrity', 'movie', 'music']):
        return 'entertainment'
    return 'other'

# Muestra tokens para API lookup
import requests

token_categories = {}
sample_tokens = list(token_trajectories.keys())[:300]

print(f"Intentando Gamma API para {len(sample_tokens)} tokens...")
api_success = 0
api_fail = 0

for token_id in sample_tokens[:50]:  # solo 50 para no bloquear
    try:
        r = requests.get(
            f'https://gamma-api.polymarket.com/markets?clob_token_ids={token_id}',
            timeout=5
        )
        if r.status_code == 200:
            data = r.json()
            if data and len(data) > 0:
                cat = data[0].get('category', '')
                question = data[0].get('question', '')
                if cat:
                    token_categories[token_id] = cat.lower()
                elif question:
                    token_categories[token_id] = classify_by_question(question)
                api_success += 1
            else:
                api_fail += 1
        else:
            api_fail += 1
    except:
        api_fail += 1

print(f"API éxito: {api_success}, fallos: {api_fail}")
print(f"Tokens clasificados por API: {len(token_categories)}")

# Para todos los demás, usar 'unknown'
for token_id in token_trajectories:
    if token_id not in token_categories:
        token_categories[token_id] = 'unknown'

# Distribución de categorías
cat_dist = Counter(token_categories.values())
print("Distribución categorías:", dict(cat_dist.most_common(10)))

# ─── PASO 5: ANÁLISIS DE TRAYECTORIAS ─────────────────────────────────────────
print("\nPASO 5: Analizando trayectorias (escenarios de entrada/peak)...")

# Escenarios: entry_price < X, max_price > Y, outcome conocido
scenarios = []
ENTRY_THRESHOLDS = [0.20, 0.30, 0.40, 0.50]
PEAK_THRESHOLDS  = [0.65, 0.70, 0.75, 0.80, 0.85, 0.90]

scenario_results = defaultdict(lambda: {'YES': 0, 'NO': 0, 'OPEN': 0, 'total': 0})

for token_id, traj in token_trajectories.items():
    ep = traj['entry_price']
    mp = traj['max_price']
    oc = traj['outcome']

    for et in ENTRY_THRESHOLDS:
        for pt in PEAK_THRESHOLDS:
            if ep < et and mp > pt:
                key = f'entry<{et}_peak>{pt}'
                scenario_results[key][oc] += 1
                scenario_results[key]['total'] += 1

print("\nTabla de Trayectorias:")
print(f"{'Escenario':<30} {'N':<8} {'YES%':<8} {'NO%':<8} {'OPEN%':<8}")
print("-" * 60)

scenario_table = []
for key, counts in sorted(scenario_results.items()):
    total = counts['total']
    if total < 10:
        continue
    yes_pct = 100 * counts['YES'] / total
    no_pct  = 100 * counts['NO'] / total
    op_pct  = 100 * counts['OPEN'] / total
    print(f"{key:<30} {total:<8} {yes_pct:<8.1f} {no_pct:<8.1f} {op_pct:<8.1f}")
    scenario_table.append({
        'scenario': key,
        'N': total,
        'YES_pct': yes_pct,
        'NO_pct': no_pct,
        'OPEN_pct': op_pct
    })

# ─── PASO 6: SIMULAR ESTRATEGIAS DE TP ────────────────────────────────────────
print("\n\nPASO 6: Simulando estrategias de Profit-Taking...")
print("=" * 70)

def simulate_tp_strategy(prices, entry_price, strategy):
    """
    Simula una estrategia de TP sobre una trayectoria de precios.
    Devuelve el precio de salida efectivo.

    Si la estrategia NO activa TP, el precio de salida es el último precio.
    """
    if strategy == 'hold_to_expiry':
        return prices[-1], False  # (exit_price, tp_triggered)

    # Recorrer la trayectoria en orden
    for price in prices:

        # TP basado en precio absoluto
        if 'exit_at' in strategy and 'min_return_multiple' not in strategy and 'require_entry_below' not in strategy:
            if price >= strategy['exit_at']:
                return strategy['exit_at'], True

        # TP basado en múltiplo de retorno
        if 'min_return_multiple' in strategy:
            multiple = price / entry_price if entry_price > 0 else 0
            if multiple >= strategy['min_return_multiple']:
                return price, True

        # TP basado en risk/reward ratio
        # rr_ratio = upside / downside = (1-p) / p
        # TP cuando rr_ratio < max_rr_ratio
        if 'max_rr_ratio' in strategy:
            if price > 0:
                rr_ratio = (1 - price) / price  # upside/downside
                if rr_ratio < strategy['max_rr_ratio']:
                    return price, True

        # TP inteligente: entry bajo + precio actual alto
        if 'require_entry_below' in strategy and 'exit_at' in strategy:
            if entry_price < strategy['require_entry_below']:
                if price >= strategy['exit_at']:
                    return strategy['exit_at'], True

    # Si no activó TP, sale al último precio
    return prices[-1], False


TP_STRATEGIES = {
    'hold_to_expiry': 'hold_to_expiry',

    # TP por precio absoluto
    'tp_75': {'exit_at': 0.75},
    'tp_80': {'exit_at': 0.80},
    'tp_85': {'exit_at': 0.85},
    'tp_90': {'exit_at': 0.90},

    # TP por múltiplo de retorno
    'tp_3x': {'min_return_multiple': 3.0},
    'tp_5x': {'min_return_multiple': 5.0},
    'tp_7x': {'min_return_multiple': 7.0},

    # TP por risk/reward ratio
    # rr < 0.5 → precio > 0.667 (1-p)/p = 0.5 → p = 0.667
    # rr < 0.3 → precio > 0.769
    # rr < 0.25 → precio > 0.80
    'tp_rr_0.5':  {'max_rr_ratio': 0.50},   # exit cuando precio > 0.667
    'tp_rr_0.3':  {'max_rr_ratio': 0.30},   # exit cuando precio > 0.769
    'tp_rr_0.25': {'max_rr_ratio': 0.25},   # exit cuando precio > 0.80

    # TP inteligente: solo si entraste bajo
    'tp_smart_entry20_exit75': {'require_entry_below': 0.20, 'exit_at': 0.75},
    'tp_smart_entry30_exit80': {'require_entry_below': 0.30, 'exit_at': 0.80},
    'tp_smart_entry40_exit85': {'require_entry_below': 0.40, 'exit_at': 0.85},
    'tp_smart_entry50_exit85': {'require_entry_below': 0.50, 'exit_at': 0.85},
}

# Calcular EV por estrategia
# EV = exit_price - entry_price (ganancias netas por acción)
# Normalizado a 1 share por trade

def calc_ev(prices, entry_price, strategy_def):
    exit_price, triggered = simulate_tp_strategy(prices, entry_price, strategy_def)
    # Cap between 0 and 1
    exit_price = min(max(exit_price, 0.0), 1.0)
    return exit_price - entry_price, exit_price, triggered

# Solo tokens con outcome conocido (YES o NO) para backtest limpio
backtest_tokens = {
    k: v for k, v in token_trajectories.items()
    if v['outcome'] in ('YES', 'NO')
}
print(f"Tokens para backtest (YES/NO only): {len(backtest_tokens):,}")

# Resultados por estrategia
strategy_results = defaultdict(lambda: {
    'profits': [], 'tp_triggered': 0, 'total': 0
})

for token_id, traj in backtest_tokens.items():
    prices = traj['prices']
    entry = traj['entry_price']

    if len(prices) < 5:
        continue

    for strat_name, strat_def in TP_STRATEGIES.items():
        ev, exit_p, triggered = calc_ev(prices, entry, strat_def)
        strategy_results[strat_name]['profits'].append(ev)
        strategy_results[strat_name]['total'] += 1
        if triggered:
            strategy_results[strat_name]['tp_triggered'] += 1

print("\nTabla de Estrategias de TP (todos los tokens YES/NO):")
print(f"{'Estrategia':<35} {'N':<8} {'TP%':<8} {'EV_medio':<12} {'EV_median':<12} {'Win%':<8}")
print("-" * 85)

strategy_table = []
for strat_name, res in strategy_results.items():
    profits = np.array(res['profits'])
    n = len(profits)
    if n == 0:
        continue
    tp_pct = 100 * res['tp_triggered'] / n
    ev_mean = np.mean(profits)
    ev_med  = np.median(profits)
    win_pct = 100 * np.mean(profits > 0)
    print(f"{strat_name:<35} {n:<8} {tp_pct:<8.1f} {ev_mean:<12.4f} {ev_med:<12.4f} {win_pct:<8.1f}")
    strategy_table.append({
        'strategy': strat_name,
        'N': n,
        'TP_triggered_pct': tp_pct,
        'EV_mean': ev_mean,
        'EV_median': ev_med,
        'Win_pct': win_pct
    })

# ─── PASO 7: ANÁLISIS PROFUNDO - TOKENS QUE TOCARON 0.80+ ───────────────────
print("\n\nPASO 7: Análisis de tokens que alguna vez tocaron 0.80+...")
print("=" * 70)

# Tokens que llegaron a 0.80+ habiendo entrado bajo
touched_80_scenarios = {
    'entry<0.30_peak>0.80': [],
    'entry<0.40_peak>0.80': [],
    'entry<0.50_peak>0.80': [],
    'entry<0.30_peak>0.70': [],
}

for token_id, traj in backtest_tokens.items():
    ep = traj['entry_price']
    mp = traj['max_price']
    oc = traj['outcome']

    for key, lst in touched_80_scenarios.items():
        parts = key.split('_')
        entry_thresh = float(parts[0].replace('entry<', ''))
        peak_thresh  = float(parts[1].replace('peak>', ''))
        if ep < entry_thresh and mp > peak_thresh:
            lst.append((token_id, ep, mp, oc, traj['last_price']))

print("\nEscenarios criticos (entry bajo -> peak alto -> outcome):")
for key, tokens in touched_80_scenarios.items():
    if not tokens:
        continue
    n = len(tokens)
    outcomes_here = Counter([t[3] for t in tokens])
    yes_pct = 100 * outcomes_here['YES'] / n
    no_pct  = 100 * outcomes_here['NO'] / n

    # Calcular EV de hold vs TP@0.80
    ev_hold = []
    ev_tp80 = []

    for token_id, ep, mp, oc, lp in tokens:
        traj = token_trajectories[token_id]
        prices = traj['prices']

        # Hold EV
        exit_hold = lp
        ev_hold.append(exit_hold - ep)

        # TP @ 0.80
        exit_tp, triggered = simulate_tp_strategy(prices, ep, {'exit_at': 0.80})
        ev_tp80.append(exit_tp - ep)

    ev_hold_mean = np.mean(ev_hold)
    ev_tp80_mean = np.mean(ev_tp80)
    delta = ev_tp80_mean - ev_hold_mean

    print(f"\n{key}: N={n}, YES={yes_pct:.1f}%, NO={no_pct:.1f}%")
    print(f"  EV Hold:    {ev_hold_mean:.4f}")
    print(f"  EV TP@0.80: {ev_tp80_mean:.4f}")
    print(f"  Delta TP-Hold: {delta:+.4f} ({'TP MEJOR' if delta > 0 else 'HOLD MEJOR'})")

# ─── PASO 8: ANÁLISIS POR CATEGORÍA ──────────────────────────────────────────
print("\n\nPASO 8: Análisis por categoría de mercado...")
print("=" * 70)

# Agrupar tokens por categoría
cat_tokens = defaultdict(list)
for token_id in backtest_tokens:
    cat = token_categories.get(token_id, 'unknown')
    cat_tokens[cat].append(token_id)

for cat, token_list in sorted(cat_tokens.items()):
    if len(token_list) < 20:
        continue

    print(f"\nCategoría: {cat.upper()} (N={len(token_list)})")

    # Tokens que tocaron 0.80+ habiendo entrado < 0.40
    reached_80 = [
        t for t in token_list
        if token_trajectories[t]['entry_price'] < 0.40
        and token_trajectories[t]['max_price'] > 0.80
    ]

    if reached_80:
        outcomes_here = Counter([token_trajectories[t]['outcome'] for t in reached_80])
        n = len(reached_80)
        yes_pct = 100 * outcomes_here['YES'] / n
        no_pct  = 100 * outcomes_here['NO'] / n

        # EV comparado para esta categoría
        evs_hold = []
        evs_tp80 = []
        for t in reached_80:
            traj = token_trajectories[t]
            ep = traj['entry_price']
            prices = traj['prices']
            lp = traj['last_price']

            evs_hold.append(lp - ep)
            exit_tp, _ = simulate_tp_strategy(prices, ep, {'exit_at': 0.80})
            evs_tp80.append(exit_tp - ep)

        ev_hold_cat = np.mean(evs_hold)
        ev_tp80_cat = np.mean(evs_tp80)
        delta_cat = ev_tp80_cat - ev_hold_cat

        print(f"  Tokens entry<0.40 que tocaron 0.80+: {n}")
        print(f"  YES: {yes_pct:.1f}%, NO: {no_pct:.1f}%")
        print(f"  EV Hold={ev_hold_cat:.4f}, EV TP@0.80={ev_tp80_cat:.4f}, Delta={delta_cat:+.4f}")
        print(f"  {'>>> TP ES MEJOR <<<' if delta_cat > 0 else '>>> HOLD ES MEJOR <<<'}")

    # Todos los tokens de la categoría: comparar estrategias
    strat_evs = {}
    for strat_name, strat_def in TP_STRATEGIES.items():
        evs = []
        for t in token_list:
            traj = token_trajectories[t]
            ep = traj['entry_price']
            prices = traj['prices']
            ev, _, _ = calc_ev(prices, ep, strat_def)
            evs.append(ev)
        strat_evs[strat_name] = np.mean(evs)

    best_strat = max(strat_evs, key=strat_evs.get)
    print(f"  Mejor estrategia para {cat}: {best_strat} (EV={strat_evs[best_strat]:.4f})")

# ─── PASO 9: CASOS ESPECÍFICOS ────────────────────────────────────────────────
print("\n\nPASO 9: Casos específicos de interés...")
print("=" * 70)

# Caso A: Entry < 0.30, max > 0.75, colapso (NO)
case_A = [(k, v) for k, v in backtest_tokens.items()
          if v['entry_price'] < 0.30 and v['max_price'] > 0.75 and v['outcome'] == 'NO']
print(f"\nCaso A (entry<0.30, max>0.75, colapso): {len(case_A)} tokens")
if case_A:
    avg_entry = np.mean([v['entry_price'] for _, v in case_A])
    avg_max   = np.mean([v['max_price'] for _, v in case_A])
    avg_loss_hold = np.mean([v['last_price'] - v['entry_price'] for _, v in case_A])
    avg_gain_tp80 = np.mean([0.80 - v['entry_price'] for _, v in case_A if v['max_price'] >= 0.80])
    n_reached_80 = sum(1 for _, v in case_A if v['max_price'] >= 0.80)
    print(f"  Entrada media: {avg_entry:.3f}, Peak medio: {avg_max:.3f}")
    print(f"  EV si hold hasta expiración: {avg_loss_hold:.4f}")
    print(f"  Tokens que llegaron a >= 0.80: {n_reached_80} ({100*n_reached_80/len(case_A):.1f}%)")
    if n_reached_80 > 0:
        print(f"  Si hubieran hecho TP@0.80: habrían ganado ~{avg_gain_tp80:.4f} en promedio")

# Caso B: Entry < 0.30, max > 0.75, resolve YES
case_B = [(k, v) for k, v in backtest_tokens.items()
          if v['entry_price'] < 0.30 and v['max_price'] > 0.75 and v['outcome'] == 'YES']
print(f"\nCaso B (entry<0.30, max>0.75, resolve YES): {len(case_B)} tokens")
if case_B:
    avg_entry_B = np.mean([v['entry_price'] for _, v in case_B])
    ev_hold_B   = np.mean([v['last_price'] - v['entry_price'] for _, v in case_B])
    ev_tp80_B   = np.mean([min(0.80, v['max_price']) - v['entry_price']
                           for _, v in case_B if v['max_price'] >= 0.80])
    n_reached_80_B = sum(1 for _, v in case_B if v['max_price'] >= 0.80)
    print(f"  Entrada media: {avg_entry_B:.3f}")
    print(f"  EV si hold (correcto): {ev_hold_B:.4f}")
    print(f"  Tokens que llegaron a >= 0.80: {n_reached_80_B} ({100*n_reached_80_B/len(case_B):.1f}%)")
    if n_reached_80_B > 0:
        print(f"  Si hubieran hecho TP@0.80: solo {ev_tp80_B:.4f} (habría perdido upside)")

# Ratio global: de todos los que tocaron 0.80, ¿cuántos colapsaron?
all_touched_80 = [v for v in backtest_tokens.values() if v['max_price'] >= 0.80]
if all_touched_80:
    n_t80 = len(all_touched_80)
    n_yes  = sum(1 for v in all_touched_80 if v['outcome'] == 'YES')
    n_no   = sum(1 for v in all_touched_80 if v['outcome'] == 'NO')
    print(f"\nRatio global para tokens que tocaron 0.80:")
    print(f"  Total: {n_t80}")
    print(f"  Resolvieron YES: {n_yes} ({100*n_yes/n_t80:.1f}%)")
    print(f"  Colapsaron (NO): {n_no} ({100*n_no/n_t80:.1f}%)")

# ─── PASO 10: UMBRAL ÓPTIMO DE RISK/REWARD POR ENTRY ──────────────────────────
print("\n\nPASO 10: Análisis de umbral óptimo de TP...")
print("=" * 70)

# Para cada nivel de entrada, encontrar el umbral de TP que maximiza EV
ENTRY_BUCKETS = [(0, 0.20), (0.20, 0.30), (0.30, 0.40), (0.40, 0.50)]
TP_LEVELS = [0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 1.0]

print(f"\n{'Entry bucket':<20}", end='')
for tl in TP_LEVELS:
    print(f"  TP@{tl:.2f}", end='')
print()
print("-" * 110)

optimal_table = []
for lo, hi in ENTRY_BUCKETS:
    bucket_tokens = [
        (k, v) for k, v in backtest_tokens.items()
        if lo <= v['entry_price'] < hi
    ]
    if len(bucket_tokens) < 10:
        continue

    print(f"entry [{lo:.2f},{hi:.2f}) N={len(bucket_tokens):<6}", end='')

    evs_by_tp = {}
    for tl in TP_LEVELS:
        evs = []
        for token_id, traj in bucket_tokens:
            prices = traj['prices']
            ep = traj['entry_price']
            if tl >= 1.0:
                exit_p = traj['last_price']
            else:
                strat = {'exit_at': tl}
                exit_p, _ = simulate_tp_strategy(prices, ep, strat)
            evs.append(exit_p - ep)
        ev_mean = np.mean(evs)
        evs_by_tp[tl] = ev_mean
        print(f"  {ev_mean:+.4f}", end='')

    best_tp = max(evs_by_tp, key=evs_by_tp.get)
    print(f"  → óptimo={best_tp:.2f}")

    optimal_table.append({
        'entry_bucket': f'[{lo},{hi})',
        'N': len(bucket_tokens),
        'ev_by_tp': evs_by_tp,
        'optimal_tp': best_tp
    })

# ─── GUARDAR RESULTADOS ────────────────────────────────────────────────────────
print("\n\nGuardando resultados...")

results_data = {
    'total_tokens': len(token_trajectories),
    'backtest_tokens': len(backtest_tokens),
    'scenario_table': scenario_table,
    'strategy_table': strategy_table,
    'optimal_table': optimal_table,
    'case_A_count': len(case_A),
    'case_B_count': len(case_B),
    'all_touched_80': {
        'total': len(all_touched_80) if all_touched_80 else 0,
        'yes': sum(1 for v in all_touched_80 if v['outcome'] == 'YES') if all_touched_80 else 0,
        'no': sum(1 for v in all_touched_80 if v['outcome'] == 'NO') if all_touched_80 else 0,
    }
}

with open(os.path.join(OUTPUT_DIR, 'tp_results.json'), 'w') as f:
    json.dump(results_data, f, indent=2, default=str)

print("Resultados guardados en tp_results.json")
print("\nDONE.")
