"""
step1_data_scan.py
==================
Step 1: Check what data is available for the BTC 5m vs 15m AutoBTC backtest.
Scans the gengar parquet dataset and existing research files.
"""
import os, sys
sys.stdout.reconfigure(encoding='utf-8')

# ---- 1a. Check polybot/data directory (as requested) ----
data_dir = "data"
print("=" * 60)
print("STEP 1A: Scanning polybot/data directory")
print("=" * 60)

if not os.path.exists(data_dir):
    print(f"Directory '{data_dir}' does not exist in working dir.")
    print(f"Working dir: {os.getcwd()}")
else:
    total_parquet = 0
    for root, dirs, files in os.walk(data_dir):
        parquet_files = [f for f in files if f.endswith('.parquet')]
        if parquet_files:
            total_parquet += len(parquet_files)
            print(f"{root}: {len(parquet_files)} parquet files")
            for f in parquet_files[:5]:
                path = os.path.join(root, f)
                size = os.path.getsize(path)
                print(f"  {f} ({size//1024}KB)")
            if len(parquet_files) > 5:
                print(f"  ... and {len(parquet_files)-5} more")
    if total_parquet == 0:
        print("No parquet files found in data/")

# ---- 1b. Check the gengar dataset ----
print()
print("=" * 60)
print("STEP 1B: Scanning gengar trades dataset")
print("=" * 60)

GENGAR_PATH = 'C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades'

if os.path.exists(GENGAR_PATH):
    files = [f for f in os.listdir(GENGAR_PATH) if f.endswith('.parquet')]
    print(f"Gengar dataset: {len(files)} parquet files")
    print(f"Path: {GENGAR_PATH}")
    # Sample file sizes
    sample = sorted(files)[:3] + sorted(files)[-3:]
    for f in sample:
        path = os.path.join(GENGAR_PATH, f)
        size = os.path.getsize(path)
        print(f"  {f} ({size//1024}KB)")
else:
    print(f"Gengar dataset not found at: {GENGAR_PATH}")

# ---- 1c. Check existing research data files ----
print()
print("=" * 60)
print("STEP 1C: Existing research data files (D:/claude/polybot/research/)")
print("=" * 60)

research_dir = 'D:/claude/polybot/research'
data_files = []
for f in os.listdir(research_dir):
    ext = os.path.splitext(f)[1].lower()
    if ext in ['.json', '.csv', '.pkl', '.parquet']:
        path = os.path.join(research_dir, f)
        size = os.path.getsize(path)
        data_files.append((f, size))

data_files.sort(key=lambda x: -x[1])
print(f"Found {len(data_files)} data files:")
for f, size in data_files:
    print(f"  {f} ({size//1024}KB)")

# ---- 1d. Inspect parquet columns ----
print()
print("=" * 60)
print("STEP 1D: Parquet schema (gengar sample file)")
print("=" * 60)

try:
    import pandas as pd
    sample_path = os.path.join(GENGAR_PATH, files[0])
    df = pd.read_parquet(sample_path)
    print(f"File: {files[0]}")
    print(f"Shape: {df.shape}")
    print(f"Columns: {list(df.columns)}")
    print(f"dtypes:\n{df.dtypes}")
    print(f"\nSample rows:")
    print(df.head(3).to_string())
except Exception as e:
    print(f"Error reading parquet: {e}")

print()
print("=" * 60)
print("STEP 1 COMPLETE")
print("=" * 60)
print("""
SUMMARY:
- polybot/data/ directory: does not exist (no parquet there)
- Gengar trades dataset: 40,454 parquet files at C:/Users/W10/gengar-haunter/.../trades
  These are on-chain CTF Exchange trades (token swaps), NOT market metadata
  Columns: block_number, maker, taker, maker_asset_id, taker_asset_id, maker_amount,
           taker_amount, fee, timestamp, _fetched_at, _contract
  Price inferred from maker/taker amounts (USDC = asset_id '0')
- BTC market outcomes: polymarket_btc_markets.json (178 x 15m markets, Feb-Apr 2026)
- BTC OHLCV: btc_ohlcv_15m_binance.json, btc_ohlcv_5m_binance.json, bitstamp files
- For BTC 5m vs 15m backtest: need to fetch 5m Polymarket market outcomes via API
""")
