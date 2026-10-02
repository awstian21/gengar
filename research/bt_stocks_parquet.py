import sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import os
import json
import math
import pandas as pd
import numpy as np
from datetime import datetime, timezone, timedelta
from collections import defaultdict

# ─── CONFIG ───────────────────────────────────────────────────────────────────
MARKETS_DIR = r"C:\Users\W10\gengar-haunter\prediction-market-analysis\data\polymarket\markets"
TRADES_DIR  = r"C:\Users\W10\gengar-haunter\prediction-market-analysis\data\polymarket\trades"

STOCK_TICKERS = {
    "NVDA":  ["nvda", "nvidia"],
    "TSLA":  ["tsla", "tesla"],
    "AAPL":  ["aapl", "apple"],
    "NFLX":  ["nflx", "netflix"],
    "AMZN":  ["amzn", "amazon"],
    "PLTR":  ["pltr", "palantir"],
    "GOOGL": ["googl", "google"],
    "MSFT":  ["msft", "microsoft"],
    "META":  ["meta"],
}

# Polygon genesis block: block 1 = 2020-05-30 06:02:02 UTC
# Calibrated: block 82,000,000 ≈ Feb 1 2026 based on _fetched_at data
POLY_GENESIS = datetime(2020, 5, 30, 6, 2, 2, tzinfo=timezone.utc)
POLY_GENESIS_TS = POLY_GENESIS.timestamp()
# From observation: block 82M covers _fetched_at of ~Feb 1 2026
CALIB_BLOCK = 82_000_000
CALIB_DATE  = datetime(2026, 2, 1, 0, 0, 0, tzinfo=timezone.utc)
CALIB_TS    = CALIB_DATE.timestamp()
AVG_BLOCK_SEC = (CALIB_TS - POLY_GENESIS_TS) / CALIB_BLOCK  # ≈ 2.18 sec

WINDOW_BLOCKS_1H = int(3600 / AVG_BLOCK_SEC)   # 1h worth of blocks ≈ 1651
WINDOW_BLOCKS_3H = int(10800 / AVG_BLOCK_SEC)  # 3h window for 11AM ± 1.5h

MAX_MARKETS = 300  # cap for runtime


# ─── HELPERS ──────────────────────────────────────────────────────────────────

def ts_to_block(dt: datetime) -> int:
    """Convert a datetime to approximate Polygon block number."""
    return int((dt.timestamp() - POLY_GENESIS_TS) / AVG_BLOCK_SEC)


def block_to_ts(block: int) -> datetime:
    return datetime.fromtimestamp(POLY_GENESIS_TS + block * AVG_BLOCK_SEC, tz=timezone.utc)


def parse_json_field(val):
    if isinstance(val, str):
        return json.loads(val)
    return val


def get_trade_files_sorted():
    """Return list of (start_row, end_row, filename) sorted by start_row."""
    files = []
    for f in os.listdir(TRADES_DIR):
        if f.startswith("."):
            continue
        parts = f.replace("trades_", "").replace(".parquet", "").split("_")
        if len(parts) == 2:
            try:
                start, end = int(parts[0]), int(parts[1])
                files.append((start, end, f))
            except ValueError:
                pass
    files.sort()
    return files


# Build block→row_index lookup for binary search
# We sample every 200th file to build a sparse mapping
_TRADE_FILES = None
_BLOCK_INDEX = None   # list of (block_min, row_start) sorted by block_min

def _build_block_index():
    global _TRADE_FILES, _BLOCK_INDEX
    if _BLOCK_INDEX is not None:
        return
    print("[*] Building block index from trade files (sampling every 10th file)...")
    _TRADE_FILES = get_trade_files_sorted()
    mapping = []
    step = 10  # every 10th file = ~100K row granularity, ~4000 anchors
    for i in range(0, len(_TRADE_FILES), step):
        start_row, _, fname = _TRADE_FILES[i]
        try:
            df = pd.read_parquet(os.path.join(TRADES_DIR, fname), columns=["block_number"])
            mapping.append((int(df["block_number"].min()), start_row))
        except Exception:
            pass
    mapping.sort()
    _BLOCK_INDEX = mapping
    print(f"    Block index built: {len(mapping)} anchor points")
    print(f"    Block range in dataset: {mapping[0][0]:,} → {mapping[-1][0]:,}")
    # Decode to dates
    print(f"    Date range (estimated): {block_to_ts(mapping[0][0]).date()} → {block_to_ts(mapping[-1][0]).date()}")


