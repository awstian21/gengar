import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

"""
tp_by_category_analysis.py

Analiza la tasa de colapso desde 0.80+ por categoría de mercado.
Categorías: sports, crypto, politics, other
"""

import glob
import os
import json
import requests
import pandas as pd
import numpy as np
from collections import defaultdict, Counter
import warnings
import time
warnings.filterwarnings('ignore')

BASE = r'C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades'
OUTPUT_DIR = r'D:/claude/polybot/research'

# ─── PASO 1: CARGAR DATOS (mayor muestra que el backtest anterior) ──────────────
print("=" * 70)
print("PASO 1: Cargando datos del parquet...")
print("=" * 70)

all_files = sorted(glob.glob(BASE + '/*.parquet'))
# step=40 → ~1000 archivos para mayor cobertura
sample_files = all_files[::40]
print(f"Total archivos: {len(all_files):,}")
print(f"Archivos muestra (step=40): {len(sample_files):,}")

dfs = []
for i, f in enumerate(sample_files):
    if i % 100 == 0:
        print(f"  Cargando archivo {i}/{len(sample_files)}...")
    try:
        df = pd.read_parquet(f, columns=[
            'block_number', 'maker_asset_id', 'taker_asset_id',
            'maker_amount', 'taker_amount', 'timestamp'
        ])
        dfs.append(df)
    except Exception:
        pass

trades_df = pd.concat(dfs, ignore_index=True)
print(f"Total trades cargados: {len(trades_df):,}")

# ─── PASO 2: CALCULAR PRECIO Y TOKEN_ID ──────────────────────────────────────
print("\nPASO 2: Calculando precios...")

maker_is_usdc = trades_df['maker_asset_id'].astype(str) == '0'
taker_is_usdc = trades_df['taker_asset_id'].astype(str) == '0'

res_parts = []
m = maker_is_usdc & (trades_df['taker_amount'] > 0)
df_m = trades_df[m].copy()
df_m['price'] = df_m['maker_amount'] / df_m['taker_amount']
df_m['token_id'] = df_m['taker_asset_id'].astype(str)
res_parts.append(df_m[['block_number', 'timestamp', 'price', 'token_id']])

t = taker_is_usdc & (trades_df['maker_amount'] > 0)
df_t = trades_df[t].copy()
df_t['price'] = df_t['taker_amount'] / df_t['maker_amount']
df_t['token_id'] = df_t['maker_asset_id'].astype(str)
res_parts.append(df_t[['block_number', 'timestamp', 'price', 'token_id']])

priced = pd.concat(res_parts, ignore_index=True)
priced = priced[(priced['price'] >= 0.01) & (priced['price'] <= 0.99)]
print(f"Trades con precio válido: {len(priced):,}")
print(f"Tokens únicos: {priced['token_id'].nunique():,}")

# ─── PASO 3: TRAYECTORIAS POR TOKEN ───────────────────────────────────────────
print("\nPASO 3: Reconstruyendo trayectorias...")

priced = priced.sort_values(['token_id', 'block_number'])

token_trajectories = {}
for token_id, group in priced.groupby('token_id'):
    prices = group['price'].tolist()
    blocks = group['block_number'].tolist()

    if len(prices) < 5:
        continue

    entry_price = float(np.median(prices[:3]))
    max_price = float(max(prices))
    last_price = float(prices[-1])

    if last_price >= 0.95:
        outcome = 'YES'
    elif last_price <= 0.05:
        outcome = 'NO'
    else:
        outcome = 'OPEN'

    token_trajectories[token_id] = {
        'entry_price': entry_price,
        'max_price': max_price,
        'last_price': last_price,
        'outcome': outcome,
        'n_trades': len(prices),
        'prices': prices
    }

print(f"Tokens con trayectoria válida: {len(token_trajectories):,}")
all_tokens = list(token_trajectories.keys())
oc_dist = Counter(v['outcome'] for v in token_trajectories.values())
print(f"Outcomes: {dict(oc_dist)}")

# ─── PASO 4: GAMMA API — buscar mercados por categoría ───────────────────────
print("\nPASO 4: Gamma API — buscar mercados por categoría...")

