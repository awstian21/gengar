#!/usr/bin/env python
"""
FAST ALTCOIN BACKTEST (numpy-vectorized)
=========================================
Same logic as bt_altcoin_autobot.py but 100x faster using numpy.

Strategy: BB+StochRSI + SMA5 + RSI14 on 15m candles from Binance.
Assets: BTC, ETH, SOL, DOGE, XRP.
Goal: validate edge for each altcoin variant.
"""
import sys, json, time, urllib.request, urllib.parse
from pathlib import Path
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

# =============================================================================
# Asset configs (calibrated per altcoin paper findings)
# =============================================================================
ASSETS = {
    "BTC":  dict(symbol="BTCUSDT",  bb_std=2.25, sros=30, srob=70, sma5_th=0.004, atr_min=0.0008, vol_mult=1.10, asym=False),
    "ETH":  dict(symbol="ETHUSDT",  bb_std=2.25, sros=30, srob=70, sma5_th=0.004, atr_min=0.0010, vol_mult=1.10, asym=False),
    "SOL":  dict(symbol="SOLUSDT",  bb_std=2.30, sros=28, srob=72, sma5_th=0.005, atr_min=0.0015, vol_mult=1.15, asym=False),
    "DOGE": dict(symbol="DOGEUSDT", bb_std=2.80, sros=25, srob=75, sma5_th=0.007, atr_min=0.0020, vol_mult=1.20, asym=False),
    "XRP":  dict(symbol="XRPUSDT",  bb_std=2.30, sros=30, srob=72, sma5_th=0.005, atr_min=0.0012, vol_mult=1.10, asym=True),
}

BB_PERIOD     = 20
STOCHRSI_PER  = 14
STOCHRSI_STO  = 14
STOCHRSI_K    = 3
SMA5_PERIOD   = 5
ATR_PERIOD    = 14
VOL_MA_PERIOD = 20
TAKER_FEE     = 0.020
GAS_COST      = 0.02
ENTRY_PRICE   = 0.50
STAKE         = 5.0

NUM_CHUNKS = 10   # 10 × 1000 × 15min = 104 days ≈ 3.5 months


# =============================================================================
# Data fetch
# =============================================================================
def fetch_klines(symbol: str, num_chunks: int) -> np.ndarray:
    """Fetch 15m klines from Binance, paginated backwards."""
    rows = []
    end_ts = int(time.time() * 1000)
    chunk_ms = 1000 * 15 * 60 * 1000
    for i in range(num_chunks):
        start_ts = end_ts - chunk_ms
        params = {"symbol": symbol, "interval": "15m", "limit": "1000",
                  "startTime": str(start_ts), "endTime": str(end_ts)}
        url = "https://api.binance.com/api/v3/klines?" + urllib.parse.urlencode(params)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "polybot-bt"})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = json.loads(r.read())
        except Exception as e:
            print(f"  [ERR chunk {i}] {e}", flush=True)
            break
        if not raw:
            break
        for row in raw:
            rows.append([int(row[0]), float(row[1]), float(row[2]),
                         float(row[3]), float(row[4]), float(row[5])])
        end_ts = int(raw[0][0])
        time.sleep(0.12)
    rows.sort(key=lambda x: x[0])
    # Dedup
    seen = set()
    uniq = []
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            uniq.append(r)
    arr = np.array(uniq, dtype=np.float64)
    return arr   # columns: ts, open, high, low, close, volume


# =============================================================================
# Vectorized indicators
# =============================================================================
def rolling_sma(x: np.ndarray, period: int) -> np.ndarray:
    csum = np.cumsum(x)
    csum[period:] = csum[period:] - csum[:-period]
    out = np.empty_like(x)
    out[:period - 1] = np.nan
    out[period - 1:] = csum[period - 1:] / period
    return out


def rolling_std(x: np.ndarray, period: int) -> np.ndarray:
    n = len(x)
    out = np.full(n, np.nan)
    for i in range(period - 1, n):
        w = x[i - period + 1: i + 1]
        out[i] = w.std()
    return out


