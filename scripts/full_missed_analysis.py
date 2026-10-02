"""Full analysis of all missed signals across ALL leaders today."""
import re, sys, io, json
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

with open('logs/engine.log', 'r', encoding='utf-8', errors='replace') as f:
    lines = f.readlines()

today_lines = [l for l in lines if '2026-04-21' in l]

# ── All on-chain buys by leader ────────────────────────────────────────────────
leaders = ['rank89', 'rank146', 'rank97', 'rank450', 'rank435',
           'gengar_top1','gengar_top2','gengar_top3','gengar_top4',
           'gengar_top5','gengar_top6','gengar_top7']

print('=== SEÑALES ON-CHAIN POR LIDER HOY ===\n')
all_in_range = []

for leader in leaders:
    buys = [l for l in today_lines if 'CHAIN' in l and f'{leader} BUY' in l]
    if not buys:
        continue

    in_range, near_certain, otm = [], [], []
    for l in buys:
        m = re.search(r'@ \$([0-9.]+)', l)
        if m:
            price = float(m.group(1))
            if 0.55 <= price <= 0.92:
                in_range.append((price, l))
            elif price > 0.92:
                near_certain.append(price)
            else:
                otm.append(price)

    print(f'  {leader}: {len(buys)} buys total | in-range={len(in_range)} | >0.92={len(near_certain)} | <0.55={len(otm)}')
    for price, raw in in_range:
        tok_m = re.search(r'token=(\d+)', raw)
        token = tok_m.group(1)[:16] if tok_m else '?'
        ts = raw[11:19]
        all_in_range.append((ts, price, token, leader))

# ── Find skip reason for each in-range signal ──────────────────────────────────
print('\n=== SEÑALES IN-RANGE (0.55-0.92) Y MOTIVOS DE SKIP ===\n')

# Build a faster index: all GENGAR lines by second
gengar_by_sec = defaultdict(list)
for l in today_lines:
    if 'GENGAR' in l or 'CHAIN' in l:
        m = re.search(r'(\d{2}):(\d{2}):(\d{2})', l)
        if m:
            sec = int(m.group(1))*3600 + int(m.group(2))*60 + int(m.group(3))
            gengar_by_sec[sec].append(l.strip())

skip_categories = {
    'RESUELTO (book=0.999)': 0,
    'stale_cache': 0,
    'book=None (API error)': 0,
    'tipo_politics/sports': 0,
    'precio_actual_OOR': 0,
    'sin_log (perdida real)': 0,
}

print(f'{"HORA":8s} {"PRECIO":7s} {"LIDER":12s} {"TOKEN":18s}  RAZON')
print('-'*90)

all_in_range.sort(key=lambda x: x[0])

for ts, price, token, leader in all_in_range:
    h, mi, s = int(ts[0:2]), int(ts[3:5]), int(ts[6:8])
    buy_sec = h*3600 + mi*60 + s

    # Collect nearby lines
    nearby = []
    for delta in range(-3, 6):
        nearby.extend(gengar_by_sec.get(buy_sec + delta, []))

    # Also look for this token in stale cache logs later
    token_short = token[:12]
    later_stale = [l for l in today_lines if 'stale_cache' in l and token_short in l]

    # Determine skip reason
    reason = 'DESCONOCIDO'
    if any('ask=0.999' in n or 'precio extremo' in n for n in nearby):
        reason = 'RESUELTO en book (ask=0.999)'
        skip_categories['RESUELTO (book=0.999)'] += 1
    elif any('stale_cache' in n and token_short in n for n in nearby):
        exp_m = next((re.search(r'expira en (\d+)s', n) for n in nearby if 'stale_cache' in n and token_short in n), None)
        exp_s = int(exp_m.group(1)) if exp_m else 0
        ttl_used = 1800 if exp_s > 900 else (3600 - exp_s if exp_s < 3599 else 45)
        reason = f'stale_cache (TTL~{3600-exp_s if exp_s < 3599 else ttl_used}s atrás)'
        skip_categories['stale_cache'] += 1
    elif any('book=None' in n for n in nearby):
        reason = 'book=None (API error/timeout)'
        skip_categories['book=None (API error)'] += 1
    elif any(("tipo 'politics'" in n or "tipo 'sports'" in n) for n in nearby):
        pol = [n for n in nearby if "tipo 'politics'" in n or "tipo 'sports'" in n]
        mkt = re.search(r'\[([^\]]+)\]$', pol[0]) if pol else None
        reason = f'tipo_excluido: {mkt.group(1)[:35] if mkt else "?"}'
        skip_categories['tipo_politics/sports'] += 1
    elif any('precio actual' in n for n in nearby):
        reason = 'precio_actual fuera de rango'
        skip_categories['precio_actual_OOR'] += 1
    elif later_stale:
        # cached AFTER this signal
        reason = 'evaluado luego, cacheado por resolucion'
        skip_categories['stale_cache'] += 1
    else:
        reason = '*** SIN LOG — señal perdida/sin procesar ***'
        skip_categories['sin_log (perdida real)'] += 1

    print(f'{ts:8s} ${price:.4f} {leader:12s} {token:18s}  {reason}')

# ── Summary ───────────────────────────────────────────────────────────────────
print('\n=== RESUMEN CATEGORIAS ===')
total_in_range = len(all_in_range)
for cat, count in sorted(skip_categories.items(), key=lambda x: -x[1]):
    pct = count / total_in_range * 100 if total_in_range else 0
    print(f'  {cat:35s}: {count:3d} ({pct:.0f}%)')

print(f'\n  TOTAL in-range signals: {total_in_range}')
print(f'  Potencialmente copiables (sin_log + API error): {skip_categories["sin_log (perdida real)"] + skip_categories["book=None (API error)"]}')

# ── rank89 specific: what are these "resolved" markets? ───────────────────────
print('\n=== PATRON rank89: COMPRA EN $0.65-0.85 Y EL MERCADO RESUELVE A $0.999 ===')
print('  Esto indica que rank89 ES un live-bettor que entra cerca del final.')
print('  Su EV real: +$0.15-0.35 por token (gana ~20-35% en cada trade)')
print()
print('  Problema de latencia: entre el BUY on-chain y nuestro book-fetch,')
print('  el mercado ya se movio a $0.999. No podemos copiar estos en tiempo real.')
print()
print('  SOLUCION POTENCIAL: Pre-position en mercados donde rank89 tiene historico')
print('  de entrada (mismos tokens, antes de que empiece el live-betting)')
