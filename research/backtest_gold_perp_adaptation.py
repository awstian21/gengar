"""Fixed, read-only adaptation test of the historical XAU prop-firm candidate.

The source is an XAUUSDT hourly proxy, not Polymarket GOLD Perps. This script
does not connect to an exchange or create orders. It fixes the parameters before
running, so its final fold is not another parameter search.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


DEFAULT_DATA = Path(r"C:\Users\Usuario\Documents\Codex\2026-08-26\x20\data\cache\aster_XAUUSDT_60m.csv.gz")
PARAMETERS = {
    "entry": "Donchian 40 breakout aligned with EMA 200",
    "session_utc": "13:00-21:00",
    "stop_atr": 1.5,
    "rr_by_causal_atr_percentile": [1.5, 2.0, 2.5],
}


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    x = df.sort_values("open_time").reset_index(drop=True).copy()
    prior = x.close.shift(1)
    tr = pd.concat([(x.high - x.low), (x.high - prior).abs(), (x.low - prior).abs()], axis=1).max(axis=1)
    x["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    x["ema200"] = x.close.ewm(span=200, adjust=False).mean()
    x["hi40"] = x.high.rolling(40).max().shift(1)
    x["lo40"] = x.low.rolling(40).min().shift(1)
    x["hour"] = pd.to_datetime(x.open_time, unit="ms", utc=True).dt.hour
    x["long"] = (x.close > x.hi40) & (x.close > x.ema200) & x.hour.between(13, 20)
    x["short"] = (x.close < x.lo40) & (x.close < x.ema200) & x.hour.between(13, 20)
    atr_pct = x.atr / x.close * 100
    lookback = min(2160, max(400, len(x) // 4))
    x["vol_pct"] = atr_pct.shift(1).rolling(lookback, min_periods=max(100, lookback // 4)).rank(pct=True)
    x["rr"] = np.select([x.vol_pct < 0.33, x.vol_pct > 0.67], [1.5, 2.5], default=2.0)
    return x


def simulate(x: pd.DataFrame, fee: float, slip: float) -> pd.DataFrame:
    trades: list[dict] = []
    position = pending = 0
    entry = stop = target = np.nan
    entry_time = 0
    for i in range(1, len(x)):
        row, previous = x.iloc[i], x.iloc[i - 1]
        if not position and pending:
            position = pending
            entry = row.open * (1 + slip * position)
            risk = PARAMETERS["stop_atr"] * previous.atr
            stop, target = entry - position * risk, entry + position * risk * previous.rr
            entry_time, pending = int(row.open_time), 0
        if position:
            stop_hit = row.low <= stop if position > 0 else row.high >= stop
            target_hit = row.high >= target if position > 0 else row.low <= target
            reverse = bool(row.short) if position > 0 else bool(row.long)
            exit_price = stop if stop_hit else target if target_hit else row.close if reverse else None
            if exit_price is not None:
                fill = exit_price * (1 - slip * position)
                net = position * (fill / entry - 1) - fee * (1 + fill / entry)
                trades.append({"entry_time": entry_time, "exit_time": int(row.open_time), "side": position, "return_pct": net * 100})
                position = 0
        if not position and not pending and i < len(x) - 1:
            if row.long and not row.short:
                pending = 1
            elif row.short and not row.long:
                pending = -1
    return pd.DataFrame(trades)


def metrics(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {"trades": 0, "pf": 0.0, "return_pct": 0.0, "max_dd_pct": 0.0, "win_pct": 0.0, "t_stat": 0.0}
    returns = trades.return_pct.to_numpy() / 100
    wins, losses = returns[returns > 0].sum(), -returns[returns < 0].sum()
    equity = np.cumprod(1 + returns)
    drawdown = 1 - equity / np.maximum.accumulate(equity)
    stdev = returns.std(ddof=1) if len(returns) > 1 else 0.0
    t_stat = float(returns.mean() / (stdev / np.sqrt(len(returns)))) if stdev else 0.0
    return {
        "trades": int(len(returns)), "pf": float(wins / losses) if losses else 99.0,
        "return_pct": float((equity[-1] - 1) * 100), "max_dd_pct": float(drawdown.max() * 100),
        "win_pct": float((returns > 0).mean() * 100), "t_stat": t_stat,
    }


def run_scenario(x: pd.DataFrame, fee: float, slip: float) -> dict:
    cuts = (int(len(x) * 0.6), int(len(x) * 0.8))
    folds = {"train": x.iloc[:cuts[0]], "validation": x.iloc[cuts[0]:cuts[1]], "test": x.iloc[cuts[1]:]}
    return {name: metrics(simulate(fold.reset_index(drop=True), fee, slip)) for name, fold in folds.items()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--out", type=Path, default=Path("research/gold_perp_adaptation_results.json"))
    args = parser.parse_args()
    x = prepare(pd.read_csv(args.data))
    results = {
        "source": {"path": str(args.data), "rows": len(x), "venue": "Aster XAUUSDT hourly proxy", "not_polymarket_native": True},
        "parameters": PARAMETERS,
        "chronological_splits": {"train": "first 60%", "validation": "next 20%", "test": "last 20%"},
        "scenarios": {
            "historical_proxy_cost": {"fee_per_side": 0.0004, "slippage_per_side": 0.0002, "folds": run_scenario(x, 0.0004, 0.0002)},
            "conservative_proxy_cost": {"fee_per_side": 0.00045, "slippage_per_side": 0.0002, "folds": run_scenario(x, 0.00045, 0.0002)},
        },
        "promotion_gate": {"minimum_test_trades": 30, "minimum_test_pf": 1.15, "minimum_test_t_stat": 1.96},
    }
    candidate = results["scenarios"]["conservative_proxy_cost"]["folds"]["test"]
    results["decision"] = "reject_for_paper" if (candidate["trades"] < 30 or candidate["pf"] < 1.15 or candidate["t_stat"] < 1.96) else "eligible_for_native_paper"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
