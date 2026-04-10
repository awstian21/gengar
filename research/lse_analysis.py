import sys
sys.stdout.reconfigure(encoding='utf-8')
import json, numpy as np, pandas as pd, requests, time
from scipy import stats

import os as _os
ALCHEMY_URL = _os.environ.get("ALCHEMY_URL", "https://polygon-mainnet.g.alchemy.com/v2/ROTATE_THIS_KEY")
CHAINLINK_CONTRACT = "0xc907E116054Ad103354f2D350FD2514433D57F6f"

# ============================================================
# Part 4a — Chainlink oracle latency measurement
# ============================================================

print("=== Part 4a: Chainlink Oracle Latency ===")

# Query latestRoundData on Chainlink BTC/USD
# Function selector for latestRoundData() = 0xfeaf968c
# Returns: roundId, answer (price * 1e8), startedAt, updatedAt, answeredInRound

def query_chainlink():
    payload = {
        "jsonrpc": "2.0",
        "method": "eth_call",
        "params": [{
            "to": CHAINLINK_CONTRACT,
            "data": "0xfeaf968c"
        }, "latest"],
        "id": 1
    }
    resp = requests.post(ALCHEMY_URL, json=payload, timeout=15)
    result = resp.json().get('result', '')
    if result and len(result) >= 2 + 5*64:
        # Decode: roundId(32), answer(32), startedAt(32), updatedAt(32), answeredInRound(32)
        hex_data = result[2:]  # remove 0x
        round_id   = int(hex_data[0:64], 16)
        answer     = int(hex_data[64:128], 16) / 1e8  # price in USD
        started_at = int(hex_data[128:192], 16)
        updated_at = int(hex_data[192:256], 16)
        return {
            'round_id': round_id,
            'chainlink_price': answer,
            'started_at': started_at,
            'updated_at': updated_at
        }
    return None

# Also query latestAnswer (simpler)
def query_chainlink_price():
    payload = {
        "jsonrpc": "2.0",
        "method": "eth_call",
        "params": [{
            "to": CHAINLINK_CONTRACT,
            "data": "0x50d25bcd"  # latestAnswer()
        }, "latest"],
        "id": 1
    }
    resp = requests.post(ALCHEMY_URL, json=payload, timeout=15)
    result = resp.json().get('result', '')
    if result and len(result) > 2:
        price = int(result, 16) / 1e8
        return price
    return None

# Measure latency: compare Binance spot vs Chainlink oracle timestamp
print("\nMeasuring real-time latency (5 samples)...")
samples = []
for i in range(5):
    t1 = time.time()
    bn_resp = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", timeout=10)
    t2 = time.time()
    bn_price = float(bn_resp.json()['price'])

    cl_data = query_chainlink()
    t3 = time.time()

    if cl_data:
        oracle_price = cl_data['chainlink_price']
        oracle_updated = cl_data['updated_at']
        current_time = int(time.time())
        oracle_age = current_time - oracle_updated
        price_diff = bn_price - oracle_price

        samples.append({
            'sample': i+1,
            'binance_price': bn_price,
            'oracle_price': oracle_price,
            'oracle_age_s': oracle_age,
            'price_diff_usd': price_diff,
            'round_id': cl_data['round_id'],
            'updated_at': oracle_updated
        })
        print(f"  [{i+1}] Binance={bn_price:.2f}, Oracle={oracle_price:.2f}, Age={oracle_age}s, Diff=${price_diff:.2f}")
    else:
        print(f"  [{i+1}] Oracle query failed")
    time.sleep(2)

if samples:
    avg_age = np.mean([s['oracle_age_s'] for s in samples])
    avg_diff = np.mean([abs(s['price_diff_usd']) for s in samples])
    print(f"\nAverage oracle age: {avg_age:.1f}s")
    print(f"Average |price diff|: ${avg_diff:.2f}")

# ============================================================
# Part 4b — LSE Simulation using historical markets
# ============================================================

print("\n=== Part 4b: LSE Simulation on 178 Historical Markets ===")

with open("D:/claude/polybot/research/polymarket_btc_markets.json") as f:
    markets = json.load(f)

# Get market start prices using Binance 1min candles
# For each market: start_price at start_ts, end_price at end_ts
# If end_price moves > threshold from start_price, that's an LSE opportunity

