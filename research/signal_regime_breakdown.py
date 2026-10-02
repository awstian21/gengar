"""Regime breakdown of AutoBTC's BB+StochRSI signal.

Question: Is OPT-01 PAPER LOCK (which papers BB+StochRSI when ATR_pct < 0.002)
justified by backtest? Compare WR in quiet vs non-quiet regimes.
"""
import pandas as pd
import numpy as np
import re

OHLCV_PATH = "D:/claude/polybot/research/btc_ohlcv_15m.parquet"
MARKETS_PATH = "D:/claude/polybot/research/resolved_markets.parquet"


def parse_outcome(p):
    if p is None or len(p) < 2:
        return None
    try:
        a, b = float(p[0]), float(p[1])
        if a > 0.9 and b < 0.1:
            return "YES"
        if b > 0.9 and a < 0.1:
            return "NO"
    except Exception:
        pass
    return None


def signal_bb_stochrsi(row):
    bb_l = row.get("bb_lower")
    bb_u = row.get("bb_upper")
    close = row.get("close")
    stoch = row.get("stochrsi_k")
    if any(pd.isna(x) for x in [bb_l, bb_u, close, stoch]):
        return None
    if close <= bb_l and stoch < 20:
        return "YES"
    if close >= bb_u and stoch > 80:
        return "NO"
    return None


def signal_rsi(row):
    rsi = row.get("rsi14")
    if pd.isna(rsi):
        return None
    if rsi < 30: return "YES"
    if rsi > 70: return "NO"
    return None


def wilson_ci(wins, n):
    if n == 0:
        return (0, 0)
    p = wins / n
    z = 1.96
    denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    margin = z * np.sqrt(p*(1-p)/n + z*z/(4*n*n)) / denom
    return (max(0, centre-margin)*100, min(1, centre+margin)*100)


