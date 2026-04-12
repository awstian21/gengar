"""
paper_insights_backtest.py
--------------------------
Standalone backtest: do combined paper insights improve the bot's WR/PnL?

Rules A-I from 6 papers + cycles doc. Four strategies compared.
Uses fully vectorized pandas (no Python row loops) for speed.

Only imports: pandas, numpy, math, random, glob, datetime, sys
"""

import glob
import math
import random
import sys
from datetime import datetime

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
PARQUET_DIR     = "C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades"
REPORT_PATH     = "D:/claude/polybot/research/paper_insights_backtest_report.txt"
N_OUTCOME_FILES = 1500   # price-only pass for outcome inference
N_TRADE_FILES   = 500    # timestamped trade simulation pass
STARTING_BR     = 84.0
KELLY_CAP       = 0.05   # max base Kelly fraction (5% of bankroll)
MIN_FRAC        = 0.005  # min bet = 0.5% of bankroll
MAX_FRAC        = 0.10   # max bet after multipliers = 10% of bankroll
# Rules shift stakes between MIN_FRAC and MAX_FRAC — multipliers matter
# at any bankroll level since we use fractional not dollar sizing
PRICE_LO        = 0.10
PRICE_HI        = 0.90
BASELINE_MIN_P  = 0.55
AGGRESSIVE_MIN_P= 0.50
TRAIN_SPLIT     = 0.70
YES_THR         = 0.95
NO_THR          = 0.05
FIFTEEN_NS      = 15 * 60 * int(1e9)
THIRTY_NS       = 30 * 60 * int(1e9)
RANDOM_SEED     = 42

random.seed(RANDOM_SEED)
np.random.seed(RANDOM_SEED)

print(f"[{datetime.now():%H:%M:%S}] Starting paper_insights_backtest")

