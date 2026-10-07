"""BTC-only Polymarket 15m backtest with macro-regime filters and Monte Carlo.

Signals use Binance spot candles that ended before each captured resolved
Polymarket BTC 15-minute market opened. This script never imports execution
code and cannot place an order.
"""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
DATA = BASE.parent / "data" / "btcusdt_15m_binance_full.json.gz"
MARKETS = BASE / "resolved_markets.parquet"
OUT_JSON = BASE / "autobtc_macro_mc_backtest_2026-10-07.json"
OUT_MD = BASE / "AUTOBTC_MACRO_MC_BACKTEST_2026-10-07.md"
ENTRY_PRICE = 0.55
FEE_RATE = 0.072
SIMULATIONS = 50_000
RNG_SEED = 2601007
# Polymarket renamed this otherwise equivalent BTC 15-minute Up/Down market
# family on 2025-10-09.  Retain both slugs to cover the full archive.
BTC_15M_SLUG = r"^btc-(?:updown|up-or-down)-15m-\d+$"


def wilson_low(wins: int, n: int) -> float:
    if not n:
        return 0.0
    z, p = 1.96, wins / n
    denominator = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (centre - spread) / denominator


def load_frame() -> pd.DataFrame:
    with gzip.open(DATA, "rt", encoding="utf-8") as handle:
        rows = json.load(handle)
    df = pd.DataFrame(rows, columns=[
        "ts_ms", "open", "high", "low", "close", "volume", "close_ms",
        "quote_volume", "trades", "taker_base", "taker_quote", "ignore",
    ])
    for name in ("open", "high", "low", "close", "volume"):
        df[name] = pd.to_numeric(df[name], errors="coerce")
    df["ts"] = pd.to_datetime(df["ts_ms"].astype("int64"), unit="ms", utc=True)
    return df.dropna(subset=["open", "high", "low", "close", "volume"]).set_index("ts").sort_index()