def find_row_for_block(target_block: int) -> int:
    """Binary search: return approximate row index where block_number ≈ target_block."""
    _build_block_index()
    lo, hi = 0, len(_BLOCK_INDEX) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _BLOCK_INDEX[mid][0] <= target_block:
            lo = mid
        else:
            hi = mid - 1
    return _BLOCK_INDEX[lo][1]


def load_trades_for_block_range(block_min: int, block_max: int,
                                token_ids: set[str]) -> pd.DataFrame:
    """
    Load trade rows whose block_number falls in [block_min, block_max]
    and involve any of the given token_ids.
    Scans only the relevant portion of the sequential trade files.
    """
    _build_block_index()
    # Find approximate row start/end.
    # Near Oct 2025 each block spans ~20 rows; 3h = 4800 blocks = ~96K rows.
    # Add ±300K row buffer to handle binary search imprecision.
    ROW_BUFFER = 300_000
    row_start = max(0, find_row_for_block(block_min) - ROW_BUFFER)
    row_end   = find_row_for_block(block_max) + ROW_BUFFER

    results = []
    files_scanned = 0
    for start_row, end_row, fname in _TRADE_FILES:
        if end_row < row_start:
            continue
        if start_row > row_end:
            break
        try:
            df = pd.read_parquet(os.path.join(TRADES_DIR, fname))
            # Filter by block range
            df = df[(df["block_number"] >= block_min) & (df["block_number"] <= block_max)]
            if df.empty:
                files_scanned += 1
                continue
            # Filter by token involvement
            mask = df["maker_asset_id"].isin(token_ids) | df["taker_asset_id"].isin(token_ids)
            df = df[mask]
            if not df.empty:
                results.append(df)
            files_scanned += 1
        except Exception as e:
            pass

    if results:
        return pd.concat(results, ignore_index=True)
    return pd.DataFrame()


def compute_buy_price(df: pd.DataFrame, token_yes: str) -> float | None:
    """
    Extract BUY price for token_yes:
    BUY = maker_asset_id == "0" (USDC), taker_asset_id == token_yes
    price = maker_amount / taker_amount  (USDC per share, 6 decimals / 6 decimals)
    """
    buys = df[(df["maker_asset_id"] == "0") & (df["taker_asset_id"] == token_yes)].copy()
    if buys.empty:
        return None
    # amounts are in base units: USDC has 6 decimals, outcome tokens have 6 decimals
    buys["price"] = buys["maker_amount"] / buys["taker_amount"]
    # Filter sanity: price between 0.01 and 0.99
    buys = buys[(buys["price"] > 0.01) & (buys["price"] < 0.99)]
    if buys.empty:
        return None
    return float(buys["price"].median())


# ─── STEP 1: LOAD STOCK MARKETS ───────────────────────────────────────────────

print("=" * 70)
print("STEP 1: Scanning markets parquet for stock Up/Down markets")
print("=" * 70)

mfiles = sorted([f for f in os.listdir(MARKETS_DIR) if not f.startswith(".")])
print(f"  Market files: {len(mfiles)}")

all_markets = []
counts_per_ticker = defaultdict(int)

for f in mfiles:
    try:
        df = pd.read_parquet(os.path.join(MARKETS_DIR, f))
    except Exception as e:
        print(f"  [WARN] Could not read {f}: {e}")
        continue

    q_lower = df["question"].str.lower()
    mask_updown = q_lower.str.contains("up or down", na=False)
    mask_closed = df["closed"] == True

    for ticker, kws in STOCK_TICKERS.items():
        kw_mask = pd.Series(False, index=df.index)
        for kw in kws:
            kw_mask = kw_mask | q_lower.str.contains(kw, na=False)
        combined_mask = mask_updown & mask_closed & kw_mask
        sub = df[combined_mask].copy()
        if not sub.empty:
            sub["ticker"] = ticker
            all_markets.append(sub)
            counts_per_ticker[ticker] += len(sub)

if not all_markets:
    print("  ERROR: No stock markets found. Exiting.")
    sys.exit(1)

markets_df = pd.concat(all_markets).drop_duplicates("id").reset_index(drop=True)

print(f"\n  Total closed stock Up/Down markets: {len(markets_df)}")
print("  Per ticker:")
for tk, cnt in sorted(counts_per_ticker.items()):
    print(f"    {tk}: {cnt}")