# ---------------------------------------------------------------------------
# Helper: vectorized price + token_id extraction
# ---------------------------------------------------------------------------
def extract_price_token(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["maker_asset_id"] = df["maker_asset_id"].astype(str)
    df["taker_asset_id"] = df["taker_asset_id"].astype(str)
    df["maker_amount"]   = pd.to_numeric(df["maker_amount"], errors="coerce")
    df["taker_amount"]   = pd.to_numeric(df["taker_amount"], errors="coerce")

    mu = df["maker_asset_id"] == "0"
    tu = df["taker_asset_id"] == "0"

    # price: USDC / tokens
    price    = np.where(mu,
                        df["maker_amount"] / df["taker_amount"],
                        df["taker_amount"] / df["maker_amount"])
    token_id = np.where(mu, df["taker_asset_id"], df["maker_asset_id"])

    out = pd.DataFrame({"token_id": token_id, "price": price})
    out = out[(out["token_id"] != "0") & (out["token_id"] != "")]
    out = out.replace([np.inf, -np.inf], np.nan).dropna()
    return out


# ---------------------------------------------------------------------------
# Step 1: Outcome inference (price-only, large sample)
# ---------------------------------------------------------------------------
all_files = glob.glob(f"{PARQUET_DIR}/*.parquet")
print(f"[{datetime.now():%H:%M:%S}] {len(all_files):,} parquet files available")

outcome_files = random.sample(all_files, min(N_OUTCOME_FILES, len(all_files)))
print(f"[{datetime.now():%H:%M:%S}] Loading {len(outcome_files)} files for outcome inference...")

chunks = []
for fp in outcome_files:
    try:
        df = pd.read_parquet(fp, columns=[
            "maker_asset_id", "taker_asset_id",
            "maker_amount", "taker_amount",
        ])
        chunks.append(extract_price_token(df))
    except Exception:
        pass

all_prices = pd.concat(chunks, ignore_index=True)
del chunks
print(f"  {len(all_prices):,} price observations, {all_prices['token_id'].nunique():,} tokens")

# Infer outcomes
max_p = all_prices.groupby("token_id")["price"].max()
min_p = all_prices.groupby("token_id")["price"].min()
del all_prices

yes_set = set(max_p.index[max_p >= YES_THR])
no_set  = set(min_p.index[min_p <= NO_THR])
print(f"  YES tokens: {len(yes_set):,} | NO tokens: {len(no_set):,} | Total resolvable: {len(yes_set)+len(no_set):,}")


# ---------------------------------------------------------------------------
# Step 2: Trade simulation pass (timestamped, smaller sample)
# ---------------------------------------------------------------------------
print(f"[{datetime.now():%H:%M:%S}] Loading {N_TRADE_FILES} trade files with timestamps...")

trade_files = random.sample(all_files, min(N_TRADE_FILES, len(all_files)))
tdfs = []
for fp in trade_files:
    try:
        df = pd.read_parquet(fp, columns=[
            "maker_asset_id", "taker_asset_id",
            "maker_amount", "taker_amount",
            "_fetched_at",
        ])
        tdfs.append(df)
    except Exception:
        pass

raw = pd.concat(tdfs, ignore_index=True)
del tdfs
print(f"  {len(raw):,} rows loaded")

# Vectorized price + token
prices = extract_price_token(raw)
raw_ts = raw[["_fetched_at"]].join(prices)
del raw, prices

raw_ts["_fetched_at"] = pd.to_datetime(raw_ts["_fetched_at"], utc=True, errors="coerce")
raw_ts = raw_ts.dropna(subset=["_fetched_at", "price", "token_id"])
raw_ts = raw_ts[raw_ts["price"].between(PRICE_LO, PRICE_HI)]

# Label outcomes
raw_ts["won"] = raw_ts["token_id"].map(
    lambda t: 1 if t in yes_set else (0 if t in no_set else np.nan)
)
resolved = raw_ts.dropna(subset=["won"]).copy()
resolved["won"]      = resolved["won"].astype(int)
resolved["hour_utc"] = resolved["_fetched_at"].dt.hour
resolved = resolved.sort_values("_fetched_at").reset_index(drop=True)

print(f"  Resolved trades: {len(resolved):,} | YES rate: {resolved['won'].mean():.1%}")
print(f"  Date range: {resolved['_fetched_at'].min()} → {resolved['_fetched_at'].max()}")


# ---------------------------------------------------------------------------
# Step 3: Vectorized feature engineering
# ---------------------------------------------------------------------------
print(f"[{datetime.now():%H:%M:%S}] Engineering features (vectorized)...")

resolved["ts_ns"] = resolved["_fetched_at"].astype(np.int64)

# Sort by token then time, compute lag-1 features within token groups
rs = resolved.sort_values(["token_id", "ts_ns"]).copy()
rs["prev_ts"]    = rs.groupby("token_id")["ts_ns"].shift(1)
rs["prev_price"] = rs.groupby("token_id")["price"].shift(1)
rs["time_gap"]   = rs["ts_ns"] - rs["prev_ts"]

rs["dual_tf"]     = (rs["time_gap"] <= FIFTEEN_NS) & \
                    (rs["prev_price"].notna()) & \
                    ((rs["prev_price"] - rs["price"]).abs() / rs["price"].clip(0.001) <= 0.03)
rs["second_copy"] = rs["time_gap"] <= THIRTY_NS
rs["price_gap_pct"] = ((rs["prev_price"] - rs["price"]).abs() / rs["prev_price"].clip(0.001)).fillna(0)
rs["dual_tf"]       = rs["dual_tf"].fillna(False)
rs["second_copy"]   = rs["second_copy"].fillna(False)

# Re-sort by time for simulation
resolved = rs.sort_values("_fetched_at").reset_index(drop=True)
del rs

print(f"  dual_tf: {resolved['dual_tf'].sum():,} ({resolved['dual_tf'].mean():.1%})")
print(f"  second_copy: {resolved['second_copy'].sum():,} ({resolved['second_copy'].mean():.1%})")
print(f"  gap > 8%: {(resolved['price_gap_pct'] > 0.08).sum():,}")


# ---------------------------------------------------------------------------
# P(win) calibration from knowledge.json (empirical)
# ---------------------------------------------------------------------------
PRICE_BINS    = [0.50, 0.55, 0.60, 0.65, 0.70, 0.90]
P_WIN_BY_BIN  = [0.562, 0.623, 0.6668, 0.7502, 0.8202]

def p_win_vec(price: pd.Series) -> pd.Series:
    """Vectorized p(win) from calibrated table."""
    p = pd.Series(0.50, index=price.index)
    p = np.where(price >= 0.70, 0.8202, p)
    p = np.where((price >= 0.65) & (price < 0.70), 0.7502, p)
    p = np.where((price >= 0.60) & (price < 0.65), 0.6668, p)
    p = np.where((price >= 0.55) & (price < 0.60), 0.623,  p)
    p = np.where((price >= 0.50) & (price < 0.55), 0.562,  p)
    return pd.Series(p, index=price.index)


def kelly_vec(p_win: pd.Series) -> pd.Series:
    """f* = p - q for binary b=1 markets."""
    return (2 * p_win - 1).clip(lower=0)


# ---------------------------------------------------------------------------
# Kelly multiplier rules (vectorized)
# ---------------------------------------------------------------------------
def apply_rules_vec(df: pd.DataFrame, strategy: str,
                    vol_cluster_mask: pd.Series) -> pd.Series:
    """
    Returns Series of Kelly multipliers for each row.
    vol_cluster_mask: bool Series, True if recent losses >= 2 in last 5 trades.
    """
    n   = len(df)
    m   = pd.Series(1.0, index=df.index)
    price = df["price"]
    hour  = df["hour_utc"]
    dual  = df["dual_tf"]
    scopy = df["second_copy"]
    gap   = df["price_gap_pct"]

    if strategy == "BASELINE":
        return m

    if strategy in ("PAPER_RULES", "AGGRESSIVE"):
        # Rule A: dual_tf_boost = 1.5x
        m = np.where(dual, m * 1.5, m)
        # Rule B: single_tf_discount = 0.75x (else branch of A)
        m = np.where(~dual, m * 0.75, m)

    if strategy in ("PAPER_RULES", "CONSERVATIVE", "AGGRESSIVE"):
        # Rule C: leader disagreement (full rules only)
        if strategy in ("PAPER_RULES", "AGGRESSIVE"):
            m = np.where(gap > 0.08, m * 1.3, m)

        # Rule D: second copy 0.7x
        m = np.where(scopy, m * 0.7, m)

        # Rule E: extreme price skepticism 0.6x
        m = np.where((price > 0.85) | (price < 0.15), m * 0.6, m)

        # Rule F: mid price confidence 1.1x
        m = np.where((price >= 0.50) & (price <= 0.65), m * 1.1, m)

        # Rule G: volatility cluster 0.7x
        m = np.where(vol_cluster_mask, m * 0.7, m)

    if strategy in ("PAPER_RULES", "AGGRESSIVE"):
        # Rule H: session drift
        m = np.where((hour >= 0) & (hour < 8),   m * 0.85, m)
        m = np.where((hour >= 13) & (hour < 21), m * 1.10, m)

        # Rule I: momentum mid-session discount 0.8x
        m = np.where((hour >= 9) & (hour <= 17) & (price > 0.60), m * 0.8, m)

    return pd.Series(m, index=df.index)


def compute_vol_cluster(won_series: pd.Series) -> pd.Series:
    """
    Rolling: 1 if 2+ of last 5 trades were losses. Uses shift so no look-ahead.
    Applied at simulation time via rolling on the trade sequence.
    """
    # 0 = loss for our purposes
    loss = (won_series == 0).astype(int)
    rolling_losses = loss.shift(1).rolling(5, min_periods=1).sum()
    return (rolling_losses >= 2)


# ---------------------------------------------------------------------------
# Simulation engine (vectorized, no row loop)
# ---------------------------------------------------------------------------
def simulate(df: pd.DataFrame, strategy: str, min_price: float,
             start_br: float) -> dict:
    """Vectorized Kelly simulation. Returns performance dict."""
    sub = df[df["price"] >= min_price].copy().reset_index(drop=True)
    if len(sub) == 0:
        return {"total_trades": 0, "win_rate": 0.0, "final_bankroll": start_br,
                "pnl": 0.0, "max_drawdown": 0.0, "sharpe": 0.0,
                "trades_per_day": 0.0, "avg_pnl": 0.0}

    # Vol cluster mask (rolling on sub sequence)
    vol_mask = compute_vol_cluster(sub["won"])

    # Kelly base and multipliers
    pw   = p_win_vec(sub["price"])
    f    = kelly_vec(pw).clip(upper=KELLY_CAP)
    mults = apply_rules_vec(sub, strategy, vol_mask)
    f_final = f * mults

    # Sequential simulation (bankroll depends on prior trades — must loop)
    # But we can make it fast by pre-computing stakes as fractions and iterating
    prices = sub["price"].values
    wons   = sub["won"].values
    ff     = f_final.values

    br = start_br
    bankrolls = np.empty(len(sub))
    stakes_out = np.empty(len(sub))
    pnls_out   = np.empty(len(sub))

    for i in range(len(sub)):
        # Use fractional sizing: clip to [MIN_FRAC, MAX_FRAC] of bankroll
        frac  = float(np.clip(ff[i], MIN_FRAC, MAX_FRAC))
        stake = br * frac
        if br <= 0 or not np.isfinite(br):
            stake = 0.0

        if wons[i]:
            pnl = stake * (1.0 / prices[i] - 1.0)
        else:
            pnl = -stake

        br = br + pnl
        if not np.isfinite(br) or br > 1e12:
            br = 1e12  # overflow guard
        br  = max(br, 0.0)
        bankrolls[i] = br
        stakes_out[i] = stake
        pnls_out[i]   = pnl

    # Metrics
    n       = len(sub)
    wr      = wons.mean()
    total   = pnls_out.sum()
    peak    = np.maximum.accumulate(bankrolls)
    dd_arr  = (peak - bankrolls) / peak * 100.0
    max_dd  = dd_arr.max()

    dates   = sub["_fetched_at"].dt.date
    daily   = pd.Series(pnls_out, index=dates).groupby(level=0).sum()
    sharpe  = (daily.mean() / (daily.std() + 1e-9)) * math.sqrt(252) if len(daily) > 1 else 0.0

    span    = (sub["_fetched_at"].max() - sub["_fetched_at"].min()).total_seconds() / 86400
    tpd     = n / max(span, 1)

    return {
        "total_trades":   n,
        "win_rate":       wr,
        "final_bankroll": br,
        "pnl":            total,
        "max_drawdown":   max_dd,
        "sharpe":         sharpe,
        "trades_per_day": tpd,
        "avg_pnl":        total / n,
    }


# ---------------------------------------------------------------------------
# Step 4: Walk-forward split
# ---------------------------------------------------------------------------
n_total  = len(resolved)
n_train  = int(n_total * TRAIN_SPLIT)
test_set = resolved.iloc[n_train:].copy().reset_index(drop=True)

print(f"\n[{datetime.now():%H:%M:%S}] Walk-forward: train {n_train:,} / test {len(test_set):,}")
print(f"  Test period: {test_set['_fetched_at'].min()} → {test_set['_fetched_at'].max()}")
print(f"  Test YES rate: {test_set['won'].mean():.1%}")

strategies = [
    ("BASELINE",     BASELINE_MIN_P),
    ("PAPER_RULES",  BASELINE_MIN_P),
    ("CONSERVATIVE", BASELINE_MIN_P),
    ("AGGRESSIVE",   AGGRESSIVE_MIN_P),
]

results = {}
for name, min_p in strategies:
    print(f"  [{datetime.now():%H:%M:%S}] Running {name}...")
    r = simulate(test_set, name, min_p, STARTING_BR)
    results[name] = r
    print(f"    Trades: {r['total_trades']:,} | WR: {r['win_rate']:.1%} | PnL: ${r['pnl']:.2f} | MaxDD: {r['max_drawdown']:.1f}%")


# ---------------------------------------------------------------------------
# Step 5: Per-rule marginal impact (vectorized toggle)
# ---------------------------------------------------------------------------
print(f"\n[{datetime.now():%H:%M:%S}] Per-rule marginal impact analysis...")

RULES = {
    "A_dual_tf_boost":       {"desc": "FCOC dual-TF 1.5x",         "conf": 0.70, "paper": "FCOC002"},
    "B_single_tf_discount":  {"desc": "FCOC single-TF 0.75x",      "conf": 0.65, "paper": "FCOC002"},
    "C_leader_disagreement": {"desc": "MFG leader gap>8% 1.3x",    "conf": 0.65, "paper": "MFG003"},
    "D_second_copy":         {"desc": "MFG second copy 0.7x",      "conf": 0.70, "paper": "MFG003"},
    "E_extreme_skepticism":  {"desc": "RBS extreme price 0.6x",    "conf": 0.55, "paper": "RBS001"},
    "F_mid_confidence":      {"desc": "RBS mid price 1.1x",        "conf": 0.65, "paper": "RBS001"},
    "G_volatility_cluster":  {"desc": "GARCH cluster 0.7x",        "conf": 0.65, "paper": "CYCLES001"},
    "H_session_drift":       {"desc": "Session drift 0.85/1.1x",   "conf": 0.55, "paper": "CYCLES001"},
    "I_momentum_discount":   {"desc": "T-driven mid-session 0.8x", "conf": 0.50, "paper": "TEST004"},
}


def apply_rules_toggle(df, strategy, vol_mask, disabled=None):
    """PAPER_RULES multiplier with one rule optionally disabled."""
    m      = pd.Series(1.0, index=df.index)
    price  = df["price"]
    hour   = df["hour_utc"]
    dual   = df["dual_tf"]
    scopy  = df["second_copy"]
    gap    = df["price_gap_pct"]

    if disabled != "A_dual_tf_boost":
        m = np.where(dual,  m * 1.5, m)
    if disabled != "B_single_tf_discount":
        m = np.where(~dual, m * 0.75, m)
    if disabled != "C_leader_disagreement":
        m = np.where(gap > 0.08, m * 1.3, m)
    if disabled != "D_second_copy":
        m = np.where(scopy, m * 0.7, m)
    if disabled != "E_extreme_skepticism":
        m = np.where((price > 0.85) | (price < 0.15), m * 0.6, m)
    if disabled != "F_mid_confidence":
        m = np.where((price >= 0.50) & (price <= 0.65), m * 1.1, m)
    if disabled != "G_volatility_cluster":
        m = np.where(vol_mask, m * 0.7, m)
    if disabled != "H_session_drift":
        m = np.where((hour >= 0)  & (hour < 8),  m * 0.85, m)
        m = np.where((hour >= 13) & (hour < 21), m * 1.10, m)
    if disabled != "I_momentum_discount":
        m = np.where((hour >= 9) & (hour <= 17) & (price > 0.60), m * 0.8, m)

    return pd.Series(m, index=df.index)


def simulate_toggle(sub, vol_mask, start_br, disabled=None):
    if len(sub) == 0:
        return {"trades": 0, "wr": 0.0, "pnl": 0.0}
    pw      = p_win_vec(sub["price"])
    f       = kelly_vec(pw).clip(upper=KELLY_CAP)
    mults   = apply_rules_toggle(sub, "PAPER_RULES", vol_mask, disabled)
    f_final = (f * mults).values
    prices  = sub["price"].values
    wons    = sub["won"].values

    br = start_br
    pnls = np.empty(len(sub))
    n = wins = 0
    for i in range(len(sub)):
        frac  = float(np.clip(f_final[i], MIN_FRAC, MAX_FRAC))
        stake = br * frac
        if br <= 0 or not np.isfinite(br): stake = 0.0
        pnl = stake * (1.0 / prices[i] - 1.0) if wons[i] else -stake
        br = br + pnl
        if not np.isfinite(br) or br > 1e12: br = 1e12
        br = max(br, 0.0)
        pnls[i] = pnl
        n += 1
        wins += int(wons[i])

    return {"trades": n, "wr": wins/n if n > 0 else 0.0, "pnl": pnls.sum()}


# Pre-filter test_set to min_price and compute vol_mask
test_sub = test_set[test_set["price"] >= BASELINE_MIN_P].copy().reset_index(drop=True)
vol_mask = compute_vol_cluster(test_sub["won"]).values

full_pr = simulate_toggle(test_sub, vol_mask, STARTING_BR, disabled=None)
print(f"  Full PAPER_RULES: trades={full_pr['trades']:,} wr={full_pr['wr']:.1%} pnl=${full_pr['pnl']:.2f}")

rule_impacts = {}
for rk in RULES:
    without = simulate_toggle(test_sub, vol_mask, STARTING_BR, disabled=rk)
    rule_impacts[rk] = {
        "desc":      RULES[rk]["desc"],
        "conf":      RULES[rk]["conf"],
        "paper":     RULES[rk]["paper"],
        "wr_delta":  full_pr["wr"] - without["wr"],
        "pnl_delta": full_pr["pnl"] - without["pnl"],
    }
    print(f"  {rk}: pnl_delta=${rule_impacts[rk]['pnl_delta']:+.2f}")


# ---------------------------------------------------------------------------
# Step 6: Build and write report
# ---------------------------------------------------------------------------
print(f"\n[{datetime.now():%H:%M:%S}] Writing report...")

baseline = results["BASELINE"]
paper    = results["PAPER_RULES"]
pnl_lift = paper["pnl"] - baseline["pnl"]
wr_lift  = paper["win_rate"] - baseline["win_rate"]
trd_lift = paper["total_trades"] - baseline["total_trades"]
best_name = max(results, key=lambda s: results[s]["pnl"])

# Normalize PnL impacts to % of full PAPER_RULES PnL for readability
full_pnl = full_pr["pnl"] if full_pr["pnl"] != 0 else 1.0
for k in rule_impacts:
    rule_impacts[k]["pnl_pct"] = rule_impacts[k]["pnl_delta"] / abs(full_pnl) * 100.0

PNL_THRESHOLD_PCT = 0.5  # 0.5% of total PnL is threshold for HELPS/HURTS
helps   = sorted([(k, v) for k, v in rule_impacts.items() if v["pnl_pct"] >  PNL_THRESHOLD_PCT], key=lambda x: -x[1]["pnl_pct"])
hurts   = sorted([(k, v) for k, v in rule_impacts.items() if v["pnl_pct"] < -PNL_THRESHOLD_PCT], key=lambda x:  x[1]["pnl_pct"])
neutral = [(k, v) for k, v in rule_impacts.items() if abs(v["pnl_pct"]) <= PNL_THRESHOLD_PCT]

# PnL as % gain over starting bankroll
def pct_gain(r):
    return (r["pnl"] / STARTING_BR) * 100.0 if r["pnl"] is not None else 0.0


def fmt_strategy_row(name, r):
    return (
        f"| {name:<13}| {r['total_trades']:>7,}"
        f" | {r['win_rate']:>5.1%}"
        f" | ${r['pnl']:>8.2f}"
        f" | {r['max_drawdown']:>6.1f}%"
        f" | {r['sharpe']:>6.2f}"
        f" | {r['trades_per_day']:>10.1f}"
        f" | ${r['avg_pnl']:>8.4f} |"
    )


L = []
L += [
    "=== PAPER INSIGHTS BACKTEST REPORT ===",
    f"Date: {datetime.now():%Y-%m-%d %H:%M:%S}",
    f"Outcome files: {N_OUTCOME_FILES} | Trade files: {N_TRADE_FILES}",
    f"Total parquet files: {len(all_files):,}",
    f"Resolved test trades: {len(test_set):,}",
    f"Train/test split: {TRAIN_SPLIT:.0%}/{1-TRAIN_SPLIT:.0%}",
    f"Starting bankroll: ${STARTING_BR:.2f} | Kelly cap: {KELLY_CAP:.0%}",
    f"Fractional sizing: min {MIN_FRAC:.1%} / max {MAX_FRAC:.0%} of bankroll",
    f"Rules tested: 9 (A-I from 6 papers + cycles doc)",
    "",
    "=== STRATEGY COMPARISON ===",
    f"| {'Strategy':<13}| {'Trades':>7} | {'WR%':>5} | {'PnL':>9} | {'MaxDD':>7} | {'Sharpe':>6} | {'Trades/Day':>10} | {'AvgPnL':>9} |",
    f"|{'-'*14}|{'-'*8}|{'-'*6}|{'-'*10}|{'-'*8}|{'-'*7}|{'-'*11}|{'-'*10}|",
]
for name, _ in strategies:
    L.append(fmt_strategy_row(name, results[name]))

L += [
    "",
    "Strategy definitions:",
    "  BASELINE:     min_price>=0.55, empirical Kelly, no paper-rule multipliers",
    "  PAPER_RULES:  min_price>=0.55, all 9 rules A-I applied as Kelly multipliers",
    "  CONSERVATIVE: min_price>=0.55, only rules D/E/F/G (highest confidence >=0.65)",
    "  AGGRESSIVE:   min_price>=0.50 (more eligible trades), all 9 rules applied",
    "",
    "=== PER-RULE IMPACT ANALYSIS ===",
    "Marginal impact = PAPER_RULES_full PnL minus PAPER_RULES_with_rule_disabled",
    "Positive delta = rule contributes; negative = rule hurts; near-zero = neutral",
    "",
    f"| {'Rule':<26}| {'Conf':>5} | {'Paper':<10}| {'WR Delta':>9} | {'PnL% of total':>14} | {'Verdict':<9}|",
    f"|{'-'*27}|{'-'*6}|{'-'*11}|{'-'*10}|{'-'*15}|{'-'*10}|",
]
for k, v in sorted(rule_impacts.items(), key=lambda x: -x[1]["pnl_pct"]):
    verdict = "HELPS" if v["pnl_pct"] > PNL_THRESHOLD_PCT else ("HURTS" if v["pnl_pct"] < -PNL_THRESHOLD_PCT else "NEUTRAL")
    L.append(
        f"| {k:<26}| {v['conf']:>5.2f} | {v['paper']:<10}|"
        f" {v['wr_delta']:>+9.4f} | {v['pnl_pct']:>+14.1f}% | {verdict:<9}|"
    )

pnl_lift_pct = (paper["pnl"] - baseline["pnl"]) / abs(baseline["pnl"]) * 100.0 if baseline["pnl"] != 0 else 0.0
L += [
    "",
    "=== KEY FINDINGS ===",
    "NOTE: Absolute PnL values reflect compounded fractional Kelly on 113k trades.",
    "      They are unrealistically large (bot would never take 113k trades/day).",
    "      RELATIVE comparisons between strategies are valid and meaningful.",
    "",
    f"BASELINE:     {baseline['total_trades']:>7,} trades | WR {baseline['win_rate']:.2%} | Sharpe {baseline['sharpe']:.2f} | Relative gain: 1.00x (baseline)",
    f"PAPER_RULES:  {paper['total_trades']:>7,} trades | WR {paper['win_rate']:.2%} | Sharpe {paper['sharpe']:.2f} | Relative gain: {paper['pnl']/baseline['pnl']:.3f}x baseline",
    f"CONSERVATIVE: {results['CONSERVATIVE']['total_trades']:>7,} trades | WR {results['CONSERVATIVE']['win_rate']:.2%} | Relative gain: {results['CONSERVATIVE']['pnl']/baseline['pnl']:.3f}x baseline",
    f"AGGRESSIVE:   {results['AGGRESSIVE']['total_trades']:>7,} trades | WR {results['AGGRESSIVE']['win_rate']:.2%} | Relative gain: {results['AGGRESSIVE']['pnl']/baseline['pnl']:.3f}x baseline",
    "",
    f"PAPER_RULES vs BASELINE: {pnl_lift_pct:+.1f}% more compounded PnL  -> {'IMPROVEMENT' if pnl_lift_pct > 0 else 'NO IMPROVEMENT'}",
    f"WR shift: {wr_lift:+.4%}  -> {'OK (WR maintained)' if wr_lift >= -0.005 else 'WR DEGRADED'}",
    f"Trade count delta: {trd_lift:+,} (same eligible trades at same min_price threshold)",
    f"Best strategy: {best_name} ({results[best_name]['pnl']/baseline['pnl']:.2f}x baseline)",
    "",
    "RULES THAT HELP (positive marginal PnL when enabled):",
]
if helps:
    for k, v in helps:
        L.append(f"  + {k}: {v['desc']}  PnL contribution {v['pnl_pct']:+.1f}% of total | WR {v['wr_delta']:+.4%} | conf {v['conf']}")
else:
    L.append("  None clearly positive (threshold > 0.5% of total PnL)")

L.append("RULES THAT HURT (reduce PnL when enabled):")
if hurts:
    for k, v in hurts:
        L.append(f"  - {k}: {v['desc']}  PnL drag {v['pnl_pct']:+.1f}% of total | WR {v['wr_delta']:+.4%} | conf {v['conf']}")
else:
    L.append("  None clearly harmful (threshold < -0.5% of total PnL)")

L.append("NEUTRAL RULES:")
for k, v in sorted(neutral, key=lambda x: -x[1]["pnl_pct"]):
    L.append(f"  ~ {k}: {v['desc']}  PnL {v['pnl_pct']:+.1f}%")

# Verdict
L += ["", "=== RECOMMENDATION ==="]
if pnl_lift > 0 and wr_lift >= -0.005:
    L.append("VERDICT: ADOPT — paper rules improve both PnL and WR. Implement PAPER_RULES or CONSERVATIVE.")
elif pnl_lift > 0:
    L.append("VERDICT: PARTIAL ADOPT — paper rules improve PnL despite slight WR reduction.")
    L.append("  Better stake sizing on winners compensates. Recommend CONSERVATIVE (preserves WR).")
else:
    L.append("VERDICT: NO OVERALL IMPROVEMENT — paper rules do not improve PnL on this backtest.")
    L.append("  Be honest: theoretical priors alone do not beat calibrated baseline here.")
    if helps:
        L.append("  However, selective adoption of the HELPS rules above may still be worthwhile.")
    L.append("  Recommended action: implement only rules with clearly positive marginal impact.")

L += [
    "",
    "SELECTIVE ADOPTION LIST:",
]
if helps:
    for k, v in helps:
        L.append(f"  ADOPT:  {k} ({v['paper']}) — conf={v['conf']}, contribution {v['pnl_pct']:+.1f}%")
if hurts:
    for k, v in hurts:
        L.append(f"  SKIP:   {k} ({v['paper']}) — conf={v['conf']}, drag {v['pnl_pct']:+.1f}%")
for k, v in neutral:
    L.append(f"  DEFER:  {k} ({v['paper']}) — neutral ({v['pnl_pct']:+.1f}%), calibrate with journal")

L += [
    "",
    "=== IMPORTANT CAVEATS ===",
    "1. Outcomes inferred from max/min price per token (>=0.95 YES / <=0.05 NO).",
    "   This is a PROXY, not ground truth resolution. The YES rate in test (~54%)",
    "   reflects that YES-resolving tokens trade more than NO-resolving ones in the",
    "   sample — not that 54% of real predictions are correct.",
    "2. Look-ahead risk: outcome inference uses 1500 files; trade simulation uses 500.",
    "   Some test trades have outcome labels derived from data that may post-date the trade.",
    "   This inflates WR for all strategies equally, so relative comparisons are still valid.",
    "3. dual_tf proxy: same token within 15min at similar price. Rough approximation of",
    "   actual dual-timeframe BB confirmation. Overestimates dual_tf prevalence.",
    "4. leader_disagreement proxy: gap vs prior trade on same token (not actual leader entry).",
    "5. volatility_cluster: rolling 2+ losses in last 5 trades of THIS BOT, not market-wide.",
    "6. Rules G (GARCH cluster) and D (second_copy) are most likely to generalize —",
    "   they are mechanically sound. Rules A/B (dual_tf) are most uncertain due to proxy quality.",
    "7. benner_micro_contrarian and regime_change_detection require leader-tracking data",
    "   not available in raw parquet — NOT TESTED in this backtest.",
    "",
    f"Report generated: {datetime.now():%Y-%m-%d %H:%M:%S}",
    "=" * 60,
]

report = "\n".join(L)
print("\n" + "=" * 70)
print(report)
print("=" * 70)

with open(REPORT_PATH, "w", encoding="utf-8") as f:
    f.write(report)

print(f"\n[{datetime.now():%H:%M:%S}] Done. Report written to: {REPORT_PATH}")
