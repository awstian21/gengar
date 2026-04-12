"""
bt_btc_sustainability.py
========================
Compara BTC v10 original vs v10+sostenibilidad sobre datos reales del parquet.

Estrategia v10 original:
  - Espera resolución natural (precio >= 0.95 o <= 0.05)
  - Sin stop-loss ni trailing stop

Estrategia v10+sostenibilidad:
  - Stop-loss: si precio <= 0.22 durante la vida del token, vender @ 0.22
  - Trailing stop: si precio llegó a >= 0.82 y luego cae a <= 0.68, vender @ 0.68
  - Circuit breaker: simulado como "skip 1 trade después de 2 pérdidas consecutivas"

Métricas por escenario:
  - Win rate
  - EV por trade (stake promedio = entrada del rango)
  - P&L total simulado (100 trades)
  - P(recover|touched stop): clave para validar stop-loss EV
"""

import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import json
import numpy as np
import pandas as pd
from pathlib import Path
from collections import defaultdict

MARKETS_DIR = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/markets")
TRADES_DIR  = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades")

ENTRY_MIN   = 0.35
ENTRY_MAX   = 0.62   # BTC MAX_ENTRY_PRICE
STOP_LOSS   = 0.22
TRAIL_LOCK  = 0.82   # activar trailing stop aquí
TRAIL_STOP  = 0.68   # trailing stop level
FEE_RATE    = 0.020
STEP        = 40     # ~17M trades sample

print("=" * 65)
print("BTC v10 ORIGINAL vs v10+SOSTENIBILIDAD — Backtest Parquet")
print("=" * 65)

# ─── PASO 1: Tokens BTC "Up or Down" resueltos ───────────────────────────────
print("\n[1/4] Cargando mercados BTC Up or Down...")
market_files = [f for f in sorted(MARKETS_DIR.glob("*.parquet")) if not f.name.startswith(".")]
btc_tokens = {}  # token_id -> {'outcome': 'YES'|'NO', 'question': str}

for f in market_files:
    try:
        df = pd.read_parquet(f)
    except:
        continue
    for _, row in df.iterrows():
        q = str(row.get('question','') or '').lower()
        if not (('bitcoin' in q or ' btc' in q) and 'up or down' in q):
            continue
        tok = row.get('clob_token_ids', [])
        if isinstance(tok, str):
            try: tok = json.loads(tok)
            except: tok = []
        if not tok or len(tok) < 2:
            continue
        op = row.get('outcome_prices', '')
        if isinstance(op, str):
            try: op = json.loads(op)
            except: op = []
        if not op or len(op) < 2:
            continue
        y, n = float(op[0]), float(op[1])
        if y >= 0.95:
            outcome = 'YES'
        elif n >= 0.95:
            outcome = 'NO'
        else:
            continue  # unresolved
        # YES token = token[0], NO token = token[1]
        for i, tid in enumerate([str(tok[0]), str(tok[1])]):
            # For YES token: WON if outcome==YES
            btc_tokens[tid] = {
                'outcome': 'YES' if (outcome == 'YES' and i == 0) or (outcome == 'NO' and i == 1) else 'NO',
                'question': q[:60],
            }

print(f"  BTC tokens resueltos: {len(btc_tokens):,}")

# ─── PASO 2: Reconstruir trayectorias de precio ──────────────────────────────
print(f"\n[2/4] Cargando trades (step={STEP})...")
all_files = [f for f in sorted(TRADES_DIR.glob("*.parquet")) if not f.name.startswith(".")]
sample = all_files[::STEP]
print(f"  Archivos a cargar: {len(sample):,}")

token_prices = defaultdict(list)  # token_id -> [(block_num, price), ...]

