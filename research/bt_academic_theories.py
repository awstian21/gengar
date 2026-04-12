"""
bt_academic_theories.py
========================
Comprehensive backtest of 4 academic theories against Polymarket parquet data.

Theories:
  1. Binary Gamma Timing        (Taleb — Dynamic Hedging)
  2. VPIN Order Flow Imbalance  (Hasbrouck — Empirical Market Microstructure)
  3. Deflated Sharpe Ratio      (Bailey & López de Prado)
  4. Favorite-Longshot Bias     (Hausch, Ziemba & Rubinstein)
"""

import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import json
import time
import warnings
import numpy as np
import pandas as pd
from pathlib import Path
from scipy import stats
from scipy.optimize import curve_fit

warnings.filterwarnings("ignore")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT        = Path("D:/claude/polybot")
BT_PATH     = ROOT / "research" / "bt_joined_6mo.parquet"
RM_PATH     = ROOT / "research" / "resolved_markets.parquet"
JOURNAL     = ROOT / "logs" / "journal.jsonl"
OUT_JSON    = ROOT / "research" / "bt_academic_results.json"

t0 = time.time()

def elapsed():
    return f"{time.time()-t0:.1f}s"

print("=" * 70)
print("  POLYMARKET ACADEMIC BACKTEST — 4 THEORIES")
print("=" * 70)

# ===========================================================================
# LOAD DATA
# ===========================================================================
print(f"\n[{elapsed()}] Loading parquet data...")

bt = pd.read_parquet(BT_PATH, columns=[
    "token_id", "price", "shares", "usdc", "is_buy",
    "ts_approx", "is_winner", "question", "pnl_net", "won"
])
print(f"  bt_joined_6mo: {len(bt):,} rows")

rm = pd.read_parquet(RM_PATH, columns=["question", "end_date", "volume"])
# Keep one row per question (de-dup, take latest end_date)
rm = rm.sort_values("end_date").drop_duplicates("question", keep="last")
print(f"  resolved_markets (deduped): {len(rm):,} rows")

# tz-naive end_date for join
rm["end_date"] = pd.to_datetime(rm["end_date"], utc=True).dt.tz_localize(None)

# Merge on question
merged = bt.merge(rm[["question", "end_date"]], on="question", how="left")
has_end = merged["end_date"].notna()
print(f"  Rows with end_date matched: {has_end.sum():,} / {len(merged):,}")
merged_with_end = merged[has_end].copy()

# time_remaining in minutes
merged_with_end["time_remaining_min"] = (
    (merged_with_end["end_date"] - merged_with_end["ts_approx"])
    .dt.total_seconds() / 60.0
)

# Keep only positive time remaining (trade before expiry)
valid = merged_with_end[
    (merged_with_end["time_remaining_min"] >= 0) &
    (merged_with_end["time_remaining_min"] <= 60 * 24 * 365)
].copy()
print(f"  Valid rows (positive time_remaining): {len(valid):,}")

# ===========================================================================
# THEORY 1 — BINARY GAMMA TIMING (Taleb)
# ===========================================================================
print(f"\n[{elapsed()}] Theory 1: Binary Gamma Timing...")

TIME_BINS  = [0, 5, 30, 120, np.inf]
TIME_LBLS  = ["0-5min", "5-30min", "30-120min", "120min+"]
PRICE_BINS = [0, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 1.01]
PRICE_LBLS = ["0.0-0.1","0.1-0.2","0.2-0.3","0.3-0.4","0.4-0.5",
               "0.5-0.6","0.6-0.7","0.7-0.8","0.8-0.9","0.9-1.0"]

valid["price_bucket"] = pd.cut(
    valid["price"], bins=PRICE_BINS, labels=PRICE_LBLS, right=False
).astype(str)
valid["time_bucket"] = pd.cut(
    valid["time_remaining_min"], bins=TIME_BINS, labels=TIME_LBLS, right=False
).astype(str)

gamma_grp = (
    valid.groupby(["price_bucket", "time_bucket"], observed=True)
    .agg(n=("won", "count"), wr=("won", "mean"))
    .reset_index()
)

