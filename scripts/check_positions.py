import sys, io, requests
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

wallet = '0x76622FF6E56d831337c781305772004440980B03'
r = requests.get(f'https://data-api.polymarket.com/positions?user={wallet}&limit=100', timeout=15)
data = r.json()
print(f'Total positions: {len(data)}')

total_redeemable = 0
total_open_value = 0

wins_unredeemed = []
open_positions = []
losses_unredeemed = []

for p in data:
    size = float(p.get('size', 0) or 0)
    avg_price = float(p.get('avgPrice', 0) or 0)
    cur_price = float(p.get('curPrice', 0) or 0)
    redeemable = p.get('redeemable', False)
    title = (p.get('title') or p.get('market', '?'))[:55]
    value = size * cur_price

    if redeemable and cur_price >= 0.95:
        wins_unredeemed.append((title, size, cur_price, value))
        total_redeemable += value
    elif redeemable and cur_price < 0.05:
        losses_unredeemed.append((title, size, cur_price))
    else:
        open_positions.append((title, size, cur_price, value))
        total_open_value += value

print()
print('=== GANADAS SIN COBRAR (redeemable @ ~$1.00) ===')
for t, s, cp, v in wins_unredeemed:
    print(f'  +${v:.2f}  [{s:.2f} tokens @ {cp:.3f}]  {t}')
print(f'\n  >>> TOTAL COBRABLE: ${total_redeemable:.2f} <<<')

print()
print('=== POSICIONES ABIERTAS (no resueltas) ===')
for t, s, cp, v in open_positions:
    print(f'  ${v:.2f}  [{s:.2f} tokens @ {cp:.3f}]  {t}')
print(f'  TOTAL OPEN VALUE: ${total_open_value:.2f}')

print()
print('=== PERDIDAS SIN RECLAMAR (val=0) ===')
for t, s, cp in losses_unredeemed:
    print(f'  $0.00  [{s:.2f} tokens @ {cp:.3f}]  {t}')

print()
print(f'GRAND TOTAL disponible: ${total_redeemable + total_open_value:.2f}')
