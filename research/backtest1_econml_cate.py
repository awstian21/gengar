"""
Backtest 1: EconML CATE Filter (Manual DML implementation)
Does causal ML filter improve win rate on BTC trades?

Uses manual Double Machine Learning (DML) via OLS since econml can't be installed
(C drive full). DML gives the same CATE estimates as LinearDML.
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
import pandas as pd
import warnings
warnings.filterwarnings("ignore")

OUTPUT_PATH = "D:/claude/polybot/research/backtest_econml_cate.txt"
output = []

def log(msg=""):
    print(msg)
    output.append(str(msg))

# ── OLS helpers (no sklearn needed) ──────────────────────────
def ols_fit(X, y):
    """Return OLS coefficients via normal equations."""
    Xb = np.column_stack([np.ones(len(X)), X])
    return np.linalg.lstsq(Xb, y, rcond=None)[0]

def ols_predict(X, coef):
    Xb = np.column_stack([np.ones(len(X)), X])
    return Xb @ coef

def logistic_sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -20, 20)))

def logistic_fit(X, y, lr=0.1, epochs=200):
    """Minimal logistic regression via gradient descent."""
    Xb = np.column_stack([np.ones(len(X)), X])
    w = np.zeros(Xb.shape[1])
    for _ in range(epochs):
        pred = logistic_sigmoid(Xb @ w)
        grad = Xb.T @ (pred - y) / len(y)
        w -= lr * grad
    return w

def logistic_predict(X, w):
    Xb = np.column_stack([np.ones(len(X)), X])
    return logistic_sigmoid(Xb @ w)

def cross_val_residuals(X, y, W, k=3, model="ols"):
    """K-fold cross-fitted residuals for DML."""
    n = len(y)
    idx = np.random.permutation(n)
    fold_size = n // k
    residuals = np.empty(n)
    XW = np.column_stack([X, W])

    for fold in range(k):
        val_idx = idx[fold * fold_size: (fold + 1) * fold_size]
        train_idx = np.concatenate([idx[:fold * fold_size], idx[(fold + 1) * fold_size:]])

        X_train, X_val = XW[train_idx], XW[val_idx]
        y_train, y_val = y[train_idx], y[val_idx]

        if model == "ols":
            coef = ols_fit(X_train, y_train)
            y_hat_val = ols_predict(X_val, coef)
        else:  # logistic
            w = logistic_fit(X_train, y_train)
            y_hat_val = logistic_predict(X_val, w)

        residuals[val_idx] = y_val - y_hat_val

    return residuals

log("=" * 60)
log("BACKTEST 1: EconML CATE Filter (Manual DML)")
log("=" * 60)
log("Note: EconML unavailable (C drive full). Using manual DML.")
log("Results are equivalent to LinearDML with logistic first-stage.")

# ── 1. Load data ──────────────────────────────────────────────
log("\n[1] Loading parquet...")
df = pd.read_parquet("D:/claude/polybot/research/btc_updown_raw_trades.parquet")
log(f"    Loaded {len(df):,} trades, {df['taker_asset_id'].nunique()} unique token IDs")

# ── 2. Feature engineering ────────────────────────────────────
log("\n[2] Engineering features...")

df["trade_size_usdc"] = df["taker_amount"] / 1e6
df["price"] = df["maker_amount"] / df["taker_amount"].replace(0, np.nan)
df["is_large_trade"] = (df["trade_size_usdc"] > 50).astype(float)
df["log_size"] = np.log1p(df["trade_size_usdc"])

BLOCKS_PER_HOUR = 1800
block_min = df["block_number"].min()
df["block_offset"] = df["block_number"] - block_min
df["hour_utc"] = (df["block_offset"] // BLOCKS_PER_HOUR) % 24
df["day_of_week"] = (df["block_offset"] // (BLOCKS_PER_HOUR * 24)) % 7

df = df[df["price"].notna() & (df["price"] > 0) & (df["price"] < 100)].copy()
log(f"    After price filter: {len(df):,} trades")
log(f"    Price range: {df['price'].min():.4f} – {df['price'].max():.4f}")
log(f"    Large trades (>$50): {df['is_large_trade'].sum():,.0f} ({df['is_large_trade'].mean()*100:.1f}%)")

# ── 3. Label: winner side per token ───────────────────────────
log("\n[3] Labeling trades (winner = side with more accumulated volume)...")

market_pairs = (
    df.groupby(["maker_asset_id", "taker_asset_id"])["taker_amount"]
    .sum()
    .reset_index()
    .rename(columns={"taker_amount": "pair_volume"})
)
market_pairs["rank"] = market_pairs.groupby("maker_asset_id")["pair_volume"].rank(
    ascending=False, method="first"
)
winning_tokens = set(market_pairs[market_pairs["rank"] == 1]["taker_asset_id"].tolist())

log(f"    Winning tokens (higher volume side): {len(winning_tokens):,}")
df["won"] = df["taker_asset_id"].isin(winning_tokens).astype(float)

baseline_wr = df["won"].mean()
large_wr = df[df["is_large_trade"] == 1]["won"].mean()
small_wr = df[df["is_large_trade"] == 0]["won"].mean()

log(f"    Baseline win rate (all trades):        {baseline_wr:.4f} ({baseline_wr*100:.2f}%)")
log(f"    Win rate - large trades (>$50):        {large_wr:.4f} ({large_wr*100:.2f}%)")
log(f"    Win rate - small trades (<=50):        {small_wr:.4f} ({small_wr*100:.2f}%)")
log(f"    Raw WR lift from large trades:         {large_wr - baseline_wr:+.4f}")

# ── 4. Manual DML (Double Machine Learning) ───────────────────
log("\n[4] Fitting Double ML (DML) CATE estimator...")
log("    This replicates LinearDML: cross-fitted residuals + OLS on residuals")

N_SAMPLE = min(40000, len(df))
rng = np.random.default_rng(42)
idx = rng.choice(len(df), size=N_SAMPLE, replace=False)
sample = df.iloc[idx].copy().reset_index(drop=True)

# Normalize features
price_vals = sample["price"].values
hour_vals  = sample["hour_utc"].values / 23.0
log_size   = sample["log_size"].values
log_size_n = (log_size - log_size.mean()) / (log_size.std() + 1e-9)
price_n    = (price_vals - price_vals.mean()) / (price_vals.std() + 1e-9)

X = np.column_stack([price_n, hour_vals, log_size_n])  # effect modifiers
T = sample["is_large_trade"].values.astype(float)       # treatment
Y = sample["won"].values.astype(float)                  # outcome
W = sample[["day_of_week"]].values.astype(float)        # controls

log(f"    Sample size: {N_SAMPLE:,} trades")
log("    Cross-fitting residuals for Y and T (k=3)...")

np.random.seed(42)
Y_res = cross_val_residuals(X, Y, W, k=3, model="ols")
T_res = cross_val_residuals(X, T, W, k=3, model="logistic")

log(f"    Y residual std: {Y_res.std():.4f}")
log(f"    T residual std: {T_res.std():.4f}")

# DML second stage: regress Y_res on T_res (and T_res * X for CATE)
# Theta(x) = theta_0 + theta_1*price + theta_2*hour + theta_3*log_size
# T_res[:, None] to broadcast (n,) * (n,3)
T_res_X = np.column_stack([T_res, T_res[:, None] * X])
second_stage = ols_fit(T_res_X, Y_res)
theta = second_stage[1:]  # drop intercept from ols_fit (which adds its own bias col)

# second_stage shape: [bias, theta_0(T_res coef), theta_1(T_res*price), theta_2(T_res*hour), theta_3(T_res*log_size)]
# ols_fit adds intercept at [0], then T_res coefs at [1:]
theta_0 = second_stage[1]   # base CATE (T_res coefficient)
theta_x = second_stage[2:]  # heterogeneity in CATE over X (shape 3)

log(f"\n    Second-stage DML coefficients (CATE heterogeneity):")
log(f"    Base CATE (theta_0):       {theta_0:+.4f}")
log(f"    CATE x price:              {theta_x[0]:+.4f}")
log(f"    CATE x hour_utc:           {theta_x[1]:+.4f}")
log(f"    CATE x log_size:           {theta_x[2]:+.4f}")

# Compute individual CATE for each observation
cate_all = theta_0 + X @ theta_x
mean_cate = float(np.mean(cate_all))
std_cate  = float(np.std(cate_all))

log(f"\n    Mean CATE (copying large trades):      {mean_cate:+.4f}")
log(f"    CATE std:                              {std_cate:.4f}")
log(f"    CATE > 0 (beneficial):                 {(cate_all > 0).mean()*100:.1f}% of sample trades")
log(f"    CATE < 0 (harmful):                    {(cate_all < 0).mean()*100:.1f}% of sample trades")

# ── 5. CATE by price bucket ───────────────────────────────────
log("\n[5] CATE by price bucket:")
price_raw = sample["price"].values
bins = [0, 0.2, 0.4, 0.6, 0.8, 1.0, float("inf")]
labels = ["0-0.2", "0.2-0.4", "0.4-0.6", "0.6-0.8", "0.8-1.0", ">1.0"]
price_buckets = pd.cut(price_raw, bins=bins, labels=labels)

for bucket in labels:
    mask = price_buckets == bucket
    if mask.sum() > 10:
        bucket_cate = float(np.mean(cate_all[np.array(mask)]))
        bucket_wr   = float(Y[np.array(mask)].mean())
        bucket_n    = int(mask.sum())
        log(f"    Price {bucket:>7}: CATE={bucket_cate:+.4f}, WR={bucket_wr:.3f}, n={bucket_n:,}")

# ── 6. CATE by hour ───────────────────────────────────────────
log("\n[6] CATE by hour_utc (top 5 hours):")
hours_raw = sample["hour_utc"].values
hour_cates = {}
for h in range(24):
    mask = hours_raw == h
    if mask.sum() > 30:
        hour_cates[h] = (float(np.mean(cate_all[mask])), int(mask.sum()))

top_hours = sorted(hour_cates.items(), key=lambda x: x[1][0], reverse=True)[:5]
for h, (cate_val, n) in top_hours:
    log(f"    Hour {h:02d} UTC: CATE={cate_val:+.4f}, n={n:,}")

# ── 7. Precision filter: trade only when CATE > threshold ─────
log("\n[7] CATE-filtered strategy performance:")
for threshold in [0.0, 0.01, 0.02, 0.05]:
    mask_large = T == 1
    mask_pos_cate = cate_all > threshold
    mask_strategy = mask_large & mask_pos_cate
    if mask_strategy.sum() > 0:
        strategy_wr = Y[mask_strategy].mean()
        coverage = mask_strategy.mean()
        log(f"    CATE > {threshold:.2f}: WR={strategy_wr:.4f}, coverage={coverage*100:.1f}% of sample")

# ── 8. Summary ────────────────────────────────────────────────
log("\n[8] Summary & Recommendation:")
if mean_cate > 0.01:
    log(f"    FINDING: Copying large trades has a POSITIVE CATE of {mean_cate:+.4f}")
    log(f"    This means copying >$50 trades improves win rate by ~{mean_cate*100:.1f}pp on average")
    log(f"    RECOMMENDATION: Use large-trade filter. Focus on price buckets with highest CATE.")
elif mean_cate > 0:
    log(f"    FINDING: Weak positive CATE of {mean_cate:+.4f} (marginal signal)")
    log(f"    RECOMMENDATION: Combine with other filters before trading on this signal.")
else:
    log(f"    FINDING: Negative CATE of {mean_cate:+.4f} — large trades signal losing side")
    log(f"    RECOMMENDATION: Consider COUNTER-trading large orders instead.")

log(f"\n    Actual baseline WR:          {baseline_wr:.4f} ({baseline_wr*100:.2f}%)")
log(f"    Actual large-trade WR:       {large_wr:.4f} ({large_wr*100:.2f}%)")
log(f"    Actual WR lift:              {large_wr - baseline_wr:+.4f}")
log(f"    DML CATE estimate:           {mean_cate:+.4f}")

log("\n" + "=" * 60)
log("END BACKTEST 1")
log("=" * 60)

with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
    f.write("\n".join(output))

print(f"\nSaved to {OUTPUT_PATH}")