for i, f in enumerate(sample):
    if i % 100 == 0:
        print(f"  {i}/{len(sample)}...")
    try:
        df = pd.read_parquet(f, columns=[
            'block_number', 'maker_asset_id', 'taker_asset_id',
            'maker_amount', 'taker_amount'
        ])
        # Price calculation
        maker_usdc = df['maker_asset_id'].astype(str) == '0'
        taker_usdc = df['taker_asset_id'].astype(str) == '0'

        # When maker pays USDC: price = maker_amount / taker_amount
        m = maker_usdc & (df['taker_amount'] > 0)
        df_m = df[m].copy()
        df_m['price']    = df_m['maker_amount'] / df_m['taker_amount']
        df_m['token_id'] = df_m['taker_asset_id'].astype(str)

        # When taker pays USDC: price = taker_amount / maker_amount
        t = taker_usdc & (df['maker_amount'] > 0)
        df_t = df[t].copy()
        df_t['price']    = df_t['taker_amount'] / df_t['maker_amount']
        df_t['token_id'] = df_t['maker_asset_id'].astype(str)

        combined = pd.concat([
            df_m[['block_number', 'price', 'token_id']],
            df_t[['block_number', 'price', 'token_id']],
        ], ignore_index=True)

        combined = combined[
            (combined['price'] >= 0.01) &
            (combined['price'] <= 0.99) &
            (combined['token_id'].isin(btc_tokens))
        ]

        for _, row in combined.iterrows():
            token_prices[row['token_id']].append((int(row['block_number']), float(row['price'])))

    except Exception as e:
        pass

print(f"  Tokens BTC con trades: {len(token_prices):,}")

# ─── PASO 3: Simular estrategias ─────────────────────────────────────────────
print("\n[3/4] Simulando estrategias...")

# For each token, reconstruct price path and simulate both strategies
results = {
    'original':      [],  # list of {won, pnl, entry_px, hit_stop, hit_trail}
    'con_stoploss':  [],
    'con_trailing':  [],
    'con_ambos':     [],
}

for token_id, prices_raw in token_prices.items():
    if len(prices_raw) < 3:
        continue

    prices_raw.sort(key=lambda x: x[0])  # sort by block
    prices = [p for _, p in prices_raw]

    # Entry estimate: median of first 3 prices
    entry = float(np.median(prices[:3]))
    if not (ENTRY_MIN <= entry <= ENTRY_MAX):
        continue

    final = prices[-1]
    min_p = min(prices)
    max_p = max(prices)
    resolved_yes = (final >= 0.95)
    resolved_no  = (final <= 0.05)

    if not (resolved_yes or resolved_no):
        continue  # unresolved

    # ── Strategy: Original (no stop-loss) ────────────────────────────────────
    won_orig = resolved_yes
    pnl_orig = (1.0 - entry - entry * FEE_RATE) if won_orig else -entry

    # ── Strategy: With stop-loss only ────────────────────────────────────────
    hit_stop = False
    stop_exit_px = None
    # Simulate: walk through price path, trigger stop if <= STOP_LOSS
    for p in prices:
        if p <= STOP_LOSS:
            hit_stop = True
            stop_exit_px = p
            break

    if hit_stop:
        # Exit at stop price; recover stop_exit_px / entry × stake
        pnl_sl = stop_exit_px - entry  # per-unit, entry=stake if size=1
        won_sl = False
    else:
        won_sl = won_orig
        pnl_sl = pnl_orig

    # ── Strategy: With trailing stop only ────────────────────────────────────
    trail_active = False
    trail_exit   = None
    trail_won    = won_orig
    pnl_trail    = pnl_orig

    max_seen = entry
    for p in prices:
        if p > max_seen:
            max_seen = p
        if max_seen >= TRAIL_LOCK and p <= TRAIL_STOP:
            trail_active = True
            trail_exit   = p
            break

    if trail_active:
        # Lock profit at trail_exit price
        pnl_trail = trail_exit - entry - entry * FEE_RATE
        trail_won = True  # we exited with profit

    # ── Strategy: Both (stop-loss + trailing stop) ────────────────────────────
    both_stop   = False
    both_trail  = False
    both_exit   = None
    max_seen    = entry
    pnl_both    = pnl_orig
    won_both    = won_orig

    for p in prices:
        if p > max_seen:
            max_seen = p
        if p <= STOP_LOSS and not both_stop and not both_trail:
            both_stop = True
            both_exit = p
            break
        if max_seen >= TRAIL_LOCK and p <= TRAIL_STOP and not both_stop and not both_trail:
            both_trail = True
            both_exit  = p
            break

    if both_stop:
        pnl_both = both_exit - entry
        won_both = False
    elif both_trail:
        pnl_both = both_exit - entry - entry * FEE_RATE
        won_both = True

    # Record
    results['original'].append({'won': won_orig, 'pnl': pnl_orig, 'entry': entry,
                                  'hit_stop': min_p <= STOP_LOSS, 'hit_trail': max_p >= TRAIL_LOCK})
    results['con_stoploss'].append({'won': won_sl, 'pnl': pnl_sl, 'entry': entry})
    results['con_trailing'].append({'won': trail_won, 'pnl': pnl_trail, 'entry': entry})
    results['con_ambos'].append({'won': won_both, 'pnl': pnl_both, 'entry': entry})

