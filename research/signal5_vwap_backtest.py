"""Signal 5 backtest — VWAP Trend Trading on Polymarket BTC up/down 5m/15m markets.

Inspired by:
  Paper 1: Zarattini & Aziz (2023) — VWAP Trend Trading (671% on QQQ, Sharpe 2.1)
  Paper 2: Kakushadze & Serur (2018) — §3.1 Price-momentum, §10.4 Trend-following

Adapted to crypto-updown:
  - Crypto runs 24/7 → use rolling VWAP from parquet (already computed)
  - Polymarket markets resolve in 5 or 15 min → entry at slug start_ts, exit at end_ts
  - Direction signal:
      price > VWAP → buy YES (price will go UP)
      price < VWAP → buy NO  (price will go DOWN)
  - Filter: |price - VWAP| / VWAP > THRESHOLD (avoid noise around VWAP)

Comparison baselines:
  - BB+StochRSI (existing AutoBTC Signal 1)
  - SMA cross (Signal 2)
  - RSI extremes (Signal 4)
  - Buy YES always (random benchmark)
"""

import pandas as pd
import numpy as np
import re
from collections import defaultdict

OHLCV_PATH = "D:/claude/polybot/research/btc_ohlcv_15m.parquet"
MARKETS_PATH = "D:/claude/polybot/research/resolved_markets.parquet"

SLUG_RE = re.compile(r'^btc-updown-(5m|15m)-(\d+)$')


def parse_outcome(parsed_prices):
    """Polymarket outcome_prices: [YES, NO]. [1,0] = YES won; [0,1] = NO won."""
    if parsed_prices is None or len(parsed_prices) < 2:
        return None
    try:
        a, b = float(parsed_prices[0]), float(parsed_prices[1])
        if a > 0.9 and b < 0.1:
            return "YES"  # price went UP
        if b > 0.9 and a < 0.1:
            return "NO"   # price went DOWN
    except Exception:
        pass
    return None


def load_data():
    print("Loading data...")
    ohlcv = pd.read_parquet(OHLCV_PATH)
    ohlcv["ts"] = pd.to_datetime(ohlcv["ts"], utc=True)
    ohlcv = ohlcv.set_index("ts").sort_index()
    print(f"  OHLCV: {len(ohlcv)} candles  {ohlcv.index[0]} -> {ohlcv.index[-1]}")

    rm = pd.read_parquet(MARKETS_PATH)
    btc = rm[rm["slug"].str.match(r'^btc-updown-(5m|15m)-\d+$', na=False)].copy()
    print(f"  BTC updown markets: {len(btc)}")
    return ohlcv, btc


def signal_vwap_trend(price, vwap, threshold_bps=5.0):
    """Signal 5: VWAP Trend.
    Returns: ('YES'/'NO'/None, distance_bps)
    """
    if vwap is None or vwap <= 0 or price is None or price <= 0:
        return None, 0.0
    dist_bps = (price - vwap) / vwap * 10000
    if dist_bps > threshold_bps:
        return "YES", dist_bps
    if dist_bps < -threshold_bps:
        return "NO", dist_bps
    return None, dist_bps


def signal_bb_stochrsi(row):
    """Existing Signal 1 proxy. BUY direction based on BB band touch + StochRSI extreme."""
    bb_l = row.get("bb_lower")
    bb_u = row.get("bb_upper")
    close = row.get("close")
    stoch = row.get("stochrsi_k")
    rsi = row.get("rsi14")
    if any(pd.isna(x) for x in [bb_l, bb_u, close, stoch, rsi]):
        return None
    # Long if close near BB lower + StochRSI < 20
    if close <= bb_l and stoch < 20:
        return "YES"
    if close >= bb_u and stoch > 80:
        return "NO"
    return None


def signal_rsi_extreme(row):
    """Signal 4 proxy: RSI <30 → contrarian YES (oversold bounce); RSI >70 → NO."""
    rsi = row.get("rsi14")
    if pd.isna(rsi):
        return None
    if rsi < 30:
        return "YES"
    if rsi > 70:
        return "NO"
    return None


def signal_momentum(ohlcv_window, lookback=4):
    """Bonus signal from Paper 2: short-term momentum.
    Look at last N candles return — if positive, predict YES (continuation); else NO.
    """
    if len(ohlcv_window) < lookback:
        return None
    cum_ret = ohlcv_window["close"].iloc[-1] / ohlcv_window["close"].iloc[-lookback] - 1
    if cum_ret > 0.001:  # +10bp threshold
        return "YES"
    if cum_ret < -0.001:
        return "NO"
    return None