def get_markets_by_category(category, limit=500, active='false'):
    markets = []
    for offset in range(0, limit, 100):
        try:
            r = requests.get(
                'https://gamma-api.polymarket.com/markets',
                params={
                    'category': category,
                    'limit': 100,
                    'offset': offset,
                    'active': active
                },
                timeout=10
            )
            if r.status_code == 200:
                data = r.json()
                if not data:
                    break
                markets.extend(data)
                print(f"  {category} offset={offset}: {len(data)} markets")
            elif r.status_code == 403:
                print(f"  403 para {category} at offset={offset}")
                break
            else:
                print(f"  status {r.status_code} para {category} at offset={offset}")
                break
        except Exception as e:
            print(f"  Error: {e}")
            break
        time.sleep(0.2)
    return markets

def get_markets_resolved(category, limit=500):
    markets = []
    for offset in range(0, limit, 100):
        try:
            r = requests.get(
                'https://gamma-api.polymarket.com/markets',
                params={
                    'category': category,
                    'resolved': 'true',
                    'limit': 100,
                    'offset': offset,
                    'active': 'false'
                },
                timeout=10
            )
            if r.status_code == 200:
                data = r.json()
                if not data:
                    break
                markets.extend(data)
                print(f"  {category} resolved offset={offset}: {len(data)} markets")
            elif r.status_code == 403:
                print(f"  403 resolved {category}")
                break
            else:
                print(f"  status {r.status_code}")
                break
        except Exception as e:
            print(f"  Error: {e}")
            break
        time.sleep(0.2)
    return markets

# Recopilar mercados por categoría
cat_markets = {}
for cat in ['sports', 'crypto', 'politics']:
    print(f"\nBuscando categoría: {cat}")
    m1 = get_markets_by_category(cat, limit=1000)
    m2 = get_markets_resolved(cat, limit=500)
    # dedup por conditionId
    combined = {m.get('conditionId', m.get('id', i)): m for i, m in enumerate(m1 + m2)}
    cat_markets[cat] = list(combined.values())
    print(f"  Total únicos para {cat}: {len(cat_markets[cat])}")

# Extraer clobTokenIds por categoría
def extract_token_ids(markets):
    ids = set()
    for m in markets:
        # clobTokenIds puede ser string JSON o lista
        ctids = m.get('clobTokenIds')
        if ctids is None:
            continue
        if isinstance(ctids, str):
            try:
                ctids = json.loads(ctids)
            except Exception:
                ctids = [ctids]
        if isinstance(ctids, list):
            for tid in ctids:
                ids.add(str(tid))
        elif isinstance(ctids, (str, int)):
            ids.add(str(ctids))
    return ids

sports_token_ids = extract_token_ids(cat_markets.get('sports', []))
crypto_token_ids = extract_token_ids(cat_markets.get('crypto', []))
politics_token_ids = extract_token_ids(cat_markets.get('politics', []))

print(f"\nToken IDs por API:")
print(f"  sports:   {len(sports_token_ids)}")
print(f"  crypto:   {len(crypto_token_ids)}")
print(f"  politics: {len(politics_token_ids)}")

# ─── PASO 5: LOOKUP DIRECTO POR TOKEN_ID para muestra grande ──────────────────
print("\nPASO 5: Lookup Gamma API para tokens del parquet...")

# Tomar muestra de tokens del parquet para clasificar via API
sample_for_api = all_tokens[:3000]  # primeros 3000

def lookup_token_category(token_id):
    """Busca categoría de un token en Gamma API."""
    try:
        r = requests.get(
            'https://gamma-api.polymarket.com/markets',
            params={'clob_token_ids': token_id},
            timeout=5
        )
        if r.status_code == 200:
            data = r.json()
            if data:
                market = data[0]
                cat = market.get('category', '')
                question = market.get('question', market.get('title', ''))
                return cat, question
    except Exception:
        pass
    return None, None

print(f"Haciendo lookup para {min(200, len(sample_for_api))} tokens (muestra API)...")
api_categories = {}  # token_id -> category
api_questions = {}   # token_id -> question/title

for i, token_id in enumerate(sample_for_api[:200]):
    if i % 50 == 0:
        print(f"  {i}/200...")
    cat, q = lookup_token_category(token_id)
    if cat:
        api_categories[token_id] = cat.lower()
        api_questions[token_id] = q or ''
    elif q:
        api_questions[token_id] = q
    time.sleep(0.05)

