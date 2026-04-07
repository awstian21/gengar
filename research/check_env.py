import sys
print("Python:", sys.version)
try:
    import pyarrow
    print("pyarrow:", pyarrow.__version__)
except ImportError:
    print("pyarrow: NOT INSTALLED")
try:
    import pandas as pd
    print("pandas:", pd.__version__)
except ImportError:
    print("pandas: NOT INSTALLED")
try:
    import glob, os
    BASE = r'C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades'
    files = glob.glob(BASE + '/*.parquet')
    print(f"Parquet files: {len(files)}")
    # Read smallest
    small = min(files, key=os.path.getsize)
    print(f"Reading: {os.path.basename(small)} ({os.path.getsize(small)//1024} KB)")
    df = pd.read_parquet(small)
    print(f"Cols: {list(df.columns)}")
    print(f"Rows: {len(df)}")
    print(df.dtypes)
    print(df.head(3).to_string())
except Exception as e:
    print(f"Error: {e}")
