#!/usr/bin/env python
"""
ARONSON MONTE CARLO PERMUTATION TEST (vectorized)
=================================================

H0: strategy PnL = 0 (no edge)
H1: strategy PnL > 0 (edge present)

Method (Aronson 2006):
  1. Compute observed strategy PnL on real prices
  2. Permute log-returns (preserves volatility, breaks serial structure)
  3. Re-run strategy on permuted prices
  4. Repeat N times
  5. p_value = (#perms with PnL ≥ observed + 1) / (N + 1)

Strategies tested per asset: best_signal (highest observed PnL).
Permutations: 200 (gives p ± 0.03 accuracy).
Bonferroni: α = 0.05 / 5 = 0.01 for 5-asset family.
"""
import sys, json, math, random
from pathlib import Path
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

ASSETS = {
    "BTC":  dict(bb_std=2.25, sros=30, srob=70, sma5_th=0.004, atr_min=0.0008, vol_mult=1.10, asym=False),
    "ETH":  dict(bb_std=2.25, sros=30, srob=70, sma5_th=0.004, atr_min=0.0010, vol_mult=1.10, asym=False),
    "SOL":  dict(bb_std=2.30, sros=28, srob=72, sma5_th=0.005, atr_min=0.0015, vol_mult=1.15, asym=False),
    "DOGE": dict(bb_std=2.80, sros=25, srob=75, sma5_th=0.007, atr_min=0.0020, vol_mult=1.20, asym=False),
    "XRP":  dict(bb_std=2.30, sros=30, srob=72, sma5_th=0.005, atr_min=0.0012, vol_mult=1.10, asym=True),
}

BB_PERIOD     = 20
STOCHRSI_PER  = 14
STOCHRSI_STO  = 14
STOCHRSI_K    = 3
SMA5_PERIOD   = 5
ATR_PERIOD    = 14
VOL_MA_PERIOD = 20
TAKER_FEE     = 0.020
GAS_COST      = 0.02
ENTRY_PRICE   = 0.50
STAKE         = 5.0

N_PERMUTATIONS = 200


def rolling_sma(x, period):
    csum = np.cumsum(x)
    csum[period:] = csum[period:] - csum[:-period]
    out = np.full_like(x, np.nan, dtype=float)
    out[period - 1:] = csum[period - 1:] / period
    return out


def rolling_std(x, period):
    n = len(x)
    out = np.full(n, np.nan)
    for i in range(period - 1, n):
        out[i] = x[i - period + 1: i + 1].std()
    return out


def compute_rsi(closes, period=14):
    n = len(closes)
    out = np.full(n, np.nan)
    deltas = np.diff(closes, prepend=closes[0])
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    for i in range(period, n):
        ag = gains[i - period + 1: i + 1].mean()
        al = losses[i - period + 1: i + 1].mean()
        out[i] = 100.0 if al == 0 else 100.0 - (100.0 / (1.0 + ag / al))
    return out


def compute_stochrsi_k(rsi, stoch_period=14, k_period=3):
    n = len(rsi)
    stoch = np.full(n, np.nan)
    for i in range(stoch_period - 1, n):
        w = rsi[i - stoch_period + 1: i + 1]
        if np.isnan(w).all():
            continue
        rmin, rmax = np.nanmin(w), np.nanmax(w)
        d = rmax - rmin
        stoch[i] = 50.0 if d == 0 else 100.0 * (rsi[i] - rmin) / d
    k_out = np.full(n, np.nan)
    for i in range(k_period - 1, n):
        w = stoch[i - k_period + 1: i + 1]
        if not np.isnan(w).any():
            k_out[i] = w.mean()
    return k_out


def compute_atr(highs, lows, closes, period=14):
    n = len(closes)
    tr = np.zeros(n)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    out = np.full(n, np.nan)
    for i in range(period, n):
        out[i] = tr[i - period + 1: i + 1].mean()
    return out


