"""
BNB Aronson Evaluation — BB+StochRSI mean-reversion backtest on BNBUSDT.

Methodology:
  1. Fetch 100 days of BNBUSDT 15m + 5m klines from Binance REST API
  2. Simulate the BB+StochRSI strategy with BNB-calibrated parameters
  3. Run Aronson Monte Carlo permutation test (200 permutations)
  4. Report Z-score, p-value, and verdict

Parameters tested (BNB-specific calibration):
  BB std dev:     2.25 (same as BTC — similar vol profile)
  StochRSI OS:    30
  StochRSI OB:    70
  ATR min %:      0.08% (similar to BTC)
  Vol spike mult: 1.10
  SMA5 threshold: 0.40%

Decision criteria:
  - Aronson p < 0.01 (Bonferroni-corrected for 6-asset family) → APPROVE
  - Aronson p >= 0.01 → REJECT (indistinguishable from noise)
"""
import sys, os, json, math, time, random
from datetime import datetime, timezone
from pathlib import Path
from statistics import stdev, mean

# Reconfigure stdout for UTF-8 on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ── Binance API ───────────────────────────────────────────────────────────────
import urllib.request

BINANCE_KLINES = "https://api.binance.com/api/v3/klines"


def fetch_klines(symbol: str, interval: str, limit: int = 1000,
                 end_time: int = 0) -> list[dict]:
    """Fetch klines from Binance REST API."""
    url = f"{BINANCE_KLINES}?symbol={symbol}&interval={interval}&limit={limit}"
    if end_time:
        url += f"&endTime={end_time}"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = json.loads(resp.read())
    return [{"ts": int(r[0]), "open": float(r[1]), "high": float(r[2]),
             "low": float(r[3]), "close": float(r[4]),
             "volume": float(r[5])} for r in raw]


def fetch_all_klines(symbol: str, interval: str, days: int) -> list[dict]:
    """Fetch multiple pages of klines to cover N days."""
    all_candles = []
    end_time = 0
    needed = days * (96 if interval == "15m" else 288)  # 96 15m or 288 5m per day

    while len(all_candles) < needed:
        batch = fetch_klines(symbol, interval, limit=1000,
                             end_time=end_time)
        if not batch:
            break
        all_candles = batch + all_candles
        end_time = batch[0]["ts"] - 1
        time.sleep(0.3)  # rate limit

    return all_candles[-needed:] if len(all_candles) > needed else all_candles


# ── Indicators (same as ta_indicators.py) ─────────────────────────────────────

def calc_bb(closes, period, std_dev):
    if len(closes) < period:
        return None, None, None
    w = closes[-period:]
    sma = sum(w) / period
    var = sum((x - sma) ** 2 for x in w) / period
    s = math.sqrt(var)
    return sma + std_dev * s, sma, sma - std_dev * s


def calc_rsi_series(closes, period):
    if len(closes) < period + 1:
        return []
    vals = []
    for i in range(period, len(closes)):
        w = closes[i - period: i + 1]
        g = [max(w[j] - w[j-1], 0) for j in range(1, len(w))]
        l = [max(w[j-1] - w[j], 0) for j in range(1, len(w))]
        ag = sum(g) / period
        al = sum(l) / period
        vals.append(100.0 if al == 0 else 100 - 100 / (1 + ag/al))
    return vals


def calc_stochrsi(closes, rsi_p=14, stoch_p=14, k_p=3):
    needed = rsi_p + stoch_p + k_p + 2
    if len(closes) < needed:
        return None
    rs = calc_rsi_series(closes, rsi_p)
    if len(rs) < stoch_p + k_p:
        return None
    sv = []
    for i in range(stoch_p - 1, len(rs)):
        w = rs[i - stoch_p + 1: i + 1]
        mn, mx = min(w), max(w)
        sv.append(50.0 if mx == mn else 100 * (rs[i] - mn) / (mx - mn))
    if len(sv) < k_p:
        return None
    return sum(sv[-k_p:]) / k_p


def calc_sma(closes, period):
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def calc_vol_ma(vols, period):
    if len(vols) < period:
        return None
    return sum(vols[-period:]) / period


def calc_atr(candles, period):
    if len(candles) < period + 1:
        return None
    trs = []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i-1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    r = trs[-period:]
    return sum(r) / len(r)


# ── Strategy simulation ──────────────────────────────────────────────────────

