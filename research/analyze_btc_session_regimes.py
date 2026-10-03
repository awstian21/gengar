"""Descriptive, causal-first BTC session/regime study.

This produces a baseline only. It does not tune or enable AutoBTC rules.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd


DEFAULT_DATA = Path("research/btc_ohlcv_15m_binance.json")


def load(path: Path) -> pd.DataFrame:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            raw = json.load(handle)
    else:
        raw = json.loads(path.read_text(encoding="utf-8"))
    if raw and isinstance(raw[0], list):
        x = pd.DataFrame(raw, columns=["open_ms", "open", "high", "low", "close", "volume", "close_ms", "quote_volume", "trades", "taker_volume", "taker_quote_volume", "ignore"])
        x["ts"] = pd.to_datetime(x["open_ms"].astype("int64"), unit="ms", utc=True)
    else:
        x = pd.DataFrame(raw)
        timestamps = x["timestamp"].astype("int64")
        unit = "ms" if timestamps.abs().median() >= 100_000_000_000 else "s"
        x["ts"] = pd.to_datetime(timestamps, unit=unit, utc=True)
    for col in ("open", "high", "low", "close", "volume"):
        x[col] = x[col].astype(float)
    return x.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)


def add_features(x: pd.DataFrame) -> pd.DataFrame:
    x = x.copy()
    ret = x.close.pct_change()
    tr = pd.concat([(x.high - x.low), (x.high - x.close.shift()).abs(), (x.low - x.close.shift()).abs()], axis=1).max(axis=1)
    x["atr_pct"] = tr.rolling(14).mean() / x.close
    x["rv_24h"] = ret.rolling(96).std() * np.sqrt(96)
    x["ema20"] = x.close.ewm(span=20, adjust=False).mean()
    x["ema50"] = x.close.ewm(span=50, adjust=False).mean()
    x["slope"] = (x.ema20 - x.ema50) / x.close
    x["efficiency_4h"] = x.close.diff(16).abs() / x.close.diff().abs().rolling(16).sum()
    x["hour"] = x.ts.dt.hour
    x["weekday"] = x.ts.dt.day_name()
    x["bucket"] = (x.ts.dt.hour * 60 + x.ts.dt.minute) // 60
    x["regime"] = np.select(
        [
            (x.efficiency_4h <= 0.25) & (x.slope.abs() <= 0.0015),
            (x.efficiency_4h >= 0.45) & (x.slope >= 0.0015),
            (x.efficiency_4h >= 0.45) & (x.slope <= -0.0015),
        ],
        ["range", "expansion_up", "expansion_down"],
        default="mixed",
    )
    for n, shift in ((1, 1), (4, 4), (8, 8), (16, 16)):
        x[f"fwd_{n}"] = x.close.shift(-shift) / x.close - 1
    return x


def summary(x: pd.DataFrame, source: Path) -> dict:
    valid = x.dropna(subset=["atr_pct", "efficiency_4h"])
    def stats(frame: pd.DataFrame) -> dict:
        r = frame.close.pct_change().dropna()
        return {
            "bars": int(len(frame)),
            "mean_bar_return_pct": float(r.mean() * 100) if len(r) else 0.0,
            "bar_vol_pct": float(r.std(ddof=1) * 100) if len(r) > 1 else 0.0,
            "up_bar_pct": float((r > 0).mean() * 100) if len(r) else 0.0,
            "mean_forward_60m_pct": float(frame.fwd_4.mean() * 100),
            "mean_forward_240m_pct": float(frame.fwd_16.mean() * 100),
        }
    by_hour = {str(int(hour)): stats(valid[valid.hour == hour]) for hour in sorted(valid.hour.unique())}
    by_regime = {str(regime): stats(valid[valid.regime == regime]) for regime in sorted(valid.regime.unique())}
    session_rows = []
    for date, day in valid.groupby(valid.ts.dt.date):
        high_i, low_i = day.high.idxmax(), day.low.idxmin()
        high, low = day.loc[high_i], day.loc[low_i]
        session_rows.append({
            "date": str(date),
            "high_hour_utc": int(high.ts.hour),
            "low_hour_utc": int(low.ts.hour),
            "high_minute_utc": int(high.ts.hour * 60 + high.ts.minute),
            "low_minute_utc": int(low.ts.hour * 60 + low.ts.minute),
            "session_return_pct": float((day.iloc[-1].close / day.iloc[0].open - 1) * 100),
            "range_pct": float((day.high.max() / day.low.min() - 1) * 100),
            "early_high": bool(high.ts.hour < 8),
            "early_low": bool(low.ts.hour < 8),
        })
    sessions = pd.DataFrame(session_rows)
    if sessions.empty:
        session_summary = {}
    else:
        session_summary = {
            "sessions": int(len(sessions)),
            "high_before_0800_pct": float(sessions.early_high.mean() * 100),
            "low_before_0800_pct": float(sessions.early_low.mean() * 100),
            "mean_range_pct": float(sessions.range_pct.mean()),
            "median_range_pct": float(sessions.range_pct.median()),
            "early_high_then_session_close_below_open_pct": float((sessions.loc[sessions.early_high, "session_return_pct"] < 0).mean() * 100) if sessions.early_high.any() else 0.0,
            "early_low_then_session_close_above_open_pct": float((sessions.loc[sessions.early_low, "session_return_pct"] > 0).mean() * 100) if sessions.early_low.any() else 0.0,
        }
    return {
        "source": {"path": str(source), "bars": int(len(x)), "start": str(x.ts.min()), "end": str(x.ts.max()), "timeframe": "15m", "venue": "source-defined"},
        "warning": "Descriptive diagnostic sample; not native Polymarket prices and not sufficient for promotion.",
        "by_hour_utc": by_hour,
        "by_regime": by_regime,
        "session_summary": session_summary,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--out", type=Path, default=Path("research/btc_session_regime_results.json"))
    parser.add_argument("--from-utc", help="Optional inclusive ISO-8601 UTC cutoff for a comparable subperiod.")
    args = parser.parse_args()
    x = load(args.data)
    if args.from_utc:
        cutoff = pd.Timestamp(args.from_utc)
        if cutoff.tzinfo is None:
            cutoff = cutoff.tz_localize("UTC")
        else:
            cutoff = cutoff.tz_convert("UTC")
        x = x[x.ts >= cutoff].reset_index(drop=True)
    x = add_features(x)
    payload = summary(x, args.data)
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
