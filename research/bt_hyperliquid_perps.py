#!/usr/bin/env python
"""
HYPERLIQUID PERPS APPLICABILITY BACKTEST
========================================

Tests whether our BB+StochRSI strategies (designed for Polymarket binary
Up/Down) translate to Hyperliquid perpetual futures (linear payoff).

Key difference:
  Polymarket:  pay $0.50, win $1.00 or lose $0.50 → binary
  Hyperliquid: go long/short, gain/lose proportional to price move → linear

Assumptions for Hyperliquid:
  - Taker fee: 0.045% (Hyperliquid's published fee)
  - Maker fee: 0.015% (rebate if providing liquidity)
  - Slippage: ~0.02% on liquid perps
  - Leverage: 1x (no leverage for fair comparison)
  - TP/SL: fixed at 1×ATR in target direction, 1×ATR stop (symmetric)
  - Hold: 1 bar (15 min) = matches Polymarket 15m window

Strategy logic:
  - Same BB+StochRSI + SMA5 + RSI14 signal generation
  - Entry: at bar close after signal
  - Exit: next bar close (or TP/SL hit — simplified to close)
  - PnL: (exit_price - entry_price) / entry_price × notional (for long)
         (entry_price - exit_price) / entry_price × notional (for short)
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import math
from pathlib import Path

BASE = Path(__file__).resolve().parent

# Reuse same indicator logic as bt_altcoin_autobot
BB_PERIOD = 20
STOCHRSI_RSI = 14
STOCHRSI_STOCH = 14
STOCHRSI_K = 3
SMA5_PERIOD = 5
ATR_PERIOD = 14
VOL_MA_PERIOD = 20

ASSETS = {
    "BTC": {"bb_std": 2.25, "stochrsi_oversold": 30, "stochrsi_overbought": 70,
            "sma5_threshold": 0.004, "atr_min_pct": 0.0008, "vol_spike_mult": 1.1,
            "asymmetric": False},
    "ETH": {"bb_std": 2.25, "stochrsi_oversold": 30, "stochrsi_overbought": 70,
            "sma5_threshold": 0.004, "atr_min_pct": 0.0010, "vol_spike_mult": 1.1,
            "asymmetric": False},
    "SOL": {"bb_std": 2.3, "stochrsi_oversold": 28, "stochrsi_overbought": 72,
            "sma5_threshold": 0.005, "atr_min_pct": 0.0015, "vol_spike_mult": 1.15,
            "asymmetric": False},
    "DOGE": {"bb_std": 2.8, "stochrsi_oversold": 25, "stochrsi_overbought": 75,
             "sma5_threshold": 0.007, "atr_min_pct": 0.0020, "vol_spike_mult": 1.2,
             "asymmetric": False},
    "XRP": {"bb_std": 2.3, "stochrsi_oversold": 30, "stochrsi_overbought": 72,
            "sma5_threshold": 0.005, "atr_min_pct": 0.0012, "vol_spike_mult": 1.1,
            "asymmetric": True},
}

# Hyperliquid economic parameters
HL_TAKER_FEE = 0.00045   # 0.045% taker
HL_MAKER_FEE = 0.00015   # 0.015% maker (not applicable for aggressive entries)
HL_SLIPPAGE  = 0.0002    # 0.02% estimated slippage
NOTIONAL     = 100.0     # $100 position size (1x leverage)
MAX_CANDLES  = 1200      # recent paper window; keeps the O(n^2) indicator sim quick


def calc_bb(closes, period, std_dev):
    if len(closes) < period:
        return (None, None, None)
    w = closes[-period:]
    sma = sum(w) / period
    var = sum((x - sma) ** 2 for x in w) / period
    std = math.sqrt(var)
    return (sma + std_dev * std, sma, sma - std_dev * std)


def calc_rsi_series(closes, period):
    if len(closes) < period + 1:
        return []
    out = []
    for i in range(period, len(closes)):
        w = closes[i - period: i + 1]
        g = [max(w[j] - w[j - 1], 0.0) for j in range(1, len(w))]
        l = [max(w[j - 1] - w[j], 0.0) for j in range(1, len(w))]
        ag = sum(g) / period
        al = sum(l) / period
        if al == 0:
            out.append(100.0)
        else:
            out.append(100.0 - (100.0 / (1.0 + ag / al)))
    return out


def calc_stochrsi(closes):
    if len(closes) < STOCHRSI_RSI + STOCHRSI_STOCH + STOCHRSI_K + 2:
        return None
    rsi = calc_rsi_series(closes, STOCHRSI_RSI)
    if len(rsi) < STOCHRSI_STOCH + STOCHRSI_K:
        return None
    vals = []
    for i in range(STOCHRSI_STOCH - 1, len(rsi)):
        w = rsi[i - STOCHRSI_STOCH + 1: i + 1]
        rmin, rmax = min(w), max(w)
        d = rmax - rmin
        vals.append(50.0 if d == 0 else 100.0 * (rsi[i] - rmin) / d)
    if len(vals) < STOCHRSI_K:
        return None
    return sum(vals[-STOCHRSI_K:]) / STOCHRSI_K


def calc_sma(closes, period):
    return None if len(closes) < period else sum(closes[-period:]) / period


def calc_vol_ma(volumes, period):
    return None if len(volumes) < period else sum(volumes[-period:]) / period


def calc_atr(candles, period):
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h, l = candles[i]["high"], candles[i]["low"]
        pc = candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period


def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    g = [max(closes[i] - closes[i - 1], 0) for i in range(-period, 0)]
    l = [max(closes[i - 1] - closes[i], 0) for i in range(-period, 0)]
    ag, al = sum(g) / period, sum(l) / period
    if al == 0:
        return 100.0
    return 100 - (100 / (1 + ag / al))


def eval_signals(candles, cfg):
    if len(candles) < 50:
        return None
    closes = [c["close"] for c in candles]
    volumes = [c["volume"] for c in candles]

    vol_ma = calc_vol_ma(volumes[:-1], VOL_MA_PERIOD)
    vol_ok = vol_ma and (volumes[-1] >= vol_ma * cfg["vol_spike_mult"])

    atr = calc_atr(candles, ATR_PERIOD)
    if atr is None:
        return None
    price = closes[-1]
    atr_pct = atr / price if price > 0 else 0
    if atr_pct < cfg["atr_min_pct"]:
        return None

    r = {"bb_stochrsi": None, "sma5": None, "rsi14": None}

    if vol_ok:
        upper, _, lower = calc_bb(closes, BB_PERIOD, cfg["bb_std"])
        sk = calc_stochrsi(closes)
        if upper is not None and sk is not None:
            if price <= lower and sk < cfg["stochrsi_oversold"]:
                r["bb_stochrsi"] = "UP"
            elif price >= upper and sk > cfg["stochrsi_overbought"]:
                if not (cfg.get("asymmetric") and sk < 85):
                    r["bb_stochrsi"] = "DOWN"

    sma5 = calc_sma(closes, SMA5_PERIOD)
    if sma5 and sma5 > 0:
        dev = (price - sma5) / sma5
        if dev < -cfg["sma5_threshold"]:
            r["sma5"] = "UP"
        elif dev > cfg["sma5_threshold"]:
            if not (cfg.get("asymmetric") and dev < cfg["sma5_threshold"] * 1.5):
                r["sma5"] = "DOWN"

    rsi = calc_rsi(closes, 14)
    if rsi is not None:
        if rsi < 30:
            r["rsi14"] = "UP"
        elif rsi > 70:
            if not (cfg.get("asymmetric") and rsi < 78):
                r["rsi14"] = "DOWN"

    return r


def simulate_hyperliquid(candles, cfg):
    """Simulate trades on Hyperliquid perps (linear payoff)."""
    trades_by_signal = {"bb_stochrsi": [], "sma5": [], "rsi14": [], "dual_tf": []}
    min_bars = BB_PERIOD + STOCHRSI_RSI + STOCHRSI_STOCH + 5

    for i in range(min_bars, len(candles) - 1):
        sig = eval_signals(candles[: i + 1], cfg)
        if sig is None:
            continue
        entry = candles[i]["close"]
        nxt = candles[i + 1]["close"]
        return_pct = (nxt - entry) / entry

        for sig_name in ("bb_stochrsi", "sma5", "rsi14"):
            direction = sig[sig_name]
            if direction is None:
                continue
            # Long if UP signal, Short if DOWN signal
            if direction == "UP":
                gross = NOTIONAL * return_pct
            else:
                gross = NOTIONAL * (-return_pct)
            # Fees: entry + exit taker, slippage both sides
            fees = NOTIONAL * (HL_TAKER_FEE * 2 + HL_SLIPPAGE * 2)
            net = gross - fees
            trades_by_signal[sig_name].append({
                "won": net > 0,
                "pnl": net,
                "return_pct": return_pct if direction == "UP" else -return_pct,
            })

        # Dual-TF (BB+StochRSI AND SMA5 agree)
        if sig["bb_stochrsi"] and sig["sma5"] and sig["bb_stochrsi"] == sig["sma5"]:
            direction = sig["bb_stochrsi"]
            if direction == "UP":
                gross = (NOTIONAL * 3) * return_pct   # larger size
            else:
                gross = (NOTIONAL * 3) * (-return_pct)
            fees = (NOTIONAL * 3) * (HL_TAKER_FEE * 2 + HL_SLIPPAGE * 2)
            net = gross - fees
            trades_by_signal["dual_tf"].append({
                "won": net > 0,
                "pnl": net,
                "return_pct": return_pct if direction == "UP" else -return_pct,
            })

    return trades_by_signal


def stats(trades):
    if not trades:
        return {"n": 0, "wr": 0, "avg_win": 0, "avg_loss": 0, "ratio": 0,
                "total_pnl": 0, "ev": 0, "sharpe": 0}
    wins = [t["pnl"] for t in trades if t["won"]]
    losses = [t["pnl"] for t in trades if not t["won"]]
    wr = len(wins) / len(trades)
    avg_win = sum(wins) / len(wins) if wins else 0
    avg_loss = abs(sum(losses) / len(losses)) if losses else 0
    ratio = avg_win / avg_loss if avg_loss > 0 else float('inf')
    total_pnl = sum(t["pnl"] for t in trades)
    ev = total_pnl / len(trades)
    # Simple Sharpe proxy: ev / std
    mean_pnl = ev
    var = sum((t["pnl"] - mean_pnl) ** 2 for t in trades) / len(trades)
    std = math.sqrt(var)
    sharpe = ev / std * math.sqrt(len(trades)) if std > 0 else 0   # t-statistic
    return {"n": len(trades), "wr": wr, "avg_win": avg_win, "avg_loss": avg_loss,
            "ratio": ratio, "total_pnl": total_pnl, "ev": ev, "sharpe": sharpe}


def main():
    print("=" * 80)
    print("HYPERLIQUID PERPS APPLICABILITY TEST")
    print("=" * 80)
    print(f"Fees:     taker {HL_TAKER_FEE*100:.3f}% + slippage {HL_SLIPPAGE*100:.2f}% (both sides)")
    print(f"Notional: ${NOTIONAL:.0f} per trade (no leverage)")
    print(f"Hold:     1 bar (15 min) — exit at next bar close")
    print()

    all_results = {}

    for asset_name, cfg in ASSETS.items():
        ticker_file = BASE / f"{asset_name.lower()}_15m.json"
        if not ticker_file.exists():
            print(f"[SKIP] {asset_name}: no cached data")
            continue

        candles = json.loads(ticker_file.read_text())
        if len(candles) < 200:
            print(f"[SKIP] {asset_name}: only {len(candles)} candles")
            continue
        if len(candles) > MAX_CANDLES:
            candles = candles[-MAX_CANDLES:]

        print(f"{asset_name}  ({len(candles)} candles)")
        result = simulate_hyperliquid(candles, cfg)
        all_results[asset_name] = result

        print(f"{'Signal':<15}{'N':>7}{'WR':>8}{'avg_win':>11}{'avg_loss':>11}{'ratio':>8}{'EV':>10}{'t-stat':>9}")
        for name in ("bb_stochrsi", "sma5", "rsi14", "dual_tf"):
            s = stats(result[name])
            if s["n"] == 0:
                continue
            print(f"  {name:<13}{s['n']:>7,}{s['wr']:>7.1%}{s['avg_win']:>11.3f}"
                  f"{s['avg_loss']:>11.3f}{s['ratio']:>8.2f}{s['ev']:>+10.3f}{s['sharpe']:>+9.2f}")
        print()

    # Save results
    out = BASE / "hyperliquid_results.json"
    serializable = {
        asset: {k: stats(v) for k, v in r.items()}
        for asset, r in all_results.items()
    }
    out.write_text(json.dumps(serializable, indent=2, default=str))
    print(f"[OK] Saved to {out}")


if __name__ == "__main__":
    main()
