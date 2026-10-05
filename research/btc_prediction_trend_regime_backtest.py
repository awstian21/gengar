"""Walk-forward research for BTC Up/Down trend-continuation signals.

This is an isolated research script.  It never imports the live engine, uses
no credentials, and does not submit orders.  It measures whether a signal at
one completed candle predicts the direction of the next 5m or 15m candle,
which is a proxy for a freshly opened Polymarket Up/Down contract.  It does
not model historical CLOB quotes, fills, or fee schedules.
"""
from __future__ import annotations

import gzip
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


BASE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Candidate:
    name: str
    timeframe: str
    kind: str
    adx_min: float
    breakout_bars: int = 0
    volume_min: float = 0.0
    pullback_atr: float = 0.0
    hedge_mean_reversion: bool = True


# Fixed before this run.  The first two are continuation on a controlled
# pullback; the second pair are classic breakout controls.  The controls make
# it clear whether selectivity adds value over generic trend following.
CANDIDATES = (
    Candidate("trend_pullback_5m", "5m", "pullback", 23, pullback_atr=0.75),
    Candidate("trend_breakout_5m", "5m", "breakout", 23, breakout_bars=12, volume_min=1.10),
    Candidate("trend_pullback_15m", "15m", "pullback", 25, pullback_atr=0.75),
    Candidate("trend_breakout_15m", "15m", "breakout", 25, breakout_bars=16, volume_min=1.10),
)


def _load_15m() -> pd.DataFrame:
    path = BASE.parent / "data" / "btcusdt_15m_binance_full.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        rows = json.load(handle)
    frame = pd.DataFrame(rows, columns=[
        "ts_ms", "open", "high", "low", "close", "volume", "close_ms",
        "quote_volume", "n_trades", "taker_buy_base", "taker_buy_quote", "ignore",
    ])
    frame["ts"] = pd.to_datetime(frame["ts_ms"].astype("int64"), unit="ms", utc=True)
    return _normalize(frame)


def _load_5m() -> pd.DataFrame:
    path = BASE / "btc_bitstamp_5m.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    frame = pd.DataFrame(rows)
    frame["ts"] = pd.to_datetime(frame["timestamp"].astype("int64"), unit="s", utc=True)
    return _normalize(frame)


def _normalize(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["open", "high", "low", "close", "volume"]).sort_values("ts").reset_index(drop=True)