def compute_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(closes)
    out = np.full(n, np.nan)
    deltas = np.diff(closes, prepend=closes[0])
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    for i in range(period, n):
        ag = gains[i - period + 1: i + 1].mean()
        al = losses[i - period + 1: i + 1].mean()
        if al == 0:
            out[i] = 100.0
        else:
            out[i] = 100.0 - (100.0 / (1.0 + ag / al))
    return out


def compute_stochrsi_k(rsi: np.ndarray, stoch_period: int = 14, k_period: int = 3) -> np.ndarray:
    n = len(rsi)
    stoch = np.full(n, np.nan)
    for i in range(stoch_period - 1, n):
        w = rsi[i - stoch_period + 1: i + 1]
        if np.isnan(w).all():
            continue
        rmin = np.nanmin(w)
        rmax = np.nanmax(w)
        d = rmax - rmin
        stoch[i] = 50.0 if d == 0 else 100.0 * (rsi[i] - rmin) / d
    # Smooth with k_period SMA
    k_out = np.full(n, np.nan)
    for i in range(k_period - 1, n):
        w = stoch[i - k_period + 1: i + 1]
        if not np.isnan(w).any():
            k_out[i] = w.mean()
    return k_out


def compute_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(closes)
    tr = np.zeros(n)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    out = np.full(n, np.nan)
    for i in range(period, n):
        out[i] = tr[i - period + 1: i + 1].mean()
    return out


# =============================================================================
# Strategy evaluation
# =============================================================================
def backtest_asset(arr: np.ndarray, cfg: dict, name: str) -> dict:
    """Vectorized backtest of all signals on one asset."""
    closes = arr[:, 4]
    highs  = arr[:, 2]
    lows   = arr[:, 3]
    volumes = arr[:, 5]
    n = len(closes)

    print(f"  computing indicators...", flush=True)
    sma20 = rolling_sma(closes, BB_PERIOD)
    std20 = rolling_std(closes, BB_PERIOD)
    upper = sma20 + cfg["bb_std"] * std20
    lower = sma20 - cfg["bb_std"] * std20

    rsi = compute_rsi(closes, STOCHRSI_PER)
    stoch_k = compute_stochrsi_k(rsi, STOCHRSI_STO, STOCHRSI_K)

    sma5 = rolling_sma(closes, SMA5_PERIOD)
    dev5 = (closes - sma5) / np.where(sma5 > 0, sma5, 1)

    atr = compute_atr(highs, lows, closes, ATR_PERIOD)
    atr_pct = atr / np.where(closes > 0, closes, 1)

    vol_ma = rolling_sma(volumes, VOL_MA_PERIOD)
    vol_ratio = volumes / np.where(vol_ma > 0, vol_ma, 1)

    print(f"  simulating trades...", flush=True)
    # Next-bar return sign (UP wins if next close > current close)
    next_up = np.empty(n, dtype=bool)
    next_up[:-1] = closes[1:] > closes[:-1]
    next_up[-1] = False

    results = {"bb_stochrsi": [], "sma5": [], "rsi14": [], "dual_tf": []}

    min_bar = BB_PERIOD + STOCHRSI_PER + STOCHRSI_STO + 5
    for i in range(min_bar, n - 1):
        # Gate: ATR must be above floor
        if np.isnan(atr_pct[i]) or atr_pct[i] < cfg["atr_min"]:
            continue

        vol_ok = vol_ratio[i] >= cfg["vol_mult"]
        bb_sig = None
        if vol_ok and not np.isnan(upper[i]) and not np.isnan(stoch_k[i]):
            if closes[i] <= lower[i] and stoch_k[i] < cfg["sros"]:
                bb_sig = "UP"
            elif closes[i] >= upper[i] and stoch_k[i] > cfg["srob"]:
                if not (cfg["asym"] and stoch_k[i] < 85):
                    bb_sig = "DOWN"

        sma_sig = None
        if not np.isnan(dev5[i]):
            if dev5[i] < -cfg["sma5_th"]:
                sma_sig = "UP"
            elif dev5[i] > cfg["sma5_th"]:
                if not (cfg["asym"] and dev5[i] < cfg["sma5_th"] * 1.5):
                    sma_sig = "DOWN"

        rsi_sig = None
        if not np.isnan(rsi[i]):
            if rsi[i] < 30:
                rsi_sig = "UP"
            elif rsi[i] > 70:
                if not (cfg["asym"] and rsi[i] < 78):
                    rsi_sig = "DOWN"

        up_wins = next_up[i]

        for sig_name, direction in (("bb_stochrsi", bb_sig), ("sma5", sma_sig), ("rsi14", rsi_sig)):
            if direction is None:
                continue
            wins = (direction == "UP" and up_wins) or (direction == "DOWN" and not up_wins)
            shares = STAKE / ENTRY_PRICE
            gross = shares * (1.0 - ENTRY_PRICE) if wins else -shares * ENTRY_PRICE
            net = gross - STAKE * TAKER_FEE - GAS_COST
            results[sig_name].append({"won": wins, "pnl": net, "i": i, "sig": sig_name})

        # Dual-TF: bb_stochrsi + sma5 agree
        if bb_sig and sma_sig and bb_sig == sma_sig:
            wins = (bb_sig == "UP" and up_wins) or (bb_sig == "DOWN" and not up_wins)
            shares = (STAKE * 3) / ENTRY_PRICE
            gross = shares * (1.0 - ENTRY_PRICE) if wins else -shares * ENTRY_PRICE
            net = gross - (STAKE * 3) * TAKER_FEE - GAS_COST
            results["dual_tf"].append({"won": wins, "pnl": net, "i": i, "sig": "dual_tf"})

    return results