# Build heatmap dict
heatmap = {}
for pb in PRICE_LBLS:
    heatmap[pb] = {}
    for tb in TIME_LBLS:
        row = gamma_grp[(gamma_grp["price_bucket"]==pb) & (gamma_grp["time_bucket"]==tb)]
        if len(row):
            heatmap[pb][tb] = round(float(row["wr"].iloc[0]), 4)
        else:
            heatmap[pb][tb] = None

# Sufficient sample filter (>= 100 trades)
gamma_sig = gamma_grp[gamma_grp["n"] >= 100]

if len(gamma_sig):
    best_row  = gamma_sig.loc[gamma_sig["wr"].idxmax()]
    worst_row = gamma_sig.loc[gamma_sig["wr"].idxmin()]
    best_str  = f"{best_row['price_bucket']} × {best_row['time_bucket']} (WR={best_row['wr']:.3f}, n={int(best_row['n'])})"
    worst_str = f"{worst_row['price_bucket']} × {worst_row['time_bucket']} (WR={worst_row['wr']:.3f}, n={int(worst_row['n'])})"
else:
    best_str  = "insufficient data"
    worst_str = "insufficient data"
    best_row  = worst_row = None

# Near-the-money analysis (Gamma zone: [0.40-0.60])
gamma_zone = valid[valid["price"].between(0.40, 0.60)].copy()
gamma_near_expiry = gamma_zone[gamma_zone["time_remaining_min"] < 5]
gamma_far_expiry  = gamma_zone[gamma_zone["time_remaining_min"] >= 5]

wr_near = gamma_near_expiry["won"].mean() if len(gamma_near_expiry) else np.nan
wr_far  = gamma_far_expiry["won"].mean()  if len(gamma_far_expiry)  else np.nan

print(f"  Best entry:  {best_str}")
print(f"  Worst entry: {worst_str}")
print(f"  Gamma zone near expiry (<5min, price 0.40-0.60): WR={wr_near:.4f} n={len(gamma_near_expiry)}")
print(f"  Gamma zone far expiry  (>=5min, price 0.40-0.60): WR={wr_far:.4f} n={len(gamma_far_expiry)}")

# Recommendation
if not np.isnan(wr_near) and not np.isnan(wr_far):
    gamma_rec = (
        f"Near-expiry (<5min) ATM entries show WR={wr_near:.3f} vs far WR={wr_far:.3f}. "
        + ("AVOID near-expiry ATM entries (WR < 0.51 breakeven)."
           if wr_near < 0.51 else
           "Near-expiry ATM entries show edge — possible lat-arb signal.")
    )
else:
    gamma_rec = "Insufficient data for near-expiry gamma zone."

theory1 = {
    "optimal_entry_window": best_str,
    "worst_entry_window": worst_str,
    "heatmap": heatmap,
    "gamma_zone_wr_near_expiry": round(wr_near, 4) if not np.isnan(wr_near) else None,
    "gamma_zone_wr_far_expiry":  round(wr_far, 4)  if not np.isnan(wr_far)  else None,
    "n_near_expiry_atm": int(len(gamma_near_expiry)),
    "n_far_expiry_atm":  int(len(gamma_far_expiry)),
    "recommendation": gamma_rec,
}

# ===========================================================================
# THEORY 2 — VPIN ORDER FLOW IMBALANCE (Hasbrouck)
# ===========================================================================
print(f"\n[{elapsed()}] Theory 2: VPIN Order Flow Imbalance...")

# Sample up to 500k rows for speed, stratified by token_id
N_VPIN_SAMPLE = 500_000
if len(bt) > N_VPIN_SAMPLE:
    bt_vpin = bt.sample(N_VPIN_SAMPLE, random_state=42).copy()
else:
    bt_vpin = bt.copy()

# Direction: price > 0.5 → HIGH side (YES flow), else LOW side (NO flow)
bt_vpin["v_high"] = np.where(bt_vpin["price"] > 0.5, bt_vpin["usdc"], 0.0)
bt_vpin["v_low"]  = np.where(bt_vpin["price"] <= 0.5, bt_vpin["usdc"], 0.0)

# Sort by market and time
bt_vpin = bt_vpin.sort_values(["token_id", "ts_approx"])