print(f"API clasificó {len(api_categories)} tokens directamente")
cat_from_api = Counter(api_categories.values())
print(f"Distribución por API: {dict(cat_from_api.most_common(10))}")

# ─── PASO 6: CLASIFICACIÓN HEURÍSTICA ─────────────────────────────────────────
print("\nPASO 6: Clasificación heurística por título...")

def classify_by_title(title: str) -> str:
    t = title.lower()
    # Sports — verificar primero
    if any(k in t for k in [
        'soccer', 'football', 'nba', 'nfl', 'nhl', 'mlb', 'tennis', 'f1', 'formula',
        'match', 'game', 'goal', 'goals', 'score', 'draw', 'btts', 'both teams',
        'over', 'under', 'set ', 'championship', 'league', 'cup', 'series',
        'ufc', 'boxing', 'golf', 'rugby', 'cricket', 'esport', 'super bowl',
        'world cup', 'playoffs', 'slam', 'wimbledon', 'grand prix'
    ]):
        if 'draw' in t:
            return 'sports_draw'
        if any(k in t for k in ['over', 'under', 'o/', 'u/', 'goals', 'btts', 'both teams']):
            return 'sports_ou'
        return 'sports_other'
    # Crypto
    if any(k in t for k in [
        'bitcoin', 'btc', 'eth', 'ethereum', 'crypto', 'price above', 'price below',
        'token', 'coin', 'defi', 'nft', 'blockchain', 'sol', 'xrp', 'doge',
        'binance', 'coinbase', 'stablecoin', 'altcoin', 'market cap'
    ]):
        return 'crypto'
    # Politics
    if any(k in t for k in [
        'election', 'president', 'vote', 'senator', 'governor', 'congress',
        'primary', 'nominee', 'political', 'democrat', 'republican', 'trump',
        'biden', 'harris', 'poll', 'referendum', 'parliament', 'minister',
        'mayor', 'ballot', 'impeach', 'resign'
    ]):
        return 'politics'
    return 'other'

def classify_by_sports_subtype(title: str) -> str:
    """Subclasificacion de sports."""
    t = title.lower()
    if 'draw' in t:
        return 'sports_draw'
    if any(k in t for k in ['over', 'under', 'goals', 'btts', 'both teams', 'o/', 'u/']):
        return 'sports_ou'
    return 'sports_other'

# ─── PASO 7: ASIGNAR CATEGORÍAS A TODOS LOS TOKENS ────────────────────────────
print("\nPASO 7: Asignando categorías a todos los tokens...")

token_categories = {}  # token_id -> category string

# 1. Del API directo por token
token_categories.update(api_categories)

# 2. Tokens encontrados en listas de la API por categoría
for tid in sports_token_ids:
    if tid not in token_categories:
        token_categories[tid] = 'sports_other'

for tid in crypto_token_ids:
    if tid not in token_categories:
        token_categories[tid] = 'crypto'

for tid in politics_token_ids:
    if tid not in token_categories:
        token_categories[tid] = 'politics'

# 3. Heurístico por título (para los que tenemos preguntas)
for tid, q in api_questions.items():
    if tid not in token_categories and q:
        token_categories[tid] = classify_by_title(q)

# 4. Intentar clasificar sports por subtipo si tenemos pregunta
for tid in list(token_categories.keys()):
    if token_categories[tid] in ('sports', 'sports_other') and tid in api_questions:
        token_categories[tid] = classify_by_sports_subtype(api_questions[tid])

# 5. Para los demás, 'unknown'
for tid in all_tokens:
    if tid not in token_categories:
        token_categories[tid] = 'unknown'

cat_dist = Counter(token_categories.values())
print(f"Distribución de categorías: {dict(cat_dist.most_common(15))}")

# ─── PASO 8: ANÁLISIS POR CATEGORÍA ──────────────────────────────────────────
print("\nPASO 8: Análisis de tasa de colapso por categoría...")
print("=" * 70)

backtest_tokens = {
    k: v for k, v in token_trajectories.items()
    if v['outcome'] in ('YES', 'NO')
}
print(f"Tokens para backtest (YES/NO only): {len(backtest_tokens):,}")

def simulate_tp(prices, exit_at):
    for p in prices:
        if p >= exit_at:
            return exit_at, True
    return prices[-1], False