# ─── STEP 2: PARSE MARKET FIELDS ──────────────────────────────────────────────

print("\n" + "=" * 70)
print("STEP 2: Parsing market fields")
print("=" * 70)

def get_resolution(outcome_prices_str: str) -> str | None:
    """Return 'UP' or 'DOWN' or None based on outcome_prices."""
    try:
        prices = parse_json_field(outcome_prices_str)
        p_up   = float(prices[0])
        p_down = float(prices[1])
        if p_up >= 0.995:
            return "UP"
        elif p_down >= 0.995:
            return "DOWN"
        elif p_up == 0.0 and p_down == 0.0:
            return None  # unresolved / void
        # Handle partial resolution
        return "UP" if p_up > p_down else "DOWN"
    except Exception:
        return None

markets_df["resolution"] = markets_df["outcome_prices"].apply(get_resolution)
markets_df["token_yes"]  = markets_df["clob_token_ids"].apply(
    lambda x: parse_json_field(x)[0] if x else None)
markets_df["token_no"]   = markets_df["clob_token_ids"].apply(
    lambda x: parse_json_field(x)[1] if x else None)

# Parse end_date to UTC datetime
markets_df["end_date"] = pd.to_datetime(markets_df["end_date"], utc=True)

resolved = markets_df[markets_df["resolution"].notna()]
print(f"  Resolved markets: {len(resolved)} / {len(markets_df)}")
print("  Resolution distribution:")
print(resolved.groupby(["ticker", "resolution"]).size().unstack(fill_value=0).to_string())

# ─── STEP 3: CHECK BLOCK COVERAGE ─────────────────────────────────────────────

print("\n" + "=" * 70)
print("STEP 3: Block range analysis for 11AM ET strategy")
print("=" * 70)

# 11AM ET = 16:00 UTC (EST, Oct-Mar) or 15:00 UTC (EDT, Mar-Nov)
# Most markets are Oct-Nov 2025 and Jan-Feb 2026
def get_11am_et_utc(date_utc: datetime) -> datetime:
    """Return 11AM ET as UTC datetime. Use EDT (UTC-4) for Mar-Nov, EST (UTC-5) for Nov-Mar."""
    month = date_utc.month
    # EDT: March-November  → 11AM ET = 15:00 UTC
    # EST: November-March  → 11AM ET = 16:00 UTC
    if 3 <= month <= 11:
        offset_hours = 4  # EDT
    else:
        offset_hours = 5  # EST
    return date_utc.replace(hour=11 + offset_hours, minute=0, second=0, microsecond=0)


print(f"  Avg Polygon block time: {AVG_BLOCK_SEC:.3f}s")
print(f"  1h window in blocks: {WINDOW_BLOCKS_1H:,}")

# Check block coverage for our market date range
end_dates = resolved["end_date"].sort_values()
first_date = end_dates.iloc[0]
last_date  = end_dates.iloc[-1]

block_first = ts_to_block(first_date)
block_last  = ts_to_block(last_date)

print(f"  Market date range: {first_date.date()} → {last_date.date()}")
print(f"  Block range needed: {block_first:,} → {block_last:,}")

_build_block_index()
dataset_block_min = _BLOCK_INDEX[0][0]
dataset_block_max = _BLOCK_INDEX[-1][0]
print(f"  Dataset block range: {dataset_block_min:,} → {dataset_block_max:,}")
print(f"  Dataset date range (est): {block_to_ts(dataset_block_min).date()} → {block_to_ts(dataset_block_max).date()}")

in_range = resolved[
    (resolved["end_date"].apply(lambda d: ts_to_block(d)) >= dataset_block_min) &
    (resolved["end_date"].apply(lambda d: ts_to_block(d)) <= dataset_block_max)
]
print(f"\n  Markets whose resolution date is within dataset block range: {len(in_range)}")

# ─── STEP 4 & 5: GET PRICES + YFINANCE SIGNALS ────────────────────────────────

print("\n" + "=" * 70)
print("STEP 4+5: Fetching 11AM CLOB prices and yfinance signals")
print("=" * 70)

try:
    import yfinance as yf
    HAS_YF = True
    print("  yfinance: available")
except ImportError:
    HAS_YF = False
    print("  yfinance: NOT available, skipping stock signal")