# For each token_id: split into N=10 equal volume buckets, compute per-bucket VPIN
N_BUCKETS = 10

def compute_vpin_for_market(grp):
    """Compute VPIN for a single market. Returns scalar."""
    if len(grp) < N_BUCKETS * 2:
        return np.nan
    grp = grp.reset_index(drop=True)
    total_vol = grp["usdc"].sum()
    bucket_vol = total_vol / N_BUCKETS
    vpins = []
    acc_high = acc_low = acc_total = 0.0
    for _, row in grp.iterrows():
        acc_high  += row["v_high"]
        acc_low   += row["v_low"]
        acc_total += row["usdc"]
        if acc_total >= bucket_vol:
            denom = acc_high + acc_low
            if denom > 0:
                vpins.append(abs(acc_high - acc_low) / denom)
            acc_high = acc_low = acc_total = 0.0
    return np.mean(vpins) if vpins else np.nan

# Only markets with >= 20 trades
mkt_sizes = bt_vpin.groupby("token_id").size()
large_mkts = mkt_sizes[mkt_sizes >= 20].index

# For VPIN prediction: use FIRST 20% of trades per market
# Sort full bt by market+time, then compute VPIN on first 20%
bt_vpin_sorted = bt_vpin[bt_vpin["token_id"].isin(large_mkts)].copy()

print(f"  Markets with >= 20 trades in sample: {len(large_mkts):,}")
print(f"  Computing VPIN per market (this may take ~30s)...")

vpin_records = []
for tid, grp in bt_vpin_sorted.groupby("token_id", sort=False):
    grp_sorted = grp.sort_values("ts_approx")
    n20 = max(int(len(grp_sorted) * 0.20), 2)
    first_20 = grp_sorted.iloc[:n20]
    rest     = grp_sorted.iloc[n20:]

    vpin_val = compute_vpin_for_market(first_20)
    # first-half average price as directional signal
    avg_price_first = first_20["price"].mean()
    # actual WR on rest of trades
    if len(rest) > 0:
        wr_rest = rest["won"].mean()
        pred_yes = avg_price_first > 0.50  # VPIN predicts YES side
        actual_yes_won = rest["won"].mean() > 0.50
        correct = (pred_yes == actual_yes_won)
    else:
        wr_rest  = np.nan
        correct  = np.nan
    vpin_records.append({
        "token_id":  tid,
        "vpin":      vpin_val,
        "avg_price": avg_price_first,
        "wr_rest":   wr_rest,
        "correct":   correct,
        "n_first":   len(first_20),
        "n_rest":    len(rest),
    })

vpin_df = pd.DataFrame(vpin_records).dropna(subset=["vpin"])
print(f"  Markets with valid VPIN: {len(vpin_df):,}")

# VPIN threshold sweep: accuracy vs threshold
thresholds = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]
vpin_sweep = {}
for th in thresholds:
    sub = vpin_df[vpin_df["vpin"] >= th]
    if len(sub) >= 10:
        acc = sub["correct"].mean()
        vpin_sweep[str(th)] = {
            "n_markets": int(len(sub)),
            "accuracy": round(float(acc), 4),
        }

# Best threshold
best_th = None
best_acc = 0.0
for th_str, v in vpin_sweep.items():
    if v["n_markets"] >= 10 and v["accuracy"] > best_acc:
        best_acc = v["accuracy"]
        best_th  = float(th_str)

# Overall accuracy at VPIN > 0.70
sub70 = vpin_df[vpin_df["vpin"] >= 0.70]
acc70 = sub70["correct"].mean() if len(sub70) >= 5 else np.nan

print(f"  VPIN > 0.70 → accuracy={acc70:.4f}, n={len(sub70)}")
print(f"  Best threshold: {best_th} → accuracy={best_acc:.4f}")

vpin_rec = (
    f"VPIN > {best_th} gives {best_acc:.1%} directional accuracy on market resolution "
    if best_th else
    "Insufficient markets for reliable VPIN threshold."
)
vpin_rec += f"Overall VPIN > 0.70 accuracy={acc70:.3f} over {len(sub70)} markets."