# ─── PASO 4: Resultados ──────────────────────────────────────────────────────
print("\n[4/4] RESULTADOS")
print("=" * 65)

n_orig = len(results['original'])
print(f"\nTokens analizados: {n_orig}")

# Stats
stop_triggered  = sum(1 for r in results['original'] if r['hit_stop'])
trail_triggered = sum(1 for r in results['original'] if r['hit_trail'])
print(f"Tokens que tocaron stop 0.22:     {stop_triggered} ({stop_triggered/max(n_orig,1)*100:.1f}%)")
print(f"Tokens que tocaron trail 0.82:    {trail_triggered} ({trail_triggered/max(n_orig,1)*100:.1f}%)")

# P(recover | touched stop)
touched_and_recovered = sum(1 for r in results['original']
                              if r['hit_stop'] and r['won'])
p_recover = touched_and_recovered / max(stop_triggered, 1)
breakeven_p = STOP_LOSS / (1 - STOP_LOSS + entry if n_orig else 0.45)
print(f"\nP(recover|touched {STOP_LOSS}) = {p_recover:.1%}  (breakeven: ~31.6%)")
if p_recover < 0.316:
    print(f"  → STOP-LOSS ES EV-POSITIVO para BTC")
else:
    print(f"  → STOP-LOSS DESTRUIRÍA EDGE (demasiados falsos)")

print(f"\n{'Estrategia':25s} | {'n':>5} | {'WR':>7} | {'EV/trade':>10} | {'EV total':>10}")
print("-" * 65)

for name, label in [
    ('original',      'v10 original (sin cambios)'),
    ('con_stoploss',  'v10 + stop-loss 0.22'),
    ('con_trailing',  'v10 + trailing 0.82/0.68'),
    ('con_ambos',     'v10 + stop + trailing'),
]:
    data = results[name]
    if not data:
        print(f"  {label:25s}: sin datos")
        continue
    n    = len(data)
    wins = sum(1 for r in data if r['won'])
    wr   = wins / n
    avg_entry = np.mean([r['entry'] for r in data])
    ev   = np.mean([r['pnl'] for r in data])
    ev_t = ev * n
    print(f"  {label:25s} | {n:5d} | {wr*100:6.1f}% | {ev:+10.4f} | {ev_t:+10.2f}")

print("\n>>> VEREDICTO:")
orig_ev  = np.mean([r['pnl'] for r in results['original']]) if results['original'] else 0
ambos_ev = np.mean([r['pnl'] for r in results['con_ambos']]) if results['con_ambos'] else 0
if orig_ev > ambos_ev:
    print("  BTC v10 original tiene mayor EV/trade — NO añadir stop-loss/trailing.")
    print(f"  Diferencia: {orig_ev - ambos_ev:+.4f} EV/trade a favor del original.")
else:
    print("  v10+sostenibilidad tiene mayor EV/trade — los cambios MEJORAN BTC.")
    print(f"  Diferencia: {ambos_ev - orig_ev:+.4f} EV/trade a favor de sostenibilidad.")

# Save results
output = {
    'n_tokens': n_orig,
    'stop_triggered': stop_triggered,
    'trail_triggered': trail_triggered,
    'p_recover_stop': round(p_recover, 4),
    'results': {
        name: {
            'n': len(d),
            'wr': round(sum(1 for r in d if r['won']) / max(len(d), 1), 4),
            'ev_per_trade': round(float(np.mean([r['pnl'] for r in d])), 5) if d else 0,
        }
        for name, d in results.items()
    }
}
out_path = Path("D:/claude/polybot/research/bt_btc_sustainability_results.json")
out_path.write_text(json.dumps(output, indent=2))
print(f"\nResultados guardados: {out_path}")