def main():
    ohlcv = pd.read_parquet(OHLCV_PATH)
    ohlcv["ts"] = pd.to_datetime(ohlcv["ts"], utc=True)
    ohlcv = ohlcv.set_index("ts").sort_index()

    rm = pd.read_parquet(MARKETS_PATH)
    btc = rm[rm["slug"].str.match(r'^btc-updown-(5m|15m)-\d+$', na=False)].copy()
    btc["start_ts_int"] = btc["slug"].str.extract(r'-(\d+)$').astype(float)
    btc["start_ts"] = pd.to_datetime(btc["start_ts_int"], unit='s', utc=True)
    btc["window_min"] = btc["slug"].str.extract(r'-(5m|15m)-').iloc[:,0].map({"5m":5,"15m":15})
    btc = btc[(btc["start_ts"] >= ohlcv.index[0]) & (btc["start_ts"] <= ohlcv.index[-1])]

    # ATR pct threshold for quiet
    QUIET_THRESHOLD = 0.002
    # Vol_ratio threshold for "vol_ok"
    VOL_OK_THRESHOLD = 0.75
    VOL_QUIET_THRESHOLD = 0.70

    results = []
    for _, row in btc.iterrows():
        candle_ts = row["start_ts"].floor("15min") - pd.Timedelta(minutes=15)
        if candle_ts not in ohlcv.index:
            continue
        candle = ohlcv.loc[candle_ts]

        atr_pct = candle.get("atr14", np.nan) / candle.get("close", np.nan) if pd.notna(candle.get("atr14")) and pd.notna(candle.get("close")) and candle["close"] > 0 else np.nan
        vol_ratio = candle.get("vol_ratio", np.nan)
        is_quiet = pd.notna(atr_pct) and atr_pct < QUIET_THRESHOLD
        vol_threshold = VOL_QUIET_THRESHOLD if is_quiet else VOL_OK_THRESHOLD
        vol_ok = pd.notna(vol_ratio) and vol_ratio >= vol_threshold

        sig_bb = signal_bb_stochrsi(candle)
        sig_rsi = signal_rsi(candle)

        outcome = parse_outcome(row["parsed_prices"])
        if outcome is None:
            continue

        if sig_bb is not None:
            results.append({
                "ts": row["start_ts"],
                "signal_type": "BB_STOCHRSI",
                "signal": sig_bb,
                "outcome": outcome,
                "win": sig_bb == outcome,
                "atr_pct": atr_pct,
                "vol_ratio": vol_ratio,
                "is_quiet": is_quiet,
                "vol_ok": vol_ok,
                "window": row["window_min"],
            })
        if sig_rsi is not None:
            results.append({
                "ts": row["start_ts"],
                "signal_type": "RSI_EXTREME",
                "signal": sig_rsi,
                "outcome": outcome,
                "win": sig_rsi == outcome,
                "atr_pct": atr_pct,
                "vol_ratio": vol_ratio,
                "is_quiet": is_quiet,
                "vol_ok": vol_ok,
                "window": row["window_min"],
            })

    df = pd.DataFrame(results)
    print(f"Total signals: {len(df)}")

    print("\n" + "=" * 80)
    print("REGIME BREAKDOWN — by signal type x quiet/active x vol_ok")
    print("=" * 80)

    for sig_type in df["signal_type"].unique():
        sub = df[df["signal_type"] == sig_type]
        n = len(sub)
        wr = sub["win"].mean() * 100
        wlo, whi = wilson_ci(int(sub["win"].sum()), n)
        print(f"\n{sig_type}  (overall N={n}  WR={wr:.2f}%  Wilson95=[{wlo:.2f},{whi:.2f}])")
        print(f"  {'subset':<35}{'N':>7}{'WR%':>8}{'Wilson lo':>11}{'Wilson hi':>11}")
        for is_q in [False, True]:
            for vo in [False, True]:
                ssub = sub[(sub["is_quiet"] == is_q) & (sub["vol_ok"] == vo)]
                n2 = len(ssub)
                if n2 < 30:
                    continue
                wr2 = ssub["win"].mean() * 100
                wlo2, whi2 = wilson_ci(int(ssub["win"].sum()), n2)
                regime = "active" if not is_q else "quiet"
                vol_lbl = "vol_ok" if vo else "vol_low"
                lbl = f"{regime}  +  {vol_lbl}"
                print(f"  {lbl:<35}{n2:>7}{wr2:>8.2f}{wlo2:>11.2f}{whi2:>11.2f}")

    # Especialmente: Quiet+VolOK vs Active+VolOK for BB+StochRSI
    print("\n" + "=" * 80)
    print("OPT-01 PAPER LOCK ANALYSIS")
    print("=" * 80)
    sub = df[(df["signal_type"] == "BB_STOCHRSI")]
    quiet_paper = sub[sub["is_quiet"] == True]
    active_live = sub[sub["is_quiet"] == False]
    print(f"\nBB+StochRSI signals during QUIET regime (currently PAPER-locked):")
    if len(quiet_paper) >= 30:
        wr = quiet_paper["win"].mean() * 100
        wlo, whi = wilson_ci(int(quiet_paper["win"].sum()), len(quiet_paper))
        print(f"  N={len(quiet_paper)}  WR={wr:.2f}%  Wilson95=[{wlo:.2f},{whi:.2f}]")
        if wr > 50.5:
            print(f"  → OPT-01 PAPER LOCK is COSTING us edge. Consider unlocking.")
        else:
            print(f"  → OPT-01 PAPER LOCK is JUSTIFIED.")
    else:
        print(f"  Insufficient N ({len(quiet_paper)})")

    print(f"\nBB+StochRSI signals during ACTIVE regime (currently LIVE):")
    if len(active_live) >= 30:
        wr = active_live["win"].mean() * 100
        wlo, whi = wilson_ci(int(active_live["win"].sum()), len(active_live))
        print(f"  N={len(active_live)}  WR={wr:.2f}%  Wilson95=[{wlo:.2f},{whi:.2f}]")

    # By 5m vs 15m
    print("\nBy window:")
    for w in [5, 15]:
        sub = df[(df["window"] == w) & (df["signal_type"] == "BB_STOCHRSI")]
        n = len(sub)
        if n < 30: continue
        wr = sub["win"].mean() * 100
        wlo, whi = wilson_ci(int(sub["win"].sum()), n)
        print(f"  BB+StochRSI {w}min: N={n}  WR={wr:.2f}%  Wilson95=[{wlo:.2f},{whi:.2f}]")


if __name__ == "__main__":
    main()
