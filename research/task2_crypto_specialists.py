import json, sys
sys.stdout.reconfigure(encoding='utf-8')
with open('elite_traders.json') as f:
    traders = json.load(f)

crypto_kw = ['btc', 'bitcoin', 'eth', 'ethereum', 'crypto', 'up-or-down', 'updown']
results = []
for t in traders:
    fm = ' '.join(t.get('favorite_markets', [])).lower()
    mt = ' '.join(t.get('market_types', [])).lower() if t.get('market_types') else ''
    is_crypto = any(k in fm or k in mt for k in crypto_kw)
    wr = float(t.get('win_rate', 0))
    pnl = float(t.get('pnl', 0))
    avg_trade = float(t.get('avg_trade_usdc', 0))
    trades = int(t.get('trade_count', t.get('total_trades', 0)))

    # Filter: crypto focused, not 100% WR (redemption bots), not whale, enough trades
    if is_crypto and wr < 0.99 and avg_trade < 2000 and trades >= 20:
        results.append({
            'address': t.get('address','')[:20] + '...',
            'full_address': t.get('address',''),
            'win_rate': round(wr, 4),
            'pnl': round(pnl, 2),
            'trades': trades,
            'avg_trade': round(avg_trade, 2),
            'favorite_markets': t.get('favorite_markets', [])[:5],
            'crypto_pct': round(float(t.get('crypto_market_pct', 0)), 3) if 'crypto_market_pct' in t else None
        })

# Sort by win_rate then pnl
results.sort(key=lambda x: (-x['win_rate'], -x['pnl']))
print(f"Crypto-focused (non-whale, non-redemption): {len(results)}")
print()
for r in results[:30]:
    print(f"WR={r['win_rate']:.1%} PnL=${r['pnl']:,.0f} trades={r['trades']} avg=${r['avg_trade']:.0f}")
    print(f"  addr={r['address']}")
    print(f"  markets={r['favorite_markets']}")
    print()
