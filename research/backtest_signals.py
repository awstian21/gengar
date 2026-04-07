"""
Part 2: Backtest of directional signals for Polymarket BTC Up/Down markets
Tests all indicators from the research plan
"""
import json
import numpy as np
import pandas as pd
from scipy import stats
import sys
import io

if sys.stdout.encoding != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# ============================================================
# LOAD DATA
# ============================================================
def load_candles(filepath):
    with open(filepath) as f:
        raw = json.load(f)
    df = pd.DataFrame(raw)
    df["timestamp"] = pd.to_datetime(df["timestamp"].astype(int), unit="s")
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df = df.sort_values("timestamp").reset_index(drop=True)
    return df

df5 = load_candles("D:/claude/polybot/research/btc_ohlcv_5m.json")
df15 = load_candles("D:/claude/polybot/research/btc_ohlcv_15m.json")

print(f"5min candles loaded: {len(df5)}")
print(f"15min candles loaded: {len(df15)}")
print(f"5min range: {df5['timestamp'].min()} to {df5['timestamp'].max()}")
print(f"15min range: {df15['timestamp'].min()} to {df15['timestamp'].max()}")
print()

# ============================================================
# POLYMARKET FEE MODEL
# Polymarket charges ~2% per side = ~4% round trip cost
# This means to be profitable, EV must exceed 4%
# In practice: buying YES at $0.52, winning pays $1.00 = $0.48 gain
# Fee is ~2% of notional, so net gain = $0.48 - 2*0.02*$0.52 ~ $0.46
# Simplified: win_rate * avg_win - (1-win_rate) * avg_loss - fee_cost > 0
# If buying at price p: win pays (1-p), loss pays 0
# Fee = 2% x2 = 4% of position = 0.04 * stake
POLYMARKET_FEE = 0.02  # 2% per leg (entry + exit/resolution)

# ============================================================
# INDICATOR CALCULATIONS
# ============================================================

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=period-1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period-1, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi

def calc_ema(series, period):
    return series.ewm(span=period, adjust=False).mean()

def calc_bollinger(series, period=20, std_dev=2):
    ma = series.rolling(period).mean()
    std = series.rolling(period).std()
    upper = ma + std_dev * std
    lower = ma - std_dev * std
    return upper, ma, lower

def calc_atr(df, period=14):
    high = df["high"]
    low = df["low"]
    close = df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs()
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def calc_vwap(df):
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    cumvol = df["volume"].cumsum()
    cumtpv = (typical_price * df["volume"]).cumsum()
    return cumtpv / cumvol

def calc_obv(df):
    obv = pd.Series(0.0, index=df.index)
    for i in range(1, len(df)):
        if df["close"].iloc[i] > df["close"].iloc[i-1]:
            obv.iloc[i] = obv.iloc[i-1] + df["volume"].iloc[i]
        elif df["close"].iloc[i] < df["close"].iloc[i-1]:
            obv.iloc[i] = obv.iloc[i-1] - df["volume"].iloc[i]
        else:
            obv.iloc[i] = obv.iloc[i-1]
    return obv

def calc_roc(series, period=3):
    return series.pct_change(period) * 100

# ============================================================
# BACKTEST ENGINE
# ============================================================

