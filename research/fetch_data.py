"""
Step 1: Fetch BTC/USD OHLCV data from Bitstamp API
Fetches 5min and 15min candles with pagination
"""
import requests
import json
import time
import sys

# Fix encoding for Windows
if sys.stdout.encoding != 'utf-8':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

BASE_URL = "https://www.bitstamp.net/api/v2/ohlc/btcusd/"

def fetch_ohlcv(step, start_ts, limit=1000):
    """Fetch OHLCV data from Bitstamp"""
    params = {
        "step": step,
        "limit": limit,
        "start": start_ts,
    }
    try:
        r = requests.get(BASE_URL, params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        return data.get("data", {}).get("ohlc", [])
    except Exception as e:
        print(f"Error fetching data: {e}")
        return []

def fetch_multiple_batches(step, num_candles_target=3500):
    """Fetch multiple batches to get enough candles"""
    all_candles = []

    # Calculate how far back we need to go
    # Each candle = step seconds
    # For 3500 candles at 5min: 3500 * 300 = 1,050,000 seconds = ~12 days
    # For 3500 candles at 15min: 3500 * 900 = 3,150,000 seconds = ~36 days

    import time
    now = int(time.time())

    # Start from enough in the past
    total_seconds = num_candles_target * step
    start_ts = now - total_seconds - (step * 100)  # extra buffer

    batch_size = 1000
    current_start = start_ts

    while len(all_candles) < num_candles_target:
        print(f"  Fetching batch from ts={current_start} (have {len(all_candles)} candles so far)...")
        batch = fetch_ohlcv(step, current_start, batch_size)

        if not batch:
            print("  No data returned, stopping")
            break

        all_candles.extend(batch)

        # Next batch starts after last candle
        last_ts = int(batch[-1]["timestamp"])
        current_start = last_ts + step

        # Check if we have enough
        if len(batch) < batch_size:
            print(f"  Got less than batch_size ({len(batch)}), likely at present time")
            # Try to get recent data too
            break

        time.sleep(0.5)  # Rate limit courtesy

    # Remove duplicates and sort
    seen = set()
    unique_candles = []
    for c in all_candles:
        ts = c["timestamp"]
        if ts not in seen:
            seen.add(ts)
            unique_candles.append(c)

    unique_candles.sort(key=lambda x: int(x["timestamp"]))
    return unique_candles

print("=== Fetching BTC/USD OHLCV Data from Bitstamp ===")
print()

# Fetch 5-minute candles
print("Fetching 5-minute candles...")
candles_5m = fetch_multiple_batches(step=300, num_candles_target=3500)
print(f"Total 5min candles: {len(candles_5m)}")

if candles_5m:
    import datetime
    first_ts = datetime.datetime.fromtimestamp(int(candles_5m[0]["timestamp"]))
    last_ts = datetime.datetime.fromtimestamp(int(candles_5m[-1]["timestamp"]))
    print(f"  Date range: {first_ts} to {last_ts}")

print()

# Fetch 15-minute candles
print("Fetching 15-minute candles...")
candles_15m = fetch_multiple_batches(step=900, num_candles_target=3500)
print(f"Total 15min candles: {len(candles_15m)}")

if candles_15m:
    first_ts = datetime.datetime.fromtimestamp(int(candles_15m[0]["timestamp"]))
    last_ts = datetime.datetime.fromtimestamp(int(candles_15m[-1]["timestamp"]))
    print(f"  Date range: {first_ts} to {last_ts}")

# Save to JSON files
output_5m = "D:/claude/polybot/research/btc_ohlcv_5m.json"
output_15m = "D:/claude/polybot/research/btc_ohlcv_15m.json"

with open(output_5m, "w") as f:
    json.dump(candles_5m, f, indent=2)
print(f"\nSaved 5min data to {output_5m}")

with open(output_15m, "w") as f:
    json.dump(candles_15m, f, indent=2)
print(f"Saved 15min data to {output_15m}")

print("\nData fetch complete!")
print(f"5min candles: {len(candles_5m)}")
print(f"15min candles: {len(candles_15m)}")
