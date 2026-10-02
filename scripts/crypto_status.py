"""Crypto modules status and rank89 timing analysis."""
import re, sys, io
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

with open('logs/engine.log', 'r', encoding='utf-8', errors='replace') as f:
    lines = f.readlines()

today = [l for l in lines if '2026-04-21' in l]

# ── Rank89 token grouping ──────────────────────────────────────────────────────
print('=== RANK89 TIMING: buy patterns per token ===\n')
buys_by_token = defaultdict(list)
for l in today:
    if 'rank89' in l and 'BUY on-chain' in l:
        tok_m = re.search(r'token=(\d+)', l)
        price_m = re.search(r'@ \$([0-9.]+)', l)
        ts = l[11:19]
        if tok_m and price_m:
            buys_by_token[tok_m.group(1)[:16]].append((ts, float(price_m.group(1))))

print(f'Tokens unicos comprados por rank89 hoy: {len(buys_by_token)}')
print(f'{"TOKEN":16s} {"PRIMERA":8s} {"N":>3s}  PRECIOS')
print('-'*70)
for tok, buys in sorted(buys_by_token.items(), key=lambda x: x[1][0][0]):
    prices = [p for _, p in buys]
    in_range = [p for p in prices if 0.55 <= p <= 0.92]
    mark = ' <-- IN-RANGE' if in_range else ''
    print(f'{tok[:16]:16s} {buys[0][0]:8s} {len(buys):>3d}  {[f"{p:.2f}" for p in prices[:6]]}{mark}')

# ── REST polling: which leader positions does GENGAR poll? ────────────────────
print('\n=== REST POLL — señales por lider (últimas) ===\n')
rest_signals = [l for l in today if 'GENGAR' in l and 'SKIP' in l and 'líder' in l]
rest_recent = rest_signals[-10:]
for l in rest_recent:
    print(f'  {l[11:19]} {l[30:120].strip()}')

# ── HAUNTER ───────────────────────────────────────────────────────────────────
print('\n=== HAUNTER ===\n')
haunter_all = [l for l in lines if 'aunter' in l or 'HAUNTER' in l]
for l in haunter_all[:10]:
    print(f'  {l[11:19]} {l[30:110].strip()}')

# ── LAT_ARB sigma issue ────────────────────────────────────────────────────────
print('\n=== LAT_ARB (sigma analysis) ===\n')
arb_today = [l for l in today if 'LAT_ARB' in l]
sigma_vals = []
for l in arb_today:
    m = re.search(r'sigma_(\w+)=([\d.]+)/tick', l)
    if m:
        sigma_vals.append((m.group(1), float(m.group(2))))
print(f'Total LAT_ARB logs hoy: {len(arb_today)}')
print(f'Sigma readings: {len(sigma_vals)} | All zero: {all(v==0 for _, v in sigma_vals)}')
# Show any non-zero sigma
nonzero = [(a, v) for a, v in sigma_vals if v > 0]
print(f'Non-zero sigmas: {nonzero[:5]}')
# Show first and last arb logs
print('First 3 LAT_ARB logs:')
for l in arb_today[:3]:
    print(f'  {l[11:19]} {l[30:110].strip()}')
print('Last 5 LAT_ARB logs:')
for l in arb_today[-5:]:
    print(f'  {l[11:19]} {l[30:110].strip()}')

# ── AUTO_BTC ───────────────────────────────────────────────────────────────────
print('\n=== AUTO_BTC (last 10 eval) ===\n')
btc_evals = [l for l in today if 'AUTO_BTC' in l and 'indicator' in l]
for l in btc_evals[-8:]:
    print(f'  {l[11:19]} {l[30:120].strip()}')

# ── AUTO_XRP bias ───────────────────────────────────────────────────────────────
print('\n=== AUTO_XRP BIAS ===\n')
xrp_bias = [l for l in today if ('VATIC' in l and 'BIAS' in l) or 'hora excluida' in l]
for l in xrp_bias[-6:]:
    print(f'  {l[11:19]} {l[30:120].strip()}')
xrp_windows = [l for l in today if 'VATIC' in l and 'WINDOW' in l]
down_count = sum(1 for l in xrp_windows if 'DOWN' in l)
up_count = sum(1 for l in xrp_windows if 'UP' in l)
print(f'VATIC windows hoy: UP={up_count} DOWN={down_count}')

# ── WEEKLY_CRYPTO ──────────────────────────────────────────────────────────────
print('\n=== WEEKLY_CRYPTO candidates ===\n')
wc = [l for l in today if 'WEEKLY_CRYPTO' in l and 'candidato' in l.lower()]
wc_filter = [l for l in today if 'WEEKLY_CRYPTO' in l and '_filter' in l]
for l in wc_filter[-3:]:
    print(f'  {l[11:19]} {l[30:120].strip()}')
for l in wc[-3:]:
    print(f'  {l[11:19]} {l[30:120].strip()}')