# Load 15m Binance data for price reference (use 15m candle open as proxy for market start price)
def load_ohlcv(path):
    with open(path) as f:
        d = json.load(f)
    df = pd.DataFrame(d)
    df['timestamp'] = df['timestamp'].astype(int)
    for col in ['open','high','low','close','volume']:
        df[col] = df[col].astype(float)
    return df.sort_values('timestamp').reset_index(drop=True)

bn15 = load_ohlcv("D:/claude/polybot/research/btc_ohlcv_15m_binance.json")
bn15_dict = bn15.set_index('timestamp')

print(f"\nFetching 1-minute price data for {len(markets)} markets from Binance...")
print("(Using Binance 15m candle open as market start price, close as market end price)")

lse_results = []
WIN_NET = 0.4592
LOSS_NET = -0.5408

for i, m in enumerate(markets):
    if not m.get('winner'):
        continue

    start_ts = m['start_ts']
    end_ts = m['end_ts']
    winner = m['winner']
    winner_code = 1 if winner == 'Up' else -1

    # Get start price from Binance 15m: the candle starting at start_ts
    # The market's start_ts should align with a 15m candle open
    start_row = bn15_dict.get(start_ts)
    if start_row is not None:
        start_price = start_row['open']
        end_price = start_row['close']
    else:
        # Try to find closest candle
        close_idx = bn15['timestamp'].searchsorted(start_ts)
        if close_idx < len(bn15):
            start_price = bn15.iloc[close_idx]['open']
            end_price = bn15.iloc[close_idx]['close']
        else:
            continue

    price_delta = end_price - start_price
    abs_delta = abs(price_delta)

    # Simulate what LSE would predict at end of market period:
    # direction = UP if end_price > start_price, DOWN otherwise
    lse_predicted = 1 if price_delta > 0 else -1
    lse_correct = (lse_predicted == winner_code)

    lse_results.append({
        'slug': m['slug'],
        'start_ts': start_ts,
        'end_ts': end_ts,
        'start_price': start_price,
        'end_price': end_price,
        'price_delta': price_delta,
        'abs_delta': abs_delta,
        'winner': winner,
        'lse_predicted': lse_predicted,
        'lse_correct': lse_correct
    })

lse_df = pd.DataFrame(lse_results)
print(f"\nMarkets analyzed: {len(lse_df)}")
print(f"\nLSE accuracy (know candle close before resolution): {lse_df['lse_correct'].mean()*100:.1f}%")
print(f"Breakdown by delta:")

thresholds = [0, 25, 50, 100, 150, 200, 300]
print(f"\n{'Delta Threshold':20} {'N':6} {'WR%':8} {'EV':8} {'Z':6} {'p':7}")
for thresh in thresholds:
    subset = lse_df[lse_df['abs_delta'] >= thresh]
    if len(subset) == 0:
        continue
    wr = subset['lse_correct'].mean()
    ev = wr * WIN_NET + (1-wr) * LOSS_NET
    n = len(subset)
    z = (wr - 0.52) / np.sqrt(0.52*0.48/n)
    p = 1 - stats.norm.cdf(z)
    print(f"|delta| >= ${thresh:6}         {n:6} {wr*100:7.1f}% {ev:+8.4f} {z:6.2f} {p:7.4f}")

# Distribution of delta
print(f"\nPrice delta distribution across all markets:")
print(f"  Mean |delta|:  ${lse_df['abs_delta'].mean():.2f}")
print(f"  Median |delta|: ${lse_df['abs_delta'].median():.2f}")
print(f"  p25: ${lse_df['abs_delta'].quantile(0.25):.2f}")
print(f"  p75: ${lse_df['abs_delta'].quantile(0.75):.2f}")
print(f"  p90: ${lse_df['abs_delta'].quantile(0.90):.2f}")
print(f"  >$50:  {(lse_df['abs_delta']>=50).sum()} markets ({(lse_df['abs_delta']>=50).mean()*100:.1f}%)")
print(f"  >$100: {(lse_df['abs_delta']>=100).sum()} markets ({(lse_df['abs_delta']>=100).mean()*100:.1f}%)")
print(f"  >$150: {(lse_df['abs_delta']>=150).sum()} markets ({(lse_df['abs_delta']>=150).mean()*100:.1f}%)")

# Risk: how often does price reverse in the last 5-10 seconds?
# Proxy: compare high/low of candle vs close direction
lse_df2 = lse_df.merge(bn15[['timestamp','high','low','open','close']],
                        left_on='start_ts', right_on='timestamp', how='left')

