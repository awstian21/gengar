"""Quick inspection of the 100M trades parquet dataset."""
import glob, os, pandas as pd

BASE = r'C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades'

files = glob.glob(BASE + '/*.parquet')
print(f'Total files: {len(files)}')

# Pick a small file first
files_sorted = sorted(files, key=os.path.getsize)
small = files_sorted[0]
print(f'Smallest file: {os.path.basename(small)} ({os.path.getsize(small)//1024} KB)')

df = pd.read_parquet(small)
print(f'\nColumns: {list(df.columns)}')
print(f'Rows: {len(df)}')
print(f'Dtypes:\n{df.dtypes}')
print(f'\nSample rows:')
print(df.head(5).to_string())