def backtest(ohlcv, markets, signal_fn, threshold_bps=5.0, signal_name=""):
    """Run backtest for given signal function."""
    wins = 0
    losses = 0
    signal_yes_total = 0
    signal_no_total = 0
    no_signal = 0
    no_outcome = 0
    no_candle = 0
    all_results = []

    # Index markets by start_ts
    markets = markets.copy()
    markets["start_ts_int"] = markets["slug"].str.extract(r'-(\d+)$').astype(float)
    markets["start_ts"] = pd.to_datetime(markets["start_ts_int"], unit='s', utc=True)
    markets["window_min"] = markets["slug"].str.extract(r'-(5m|15m)-').iloc[:,0].map({"5m":5,"15m":15})

    # Process each market
    for idx, row in markets.iterrows():
        start_ts = row["start_ts"]
        window = row["window_min"]
        if pd.isna(start_ts) or pd.isna(window):
            continue

        # CRITICAL: avoid look-ahead. At start_ts the current candle hasn't closed.
        # Use the PREVIOUS 15m candle (already closed) for indicators.
        candle_ts = start_ts.floor("15min") - pd.Timedelta(minutes=15)

        if candle_ts not in ohlcv.index:
            no_candle += 1
            continue
        candle = ohlcv.loc[candle_ts]

        # For lookback signals (momentum), need history
        try:
            hist_window = ohlcv.loc[:candle_ts].tail(20)
        except Exception:
            hist_window = None

        # Get signal
        if signal_name == "vwap":
            price = candle["close"]
            vwap = candle["vwap"]
            sig, _ = signal_vwap_trend(price, vwap, threshold_bps)
        elif signal_name == "bb_stochrsi":
            sig = signal_bb_stochrsi(candle)
        elif signal_name == "rsi_extreme":
            sig = signal_rsi_extreme(candle)
        elif signal_name == "momentum":
            sig = signal_momentum(hist_window) if hist_window is not None else None
        else:
            sig = signal_fn(candle, hist_window) if callable(signal_fn) else None

        if sig is None:
            no_signal += 1
            continue

        # Get actual outcome
        outcome = parse_outcome(row["parsed_prices"])
        if outcome is None:
            no_outcome += 1
            continue

        is_win = (sig == outcome)
        if is_win:
            wins += 1
        else:
            losses += 1
        if sig == "YES":
            signal_yes_total += 1
        else:
            signal_no_total += 1

        all_results.append({
            "ts": start_ts, "window": window,
            "price": candle["close"], "vwap": candle.get("vwap"),
            "rsi": candle.get("rsi14"), "stoch": candle.get("stochrsi_k"),
            "vol_ratio": candle.get("vol_ratio"),
            "atr14": candle.get("atr14"),
            "signal": sig, "outcome": outcome, "win": is_win,
        })

    n = wins + losses
    wr = wins / max(1, n) * 100
    # Wilson 95% CI
    if n > 0:
        p = wins / n
        z = 1.96
        denom = 1 + z*z/n
        centre = (p + z*z/(2*n)) / denom
        margin = z * np.sqrt(p*(1-p)/n + z*z/(4*n*n)) / denom
        wilson_lo = max(0, centre - margin) * 100
        wilson_hi = min(1, centre + margin) * 100
    else:
        wilson_lo = wilson_hi = 0

    return {
        "signal": signal_name,
        "n": n,
        "wins": wins,
        "losses": losses,
        "wr_pct": round(wr, 2),
        "wilson_95_lo": round(wilson_lo, 2),
        "wilson_95_hi": round(wilson_hi, 2),
        "signal_yes": signal_yes_total,
        "signal_no": signal_no_total,
        "no_signal": no_signal,
        "no_outcome": no_outcome,
        "no_candle": no_candle,
        "results": all_results,
    }


def compute_eq_curve(results, fee_pct=2.0, win_payout=1.0, loss_payout=-1.0):
    """Compute equity curve. Each trade stake=$1. Win: +$1*(1-fee), Loss: -$1.
    Payout structure: Polymarket avg fee ~2% on taker.
    Average buy price ~$0.50 → win pays $1, loss pays $0. Net per trade:
      Win: +$0.50 (buy at 0.50, payout 1.00) - 2% fee on 0.50 = +$0.49
      Loss: -$0.50
    Simplification: WR×$0.49 - (1-WR)×$0.50 = $0.49×WR - $0.50×(1-WR)
                  = $0.99×WR - $0.50
    Break-even: WR > 50.5%.
    """
    if not results:
        return {}
    df = pd.DataFrame(results)
    # PnL per trade with simplified payout
    pnl_per_trade = []
    for _, r in df.iterrows():
        if r["win"]:
            pnl = 0.49  # win @ 0.50 entry, 2% fee
        else:
            pnl = -0.50  # loss
        pnl_per_trade.append(pnl)
    df["pnl"] = pnl_per_trade
    df["cum_pnl"] = df["pnl"].cumsum()
    df["bankroll"] = 100 + df["cum_pnl"]
    # Daily-ish stats
    daily = df.groupby(df["ts"].dt.date)["pnl"].sum()
    sharpe = (daily.mean() / daily.std() * np.sqrt(365)) if daily.std() > 0 else 0
    max_dd = ((df["bankroll"].cummax() - df["bankroll"]) / df["bankroll"].cummax()).max() * 100
    total_pnl = df["pnl"].sum()
    n_trades = len(df)
    avg_pnl_per_trade = total_pnl / n_trades if n_trades else 0
    return {
        "n_trades": n_trades,
        "total_pnl": round(total_pnl, 2),
        "final_bankroll": round(100 + total_pnl, 2),
        "roi_pct": round(total_pnl, 2),
        "avg_pnl_per_trade": round(avg_pnl_per_trade, 4),
        "sharpe_daily": round(sharpe, 2),
        "max_dd_pct": round(max_dd, 2),
        "first_ts": str(df["ts"].iloc[0]),
        "last_ts": str(df["ts"].iloc[-1]),
    }