# Map ticker to yfinance symbol
YF_MAP = {
    "NVDA": "NVDA", "TSLA": "TSLA", "AAPL": "AAPL", "NFLX": "NFLX",
    "AMZN": "AMZN", "PLTR": "PLTR", "GOOGL": "GOOGL", "MSFT": "MSFT",
    "META": "META",
}

# Cap to MAX_MARKETS
sample = in_range.head(MAX_MARKETS).copy() if len(in_range) > MAX_MARKETS else in_range.copy()
print(f"\n  Processing {len(sample)} markets (capped at {MAX_MARKETS})")

results = []
stats = {
    "markets_processed": 0,
    "had_clob_11am": 0,
    "had_clob_any": 0,
    "had_stock_signal": 0,
    "signal_correct": 0,
    "signal_total_with_both": 0,
}

for idx, row in sample.iterrows():
    ticker    = row["ticker"]
    question  = row["question"]
    end_date  = row["end_date"]
    resolution = row["resolution"]
    token_yes = row["token_yes"]
    token_no  = row["token_no"]

    stats["markets_processed"] += 1
    if stats["markets_processed"] % 10 == 0:
        print(f"    [{stats['markets_processed']}/{len(sample)}] {ticker} | {question[:50]}")

    res = {
        "ticker":     ticker,
        "question":   question,
        "end_date":   end_date.date(),
        "resolution": resolution,
        "clob_price_11am": None,
        "clob_price_any":  None,
        "stock_return_11am": None,
        "signal":     None,
        "signal_correct": None,
        "ev":         None,
    }

    # Determine 11AM ET UTC time on the resolution date
    t_11am = get_11am_et_utc(end_date)

    # Block range: ±1.5h around 11AM ET
    block_center = ts_to_block(t_11am)
    block_lo = block_center - WINDOW_BLOCKS_3H // 2
    block_hi = block_center + WINDOW_BLOCKS_3H // 2

    # Token set for this market
    tokens = set()
    if token_yes:
        tokens.add(token_yes)
    if token_no:
        tokens.add(token_no)

    # Load trades in block range
    trades = load_trades_for_block_range(block_lo, block_hi, tokens)

    if not trades.empty:
        stats["had_clob_any"] += 1

        # Split: trades strictly near 11AM (±30min) vs full window
        block_11am_lo = block_center - WINDOW_BLOCKS_1H // 2
        block_11am_hi = block_center + WINDOW_BLOCKS_1H // 2
        trades_11am = trades[
            (trades["block_number"] >= block_11am_lo) &
            (trades["block_number"] <= block_11am_hi)
        ]

        # Price BOTH tokens at 11AM so we can use the signal token after computing signal
        p_up_11am   = compute_buy_price(trades_11am, token_yes) if not trades_11am.empty else None
        p_down_11am = compute_buy_price(trades_11am, token_no)  if not trades_11am.empty else None
        p_up_any    = compute_buy_price(trades, token_yes)
        p_down_any  = compute_buy_price(trades, token_no)

        res["p_up_11am"]   = round(p_up_11am,   4) if p_up_11am   is not None else None
        res["p_down_11am"] = round(p_down_11am, 4) if p_down_11am is not None else None
        res["p_up_any"]    = round(p_up_any,    4) if p_up_any    is not None else None
        res["p_down_any"]  = round(p_down_any,  4) if p_down_any  is not None else None

        had_11am = (p_up_11am is not None or p_down_11am is not None)
        if had_11am:
            stats["had_clob_11am"] += 1
        # clob_price_11am = the resolution winner token price (for EV tracking)
        # Will be set after signal is computed below

    # yfinance signal
    if HAS_YF and ticker in YF_MAP:
        yf_sym = YF_MAP[ticker]
        try:
            # Get 1h OHLCV for the resolution date
            dt_start = (end_date - timedelta(days=2)).strftime("%Y-%m-%d")
            dt_end   = (end_date + timedelta(days=1)).strftime("%Y-%m-%d")
            hist = yf.download(yf_sym, start=dt_start, end=dt_end, interval="1h",
                               progress=False, auto_adjust=True)
            if not hist.empty:
                # Flatten multi-level columns (yfinance returns Price/Ticker multiindex)
                hist.columns = [
                    "_".join(c).strip() if isinstance(c, tuple) else c
                    for c in hist.columns
                ]
                # Find the Close column (may be "Close_TICKER" or "Close")
                close_col = next(
                    (c for c in hist.columns if c.lower().startswith("close")), None
                )
                if close_col is None:
                    raise ValueError("No Close column found")

                hist.index = pd.to_datetime(hist.index, utc=True)
                prev_bars = hist[hist.index.date < end_date.date()]
                curr_bars = hist[hist.index.date == end_date.date()]

                if not prev_bars.empty and not curr_bars.empty:
                    prev_close = float(prev_bars[close_col].iloc[-1])
                    # NYSE 1h bars: opens at 13:30 UTC (EDT). 11AM ET = 14:30 UTC bar start.
                    # For EDT (Mar-Nov): 11AM ET open = 15:00 UTC, bar is 14:30-15:30 UTC
                    # We use the bar that STARTS at 14:30 UTC (covers 10:30-11:30 AM ET)
                    # which closes right around 11AM ET.
                    # More precisely: use bar at 14:30 UTC (EDT) for ~11AM signal
                    target_utc_hour = 14  # 14:30 UTC = 10:30 ET start, closes at 11:30 AM ET
                    am_bars = curr_bars[curr_bars.index.hour >= target_utc_hour]
                    if not am_bars.empty:
                        price_11am = float(am_bars[close_col].iloc[0])
                        ret = (price_11am - prev_close) / prev_close
                        res["stock_return_11am"] = round(ret * 100, 4)  # in %

                        if abs(ret) > 0.005:  # >0.5% threshold
                            signal = "UP" if ret > 0 else "DOWN"
                            res["signal"] = signal
                            stats["had_stock_signal"] += 1

                            if signal == resolution:
                                res["signal_correct"] = True
                                stats["signal_correct"] += 1
                            else:
                                res["signal_correct"] = False

                            stats["signal_total_with_both"] += 1

                            # Price of the token we'd buy (signal token, not resolution token)
                            if signal == "UP":
                                sig_price_11am = res.get("p_up_11am")
                                sig_price_any  = res.get("p_up_any")
                            else:
                                sig_price_11am = res.get("p_down_11am")
                                sig_price_any  = res.get("p_down_any")

                            res["clob_price_11am"] = sig_price_11am
                            res["clob_price_any"]  = sig_price_any

                            if sig_price_11am is not None:
                                stats["had_clob_11am_with_signal"] = stats.get("had_clob_11am_with_signal", 0) + 1

                            # EV = payout ($1 if correct) - cost (price paid)
                            price_to_use = sig_price_11am or sig_price_any
                            if price_to_use is not None:
                                ev = (1.0 if res["signal_correct"] else 0.0) - price_to_use
                                res["ev"] = round(ev, 4)
        except Exception as e:
            pass  # yf failure is non-fatal

    results.append(res)

