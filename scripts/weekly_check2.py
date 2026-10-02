"""Check WEEKLY_CRYPTO markets using the same logic as the module."""
import sys, io, os, asyncio, aiohttp, re, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
os.chdir(r'D:\claude\polybot')

FEE_RATE = 0.072
MIN_EV_USDC = 0.10

def calc_ev(fundamental_prob, ask, stake):
    win_return = (1.0 / ask - 1.0) - FEE_RATE * (1.0 - ask)
    return stake * (fundamental_prob * win_return - (1.0 - fundamental_prob))

def fundamental_prob(spot, target, days, direction='above'):
    sigma_daily = 0.035  # BTC daily vol ~3.5%
    sigma_T = sigma_daily * math.sqrt(days)
    drift = 0.0
    S, X = spot, target
    if sigma_T == 0:
        return 1.0 if (S >= X if direction == 'above' else S <= X) else 0.0
    d2 = (math.log(S / X) + drift * days - 0.5 * sigma_T ** 2) / sigma_T
    prob = 0.5 * (1.0 + math.erf(d2 / math.sqrt(2)))
    if direction == 'above':
        return prob if S >= X else (1.0 - prob)
    else:
        return (1.0 - prob) if S >= X else prob

async def main():
    GAMMA = 'https://gamma-api.polymarket.com'
    CLOB  = 'https://clob.polymarket.com'

    # Binance prices
    async with aiohttp.ClientSession() as sess:
        async with sess.get('https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT', timeout=aiohttp.ClientTimeout(total=5)) as r:
            btc = float((await r.json())['price'])
        async with sess.get('https://api.binance.com/api/v3/ticker/price?symbol=ETHUSDT', timeout=aiohttp.ClientTimeout(total=5)) as r:
            eth = float((await r.json())['price'])

    print(f'BTC=${btc:,.0f} | ETH=${eth:,.0f}')

    # Use weekly_crypto_trader internal scanner logic
    sys.path.insert(0, r'D:\claude\polybot')
    from engine.modules.weekly_crypto_trader import WeeklyCryptoTrader
    trader = WeeklyCryptoTrader.__new__(WeeklyCryptoTrader)

    async with aiohttp.ClientSession() as sess:
        markets_vol = []
        async with sess.get(f'{GAMMA}/markets?active=true&limit=500&order=volume&ascending=false',
                             timeout=aiohttp.ClientTimeout(total=15)) as r:
            markets_vol = await r.json()
        events_task = asyncio.create_task(trader._fetch_btc_monthly_events(sess))
        markets_evt = await events_task

    all_markets = {m.get('conditionId'): m for m in markets_vol + markets_evt if m.get('conditionId')}
    all_markets = list(all_markets.values())
    print(f'Total markets: {len(all_markets)}')

    # _filter_candidates
    from engine.modules.weekly_crypto_trader import _filter_candidates
    candidates = _filter_candidates(all_markets)
    print(f'Candidates after filter: {len(candidates)}')
    print()
    print('=== MERCADOS CANDIDATOS HOY ===')
    print(f'{"YES ask":>8} {"fund_p":>7} {"EV@2$":>7} {"days":>5}  MARKET')
    print('-'*95)

    for cand in candidates:
        q = cand['question']
        yes_id = cand.get('token_id_yes', '')
        no_id  = cand.get('token_id_no',  '')
        target = cand.get('target_price', 0)
        mtype  = cand.get('market_type', '')
        days   = cand.get('days_remaining', 0)
        asset_spot = btc if 'btc' in q.lower() or 'bitcoin' in q.lower() else eth

        # Get live ask
        ask = None
        if yes_id:
            async with aiohttp.ClientSession() as sess2:
                try:
                    async with sess2.get(f'{CLOB}/book', params={'token_id': yes_id},
                                         timeout=aiohttp.ClientTimeout(total=5)) as r:
                        if r.status == 200:
                            data = await r.json()
                            asks = sorted(data.get('asks', []), key=lambda x: float(x.get('price', 1)))
                            if asks:
                                ask = float(asks[0]['price'])
                except:
                    pass

        direction = 'above' if 'above' in q.lower() or 'reach' in q.lower() else 'below'
        fp = fundamental_prob(asset_spot, target, max(days, 0.1), direction)
        ev = calc_ev(fp, ask, 2.0) if ask else None

        ask_str = f'{ask:.3f}' if ask else 'N/A  '
        ev_str  = f'{ev:+.3f}' if ev is not None else 'N/A   '
        fp_str  = f'{fp:.1%}'
        print(f'  {ask_str:>8} {fp_str:>7} {ev_str:>7} {days:>5.1f}  {q[:65]}')

asyncio.run(main())