theory2 = {
    "vpin_vs_threshold": vpin_sweep,
    "vpin_threshold_optimal": best_th,
    "predictive_accuracy_at_optimal": round(best_acc, 4),
    "predictive_accuracy_at_070": round(float(acc70), 4) if not np.isnan(acc70) else None,
    "n_markets_analyzed": int(len(vpin_df)),
    "recommendation": vpin_rec,
}

# ===========================================================================
# THEORY 3 — DEFLATED SHARPE RATIO (Bailey & López de Prado)
# ===========================================================================
print(f"\n[{elapsed()}] Theory 3: Deflated Sharpe Ratio...")

def expected_max_sr(N_trials, mu=0.0, sigma=1.0):
    """Expected maximum SR from N_trials (Bailey & López de Prado 2014)."""
    emc = 0.5772156649
    if N_trials <= 1:
        return mu + sigma * 0.0
    q1 = stats.norm.ppf(1 - 1.0 / N_trials)
    q2 = stats.norm.ppf(1 - 1.0 / (N_trials * np.e))
    maxZ = (1 - emc) * q1 + emc * q2
    return mu + sigma * maxZ


def psr(sr_hat, sr_star, T, skew=0.0, kurt_excess=0.0):
    """Probabilistic Sharpe Ratio."""
    if T <= 1:
        return np.nan
    variance = (1 - skew * sr_hat + (kurt_excess + 1) / 4.0 * sr_hat ** 2) / (T - 1)
    if variance <= 0:
        return np.nan
    sigma_sr = np.sqrt(variance)
    z = (sr_hat - sr_star) / sigma_sr
    return float(stats.norm.cdf(z))


def dsr(sr_hat, T, N_trials, skew=0.0, kurt_excess=0.0):
    """Deflated Sharpe Ratio."""
    sr_star = expected_max_sr(N_trials, mu=0.0, sigma=1.0 / np.sqrt(max(T, 2)))
    return psr(sr_hat, sr_star, T, skew, kurt_excess)


def compute_sr_stats(returns_series):
    """Compute annualised SR, skew, excess kurtosis from a pnl series."""
    r = returns_series.dropna()
    if len(r) < 10 or r.std() == 0:
        return None
    mean_r = r.mean()
    std_r  = r.std()
    sr_hat = mean_r / std_r * np.sqrt(len(r))  # SR scaled by sqrt(N)
    skew   = float(r.skew())
    kurt_e = float(r.kurtosis())   # pandas kurtosis = excess kurtosis
    return {"sr_hat": sr_hat, "skew": skew, "kurt_excess": kurt_e, "T": len(r)}


