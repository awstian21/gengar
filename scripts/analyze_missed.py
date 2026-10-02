"""Analyze all missed copy signals from rank89 today."""
import re, sys, io, json
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

with open('logs/engine.log', 'r', encoding='utf-8', errors='replace') as f:
    lines = f.readlines()

# ── 1. All rank89 on-chain buys today ─────────────────────────────────────────
buys = [l for l in lines if 'CHAIN' in l and 'rank89' in l and 'BUY' in l and '2026-04-21' in l]
in_range, near_certain, otm = [], [], []

for l in buys:
    m = re.search(r'@ \$([0-9.]+)', l)
    if m:
        price = float(m.group(1))
        tok_m = re.search(r'token=(\d+)', l)
        token = tok_m.group(1)[:16] if tok_m else '?'
        ts = l[11:19]
        entry = (price, token, ts)
        if 0.55 <= price <= 0.92:
            in_range.append(entry)
        elif price > 0.92:
            near_certain.append(entry)
        else:
            otm.append(entry)

print(f'RANK89 BUYS HOY: {len(buys)} total')
print(f'  Near-certain (>0.92): {len(near_certain)}')
print(f'  OTM (<0.55):          {len(otm)}')
print(f'  IN-RANGE (0.55-0.92): {len(in_range)}  <-- estas nos interesan')
print()

# ── 2. In-range signals detail ────────────────────────────────────────────────
print('=== SEÑALES IN-RANGE (0.55-0.92) ===')
for price, token, ts in in_range:
    print(f'  {ts} | ${price:.4f} | token={token}')

# ── 3. For each in-range signal, find the GENGAR skip reason ─────────────────
print()
print('=== MOTIVO DE SKIP PARA CADA SEÑAL IN-RANGE ===')
token_to_skips = defaultdict(list)
for l in lines:
    if 'GENGAR' in l and 'SKIP' in l and '2026-04-21' in l:
        token_to_skips['_any_gengar'].append(l.strip())

# Look for skips near each buy signal timestamp
for price, token, ts in in_range:
    # Find lines around this timestamp
    # Search for GENGAR lines within 10s of this signal
    buy_ts = ts  # HH:MM:SS
    h, m, s = int(buy_ts[0:2]), int(buy_ts[3:5]), int(buy_ts[6:8])
    buy_sec = h*3600 + m*60 + s

    nearby_gengar = []
    for l in lines:
        if '2026-04-21' in l and 'GENGAR' in l:
            m2 = re.search(r'(\d{2}):(\d{2}):(\d{2})', l)
            if m2:
                ls = int(m2.group(1))*3600 + int(m2.group(2))*60 + int(m2.group(3))
                if abs(ls - buy_sec) <= 5:
                    nearby_gengar.append(l.strip())

    # Also check for stale_cache mentions of this token
    token_short = token[:12]
    stale = [l.strip() for l in lines if 'stale_cache' in l and token_short in l and '2026-04-21' in l]

    print(f'\n  {ts} ${price:.4f} token={token}')
    if nearby_gengar:
        for g in nearby_gengar[:3]:
            print(f'    SKIP: {g[-90:]}')
    elif stale:
        for s in stale[:2]:
            print(f'    STALE: {s[-90:]}')
    else:
        print(f'    (no GENGAR skip log encontrado en +-5s)')

# ── 4. All unique GENGAR skip reasons today ────────────────────────────────────
print()
print('=== RESUMEN GENGAR SKIPS HOY ===')
skip_reasons = defaultdict(int)
for l in lines:
    if 'GENGAR' in l and 'SKIP' in l and '2026-04-21' in l:
        if 'stale_cache' in l:
            skip_reasons['stale_cache'] += 1
        elif 'precio líder' in l or 'precio lider' in l:
            skip_reasons['precio_lider_OTM'] += 1
        elif 'precio actual' in l:
            skip_reasons['precio_actual_OOR'] += 1
        elif 'tipo' in l:
            skip_reasons['tipo_excluido'] += 1
        elif 'slippage' in l:
            skip_reasons['slippage'] += 1
        elif 'live-bet' in l:
            skip_reasons['live_bet'] += 1
        elif 'rango global' in l:
            skip_reasons['rango_global'] += 1
        else:
            skip_reasons['otros'] += 1

for reason, count in sorted(skip_reasons.items(), key=lambda x: -x[1]):
    print(f'  {reason}: {count}')
