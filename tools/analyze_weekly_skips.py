"""
Analyzes WeeklyCrypto skip history from engine logs.
Shows which signals were skipped and whether they would have been winners.
"""
import re
import os
import asyncio
import aiohttp
import json

log_files = sorted([
    f'D:/claude/polybot/logs/{f}'
    for f in os.listdir('D:/claude/polybot/logs')
    if f.startswith('engine') and f.endswith('.log')
])

logs = []
for fn in log_files:
    try:
        with open(fn, encoding='utf-8', errors='replace') as f:
            logs.extend(f.readlines())
    except:
        pass

weekly_lines = [l for l in logs if '[WEEKLY_CRYPTO]' in l]

# Pattern for detail lines: ETH=$2,332 | target=$2,300 | edge=0.0% | market='...' | skip:
skip_pattern = re.compile(
    r"(\w+)=\$([0-9,]+)\s*\|\s*target=\$([0-9,]+)\s*\|\s*edge=([0-9.]+)%\s*\|\s*market='(.+?)'\s*\|"
)

unique_markets = {}
for l in weekly_lines:
    m = skip_pattern.search(l)
    if m:
        asset = m.group(1)
        current = float(m.group(2).replace(',', ''))
        target = float(m.group(3).replace(',', ''))
        mkt_title = m.group(5)
        gap_pct = (current / target - 1) * 100
        key = mkt_title
        if key not in unique_markets:
            unique_markets[key] = {
                'asset': asset,
                'target': target,
                'first_seen_price': current,
                'last_seen_price': current,
                'gap_pct': gap_pct,
                'times_skipped': 0,
                'title': mkt_title,
            }
        unique_markets[key]['last_seen_price'] = current
        unique_markets[key]['times_skipped'] += 1

print(f'Mercados unicos skipped: {len(unique_markets)}')
for k, v in sorted(unique_markets.items(), key=lambda x: -x[1]['gap_pct']):
    print(f"  [{v['asset']}] gap={v['gap_pct']:+.1f}% skip={v['times_skipped']}x price=${v['last_seen_price']:,.0f} target=${v['target']:,.0f}")
    print(f"    {v['title']}")

# Also show executed trades
print()
print("=== EXECUTED TRADES ===")
exec_pattern = re.compile(r'ORDER FILLED (YES|NO) \$([0-9.]+) @ ([0-9.]+) \| (\w+) \| (.+?) \[')
exec_trades = []
for l in weekly_lines:
    m = exec_pattern.search(l)
    if m:
        ts = l[:19]
        side = m.group(1)
        size = float(m.group(2))
        price = float(m.group(3))
        asset = m.group(4)
        question = m.group(5)
        exec_trades.append({'ts': ts, 'side': side, 'size': size, 'price': price, 'asset': asset, 'question': question})
        print(f"  [{ts}] {side} ${size:.2f} @ {price:.3f} | {asset} | {question[:65]}")