def backtest_signal(df, signal_col, timeframe_label="5m", buy_price=0.52):
    """
    signal_col: column with values: 1 (UP signal), -1 (DOWN signal), 0 (no signal)
    The 'target' is whether next candle close > current close

    For Polymarket: we're predicting direction of next 5min period
    Buy YES if signal=UP, Buy NO if signal=DOWN
    """
    df = df.copy()
    df["next_close"] = df["close"].shift(-1)
    df["actual_direction"] = (df["next_close"] > df["close"]).astype(int)  # 1=up, 0=down

    # Filter to only rows with a signal
    signal_mask = df[signal_col].abs() > 0
    sub = df[signal_mask].dropna(subset=["next_close"]).copy()

    if len(sub) < 10:
        return None

    # For each trade:
    # signal=1 means we bet UP (buy YES at buy_price)
    # signal=-1 means we bet DOWN (buy NO at buy_price = same mechanics)
    # Win if prediction matches actual direction
    sub["signal_direction"] = sub[signal_col].apply(lambda x: 1 if x > 0 else 0)
    sub["won"] = (sub["signal_direction"] == sub["actual_direction"]).astype(int)

    n = len(sub)
    wr = sub["won"].mean()

    # EV calculation for Polymarket
    # Entry at buy_price, win pays (1 - buy_price), lose pays -buy_price
    # Fee: 2% of entry price per leg
    win_payout = 1 - buy_price
    loss_payout = -buy_price
    fee_cost = POLYMARKET_FEE * buy_price * 2  # round trip

    ev_per_trade = wr * win_payout + (1-wr) * loss_payout - fee_cost

    # Returns for Sharpe
    returns = sub["won"].apply(lambda w: win_payout - fee_cost if w else loss_payout - fee_cost)
    sharpe = returns.mean() / (returns.std() + 1e-10) * np.sqrt(252)  # annualized

    # Statistical significance
    t_stat, p_value = stats.ttest_1samp(returns, 0)

    # Z-test for win rate vs 50%
    z_stat = (wr - 0.5) / np.sqrt(0.5 * 0.5 / n)

    return {
        "timeframe": timeframe_label,
        "n_trades": n,
        "win_rate": wr,
        "ev_per_trade": ev_per_trade,
        "sharpe": sharpe,
        "t_stat": t_stat,
        "p_value": p_value,
        "z_stat": z_stat,
        "avg_return": returns.mean(),
        "std_return": returns.std(),
    }

# ============================================================
# DEFINE ALL SIGNALS
# ============================================================

results_list = []