def analyze_category(cat_name, token_ids_in_cat):
    """
    Analiza tokens de una categoría: tasa de colapso desde 0.80/0.85/0.90
    """
    bt_tokens = {tid: backtest_tokens[tid] for tid in token_ids_in_cat
                 if tid in backtest_tokens}

    if len(bt_tokens) < 3:
        return None

    # Tokens que tocaron 0.80+
    touched_80 = [(tid, v) for tid, v in bt_tokens.items() if v['max_price'] >= 0.80]
    touched_85 = [(tid, v) for tid, v in bt_tokens.items() if v['max_price'] >= 0.85]
    touched_90 = [(tid, v) for tid, v in bt_tokens.items() if v['max_price'] >= 0.90]

    def summarize(lst):
        if not lst:
            return {'n': 0, 'yes': 0, 'no': 0, 'yes_pct': 0, 'no_pct': 0}
        n = len(lst)
        yes = sum(1 for _, v in lst if v['outcome'] == 'YES')
        no  = sum(1 for _, v in lst if v['outcome'] == 'NO')
        return {
            'n': n,
            'yes': yes,
            'no': no,
            'yes_pct': 100 * yes / n if n > 0 else 0,
            'no_pct': 100 * no / n if n > 0 else 0
        }

    r80 = summarize(touched_80)
    r85 = summarize(touched_85)
    r90 = summarize(touched_90)

    # EV comparison: hold vs TP@0.80, 0.85, 0.90
    evs = {'hold': [], 'tp80': [], 'tp85': [], 'tp90': []}
    for tid, v in bt_tokens.items():
        ep = v['entry_price']
        prices = v['prices']
        lp = v['last_price']
        evs['hold'].append(lp - ep)
        for tl, key in [(0.80, 'tp80'), (0.85, 'tp85'), (0.90, 'tp90')]:
            exit_p, _ = simulate_tp(prices, tl)
            evs[key].append(exit_p - ep)

    ev_means = {k: np.mean(v) if v else 0 for k, v in evs.items()}

    # EV threshold: NO% threshold for EV positive TP
    # Umbral = (TP - entry_medio) / (1 - entry_medio)
    # Si NO%_observado > Umbral → TP tiene EV positivo
    avg_entry = np.mean([v['entry_price'] for v in bt_tokens.values()]) if bt_tokens else 0.5

    thresholds = {}
    for tp_level in [0.80, 0.85, 0.90]:
        if avg_entry < tp_level:
            threshold = (tp_level - avg_entry) / (1.0 - avg_entry)
            thresholds[tp_level] = threshold

    return {
        'n_total': len(bt_tokens),
        'avg_entry': avg_entry,
        'touched_80': r80,
        'touched_85': r85,
        'touched_90': r90,
        'ev_means': ev_means,
        'ev_thresholds': thresholds,
    }

# Categorías a analizar
target_cats = [
    'sports_draw', 'sports_ou', 'sports_other', 'sports',
    'crypto', 'politics', 'other', 'unknown'
]

results_by_cat = {}
for cat in target_cats:
    tokens_in_cat = [tid for tid in all_tokens if token_categories.get(tid) == cat]
    if len(tokens_in_cat) < 3:
        print(f"  {cat}: solo {len(tokens_in_cat)} tokens, saltando")
        continue
    res = analyze_category(cat, tokens_in_cat)
    if res:
        results_by_cat[cat] = res
        r80 = res['touched_80']
        ev = res['ev_means']
        print(f"\n  {cat.upper()} (N_bt={res['n_total']}):")
        print(f"    Tocaron 0.80: N={r80['n']}, YES={r80['yes_pct']:.1f}%, NO={r80['no_pct']:.1f}%")
        print(f"    EV hold={ev['hold']:.4f}, tp80={ev['tp80']:.4f}, tp85={ev['tp85']:.4f}")

# ─── PASO 9: ANÁLISIS GLOBAL DE REFERENCIA ─────────────────────────────────────
print("\n\nPASO 9: Análisis global de referencia...")
print("=" * 70)

all_bt = list(backtest_tokens.values())
n_all = len(all_bt)
touched_80_all = [v for v in all_bt if v['max_price'] >= 0.80]
touched_85_all = [v for v in all_bt if v['max_price'] >= 0.85]
touched_90_all = [v for v in all_bt if v['max_price'] >= 0.90]

def pct(lst, outcome):
    if not lst: return 0
    return 100 * sum(1 for v in lst if v['outcome'] == outcome) / len(lst)

