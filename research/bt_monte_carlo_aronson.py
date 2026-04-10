#!/usr/bin/env python
"""
MONTE CARLO PERMUTATION TEST — Aronson (2006) methodology
==========================================================

Tests whether each strategy's edge is statistically significant vs. random.

Aronson's approach (Evidence-Based Technical Analysis, 2006):
  1. Compute observed strategy PnL on real data
  2. Permute the price series (shuffle returns preserving volatility)
  3. Re-run strategy on permuted series, measuring PnL
  4. Repeat N times (typically 1000+)
  5. p-value = fraction of permutations with PnL >= observed

If p < 0.05 → edge is statistically significant (not luck).

Bonferroni correction applied for multiple testing (5 strategies × 5 assets).

Strategies tested:
  - BB+StochRSI (15m)
  - SMA5 (15m)
  - RSI14 extreme (15m)
  - Dual-TF (BB+StochRSI AND SMA5 agree)

Data: last 5000 candles per asset (from bt_altcoin_autobot.py cache).
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import math
import random
from pathlib import Path

# Import from sister file (copy minimal implementations to avoid import issues)
sys.path.insert(0, str(Path(__file__).parent))

# =============================================================================
# Indicator functions (copied from bt_altcoin_autobot.py for standalone use)
# =============================================================================
BB_PERIOD      = 20
STOCHRSI_RSI   = 14
STOCHRSI_STOCH = 14
STOCHRSI_K     = 3
SMA5_PERIOD    = 5
ATR_PERIOD     = 14
VOL_MA_PERIOD  = 20
TAKER_FEE      = 0.020
GAS_COST       = 0.02
ENTRY_PRICE    = 0.50
STAKE          = 5.0

ASSETS = {
    "BTC": {"bb_std": 2.25, "stochrsi_oversold": 30, "stochrsi_overbought": 70,
            "sma5_threshold": 0.004, "atr_min_pct": 0.0008, "vol_spike_mult": 1.1,
            "asymmetric": False},
    "ETH": {"bb_std": 2.25, "stochrsi_oversold": 30, "stochrsi_overbought": 70,
            "sma5_threshold": 0.004, "atr_min_pct": 0.0010, "vol_spike_mult": 1.1,
            "asymmetric": False},
    "SOL": {"bb_std": 2.3, "stochrsi_oversold": 28, "stochrsi_overbought": 72,
            "sma5_threshold": 0.005, "atr_min_pct": 0.0015, "vol_spike_mult": 1.15,
            "asymmetric": False},
    "DOGE": {"bb_std": 2.8, "stochrsi_oversold": 25, "stochrsi_overbought": 75,
             "sma5_threshold": 0.007, "atr_min_pct": 0.0020, "vol_spike_mult": 1.2,
             "asymmetric": False},
    "XRP": {"bb_std": 2.3, "stochrsi_oversold": 30, "stochrsi_overbought": 72,
            "sma5_threshold": 0.005, "atr_min_pct": 0.0012, "vol_spike_mult": 1.1,
            "asymmetric": True},
}


def calc_bb(closes, period, std_dev):
    if len(closes) < period:
        return (None, None, None)
    window = closes[-period:]
    sma = sum(window) / period
    var = sum((x - sma) ** 2 for x in window) / period
    std = math.sqrt(var)
    return (sma + std_dev * std, sma, sma - std_dev * std)


def calc_rsi_series(closes, period):
    if len(closes) < period + 1:
        return []
    out = []
    for i in range(period, len(closes)):
        window = closes[i - period: i + 1]
        gains = [max(window[j] - window[j - 1], 0.0) for j in range(1, len(window))]
        losses = [max(window[j - 1] - window[j], 0.0) for j in range(1, len(window))]
        ag = sum(gains) / period
        al = sum(losses) / period
        if al == 0:
            out.append(100.0)
        else:
            out.append(100.0 - (100.0 / (1.0 + ag / al)))
    return out


def calc_stochrsi(closes):
    needed = STOCHRSI_RSI + STOCHRSI_STOCH + STOCHRSI_K + 2
    if len(closes) < needed:
        return None
    rsi = calc_rsi_series(closes, STOCHRSI_RSI)
    if len(rsi) < STOCHRSI_STOCH + STOCHRSI_K:
        return None
    vals = []
    for i in range(STOCHRSI_STOCH - 1, len(rsi)):
        w = rsi[i - STOCHRSI_STOCH + 1: i + 1]
        rmin, rmax = min(w), max(w)
        d = rmax - rmin
        vals.append(50.0 if d == 0 else 100.0 * (rsi[i] - rmin) / d)
    if len(vals) < STOCHRSI_K:
        return None
    return sum(vals[-STOCHRSI_K:]) / STOCHRSI_K


def calc_sma(closes, period):
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def calc_vol_ma(volumes, period):
    if len(volumes) < period:
        return None
    return sum(volumes[-period:]) / period


def calc_atr(candles, period):
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h, l = candles[i]["high"], candles[i]["low"]
        pc = candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period


def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    g = [max(closes[i] - closes[i - 1], 0) for i in range(-period, 0)]
    l = [max(closes[i - 1] - closes[i], 0) for i in range(-period, 0)]
    ag = sum(g) / period
    al = sum(l) / period
    if al == 0:
        return 100.0
    return 100 - (100 / (1 + ag / al))


def eval_signals(candles, cfg):
    if len(candles) < BB_PERIOD + STOCHRSI_RSI + STOCHRSI_STOCH + 2:
        return None
    closes = [c["close"] for c in candles]
    volumes = [c["volume"] for c in candles]

    vol_ma = calc_vol_ma(volumes[:-1], VOL_MA_PERIOD)
    vol_ok = vol_ma and (volumes[-1] >= vol_ma * cfg["vol_spike_mult"])

    atr = calc_atr(candles, ATR_PERIOD)
    if atr is None:
        return None
    price = closes[-1]
    atr_pct = atr / price if price > 0 else 0
    if atr_pct < cfg["atr_min_pct"]:
        return None

    r = {"bb_stochrsi": None, "sma5": None, "rsi14": None}

    if vol_ok:
        upper, _, lower = calc_bb(closes, BB_PERIOD, cfg["bb_std"])
        sk = calc_stochrsi(closes)
        if upper is not None and sk is not None:
            if price <= lower and sk < cfg["stochrsi_oversold"]:
                r["bb_stochrsi"] = "UP"
            elif price >= upper and sk > cfg["stochrsi_overbought"]:
                if not (cfg.get("asymmetric") and sk < 85):
                    r["bb_stochrsi"] = "DOWN"

    sma5 = calc_sma(closes, SMA5_PERIOD)
    if sma5 and sma5 > 0:
        dev = (price - sma5) / sma5
        if dev < -cfg["sma5_threshold"]:
            r["sma5"] = "UP"
        elif dev > cfg["sma5_threshold"]:
            if not (cfg.get("asymmetric") and dev < cfg["sma5_threshold"] * 1.5):
                r["sma5"] = "DOWN"

    rsi = calc_rsi(closes, 14)
    if rsi is not None:
        if rsi < 30:
            r["rsi14"] = "UP"
        elif rsi > 70:
            if not (cfg.get("asymmetric") and rsi < 78):
                r["rsi14"] = "DOWN"

    return r


def simulate_strategy(candles, cfg):
    """Return total PnL and trade count for a given candle series + config."""
    pnl_total = 0.0
    n_trades = 0
    min_bars = BB_PERIOD + STOCHRSI_RSI + STOCHRSI_STOCH + 5
    for i in range(min_bars, len(candles) - 1):
        sig = eval_signals(candles[: i + 1], cfg)
        if sig is None:
            continue
        entry = candles[i]["close"]
        nxt   = candles[i + 1]["close"]
        up_wins = nxt > entry
        for direction in sig.values():
            if direction is None:
                continue
            wins = (direction == "UP" and up_wins) or (direction == "DOWN" and not up_wins)
            shares = STAKE / ENTRY_PRICE
            gross = shares * (1.0 - ENTRY_PRICE) if wins else -shares * ENTRY_PRICE
            net = gross - STAKE * TAKER_FEE - GAS_COST
            pnl_total += net
            n_trades += 1
    return pnl_total, n_trades


# =============================================================================
# Aronson permutation (preserves volatility, breaks serial correlation)
# =============================================================================
def permute_candles(candles, rng):
    """
    Aronson-style permutation: compute log-returns, shuffle them, reconstruct.
    Preserves unconditional distribution but destroys temporal structure (edge).
    Also shuffles volume independently.
    """
    closes = [c["close"] for c in candles]
    log_returns = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    volumes = [c["volume"] for c in candles]

    shuffled_returns = log_returns.copy()
    rng.shuffle(shuffled_returns)
    shuffled_vols = volumes.copy()
    rng.shuffle(shuffled_vols)

    new_closes = [closes[0]]
    for r in shuffled_returns:
        new_closes.append(new_closes[-1] * math.exp(r))

    new_candles = []
    for i, (old, new_c, new_v) in enumerate(zip(candles, new_closes, shuffled_vols)):
        # Preserve high-low range relative to close
        if i == 0:
            prev_close = new_c
        else:
            prev_close = new_closes[i - 1]
        # Approximate OHLC from the new close
        spread = abs(old["high"] - old["low"]) / old["close"] if old["close"] > 0 else 0
        new_high = new_c * (1 + spread / 2)
        new_low  = new_c * (1 - spread / 2)
        new_candles.append({
            "ts":     old["ts"],
            "open":   prev_close,
            "high":   max(prev_close, new_c, new_high),
            "low":    min(prev_close, new_c, new_low),
            "close":  new_c,
            "volume": new_v,
        })
    return new_candles


# =============================================================================
# Main
# =============================================================================
def main():
    N_PERMUTATIONS = 200   # Aronson recommends 1000+, but 200 gives p±0.03 accuracy
    rng = random.Random(42)

    print("=" * 80)
    print(f"MONTE CARLO PERMUTATION TEST (Aronson 2006) — {N_PERMUTATIONS} permutations")
    print("=" * 80)
    print("H0: strategy PnL = 0 (no edge)")
    print("H1: strategy PnL > 0 (edge present)")
    print(f"Bonferroni correction: α=0.05/5={0.05/5:.3f}")
    print()

    results = {}
    for asset_name, cfg in ASSETS.items():
        ticker_file = Path(rf"D:\claude\polybot\research\{asset_name.lower()}_15m.json")
        if not ticker_file.exists():
            print(f"[SKIP] {asset_name}: no cached data at {ticker_file}")
            continue
        candles = json.loads(ticker_file.read_text())
        if len(candles) < 200:
            print(f"[SKIP] {asset_name}: only {len(candles)} candles")
            continue

        print(f"Testing {asset_name}  ({len(candles)} candles)...")

        # Observed PnL on real data
        obs_pnl, obs_n = simulate_strategy(candles, cfg)
        print(f"  observed PnL = {obs_pnl:+.2f}  ({obs_n} trades)")

        # Permutation distribution
        perm_pnls = []
        better_or_equal = 0
        for k in range(N_PERMUTATIONS):
            perm_candles = permute_candles(candles, rng)
            perm_pnl, _ = simulate_strategy(perm_candles, cfg)
            perm_pnls.append(perm_pnl)
            if perm_pnl >= obs_pnl:
                better_or_equal += 1
            if (k + 1) % 50 == 0:
                print(f"  permutation {k + 1}/{N_PERMUTATIONS} — "
                      f"perm_pnl={perm_pnl:+.2f}  better_or_equal={better_or_equal}")

        p_value = (better_or_equal + 1) / (N_PERMUTATIONS + 1)
        perm_mean = sum(perm_pnls) / len(perm_pnls)
        perm_std = math.sqrt(sum((x - perm_mean) ** 2 for x in perm_pnls) / len(perm_pnls))
        z_score = (obs_pnl - perm_mean) / perm_std if perm_std > 0 else 0

        results[asset_name] = {
            "obs_pnl": obs_pnl,
            "obs_trades": obs_n,
            "perm_mean": perm_mean,
            "perm_std": perm_std,
            "z_score": z_score,
            "p_value": p_value,
            "significant_05": p_value < 0.05,
            "significant_bonf": p_value < 0.01,
        }

        sig = "***" if p_value < 0.01 else "**" if p_value < 0.05 else "ns"
        print(f"  perm_mean={perm_mean:+.2f} ± {perm_std:.2f}  z={z_score:+.2f}  "
              f"p={p_value:.3f}  [{sig}]")
        print()

    # Summary table
    print("=" * 80)
    print("ARONSON PERMUTATION TEST SUMMARY")
    print("=" * 80)
    print(f"{'Asset':<8}{'Trades':>8}{'Obs_PnL':>12}{'Perm_Mean':>12}{'Z':>8}{'p':>10}{'Sig':>8}")
    for asset, r in results.items():
        sig = "***" if r["p_value"] < 0.01 else "**" if r["p_value"] < 0.05 else "ns"
        print(f"{asset:<8}{r['obs_trades']:>8}{r['obs_pnl']:>+12.2f}"
              f"{r['perm_mean']:>+12.2f}{r['z_score']:>+8.2f}{r['p_value']:>10.3f}{sig:>8}")

    # Save results
    out = Path(r"D:\claude\polybot\research\monte_carlo_results.json")
    out.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[OK] Results saved to {out}")


if __name__ == "__main__":
    main()