def run_backtest(df, label_prefix):
    close = df["close"]
    volume = df["volume"]

    # --- RSI(14) ---
    rsi = calc_rsi(close, 14)
    df["sig_rsi"] = 0
    df.loc[rsi < 35, "sig_rsi"] = 1   # UP signal (oversold)
    df.loc[rsi > 65, "sig_rsi"] = -1  # DOWN signal (overbought)
    r = backtest_signal(df, "sig_rsi", label_prefix)
    if r:
        r["signal"] = "RSI(14) <35/>65"
        results_list.append(r)

    # RSI with tighter threshold
    df["sig_rsi_tight"] = 0
    df.loc[rsi < 30, "sig_rsi_tight"] = 1
    df.loc[rsi > 70, "sig_rsi_tight"] = -1
    r = backtest_signal(df, "sig_rsi_tight", label_prefix)
    if r:
        r["signal"] = "RSI(14) <30/>70"
        results_list.append(r)

    # --- EMA Crossover (5/20) ---
    ema5 = calc_ema(close, 5)
    ema20 = calc_ema(close, 20)
    prev_ema5 = ema5.shift(1)
    prev_ema20 = ema20.shift(1)
    df["sig_ema_cross"] = 0
    # Bullish crossover: EMA5 crosses above EMA20
    df.loc[(ema5 > ema20) & (prev_ema5 <= prev_ema20), "sig_ema_cross"] = 1
    # Bearish crossover
    df.loc[(ema5 < ema20) & (prev_ema5 >= prev_ema20), "sig_ema_cross"] = -1
    r = backtest_signal(df, "sig_ema_cross", label_prefix)
    if r:
        r["signal"] = "EMA Crossover 5/20"
        results_list.append(r)

    # EMA trend following (not just crossover)
    df["sig_ema_trend"] = 0
    df.loc[ema5 > ema20, "sig_ema_trend"] = 1
    df.loc[ema5 < ema20, "sig_ema_trend"] = -1
    r = backtest_signal(df, "sig_ema_trend", label_prefix)
    if r:
        r["signal"] = "EMA Trend (5>20)"
        results_list.append(r)

    # --- ROC (Rate of Change) ---
    roc3 = calc_roc(close, 3)
    df["sig_roc"] = 0
    df.loc[roc3 > 0.15, "sig_roc"] = 1    # UP if recent momentum positive
    df.loc[roc3 < -0.15, "sig_roc"] = -1  # DOWN if recent momentum negative
    r = backtest_signal(df, "sig_roc", label_prefix)
    if r:
        r["signal"] = "ROC(3) >0.15%"
        results_list.append(r)

    # ROC continuation (stronger threshold)
    df["sig_roc_strong"] = 0
    df.loc[roc3 > 0.30, "sig_roc_strong"] = 1
    df.loc[roc3 < -0.30, "sig_roc_strong"] = -1
    r = backtest_signal(df, "sig_roc_strong", label_prefix)
    if r:
        r["signal"] = "ROC(3) >0.30%"
        results_list.append(r)

    # --- Bollinger Bands ---
    bb_upper, bb_mid, bb_lower = calc_bollinger(close, 20, 2)
    df["sig_bb"] = 0
    df.loc[close <= bb_lower, "sig_bb"] = 1   # UP (oversold at lower band)
    df.loc[close >= bb_upper, "sig_bb"] = -1  # DOWN (overbought at upper band)
    r = backtest_signal(df, "sig_bb", label_prefix)
    if r:
        r["signal"] = "Bollinger Bands (20, 2σ)"
        results_list.append(r)

    # BB squeeze: price near middle (range bound)
    bb_width = (bb_upper - bb_lower) / bb_mid
    bb_pct = (close - bb_lower) / (bb_upper - bb_lower)
    df["sig_bb_squeeze"] = 0
    df.loc[(bb_width < bb_width.rolling(20).mean()) & (bb_pct > 0.8), "sig_bb_squeeze"] = -1
    df.loc[(bb_width < bb_width.rolling(20).mean()) & (bb_pct < 0.2), "sig_bb_squeeze"] = 1
    r = backtest_signal(df, "sig_bb_squeeze", label_prefix)
    if r:
        r["signal"] = "BB Squeeze Reversal"
        results_list.append(r)

    # --- ATR Breakout ---
    atr = calc_atr(df, 14)
    candle_range = close - df["open"]
    df["sig_atr"] = 0
    df.loc[(candle_range > atr * 1.5) & (close > df["open"]), "sig_atr"] = 1    # Strong green candle = UP
    df.loc[(candle_range < -atr * 1.5) & (close < df["open"]), "sig_atr"] = -1  # Strong red = DOWN
    r = backtest_signal(df, "sig_atr", label_prefix)
    if r:
        r["signal"] = "ATR Breakout (1.5x)"
        results_list.append(r)

    # --- VWAP ---
    vwap = calc_vwap(df)
    prev_vwap = vwap.shift(1)
    prev_close = close.shift(1)
    df["sig_vwap"] = 0
    # Crossover: price crosses VWAP
    df.loc[(close > vwap) & (prev_close <= prev_vwap), "sig_vwap"] = 1
    df.loc[(close < vwap) & (prev_close >= prev_vwap), "sig_vwap"] = -1
    r = backtest_signal(df, "sig_vwap", label_prefix)
    if r:
        r["signal"] = "VWAP Crossover"
        results_list.append(r)

    # VWAP position (above/below)
    df["sig_vwap_pos"] = 0
    df.loc[close > vwap, "sig_vwap_pos"] = 1
    df.loc[close < vwap, "sig_vwap_pos"] = -1
    r = backtest_signal(df, "sig_vwap_pos", label_prefix)
    if r:
        r["signal"] = "VWAP Position"
        results_list.append(r)

    # --- Volume Spike ---
    vol_avg20 = volume.rolling(20).mean()
    df["sig_vol_spike"] = 0
    df.loc[(volume > 2 * vol_avg20) & (close > df["open"]), "sig_vol_spike"] = 1    # Volume spike up
    df.loc[(volume > 2 * vol_avg20) & (close < df["open"]), "sig_vol_spike"] = -1  # Volume spike down
    r = backtest_signal(df, "sig_vol_spike", label_prefix)
    if r:
        r["signal"] = "Volume Spike (2x) + Direction"
        results_list.append(r)

    # --- OBV Slope ---
    obv = calc_obv(df)
    obv_slope = obv - obv.shift(5)
    df["sig_obv"] = 0
    df.loc[obv_slope > 0, "sig_obv"] = 1
    df.loc[obv_slope < 0, "sig_obv"] = -1
    r = backtest_signal(df, "sig_obv", label_prefix)
    if r:
        r["signal"] = "OBV Slope (5 candles)"
        results_list.append(r)

    # --- Autocorrelation / Serial Correlation ---
    returns = close.pct_change()

    # After big green candle: continuation or reversal?
    df["sig_after_green"] = 0
    big_green = returns > 0.003   # >0.3% green candle
    df.loc[big_green.shift(1) == True, "sig_after_green"] = 1   # Continuation
    r = backtest_signal(df, "sig_after_green", label_prefix)
    if r:
        r["signal"] = "After Big Green (>0.3%) Continuation"
        results_list.append(r)

    # Reversal after big green
    df["sig_rev_green"] = 0
    df.loc[big_green.shift(1) == True, "sig_rev_green"] = -1   # Reversal (fade the move)
    r = backtest_signal(df, "sig_rev_green", label_prefix)
    if r:
        r["signal"] = "After Big Green (>0.3%) Reversal"
        results_list.append(r)

    # After big red candle
    big_red = returns < -0.003
    df["sig_after_red"] = 0
    df.loc[big_red.shift(1) == True, "sig_after_red"] = -1   # Continuation
    r = backtest_signal(df, "sig_after_red", label_prefix)
    if r:
        r["signal"] = "After Big Red (<-0.3%) Continuation"
        results_list.append(r)

    # Reversal after big red
    df["sig_rev_red"] = 0
    df.loc[big_red.shift(1) == True, "sig_rev_red"] = 1   # Reversal (bounce)
    r = backtest_signal(df, "sig_rev_red", label_prefix)
    if r:
        r["signal"] = "After Big Red (<-0.3%) Reversal"
        results_list.append(r)

    # Simple autocorrelation: momentum carry
    df["sig_autocorr_mom"] = 0
    df.loc[returns > 0, "sig_autocorr_mom"] = 1
    df.loc[returns < 0, "sig_autocorr_mom"] = -1
    r = backtest_signal(df, "sig_autocorr_mom", label_prefix)
    if r:
        r["signal"] = "Return Autocorr (momentum)"
        results_list.append(r)

    # Reversal (contrarian autocorr)
    df["sig_autocorr_rev"] = 0
    df.loc[returns > 0, "sig_autocorr_rev"] = -1
    df.loc[returns < 0, "sig_autocorr_rev"] = 1
    r = backtest_signal(df, "sig_autocorr_rev", label_prefix)
    if r:
        r["signal"] = "Return Autocorr (reversal)"
        results_list.append(r)

    # --- COMBINED SIGNALS (Ensemble) ---
    # RSI + BB: both oversold/overbought
    rsi14 = calc_rsi(close, 14)
    bb_u, bb_m, bb_l = calc_bollinger(close, 20, 2)
    df["sig_ensemble_rsi_bb"] = 0
    df.loc[(rsi14 < 40) & (close <= bb_l * 1.002), "sig_ensemble_rsi_bb"] = 1
    df.loc[(rsi14 > 60) & (close >= bb_u * 0.998), "sig_ensemble_rsi_bb"] = -1
    r = backtest_signal(df, "sig_ensemble_rsi_bb", label_prefix)
    if r:
        r["signal"] = "Ensemble: RSI + BB"
        results_list.append(r)

    # RSI + Volume: oversold + volume spike
    df["sig_ensemble_rsi_vol"] = 0
    df.loc[(rsi14 < 40) & (volume > 1.5 * vol_avg20) & (close > df["open"]), "sig_ensemble_rsi_vol"] = 1
    df.loc[(rsi14 > 60) & (volume > 1.5 * vol_avg20) & (close < df["open"]), "sig_ensemble_rsi_vol"] = -1
    r = backtest_signal(df, "sig_ensemble_rsi_vol", label_prefix)
    if r:
        r["signal"] = "Ensemble: RSI + VolSpike"
        results_list.append(r)

    # EMA + RSI: trend following with momentum filter
    ema5_v = calc_ema(close, 5)
    ema20_v = calc_ema(close, 20)
    df["sig_ensemble_ema_rsi"] = 0
    df.loc[(ema5_v > ema20_v) & (rsi14 > 50) & (rsi14 < 70), "sig_ensemble_ema_rsi"] = 1
    df.loc[(ema5_v < ema20_v) & (rsi14 < 50) & (rsi14 > 30), "sig_ensemble_ema_rsi"] = -1
    r = backtest_signal(df, "sig_ensemble_ema_rsi", label_prefix)
    if r:
        r["signal"] = "Ensemble: EMA Trend + RSI Filter"
        results_list.append(r)

