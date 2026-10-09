"""Validate fixed AutoBTC candidates against resolved BTC 15m Polymarket markets.

Research only: no credentials, no network trading, no engine imports. Signals use
only the candle ending before each market starts. Outcomes come from the locally
captured resolved-market dataset. A fixed $0.55 entry is illustrative; it is not
evidence of executable PnL or a reason to promote a strategy.
"""
from __future__ import annotations

import gzip
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
DATA = BASE.parent / "data" / "btcusdt_15m_binance_full.json.gz"
DATA_5M = BASE / "btcusdt_5m_actual_validation.json"
MARKETS = BASE / "resolved_markets.parquet"
OUT_JSON = BASE / "autobtc_actual_validation_2026-10-07.json"
OUT_MD = BASE / "AUTOBTC_ACTUAL_VALIDATION_2026-10-07.md"
ENTRY_PRICE = 0.55
FEE_RATE = 0.07
# Polymarket renamed the same 15-minute BTC Up/Down family on 2025-10-09.
# Both forms encode the Unix market-open timestamp and settle the same Up/Down
# binary contract, so omitting the legacy form would discard 2,547 resolved
# observations without changing the strategy definition.
BTC_15M_SLUG = r"^btc-(?:updown|up-or-down)-15m-\d+$"


def wilson_low(wins: int, n: int) -> float:
    if not n:
        return 0.0
    z = 1.96
    p = wins / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (centre - spread) / denom


def load_candles() -> pd.DataFrame:
    with gzip.open(DATA, "rt", encoding="utf-8") as handle:
        rows = json.load(handle)
    frame = pd.DataFrame(rows, columns=[
        "ts_ms", "open", "high", "low", "close", "volume", "close_ms",
        "quote_volume", "trades", "taker_base", "taker_quote", "ignore",
    ])
    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["ts"] = pd.to_datetime(frame["ts_ms"].astype("int64"), unit="ms", utc=True)
    return frame.dropna(subset=["close", "high", "low", "volume"]).set_index("ts").sort_index()


def load_5m_candles() -> pd.DataFrame:
    rows = json.loads(DATA_5M.read_text(encoding="utf-8"))
    frame = pd.DataFrame(rows, columns=[
        "ts_ms", "open", "high", "low", "close", "volume", "close_ms",
        "quote_volume", "trades", "taker_base", "taker_quote", "ignore",
    ])
    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["ts"] = pd.to_datetime(frame["ts_ms"].astype("int64"), unit="ms", utc=True)
    return frame.dropna(subset=["close", "high", "low", "volume"]).set_index("ts").sort_index()


