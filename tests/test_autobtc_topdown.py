import asyncio

from core.autobtc_topdown import (
    TIMEFRAMES, build_topdown_context, describe_signal_alignment,
    summarize_timeframe,
)
from engine.modules.auto_btc import AutoBTC


def _bars(step=1_000_000):
    return [
        {"close_ts": (index + 1) * step, "close": 100 + index}
        for index in range(20)
    ]


def test_monthly_view_excludes_forming_bar_and_updates_after_close():
    bars = _bars() + [{"close_ts": 21_000_000, "close": 50_000}]
    before = summarize_timeframe(bars, 20_500_000)
    after = summarize_timeframe(bars, 21_000_001)
    assert before["bias"] == "UP"
    assert before["close"] == 119
    assert before["closed_at_ms"] == 20_000_000
    assert after["bias"] == "UP"  # large just-closed move is a new UP bar
    assert after["close"] == 50_000


def test_topdown_preserves_daily_bias_and_cross_timeframe_conflict():
    summaries = {frame: {"bias": "UP", "closed_at_ms": 1} for frame in TIMEFRAMES}
    summaries["1M"] = {"bias": "DOWN", "closed_at_ms": 1}
    summaries["4h"] = {"bias": "DOWN", "closed_at_ms": 1}
    context = build_topdown_context("BTCUSDT", summaries, 10)
    signal = describe_signal_alignment(context, "DOWN")
    assert context["daily_bias"] == "UP"
    assert context["macro_alignment"] == "COUNTERTREND"
    assert signal["daily_relation"] == "AGAINST_DAILY"
    assert signal["confirming_timeframes"] == 1
    assert signal["opposing_timeframes"] == 3


def test_higher_timeframe_cache_expires_only_after_forming_candle_close():
    bot = AutoBTC.__new__(AutoBTC)
    bot._topdown_cache = {}
    calls = []

    async def fetch(interval, limit, symbol):
        calls.append((interval, limit, symbol))
        return _bars() + [{"close_ts": 21_000_000, "close": 120}]

    bot._fetch_candles = fetch
    first = asyncio.run(bot._get_higher_timeframe("BTCUSDT", "1M", 20_500_000))
    second = asyncio.run(bot._get_higher_timeframe("BTCUSDT", "1M", 20_900_000))
    third = asyncio.run(bot._get_higher_timeframe("BTCUSDT", "1M", 21_000_001))
    assert first is second
    assert third["closed_at_ms"] == 21_000_000
    assert calls == [("1M", 22, "BTCUSDT"), ("1M", 22, "BTCUSDT")]


def test_missing_closed_history_is_explicitly_unavailable():
    context = build_topdown_context(
        "BTCUSDT", {"1d": summarize_timeframe(_bars()[:2], 4_000_000)}, 4_000_000,
    )
    assert context["daily_bias"] == "UNAVAILABLE"
    assert context["macro_alignment"] == "UNAVAILABLE"
    assert context["complete"] is False
    assert "1d" in context["missing_timeframes"]
    assert describe_signal_alignment(context, "UP")["daily_relation"] == "UNSCORED"


def test_asset_evaluation_reads_macro_first_and_skips_without_complete_view():
    bot = AutoBTC.__new__(AutoBTC)
    calls = []
    statuses = []

    async def higher(symbol, interval, _now_ms):
        calls.append(interval)
        return {"bias": "UNAVAILABLE", "closed_at_ms": None}

    async def candles(interval, limit, symbol):
        calls.append(interval)
        return [
            {"close_ts": index + 1, "close": 100 + index}
            for index in range(limit)
        ]

    bot._get_higher_timeframe = higher
    bot._fetch_candles = candles
    bot._write_status = lambda **fields: statuses.append(fields)
    bot._get_signals = lambda *_args: (_ for _ in ()).throw(
        AssertionError("signals must not run without the macro view")
    )

    asyncio.run(bot._evaluate_signals_for_asset(
        "BTC", {"symbol": "BTCUSDT", "market_kw": ["btc"]},
    ))

    assert calls[:5] == ["1M", "1w", "1d", "4h", "1h"]
    assert set(calls[5:]) == {"15m", "5m"}
    assert statuses[-1]["last_action"] == "skip_topdown_unavailable"