print("Running backtests on 5-minute data...")
run_backtest(df5.copy(), "5m")
n_5m = len(results_list)
print(f"  Generated {n_5m} signal results")

print("Running backtests on 15-minute data...")
run_backtest(df15.copy(), "15m")
print(f"  Generated {len(results_list) - n_5m} more signal results")

# ============================================================
# RESULTS TABLE
# ============================================================
results_df = pd.DataFrame(results_list)
results_df = results_df.sort_values("ev_per_trade", ascending=False)

print("\n" + "="*120)
print("BACKTEST RESULTS — ALL SIGNALS")
print("="*120)
print(f"{'Signal':<45} {'TF':<5} {'N':>6} {'WR%':>7} {'EV/trade':>10} {'Sharpe':>8} {'p-val':>8} {'Z-stat':>8}")
print("-"*120)
for _, row in results_df.iterrows():
    star = "*" if row["p_value"] < 0.05 else ""
    print(f"{row['signal']:<45} {row['timeframe']:<5} {int(row['n_trades']):>6} {row['win_rate']*100:>6.1f}% {row['ev_per_trade']:>10.4f} {row['sharpe']:>8.3f} {row['p_value']:>8.4f}{star} {row['z_stat']:>7.2f}")

print()
print("* = statistically significant (p < 0.05)")

