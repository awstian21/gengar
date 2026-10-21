"""Reproducible, offline validation of 15-minute Up/Down strategies.

This is deliberately a *settlement* backtest.  It uses resolved Polymarket
markets from the recovered TAR and locally stored spot candles.  The archive
does not contain historical CLOB books, therefore it does not claim to replay
an executable fill: the entry-price/fee results are explicit scenarios.

Run from the repository root:
    .\\.venv-local311\\Scripts\\python.exe research\\backtest_tar_walkforward.py
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
MARKETS_DIR = ROOT / "research" / "_tar_extract" / "data" / "polymarket" / "markets"
OUTPUT_JSON = ROOT / "research" / "tar_walkforward_backtest_2026-10-21.json"
OUTPUT_MD = ROOT / "research" / "TAR_WALKFORWARD_BACKTEST_2026-10-21.md"

ASSETS = {"BTC": "btc", "ETH": "eth", "SOL": "sol", "XRP": "xrp"}
FEE_RATE = 0.07  # Polymarket crypto taker rate; see report source link.
ENTRY_SCENARIOS = (0.45, 0.50, 0.55, 0.60)
BOOTSTRAP_PATHS = 10_000
BOOTSTRAP_TRADES = 100
BLOCK_LENGTH = 8  # two hours of adjacent 15m contracts
RNG_SEED = 20261021


@dataclass(frozen=True)
class Signal:
    name: str
    direction: str


def winner_from_prices(outcomes: str, prices: str) -> str | None:
    """Return UP/DOWN only for a clean binary, fully resolved record."""
    try:
        labels = json.loads(outcomes)
        values = [float(value) for value in json.loads(prices)]
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if len(labels) != 2 or len(values) != 2:
        return None
    winner = int(np.argmax(values))
    if values[winner] < 0.999 or values[1 - winner] > 0.001:
        return None
    label = str(labels[winner]).strip().upper()
    return label if label in {"UP", "DOWN"} else None


def load_resolved_15m_markets() -> pd.DataFrame:
    """Load only the timestamped 15m contracts; exclude hourly/4h lookalikes."""
    frames: list[pd.DataFrame] = []
    slug_pattern = re.compile(r"^(btc|eth|sol|xrp)-updown-15m-(\d+)$")
    columns = ["id", "slug", "outcomes", "outcome_prices", "volume", "closed", "end_date"]
    for parquet in sorted(MARKETS_DIR.glob("*.parquet")):
        part = pd.read_parquet(parquet, columns=columns)
        matched = part["slug"].str.extract(slug_pattern, expand=True)
        part = part.loc[matched[0].notna() & part["closed"].eq(True)].copy()
        if part.empty:
            continue
        part["asset"] = matched.loc[part.index, 0].str.upper().to_numpy()
        part["slug_end_epoch"] = pd.to_numeric(matched.loc[part.index, 1], errors="coerce")
        frames.append(part)
    if not frames:
        raise RuntimeError(f"No 15m Up/Down markets found below {MARKETS_DIR}")
    markets = pd.concat(frames, ignore_index=True)
    markets["end_date"] = pd.to_datetime(markets["end_date"], utc=True)
    markets["slug_start"] = pd.to_datetime(markets["slug_end_epoch"], unit="s", utc=True)
    # The timestamp embedded in official ``*-updown-15m-*`` slugs is the
    # opening instant. A corrupt/renamed record cannot be safely aligned.
    markets = markets.loc[
        ((markets["end_date"] - markets["slug_start"]) - pd.Timedelta(minutes=15)).abs() <= pd.Timedelta("1min")
    ].copy()
    markets["winner"] = [winner_from_prices(a, b) for a, b in zip(markets.outcomes, markets.outcome_prices)]
    markets = markets.dropna(subset=["winner", "end_date"])
    # Some TAR snapshots contain duplicate versions. Keep the liquid version,
    # never count duplicate settlements as independent evidence.
    markets = markets.sort_values(["asset", "end_date", "volume", "id"], ascending=[True, True, False, False])
    markets = markets.drop_duplicates(["asset", "end_date"], keep="first")
    markets["start"] = markets["slug_start"]
    return markets.sort_values(["asset", "start"]).reset_index(drop=True)


def load_candles(asset: str) -> pd.DataFrame:
    candles = pd.read_parquet(ROOT / "research" / f"{ASSETS[asset]}_ohlcv_15m.parquet").copy()
    candles["ts"] = pd.to_datetime(candles["ts"], utc=True)
    candles = candles.sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    # Recalculate the two inputs where old files may omit them, and use only
    # information known by the previous finished 15m bar.
    if "sma5" not in candles:
        candles["sma5"] = candles["close"].rolling(5).mean()
    if "vol_ratio" not in candles:
        candles["vol_ratio"] = candles["volume"] / candles["volume"].rolling(20).mean()
    return candles


def signals(row: pd.Series) -> list[Signal]:
    """The existing 15m strategy definitions, frozen before this evaluation."""
    result: list[Signal] = []
    close = float(row["close"])
    rsi = float(row["rsi14"])
    stoch = float(row["stochrsi_k"])
    vol_ok = float(row["vol_ratio"]) >= 0.75
    if rsi < 30:
        result.append(Signal("RSI14_30_70", "UP"))
    elif rsi > 70:
        result.append(Signal("RSI14_30_70", "DOWN"))
    deviation = (close - float(row["sma5"])) / float(row["sma5"])
    if deviation < -0.004:
        result.append(Signal("SMA5_0P4", "UP"))
    elif deviation > 0.004:
        result.append(Signal("SMA5_0P4", "DOWN"))
    if vol_ok and close <= float(row["bb_lower"]) and stoch < 30:
        result.append(Signal("BB_STOCH_VOL", "UP"))
    elif vol_ok and close >= float(row["bb_upper"]) and stoch > 70:
        result.append(Signal("BB_STOCH_VOL", "DOWN"))
    return result


def build_trades(markets: pd.DataFrame, asset: str) -> pd.DataFrame:
    candles = load_candles(asset)
    required = ["close", "rsi14", "stochrsi_k", "bb_lower", "bb_upper", "vol_ratio", "sma5"]
    rows: list[dict] = []
    asset_markets = markets.loc[markets.asset.eq(asset)].copy()
    # merge_asof uses only a candle strictly before the contract starts. It is
    # intentionally conservative about candle timestamp conventions.
    left = asset_markets.sort_values("start").copy()
    right = candles.loc[candles[required].notna().all(axis=1), ["ts", *required]].sort_values("ts").copy()
    # Pandas preserves the source timestamp resolution (ms versus ns).  asof
    # requires an exact dtype match even though both are UTC instants.
    left["start"] = left["start"].astype("datetime64[ns, UTC]")
    right["ts"] = right["ts"].astype("datetime64[ns, UTC]")
    aligned = pd.merge_asof(left, right, left_on="start", right_on="ts", direction="backward", allow_exact_matches=False)
    aligned = aligned.loc[aligned.ts.notna()]
    # Vectorised construction avoids turning tens of thousands of rows into
    # Python Series one by one.  It has exactly the same frozen thresholds as
    # ``signals`` above, which remains useful for unit-level inspection.
    deviation = (aligned["close"] - aligned["sma5"]) / aligned["sma5"]
    definitions = [
        ("RSI14_30_70", aligned["rsi14"] < 30, aligned["rsi14"] > 70),
        ("SMA5_0P4", deviation < -0.004, deviation > 0.004),
        (
            "BB_STOCH_VOL",
            (aligned["vol_ratio"] >= 0.75) & (aligned["close"] <= aligned["bb_lower"]) & (aligned["stochrsi_k"] < 30),
            (aligned["vol_ratio"] >= 0.75) & (aligned["close"] >= aligned["bb_upper"]) & (aligned["stochrsi_k"] > 70),
        ),
    ]
    base = aligned[["winner", "start", "end_date", "id"]].rename(columns={"end_date": "end", "id": "market_id"})
    output: list[pd.DataFrame] = []
    for name, up, down in definitions:
        selected = pd.concat([
            base.loc[up].assign(strategy=name, direction="UP"),
            base.loc[down].assign(strategy=name, direction="DOWN"),
        ], ignore_index=True)
        if selected.empty:
            continue
        selected["asset"] = asset
        selected["market_id"] = selected["market_id"].astype(str)
        selected["won"] = selected["direction"].eq(selected["winner"])
        output.append(selected[["asset", "strategy", "direction", "winner", "won", "start", "end", "market_id"]])
    return pd.concat(output, ignore_index=True) if output else pd.DataFrame()


def pnl_per_stake(won: np.ndarray, entry_price: float) -> np.ndarray:
    """$1 risk per contract; fee formula is C*rate*p*(1-p)."""
    fee = FEE_RATE * (1.0 - entry_price)
    return np.where(won, (1.0 / entry_price) - 1.0 - fee, -1.0 - fee)


def wilson_lower(wins: int, n: int) -> float:
    if n == 0:
        return float("nan")
    z = 1.959963984540054
    p = wins / n
    return (p + z*z/(2*n) - z*np.sqrt(p*(1-p)/n + z*z/(4*n*n))) / (1 + z*z/n)


def block_bootstrap(returns: np.ndarray, rng: np.random.Generator) -> dict[str, float] | None:
    if len(returns) < BLOCK_LENGTH:
        return None
    starts = rng.integers(0, len(returns), size=(BOOTSTRAP_PATHS, int(np.ceil(BOOTSTRAP_TRADES / BLOCK_LENGTH))))
    offsets = np.arange(BLOCK_LENGTH)
    sampled = returns[(starts[:, :, None] + offsets) % len(returns)].reshape(BOOTSTRAP_PATHS, -1)[:, :BOOTSTRAP_TRADES]
    totals = sampled.sum(axis=1)
    return {
        "trades": BOOTSTRAP_TRADES,
        "paths": BOOTSTRAP_PATHS,
        "block_length": BLOCK_LENGTH,
        "p05": round(float(np.quantile(totals, 0.05)), 4),
        "median": round(float(np.median(totals)), 4),
        "p95": round(float(np.quantile(totals, 0.95)), 4),
        "probability_loss": round(float(np.mean(totals < 0)), 4),
    }


def summarize(trades: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    rows: list[dict] = []
    mc_rows: list[dict] = []
    rng = np.random.default_rng(RNG_SEED)
    for (asset, strategy), group in trades.groupby(["asset", "strategy"], sort=True):
        group = group.sort_values("start")
        n = len(group)
        wins = int(group.won.sum())
        base = {
            "asset": asset, "strategy": strategy, "trades": n, "wins": wins,
            "win_rate": round(wins / n, 4), "wilson_95_lower": round(wilson_lower(wins, n), 4),
            "first": group.start.iloc[0], "last": group.end.iloc[-1],
        }
        for price in ENTRY_SCENARIOS:
            returns = pnl_per_stake(group.won.to_numpy(bool), price)
            rows.append({**base, "entry_price": price, "roi_per_stake": round(float(returns.mean()), 4)})
        # Use the central, still synthetic, price case only for the MC summary.
        mc = block_bootstrap(pnl_per_stake(group.won.to_numpy(bool), 0.50), rng)
        if mc:
            mc_rows.append({"asset": asset, "strategy": strategy, **mc})
    return rows, mc_rows


def walk_forward(trades: pd.DataFrame) -> list[dict]:
    """Four chronological, non-overlapping OOS blocks; no parameter selection."""
    output: list[dict] = []
    for (asset, strategy), group in trades.groupby(["asset", "strategy"], sort=True):
        group = group.sort_values("start").reset_index(drop=True)
        for index, positions in enumerate(np.array_split(np.arange(len(group)), 4), start=1):
            fold = group.iloc[positions]
            if fold.empty:
                continue
            won = fold.won.to_numpy(bool)
            output.append({
                "asset": asset, "strategy": strategy, "fold": index, "trades": len(fold),
                "win_rate": round(float(won.mean()), 4),
                "roi_at_0p50": round(float(pnl_per_stake(won, 0.50).mean()), 4),
                "from": fold.start.iloc[0], "to": fold.end.iloc[-1],
            })
    return output


def markdown(markets: pd.DataFrame, trades: pd.DataFrame, results: list[dict], folds: list[dict], mc: list[dict]) -> str:
    report_date = "2026-10-21"
    lines = [
        f"# TAR resolved-market walk-forward backtest — {report_date}",
        "",
        "## Verdict",
        "",
        "This is a materially longer, independent settlement check, but it is **not an executable-PnL certification**: the recovered TAR has resolved outcomes and market metadata, not historical CLOB asks/bids, fills, cancellations or token price paths. No strategy is promoted to live from this report.",
        "",
        "The calculation freezes the existing AutoBTC 15m thresholds (RSI 30/70, SMA5 deviation 0.4%, BB(20,2.25)+StochRSI 30/70+volume ratio >=0.75), takes the latest fully previous local candle, and scores the direction against the actual resolved Up/Down outcome in the TAR. Contracts are 15-minute timestamped slugs only; duplicates are removed by asset/end time.",
        "",
        "## Coverage",
        "",
        f"- Resolved deduplicated 15m markets in TAR: **{len(markets):,}**.",
        f"- Signal observations after strict candle alignment: **{len(trades):,}**.",
        f"- TAR 15m schedule span: `{markets.start.min().isoformat()}` to `{markets.end_date.max().isoformat()}`.",
        f"- Signal-observation span after local OHLCV alignment: `{pd.to_datetime(trades.start, utc=True).min().isoformat()}` to `{pd.to_datetime(trades.end, utc=True).max().isoformat()}`.",
        "- Entry price scenarios are assumptions. Fees use Polymarket's documented crypto taker formula/rate; maker fees, spread, queue position and failed FOK/FAK orders are not observable in the TAR.",
        "",
        "## Full-sample settlement results",
        "",
        "| Asset | Strategy | N | Win rate | 95% Wilson lower | ROI/stake @ 0.45 | @ 0.50 | @ 0.55 | @ 0.60 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    indexed = {(r["asset"], r["strategy"], r["entry_price"]): r for r in results}
    for asset, strategy in sorted({(r["asset"], r["strategy"]) for r in results}):
        rs = indexed[asset, strategy, 0.50]
        values = [indexed[asset, strategy, p]["roi_per_stake"] for p in ENTRY_SCENARIOS]
        lines.append(f"| {asset} | {strategy} | {rs['trades']} | {rs['win_rate']:.1%} | {rs['wilson_95_lower']:.1%} | " + " | ".join(f"{x:.1%}" for x in values) + " |")
    lines += [
        "",
        "`ROI/stake` means expected net return per $1 risked under a constant assumed entry price—not a return on deployed bankroll. The 0.50 column is the central sensitivity, not a reconstructed historical quote.",
        "",
        "## Chronological walk-forward folds (0.50 assumed entry)",
        "",
        "Each row is one independent chronological quarter of that strategy's signal stream. Parameters were not selected on these folds.",
        "",
        "| Asset | Strategy | Fold | N | Win rate | ROI/stake |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for fold in folds:
        lines.append(f"| {fold['asset']} | {fold['strategy']} | {fold['fold']} | {fold['trades']} | {fold['win_rate']:.1%} | {fold['roi_at_0p50']:.1%} |")
    lines += [
        "",
        "## Monte Carlo: 100 future signals at 0.50 assumed entry",
        "",
        "10,000 moving-block bootstrap paths, eight adjacent 15m contracts per block, seed 20261021. This resamples the observed outcome sequence to retain short serial dependence; it does not forecast liquidity or regime changes.",
        "",
        "| Asset | Strategy | N observed | P5 net $/100 $1-stake trades | Median | P95 | P(net loss) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in mc:
        n = indexed[row["asset"], row["strategy"], 0.50]["trades"]
        lines.append(f"| {row['asset']} | {row['strategy']} | {n} | {row['p05']:.2f} | {row['median']:.2f} | {row['p95']:.2f} | {row['probability_loss']:.1%} |")
    lines += [
        "",
        "## Decision gate",
        "",
        "A live candidate needs all of: sufficient independent market samples, positive *out-of-sample* results after observed quote/fill data and fees, stable walk-forward folds, and a lower confidence bound above its price-dependent break-even. This archive alone cannot supply the execution evidence. The appropriate next dataset is the token-level CLOB price history plus actual fills/order events keyed to these `market_id` values.",
        "",
        "## Provenance",
        "",
        "- Inputs: `research/_tar_extract/data/polymarket/markets/*.parquet` and `research/{btc,eth,sol,xrp}_ohlcv_15m.parquet`.",
        "- Reproduce: `.\\.venv-local311\\Scripts\\python.exe research\\backtest_tar_walkforward.py`.",
        "- Fee reference: Polymarket Help Center, [Trading fees](https://help.polymarket.com/en/articles/13364478-trading-fees).",
        "- Overfitting reference: Bailey et al., [The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf).",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    markets = load_resolved_15m_markets()
    trade_frames = [build_trades(markets, asset) for asset in ASSETS]
    trades = pd.concat([frame for frame in trade_frames if not frame.empty], ignore_index=True)
    if trades.empty:
        raise RuntimeError("No signals could be aligned to resolved markets")
    results, mc = summarize(trades)
    folds = walk_forward(trades)
    payload = {
        "method": "resolved TAR settlement + locally available preceding 15m candle; price scenarios are synthetic",
        "fee_rate": FEE_RATE,
        "entry_scenarios": ENTRY_SCENARIOS,
        "markets": int(len(markets)),
        "signals": int(len(trades)),
        "results": results,
        "walk_forward": folds,
        "monte_carlo": mc,
    }
    OUTPUT_JSON.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    OUTPUT_MD.write_text(markdown(markets, trades, results, folds, mc), encoding="utf-8")
    print(f"resolved_markets={len(markets)} signals={len(trades)}")
    print(f"wrote {OUTPUT_JSON.relative_to(ROOT)}")
    print(f"wrote {OUTPUT_MD.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
