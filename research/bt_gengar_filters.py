"""
Gengar Filter Backtest — bt_gengar_filters.py
Tests 4 signal filters against SOL/ETH/XRP baselines (v1.8/v1.5/v1.7).

Key design:
- _pos is saved BEFORE reset_index so it reflects position in df_full
- VP/MS computed only at signal indices, not every row
- Safe boundary handling in VP expansion loop
"""
import sys
import io
import json
import warnings
import numpy as np
import pandas as pd
from pathlib import Path

warnings.filterwarnings("ignore")

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

WIN_PNL = 7.84
LOSS_PNL = -8.00
BINS = 50
VP_WINDOW = 200
MS_TRAILING = 50
VWAP_WINDOW = 96

DATA_DIR = Path("D:/claude/polybot/research")
REPORT_PATH = DATA_DIR / "gengar_filters_report.txt"
RESULTS_PATH = DATA_DIR / "gengar_filters_results.json"

STRATEGIES = {
    "SOL": {
        "version": "v1.8",
        "OS": 35, "OB": 65, "VOL": 1.05,
        "RSI_UP_MAX": 50, "RSI_DN_MIN": 50,
        "EXCL_HOURS": [23, 8, 0, 15, 16, 14],
        "EXCL_DAYS": [0, 1],
        "parquet": DATA_DIR / "sol_ohlcv_15m.parquet",
    },
    "ETH": {
        "version": "v1.5",
        "OS": 35, "OB": 65, "VOL": 1.05,
        "RSI_UP_MAX": 50, "RSI_DN_MIN": 55,
        "EXCL_HOURS": [22, 1, 19, 3, 13, 16],
        "EXCL_DAYS": [1, 0],
        "parquet": DATA_DIR / "eth_ohlcv_15m.parquet",
    },
    "XRP": {
        "version": "v1.7",
        "OS": 25, "OB": 72, "VOL": 1.15,
        "RSI_UP_MAX": 40, "RSI_DN_MIN": 50,
        "EXCL_HOURS": [16, 13, 1, 14, 8, 15],
        "EXCL_DAYS": [6, 2],
        "parquet": DATA_DIR / "xrp_ohlcv_15m.parquet",
    },
}


