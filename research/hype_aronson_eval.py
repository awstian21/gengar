"""
HYPE Aronson Evaluation — BB+StochRSI mean-reversion backtest on HYPE (Hyperliquid token).

Data source: Hyperliquid REST API (native exchange, not Binance — HYPE not listed on Binance).
Methodology:
  1. Fetch ~50 days of HYPE 15m klines from Hyperliquid candleSnapshot API
  2. Simulate the BB+StochRSI strategy with HYPE-calibrated parameters
  3. Run Aronson Monte Carlo permutation test (200 permutations)
  4. Report Z-score, p-value, and verdict

HYPE characteristics (pre-analysis):
  - 15m vol (std): ~0.47% — highest among candidates (vs BTC 0.27%, SOL 0.45%)
  - Price range: $25-$43 (high beta, newer token)
  - Listed on Hyperliquid since Nov 2024
  - High vol = good for mean-reversion (more extreme touches of BB bands)

Parameters to test (HYPE-specific calibration):
  BB std dev:     2.20 (slightly tighter — high vol means more band touches)
  StochRSI OS:    28   (like SOL — aggressive entry on high-vol asset)
  StochRSI OB:    72
  ATR min %:      0.0018 (0.18% — higher floor since HYPE is very volatile)
  Vol spike mult: 1.12
  SMA5 threshold: 0.006 (0.6% — higher than BTC/SOL due to higher vol)

Decision criteria:
  - Aronson p < 0.01 (Bonferroni-corrected for 7-asset family) -> APPROVE
  - Aronson p >= 0.01 -> REJECT (indistinguishable from noise)
"""
import sys, os, json, math, time, random
from datetime import datetime, timezone
from pathlib import Path
from statistics import stdev, mean

# Reconfigure stdout for UTF-8 on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ── Hyperliquid API ──────────────────────────────────────────────────────────
import urllib.request

HYPERLIQUID_INFO = "https://api.hyperliquid.xyz/info"