def main():
    ohlcv, markets = load_data()

    # Filter markets to overlap with OHLCV range
    markets["start_ts_int"] = markets["slug"].str.extract(r'-(\d+)$').astype(float)
    markets["start_ts"] = pd.to_datetime(markets["start_ts_int"], unit='s', utc=True)
    valid_markets = markets[(markets["start_ts"] >= ohlcv.index[0]) &
                           (markets["start_ts"] <= ohlcv.index[-1])].copy()
    print(f"\n  Valid BTC markets in range: {len(valid_markets)}")

    # ── Run all signals ──
    print("\n" + "=" * 80)
    print("SIGNAL BACKTEST RESULTS")
    print("=" * 80)

    signal_configs = [
        ("vwap", 5.0, "VWAP Trend (5bp threshold)"),
        ("vwap_25bp", 25.0, "VWAP Trend (25bp threshold)"),
        ("vwap_50bp", 50.0, "VWAP Trend (50bp threshold)"),
        ("vwap_100bp", 100.0, "VWAP Trend (100bp threshold)"),
        ("bb_stochrsi", 0, "BB+StochRSI (Signal 1 baseline)"),
        ("rsi_extreme", 0, "RSI Extremes (Signal 4 baseline)"),
        ("momentum", 0, "Momentum 4-bar (Paper 2)"),
    ]

    print(f"\n{'Signal':<35}{'N':>7}{'Wins':>7}{'Losses':>8}{'WR%':>8}{'Wilson95_lo':>13}{'Wilson95_hi':>13}{'YES%':>8}")
    print("-" * 100)

    all_results = {}
    for sig_name, thresh, label in signal_configs:
        # Map vwap variants to base signal with different thresholds
        bt_name = "vwap" if sig_name.startswith("vwap") else sig_name
        thresh = thresh if "vwap" in sig_name else 5.0
        result = backtest(ohlcv, valid_markets, None, threshold_bps=thresh, signal_name=bt_name)
        all_results[sig_name] = result
        n = result["n"]
        yes_pct = (result["signal_yes"] / max(1, n)) * 100
        print(f"{label:<35}{n:>7}{result['wins']:>7}{result['losses']:>8}"
              f"{result['wr_pct']:>8.2f}{result['wilson_95_lo']:>13.2f}{result['wilson_95_hi']:>13.2f}"
              f"{yes_pct:>8.1f}")

    # ── Equity curves ──
    print("\n" + "=" * 80)
    print("EQUITY CURVE (assuming $0.50 avg entry, 2% fee, $1 stake)")
    print("=" * 80)
    print(f"\n{'Signal':<35}{'N':>7}{'WR%':>8}{'$PnL':>10}{'ROI%':>9}{'Sharpe':>9}{'MaxDD%':>9}")
    print("-" * 90)
    for sig_name, _, label in signal_configs:
        eq = compute_eq_curve(all_results[sig_name]["results"])
        if not eq:
            continue
        print(f"{label:<35}{eq['n_trades']:>7}{all_results[sig_name]['wr_pct']:>8.2f}"
              f"{eq['total_pnl']:>10.2f}{eq['roi_pct']:>9.2f}{eq['sharpe_daily']:>9.2f}{eq['max_dd_pct']:>9.2f}")

    # ── Diagnostics for VWAP signal ──
    vwap_res = all_results["vwap"]["results"]
    if vwap_res:
        df = pd.DataFrame(vwap_res)
        # Win rate by distance
        df["dist_bps"] = (df["price"] - df["vwap"]) / df["vwap"] * 10000
        df["abs_dist"] = df["dist_bps"].abs()
        bins = [0, 10, 25, 50, 100, 200, 1e9]
        labels = ["0-10bp", "10-25bp", "25-50bp", "50-100bp", "100-200bp", ">200bp"]
        df["bin"] = pd.cut(df["abs_dist"], bins=bins, labels=labels, include_lowest=True)
        print("\n" + "=" * 80)
        print("VWAP — WR BY DISTANCE BUCKET (signal strength)")
        print("=" * 80)
        print(f"{'bucket':<12}{'N':>7}{'WR%':>8}")
        for b in labels:
            sub = df[df["bin"] == b]
            if len(sub) > 0:
                wr = sub["win"].mean() * 100
                print(f"{b:<12}{len(sub):>7}{wr:>8.2f}")

        # By window (5m vs 15m)
        print("\nBy window:")
        for w in df["window"].unique():
            sub = df[df["window"] == w]
            wr = sub["win"].mean() * 100
            print(f"  {w}min:  N={len(sub)}  WR={wr:.2f}%")


if __name__ == "__main__":
    main()