# ─── STEP 6: RESULTS ──────────────────────────────────────────────────────────

print("\n" + "=" * 70)
print("STEP 6: RESULTS SUMMARY")
print("=" * 70)

results_df = pd.DataFrame(results)

print(f"\n--- Data Availability ---")
print(f"  Markets in dataset block range:  {len(in_range)}")
print(f"  Markets processed (cap={MAX_MARKETS}): {stats['markets_processed']}")
print(f"  Markets with ANY CLOB trade:     {stats['had_clob_any']} "
      f"({100*stats['had_clob_any']/max(1,stats['markets_processed']):.1f}%)")
print(f"  Markets with CLOB at 11AM ±30m: {stats['had_clob_11am']} "
      f"({100*stats['had_clob_11am']/max(1,stats['markets_processed']):.1f}%)")

if HAS_YF:
    print(f"\n--- Stock Signal ---")
    print(f"  Markets with yfinance signal (|ret|>0.5%): {stats['had_stock_signal']}")
    print(f"  Markets with BOTH signal + CLOB price:     {stats['signal_total_with_both']}")
    if stats["signal_total_with_both"] > 0:
        wr = stats["signal_correct"] / stats["signal_total_with_both"]
        print(f"  Signal Win Rate (signal vs resolution):    "
              f"{stats['signal_correct']}/{stats['signal_total_with_both']} = {wr:.1%}")

# CLOB price distribution — use p_up_11am for all-markets analysis (independent of signal)
has_clob_up = results_df[results_df["p_up_11am"].notna()] if "p_up_11am" in results_df else pd.DataFrame()
has_clob_any = results_df[(results_df["p_up_any"].notna()) | (results_df["p_down_any"].notna())] \
    if "p_up_any" in results_df else pd.DataFrame()
has_clob = results_df[results_df["clob_price_11am"].notna()]  # signal-based 11AM