def simulate(closes, highs, lows, volumes, cfg):
    """Returns total PnL aggregating all signals (bb_stochrsi, sma5, rsi14, dual_tf)."""
    n = len(closes)
    sma20 = rolling_sma(closes, BB_PERIOD)
    std20 = rolling_std(closes, BB_PERIOD)
    upper = sma20 + cfg["bb_std"] * std20
    lower = sma20 - cfg["bb_std"] * std20

    rsi = compute_rsi(closes, STOCHRSI_PER)
    stoch_k = compute_stochrsi_k(rsi, STOCHRSI_STO, STOCHRSI_K)

    sma5 = rolling_sma(closes, SMA5_PERIOD)
    dev5 = (closes - sma5) / np.where(sma5 > 0, sma5, 1)

    atr = compute_atr(highs, lows, closes, ATR_PERIOD)
    atr_pct = atr / np.where(closes > 0, closes, 1)

    vol_ma = rolling_sma(volumes, VOL_MA_PERIOD)
    vol_ratio = volumes / np.where(vol_ma > 0, vol_ma, 1)

    next_up = np.empty(n, dtype=bool)
    next_up[:-1] = closes[1:] > closes[:-1]
    next_up[-1] = False

    pnl_total = 0.0
    n_trades = 0
    min_bar = BB_PERIOD + STOCHRSI_PER + STOCHRSI_STO + 5
    for i in range(min_bar, n - 1):
        if np.isnan(atr_pct[i]) or atr_pct[i] < cfg["atr_min"]:
            continue

        vol_ok = vol_ratio[i] >= cfg["vol_mult"]
        bb_sig = None
        if vol_ok and not np.isnan(upper[i]) and not np.isnan(stoch_k[i]):
            if closes[i] <= lower[i] and stoch_k[i] < cfg["sros"]:
                bb_sig = "UP"
            elif closes[i] >= upper[i] and stoch_k[i] > cfg["srob"]:
                if not (cfg["asym"] and stoch_k[i] < 85):
                    bb_sig = "DOWN"

        sma_sig = None
        if not np.isnan(dev5[i]):
            if dev5[i] < -cfg["sma5_th"]:
                sma_sig = "UP"
            elif dev5[i] > cfg["sma5_th"]:
                if not (cfg["asym"] and dev5[i] < cfg["sma5_th"] * 1.5):
                    sma_sig = "DOWN"

        rsi_sig = None
        if not np.isnan(rsi[i]):
            if rsi[i] < 30:
                rsi_sig = "UP"
            elif rsi[i] > 70:
                if not (cfg["asym"] and rsi[i] < 78):
                    rsi_sig = "DOWN"

        up_wins = next_up[i]

        for direction in (bb_sig, sma_sig, rsi_sig):
            if direction is None:
                continue
            wins = (direction == "UP" and up_wins) or (direction == "DOWN" and not up_wins)
            shares = STAKE / ENTRY_PRICE
            gross = shares * (1.0 - ENTRY_PRICE) if wins else -shares * ENTRY_PRICE
            net = gross - STAKE * TAKER_FEE - GAS_COST
            pnl_total += net
            n_trades += 1

        if bb_sig and sma_sig and bb_sig == sma_sig:
            wins = (bb_sig == "UP" and up_wins) or (bb_sig == "DOWN" and not up_wins)
            shares = (STAKE * 3) / ENTRY_PRICE
            gross = shares * (1.0 - ENTRY_PRICE) if wins else -shares * ENTRY_PRICE
            net = gross - (STAKE * 3) * TAKER_FEE - GAS_COST
            pnl_total += net
            n_trades += 1

    return pnl_total, n_trades


def permute(closes, highs, lows, volumes, rng):
    """Aronson permutation: shuffle log-returns, reconstruct prices."""
    log_returns = np.diff(np.log(closes))
    rng.shuffle(log_returns)
    new_closes = np.empty_like(closes)
    new_closes[0] = closes[0]
    new_closes[1:] = closes[0] * np.exp(np.cumsum(log_returns))

    # Preserve high-low spread relative to close
    spreads = (highs - lows) / np.where(closes > 0, closes, 1)
    new_highs = new_closes * (1 + spreads / 2)
    new_lows  = new_closes * (1 - spreads / 2)

    # Shuffle volumes independently
    new_volumes = volumes.copy()
    rng.shuffle(new_volumes)

    return new_closes, new_highs, new_lows, new_volumes


