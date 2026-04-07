import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

"""
tp_by_category_v2.py

Clasificación completa por heurístico de título para todos los tokens del parquet.
Usa Gamma API para obtener títulos, luego clasifica con keywords.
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
import random
warnings.filterwarnings('ignore')

BASE = r'C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades'
OUTPUT_DIR = r'D:/claude/polybot/research'

# ─── PASO 1: CARGAR DATOS ──────────────────────────────────────────────────────
print("=" * 70)
print("PASO 1: Cargando datos parquet...")
print("=" * 70)

all_files = sorted(glob.glob(BASE + '/*.parquet'))
sample_files = all_files[::40]  # ~1012 archivos
print(f"Archivos muestra: {len(sample_files)}")

dfs = []
for i, f in enumerate(sample_files):
    if i % 200 == 0:
        print(f"  {i}/{len(sample_files)}...")
    try:
        df = pd.read_parquet(f, columns=[
            'block_number', 'maker_asset_id', 'taker_asset_id',
            'maker_amount', 'taker_amount'
        ])
        dfs.append(df)
    except Exception:
        pass

trades_df = pd.concat(dfs, ignore_index=True)
print(f"Total trades: {len(trades_df):,}")

# ─── PASO 2: PRECIOS Y TRAYECTORIAS ───────────────────────────────────────────
print("\nPASO 2: Calculando precios y trayectorias...")

maker_is_usdc = trades_df['maker_asset_id'].astype(str) == '0'
taker_is_usdc = trades_df['taker_asset_id'].astype(str) == '0'

res_parts = []
m = maker_is_usdc & (trades_df['taker_amount'] > 0)
df_m = trades_df[m].copy()
df_m['price'] = df_m['maker_amount'] / df_m['taker_amount']
df_m['token_id'] = df_m['taker_asset_id'].astype(str)
res_parts.append(df_m[['block_number', 'price', 'token_id']])

t = taker_is_usdc & (trades_df['maker_amount'] > 0)
df_t = trades_df[t].copy()
df_t['price'] = df_t['taker_amount'] / df_t['maker_amount']
df_t['token_id'] = df_t['maker_asset_id'].astype(str)
res_parts.append(df_t[['block_number', 'price', 'token_id']])

priced = pd.concat(res_parts, ignore_index=True)
priced = priced[(priced['price'] >= 0.01) & (priced['price'] <= 0.99)]
priced = priced.sort_values(['token_id', 'block_number'])

print(f"Trades válidos: {len(priced):,}, tokens únicos: {priced['token_id'].nunique():,}")

token_trajectories = {}
for token_id, group in priced.groupby('token_id'):
    prices = group['price'].tolist()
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

all_tokens = list(token_trajectories.keys())
print(f"Tokens con trayectoria: {len(all_tokens):,}")
oc_dist = Counter(v['outcome'] for v in token_trajectories.values())
print(f"Outcomes: {dict(oc_dist)}")

# ─── PASO 3: GAMMA API — obtener títulos para muestra grande ──────────────────
print("\nPASO 3: Gamma API — obtener títulos para muestra de tokens...")

def get_question_for_token(token_id, session):
    try:
        r = session.get(
            'https://gamma-api.polymarket.com/markets',
            params={'clob_token_ids': token_id},
            timeout=5
        )
        if r.status_code == 200 and r.json():
            m = r.json()[0]
            return m.get('question', m.get('title', ''))
    except Exception:
        pass
    return None

# Muestra priorizada: tokens con outcome YES/NO (los que usamos para backtest)
# y que tengan max_price cerca de 0.80 (los más interesantes)
priority_tokens = [
    tid for tid, v in token_trajectories.items()
    if v['outcome'] in ('YES', 'NO') and v['max_price'] >= 0.70
]
# + muestra aleatoria de todos los tokens
random.seed(42)
random_sample = random.sample(all_tokens, min(5000, len(all_tokens)))
sample_for_api = list(dict.fromkeys(priority_tokens[:2000] + random_sample))[:5000]

print(f"Consultando API para {len(sample_for_api)} tokens...")
token_questions = {}

session = requests.Session()
for i, token_id in enumerate(sample_for_api):
    if i % 500 == 0:
        print(f"  {i}/{len(sample_for_api)}, clasificados: {len(token_questions)}")
    q = get_question_for_token(token_id, session)
    if q:
        token_questions[token_id] = q
    time.sleep(0.03)  # ~33 req/s

print(f"Preguntas obtenidas: {len(token_questions)}")

# ─── PASO 4: CLASIFICACIÓN POR TÍTULO ─────────────────────────────────────────
print("\nPASO 4: Clasificando por heurístico de título...")

def classify_title(title: str) -> str:
    """
    Devuelve una de: sports_draw, sports_ou, sports_other, crypto, politics, other
    """
    t = title.lower()

    # ── Sports keywords ──
    SPORTS_GENERIC = [
        'nba', 'nfl', 'nhl', 'mlb', 'ufc', 'boxing', 'golf', 'rugby', 'cricket',
        'f1', 'formula 1', 'grand prix', 'wimbledon', 'super bowl', 'world cup',
        'champions league', 'premier league', 'la liga', 'bundesliga', 'serie a',
        'championship', 'playoffs', 'semifinal', 'final', 'tournament',
        'match', 'game winner', 'beat', 'defeat',
        'goal', 'goals', 'score', 'set ', 'tennis', 'wimbledon',
        'soccer', 'football match', 'copa', 'euro ', 'liga',
        'ballon', "d'or", 'mvp', 'roster', 'transfer',
        'orioles', 'yankees', 'dodgers', 'mets', 'red sox', 'cubs', 'astros',
        'lakers', 'celtics', 'warriors', 'heat', 'bulls', 'knicks',
        ' vs ', 'esport', 'lol:', 'fnatic', 'g2 ', 'team liquid',
    ]
    SPORTS_DRAW_KEYS = ['draw', 'tie', 'tied']
    SPORTS_OU_KEYS   = [
        'over', 'under', 'btts', 'both teams', 'o/', 'u/',
        'more than', 'less than', 'at least', 'scored',
    ]

    is_sports = any(k in t for k in SPORTS_GENERIC)
    # vs. match pattern (Team A vs Team B)
    if ' vs ' in t or ' vs. ' in t:
        is_sports = True

    if is_sports:
        if any(k in t for k in SPORTS_DRAW_KEYS):
            return 'sports_draw'
        if any(k in t for k in SPORTS_OU_KEYS):
            return 'sports_ou'
        return 'sports_other'

    # ── Crypto keywords ──
    CRYPTO_KEYS = [
        'bitcoin', 'btc', 'ethereum', 'eth', 'solana', 'sol', 'xrp', 'ripple',
        'doge', 'dogecoin', 'crypto', 'defi', 'nft', 'blockchain', 'altcoin',
        'coinbase', 'binance', 'token', 'market cap', 'stablecoin',
        'price above', 'price below', 'price between', 'up or down',
        '$150', '$200', '$100', '$50k', '$60k', '$70k', '$80k', '$90k',
        'reach $', 'hit $', 'exceed $', 'surpass $',
    ]
    if any(k in t for k in CRYPTO_KEYS):
        return 'crypto'

    # ── Politics keywords ──
    POLITICS_KEYS = [
        'election', 'president', 'presidential', 'vote', 'senator', 'governor',
        'congress', 'primary', 'nominee', 'democrat', 'republican',
        'trump', 'biden', 'harris', 'pelosi', 'mcconnell', 'aoc',
        'poll', 'referendum', 'parliament', 'minister', 'mayor',
        'ballot', 'impeach', 'resign', 'veto', 'executive order',
        'supreme court', 'scotus', 'justice', 'confirm', 'nomination',
        'gop', 'dnc', 'rnc', 'political', 'government', 'inaugur',
        'xi jinping', 'putin', 'zelensky', 'macron', 'trudeau', 'modi',
        'arrested', 'indicted', 'convicted', 'sentenced',
        'war', 'peace deal', 'ceasefire', 'nato', 'un vote',
    ]
    if any(k in t for k in POLITICS_KEYS):
        return 'politics'

    return 'other'

# Clasificar tokens con título disponible
token_categories = {}
for tid, q in token_questions.items():
    if q:
        token_categories[tid] = classify_title(q)

# Para el resto, unknown
for tid in all_tokens:
    if tid not in token_categories:
        token_categories[tid] = 'unknown'

cat_dist = Counter(token_categories.values())
print(f"Distribución de categorías (N_classified={len(token_questions)}):")
for cat, cnt in cat_dist.most_common(15):
    print(f"  {cat}: {cnt}")

# ─── PASO 5: FUNCIÓN DE ANÁLISIS POR CATEGORÍA ────────────────────────────────
print("\nPASO 5: Análisis de colapso por categoría...")
print("=" * 70)

backtest_tokens = {
    k: v for k, v in token_trajectories.items()
    if v['outcome'] in ('YES', 'NO')
}
print(f"Tokens backtest (YES/NO): {len(backtest_tokens):,}")

def simulate_tp(prices, exit_at):
    for p in prices:
        if p >= exit_at:
            return exit_at, True
    return prices[-1], False

def analyze_category(cat_name, cat_token_ids):
    bt = {tid: backtest_tokens[tid] for tid in cat_token_ids if tid in backtest_tokens}
    if len(bt) < 5:
        return None

    def summarize_touched(min_peak):
        lst = [(tid, v) for tid, v in bt.items() if v['max_price'] >= min_peak]
        n = len(lst)
        if n == 0:
            return {'n': 0, 'yes': 0, 'no': 0, 'yes_pct': 0.0, 'no_pct': 0.0}
        yes = sum(1 for _, v in lst if v['outcome'] == 'YES')
        no  = sum(1 for _, v in lst if v['outcome'] == 'NO')
        return {
            'n': n,
            'yes': yes,
            'no': no,
            'yes_pct': 100.0 * yes / n,
            'no_pct':  100.0 * no / n,
        }

    r70 = summarize_touched(0.70)
    r75 = summarize_touched(0.75)
    r80 = summarize_touched(0.80)
    r85 = summarize_touched(0.85)
    r90 = summarize_touched(0.90)

    # EV comparison
    evs = {k: [] for k in ['hold', 'tp70', 'tp75', 'tp80', 'tp85', 'tp90']}
    for tid, v in bt.items():
        ep = v['entry_price']
        prices = v['prices']
        lp = v['last_price']
        evs['hold'].append(lp - ep)
        for tl, key in [(0.70,'tp70'), (0.75,'tp75'), (0.80,'tp80'), (0.85,'tp85'), (0.90,'tp90')]:
            ep_tp, _ = simulate_tp(prices, tl)
            evs[key].append(ep_tp - ep)

    ev_means = {k: float(np.mean(v)) if v else 0.0 for k, v in evs.items()}

    avg_entry = float(np.mean([v['entry_price'] for v in bt.values()]))

    # EV threshold para TP@0.80
    # Si NO% observado > (TP - entry_medio) / (1 - entry_medio) → EV positivo vs hold
    # Pero la pregunta real es si TP domina a hold: EV(TP) > EV(hold)
    # EV(TP@0.80) = 0.80 * YES% + 0.80 * NO% - entry_medio (siempre sale en 0.80 si tocó)
    # Wait, más correcto: para tokens que TOCARON 0.80 (ambos subgrupos):
    #   EV(TP@0.80) - EV(hold) > 0
    #   TP superior si: NO% × (0.80 - 0.0) > YES% × (1.0 - 0.80)
    #   => NO% × 0.80 > YES% × 0.20
    #   => NO% / YES% > 0.25  (ratio)
    #   => NO% > 20% (cuando YES% + NO% = 100%)
    # Fórmula exacta: NO_threshold = (1 - TP) / (TP - 0) * (YES% normalized)
    # Si YES + NO = 100%, el umbral mínimo de NO% para que TP sea EV+ es:
    # NO% > (1 - TP_level) / 1 × 100  →  para TP=0.80: NO% > 20%

    tp_ev_thresholds = {
        0.70: 30.0,  # NO% > 30% para TP@0.70 EV+
        0.75: 25.0,  # NO% > 25% para TP@0.75 EV+
        0.80: 20.0,  # NO% > 20% para TP@0.80 EV+
        0.85: 15.0,  # NO% > 15% para TP@0.85 EV+
        0.90: 10.0,  # NO% > 10% para TP@0.90 EV+
    }
    # Ajustar por entry: EV(TP) = TP_exit - entry, EV(hold_YES) = 1.0 - entry
    # La comparación real: si tocó 0.80 y resuelve YES → hold gana (1.0-entry vs 0.80-entry)
    #                      si tocó 0.80 y resuelve NO  → TP gana (0.80-entry vs 0.0-entry)
    # EV(TP) = YES% × (0.80-entry) + NO% × (0.80-entry) = 0.80-entry  (siempre)
    # EV(hold) = YES% × (1.0-entry) + NO% × (0.0-entry)
    # TP mejor cuando: 0.80-entry > YES%×(1-entry)
    # => (0.80-entry)/(1-entry) > YES%
    # => NO% > 1 - (0.80-entry)/(1-entry)  (para tokens que tocaron 0.80)
    # Con entry_medio:
    ev_pos = {}
    for tp_level, r_at_level in [(0.80, r80), (0.85, r85), (0.90, r90)]:
        if r_at_level['n'] > 0 and avg_entry < tp_level:
            # EV(TP) para tokens que tocaron tp_level = tp_level - avg_entry (siempre)
            ev_tp_val = tp_level - avg_entry
            # EV(hold) = yes_pct × (1 - avg_entry) + no_pct × (0 - avg_entry)
            yes_f = r_at_level['yes_pct'] / 100.0
            no_f  = r_at_level['no_pct']  / 100.0
            ev_hold_val = yes_f * (1.0 - avg_entry) + no_f * (0.0 - avg_entry)
            ev_pos[tp_level] = {
                'ev_tp': ev_tp_val,
                'ev_hold': ev_hold_val,
                'delta': ev_tp_val - ev_hold_val,
                'tp_is_better': ev_tp_val > ev_hold_val,
                'no_pct_needed': (1.0 - (tp_level - avg_entry) / (1.0 - avg_entry)) * 100.0
            }

    return {
        'n_total': len(bt),
        'avg_entry': avg_entry,
        'outcomes_all': dict(Counter(v['outcome'] for v in bt.values())),
        'touched_70': r70,
        'touched_75': r75,
        'touched_80': r80,
        'touched_85': r85,
        'touched_90': r90,
        'ev_means': ev_means,
        'ev_positivity': ev_pos,
    }

# ─── ANÁLISIS GLOBAL ───────────────────────────────────────────────────────────
global_res = analyze_category('GLOBAL', list(backtest_tokens.keys()))
print(f"\nGLOBAL (N={global_res['n_total']}):")
for peak_level, key in [(0.80, 'touched_80'), (0.85, 'touched_85'), (0.90, 'touched_90')]:
    r = global_res[key]
    ev = global_res['ev_positivity'].get(peak_level, {})
    tp_better = ev.get('tp_is_better', False)
    no_need = ev.get('no_pct_needed', 0)
    print(f"  Tocaron {peak_level}: N={r['n']}, YES={r['yes_pct']:.1f}%, NO={r['no_pct']:.1f}%"
          f" | TP mejor: {'SI' if tp_better else 'NO'} (necesita NO%>{no_need:.1f}%)")

# ─── ANÁLISIS POR CATEGORÍA ────────────────────────────────────────────────────
target_cats = ['sports_draw', 'sports_ou', 'sports_other', 'crypto', 'politics', 'other', 'unknown']
results_by_cat = {}

for cat in target_cats:
    cat_token_ids = [tid for tid in all_tokens if token_categories.get(tid) == cat]
    res = analyze_category(cat, cat_token_ids)
    if res:
        results_by_cat[cat] = res
        r80 = res['touched_80']
        ev80 = res['ev_positivity'].get(0.80, {})
        print(f"\n{cat.upper()} (N_bt={res['n_total']}):")
        print(f"  avg_entry: {res['avg_entry']:.3f}")
        print(f"  Tocaron 0.80: N={r80['n']}, YES={r80['yes_pct']:.1f}%, NO={r80['no_pct']:.1f}%")
        if ev80:
            print(f"  EV(TP@0.80)={ev80['ev_tp']:.4f}, EV(hold)={ev80['ev_hold']:.4f}, delta={ev80['delta']:+.4f}")
            print(f"  TP@0.80 EV+: {'SI ✓' if ev80['tp_is_better'] else 'NO ✗'} (necesita NO%>{ev80['no_pct_needed']:.1f}%)")
        r85 = res['touched_85']
        ev85 = res['ev_positivity'].get(0.85, {})
        print(f"  Tocaron 0.85: N={r85['n']}, YES={r85['yes_pct']:.1f}%, NO={r85['no_pct']:.1f}%")
        if ev85:
            print(f"  TP@0.85 EV+: {'SI ✓' if ev85['tp_is_better'] else 'NO ✗'} (necesita NO%>{ev85['no_pct_needed']:.1f}%)")

# ─── GUARDAR JSON ──────────────────────────────────────────────────────────────
output = {
    'global': global_res,
    'by_category': results_by_cat,
    'classification_stats': {
        'total_tokens': len(all_tokens),
        'tokens_with_title': len(token_questions),
        'category_distribution': dict(cat_dist.most_common(20)),
    },
    'sample_questions': {tid: q for tid, q in list(token_questions.items())[:20]}
}

# Remove prices lists from JSON (too large)
for cat_data in [output['global']] + list(output['by_category'].values()):
    if cat_data:
        pass  # already no prices in analyze_category output

with open(os.path.join(OUTPUT_DIR, 'tp_by_category_v2.json'), 'w', encoding='utf-8') as f:
    json.dump(output, f, indent=2, default=str)

print(f"\nResultados guardados en tp_by_category_v2.json")
print("DONE.")
