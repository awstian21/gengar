#!/usr/bin/env python
"""Out-of-sample backtest for a perp-native Gengar trend strategy.

This is deliberately separate from AutoBTC.  AutoBTC is a short-horizon
mean-reversion signal built for binary contracts.  Perps have linear PnL, so
this test uses trend continuation, asymmetric ATR exits and next-bar entries.

The source files are the existing 15m OHLCV snapshots in this directory.
No exchange credentials, orders or network requests are used.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

BASE = Path(__file__).resolve().parent
ASSETS = ("BTC", "ETH", "SOL", "DOGE", "XRP")
ROUND_TRIP_COST = 0.0013  # 0.045% taker/side + 0.02% slippage/side
NOTIONAL = 100.0
TRAIN_FRACTION = 0.60


@dataclass(frozen=True)
class Candidate:
    name: str
    breakout_bars: int
    ema_fast: int
    ema_slow: int
    volume_mult: float
    stop_atr: float
    target_atr: float
    max_hold: int


# Fixed hypotheses chosen before reading this run's results.  They vary only
# the holding horizon and how selective the breakout must be.
CANDIDATES = (
    Candidate("trend_20_ema", 20, 20, 80, 1.00, 1.5, 3.0, 24),
    Candidate("trend_40_ema", 40, 20, 80, 1.00, 1.5, 3.0, 32),
    Candidate("trend_20_volume", 20, 20, 80, 1.20, 1.5, 3.0, 24),
)


def ema(values: list[float], span: int) -> list[float]:
    alpha = 2.0 / (span + 1.0)
    out: list[float] = []
    last = values[0]
    for value in values:
        last = alpha * value + (1.0 - alpha) * last
        out.append(last)
    return out


def atr(candles: list[dict], period: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(candles)
    trs: list[float] = []
    for i in range(1, len(candles)):
        high, low = candles[i]["high"], candles[i]["low"]
        prev_close = candles[i - 1]["close"]
        trs.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
        if len(trs) >= period:
            out[i] = sum(trs[-period:]) / period
    return out


def _summary(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0, "net_pnl": 0.0, "ev": 0.0, "win_rate": 0.0,
                "profit_factor": 0.0, "max_drawdown": 0.0, "t_stat": 0.0}
    pnls = [trade["pnl"] for trade in trades]
    wins = sum(p > 0 for p in pnls)
    gross_win = sum(p for p in pnls if p > 0)
    gross_loss = -sum(p for p in pnls if p <= 0)
    equity = peak = 0.0
    drawdown = 0.0
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        drawdown = min(drawdown, equity - peak)
    mean = sum(pnls) / len(pnls)
    variance = sum((p - mean) ** 2 for p in pnls) / len(pnls)
    t_stat = mean / math.sqrt(variance / len(pnls)) if variance > 0 else 0.0
    return {
        "n": len(trades), "net_pnl": round(sum(pnls), 4), "ev": round(mean, 4),
        "win_rate": round(wins / len(pnls), 4),
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss else None,
        "max_drawdown": round(drawdown, 4), "t_stat": round(t_stat, 3),
    }


def run(candles: list[dict], candidate: Candidate, start: int, end: int) -> list[dict]:
    closes = [float(c["close"]) for c in candles]
    volumes = [float(c["volume"]) for c in candles]
    fast = ema(closes, candidate.ema_fast)
    slow = ema(closes, candidate.ema_slow)
    atrs = atr(candles)
    trades: list[dict] = []
    i = max(start, candidate.ema_slow + candidate.breakout_bars + 20)
    # Signal at close i, fill at open i+1.  A position owns the timeline until
    # its exit, so this does not accidentally overlap notional.
    while i < min(end - candidate.max_hold - 1, len(candles) - 1):
        current_atr = atrs[i]
        if not current_atr:
            i += 1
            continue
        lookback = candles[i - candidate.breakout_bars:i]
        high_break = max(float(x["high"]) for x in lookback)
        low_break = min(float(x["low"]) for x in lookback)
        vol_mean = sum(volumes[i - 20:i]) / 20.0
        direction = 0
        if closes[i] > high_break and fast[i] > slow[i] and volumes[i] >= vol_mean * candidate.volume_mult:
            direction = 1
        elif closes[i] < low_break and fast[i] < slow[i] and volumes[i] >= vol_mean * candidate.volume_mult:
            direction = -1
        if not direction:
            i += 1
            continue

        entry_i = i + 1
        entry = float(candles[entry_i]["open"])
        stop = entry - direction * candidate.stop_atr * current_atr
        target = entry + direction * candidate.target_atr * current_atr
        exit_i = min(entry_i + candidate.max_hold, end - 1)
        exit_price = float(candles[exit_i]["close"])
        exit_reason = "time"
        for j in range(entry_i, exit_i + 1):
            high, low = float(candles[j]["high"]), float(candles[j]["low"])
            # If both levels trade inside one candle, select the adverse stop.
            hit_stop = low <= stop if direction == 1 else high >= stop
            hit_target = high >= target if direction == 1 else low <= target
            if hit_stop:
                exit_i, exit_price, exit_reason = j, stop, "stop"
                break
            if hit_target:
                exit_i, exit_price, exit_reason = j, target, "target"
                break
        gross_return = direction * (exit_price - entry) / entry
        pnl = NOTIONAL * (gross_return - ROUND_TRIP_COST)
        trades.append({"pnl": pnl, "entry_i": entry_i, "exit_i": exit_i, "reason": exit_reason})
        i = exit_i + 1
    return trades


def main() -> None:
    report: dict[str, dict] = {
        "method": {
            "bar": "15m", "entry": "next bar open", "round_trip_cost": ROUND_TRIP_COST,
            "notional": NOTIONAL, "train_fraction": TRAIN_FRACTION,
            "rule": "Donchian breakout + EMA regime + volume confirmation; ATR stop/target",
        },
        "assets": {},
    }
    print("PERPS TREND HYPOTHESIS — OUT-OF-SAMPLE BACKTEST")
    for asset in ASSETS:
        candles = json.loads((BASE / f"{asset.lower()}_15m.json").read_text())
        candles = [{key: float(row[key]) if key != "ts" else int(row[key]) for key in ("ts", "open", "high", "low", "close", "volume")} for row in candles]
        split = int(len(candles) * TRAIN_FRACTION)
        result: dict[str, dict] = {}
        for candidate in CANDIDATES:
            train = _summary(run(candles, candidate, 0, split))
            oos = _summary(run(candles, candidate, split, len(candles)))
            result[candidate.name] = {"train": train, "oos": oos}
            print(f"{asset:4} {candidate.name:16} train n={train['n']:3} ev={train['ev']:+.3f} t={train['t_stat']:+.2f} | oos n={oos['n']:3} ev={oos['ev']:+.3f} t={oos['t_stat']:+.2f} pf={oos['profit_factor']}")
        report["assets"][asset] = result
    out = BASE / "perps_trend_backtest_results.json"
    out.write_text(json.dumps(report, indent=2))
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