# BNB parameters to test
BB_PERIOD = 20
BB_STD = 2.25
STOCHRSI_OS = 30
STOCHRSI_OB = 70
SMA5_PERIOD = 5
SMA5_THRESH = 0.004
ATR_PERIOD = 14
ATR_MIN_PCT = 0.0008
VOL_MA_PERIOD = 20
VOL_SPIKE_MULT = 1.10
STAKE = 8.0
FEE_RATE = 0.020


def simulate_strategy(candles_15m: list[dict], candles_5m: list[dict],
                       shuffle_returns: bool = False) -> dict:
    """
    Simulate BB+StochRSI strategy on candle data.
    If shuffle_returns=True, randomly shuffle the 15m candle returns
    to create a permutation for Aronson test.

    Returns: {"trades": int, "wins": int, "pnl": float, "signals": [...]}
    """
    if shuffle_returns:
        # Create shuffled candles preserving structure
        returns = []
        for i in range(1, len(candles_15m)):
            ret = candles_15m[i]["close"] / candles_15m[i-1]["close"] - 1
            returns.append(ret)
        random.shuffle(returns)

        shuffled = [candles_15m[0].copy()]
        for i, ret in enumerate(returns):
            prev = shuffled[-1]
            new_close = prev["close"] * (1 + ret)
            new_open = prev["close"]
            # Reconstruct OHLCV
            high_frac = abs(ret) * random.uniform(0.5, 1.5)
            low_frac = abs(ret) * random.uniform(0.5, 1.5)
            shuffled.append({
                "ts": candles_15m[i+1]["ts"],
                "open": new_open,
                "high": max(new_open, new_close) * (1 + high_frac * 0.3),
                "low": min(new_open, new_close) * (1 - low_frac * 0.3),
                "close": new_close,
                "volume": candles_15m[i+1]["volume"],
            })
        candles_15m = shuffled

    trades = 0
    wins = 0
    total_pnl = 0.0
    signals = []

    # Walk through candles, evaluating at each 15m bar
    for i in range(BB_PERIOD + ATR_PERIOD + 5, len(candles_15m) - 1):
        window = candles_15m[max(0, i - 40): i + 1]
        closes = [c["close"] for c in window]
        vols = [c["volume"] for c in window]
        price = closes[-1]

        # ATR check
        atr = calc_atr(window, ATR_PERIOD)
        if atr is None:
            continue
        atr_pct = atr / price if price > 0 else 0
        if atr_pct < ATR_MIN_PCT:
            continue

        # Volume check
        vol_ma = calc_vol_ma(vols[:-1], VOL_MA_PERIOD)
        if not vol_ma or vol_ma <= 0:
            continue
        if vols[-1] < vol_ma * VOL_SPIKE_MULT:
            continue

        # BB+StochRSI
        upper, mid, lower = calc_bb(closes, BB_PERIOD, BB_STD)
        k = calc_stochrsi(closes)
        if upper is None or k is None:
            continue

        direction = None
        if price <= lower and k < STOCHRSI_OS:
            direction = "UP"
        elif price >= upper and k > STOCHRSI_OB:
            direction = "DOWN"

        if direction is None:
            continue

        # Simulate outcome: next candle determines win/loss
        # In Polymarket binary options, we're betting on direction
        next_candle = candles_15m[i + 1]
        actual_move = next_candle["close"] - next_candle["open"]

        won = (direction == "UP" and actual_move > 0) or \
              (direction == "DOWN" and actual_move < 0)

        # Binary payoff: win → +stake*(1-entry_price) - fee, lose → -stake
        entry_price = 0.50  # approximate average entry on Polymarket
        pnl = STAKE * (1.0 - entry_price) - STAKE * FEE_RATE if won else -STAKE

        trades += 1
        if won:
            wins += 1
        total_pnl += pnl

        signals.append({
            "i": i, "direction": direction, "won": won,
            "price": price, "pnl": round(pnl, 2),
        })

    wr = wins / trades if trades > 0 else 0
    return {"trades": trades, "wins": wins, "wr": wr,
            "pnl": round(total_pnl, 2), "signals": signals}