# Top 5 by EV
print("\n--- TOP 10 SIGNALS BY EV ---")
top10 = results_df.head(10)
for i, (_, row) in enumerate(top10.iterrows()):
    print(f"{i+1}. [{row['timeframe']}] {row['signal']}: WR={row['win_rate']*100:.1f}%, EV={row['ev_per_trade']:.4f}, N={row['n_trades']}, p={row['p_value']:.4f}")

# Statistically significant signals
sig_results = results_df[results_df["p_value"] < 0.05]
print(f"\n--- STATISTICALLY SIGNIFICANT (p<0.05): {len(sig_results)} signals ---")
for _, row in sig_results.iterrows():
    print(f"  [{row['timeframe']}] {row['signal']}: WR={row['win_rate']*100:.1f}%, EV={row['ev_per_trade']:.4f}")

# Profitable signals (EV > 0 after fees)
profitable = results_df[results_df["ev_per_trade"] > 0]
print(f"\n--- PROFITABLE AFTER FEES (EV>0): {len(profitable)} signals ---")
for _, row in profitable.iterrows():
    print(f"  [{row['timeframe']}] {row['signal']}: WR={row['win_rate']*100:.1f}%, EV={row['ev_per_trade']:.4f}, N={row['n_trades']}")

# Save results
results_df.to_csv("D:/claude/polybot/research/backtest_results.csv", index=False)
print("\nBacktest results saved to D:/claude/polybot/research/backtest_results.csv")