global_stats = {
    'n_total': n_all,
    'touched_80': {
        'n': len(touched_80_all),
        'yes_pct': pct(touched_80_all, 'YES'),
        'no_pct': pct(touched_80_all, 'NO')
    },
    'touched_85': {
        'n': len(touched_85_all),
        'yes_pct': pct(touched_85_all, 'YES'),
        'no_pct': pct(touched_85_all, 'NO')
    },
    'touched_90': {
        'n': len(touched_90_all),
        'yes_pct': pct(touched_90_all, 'YES'),
        'no_pct': pct(touched_90_all, 'NO')
    }
}

print(f"Global (N={n_all}):")
print(f"  Tocaron 0.80: N={global_stats['touched_80']['n']}, "
      f"YES={global_stats['touched_80']['yes_pct']:.1f}%, "
      f"NO={global_stats['touched_80']['no_pct']:.1f}%")
print(f"  Tocaron 0.85: N={global_stats['touched_85']['n']}, "
      f"YES={global_stats['touched_85']['yes_pct']:.1f}%, "
      f"NO={global_stats['touched_85']['no_pct']:.1f}%")
print(f"  Tocaron 0.90: N={global_stats['touched_90']['n']}, "
      f"YES={global_stats['touched_90']['yes_pct']:.1f}%, "
      f"NO={global_stats['touched_90']['no_pct']:.1f}%")

# ─── PASO 10: TABLA COMPARATIVA COMPLETA ──────────────────────────────────────
print("\n\nPASO 10: Tabla comparativa completa...")
print("=" * 70)

print(f"\n{'Categoría':<18} {'N':<6} {'At 0.80: N':<12} {'YES%':<8} {'NO%':<8} {'TP80 mejor?':<12} {'EV Hold':<10} {'EV TP80':<10}")
print("-" * 90)

# Global primero
g = global_stats
g80 = g['touched_80']
print(f"{'GLOBAL':<18} {n_all:<6} {g80['n']:<12} {g80['yes_pct']:<8.1f} {g80['no_pct']:<8.1f}")

summary_table = []
for cat, res in sorted(results_by_cat.items()):
    r80 = res['touched_80']
    ev = res['ev_means']
    tp_better = ev['tp80'] > ev['hold']
    th80 = res['ev_thresholds'].get(0.80, None)
    ev_positive = (r80['no_pct'] / 100 > th80) if (r80['n'] > 0 and th80 is not None) else False

    print(f"{cat:<18} {res['n_total']:<6} {r80['n']:<12} {r80['yes_pct']:<8.1f} "
          f"{r80['no_pct']:<8.1f} {'SI' if tp_better else 'NO':<12} "
          f"{ev['hold']:<10.4f} {ev['tp80']:<10.4f}")

    summary_table.append({
        'category': cat,
        'n_backtest': res['n_total'],
        'avg_entry': res['avg_entry'],
        'n_touched_80': r80['n'],
        'yes_pct_80': r80['yes_pct'],
        'no_pct_80': r80['no_pct'],
        'n_touched_85': res['touched_85']['n'],
        'yes_pct_85': res['touched_85']['yes_pct'],
        'no_pct_85': res['touched_85']['no_pct'],
        'ev_hold': ev['hold'],
        'ev_tp80': ev['tp80'],
        'ev_tp85': ev['tp85'],
        'tp80_better': tp_better,
        'ev_threshold_80': th80,
        'ev_positive_tp80': ev_positive,
    })

# ─── GUARDAR RESULTADOS JSON ───────────────────────────────────────────────────
output_data = {
    'global': global_stats,
    'by_category': results_by_cat,
    'summary_table': summary_table,
    'api_stats': {
        'sports_token_ids_found': len(sports_token_ids),
        'crypto_token_ids_found': len(crypto_token_ids),
        'politics_token_ids_found': len(politics_token_ids),
        'tokens_classified_by_api': len(api_categories),
        'category_distribution': dict(Counter(token_categories.values()).most_common(20))
    }
}

with open(os.path.join(OUTPUT_DIR, 'tp_by_category_results.json'), 'w', encoding='utf-8') as f:
    json.dump(output_data, f, indent=2, default=str)

print("\nResultados guardados en tp_by_category_results.json")
print("\nDONE.")