def indicators(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    close = out["close"]
    out["sma5"] = close.rolling(5).mean()
    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    out["bb_upper"], out["bb_lower"] = mid + 2.25 * std, mid - 2.25 * std
    delta = close.diff()
    up, down = delta.clip(lower=0), -delta.clip(upper=0)
    avg_up = up.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    avg_down = down.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rsi = 100 - 100 / (1 + avg_up / avg_down.replace(0, np.nan))
    stoch = (rsi - rsi.rolling(14).min()) / (rsi.rolling(14).max() - rsi.rolling(14).min()) * 100
    out["stoch_k"] = stoch.rolling(3).mean()
    out["vol_ratio"] = out["volume"] / out["volume"].rolling(20).mean()
    return out


def macro_labels(frame: pd.DataFrame, rule: str) -> pd.Series:
    """Generate labels using only fully completed 4h / daily candles."""
    close_ends = frame["close"].copy()
    close_ends.index = close_ends.index + pd.Timedelta(minutes=15)
    higher = close_ends.resample(rule, label="right", closed="right").last().dropna()
    sma20, sma50 = higher.rolling(20).mean(), higher.rolling(50).mean()
    prior50 = sma50.shift(5)
    label = pd.Series("transition", index=higher.index, dtype="object")
    label.loc[(higher > sma20) & (sma20 > sma50) & ((sma20 - sma50) / sma50 >= .002) & (sma50 > prior50)] = "bull_trend"
    label.loc[(higher < sma20) & (sma20 < sma50) & ((sma20 - sma50) / sma50 <= -.002) & (sma50 < prior50)] = "bear_trend"
    label.loc[((higher - sma20).abs() / sma20 <= .006) & (((sma20 - sma50).abs() / sma50) <= .003)] = "range"
    return label


def market_data() -> pd.DataFrame:
    """Load every locally captured, resolved BTC 15m contract.

    The older trade sample held only markets with captured trades.  This uses
    the full resolved-market archive and reads the settled Up price directly.
    """
    raw = pd.read_parquet(MARKETS, columns=["slug", "outcomes", "outcome_prices"])
    raw = raw[raw["slug"].str.match(BTC_15M_SLUG, na=False)].drop_duplicates("slug").copy()

    def up_won(row: pd.Series) -> bool | None:
        try:
            outcomes, prices = json.loads(row["outcomes"]), json.loads(row["outcome_prices"])
            index = [str(item).lower() for item in outcomes].index("up")
            price = float(prices[index])
            return True if price >= .95 else False if price <= .05 else None
        except (ValueError, TypeError, json.JSONDecodeError):
            return None

    raw["up_won"] = raw.apply(up_won, axis=1)
    raw = raw.dropna(subset=["up_won"])
    raw["up_won"] = raw["up_won"].astype(bool)
    raw["start_s"] = raw["slug"].str.extract(r"(\d+)$")[0].astype("int64")
    raw["signal_ts"] = pd.to_datetime(raw["start_s"] - 900, unit="s", utc=True)
    return raw.sort_values("start_s").reset_index(drop=True)


def signal_sides(frame: pd.DataFrame) -> dict[str, pd.Series]:
    sides: dict[str, pd.Series] = {}
    sma = pd.Series(0, index=frame.index, dtype="int8")
    sma.loc[frame["close"] < frame["sma5"] * .996] = 1
    sma.loc[frame["close"] > frame["sma5"] * 1.004] = -1
    sides["sma5"] = sma
    bb = pd.Series(0, index=frame.index, dtype="int8")
    bb.loc[(frame["close"] <= frame["bb_lower"]) & (frame["stoch_k"] < 30) & (frame["vol_ratio"] >= .75)] = 1
    bb.loc[(frame["close"] >= frame["bb_upper"]) & (frame["stoch_k"] > 70) & (frame["vol_ratio"] >= .75)] = -1
    sides["bb_stoch"] = bb
    rsi = 100 - 100 / (1 + frame["close"].diff().clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean() /
                       (-frame["close"].diff().clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean().replace(0, np.nan))
    standalone = pd.Series(0, index=frame.index, dtype="int8")
    standalone.loc[rsi < 30] = 1
    standalone.loc[rsi > 70] = -1
    sides["rsi_standalone"] = standalone
    return sides


def filter_by_macro(rows: pd.DataFrame, side: pd.Series, mode: str = "strict") -> pd.DataFrame:
    sampled = rows.copy()
    sampled["side"] = sampled["signal_ts"].map(side).fillna(0).astype(int)
    if mode == "strict":
        # Reversion long allowed only when both macro frames support it;
        # symmetric for a contrarian short.
        up_ok = sampled["macro_4h"].isin(["bull_trend", "range"]) & sampled["macro_daily"].isin(["bull_trend", "range"])
        down_ok = sampled["macro_4h"].isin(["bear_trend", "range"]) & sampled["macro_daily"].isin(["bear_trend", "range"])
    elif mode == "avoid_aligned_adverse":
        # Block only a clearly aligned higher-timeframe continuation regime.
        up_ok = ~((sampled["macro_4h"] == "bear_trend") & (sampled["macro_daily"] == "bear_trend"))
        down_ok = ~((sampled["macro_4h"] == "bull_trend") & (sampled["macro_daily"] == "bull_trend"))
    elif mode == "avoid_any_adverse":
        # More conservative: either higher frame opposing the reversal blocks it.
        up_ok = ~((sampled["macro_4h"] == "bear_trend") | (sampled["macro_daily"] == "bear_trend"))
        down_ok = ~((sampled["macro_4h"] == "bull_trend") | (sampled["macro_daily"] == "bull_trend"))
    else:
        raise ValueError(mode)
    sampled.loc[((sampled["side"] == 1) & ~up_ok) | ((sampled["side"] == -1) & ~down_ok), "side"] = 0
    return sampled


def score(sampled: pd.DataFrame, with_mc: bool = True) -> dict[str, object]:
    data = sampled[sampled["side"] != 0].copy()
    n = len(data)
    wins = int(((data["side"] == 1) == data["up_won"]).sum())
    wr = wins / n if n else 0.0
    fee = FEE_RATE * (1 - ENTRY_PRICE)
    win_net, loss_net = 1 / ENTRY_PRICE - 1 - fee, -1 - fee
    outcomes = np.where((data["side"] == 1) == data["up_won"], win_net, loss_net)
    result: dict[str, object] = {
        "n": int(n), "wins": wins, "losses": int(n - wins), "wr": round(wr, 6),
        "wilson_95_low": round(wilson_low(wins, n), 6),
        "ev_per_1usdc": round(float(np.mean(outcomes)) if n else 0.0, 6),
        "breakeven_wr": round(-loss_net / (win_net - loss_net), 6),
    }
    if not n or not with_mc:
        return result
    rng = np.random.default_rng(RNG_SEED)
    paths = rng.choice(outcomes, size=(SIMULATIONS, n), replace=True)
    totals = paths.sum(axis=1)
    equity = paths.cumsum(axis=1)
    drawdowns = (np.maximum.accumulate(equity, axis=1) - equity).max(axis=1)
    result["monte_carlo"] = {
        "simulations": SIMULATIONS,
        "trades_per_path": int(n),
        "p_profit": round(float(np.mean(totals > 0)), 6),
        "p_loss": round(float(np.mean(totals < 0)), 6),
        "pnl_p05": round(float(np.quantile(totals, .05)), 4),
        "pnl_p50": round(float(np.quantile(totals, .50)), 4),
        "pnl_p95": round(float(np.quantile(totals, .95)), 4),
        "max_drawdown_p95": round(float(np.quantile(drawdowns, .95)), 4),
    }
    return result


def main() -> None:
    frame = indicators(load_frame())
    markets = market_data()
    label_4h, label_day = macro_labels(frame, "4h"), macro_labels(frame, "1D")
    signal_index = pd.DatetimeIndex(markets["signal_ts"])
    # As-of lookup keeps only higher-timeframe candles that closed at or before the signal.
    markets["macro_4h"] = label_4h.reindex(signal_index, method="ffill").fillna("unknown").to_numpy()
    markets["macro_daily"] = label_day.reindex(signal_index, method="ffill").fillna("unknown").to_numpy()
    sides = signal_sides(frame)
    variants: dict[str, pd.DataFrame] = {}
    for name, side in sides.items():
        base = markets.copy()
        base["side"] = base["signal_ts"].map(side).fillna(0).astype(int)
        variants[f"{name}_base"] = base
        variants[f"{name}_macro_strict"] = filter_by_macro(markets, side, "strict")
        variants[f"{name}_macro_avoid_aligned_adverse"] = filter_by_macro(markets, side, "avoid_aligned_adverse")
        variants[f"{name}_macro_avoid_any_adverse"] = filter_by_macro(markets, side, "avoid_any_adverse")
    result = {
        "method": {
            "asset": "BTC only", "outcomes": "captured resolved Polymarket BTC 15m markets",
            "signal_timing": "last completed 15m candle before market start",
            "macro_timing": "last fully completed 4h and 1d candles before signal",
            "entry_price": ENTRY_PRICE, "fee_rate": FEE_RATE,
            "monte_carlo": "50,000 bootstrap paths of each variant's realized net outcomes; outputs describe sequence risk, not a future forecast",
            "oi": "excluded from historical score because Binance public OI history retains only 30 days; it is being collected forward",
        },
        "data": {"markets": int(len(markets)), "start": str(markets.signal_ts.min()), "end": str(markets.signal_ts.max())},
        "variants": {},
    }
    split_points = np.linspace(0, len(markets), 4, dtype=int)
    for name, data in variants.items():
        result["variants"][name] = {
            "all": score(data),
            "chronological_folds": [
                score(data.iloc[split_points[i]:split_points[i + 1]], with_mc=False)
                for i in range(3)
            ],
        }
    OUT_JSON.write_text(json.dumps(result, indent=2), encoding="utf-8")
    lines = [
        "# AutoBTC macro-regime and Monte Carlo backtest - 2026-10-07", "",
        "BTC-only research using captured, resolved Polymarket BTC 15-minute markets. No live orders.",
        f"Universe: {len(markets):,} resolved contracts from {markets.signal_ts.min():%Y-%m-%d} through {markets.signal_ts.max():%Y-%m-%d}; both the legacy and renamed 15-minute BTC Up/Down slug families are included.", "",
        "The `macro_strict` variants retain a contrarian UP only when both completed 4h and daily labels are bull/range; they retain a contrarian DOWN only when both are bear/range. `macro_avoid_aligned_adverse` blocks only two-frame adverse trends; `macro_avoid_any_adverse` blocks either adverse frame. These are fixed hypotheses, not optimised thresholds.", "",
        "OI is not scored historically because Binance's public OI endpoint only retains 30 days. Forward OI collection is separate.", "",
        "| Variant | N | WR | Wilson low | EV / $1 | Final-fold EV | MC P(profit) | Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for name, bundle in result["variants"].items():
        value = bundle["all"]
        mc = value.get("monte_carlo", {})
        final_fold = bundle["chronological_folds"][-1]
        approved = (value["n"] >= 30 and value["ev_per_1usdc"] > 0 and
                    value["wilson_95_low"] > value["breakeven_wr"] and
                    final_fold["ev_per_1usdc"] > 0)
        lines.append(f"| {name} | {value['n']} | {value['wr']:.1%} | {value['wilson_95_low']:.1%} | ${value['ev_per_1usdc']:+.4f} | ${final_fold['ev_per_1usdc']:+.4f} | {mc.get('p_profit', 0):.1%} | {'PROMOTE' if approved else 'REJECT'} |")
    lines.extend(["", "## Monte Carlo interpretation", "", "Each path resamples the realized per-trade net outcomes with replacement over the same number of trades. The 95th percentile maximum drawdown is measured in $1 entry units. It cannot remove the small-sample uncertainty represented by the Wilson bound.", ""])
    for name, bundle in result["variants"].items():
        mc = bundle["all"].get("monte_carlo")
        if mc:
            lines.append(f"- **{name}:** PnL p05/p50/p95 = ${mc['pnl_p05']:+.2f}/${mc['pnl_p50']:+.2f}/${mc['pnl_p95']:+.2f}; P(loss)={mc['p_loss']:.1%}; 95th-percentile max drawdown=${mc['max_drawdown_p95']:.2f}.")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