print(f"\n--- CLOB Price Analysis (UP token at 11AM, all markets with liquidity) ---")
if not has_clob_up.empty:
    print(f"  UP token 11AM price (n={len(has_clob_up)}):")
    print(f"    Mean:   {has_clob_up['p_up_11am'].mean():.4f}")
    print(f"    Median: {has_clob_up['p_up_11am'].median():.4f}")
    print(f"    Min:    {has_clob_up['p_up_11am'].min():.4f}")
    print(f"    Max:    {has_clob_up['p_up_11am'].max():.4f}")
    print(f"    % priced >$0.80: {(has_clob_up['p_up_11am'] > 0.80).mean():.1%}")
    print(f"    % priced >$0.90: {(has_clob_up['p_up_11am'] > 0.90).mean():.1%}")
else:
    print("  No 11AM CLOB prices found.")

if not has_clob_any.empty:
    all_prices = pd.concat([
        has_clob_any["p_up_any"].dropna(),
        has_clob_any["p_down_any"].dropna()
    ])
    print(f"\n  All token prices any-time (n={len(all_prices)}):")
    print(f"    Mean:   {all_prices.mean():.4f}")
    print(f"    Median: {all_prices.median():.4f}")

# EV
has_ev = results_df[results_df["ev"].notna()]
print(f"\n--- EV Analysis ---")
if not has_ev.empty:
    avg_ev = has_ev["ev"].mean()
    total_pnl = has_ev["ev"].sum()
    print(f"  Markets with computed EV: {len(has_ev)}")
    print(f"  Average EV per trade:     {avg_ev:.4f}  ({avg_ev*100:.2f}%)")
    print(f"  Total simulated PnL:      {total_pnl:.4f}")
    print(f"  Positive EV trades:       {(has_ev['ev'] > 0).sum()}/{len(has_ev)}")
else:
    print("  No EV data (need both CLOB price + signal).")

# Per-ticker breakdown
print(f"\n--- Per-Ticker Breakdown ---")
for ticker in sorted(STOCK_TICKERS.keys()):
    sub = results_df[results_df["ticker"] == ticker]
    if sub.empty:
        continue
    n_clob = sub["clob_price_11am"].notna().sum()
    n_sig  = sub["signal"].notna().sum()
    n_corr = sub["signal_correct"].eq(True).sum() if "signal_correct" in sub else 0
    avg_p  = sub["clob_price_11am"].mean() if n_clob > 0 else float("nan")
    print(f"  {ticker:6s}: {len(sub):3d} markets | CLOB@11AM: {n_clob:3d} | "
          f"Signal: {n_sig:3d} | Correct: {n_corr:3d} | "
          f"Avg price: {avg_p:.4f}" if not math.isnan(avg_p) else
          f"  {ticker:6s}: {len(sub):3d} markets | CLOB@11AM: {n_clob:3d} | "
          f"Signal: {n_sig:3d} | Correct: {n_corr:3d} | Avg price: N/A")

# Sample detail rows
print(f"\n--- Sample Results (first 20 with CLOB data) ---")
detail = results_df[results_df["clob_price_any"].notna()].head(20)
if not detail.empty:
    cols = ["ticker","end_date","resolution","clob_price_11am","clob_price_any",
            "stock_return_11am","signal","signal_correct","ev"]
    print(detail[cols].to_string(index=False))

print(f"\n--- KEY FINDINGS ---")
print(f"  1. Stock Up/Down markets in dataset: {len(markets_df):,} (closed/resolved)")
print(f"  2. Markets in dataset time window: {len(in_range):,}")
print(f"  3. CLOB any liquidity near 11AM: {stats['had_clob_11am']}/{stats['markets_processed']} "
      f"({100*stats['had_clob_11am']/max(1,stats['markets_processed']):.0f}%)")
if not has_clob_up.empty:
    print(f"  4. Avg UP token 11AM price: {has_clob_up['p_up_11am'].mean():.4f}")
else:
    print(f"  4. Avg UP token 11AM price: N/A (no data)")
if stats.get("signal_total_with_both", 0) > 0:
    wr = stats["signal_correct"] / stats["signal_total_with_both"]
    print(f"  5. Signal WR (intraday → resolution): {wr:.1%}")
if not has_ev.empty:
    print(f"  6. Avg EV per trade: {has_ev['ev'].mean():.4f} ({has_ev['ev'].mean()*100:.2f}%)")

print("\n[DONE]")
