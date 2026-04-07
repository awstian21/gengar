"""
step2_load_btc_markets.py  (revised)
=====================================
Step 2: Fetch ALL BTC Polymarket 5m markets, combine with 15m, and
analyze next-candle signal match vs market winner.

Data sources:
  - 15m: polymarket_btc_markets.json (178 resolved markets, already cached)
  - 5m: fetch from gamma-api using slug pattern btc-updown-5m-{ts}
  - OHLCV: btc_bitstamp_5m.json + btc_bitstamp_15m.json (90-day out-of-sample)
"""
import sys, os, json, time, math, datetime
sys.stdout.reconfigure(encoding='utf-8')
import requests
import pandas as pd
import numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

RESEARCH = 'D:/claude/polybot/research'
MARKETS_15M = os.path.join(RESEARCH, 'polymarket_btc_markets.json')
MARKETS_5M  = os.path.join(RESEARCH, 'polymarket_btc_5m_markets.json')
BITSTAMP_5M  = os.path.join(RESEARCH, 'btc_bitstamp_5m.json')
BITSTAMP_15M = os.path.join(RESEARCH, 'btc_bitstamp_15m.json')

GAMMA_URL = 'https://gamma-api.polymarket.com/markets'

def parse_outcome_prices(raw):
    """Handle outcomePrices which can be a list or JSON string."""
    if isinstance(raw, list):
        return [float(p) for p in raw]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return [float(p) for p in parsed]
        except:
            return []
    return []