def indicators(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    close = out["close"]
    out["sma5"] = close.rolling(5).mean()
    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    out["bb_upper"] = mid + 2.25 * std
    out["bb_lower"] = mid - 2.25 * std
    delta = close.diff()
    up = delta.clip(lower=0)
    down = -delta.clip(upper=0)
    # Runtime AutoBTC uses simple 14-change averages, not Wilder/EMA RSI.
    avg_up = up.rolling(14).mean()
    avg_down = down.rolling(14).mean()
    rsi = 100 - 100 / (1 + avg_up / avg_down.replace(0, np.nan))
    rsi = rsi.where(avg_down.ne(0), 100.0)
    low_rsi, high_rsi = rsi.rolling(14).min(), rsi.rolling(14).max()
    stoch = (rsi - low_rsi) / (high_rsi - low_rsi).replace(0, np.nan) * 100
    stoch = stoch.fillna(50.0).where(rsi.notna())
    out["stoch_k"] = stoch.rolling(3).mean()
    out["dc_upper"] = out["high"].rolling(20).max()
    out["dc_lower"] = out["low"].rolling(20).min()
    out["vol_ratio"] = out["volume"] / out["volume"].shift(1).rolling(20).mean()
    previous_close = out["close"].shift(1)
    true_range = pd.concat([
        out["high"] - out["low"],
        (out["high"] - previous_close).abs(),
        (out["low"] - previous_close).abs(),
    ], axis=1).max(axis=1)
    out["atr_pct"] = true_range.rolling(14).mean() / out["close"]
    return out


def side_series(frame: pd.DataFrame, candidate: str) -> pd.Series:
    side = pd.Series(0, index=frame.index, dtype="int8")
    if candidate == "sma5_runtime":
        active = frame["atr_pct"] >= 0.0008
        side.loc[active & (frame["close"] < frame["sma5"] * 0.996)] = 1
        side.loc[active & (frame["close"] > frame["sma5"] * 1.004)] = -1
    elif candidate in {"bb_stoch_runtime", "bb_stoch_5m"}:
        atr_floor = 0.0006 if candidate == "bb_stoch_5m" else 0.0008
        active = (frame["atr_pct"] >= atr_floor) & (frame["vol_ratio"] >= 0.75)
        if candidate == "bb_stoch_runtime":
            # Quiet 15m BB signals are explicitly paper-locked in AutoBTC.
            active &= frame["atr_pct"] >= 0.002
        side.loc[active & (frame["close"] <= frame["bb_lower"]) & (frame["stoch_k"] < 30)] = 1
        side.loc[active & (frame["close"] >= frame["bb_upper"]) & (frame["stoch_k"] > 70)] = -1
    elif candidate == "donchian20_reversal":
        side.loc[frame["close"] <= frame["dc_lower"]] = 1
        side.loc[frame["close"] >= frame["dc_upper"]] = -1
    else:
        raise ValueError(candidate)
    return side


def resolved_markets() -> pd.DataFrame:
    """Load every locally captured settled BTC 15m contract, not just traded ones."""
    raw = pd.read_parquet(MARKETS, columns=["slug", "outcomes", "outcome_prices", "closed"])
    raw = raw[raw["closed"].eq(True) & raw["slug"].str.match(BTC_15M_SLUG, na=False)].drop_duplicates("slug").copy()

    def up_won(row: pd.Series) -> bool | None:
        try:
            outcomes, prices = json.loads(row["outcomes"]), json.loads(row["outcome_prices"])
            index = [str(item).lower() for item in outcomes].index("up")
            price = float(prices[index])
            return True if price == 1.0 else False if price == 0.0 else None
        except (ValueError, TypeError, json.JSONDecodeError):
            return None

    raw["up_won"] = raw.apply(up_won, axis=1)
    raw = raw.dropna(subset=["up_won"])
    raw["up_won"] = raw["up_won"].astype(bool)
    raw["start_s"] = raw["slug"].str.extract(r"(\d+)$")[0].astype("int64")
    raw["signal_ts"] = pd.to_datetime(raw["start_s"] - 900, unit="s", utc=True)
    return raw.sort_values("start_s").reset_index(drop=True)


def score_rows(sampled: pd.DataFrame) -> dict:
    sampled = sampled[sampled["side"] != 0]
    wins = ((sampled["side"] == 1) == sampled["up_won"]).sum()
    n = len(sampled)
    wr = wins / n if n else 0.0
    fee = FEE_RATE * (1 - ENTRY_PRICE)
    win_net = 1 / ENTRY_PRICE - 1 - fee
    loss_net = -1 - fee
    ev = wr * win_net + (1 - wr) * loss_net
    breakeven = -loss_net / (win_net - loss_net)
    return {
        "n": int(n), "wins": int(wins), "losses": int(n - wins),
        "wr": round(wr, 6), "wilson_95_low": round(wilson_low(int(wins), int(n)), 6),
        "ev_per_1usdc": round(ev, 6), "breakeven_wr": round(breakeven, 6),
    }



def score(markets: pd.DataFrame, side: pd.Series) -> dict:
    sampled = markets.copy()
    sampled["side"] = sampled["signal_ts"].map(side).fillna(0).astype(int)
    return score_rows(sampled)


def score_dual(markets: pd.DataFrame, side_15m: pd.Series, side_5m: pd.Series) -> dict:
    sampled = markets.copy()
    # Both bars finish exactly at market open: 15m opens at start-15m;
    # 5m opens at start-5m. No candle after the market opens is used.
    side_15 = sampled["signal_ts"].map(side_15m).fillna(0).astype(int)
    side_5 = (sampled["signal_ts"] + pd.Timedelta(minutes=10)).map(side_5m).fillna(0).astype(int)
    sampled["side"] = np.where((side_15 != 0) & (side_15 == side_5), side_15, 0)
    return score_rows(sampled)

def main() -> None:
    frame = indicators(load_candles())
    frame_5m = indicators(load_5m_candles())
    markets = resolved_markets()
    candidates = ("sma5_runtime", "bb_stoch_runtime", "donchian20_reversal", "dual_tf_runtime")
    sides = {
        "sma5_runtime": side_series(frame, "sma5_runtime"),
        "bb_stoch_runtime": side_series(frame, "bb_stoch_runtime"),
        "donchian20_reversal": side_series(frame, "donchian20_reversal"),
        "dual_tf_runtime": side_series(frame, "bb_stoch_runtime"),
    }
    side_5m = side_series(frame_5m, "bb_stoch_5m")
    report = {
        "method": {
            "outcomes": "locally captured resolved Polymarket BTC 15m markets",
            "signal_timing": "last completed 15m candle before market start",
            "fee_model": "illustrative 7% * (1 - entry price) per $1 pre-fee notional",
            "entry_price": ENTRY_PRICE,
            "selection_rule": "no strategy can be promoted from a fixed hypothetical entry price without executable quotes, order size and settlement verification",
        },
        "data": {"candles_15m": int(len(frame)), "candles_5m": int(len(frame_5m)), "markets": int(len(markets)), "market_start": str(markets.signal_ts.min()), "market_end": str(markets.signal_ts.max())},
        "candidates": {},
    }
    split_points = np.linspace(0, len(markets), 4, dtype=int)
    for candidate in candidates:
        if candidate == "dual_tf_runtime":
            all_score = score_dual(markets, sides[candidate], side_5m)
            folds = [score_dual(markets.iloc[split_points[i]:split_points[i + 1]], sides[candidate], side_5m) for i in range(3)]
        else:
            all_score = score(markets, sides[candidate])
            folds = [score(markets.iloc[split_points[i]:split_points[i + 1]], sides[candidate]) for i in range(3)]
        report["candidates"][candidate] = {"all": all_score, "chronological_folds": folds}
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = [
        "# AutoBTC actual-market directional replay — revised 2026-10-09", "",
        "Research only. Signals use completed candles before each market opens. Outcomes are locally captured closed Polymarket BTC 15-minute markets with final 1/0 prices.",
        f"Universe: {len(markets):,} resolved contracts from {markets.signal_ts.min():%Y-%m-%d} through {markets.signal_ts.max():%Y-%m-%d}. It includes both `btc-up-or-down-15m-*` and the renamed `btc-updown-15m-*` slug families.", "",
        "Dual-TF requires the 15-minute BB+StochRSI direction and the final completed 5-minute BB+StochRSI direction to agree at market open.", "",
        f"The ${ENTRY_PRICE:.2f} entry is hypothetical; the 7% crypto taker fee is applied only to illustrate economics. No historical executable quotes, depth, or fills are available. None of these rows establishes tradable EV.", "",
        "| Candidate | N | WR | Wilson low | Illustrative PnL per $1 | Final-fold illustrative PnL | Status |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for name, value in report["candidates"].items():
        all_score = value["all"]
        final = value["chronological_folds"][-1]
        lines.append(f"| {name} | {all_score['n']} | {all_score['wr']:.1%} | {all_score['wilson_95_low']:.1%} | ${all_score['ev_per_1usdc']:+.4f} | ${final['ev_per_1usdc']:+.4f} | DIRECTIONAL ONLY |")
        lines.extend(["", f"### {name}: chronological folds", "", "| Fold | N | WR | Wilson low | Illustrative PnL per $1 |", "|---|---:|---:|---:|---:|"])
        for index, fold in enumerate(value["chronological_folds"], start=1):
            lines.append(f"| {index} | {fold['n']} | {fold['wr']:.1%} | {fold['wilson_95_low']:.1%} | ${fold['ev_per_1usdc']:+.4f} |")
        lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
