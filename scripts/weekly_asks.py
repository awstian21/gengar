"""Get live CLOB ask prices for weekly crypto markets."""
import sys, io, os, asyncio, aiohttp, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
os.chdir(r'D:\claude\polybot')

FEE_RATE = 0.072

def calc_ev(fp, ask, stake=2.0):
    if not ask or ask <= 0:
        return None
    win_return = (1.0 / ask - 1.0) - FEE_RATE * (1.0 - ask)
    return stake * (fp * win_return - (1.0 - fp))

async def main():
    GAMMA = 'https://gamma-api.polymarket.com'
    CLOB  = 'https://clob.polymarket.com'

    async with aiohttp.ClientSession() as s:
        async with s.get(f'{GAMMA}/markets?active=true&limit=500&order=volume&ascending=false',
                         timeout=aiohttp.ClientTimeout(total=15)) as r:
            markets = await r.json()

    # Find BTC/ETH price target markets
    targets = []
    for m in markets:
        q = str(m.get('question','') or m.get('title','')).lower()
        if any(x in q for x in ['68,000', '68000', '74,000', '74000', '76,000', '76000',
                                  '2,400', '2400', '80,000', '82,000', '84,000']) and \
           any(x in q for x in ['bitcoin', 'ethereum', 'btc', 'eth']):
            # Get token IDs
            tokens = m.get('tokens') or []
            yes_id = ''
            for tok in tokens:
                if isinstance(tok, dict) and 'YES' in str(tok.get('outcome','')).upper():
                    yes_id = str(tok.get('token_id',''))
                    break
            # Try clobTokenIds
            if not yes_id:
                clob_ids = m.get('clobTokenIds') or []
                if clob_ids:
                    yes_id = str(clob_ids[0])

            # Get gamma price
            op = m.get('outcomePrices')
            yes_price = 0.0
            if isinstance(op, list) and len(op) >= 1:
                try:
                    yes_price = float(op[0])
                except:
                    try:
                        yes_price = float(json.loads(op[0]) if isinstance(op[0], str) else op[0])
                    except:
                        pass
            elif isinstance(op, str):
                try:
                    parsed = json.loads(op)
                    yes_price = float(parsed[0]) if parsed else 0
                except:
                    pass

            targets.append({
                'q': (m.get('question') or m.get('title',''))[:75],
                'yes_p': yes_price,
                'yes_id': yes_id,
                'end': m.get('endDate','')[:10],
                'vol': float(m.get('volume') or 0),
            })

    print(f'Markets found: {len(targets)}')
    print()

    for t in sorted(targets, key=lambda x: x['yes_p'], reverse=True):
        ask = None
        if t['yes_id']:
            try:
                async with aiohttp.ClientSession() as s2:
                    async with s2.get(f'{CLOB}/book', params={'token_id': t['yes_id']},
                                      timeout=aiohttp.ClientTimeout(total=5)) as r:
                        if r.status == 200:
                            data = await r.json()
                            asks = sorted(data.get('asks',[]), key=lambda x: float(x.get('price',1)))
                            if asks:
                                ask = float(asks[0]['price'])
            except:
                pass

        ask_s = f'{ask:.3f}' if ask else 'N/A'
        gamma_s = f'{t["yes_p"]:.3f}'
        vol_s = f'${t["vol"]:>10,.0f}'
        print(f'  gamma={gamma_s} | ask={ask_s:<6} | {vol_s} | {t["end"]} | {t["q"]}')

asyncio.run(main())
