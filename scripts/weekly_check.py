"""Check WEEKLY_CRYPTO module state and available markets."""
import sys, io, os, asyncio, aiohttp, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
os.chdir(r'D:\claude\polybot')

FEE_RATE = 0.072
MIN_EV_USDC = 0.10

def calc_ev(fundamental_prob, ask, stake):
    win_return = (1.0 / ask - 1.0) - FEE_RATE * (1.0 - ask)
    return stake * (fundamental_prob * win_return - (1.0 - fundamental_prob))

async def main():
    GAMMA = 'https://gamma-api.polymarket.com'
    CLOB  = 'https://clob.polymarket.com'

    async with aiohttp.ClientSession() as session:
        # Fetch top markets by volume
        async with session.get(f'{GAMMA}/markets?active=true&limit=500&order=volume&ascending=false',
                               timeout=aiohttp.ClientTimeout(total=15)) as r:
            markets = await r.json()

    print(f'Mercados activos fetched: {len(markets)}')

    # Current BTC/ETH prices from Binance
    async with aiohttp.ClientSession() as session:
        async with session.get('https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT',
                               timeout=aiohttp.ClientTimeout(total=5)) as r:
            btc_data = await r.json()
        async with session.get('https://api.binance.com/api/v3/ticker/price?symbol=ETHUSDT',
                               timeout=aiohttp.ClientTimeout(total=5)) as r:
            eth_data = await r.json()

    btc_price = float(btc_data['price'])
    eth_price = float(eth_data['price'])
    print(f'BTC=${btc_price:,.0f} | ETH=${eth_price:,.0f}')
    print()

    # Filter for BTC/ETH weekly/daily price target markets
    keywords = ['bitcoin be above', 'ethereum reach', 'bitcoin reach', 'btc above',
                'price of bitcoin', 'price of ethereum', 'will ethereum', 'will bitcoin',
                'bitcoin dip', 'ethereum dip', 'btc reach', 'eth reach']
    candidates = []
    for m in markets:
        q = str(m.get('question', '') or m.get('title', '')).lower()
        if any(kw in q for kw in keywords):
            yes_price = 0.0
            op = m.get('outcomePrices')
            if op and len(op) >= 1:
                try:
                    yes_price = float(op[0])
                except:
                    pass
            candidates.append({
                'question': (m.get('question') or m.get('title', ''))[:90],
                'yes_price': yes_price,
                'volume': float(m.get('volume') or 0),
                'cid': m.get('conditionId', ''),
                'end': m.get('endDate', ''),
            })

    print(f'=== MERCADOS BTC/ETH PRECIO TARGET ACTIVOS: {len(candidates)} ===')
    print(f'{"PRECIO YES":>10} {"VOL":>10}  MERCADO')
    print('-'*90)
    for c in sorted(candidates, key=lambda x: x['yes_price'], reverse=True):
        yes = c['yes_price']
        # Identify target price from question
        tgt_m = re.search(r'\$([0-9,]+)', c['question'])
        tgt = int(tgt_m.group(1).replace(',','')) if tgt_m else 0

        # Rough EV with fund_prob estimation
        asset = 'BTC' if 'bitcoin' in c['question'].lower() else 'ETH'
        spot = btc_price if asset == 'BTC' else eth_price
        edge_note = ''
        if tgt > 0 and yes > 0.05 and yes < 0.95:
            gap = (spot - tgt) / spot if 'above' in c['question'].lower() else (tgt - spot) / spot
            ev_approx = calc_ev(0.70, yes, 2.0) if gap > 0 else calc_ev(0.30, yes, 2.0)
            edge_note = f' EV~{ev_approx:+.2f}'

        print(f'  YES={yes:.3f}  vol=${c["volume"]:>9,.0f}  {c["question"][:65]}{edge_note}')

asyncio.run(main())