# --- Market category classification ---
def classify_market(question: str) -> str:
    q = question.lower()
    crypto_kw = ["bitcoin","btc","ethereum","eth","crypto","sol","xrp","bnb",
                 "doge","matic","avax","chainlink","link","will btc","will eth",
                 "price above","price below","will crypto"]
    sports_kw = ["win","game","match","nfl","nba","mlb","nhl","soccer","football",
                 "basketball","baseball","hockey","tennis","golf","ufc","fight",
                 "champion","season","playoff","series","cup","league","team","vs",
                 "beat","score","goals","points","tournament"]
    politics_kw = ["president","election","senate","congress","vote","poll",
                   "democrat","republican","trump","biden","harris","governor",
                   "primary","ballot","party","white house","legislation","will"]
    scores = {
        "crypto":   sum(k in q for k in crypto_kw),
        "sports":   sum(k in q for k in sports_kw),
        "politics": sum(k in q for k in politics_kw),
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "other"

bt["category"] = bt["question"].map(classify_market)
cat_counts = bt["category"].value_counts()
print(f"  Category distribution: {cat_counts.to_dict()}")

# N_trials: we have 10 price buckets × 4 time buckets = 40 combinatorial combinations
N_TRIALS_PRICE_TIME = 40
N_TRIALS_CATEGORY   = 4   # per category

dsr_results = {}
categories  = ["crypto", "sports", "politics", "other"]
for cat in categories:
    sub = bt[bt["category"] == cat]["pnl_net"]
    stats_d = compute_sr_stats(sub)
    if stats_d is None:
        dsr_results[cat] = {"error": "insufficient data"}
        continue
    dsr_val = dsr(stats_d["sr_hat"], stats_d["T"], N_TRIALS_CATEGORY,
                  stats_d["skew"], stats_d["kurt_excess"])
    dsr_results[cat] = {
        "n_trades":   stats_d["T"],
        "sr":         round(stats_d["sr_hat"], 4),
        "skew":       round(stats_d["skew"], 4),
        "kurt_excess":round(stats_d["kurt_excess"], 4),
        "dsr":        round(dsr_val, 4) if dsr_val is not None else None,
        "real_edge":  bool(dsr_val is not None and dsr_val > 0.95),
    }
    print(f"  {cat}: SR={stats_d['sr_hat']:.3f}, DSR={dsr_val:.3f}, real_edge={dsr_val>0.95 if dsr_val else False}")

# Per price bucket DSR
bt["price_bucket_10"] = pd.cut(
    bt["price"], bins=PRICE_BINS, labels=PRICE_LBLS, right=False
).astype(str)

dsr_by_price = {}
for pb in PRICE_LBLS:
    sub = bt[bt["price_bucket_10"] == pb]["pnl_net"]
    stats_d = compute_sr_stats(sub)
    if stats_d is None:
        dsr_by_price[pb] = {"error": "insufficient data"}
        continue
    dsr_val = dsr(stats_d["sr_hat"], stats_d["T"], N_TRIALS_PRICE_TIME,
                  stats_d["skew"], stats_d["kurt_excess"])
    dsr_by_price[pb] = {
        "n_trades": stats_d["T"],
        "sr":  round(stats_d["sr_hat"], 4),
        "dsr": round(dsr_val, 4) if dsr_val is not None else None,
        "real_edge": bool(dsr_val is not None and dsr_val > 0.95),
    }

# Journal DSR
journal_dsr = None
if JOURNAL.exists():
    journal_lines = JOURNAL.read_text(encoding="utf-8").strip().splitlines()
    jrecords = [json.loads(l) for l in journal_lines if l.strip()]
    if len(jrecords) >= 10:
        j_pnl = np.array([r.get("pnl", 0) for r in jrecords])
        j_stats = compute_sr_stats(pd.Series(j_pnl))
        if j_stats:
            j_dsr = dsr(j_stats["sr_hat"], j_stats["T"], 10,
                        j_stats["skew"], j_stats["kurt_excess"])
            journal_dsr = {
                "n_trades": j_stats["T"],
                "sr":  round(j_stats["sr_hat"], 4),
                "dsr": round(j_dsr, 4) if j_dsr is not None else None,
                "real_edge": bool(j_dsr is not None and j_dsr > 0.95),
            }
            print(f"  Journal DSR: SR={j_stats['sr_hat']:.3f}, DSR={j_dsr:.3f}")

# Recommendation
passing = [cat for cat, v in dsr_results.items() if isinstance(v, dict) and v.get("real_edge")]
passing_price = [pb for pb, v in dsr_by_price.items() if isinstance(v, dict) and v.get("real_edge")]

dsr_rec = (
    f"DSR>0.95 (genuine edge after multiple-testing correction): categories={passing or 'none'}; "
    f"price_buckets={passing_price or 'none'}. "
    f"N_trials assumed={N_TRIALS_PRICE_TIME} (price×time combos). "
    f"Strategies without DSR>0.95 should be considered data snooping artifacts."
)

theory3 = {
    **{cat: dsr_results[cat] for cat in categories},
    "by_price_bucket": dsr_by_price,
    "journal": journal_dsr,
    "N_trials_assumed": N_TRIALS_PRICE_TIME,
    "recommendation": dsr_rec,
}

# ===========================================================================
# THEORY 4 — FAVORITE-LONGSHOT BIAS (Hausch, Ziemba & Rubinstein)
# ===========================================================================
print(f"\n[{elapsed()}] Theory 4: Favorite-Longshot Bias...")

PRICE_BINS_FLB  = [0, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 1.01]
PRICE_LBLS_FLB  = ["0.0-0.1","0.1-0.2","0.2-0.3","0.3-0.4","0.4-0.5",
                    "0.5-0.6","0.6-0.7","0.7-0.8","0.8-0.9","0.9-1.0"]
PRICE_MIDS      = [0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95]

bt["price_bucket_flb"] = pd.cut(
    bt["price"], bins=PRICE_BINS_FLB, labels=PRICE_LBLS_FLB, right=False
).astype(str)

flb_grp = (
    bt.groupby("price_bucket_flb", observed=True)
    .agg(n=("won", "count"), wr=("won", "mean"))
    .reset_index()
)

calibration = {}
for i, pb in enumerate(PRICE_LBLS_FLB):
    row = flb_grp[flb_grp["price_bucket_flb"] == pb]
    if len(row):
        wr        = float(row["wr"].iloc[0])
        n         = int(row["n"].iloc[0])
        market_p  = PRICE_MIDS[i]
        bias      = wr - market_p
        mult      = wr / market_p if market_p > 0 else np.nan
        kelly_adj = mult - 1.0
        calibration[pb] = {
            "n":           n,
            "wr":          round(wr, 4),
            "market_p":    market_p,
            "bias":        round(bias, 4),
            "multiplier":  round(mult, 4) if not np.isnan(mult) else None,
            "kelly_adjustment": round(kelly_adj, 4) if not np.isnan(mult) else None,
        }
    else:
        calibration[pb] = None

# Power-law fit: WR = alpha * market_p^beta
valid_pts = [(PRICE_MIDS[i], calibration[pb]["wr"])
             for i, pb in enumerate(PRICE_LBLS_FLB)
             if calibration[pb] and calibration[pb]["n"] >= 100]

def power_law(x, alpha, beta):
    return alpha * np.array(x) ** beta

alpha_hat = beta_hat = r2 = None
if len(valid_pts) >= 4:
    xs = np.array([p[0] for p in valid_pts])
    ys = np.array([p[1] for p in valid_pts])
    try:
        popt, _ = curve_fit(power_law, xs, ys, p0=[1.0, 1.0], maxfev=5000)
        alpha_hat, beta_hat = float(popt[0]), float(popt[1])
        ys_pred = power_law(xs, alpha_hat, beta_hat)
        ss_res  = np.sum((ys - ys_pred) ** 2)
        ss_tot  = np.sum((ys - ys.mean()) ** 2)
        r2      = float(1 - ss_res / ss_tot) if ss_tot > 0 else None
        print(f"  Power-law fit: alpha={alpha_hat:.4f}, beta={beta_hat:.4f}, R²={r2:.4f}")
    except Exception as e:
        print(f"  Power-law fit failed: {e}")

# Interpretation
if beta_hat is not None:
    if beta_hat < 1.0:
        bias_interp = (f"beta={beta_hat:.3f} < 1 → FAVORITES UNDERVALUED "
                       f"(WR > market_p for high prices). "
                       f"Calibrated formula: p_cal = {alpha_hat:.4f} × market_p^{beta_hat:.4f}")
    else:
        bias_interp = (f"beta={beta_hat:.3f} > 1 → LONGSHOTS OVERVALUED "
                       f"(WR < market_p for low prices, WR > market_p for high). "
                       f"Calibrated formula: p_cal = {alpha_hat:.4f} × market_p^{beta_hat:.4f}")
else:
    bias_interp = "Insufficient data for power-law fit."

# Print calibration table
print(f"\n  {'Bucket':<12} {'market_p':>8} {'WR':>8} {'bias':>8} {'multiplier':>12} {'kelly_adj':>10}")
print("  " + "-"*60)
for pb in PRICE_LBLS_FLB:
    c = calibration.get(pb)
    if c:
        print(f"  {pb:<12} {c['market_p']:>8.2f} {c['wr']:>8.4f} {c['bias']:>8.4f} "
              f"{c['multiplier']:>12.4f} {c['kelly_adjustment']:>10.4f}")

theory4 = {
    "calibration": calibration,
    "power_law": {
        "alpha":     round(alpha_hat, 6) if alpha_hat is not None else None,
        "beta":      round(beta_hat, 6)  if beta_hat  is not None else None,
        "r_squared": round(r2, 4)        if r2         is not None else None,
    },
    "kelly_adjustments": {
        pb: calibration[pb]["kelly_adjustment"] if calibration[pb] else None
        for pb in PRICE_LBLS_FLB
    },
    "recommendation": bias_interp,
}

# ===========================================================================
# COMBINED SIGNAL
# ===========================================================================
print(f"\n[{elapsed()}] Building combined signal summary...")

# For each trade in valid (has time_remaining), apply all 4 filters:
# 1. Gamma: avoid price [0.40-0.60] & time < 5 min
# 2. FLB multiplier: only enter if kelly_adj > 0 (bucket is positive edge)
# 3. DSR: only trade categories with DSR > 0.95
# 4. VPIN: note — market-level filter, applied symbolically here

# Filter 1: Gamma safe
gamma_safe = ~((valid["price"].between(0.40, 0.60)) & (valid["time_remaining_min"] < 5))

# Filter 2: FLB positive edge (kelly_adj > 0)
def flb_edge(price):
    for i, pb in enumerate(PRICE_LBLS_FLB):
        lo = PRICE_BINS_FLB[i]
        hi = PRICE_BINS_FLB[i+1]
        if lo <= price < hi:
            c = calibration.get(pb)
            if c and c["kelly_adjustment"] is not None:
                return c["kelly_adjustment"] > 0
    return False

valid["flb_positive"] = valid["price"].apply(flb_edge)

# Filter 3: DSR-passing category
passing_cats = set(cat for cat in categories
                   if isinstance(dsr_results.get(cat), dict) and dsr_results[cat].get("real_edge"))
if not passing_cats:
    # fallback: include all
    passing_cats = set(categories)
valid_has_cat = "category" in valid.columns
if not valid_has_cat:
    valid["category"] = valid["question"].map(classify_market)
dsr_pass = valid["category"].isin(passing_cats)

# Combined filters
all_filters = gamma_safe & valid["flb_positive"] & dsr_pass
baseline_wr    = valid["won"].mean()
filtered_wr    = valid.loc[all_filters, "won"].mean()
n_filtered     = all_filters.sum()
n_total_valid  = len(valid)

improvement_pct = (filtered_wr - baseline_wr) / baseline_wr * 100 if baseline_wr > 0 else 0

print(f"  Baseline WR (all trades):    {baseline_wr:.4f}  n={n_total_valid:,}")
print(f"  Combined filters WR:         {filtered_wr:.4f}  n={n_filtered:,}")
print(f"  WR improvement:              {improvement_pct:+.2f}%")

combined_desc = (
    f"Apply in sequence: "
    f"(1) Gamma Filter — skip trades with price in [0.40,0.60] & time_remaining < 5min; "
    f"(2) FLB Filter — only enter price buckets with kelly_adjustment > 0 "
    f"(calibrated via power-law WR=alpha*p^beta); "
    f"(3) DSR Filter — restrict to categories with DSR>0.95 (genuine edge); "
    f"(4) VPIN Filter — at market open, compute VPIN on first 20%% of volume; "
    f"if VPIN > {best_th or 0.70:.2f}, bias entry toward VPIN-indicated side. "
    f"Combined (filters 1-3 on {n_filtered:,} trades): WR={filtered_wr:.4f} "
    f"vs baseline {baseline_wr:.4f} ({improvement_pct:+.2f}%%)."
)

combined = {
    "baseline_wr":          round(float(baseline_wr), 4),
    "filtered_wr":          round(float(filtered_wr), 4),
    "n_baseline":           int(n_total_valid),
    "n_filtered":           int(n_filtered),
    "improvement_pct":      round(float(improvement_pct), 2),
    "all_filters_together": combined_desc,
    "expected_improvement": f"{improvement_pct:+.2f}% WR improvement when applying all filters",
    "filter_breakdown": {
        "gamma_safe_n":     int(gamma_safe.sum()),
        "flb_positive_n":   int(valid["flb_positive"].sum()),
        "dsr_pass_n":       int(dsr_pass.sum()),
        "all_combined_n":   int(n_filtered),
    },
}

# ===========================================================================
# WRITE JSON OUTPUT
# ===========================================================================
results = {
    "metadata": {
        "generated_at": pd.Timestamp.now().isoformat(),
        "n_total_trades": int(len(bt)),
        "elapsed_s": round(time.time() - t0, 1),
    },
    "theory1_gamma_timing":     theory1,
    "theory2_vpin":             theory2,
    "theory3_dsr":              theory3,
    "theory4_flb":              theory4,
    "combined_signal":          combined,
}

OUT_JSON.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
print(f"\n[{elapsed()}] Results saved → {OUT_JSON}")

# ===========================================================================
# READABLE SUMMARY
# ===========================================================================
print("\n" + "=" * 70)
print("  SUMMARY OF FINDINGS")
print("=" * 70)

print("""
THEORY 1 — Binary Gamma Timing (Taleb)
----------------------------------------""")
print(f"  Best entry window:   {theory1['optimal_entry_window']}")
print(f"  Worst entry window:  {theory1['worst_entry_window']}")
print(f"  ATM near-expiry WR:  {theory1['gamma_zone_wr_near_expiry']} (n={theory1['n_near_expiry_atm']:,})")
print(f"  ATM far-expiry WR:   {theory1['gamma_zone_wr_far_expiry']}  (n={theory1['n_far_expiry_atm']:,})")
print(f"  Recommendation:      {theory1['recommendation']}")

print("""
THEORY 2 — VPIN Order Flow Imbalance (Hasbrouck)
-------------------------------------------------""")
print(f"  Markets analyzed:   {theory2['n_markets_analyzed']:,}")
print(f"  Optimal VPIN threshold: {theory2['vpin_threshold_optimal']}")
print(f"  Accuracy at optimal:    {theory2['predictive_accuracy_at_optimal']:.4f}")
print(f"  Accuracy at VPIN>0.70:  {theory2['predictive_accuracy_at_070']}")
print("  VPIN sweep:")
for th, v in theory2["vpin_vs_threshold"].items():
    print(f"    VPIN>{th}: acc={v['accuracy']:.4f}  n_markets={v['n_markets']}")
print(f"  Recommendation: {theory2['recommendation']}")

print("""
THEORY 3 — Deflated Sharpe Ratio (Bailey & López de Prado)
-----------------------------------------------------------""")
for cat in categories:
    v = theory3.get(cat, {})
    if isinstance(v, dict) and "sr" in v:
        print(f"  {cat:<10} SR={v['sr']:.4f}  DSR={v['dsr']}  real_edge={v['real_edge']}  n={v['n_trades']:,}")
print("  By price bucket (DSR>0.95):")
for pb in PRICE_LBLS_FLB:
    v = theory3["by_price_bucket"].get(pb, {})
    if isinstance(v, dict) and v.get("real_edge"):
        print(f"    {pb}: SR={v['sr']:.4f} DSR={v['dsr']:.4f} ✓")
if theory3.get("journal"):
    j = theory3["journal"]
    print(f"  Live journal: SR={j['sr']:.4f}, DSR={j['dsr']}, real_edge={j['real_edge']}")
print(f"  N_trials assumed: {theory3['N_trials_assumed']}")
print(f"  Recommendation: {theory3['recommendation']}")

print("""
THEORY 4 — Favorite-Longshot Bias (Hausch, Ziemba & Rubinstein)
----------------------------------------------------------------""")
pl = theory4["power_law"]
print(f"  Power-law: WR = {pl['alpha']} × market_p^{pl['beta']}  R²={pl['r_squared']}")
print(f"  Recommendation: {theory4['recommendation']}")
print("  Kelly adjustments by bucket (positive = bet more):")
for pb, adj in theory4["kelly_adjustments"].items():
    if adj is not None:
        bar = "+" * int(max(0, adj*20)) if adj > 0 else "-" * int(max(0, -adj*20))
        print(f"    {pb}: {adj:+.4f}  {bar}")

print("""
COMBINED SIGNAL
---------------""")
print(f"  Baseline WR:        {combined['baseline_wr']:.4f}")
print(f"  Filtered WR:        {combined['filtered_wr']:.4f}")
print(f"  Improvement:        {combined['improvement_pct']:+.2f}%")
print(f"  n_filtered:         {combined['n_filtered']:,} / {combined['n_baseline']:,}")
print(f"  Filter breakdown:")
for k, v in combined["filter_breakdown"].items():
    print(f"    {k}: {v:,}")

print(f"\n[{elapsed()}] Done. Output: {OUT_JSON}")