def stats(trades: list) -> dict:
    if not trades:
        return {"n": 0}
    wins = [t["pnl"] for t in trades if t["won"]]
    losses = [t["pnl"] for t in trades if not t["won"]]
    wr = len(wins) / len(trades)
    aw = sum(wins) / len(wins) if wins else 0
    al = abs(sum(losses) / len(losses)) if losses else 0
    ratio = aw / al if al > 0 else float('inf')
    tot = sum(t["pnl"] for t in trades)
    ev = tot / len(trades)
    return dict(n=len(trades), wr=wr, avg_win=aw, avg_loss=al, ratio=ratio, ev=ev, total=tot)


# =============================================================================
# Main
# =============================================================================
def main():
    print("=" * 80, flush=True)
    print("ALTCOIN AUTOBOT BACKTEST (vectorized)", flush=True)
    print("=" * 80, flush=True)
    print(f"History: {NUM_CHUNKS * 1000 * 15 / (60 * 24):.0f} days per asset", flush=True)

    all_results = {}
    for name, cfg in ASSETS.items():
        print(f"\n[{name}] fetching {cfg['symbol']}...", flush=True)
        arr = fetch_klines(cfg["symbol"], NUM_CHUNKS)
        print(f"  got {len(arr):,} candles", flush=True)
        if len(arr) < 200:
            print(f"  [SKIP]", flush=True)
            continue

        # Save cache (last 5000 candles) for Monte Carlo
        cache_path = Path(rf"D:\claude\polybot\research\{name.lower()}_15m.json")
        cache_rows = [
            {"ts": int(r[0]), "open": float(r[1]), "high": float(r[2]),
             "low": float(r[3]), "close": float(r[4]), "volume": float(r[5])}
            for r in arr[-5000:]
        ]
        cache_path.write_text(json.dumps(cache_rows))

        result = backtest_asset(arr, cfg, name)
        all_results[name] = result

        print(f"  {'Signal':<14}{'N':>7}{'WR':>8}{'avg_win':>10}{'avg_loss':>10}{'ratio':>8}{'EV':>10}{'PnL':>12}", flush=True)
        for sig in ("bb_stochrsi", "sma5", "rsi14", "dual_tf"):
            s = stats(result[sig])
            if s["n"] == 0:
                continue
            print(f"  {sig:<14}{s['n']:>7,}{s['wr']:>7.1%}{s['avg_win']:>10.2f}"
                  f"{s['avg_loss']:>10.2f}{s['ratio']:>8.2f}{s['ev']:>+10.3f}{s['total']:>+12,.0f}",
                  flush=True)

    # Save summary
    summary = {name: {k: stats(v) for k, v in r.items()} for name, r in all_results.items()}
    out = Path(r"D:\claude\polybot\research\altcoin_backtest_results.json")
    out.write_text(json.dumps(summary, indent=2, default=str))
    print(f"\n[OK] Saved to {out}", flush=True)


if __name__ == "__main__":
    main()