# ─── Data ─────────────────────────────────────────────────────────────────────
def load_binance(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df[df["source"] == "binance"].copy()
    df = df.sort_values("ts").reset_index(drop=True)
    df["next_close"] = df["close"].shift(-1)
    return df


# ─── Baseline ─────────────────────────────────────────────────────────────────
def generate_signals(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    required = ["bb_pct", "stochrsi_k", "stochrsi_d", "rsi14", "vol_ratio",
                "hour_utc", "day_of_week", "next_close"]
    mask_valid = df[required].notna().all(axis=1)
    mask_hour = ~df["hour_utc"].isin(cfg["EXCL_HOURS"])
    mask_day = ~df["day_of_week"].isin(cfg["EXCL_DAYS"])
    mask_vol = df["vol_ratio"] >= cfg["VOL"]
    mask_up = (
        mask_valid & mask_hour & mask_day & mask_vol
        & (df["bb_pct"] < cfg["OS"] / 100)
        & (df["stochrsi_k"] < cfg["OS"])
        & (df["stochrsi_d"] < cfg["OS"])
        & (df["rsi14"] < cfg["RSI_UP_MAX"])
    )
    mask_dn = (
        mask_valid & mask_hour & mask_day & mask_vol
        & (df["bb_pct"] > cfg["OB"] / 100)
        & (df["stochrsi_k"] > cfg["OB"])
        & (df["stochrsi_d"] > cfg["OB"])
        & (df["rsi14"] > cfg["RSI_DN_MIN"])
    )
    ups = df[mask_up].copy(); ups["direction"] = "UP"
    ups["win"] = ups["next_close"] > ups["close"]
    dns = df[mask_dn].copy(); dns["direction"] = "DOWN"
    dns["win"] = dns["next_close"] < dns["close"]
    sigs = pd.concat([ups, dns]).sort_index()
    # _pos = actual integer loc in df_full — must be saved BEFORE reset_index
    sigs["_pos"] = sigs.index
    sigs = sigs.reset_index(drop=True)
    sigs["pnl"] = sigs["win"].map({True: WIN_PNL, False: LOSS_PNL})
    return sigs


def eval_signals(sigs: pd.DataFrame) -> dict:
    n = len(sigs)
    if n == 0:
        return {"n": 0, "wr": 0.0, "ev": 0.0, "total_pnl": 0.0}
    return {
        "n": n,
        "wr": round(sigs["win"].mean() * 100, 2),
        "ev": round(sigs["pnl"].mean(), 4),
        "total_pnl": round(sigs["pnl"].sum(), 2),
    }


# ─── Filter 1: Market Structure ───────────────────────────────────────────────
def _market_structure_at(highs_arr: np.ndarray, lows_arr: np.ndarray,
                          pos: int, trailing: int = 50, pivot_window: int = 5) -> str:
    start = max(0, pos - trailing + 1)
    h = highs_arr[start: pos + 1]
    l = lows_arr[start: pos + 1]
    roll_size = pivot_window * 2 + 1
    if len(h) < roll_size:
        return "RANGING"
    # Pure numpy rolling max/min
    nh = len(h)
    hp_idx, lp_idx = [], []
    for i in range(nh):
        lo_w = max(0, i - pivot_window)
        hi_w = min(nh - 1, i + pivot_window)
        if h[i] == h[lo_w: hi_w + 1].max():
            hp_idx.append(i)
        if l[i] == l[lo_w: hi_w + 1].min():
            lp_idx.append(i)
    if len(hp_idx) < 2 or len(lp_idx) < 2:
        return "RANGING"
    p_highs = h[hp_idx[-2:]]
    p_lows  = l[lp_idx[-2:]]
    hh = p_highs[1] > p_highs[0]; lh = p_highs[1] < p_highs[0]
    hl = p_lows[1]  > p_lows[0];  ll = p_lows[1]  < p_lows[0]
    if hh and hl: return "BULLISH"
    if lh and ll: return "BEARISH"
    return "RANGING"


def apply_filter_market_structure(df_full: pd.DataFrame, signals: pd.DataFrame,
                                   pivot_window: int = 5) -> pd.DataFrame:
    highs_arr = df_full["high"].values
    lows_arr  = df_full["low"].values
    structures = [
        _market_structure_at(highs_arr, lows_arr, int(pos), pivot_window=pivot_window)
        for pos in signals["_pos"].values
    ]
    sig = signals.copy()
    sig["mkt_structure"] = structures
    mask_up = (sig["direction"] == "UP")  & (sig["mkt_structure"] != "BEARISH")
    mask_dn = (sig["direction"] == "DOWN") & (sig["mkt_structure"] != "BULLISH")
    return sig[mask_up | mask_dn].reset_index(drop=True)


# ─── Filter 2: Volume Profile ─────────────────────────────────────────────────
def _vp_at(closes_arr: np.ndarray, vols_arr: np.ndarray, pos: int) -> tuple:
    start = max(0, pos - VP_WINDOW + 1)
    c = closes_arr[start: pos + 1]
    v = vols_arr[start: pos + 1]
    if len(c) < 2 or v.sum() == 0:
        return np.nan, np.nan
    hist, edges = np.histogram(c, bins=BINS, weights=v)
    poc_idx = int(np.argmax(hist))
    total = hist.sum(); target = total * 0.68
    cur_vol = hist[poc_idx]; lo, hi = poc_idx, poc_idx
    for _ in range(BINS):
        if cur_vol >= target:
            break
        below = hist[lo - 1] if lo > 0 else 0
        above = hist[hi + 1] if hi < BINS - 1 else 0
        if above >= below:
            if hi < BINS - 1:
                hi += 1; cur_vol += above
            else:
                lo -= 1; cur_vol += below
        else:
            if lo > 0:
                lo -= 1; cur_vol += below
            else:
                hi += 1; cur_vol += above
    vah = float(edges[min(hi + 1, len(edges) - 1)])
    val = float(edges[lo])
    return vah, val


def apply_filter_volume_profile(df_full: pd.DataFrame, signals: pd.DataFrame,
                                 threshold: float = 0.01) -> pd.DataFrame:
    closes_arr = df_full["close"].values
    vols_arr   = df_full["volume"].values
    vahs, vals = zip(*[_vp_at(closes_arr, vols_arr, int(pos)) for pos in signals["_pos"].values])
    sig = signals.copy()
    sig["vp_vah"] = np.array(vahs, dtype=float)
    sig["vp_val"] = np.array(vals, dtype=float)
    mask_up = (sig["direction"] == "UP")  & ((sig["close"] - sig["vp_val"]).abs() / sig["vp_val"].replace(0, np.nan) < threshold)
    mask_dn = (sig["direction"] == "DOWN") & ((sig["close"] - sig["vp_vah"]).abs() / sig["vp_vah"].replace(0, np.nan) < threshold)
    return sig[mask_up | mask_dn].reset_index(drop=True)


# ─── Filter 3: Candle Direction ───────────────────────────────────────────────
def apply_filter_candle_direction(signals: pd.DataFrame) -> pd.DataFrame:
    mask_up = (signals["direction"] == "UP")  & (signals["close"] > signals["open"])
    mask_dn = (signals["direction"] == "DOWN") & (signals["close"] < signals["open"])
    return signals[mask_up | mask_dn].reset_index(drop=True)


# ─── Filter 4: VWAP ───────────────────────────────────────────────────────────
def apply_filter_vwap(df_full: pd.DataFrame, signals: pd.DataFrame,
                       window: int = VWAP_WINDOW) -> pd.DataFrame:
    tp = (df_full["high"] + df_full["low"] + df_full["close"]) / 3
    vwap = (tp * df_full["volume"]).rolling(window).sum() / df_full["volume"].rolling(window).sum()
    vwap_vals = vwap.values
    sig = signals.copy()
    sig["vwap"] = vwap_vals[sig["_pos"].values]
    mask_up = (sig["direction"] == "UP")  & (sig["close"] < sig["vwap"])
    mask_dn = (sig["direction"] == "DOWN") & (sig["close"] > sig["vwap"])
    return sig[mask_up | mask_dn].reset_index(drop=True)


# ─── Combo applicator ─────────────────────────────────────────────────────────
def apply_combo(df_full: pd.DataFrame, signals: pd.DataFrame,
                filter_names: list, pivot_window: int = 5) -> pd.DataFrame:
    # Pre-cache expensive arrays
    closes_arr = df_full["close"].values
    vols_arr   = df_full["volume"].values
    highs_arr  = df_full["high"].values
    lows_arr   = df_full["low"].values
    tp = (df_full["high"] + df_full["low"] + df_full["close"]) / 3
    vwap = (tp * df_full["volume"]).rolling(VWAP_WINDOW).sum() / df_full["volume"].rolling(VWAP_WINDOW).sum()
    vwap_vals = vwap.values

    sig = signals.copy()
    for f in filter_names:
        if len(sig) == 0:
            break
        if f == "market_structure":
            structs = [
                _market_structure_at(highs_arr, lows_arr, int(pos), pivot_window=pivot_window)
                for pos in sig["_pos"].values
            ]
            sig["mkt_structure"] = structs
            mask_up = (sig["direction"] == "UP")  & (sig["mkt_structure"] != "BEARISH")
            mask_dn = (sig["direction"] == "DOWN") & (sig["mkt_structure"] != "BULLISH")
            sig = sig[mask_up | mask_dn].reset_index(drop=True)
        elif f == "volume_profile":
            if "vp_vah" not in sig.columns:
                vahs, vals = zip(*[_vp_at(closes_arr, vols_arr, int(pos)) for pos in sig["_pos"].values])
                sig["vp_vah"] = np.array(vahs, dtype=float)
                sig["vp_val"] = np.array(vals, dtype=float)
            mask_up = (sig["direction"] == "UP")  & ((sig["close"] - sig["vp_val"]).abs() / sig["vp_val"].replace(0, np.nan) < 0.01)
            mask_dn = (sig["direction"] == "DOWN") & ((sig["close"] - sig["vp_vah"]).abs() / sig["vp_vah"].replace(0, np.nan) < 0.01)
            sig = sig[mask_up | mask_dn].reset_index(drop=True)
        elif f == "candle_direction":
            mask_up = (sig["direction"] == "UP")  & (sig["close"] > sig["open"])
            mask_dn = (sig["direction"] == "DOWN") & (sig["close"] < sig["open"])
            sig = sig[mask_up | mask_dn].reset_index(drop=True)
        elif f == "vwap":
            if "vwap" not in sig.columns:
                sig["vwap"] = vwap_vals[sig["_pos"].values]
            mask_up = (sig["direction"] == "UP")  & (sig["close"] < sig["vwap"])
            mask_dn = (sig["direction"] == "DOWN") & (sig["close"] > sig["vwap"])
            sig = sig[mask_up | mask_dn].reset_index(drop=True)
    return sig


# ─── Main ─────────────────────────────────────────────────────────────────────
def run_backtest():
    all_results = {}
    report_lines = []

    report_lines += [
        "=" * 72,
        "GENGAR SIGNAL FILTER BACKTEST REPORT",
        "Date: 2026-04-13",
        "Simulation: stake=$8, fee=2%, WIN=+$7.84, LOSS=-$8.00",
        "Win condition: next 15m close beats entry close (direction-adjusted)",
        "Data: Binance rows only, 6-month 15m OHLCV",
        "=" * 72,
    ]

    for asset, cfg in STRATEGIES.items():
        print(f"\n{'='*60}", flush=True)
        print(f"Processing {asset} ({cfg['version']})...", flush=True)

        df_full = load_binance(cfg["parquet"])
        print(f"  Loaded {len(df_full)} Binance candles", flush=True)

        base_sigs = generate_signals(df_full, cfg)
        base_stats = eval_signals(base_sigs)
        print(f"  Baseline: n={base_stats['n']}, WR={base_stats['wr']}%, EV=${base_stats['ev']:.4f}", flush=True)

        asset_res = {
            "version": cfg["version"],
            "baseline": base_stats,
            "filters": {},
            "combinations": {},
            "best_combo": None,
            "best_combo_dwr": -99.0,
        }

        report_lines.append(f"\n{'─'*72}")
        report_lines.append(
            f"{asset} ({cfg['version']}) — BASELINE  n={base_stats['n']}  "
            f"WR={base_stats['wr']}%  EV=${base_stats['ev']:.4f}  "
            f"TotalPnL=${base_stats['total_pnl']:.2f}"
        )
        report_lines.append("")
        report_lines.append(f"{'Filter':<34} {'n':>6} {'WR%':>7} {'EV':>8} {'dWR':>7} {'dEV':>8}  Pass")
        report_lines.append("─" * 72)

        # Individual filters
        filter_specs = [
            ("F1_MarketStructure_pw3",  "market_structure",  {"pivot_window": 3}),
            ("F1_MarketStructure_pw5",  "market_structure",  {"pivot_window": 5}),
            ("F1_MarketStructure_pw7",  "market_structure",  {"pivot_window": 7}),
            ("F2_VolumeProfile_1pct",   "volume_profile",    {"threshold": 0.01}),
            ("F2_VolumeProfile_0.5pct", "volume_profile",    {"threshold": 0.005}),
            ("F3_CandleDirection",      "candle_direction",  {}),
            ("F4_VWAP_96",              "vwap",              {}),
        ]

        for label, fname, fkwargs in filter_specs:
            print(f"  [{label}]", flush=True)
            try:
                if fname == "market_structure":
                    filtered = apply_filter_market_structure(df_full, base_sigs, **fkwargs)
                elif fname == "volume_profile":
                    filtered = apply_filter_volume_profile(df_full, base_sigs, **fkwargs)
                elif fname == "candle_direction":
                    filtered = apply_filter_candle_direction(base_sigs)
                elif fname == "vwap":
                    filtered = apply_filter_vwap(df_full, base_sigs)
                else:
                    continue

                stats = eval_signals(filtered)
                dwr = round(stats["wr"] - base_stats["wr"], 2)
                dev = round(stats["ev"] - base_stats["ev"], 4)
                passes_n = stats["n"] >= 15
                asset_res["filters"][label] = {**stats, "dwr": dwr, "dev": dev, "passes_n": passes_n}
                flag = "YES" if (passes_n and dwr >= 1.5) else ("ok" if (passes_n and dwr >= 0) else "no")
                report_lines.append(
                    f"{label:<34} {stats['n']:>6} {stats['wr']:>7.2f} {stats['ev']:>8.4f} "
                    f"{dwr:>+7.2f} {dev:>+8.4f}  {flag}"
                )
                print(f"    n={stats['n']}, WR={stats['wr']}%, dWR={dwr:+.2f}pp, EV=${stats['ev']:.4f}", flush=True)
            except Exception as e:
                import traceback
                traceback.print_exc()
                asset_res["filters"][label] = {"error": str(e)}

        # Combinations
        combos = [
            ("candle_direction+vwap",                    ["candle_direction", "vwap"],                     5),
            ("candle_direction+market_structure",        ["candle_direction", "market_structure"],          5),
            ("vwap+market_structure",                    ["vwap", "market_structure"],                      5),
            ("candle_direction+vwap+market_structure",   ["candle_direction", "vwap", "market_structure"],  5),
            ("candle_direction+volume_profile",          ["candle_direction", "volume_profile"],            5),
            ("vwap+volume_profile",                      ["vwap", "volume_profile"],                        5),
            ("candle_direction+vwap+volume_profile",     ["candle_direction", "vwap", "volume_profile"],    5),
        ]

        report_lines.append("")
        report_lines.append("  COMBINATIONS:")
        report_lines.append(
            f"  {'Combo':<44} {'n':>6} {'WR%':>7} {'EV':>8} {'dWR':>7} {'dEV':>8}  Pass"
        )
        report_lines.append("  " + "─" * 70)

        for combo_key, filter_names, pw in combos:
            print(f"  [COMBO {combo_key}]", flush=True)
            try:
                filtered = apply_combo(df_full, base_sigs, filter_names, pivot_window=pw)
                stats = eval_signals(filtered)
                dwr = round(stats["wr"] - base_stats["wr"], 2)
                dev = round(stats["ev"] - base_stats["ev"], 4)
                passes_n = stats["n"] >= 30
                asset_res["combinations"][combo_key] = {
                    **stats, "dwr": dwr, "dev": dev, "passes_n": passes_n, "filters": filter_names
                }
                flag = "YES" if (passes_n and dwr >= 1.5) else ("ok" if (passes_n and dwr >= 0) else "no")
                report_lines.append(
                    f"  {combo_key:<44} {stats['n']:>6} {stats['wr']:>7.2f} {stats['ev']:>8.4f} "
                    f"{dwr:>+7.2f} {dev:>+8.4f}  {flag}"
                )
                print(f"    n={stats['n']}, WR={stats['wr']}%, dWR={dwr:+.2f}pp", flush=True)
                if passes_n and dwr > asset_res["best_combo_dwr"]:
                    asset_res["best_combo_dwr"] = dwr
                    asset_res["best_combo"] = combo_key
            except Exception as e:
                import traceback
                traceback.print_exc()
                asset_res["combinations"][combo_key] = {"error": str(e)}

        all_results[asset] = asset_res

    # ── Recommendations ───────────────────────────────────────────────────────
    report_lines += ["", "=" * 72, "RECOMMENDATIONS (threshold: +1.5pp WR, n>=30 for combos / n>=15 for singles)", "=" * 72]

    for asset, res in all_results.items():
        base = res["baseline"]
        base_monthly_ev = base["ev"] * (base["n"] / 6.0)
        report_lines.append(
            f"\n{asset} ({res['version']}) — "
            f"Baseline WR={base['wr']}%, EV=${base['ev']:.4f}, ~${base_monthly_ev:.2f}/mo"
        )

        # Best single filter >= 1.5pp with n>=15
        singles = [
            (k, v) for k, v in res["filters"].items()
            if "error" not in v and v.get("n", 0) >= 15 and v.get("dwr", -99) >= 1.5
        ]
        singles.sort(key=lambda x: x[1]["dwr"], reverse=True)

        if singles:
            k, v = singles[0]
            monthly = v["ev"] * (v["n"] / 6.0)
            delta = monthly - base_monthly_ev
            report_lines.append(f"  RECOMMENDED FILTER: {k}")
            report_lines.append(
                f"    n={v['n']} | WR={v['wr']}% ({v['dwr']:+.2f}pp) | "
                f"EV=${v['ev']:.4f} ({v['dev']:+.4f})"
            )
            report_lines.append(
                f"    Monthly EV: ${monthly:.2f} vs baseline ${base_monthly_ev:.2f} | "
                f"delta ${delta:+.2f}/mo"
            )
        else:
            # Show best even if below threshold
            best_s = max(
                ((k, v) for k, v in res["filters"].items() if "error" not in v and v.get("n", 0) >= 15),
                key=lambda x: x[1].get("dwr", -99),
                default=(None, None),
            )
            if best_s[0]:
                report_lines.append(
                    f"  Best single filter (below threshold): {best_s[0]} | "
                    f"WR={best_s[1]['wr']}% ({best_s[1]['dwr']:+.2f}pp) | n={best_s[1]['n']}"
                )
            else:
                report_lines.append("  No single filter meets criteria.")

        # Best combo >= 1.5pp with n>=30
        bc = res.get("best_combo")
        bc_dwr = res.get("best_combo_dwr", -99.0)
        if bc and bc_dwr >= 1.5:
            bv = res["combinations"].get(bc, {})
            if "error" not in bv and bv.get("n", 0) >= 30:
                monthly = bv["ev"] * (bv["n"] / 6.0)
                delta = monthly - base_monthly_ev
                report_lines.append(f"  RECOMMENDED COMBO: {bc}")
                report_lines.append(
                    f"    n={bv['n']} | WR={bv['wr']}% ({bc_dwr:+.2f}pp) | "
                    f"EV=${bv['ev']:.4f} ({bv['dev']:+.4f})"
                )
                report_lines.append(
                    f"    Monthly EV: ${monthly:.2f} vs baseline ${base_monthly_ev:.2f} | "
                    f"delta ${delta:+.2f}/mo"
                )
        else:
            best_c = max(
                ((k, v) for k, v in res["combinations"].items() if "error" not in v and v.get("n", 0) >= 15),
                key=lambda x: x[1].get("dwr", -99),
                default=(None, None),
            )
            if best_c[0]:
                report_lines.append(
                    f"  Best combo (below threshold): {best_c[0]} | "
                    f"WR={best_c[1]['wr']}% ({best_c[1]['dwr']:+.2f}pp) | n={best_c[1]['n']}"
                )

    # ── Code Snippets ─────────────────────────────────────────────────────────
    report_lines += [
        "", "=" * 72, "INTEGRATION CODE SNIPPETS", "=" * 72,
        """
# Filter 3 — Candle Direction (zero-cost, add to signal mask):
mask_up = mask_up & (df['close'] > df['open'])
mask_dn = mask_dn & (df['close'] < df['open'])

# Filter 4 — VWAP Anchor (precompute once per session):
tp = (df['high'] + df['low'] + df['close']) / 3
df['vwap_96'] = (tp * df['volume']).rolling(96).sum() / df['volume'].rolling(96).sum()
mask_up = mask_up & (df['close'] < df['vwap_96'])
mask_dn = mask_dn & (df['close'] > df['vwap_96'])

# Filter 1 — Market Structure (50-candle window at signal time):
# def calculate_market_structure(highs, lows, pivot_window=5):
#     ...  # see bt_gengar_filters.py _market_structure_at()
# if direction=='UP' and structure=='BEARISH': skip
# if direction=='DOWN' and structure=='BULLISH': skip

# Filter 2 — Volume Profile (200-candle window at signal time):
# vp = _vp_at(closes_arr, vols_arr, pos)
# UP: only fire if abs(close - vp_val) / vp_val < 0.01
# DOWN: only fire if abs(close - vp_vah) / vp_vah < 0.01
""",
        "=" * 72, "END OF REPORT", "=" * 72,
    ]

    report_text = "\n".join(report_lines)
    REPORT_PATH.write_text(report_text, encoding="utf-8", errors="replace")
    RESULTS_PATH.write_text(json.dumps(all_results, indent=2, default=str), encoding="utf-8", errors="replace")
    print(f"\nReport  -> {REPORT_PATH}", flush=True)
    print(f"Results -> {RESULTS_PATH}", flush=True)
    print("\n" + report_text, flush=True)


if __name__ == "__main__":
    run_backtest()
