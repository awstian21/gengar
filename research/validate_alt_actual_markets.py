"""Validate fixed AutoBTC-style candidates on actual ETH/SOL/XRP 15m markets.

Research only.  Every signal uses a completed Binance candle before the
Polymarket contract opens.  The result is the settled contract outcome, not a
proxy next-candle return.  Parameters are fixed from the BTC validation; this
script does not tune per asset.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
MARKETS = BASE / "resolved_markets.parquet"
ENTRY_PRICE = 0.55
FEE_RATE = 0.072
ASSETS = {
    "ETH": ("eth", BASE / "eth_ohlcv_15m.parquet", BASE / "eth_ohlcv_5m.parquet"),
    "SOL": ("sol", BASE / "sol_ohlcv_15m.parquet", BASE / "sol_ohlcv_5m.parquet"),
    "XRP": ("xrp", BASE / "xrp_ohlcv_15m.parquet", BASE / "xrp_ohlcv_5m.parquet"),
}
OUT_MD = BASE / "ALT_ACTUAL_MARKET_VALIDATION_2026-10-08.md"
OUT_JSON = BASE / "alt_actual_market_validation_2026-10-08.json"


def wilson_low(wins: int, n: int) -> float:
    if not n:
        return 0.0
    z, p = 1.96, wins / n
    denominator = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (centre - spread) / denominator


def load_candles(path: Path) -> pd.DataFrame:
    frame = pd.read_parquet(path)
    frame = frame[frame["source"].eq("binance")].copy()
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    return frame.set_index("ts").sort_index()


def indicators(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    close = out["close"]
    out["sma5_calc"] = close.rolling(5).mean()
    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    out["bb_upper_calc"] = mid + 2.25 * std
    out["bb_lower_calc"] = mid - 2.25 * std
    delta = close.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rsi = 100 - 100 / (1 + avg_gain / avg_loss.replace(0, np.nan))
    stoch = (rsi - rsi.rolling(14).min()) / (rsi.rolling(14).max() - rsi.rolling(14).min()) * 100
    out["stoch_k_calc"] = stoch.rolling(3).mean()
    out["dc_upper"] = out["high"].rolling(20).max()
    out["dc_lower"] = out["low"].rolling(20).min()
    out["vol_ratio_calc"] = out["volume"] / out["volume"].rolling(20).mean()
    return out


def sides(frame: pd.DataFrame) -> dict[str, pd.Series]:
    result: dict[str, pd.Series] = {}
    sma = pd.Series(0, index=frame.index, dtype="int8")
    sma.loc[frame["close"] < frame["sma5_calc"] * .996] = 1
    sma.loc[frame["close"] > frame["sma5_calc"] * 1.004] = -1
    result["sma5"] = sma
    bb = pd.Series(0, index=frame.index, dtype="int8")
    bb.loc[(frame["close"] <= frame["bb_lower_calc"]) & (frame["stoch_k_calc"] < 30) & (frame["vol_ratio_calc"] >= .75)] = 1
    bb.loc[(frame["close"] >= frame["bb_upper_calc"]) & (frame["stoch_k_calc"] > 70) & (frame["vol_ratio_calc"] >= .75)] = -1
    result["bb_stoch"] = bb
    donchian = pd.Series(0, index=frame.index, dtype="int8")
    donchian.loc[frame["close"] <= frame["dc_lower"]] = 1
    donchian.loc[frame["close"] >= frame["dc_upper"]] = -1
    result["donchian20"] = donchian
    return result


def settled_markets(asset_slug: str) -> pd.DataFrame:
    pattern = rf"^{asset_slug}-(?:updown|up-or-down)-15m-\d+$"
    raw = pd.read_parquet(MARKETS, columns=["slug", "outcomes", "outcome_prices"])
    raw = raw[raw["slug"].str.match(pattern, na=False)].drop_duplicates("slug").copy()

    def up_won(row: pd.Series) -> bool | None:
        try:
            outcomes, prices = json.loads(row["outcomes"]), json.loads(row["outcome_prices"])
            idx = [str(value).lower() for value in outcomes].index("up")
            value = float(prices[idx])
            return True if value >= .95 else False if value <= .05 else None
        except (ValueError, TypeError, json.JSONDecodeError):
            return None

    raw["up_won"] = raw.apply(up_won, axis=1)
    raw = raw.dropna(subset=["up_won"])
    raw["up_won"] = raw["up_won"].astype(bool)
    raw["start_s"] = raw["slug"].str.extract(r"(\d+)$")[0].astype("int64")
    raw["signal_ts"] = pd.to_datetime(raw["start_s"] - 900, unit="s", utc=True)
    return raw.sort_values("start_s").reset_index(drop=True)


def score(markets: pd.DataFrame, signal: pd.Series) -> dict[str, float | int]:
    sample = markets.copy()
    sample["side"] = sample["signal_ts"].map(signal).fillna(0).astype(int)
    sample = sample[sample["side"] != 0]
    wins = int(((sample["side"] == 1) == sample["up_won"]).sum())
    n = len(sample)
    wr = wins / n if n else 0.0
    fee = FEE_RATE * (1 - ENTRY_PRICE)
    win_net, loss_net = 1 / ENTRY_PRICE - 1 - fee, -1 - fee
    ev = wr * win_net + (1 - wr) * loss_net
    return {
        "n": int(n), "wins": wins, "losses": int(n - wins), "wr": round(wr, 6),
        "wilson_95_low": round(wilson_low(wins, n), 6),
        "ev_per_1usdc": round(ev, 6),
        "breakeven_wr": round(-loss_net / (win_net - loss_net), 6),
    }


def main() -> None:
    output: dict[str, object] = {"method": {"entry_price": ENTRY_PRICE, "fee_rate": FEE_RATE, "outcomes": "settled Polymarket 15m Up/Down contracts", "selection": "fixed BTC parameters; no per-asset tuning"}, "assets": {}}
    lines = ["# Altcoin actual-market validation — 2026-10-08", "", "Research only. ETH, SOL and XRP use fixed BTC candidate parameters, Binance candles completed before contract open, settled Polymarket outcomes, a fixed $0.55 entry and a 7.2% crypto fee.", "", "No parameter in this report was optimised for an altcoin.", ""]
    for name, (slug, path_15m, path_5m) in ASSETS.items():
        market = settled_markets(slug)
        candle_15, candle_5 = indicators(load_candles(path_15m)), indicators(load_candles(path_5m))
        # Limit market contracts to the candle coverage before scoring.
        market = market[(market.signal_ts >= candle_15.index.min()) & (market.signal_ts <= candle_15.index.max())].copy()
        s15, s5 = sides(candle_15), sides(candle_5)
        results = {key: score(market, value) for key, value in s15.items()}
        dual_sample = market.copy()
        a = dual_sample["signal_ts"].map(s15["bb_stoch"]).fillna(0).astype(int)
        b = (dual_sample["signal_ts"] + pd.Timedelta(minutes=10)).map(s5["bb_stoch"]).fillna(0).astype(int)
        dual_signal = pd.Series(np.where((a != 0) & (a == b), a, 0), index=dual_sample["signal_ts"])
        results["dual_tf"] = score(dual_sample, dual_signal)
        output["assets"][name] = {"markets": int(len(market)), "market_start": str(market.signal_ts.min()), "market_end": str(market.signal_ts.max()), "candidates": results}
        lines.extend([f"## {name}", "", f"Resolved markets within local candle coverage: {len(market):,}.", "", "| Candidate | N | WR | Wilson low | EV / $1 | Verdict |", "|---|---:|---:|---:|---:|---|"])
        for candidate, result in results.items():
            promote = result["n"] >= 30 and result["ev_per_1usdc"] > 0 and result["wilson_95_low"] > result["breakeven_wr"]
            lines.append(f"| {candidate} | {result['n']} | {result['wr']:.1%} | {result['wilson_95_low']:.1%} | ${result['ev_per_1usdc']:+.4f} | {'PROMOTE' if promote else 'REJECT'} |")
        lines.append("")
    OUT_JSON.write_text(json.dumps(output, indent=2), encoding="utf-8")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
