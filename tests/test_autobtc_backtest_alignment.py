import random

import pandas as pd
import pytest

from engine.modules.auto_btc import AutoBTC
from research.validate_autobtc_actual_markets import indicators


def test_vectorized_backtest_indicators_match_runtime_on_completed_candles():
    rng = random.Random(25)
    closes = [100.0]
    for _ in range(99):
        closes.append(closes[-1] + rng.uniform(-1, 1))
    volumes = [100 + rng.randrange(100) for _ in closes]
    frame = pd.DataFrame({
        "close": closes,
        "high": [value + 0.4 for value in closes],
        "low": [value - 0.4 for value in closes],
        "volume": volumes,
    })
    out = indicators(frame).iloc[-1]
    runtime = object.__new__(AutoBTC)
    candles = frame.to_dict("records")

    assert out["stoch_k"] == pytest.approx(runtime._calc_stochrsi(closes))
    assert out["sma5"] == pytest.approx(runtime._calc_sma(closes, 5))
    assert out["atr_pct"] == pytest.approx(runtime._calc_atr(candles, 14) / closes[-1])
    assert out["vol_ratio"] == pytest.approx(volumes[-1] / runtime._calc_vol_ma(volumes[:-1], 20))
