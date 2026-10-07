"""Read-only validation of the fixed GOLD perps candidate on Polymarket data.

Downloads public GOLD-USD candles and funding from the official Polymarket SDK,
then applies the already-fixed prop-firm rule.  It does not authenticate or
place orders.  The costs are deliberately conservative proxies until the
exchange exposes a usable commodity fee schedule and historical fills.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from polymarket import AsyncPublicClient

from backtest_gold_perp_adaptation import DEFAULT_DATA, PARAMETERS, metrics, prepare, simulate


BASE = Path(__file__).resolve().parent
INSTRUMENT_ID = 2  # GOLD-USD; checked against the public instruments endpoint.
DAYS = 60
FEE_PER_SIDE = 0.00045
SLIPPAGE_PER_SIDE = 0.00020
N_BOOTSTRAPS = 10_000
SEED = 20261007


async def fetch_native() -> tuple[pd.DataFrame, pd.DataFrame]:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=DAYS)
    candles, funding = [], []
    async with AsyncPublicClient() as client:
        instruments = await client.fetch_perps_instruments(instrument_id=INSTRUMENT_ID)
        if len(instruments) != 1 or instruments[0].symbol != "GOLD-USD":
            raise RuntimeError("public Perps instruments endpoint did not return GOLD-USD")
        async for page in client.list_perps_candles(
            instrument_id=INSTRUMENT_ID, interval="1h", start=start, end=end
        ):
            candles.extend(page.items)
        async for page in client.list_perps_funding_history(
            instrument_id=INSTRUMENT_ID, start=start, end=end
        ):
            funding.extend(page.items)
            # The public endpoint rate-limits deep funding pagination.  Its
            # newest page is sufficient for the short native cross-check;
            # missing older values deliberately become unavailable rather
            # than triggering retries that could obscure the limitation.
            break
    bars = pd.DataFrame(
        [{"open_time": int(x.timestamp.timestamp() * 1000), "open": float(x.open),
          "high": float(x.high), "low": float(x.low), "close": float(x.close),
          "volume": float(x.volume), "trades": int(x.trades)} for x in candles]
    ).drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)
    rates = pd.DataFrame(
        [{"open_time": int(x.timestamp.timestamp() * 1000), "funding_rate": float(x.funding_rate)} for x in funding]
    ).drop_duplicates("open_time").sort_values("open_time")
    return bars, rates


def apply_funding_gate(x: pd.DataFrame, rates: pd.DataFrame) -> pd.DataFrame:
    """Block a breakout only when its same-side hourly funding is extreme.

    The 95th percentile is shifted one bar so the gate cannot see current or
    future funding.  This is an exploratory gate, reported separately.
    """
    out = x.merge(rates, on="open_time", how="left")
    out["funding_rate"] = out["funding_rate"].ffill().fillna(0.0)
    threshold = out["funding_rate"].abs().shift(1).rolling(168, min_periods=72).quantile(0.95)
    crowded_long = (out["funding_rate"] > threshold) & (out["funding_rate"] > 0)
    crowded_short = (out["funding_rate"] < -threshold) & (out["funding_rate"] < 0)
    out.loc[crowded_long, "long"] = False
    out.loc[crowded_short, "short"] = False
    return out


def split_metrics(x: pd.DataFrame) -> tuple[dict[str, dict], pd.DataFrame]:
    cut = int(len(x) * 0.70)
    train = simulate(x.iloc[:cut].reset_index(drop=True), FEE_PER_SIDE, SLIPPAGE_PER_SIDE)
    test = simulate(x.iloc[cut:].reset_index(drop=True), FEE_PER_SIDE, SLIPPAGE_PER_SIDE)
    return {"train": metrics(train), "test": metrics(test)}, test


def bootstrap(trades: pd.DataFrame) -> dict[str, float | int]:
    returns = trades["return_pct"].to_numpy(dtype=float) / 100
    if len(returns) < 2:
        return {"paths": 0, "trades_per_path": int(len(returns)), "note": "insufficient trades"}
    rng = np.random.default_rng(SEED)
    draws = rng.choice(returns, size=(N_BOOTSTRAPS, len(returns)), replace=True)
    equity = np.cumprod(1 + draws, axis=1)
    final = equity[:, -1] - 1
    peak = np.maximum.accumulate(np.column_stack([np.ones(N_BOOTSTRAPS), equity]), axis=1)[:, 1:]
    max_dd = np.max(1 - equity / peak, axis=1)
    return {
        "paths": N_BOOTSTRAPS,
        "trades_per_path": int(len(returns)),
        "probability_positive": round(float((final > 0).mean()), 4),
        "median_return_pct": round(float(np.median(final) * 100), 4),
        "p05_return_pct": round(float(np.quantile(final, 0.05) * 100), 4),
        "p95_max_drawdown_pct": round(float(np.quantile(max_dd, 0.95) * 100), 4),
        "method": "IID bootstrap of test-trade returns; not a proof of alpha",
    }


def main() -> None:
    bars, funding = asyncio.run(fetch_native())
    baseline = prepare(bars)
    gated = apply_funding_gate(baseline.copy(), funding)
    base_metrics, base_test = split_metrics(baseline)
    gate_metrics, gate_test = split_metrics(gated)
    # Same fixed rule on the external Aster XAUUSDT cache.  It remains a venue
    # proxy, but Monte Carlo over its final chronological fold is useful as a
    # stress check against the much shorter native sample.
    proxy = prepare(pd.read_csv(DEFAULT_DATA))
    proxy_cut = int(len(proxy) * 0.80)
    proxy_test = simulate(proxy.iloc[proxy_cut:].reset_index(drop=True), FEE_PER_SIDE, SLIPPAGE_PER_SIDE)
    result = {
        "source": {"venue": "Polymarket Perps public API", "instrument": "GOLD-USD", "instrument_id": INSTRUMENT_ID,
                   "hourly_candles": len(bars), "funding_points": len(funding),
                   "start": datetime.fromtimestamp(bars.open_time.min() / 1000, tz=timezone.utc).isoformat(),
                   "end": datetime.fromtimestamp(bars.open_time.max() / 1000, tz=timezone.utc).isoformat()},
        "fixed_strategy": PARAMETERS,
        "cost_proxy": {"fee_per_side": FEE_PER_SIDE, "slippage_per_side": SLIPPAGE_PER_SIDE,
                       "note": "not a substitute for historical fills or a verified commodity fee schedule"},
        "variants": {"fixed_breakout": base_metrics, "funding_crowding_gate_exploratory": gate_metrics},
        "monte_carlo_test": {"fixed_breakout": bootstrap(base_test), "funding_crowding_gate_exploratory": bootstrap(gate_test)},
        "monte_carlo_external_proxy_test": {
            "venue": "Aster XAUUSDT hourly proxy",
            "trades": int(len(proxy_test)),
            "metrics": metrics(proxy_test),
            "simulation": bootstrap(proxy_test),
        },
        "promotion": "reject_for_paper unless native OOS has >=30 trades, PF>=1.15 and t-stat>=1.96; this sample is descriptive only",
    }
    out = BASE / "gold_perps_native_validation_results.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