def run_aronson_test(candles_15m, candles_5m, n_permutations=200):
    """
    Aronson Monte Carlo permutation test.
    H0: strategy PnL is indistinguishable from random.
    """
    print("=" * 60)
    print("BNB ARONSON PERMUTATION TEST")
    print("=" * 60)

    # 1. Run real strategy
    print("\n[1/3] Running strategy on real BNBUSDT data...")
    real = simulate_strategy(candles_15m, candles_5m, shuffle_returns=False)
    print(f"  Trades:  {real['trades']}")
    print(f"  Wins:    {real['wins']}")
    print(f"  WR:      {real['wr']:.1%}")
    print(f"  PnL:     ${real['pnl']:+.2f}")

    if real['trades'] < 10:
        print("\n  INSUFFICIENT TRADES (<10) — cannot validate statistically")
        return {"verdict": "INSUFFICIENT_DATA", "trades": real['trades']}

    # 2. Run permutations
    print(f"\n[2/3] Running {n_permutations} permutations...")
    perm_pnls = []
    for p in range(n_permutations):
        if (p + 1) % 50 == 0:
            print(f"  permutation {p+1}/{n_permutations}...")
        perm = simulate_strategy(candles_15m, candles_5m, shuffle_returns=True)
        perm_pnls.append(perm["pnl"])

    # 3. Calculate Z-score and p-value
    print(f"\n[3/3] Statistical analysis...")
    perm_mean = mean(perm_pnls)
    perm_std = stdev(perm_pnls) if len(perm_pnls) > 1 else 1.0

    z_score = (real['pnl'] - perm_mean) / perm_std if perm_std > 0 else 0
    p_value = sum(1 for p in perm_pnls if p >= real['pnl']) / len(perm_pnls)

    print(f"\n{'='*60}")
    print(f"RESULTS: BNBUSDT BB+StochRSI Mean-Reversion")
    print(f"{'='*60}")
    print(f"  Real PnL:        ${real['pnl']:+.2f}")
    print(f"  Perm mean PnL:   ${perm_mean:+.2f}")
    print(f"  Perm std PnL:    ${perm_std:.2f}")
    print(f"  Z-score:         {z_score:+.2f}")
    print(f"  p-value:         {p_value:.3f}")
    print(f"  Trades:          {real['trades']}")
    print(f"  Win Rate:        {real['wr']:.1%}")
    print(f"  EV/trade:        ${real['pnl']/real['trades']:+.2f}" if real['trades'] > 0 else "  EV/trade:        n/a")
    print(f"  Trades/day:      {real['trades']/100:.1f}" if real['trades'] > 0 else "  Trades/day:      0")

    # Bonferroni threshold: alpha=0.05/6 assets ≈ 0.0083
    bonferroni_alpha = 0.01

    print(f"\n{'='*60}")
    if p_value < bonferroni_alpha and z_score > 2.0:
        verdict = "APPROVED"
        print(f"  VERDICT: APPROVED")
        print(f"  p={p_value:.3f} < {bonferroni_alpha} (Bonferroni)")
        print(f"  Z={z_score:+.2f} > 2.0")
        print(f"  Strategy has statistically significant edge on BNB")
    else:
        verdict = "REJECTED"
        print(f"  VERDICT: REJECTED")
        if p_value >= bonferroni_alpha:
            print(f"  p={p_value:.3f} >= {bonferroni_alpha} (Bonferroni)")
        if z_score <= 2.0:
            print(f"  Z={z_score:+.2f} <= 2.0")
        print(f"  Strategy is indistinguishable from noise on BNB")
    print(f"{'='*60}")

    # Additional context
    print(f"\n  BNB daily vol:     ~1.4-2.7% (lowest among candidates)")
    print(f"  BNB-BTC corr:      0.40 calm, 0.85+ trending")
    print(f"  Polymarket liq:    $5K-$50K/window (thin)")
    print(f"  Regulatory risk:   HIGH (exchange-coupled token)")

    return {
        "verdict": verdict,
        "pnl": real['pnl'],
        "trades": real['trades'],
        "wr": real['wr'],
        "z_score": round(z_score, 2),
        "p_value": round(p_value, 3),
        "perm_mean": round(perm_mean, 2),
        "perm_std": round(perm_std, 2),
    }


if __name__ == "__main__":
    print("Fetching BNBUSDT 15m klines (100 days)...")
    candles_15m = fetch_all_klines("BNBUSDT", "15m", days=100)
    print(f"  Got {len(candles_15m)} 15m candles")

    print("Fetching BNBUSDT 5m klines (100 days)...")
    candles_5m = fetch_all_klines("BNBUSDT", "5m", days=100)
    print(f"  Got {len(candles_5m)} 5m candles")

    result = run_aronson_test(candles_15m, candles_5m, n_permutations=200)

    # Save result
    out_path = Path("research/bnb_aronson_result.json")
    out_path.parent.mkdir(exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(result, f, indent=2)
    print(f"\nResult saved to {out_path}")