def main():
    print("=" * 80, flush=True)
    print(f"ARONSON MONTE CARLO PERMUTATION TEST — {N_PERMUTATIONS} permutations", flush=True)
    print("=" * 80, flush=True)
    print("H0: PnL = 0  vs  H1: PnL > 0", flush=True)
    print(f"Bonferroni α = 0.05/5 = 0.010 (family of 5 assets)", flush=True)
    print()

    rng = np.random.default_rng(42)
    results = {}

    for asset, cfg in ASSETS.items():
        cache = Path(rf"D:\claude\polybot\research\{asset.lower()}_15m.json")
        if not cache.exists():
            print(f"[SKIP] {asset}: no cache", flush=True)
            continue
        rows = json.loads(cache.read_text())
        if len(rows) < 200:
            print(f"[SKIP] {asset}: only {len(rows)} candles", flush=True)
            continue

        arr = np.array([[r["ts"], r["open"], r["high"], r["low"], r["close"], r["volume"]] for r in rows])
        closes = arr[:, 4]
        highs  = arr[:, 2]
        lows   = arr[:, 3]
        vols   = arr[:, 5]

        print(f"[{asset}] {len(closes)} candles", flush=True)
        obs_pnl, obs_n = simulate(closes, highs, lows, vols, cfg)
        print(f"  observed PnL = {obs_pnl:+.2f}  ({obs_n} trades)", flush=True)

        perm_pnls = []
        ge = 0
        for k in range(N_PERMUTATIONS):
            pc, ph, pl, pv = permute(closes, highs, lows, vols, rng)
            ppnl, _ = simulate(pc, ph, pl, pv, cfg)
            perm_pnls.append(ppnl)
            if ppnl >= obs_pnl:
                ge += 1
            if (k + 1) % 25 == 0:
                print(f"  {k + 1}/{N_PERMUTATIONS} done — last_perm={ppnl:+.0f}  ge={ge}", flush=True)

        p_value = (ge + 1) / (N_PERMUTATIONS + 1)
        pmean = sum(perm_pnls) / len(perm_pnls)
        pstd = math.sqrt(sum((x - pmean) ** 2 for x in perm_pnls) / len(perm_pnls))
        z = (obs_pnl - pmean) / pstd if pstd > 0 else 0

        sig = "***" if p_value < 0.01 else "**" if p_value < 0.05 else "ns"
        print(f"  perm_mean={pmean:+.2f} ± {pstd:.2f}  z={z:+.2f}  p={p_value:.3f}  [{sig}]", flush=True)
        print()

        results[asset] = dict(
            obs_pnl=obs_pnl, obs_trades=obs_n, perm_mean=pmean, perm_std=pstd,
            z_score=z, p_value=p_value,
            sig_05=p_value < 0.05, sig_bonf=p_value < 0.01
        )

    print("=" * 80, flush=True)
    print("SUMMARY", flush=True)
    print("=" * 80, flush=True)
    print(f"{'Asset':<8}{'Trades':>8}{'Obs_PnL':>12}{'Perm_Mean':>12}{'PermStd':>11}{'Z':>8}{'p':>8}{'Sig':>6}", flush=True)
    for a, r in results.items():
        sig = "***" if r["p_value"] < 0.01 else "**" if r["p_value"] < 0.05 else "ns"
        print(f"{a:<8}{r['obs_trades']:>8}{r['obs_pnl']:>+12.2f}{r['perm_mean']:>+12.2f}"
              f"{r['perm_std']:>11.2f}{r['z_score']:>+8.2f}{r['p_value']:>8.3f}{sig:>6}", flush=True)

    out = Path(r"D:\claude\polybot\research\monte_carlo_results.json")
    out.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[OK] Saved to {out}", flush=True)


if __name__ == "__main__":
    main()