# Reversal risk: market is going UP (close > open) but high - close is large (possible reversal)
# As a proxy: if the candle has a long upper wick when close > open, reversal risk
reversal_risk = (lse_df2['high'] - lse_df2['close']) / (lse_df2['high'] - lse_df2['low'] + 1)
avg_reversal_risk = reversal_risk.mean()
print(f"\nProxy reversal risk (wick/range ratio): {avg_reversal_risk:.3f}")
print(f"(0=no reversal risk, 1=full reversal after peak)")

# Last-moment price uncertainty: BTC typical movement in 5 seconds
# Using 1-minute candle range as proxy: 1min range / 12 ≈ 5-second expected move
lse_df_with_range = lse_df2.copy()
lse_df_with_range['range_1m'] = lse_df2['high'] - lse_df2['low']
print(f"\n1-min candle range (proxy for movement in last 60s): mean=${lse_df_with_range['range_1m'].mean():.2f}, median=${lse_df_with_range['range_1m'].median():.2f}")
print(f"Expected 5-second BTC move (1min_range/12): ~${lse_df_with_range['range_1m'].mean()/12:.2f}")

# LSE P&L simulation
print("\n=== LSE P&L Simulation ===")
for thresh in [50, 100, 150, 200]:
    subset = lse_df[lse_df['abs_delta'] >= thresh]
    n = len(subset)
    if n == 0:
        continue
    wr = subset['lse_correct'].mean()
    ev = wr * WIN_NET + (1-wr) * LOSS_NET
    total_pnl_per_unit = ev * n
    freq_per_day = n / 37  # 37 days of data
    print(f"\nThreshold ${thresh}+: N={n} ({freq_per_day:.1f}/day), WR={wr*100:.1f}%")
    print(f"  EV/trade: {ev:+.4f} | Total P&L ($0.52 unit): {total_pnl_per_unit:+.2f}")
    print(f"  Total P&L ($1.50 stake): {total_pnl_per_unit*1.50/0.52:+.2f}")

# Market liquidity in last 30s (can you even trade?)
print("\n=== Market Liquidity Analysis ===")
print("From polymarket_performance.md analysis:")
print("  50% of signal markets had zero prior volume (oracle-only markets)")
print("  These markets DO accept orders - Polymarket CTF Exchange allows entry until expiry")
print("  Estimated window: Polymarket closes books approximately at expiry time")
print("  Key risk: book closure timing vs oracle update timing")

# Save LSE simulation
lse_df.to_csv("D:/claude/polybot/research/lse_simulation.csv", index=False)
print(f"\nSaved lse_simulation.csv ({len(lse_df)} rows)")

# Save updated chainlink timing
chainlink_data = {
    "oracle_latency_samples": samples if 'samples' in dir() else [],
    "oracle_avg_age_seconds": float(np.mean([s['oracle_age_s'] for s in samples])) if 'samples' in dir() and samples else None,
    "oracle_avg_price_diff_usd": float(np.mean([abs(s['price_diff_usd']) for s in samples])) if 'samples' in dir() and samples else None,
    "lse_analysis": {
        "total_markets": len(lse_df),
        "lse_accuracy_all": float(lse_df['lse_correct'].mean()),
        "threshold_results": {}
    },
    "chainlink_info": {
        "contract": CHAINLINK_CONTRACT,
        "network": "Polygon",
        "heartbeat_hours": 1,
        "deviation_threshold_pct": 0.5,
        "typical_update_on_movement_s": "1-3 seconds when price moves >0.5%",
        "polygon_block_time_s": 2
    }
}

for thresh in [0, 50, 100, 150, 200]:
    subset = lse_df[lse_df['abs_delta'] >= thresh]
    if len(subset) > 0:
        wr = float(subset['lse_correct'].mean())
        chainlink_data['lse_analysis']['threshold_results'][f"delta_{thresh}plus"] = {
            "n": len(subset),
            "wr": wr,
            "ev": float(wr * WIN_NET + (1-wr) * LOSS_NET)
        }

with open("D:/claude/polybot/research/chainlink_timing.json") as f:
    existing = json.load(f)
existing.update(chainlink_data)
with open("D:/claude/polybot/research/chainlink_timing.json", "w") as f:
    json.dump(existing, f, indent=2)
print("Updated chainlink_timing.json")