def parse_outcomes(raw):
    """Handle outcomes field (list or JSON string)."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except:
            return ['Up', 'Down']
    return ['Up', 'Down']

def infer_winner(m):
    """Infer market winner from outcomePrices or winner field."""
    # Explicit winner field
    w = m.get('winner')
    if w in ('Up', 'Down'):
        return w

    # Infer from outcomePrices
    op = parse_outcome_prices(m.get('outcomePrices', []))
    outcomes = parse_outcomes(m.get('outcomes', '["Up","Down"]'))

    if op and len(op) == len(outcomes):
        max_price = max(op)
        if max_price >= 0.95:  # nearly resolved
            idx = op.index(max_price)
            return outcomes[idx]

    # Infer from lastTradePrice (for binary markets: Up=token0)
    ltp = m.get('lastTradePrice')
    if ltp is not None:
        try:
            ltp = float(ltp)
            if ltp >= 0.95:
                return 'Up'
            elif ltp <= 0.05:
                return 'Down'
        except:
            pass

    return None

# ---------------------------------------------------------------------------
# PART A: Load existing 15m markets
# ---------------------------------------------------------------------------
print("=" * 65)
print("PART A: Load existing 15m BTC markets")
print("=" * 65)

with open(MARKETS_15M) as f:
    markets_15m = json.load(f)

resolved_15m = []
for m in markets_15m:
    w = infer_winner(m)
    if w:
        m2 = dict(m)
        m2['winner'] = w
        resolved_15m.append(m2)

ts_list_15m = sorted(m['start_ts'] for m in resolved_15m)
print(f"Total 15m markets: {len(markets_15m)}")
print(f"Resolved 15m markets: {len(resolved_15m)}")
print(f"Date range: {datetime.datetime.fromtimestamp(ts_list_15m[0], datetime.UTC).strftime('%Y-%m-%d %H:%M')} "
      f"→ {datetime.datetime.fromtimestamp(ts_list_15m[-1], datetime.UTC).strftime('%Y-%m-%d %H:%M')} UTC")
winners_15m = Counter(m['winner'] for m in resolved_15m)
print(f"Winners: {dict(winners_15m)} (Up%: {winners_15m['Up']/len(resolved_15m):.1%})")
prices_15m = [float(m.get('lastTradePrice', 0)) for m in resolved_15m if m.get('lastTradePrice') is not None]
print(f"lastTradePrice: mean={np.mean(prices_15m):.4f} median={np.median(prices_15m):.4f}")

# ---------------------------------------------------------------------------
# PART B: Fetch 5m markets
# ---------------------------------------------------------------------------
print()
print("=" * 65)
print("PART B: Fetch BTC 5m markets (concurrent slug-based)")
print("=" * 65)

# Generate all 5m timestamps in the same date range as 15m markets
ts_min = min(m['start_ts'] for m in markets_15m)
ts_max = max(m.get('end_ts', m['start_ts'] + 900) for m in markets_15m)

ts_5m_start = (ts_min // 300) * 300
ts_5m_end   = ts_max + 300

timestamps_5m = list(range(ts_5m_start, ts_5m_end, 300))
print(f"Expected 5m timestamps: {len(timestamps_5m)} ({len(timestamps_5m)*300//3600:.0f} hours)")

# Check if cache exists and is fresh
if os.path.exists(MARKETS_5M):
    age_h = (time.time() - os.path.getmtime(MARKETS_5M)) / 3600
    with open(MARKETS_5M) as f:
        cached = json.load(f)
    print(f"Found cache: {len(cached)} markets ({age_h:.1f}h old)")
    if len(cached) > 100:
        markets_5m = cached
        print("Using cache.")
    else:
        markets_5m = []
        print("Cache too small, will re-fetch.")
else:
    markets_5m = []

if len(markets_5m) < 100:
    print("Fetching 5m markets from gamma API (concurrent, 20 workers)...")
    print("This may take 2-5 minutes for ~10,000 markets...")

    session = requests.Session()
    adapter = requests.adapters.HTTPAdapter(max_retries=3)
    session.mount('https://', adapter)

    fetched = []
    not_found = 0
    errors = 0

    def fetch_one(ts):
        slug = f'btc-updown-5m-{ts}'
        try:
            r = session.get(GAMMA_URL, params={'slug': slug}, timeout=10)
            data = r.json()
            if data and isinstance(data, list):
                return data[0]
            return None
        except Exception:
            return None

    # Fetch in batches of 1000 with progress
    batch_size = 1000
    all_fetched = []

    for batch_start in range(0, len(timestamps_5m), batch_size):
        batch_ts = timestamps_5m[batch_start:batch_start + batch_size]

        with ThreadPoolExecutor(max_workers=20) as executor:
            futures = {executor.submit(fetch_one, ts): ts for ts in batch_ts}
            for fut in as_completed(futures):
                result = fut.result()
                if result:
                    all_fetched.append(result)
                else:
                    not_found += 1

        pct = (batch_start + len(batch_ts)) / len(timestamps_5m) * 100
        print(f"  Progress: {batch_start + len(batch_ts)}/{len(timestamps_5m)} "
              f"({pct:.0f}%) — found: {len(all_fetched)} markets")
        time.sleep(0.5)  # brief pause between batches

    markets_5m = all_fetched
    print(f"\nTotal 5m markets fetched: {len(markets_5m)}")
    print(f"Not found: {not_found}")

    with open(MARKETS_5M, 'w') as f:
        json.dump(markets_5m, f, indent=2)
    print(f"Saved to {MARKETS_5M}")

# ---------------------------------------------------------------------------
# PART C: Analyze 5m markets
# ---------------------------------------------------------------------------
print()
print("=" * 65)
print("PART C: Analyze 5m BTC markets")
print("=" * 65)

print(f"Total 5m markets loaded: {len(markets_5m)}")

resolved_5m = []
for m in markets_5m:
    w = infer_winner(m)
    if w:
        m2 = dict(m)
        m2['winner'] = w
        # Extract start_ts from slug
        slug = m2.get('slug', '')
        if slug.startswith('btc-updown-5m-'):
            try:
                m2['start_ts'] = int(slug.split('-')[-1])
            except:
                pass
        resolved_5m.append(m2)

print(f"Resolved 5m markets: {len(resolved_5m)}")

if resolved_5m:
    ts5m = sorted(m['start_ts'] for m in resolved_5m if 'start_ts' in m)
    print(f"Date range: {datetime.datetime.fromtimestamp(ts5m[0], datetime.UTC).strftime('%Y-%m-%d %H:%M')} "
          f"→ {datetime.datetime.fromtimestamp(ts5m[-1], datetime.UTC).strftime('%Y-%m-%d %H:%M')} UTC")
    winners_5m = Counter(m['winner'] for m in resolved_5m)
    print(f"Winners: {dict(winners_5m)} (Up%: {winners_5m['Up']/len(resolved_5m):.1%})")

    prices_5m = [float(m.get('lastTradePrice', 0)) for m in resolved_5m
                 if m.get('lastTradePrice') is not None]
    if prices_5m:
        print(f"lastTradePrice: mean={np.mean(prices_5m):.4f} median={np.median(prices_5m):.4f}")

    # Volume stats
    vols = [float(m.get('volumeNum', m.get('volume', 0)) or 0) for m in resolved_5m]
    print(f"Volume per market: mean=${np.mean(vols):,.0f} median=${np.median(vols):,.0f}")
    print(f"Total 5m volume: ${sum(vols):,.0f}")

# ---------------------------------------------------------------------------
# PART D: Load OHLCV
# ---------------------------------------------------------------------------
print()
print("=" * 65)
print("PART D: Load OHLCV price data (Bitstamp)")
print("=" * 65)

def load_ohlcv(path):
    with open(path) as f:
        data = json.load(f)
    candles = data if isinstance(data, list) else data.get('data', data.get('candles', []))
    df = pd.DataFrame(candles)
    col_map = {'t': 'timestamp', 'o': 'open', 'h': 'high', 'l': 'low',
               'c': 'close', 'v': 'volume', 'time': 'timestamp'}
    df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})
    for col in ['timestamp', 'open', 'high', 'low', 'close', 'volume']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    df = df.dropna(subset=['timestamp', 'close']).sort_values('timestamp').reset_index(drop=True)
    df['timestamp'] = df['timestamp'].astype(int)
    return df

df_5m_ohlcv = load_ohlcv(BITSTAMP_5M)
df_15m_ohlcv = load_ohlcv(BITSTAMP_15M)

print(f"Bitstamp 5m OHLCV: {len(df_5m_ohlcv)} candles")
print(f"  Range: {datetime.datetime.fromtimestamp(int(df_5m_ohlcv['timestamp'].min()), datetime.UTC).strftime('%Y-%m-%d')} "
      f"→ {datetime.datetime.fromtimestamp(int(df_5m_ohlcv['timestamp'].max()), datetime.UTC).strftime('%Y-%m-%d')}")
print(f"Bitstamp 15m OHLCV: {len(df_15m_ohlcv)} candles")
print(f"  Range: {datetime.datetime.fromtimestamp(int(df_15m_ohlcv['timestamp'].min()), datetime.UTC).strftime('%Y-%m-%d')} "
      f"→ {datetime.datetime.fromtimestamp(int(df_15m_ohlcv['timestamp'].max()), datetime.UTC).strftime('%Y-%m-%d')}")

# ---------------------------------------------------------------------------
# PART E: Signal match analysis
# ---------------------------------------------------------------------------
print()
print("=" * 65)
print("PART E: Signal Match (next-candle close direction vs market winner)")
print("=" * 65)

def analyze_signal_match(markets_resolved, df_ohlcv, tf_label, candle_sec):
    ts_to_close = dict(zip(df_ohlcv['timestamp'].tolist(), df_ohlcv['close'].tolist()))

    matches = mismatches = no_data = 0
    results = []

    for m in markets_resolved:
        start_ts = m.get('start_ts')
        if start_ts is None:
            no_data += 1
            continue

        candle_ts = (start_ts // candle_sec) * candle_sec
        curr_close = None
        next_close = None

        # Try exact match and nearby
        for delta in [0, candle_sec, -candle_sec, 2*candle_sec, -2*candle_sec]:
            c = ts_to_close.get(candle_ts + delta)
            n = ts_to_close.get(candle_ts + delta + candle_sec)
            if c is not None and n is not None:
                curr_close, next_close = c, n
                break

        if curr_close is None or next_close is None:
            no_data += 1
            continue

        direction = 'Up' if next_close >= curr_close else 'Down'
        winner = m.get('winner')

        results.append({
            'start_ts': start_ts,
            'ohlcv_direction': direction,
            'market_winner': winner,
            'match': direction == winner,
            'price_change_pct': (next_close - curr_close) / curr_close * 100,
            'last_trade_price': float(m.get('lastTradePrice', 0) or 0),
        })

        if direction == winner:
            matches += 1
        else:
            mismatches += 1

    total = matches + mismatches
    print(f"\n{tf_label} Signal Match:")
    print(f"  Markets analyzed: {total}  |  No OHLCV data: {no_data}")
    if total > 0:
        mr = matches / total
        print(f"  Matches: {matches} ({mr:.1%})  |  Mismatches: {mismatches} ({1-mr:.1%})")
        print(f"  Interpretation: {'OHLCV LEADS market' if mr > 0.5 else 'OHLCV LAGS market'} "
              f"({'edge' if abs(mr-0.5)>0.03 else 'near-random'})")

        if results:
            df_r = pd.DataFrame(results)
            # Win rate conditional on price change magnitude
            print(f"\n  Match rate by |price_change|:")
            for lo, hi in [(0, 0.05), (0.05, 0.15), (0.15, 0.30), (0.30, 1.0)]:
                sub = df_r[df_r['price_change_pct'].abs().between(lo, hi)]
                if len(sub) > 5:
                    wr = sub['match'].mean()
                    print(f"    |chg| [{lo:.0%}-{hi:.0%}]: n={len(sub):,} match={wr:.1%}")

    return {'total': total, 'matches': matches, 'match_rate': matches/total if total > 0 else 0}

r15 = analyze_signal_match(resolved_15m, df_15m_ohlcv, '15m', 900)
r5  = analyze_signal_match(resolved_5m,  df_5m_ohlcv,  '5m',  300)

print()
print("=" * 65)
print("SUMMARY")
print("=" * 65)
print(f"15m: {r15['total']} markets analyzed, match_rate={r15['match_rate']:.1%}")
print(f" 5m: {r5['total']} markets analyzed, match_rate={r5['match_rate']:.1%}")
if r15['total'] > 0 and r5['total'] > 0:
    diff = r5['match_rate'] - r15['match_rate']
    print(f"Difference (5m - 15m): {diff:+.1%}")

print()
print("STEP 2 COMPLETE")