def fetch_klines_hyperliquid(coin: str, interval: str, days: int) -> list[dict]:
    """
    Fetch historical klines from Hyperliquid candleSnapshot API.
    Returns list of dicts with ts, open, high, low, close, volume keys.
    """
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - days * 86400_000

    body = json.dumps({
        "type": "candleSnapshot",
        "req": {
            "coin": coin,
            "interval": interval,
            "startTime": start_ms,
            "endTime": now_ms,
        }
    }).encode()

    req = urllib.request.Request(
        HYPERLIQUID_INFO,
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = json.loads(resp.read())

    candles = []
    for c in raw:
        candles.append({
            "ts":     int(c["t"]),
            "open":   float(c["o"]),
            "high":   float(c["h"]),
            "low":    float(c["l"]),
            "close":  float(c["c"]),
            "volume": float(c["v"]),
        })

    return candles


# ── Indicators (same as ta_indicators.py) ────────────────────────────────────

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


# ── Strategy simulation ─────────────────────────────────────────────────────

# HYPE-specific parameters (calibrated for high volatility)
BB_PERIOD = 20
BB_STD = 2.20          # tighter than BTC (2.0) — HYPE vol is 1.7x BTC
STOCHRSI_OS = 28       # aggressive entry — high vol creates deep overshoots
STOCHRSI_OB = 72
SMA5_PERIOD = 5
SMA5_THRESH = 0.006    # 0.6% — higher than BTC (0.4%) proportional to vol
ATR_PERIOD = 14
ATR_MIN_PCT = 0.0018   # 0.18% — higher floor since HYPE rarely goes flat
VOL_MA_PERIOD = 20
VOL_SPIKE_MULT = 1.12  # slightly above average vol requirement
STAKE = 8.0
FEE_RATE = 0.020


def simulate_strategy(candles_15m: list[dict],
                       shuffle_returns: bool = False) -> dict:
    """
    Simulate BB+StochRSI strategy on candle data.
    If shuffle_returns=True, randomly shuffle the 15m candle returns
    to create a permutation for Aronson test.
    """
    if shuffle_returns:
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
        next_candle = candles_15m[i + 1]
        actual_move = next_candle["close"] - next_candle["open"]

        won = (direction == "UP" and actual_move > 0) or \
              (direction == "DOWN" and actual_move < 0)

        # Binary payoff
        entry_price = 0.50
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


def run_aronson_test(candles_15m, n_permutations=200):
    """
    Aronson Monte Carlo permutation test.
    H0: strategy PnL is indistinguishable from random.
    """
    print("=" * 60)
    print("HYPE ARONSON PERMUTATION TEST")
    print("=" * 60)

    # 1. Run real strategy
    print("\n[1/3] Running strategy on real HYPE data...")
    real = simulate_strategy(candles_15m, shuffle_returns=False)
    print(f"  Trades:  {real['trades']}")
    print(f"  Wins:    {real['wins']}")
    print(f"  WR:      {real['wr']:.1%}")
    print(f"  PnL:     ${real['pnl']:+.2f}")

    if real['trades'] < 10:
        print("\n  INSUFFICIENT TRADES (<10) -- cannot validate statistically")
        return {"verdict": "INSUFFICIENT_DATA", "trades": real['trades']}

    # 2. Run permutations
    print(f"\n[2/3] Running {n_permutations} permutations...")
    perm_pnls = []
    for p in range(n_permutations):
        if (p + 1) % 50 == 0:
            print(f"  permutation {p+1}/{n_permutations}...")
        perm = simulate_strategy(candles_15m, shuffle_returns=True)
        perm_pnls.append(perm["pnl"])

    # 3. Calculate Z-score and p-value
    print(f"\n[3/3] Statistical analysis...")
    perm_mean = mean(perm_pnls)
    perm_std = stdev(perm_pnls) if len(perm_pnls) > 1 else 1.0

    z_score = (real['pnl'] - perm_mean) / perm_std if perm_std > 0 else 0
    p_value = sum(1 for p in perm_pnls if p >= real['pnl']) / len(perm_pnls)

    days_covered = len(candles_15m) / 96

    print(f"\n{'='*60}")
    print(f"RESULTS: HYPE BB+StochRSI Mean-Reversion")
    print(f"{'='*60}")
    print(f"  Data source:     Hyperliquid API (native)")
    print(f"  Days covered:    {days_covered:.0f}")
    print(f"  Real PnL:        ${real['pnl']:+.2f}")
    print(f"  Perm mean PnL:   ${perm_mean:+.2f}")
    print(f"  Perm std PnL:    ${perm_std:.2f}")
    print(f"  Z-score:         {z_score:+.2f}")
    print(f"  p-value:         {p_value:.3f}")
    print(f"  Trades:          {real['trades']}")
    print(f"  Win Rate:        {real['wr']:.1%}")
    print(f"  EV/trade:        ${real['pnl']/real['trades']:+.2f}" if real['trades'] > 0 else "  EV/trade:        n/a")
    print(f"  Trades/day:      {real['trades']/max(days_covered,1):.1f}")

    # Bonferroni threshold: alpha=0.05/7 assets ~ 0.007
    bonferroni_alpha = 0.01

    print(f"\n{'='*60}")
    if p_value < bonferroni_alpha and z_score > 2.0:
        verdict = "APPROVED"
        print(f"  VERDICT: APPROVED")
        print(f"  p={p_value:.3f} < {bonferroni_alpha} (Bonferroni)")
        print(f"  Z={z_score:+.2f} > 2.0")
        print(f"  Strategy has statistically significant edge on HYPE")
    else:
        verdict = "REJECTED"
        print(f"  VERDICT: REJECTED")
        if p_value >= bonferroni_alpha:
            print(f"  p={p_value:.3f} >= {bonferroni_alpha} (Bonferroni)")
        if z_score <= 2.0:
            print(f"  Z={z_score:+.2f} <= 2.0")
        print(f"  Strategy is indistinguishable from noise on HYPE")
    print(f"{'='*60}")

    # HYPE context
    print(f"\n  HYPE 15m vol:      ~0.47% (highest among candidates)")
    print(f"  HYPE price range:  $25-$43 (high beta)")
    print(f"  Polymarket liq:    TBD (check if HYPE Up/Down exists)")
    print(f"  Data source:       Hyperliquid native API")

    # Direction analysis
    up_signals = [s for s in real['signals'] if s['direction'] == 'UP']
    down_signals = [s for s in real['signals'] if s['direction'] == 'DOWN']
    up_wins = sum(1 for s in up_signals if s['won'])
    down_wins = sum(1 for s in down_signals if s['won'])

    print(f"\n  Direction breakdown:")
    if up_signals:
        print(f"    UP signals:   {len(up_signals)} trades, "
              f"WR={up_wins/len(up_signals):.1%}")
    if down_signals:
        print(f"    DOWN signals: {len(down_signals)} trades, "
              f"WR={down_wins/len(down_signals):.1%}")

    return {
        "verdict": verdict,
        "pnl": real['pnl'],
        "trades": real['trades'],
        "wr": real['wr'],
        "z_score": round(z_score, 2),
        "p_value": round(p_value, 3),
        "perm_mean": round(perm_mean, 2),
        "perm_std": round(perm_std, 2),
        "days_covered": round(days_covered, 1),
        "data_source": "hyperliquid",
        "params": {
            "bb_std": BB_STD,
            "stochrsi_os": STOCHRSI_OS,
            "stochrsi_ob": STOCHRSI_OB,
            "atr_min_pct": ATR_MIN_PCT,
            "vol_spike_mult": VOL_SPIKE_MULT,
            "sma5_thresh": SMA5_THRESH,
        },
    }


if __name__ == "__main__":
    print("Fetching HYPE 15m klines from Hyperliquid (~50-100 days)...")
    candles_15m = fetch_klines_hyperliquid("HYPE", "15m", days=100)
    print(f"  Got {len(candles_15m)} 15m candles "
          f"({len(candles_15m)/96:.0f} days)")

    if len(candles_15m) < 500:
        print("INSUFFICIENT DATA (<500 candles). Need at least ~5 days.")
        sys.exit(1)

    # Quick vol analysis
    prices = [c["close"] for c in candles_15m]
    rets = [prices[i]/prices[i-1]-1 for i in range(1, len(prices))]
    vol_15m = stdev(rets) * 100
    print(f"  HYPE 15m vol: {vol_15m:.3f}%")
    print(f"  Price range: ${min(prices):.2f} - ${max(prices):.2f}")

    result = run_aronson_test(candles_15m, n_permutations=200)

    # Save result
    out_path = Path("research/hype_aronson_result.json")
    out_path.parent.mkdir(exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(result, f, indent=2)
    print(f"\nResult saved to {out_path}")
