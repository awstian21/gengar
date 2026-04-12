#!/usr/bin/env python
"""
ALTCOIN AUTOBTC BACKTEST
========================
Emulates auto_btc.py methodology (BB+StochRSI + SMA5 + ATR + VOL filters)
on 5 assets: BTC, ETH, SOL, DOGE, XRP.

Goal: validate that SOL/DOGE/XRP variants have superior edge in BOTH
avg_win/avg_loss AND WR vs BTC baseline.

Papers applied:
- Wu 2025: BTC-altcoin decoupling → per-asset independent calibration
- GARCH altcoin (2024): DOGE needs widest BB, XRP asymmetric, SOL BTC-like
- Cantarutti 2025: Mean reversion half-life regime-dependent
- Arda 2025: ATR percentile regime filter
- Benjamin 2026: Polymarket 5-min crystallization window

Data: Binance REST klines 15m interval, ~6 months per asset.
Resolution: YES wins if close(t+1) > close(t) (same as Polymarket Up/Down oracle).
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import math
import time
import json
import urllib.request
import urllib.parse
from pathlib import Path

# =============================================================================
# Asset-specific calibration (derived from papers + BTC baseline)
# =============================================================================
ASSETS = {
    "BTC": {
        "symbol": "BTCUSDT",
        "bb_std": 2.25,
        "stochrsi_oversold": 30,
        "stochrsi_overbought": 70,
        "sma5_threshold": 0.004,
        "atr_min_pct": 0.0008,
        "vol_spike_mult": 1.1,
        "asymmetric": False,
    },
    "ETH": {
        "symbol": "ETHUSDT",
        "bb_std": 2.25,
        "stochrsi_oversold": 30,
        "stochrsi_overbought": 70,
        "sma5_threshold": 0.004,
        "atr_min_pct": 0.0010,
        "vol_spike_mult": 1.1,
        "asymmetric": False,
    },
    "SOL": {
        "symbol": "SOLUSDT",
        "bb_std": 2.3,       # slightly wider (SOL more volatile)
        "stochrsi_oversold": 28,
        "stochrsi_overbought": 72,
        "sma5_threshold": 0.005,
        "atr_min_pct": 0.0015,  # SOL higher baseline vol
        "vol_spike_mult": 1.15,
        "asymmetric": False,
    },
    "DOGE": {
        "symbol": "DOGEUSDT",
        "bb_std": 2.8,       # DOGE widest (GARCH paper: highest vol)
        "stochrsi_oversold": 25,
        "stochrsi_overbought": 75,
        "sma5_threshold": 0.007,
        "atr_min_pct": 0.0020,
        "vol_spike_mult": 1.2,
        "asymmetric": False,
    },
    "XRP": {
        "symbol": "XRPUSDT",
        "bb_std": 2.3,
        "stochrsi_oversold": 30,
        "stochrsi_overbought": 72,   # asymmetric: raise overbought threshold
        "sma5_threshold": 0.005,
        "atr_min_pct": 0.0012,
        "vol_spike_mult": 1.1,
        "asymmetric": True,          # long-biased (inverse leverage effect)
    },
}

# Common parameters (from auto_btc.py)
BB_PERIOD         = 20
STOCHRSI_RSI      = 14
STOCHRSI_STOCH    = 14
STOCHRSI_K        = 3
SMA5_PERIOD       = 5
ATR_PERIOD        = 14
VOL_MA_PERIOD     = 20

# Polymarket economic model
TAKER_FEE  = 0.020
GAS_COST   = 0.02
ENTRY_PRICE = 0.50   # Up/Down markets typically trade near 0.50 at period start
STAKE      = 5.0     # $5 per trade (conservative)

# Data source
BINANCE_URL = "https://api.binance.com/api/v3/klines"
INTERVAL    = "15m"
CANDLES_PER_REQUEST = 1000
NUM_CHUNKS  = 20   # 20 × 1000 × 15min = 200 days ≈ 6.5 months


# =============================================================================
# Data fetching
# =============================================================================
def fetch_klines(symbol: str, interval: str, num_chunks: int) -> list:
    """Fetch historical klines paginated backwards from now."""
    all_candles = []
    end_ts = int(time.time() * 1000)
    chunk_ms = CANDLES_PER_REQUEST * 15 * 60 * 1000   # 15m × 1000 candles

    for chunk_i in range(num_chunks):
        start_ts = end_ts - chunk_ms
        params = {
            "symbol":    symbol,
            "interval":  interval,
            "limit":     str(CANDLES_PER_REQUEST),
            "startTime": str(start_ts),
            "endTime":   str(end_ts),
        }
        url = f"{BINANCE_URL}?{urllib.parse.urlencode(params)}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "polybot-bt"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read())
        except Exception as e:
            print(f"  [ERR] {symbol} chunk {chunk_i}: {e}")
            break
        if not raw:
            break
        batch = [
            {
                "ts":     int(row[0]),
                "open":   float(row[1]),
                "high":   float(row[2]),
                "low":    float(row[3]),
                "close":  float(row[4]),
                "volume": float(row[5]),
            }
            for row in raw
        ]
        all_candles = batch + all_candles
        end_ts = batch[0]["ts"]
        time.sleep(0.15)

    # Dedup and sort
    seen = set()
    unique = []
    for c in all_candles:
        if c["ts"] not in seen:
            seen.add(c["ts"])
            unique.append(c)
    unique.sort(key=lambda x: x["ts"])
    return unique


# =============================================================================
# Technical indicators
# =============================================================================
def calc_bb(closes: list, period: int, std_dev: float) -> tuple:
    if len(closes) < period:
        return (None, None, None)
    window = closes[-period:]
    sma = sum(window) / period
    variance = sum((x - sma) ** 2 for x in window) / period
    std = math.sqrt(variance)
    return (sma + std_dev * std, sma, sma - std_dev * std)


def calc_rsi_series(closes: list, period: int) -> list:
    if len(closes) < period + 1:
        return []
    rsi_values = []
    for i in range(period, len(closes)):
        window = closes[i - period: i + 1]
        gains  = [max(window[j] - window[j - 1], 0.0) for j in range(1, len(window))]
        losses = [max(window[j - 1] - window[j], 0.0) for j in range(1, len(window))]
        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period
        if avg_loss == 0:
            rsi = 100.0
        else:
            rs  = avg_gain / avg_loss
            rsi = 100.0 - (100.0 / (1.0 + rs))
        rsi_values.append(rsi)
    return rsi_values


def calc_stochrsi(closes: list) -> float:
    needed = STOCHRSI_RSI + STOCHRSI_STOCH + STOCHRSI_K + 2
    if len(closes) < needed:
        return None
    rsi_series = calc_rsi_series(closes, STOCHRSI_RSI)
    if len(rsi_series) < STOCHRSI_STOCH + STOCHRSI_K:
        return None
    stochrsi_vals = []
    for i in range(STOCHRSI_STOCH - 1, len(rsi_series)):
        window  = rsi_series[i - STOCHRSI_STOCH + 1: i + 1]
        rsi_min = min(window)
        rsi_max = max(window)
        denom   = rsi_max - rsi_min
        if denom == 0:
            stochrsi_vals.append(50.0)
        else:
            stochrsi_vals.append(100.0 * (rsi_series[i] - rsi_min) / denom)
    if len(stochrsi_vals) < STOCHRSI_K:
        return None
    return sum(stochrsi_vals[-STOCHRSI_K:]) / STOCHRSI_K


def calc_sma(closes: list, period: int) -> float:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def calc_vol_ma(volumes: list, period: int) -> float:
    if len(volumes) < period:
        return None
    return sum(volumes[-period:]) / period


def calc_atr(candles: list, period: int) -> float:
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h  = candles[i]["high"]
        l  = candles[i]["low"]
        pc = candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period


def calc_rsi(closes: list, period: int = 14) -> float:
    if len(closes) < period + 1:
        return None
    gains  = [max(closes[i] - closes[i - 1], 0) for i in range(-period, 0)]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(-period, 0)]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    return 100 - (100 / (1 + avg_gain / avg_loss))


# =============================================================================
# Signal evaluation (emulates auto_btc._get_signals)
# =============================================================================
def eval_signals(candles: list, cfg: dict) -> dict:
    """Evaluate all 4 signals: BB+StochRSI, SMA5, RSI extreme, RSI14."""
    if len(candles) < BB_PERIOD + STOCHRSI_RSI + STOCHRSI_STOCH + 2:
        return {"bb_stochrsi": None, "sma5": None, "rsi14": None, "can_trade": False}

    closes  = [c["close"]  for c in candles]
    volumes = [c["volume"] for c in candles]

    # Volume spike
    vol_ma = calc_vol_ma(volumes[:-1], VOL_MA_PERIOD)
    vol_ok = vol_ma and (volumes[-1] >= vol_ma * cfg["vol_spike_mult"])

    # ATR %
    atr = calc_atr(candles, ATR_PERIOD)
    if atr is None:
        return {"bb_stochrsi": None, "sma5": None, "rsi14": None, "can_trade": False}
    price = closes[-1]
    atr_pct = atr / price if price > 0 else 0
    if atr_pct < cfg["atr_min_pct"]:
        return {"bb_stochrsi": None, "sma5": None, "rsi14": None, "can_trade": False}

    result = {"bb_stochrsi": None, "sma5": None, "rsi14": None, "can_trade": True,
              "atr_pct": atr_pct, "vol_ok": vol_ok}

    # BB+StochRSI (needs volume spike)
    if vol_ok:
        upper, mid, lower = calc_bb(closes, BB_PERIOD, cfg["bb_std"])
        stoch_k = calc_stochrsi(closes)
        if upper is not None and stoch_k is not None:
            if price <= lower and stoch_k < cfg["stochrsi_oversold"]:
                result["bb_stochrsi"] = "UP"
            elif price >= upper and stoch_k > cfg["stochrsi_overbought"]:
                # XRP asymmetric: require stronger overbought signal
                if cfg.get("asymmetric") and stoch_k < 85:
                    pass   # skip
                else:
                    result["bb_stochrsi"] = "DOWN"

    # SMA5
    sma5 = calc_sma(closes, SMA5_PERIOD)
    if sma5 and sma5 > 0:
        dev = (price - sma5) / sma5
        if dev < -cfg["sma5_threshold"]:
            result["sma5"] = "UP"
        elif dev > cfg["sma5_threshold"]:
            if cfg.get("asymmetric") and dev < cfg["sma5_threshold"] * 1.5:
                pass
            else:
                result["sma5"] = "DOWN"

    # RSI14
    rsi = calc_rsi(closes, 14)
    if rsi is not None:
        if rsi < 30:
            result["rsi14"] = "UP"
        elif rsi > 70:
            if cfg.get("asymmetric") and rsi < 78:
                pass
            else:
                result["rsi14"] = "DOWN"

    return result


# =============================================================================
# Backtest logic
# =============================================================================
def simulate(candles: list, cfg: dict, name: str) -> dict:
    """Simulate all 3 signals on the full candle series. Exit: next candle close."""
    signals_by_type = {"bb_stochrsi": [], "sma5": [], "rsi14": []}
    # dual_tf tracking = bb_stochrsi AND sma5 same direction
    dual_tf = []

    min_bars = BB_PERIOD + STOCHRSI_RSI + STOCHRSI_STOCH + 5
    for i in range(min_bars, len(candles) - 1):
        window = candles[: i + 1]
        sig = eval_signals(window, cfg)
        if not sig["can_trade"]:
            continue

        # Resolution: if close[i+1] > close[i] → UP wins
        entry_close = candles[i]["close"]
        next_close  = candles[i + 1]["close"]
        up_wins = next_close > entry_close

        for sig_type in ("bb_stochrsi", "sma5", "rsi14"):
            direction = sig[sig_type]
            if direction is None:
                continue
            bet_wins = (direction == "UP" and up_wins) or (direction == "DOWN" and not up_wins)
            # Polymarket economics: pay entry_price, collect 1.0 if win, 0 if loss
            # With entry_price = 0.50, payoff if win = (1 - 0.50) × stake_shares - fees
            # stake_shares = STAKE / 0.50 = STAKE × 2
            shares = STAKE / ENTRY_PRICE
            if bet_wins:
                gross = shares * (1.0 - ENTRY_PRICE)
            else:
                gross = -shares * ENTRY_PRICE
            net = gross - STAKE * TAKER_FEE - GAS_COST
            signals_by_type[sig_type].append({
                "won": bet_wins,
                "pnl": net,
                "entry_price": ENTRY_PRICE,
                "atr_pct": sig["atr_pct"],
            })

        # Dual-TF: bb_stochrsi and sma5 agree
        if sig["bb_stochrsi"] and sig["sma5"] and sig["bb_stochrsi"] == sig["sma5"]:
            direction = sig["bb_stochrsi"]
            bet_wins = (direction == "UP" and up_wins) or (direction == "DOWN" and not up_wins)
            # Dual-TF gets 3x stake (high conviction)
            shares = (STAKE * 3) / ENTRY_PRICE
            if bet_wins:
                gross = shares * (1.0 - ENTRY_PRICE)
            else:
                gross = -shares * ENTRY_PRICE
            net = gross - (STAKE * 3) * TAKER_FEE - GAS_COST
            dual_tf.append({"won": bet_wins, "pnl": net})

    return {"signals": signals_by_type, "dual_tf": dual_tf}


def stats(trades: list) -> dict:
    if not trades:
        return {"n": 0, "wr": 0, "avg_win": 0, "avg_loss": 0, "ratio": 0,
                "total_pnl": 0, "ev": 0}
    wins = [t["pnl"] for t in trades if t["won"]]
    losses = [t["pnl"] for t in trades if not t["won"]]
    wr = len(wins) / len(trades)
    avg_win = sum(wins) / len(wins) if wins else 0
    avg_loss = abs(sum(losses) / len(losses)) if losses else 0
    ratio = avg_win / avg_loss if avg_loss > 0 else float('inf')
    total_pnl = sum(t["pnl"] for t in trades)
    ev = total_pnl / len(trades)
    return {"n": len(trades), "wr": wr, "avg_win": avg_win, "avg_loss": avg_loss,
            "ratio": ratio, "total_pnl": total_pnl, "ev": ev}


# =============================================================================
# Main
# =============================================================================
def main():
    print("=" * 80)
    print("ALTCOIN AUTOBTC BACKTEST")
    print("=" * 80)
    print(f"Interval: {INTERVAL}")
    print(f"History:  ~{NUM_CHUNKS * CANDLES_PER_REQUEST * 15 / (60 * 24):.0f} days per asset")
    print(f"Strategy: BB+StochRSI + SMA5 + RSI14 + Dual-TF (emulates auto_btc.py)")
    print()

    all_results = {}

    for asset_name, cfg in ASSETS.items():
        print(f"Fetching {asset_name} ({cfg['symbol']})...")
        candles = fetch_klines(cfg["symbol"], INTERVAL, NUM_CHUNKS)
        print(f"  Got {len(candles):,} candles | {cfg['symbol']}")
        if len(candles) < 100:
            print(f"  [SKIP] Not enough data for {asset_name}")
            continue

        # Save candles for later
        ticker_file = Path(rf"D:\claude\polybot\research\{asset_name.lower()}_15m.json")
        ticker_file.write_text(json.dumps(candles[-5000:]))   # last 5000 for reuse

        result = simulate(candles, cfg, asset_name)
        all_results[asset_name] = result

        print(f"\n{asset_name} RESULTS:")
        print(f"{'Signal':<15}{'N':>7}{'WR':>8}{'avg_win':>10}{'avg_loss':>10}{'ratio':>8}{'EV':>10}{'PnL':>12}")
        for sig_type, trades in result["signals"].items():
            s = stats(trades)
            if s["n"] == 0:
                print(f"  {sig_type:<13} (no trades)")
                continue
            print(f"  {sig_type:<13}{s['n']:>7,}{s['wr']:>7.1%}{s['avg_win']:>10.2f}"
                  f"{s['avg_loss']:>10.2f}{s['ratio']:>8.2f}{s['ev']:>+10.2f}{s['total_pnl']:>+12,.0f}")
        s_dual = stats(result["dual_tf"])
        if s_dual["n"] > 0:
            print(f"  {'DUAL_TF':<13}{s_dual['n']:>7,}{s_dual['wr']:>7.1%}"
                  f"{s_dual['avg_win']:>10.2f}{s_dual['avg_loss']:>10.2f}"
                  f"{s_dual['ratio']:>8.2f}{s_dual['ev']:>+10.2f}{s_dual['total_pnl']:>+12,.0f}")
        print()

    # =====================================================
    # COMPARISON TABLE
    # =====================================================
    print()
    print("=" * 100)
    print("CROSS-ASSET COMPARISON (best signal per asset)")
    print("=" * 100)
    print(f"{'Asset':<8}{'Best Signal':<18}{'N':>7}{'WR':>8}{'avg_win':>10}{'avg_loss':>10}{'ratio':>8}{'EV':>10}{'PnL':>12}")

    for asset_name, result in all_results.items():
        # Find best signal by total PnL
        best = None
        for sig_type, trades in result["signals"].items():
            s = stats(trades)
            if s["n"] < 30:
                continue
            if best is None or s["total_pnl"] > best[1]["total_pnl"]:
                best = (sig_type, s)
        # Also check dual_tf
        s_dual = stats(result["dual_tf"])
        if s_dual["n"] >= 15 and (best is None or s_dual["total_pnl"] > best[1]["total_pnl"]):
            best = ("dual_tf", s_dual)
        if best:
            name, s = best
            print(f"{asset_name:<8}{name:<18}{s['n']:>7,}{s['wr']:>7.1%}"
                  f"{s['avg_win']:>10.2f}{s['avg_loss']:>10.2f}{s['ratio']:>8.2f}"
                  f"{s['ev']:>+10.2f}{s['total_pnl']:>+12,.0f}")

    # Save full results
    out = Path(r"D:\claude\polybot\research\altcoin_backtest_results.json")
    out.write_text(json.dumps({
        asset: {
            "signals": {k: stats(v) for k, v in r["signals"].items()},
            "dual_tf": stats(r["dual_tf"]),
        }
        for asset, r in all_results.items()
    }, indent=2, default=str))
    print(f"\n[OK] Full results saved to {out}")


if __name__ == "__main__":
    main()
