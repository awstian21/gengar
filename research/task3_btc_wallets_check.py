import json, sys
sys.stdout.reconfigure(encoding='utf-8')
with open('elite_traders.json') as f:
    traders = json.load(f)
trader_map = {t['address'].lower(): t for t in traders}

# Actually read the file and extract wallets
import re
with open('engine/modules/btc_copy_trader.py') as f:
    content = f.read()

# Find all 0x addresses in the file
addresses = re.findall(r'0x[a-fA-F0-9]{40}', content)
unique_addrs = list(dict.fromkeys(addresses))  # preserve order, deduplicate
print(f"Wallets in btc_copy_trader.py: {len(unique_addrs)}")
print()

for addr in unique_addrs:
    info = trader_map.get(addr.lower())
    if info:
        wr = float(info.get('win_rate', 0))
        pnl = float(info.get('pnl', 0))
        trades = int(info.get('trade_count', info.get('total_trades', 0)))
        avg = float(info.get('avg_trade_usdc', 0))
        fm = info.get('favorite_markets', [])[:3]
        print(f"{addr[:20]}... WR={wr:.1%} PnL=${pnl:,.0f} trades={trades} avg=${avg:.0f}")
        print(f"  markets={fm}")
    else:
        print(f"{addr[:20]}... NOT IN DATASET")