def _indicators(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    high, low, close = out["high"], out["low"], out["close"]
    previous = close.shift()
    tr = pd.concat([high - low, (high - previous).abs(), (low - previous).abs()], axis=1).max(axis=1)
    out["atr"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    up_move, down_move = high.diff(), -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / out["atr"]
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / out["atr"]
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    out["pdi"], out["mdi"] = plus_di, minus_di
    out["adx"] = dx.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    out["ema8"] = close.ewm(span=8, adjust=False).mean()
    out["ema21"] = close.ewm(span=21, adjust=False).mean()
    out["ema34"] = close.ewm(span=34, adjust=False).mean()
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    out["rsi"] = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    typical = (high + low + close) / 3
    out["vwap"] = (typical * out["volume"]).rolling(48, min_periods=48).sum() / out["volume"].rolling(48, min_periods=48).sum()
    out["vol_ratio"] = out["volume"] / out["volume"].rolling(20, min_periods=20).mean()
    out["bb_mid"] = close.rolling(20, min_periods=20).mean()
    out["bb_std"] = close.rolling(20, min_periods=20).std(ddof=0)
    out["bb_z"] = (close - out["bb_mid"]) / out["bb_std"].replace(0, np.nan)
    return out


def _signal(frame: pd.DataFrame, candidate: Candidate) -> pd.Series:
    trend_up = (frame["adx"] >= candidate.adx_min) & (frame["pdi"] > frame["mdi"]) & (frame["ema8"] > frame["ema21"]) & (frame["ema21"] > frame["ema34"])
    trend_down = (frame["adx"] >= candidate.adx_min) & (frame["mdi"] > frame["pdi"]) & (frame["ema8"] < frame["ema21"]) & (frame["ema21"] < frame["ema34"])
    if candidate.kind == "pullback":
        # Direction stays with the established trend, but entry needs a small
        # retracement and recovery through the fast EMA.  This avoids buying a
        # one-bar spike at the far edge of the trend.
        long = trend_up & (frame["low"] <= frame["ema8"]) & (frame["close"] > frame["ema8"]) & frame["rsi"].between(50, 70)
        short = trend_down & (frame["high"] >= frame["ema8"]) & (frame["close"] < frame["ema8"]) & frame["rsi"].between(30, 50)
    else:
        high_break = frame["high"].shift(1).rolling(candidate.breakout_bars, min_periods=candidate.breakout_bars).max()
        low_break = frame["low"].shift(1).rolling(candidate.breakout_bars, min_periods=candidate.breakout_bars).min()
        long = trend_up & (frame["close"] > high_break) & (frame["vol_ratio"] >= candidate.volume_min) & (frame["rsi"] < 72)
        short = trend_down & (frame["close"] < low_break) & (frame["vol_ratio"] >= candidate.volume_min) & (frame["rsi"] > 28)
    signal = pd.Series(0, index=frame.index, dtype="int8")
    signal.loc[long] = 1
    signal.loc[short] = -1
    if candidate.hedge_mean_reversion:
        # Hand the extreme BB states to the established mean-reversion module.
        # This is a regime hand-off, not an offsetting simultaneous position.
        signal.loc[frame["bb_z"].abs() >= 2.0] = 0
    return signal


def _evaluate(frame: pd.DataFrame, signal: pd.Series, start: int, end: int) -> dict:
    trades: list[tuple[int, float]] = []
    i = max(start, 60)
    while i < min(end - 2, len(frame) - 2):
        direction = int(signal.iat[i])
        if direction:
            entry = float(frame["open"].iat[i + 1])
            exit_price = float(frame["close"].iat[i + 1])
            if entry > 0:
                trades.append((direction, direction * (exit_price / entry - 1)))
            i += 2  # one complete contract window; never overlap it
        else:
            i += 1
    returns = np.array([item[1] for item in trades], dtype=float)
    wins = int((returns > 0).sum())
    n = len(returns)
    wr = wins / n if n else 0.0
    se = math.sqrt(wr * (1 - wr) / n) if n else 0.0
    z = (wr - 0.5) / math.sqrt(0.25 / n) if n else 0.0
    return {
        "n": n,
        "wins": wins,
        "wr": round(wr, 4),
        "wilson_95_low": round(max(0.0, wr - 1.96 * se), 4),
        "z_vs_50": round(z, 3),
        "mean_return_bps": round(float(returns.mean() * 10_000), 3) if n else 0.0,
        "median_return_bps": round(float(np.median(returns) * 10_000), 3) if n else 0.0,
    }


def _walk_forward(frame: pd.DataFrame, signal: pd.Series) -> dict:
    # Three chronological out-of-sample folds.  No parameter selection uses
    # these folds; each is reported independently to expose instability.
    warmup = max(100, int(len(frame) * 0.40))
    edges = np.linspace(warmup, len(frame), 4, dtype=int)
    folds = [_evaluate(frame, signal, int(edges[i]), int(edges[i + 1])) for i in range(3)]
    pooled = _evaluate(frame, signal, warmup, len(frame))
    return {"folds": folds, "pooled_oos": pooled}


def _mean_reversion_regime(frame: pd.DataFrame) -> dict:
    """Measure existing BB mean reversion by ADX bucket for the regime hedge."""
    signal = pd.Series(0, index=frame.index, dtype="int8")
    signal.loc[frame["bb_z"] <= -2.0] = 1
    signal.loc[frame["bb_z"] >= 2.0] = -1
    start = max(100, int(len(frame) * 0.40))
    buckets = {
        "range_adx_lt_20": frame["adx"] < 20,
        "transition_adx_20_25": frame["adx"].between(20, 25, inclusive="left"),
        "expansion_adx_ge_25": frame["adx"] >= 25,
    }
    results = {}
    for name, mask in buckets.items():
        results[name] = _evaluate(frame, signal.where(mask, 0), start, len(frame))
    return results


def _polymarket_15m_sample(frame: pd.DataFrame, candidate: Candidate) -> dict:
    """Validate direction against the locally captured resolved contracts.

    The sample is independent of the candle-proxy test, but small and limited
    to Oct 2025--Jan 2026.  It validates resolution direction only, not fills.
    """
    trades = pd.read_parquet(BASE / "updown_sample_trades.parquet", columns=["slug", "up_won"])
    markets = trades[trades["slug"].str.match(r"^btc-updown-15m-\d+$", na=False)].drop_duplicates("slug")
    markets = markets.copy()
    markets["start_s"] = markets["slug"].str.extract(r"-(\d+)$")[0].astype("int64")
    markets["signal_ts"] = pd.to_datetime(markets["start_s"] - 15 * 60, unit="s", utc=True)
    indexed = frame.set_index("ts")
    signal = _signal(frame, candidate)
    signal_by_ts = pd.Series(signal.to_numpy(), index=frame["ts"])
    picks: list[tuple[int, bool]] = []
    for row in markets.itertuples(index=False):
        direction = int(signal_by_ts.get(row.signal_ts, 0))
        if direction:
            picks.append((direction, bool(row.up_won)))
    n = len(picks)
    wins = sum((direction == 1) == up_won for direction, up_won in picks)
    wr = wins / n if n else 0.0
    se = math.sqrt(wr * (1 - wr) / n) if n else 0.0
    return {
        "markets_available": int(len(markets)), "n": n, "wins": int(wins),
        "wr": round(wr, 4), "wilson_95_low": round(max(0.0, wr - 1.96 * se), 4),
        "z_vs_50": round((wr - 0.5) / math.sqrt(0.25 / n), 3) if n else 0.0,
    }


def main() -> None:
    frames = {"5m": _indicators(_load_5m()), "15m": _indicators(_load_15m())}
    report: dict[str, object] = {
        "method": {
            "entry": "next candle open",
            "resolution": "next candle close",
            "hedge": "skip trend when |BB z-score| >= 2; mean-reversion owns extremes",
            "promotion_rule": "pooled OOS WR >= 55%, Wilson lower >= 52%, z >= 2, and no negative fold",
            "limitation": "directional proxy only; historical Polymarket quotes, fills and fees are not modeled",
        },
        "datasets": {},
        "candidates": {},
        "mean_reversion_by_regime": {},
        "polymarket_resolved_15m_sample": {},
    }
    for timeframe, frame in frames.items():
        report["datasets"][timeframe] = {
            "bars": len(frame), "start": str(frame["ts"].iat[0]), "end": str(frame["ts"].iat[-1]),
        }
    for candidate in CANDIDATES:
        frame = frames[candidate.timeframe]
        outcome = _walk_forward(frame, _signal(frame, candidate))
        report["candidates"][candidate.name] = outcome
        summary = outcome["pooled_oos"]
        print(f"{candidate.name:22} n={summary['n']:5} WR={summary['wr']:.1%} low={summary['wilson_95_low']:.1%} z={summary['z_vs_50']:+.2f} mean={summary['mean_return_bps']:+.2f}bp")
        if candidate.timeframe == "15m":
            actual = _polymarket_15m_sample(frame, candidate)
            report["polymarket_resolved_15m_sample"][candidate.name] = actual
            print(f"  actual Polymarket sample n={actual['n']:3}/{actual['markets_available']} WR={actual['wr']:.1%} low={actual['wilson_95_low']:.1%} z={actual['z_vs_50']:+.2f}")
    for timeframe, frame in frames.items():
        regime = _mean_reversion_regime(frame)
        report["mean_reversion_by_regime"][timeframe] = regime
        for label, summary in regime.items():
            print(f"mr_{timeframe}_{label:22} n={summary['n']:5} WR={summary['wr']:.1%} low={summary['wilson_95_low']:.1%} z={summary['z_vs_50']:+.2f}")
    (BASE / "btc_prediction_trend_regime_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
