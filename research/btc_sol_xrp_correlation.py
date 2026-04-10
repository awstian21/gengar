"""
btc_sol_xrp_correlation.py — Análisis de correlación temporal BTC -> SOL/XRP
Investiga si BTC actúa como indicador líder para SOL y XRP en 15m y 5m.

Ejecutar desde D:\claude\polybot\ con:
    python research/btc_sol_xrp_correlation.py
"""

import sys
import io
import json
import math
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone

# Windows UTF-8 fix
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
BINANCE_KLINES = "https://api.binance.com/api/v3/klines"
SYMBOLS = ["BTCUSDT", "SOLUSDT", "XRPUSDT"]
INTERVAL_15M = "15m"
INTERVAL_5M  = "5m"
LIMIT        = 1000
OUTPUT_FILE  = "research/btc_correlation_results.json"

# BB + StochRSI params (exactos de auto_sol.py / auto_xrp.py)
BB_PERIOD   = 20
BB_STD_SOL  = 2.30
BB_STD_XRP  = 2.30
STOCHRSI_RSI_P   = 14
STOCHRSI_STOCH_P = 14
STOCHRSI_K_P     = 3
SOL_OS_THRESH    = 28   # SOL oversold
XRP_OS_THRESH    = 30   # XRP oversold
XRP_OB_THRESH    = 72   # XRP overbought (DOWN signal)

BOOTSTRAP_N = 2000
BOOTSTRAP_SEED = 42

# ---------------------------------------------------------------------------
# DATA FETCHING
# ---------------------------------------------------------------------------

def fetch_klines(symbol: str, interval: str, limit: int) -> list:
    """Fetch klines from Binance public API. Returns list of dicts."""
    params = urllib.parse.urlencode({
        "symbol": symbol,
        "interval": interval,
        "limit": limit
    })
    url = f"{BINANCE_KLINES}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = json.loads(resp.read().decode())
    candles = []
    for r in raw:
        candles.append({
            "open_time": int(r[0]),
            "open":  float(r[1]),
            "high":  float(r[2]),
            "low":   float(r[3]),
            "close": float(r[4]),
            "volume": float(r[5]),
        })
    return candles


def fetch_all_symbols(interval: str, limit: int) -> dict:
    data = {}
    for sym in SYMBOLS:
        print(f"  Fetching {sym} {interval} ({limit} candles)...")
        try:
            data[sym] = fetch_klines(sym, interval, limit)
            time.sleep(0.25)  # polite
        except Exception as e:
            print(f"  ERROR fetching {sym}: {e}")
            data[sym] = []
    return data


# ---------------------------------------------------------------------------
# TECHNICAL INDICATORS (identical to ta_indicators.py)
# ---------------------------------------------------------------------------

def calc_rsi_series(closes: list, period: int = 14) -> list:
    if len(closes) < period + 1:
        return []
    rsi_values = []
    for i in range(period, len(closes)):
        window = closes[i - period: i + 1]
        gains  = [max(window[j] - window[j-1], 0.0) for j in range(1, len(window))]
        losses = [max(window[j-1] - window[j], 0.0) for j in range(1, len(window))]
        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period
        if avg_loss == 0:
            rsi_values.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_values.append(100.0 - (100.0 / (1.0 + rs)))
    return rsi_values


def calc_stochrsi(closes: list, rsi_period=14, stoch_period=14, k_period=3):
    needed = rsi_period + stoch_period + k_period + 2
    if len(closes) < needed:
        return None
    rsi_series = calc_rsi_series(closes, rsi_period)
    if len(rsi_series) < stoch_period + k_period:
        return None
    stochrsi_vals = []
    for i in range(stoch_period - 1, len(rsi_series)):
        window  = rsi_series[i - stoch_period + 1: i + 1]
        rsi_min = min(window)
        rsi_max = max(window)
        denom   = rsi_max - rsi_min
        if denom == 0:
            stochrsi_vals.append(50.0)
        else:
            stochrsi_vals.append(100.0 * (rsi_series[i] - rsi_min) / denom)
    if len(stochrsi_vals) < k_period:
        return None
    return sum(stochrsi_vals[-k_period:]) / k_period


def calc_bb(closes: list, period: int, std_dev: float):
    if len(closes) < period:
        return (None, None, None)
    window   = closes[-period:]
    sma      = sum(window) / period
    variance = sum((x - sma) ** 2 for x in window) / period
    std      = math.sqrt(variance)
    return (sma + std_dev * std, sma, sma - std_dev * std)


# ---------------------------------------------------------------------------
# RETURNS + DIRECTION
# ---------------------------------------------------------------------------

def log_returns(candles: list) -> list:
    """Log returns per candle: log(close/prev_close)."""
    rets = []
    for i in range(1, len(candles)):
        prev = candles[i-1]["close"]
        curr = candles[i]["close"]
        if prev > 0:
            rets.append(math.log(curr / prev))
        else:
            rets.append(0.0)
    return rets


def directions(candles: list) -> list:
    """1 if close > open, -1 if close < open, 0 if equal."""
    return [
        1 if c["close"] > c["open"] else (-1 if c["close"] < c["open"] else 0)
        for c in candles
    ]


# ---------------------------------------------------------------------------
# STATISTICS HELPERS
# ---------------------------------------------------------------------------

def pearson(x: list, y: list) -> float:
    n = len(x)
    if n < 3:
        return float("nan")
    mx = sum(x) / n
    my = sum(y) / n
    num   = sum((x[i] - mx) * (y[i] - my) for i in range(n))
    dx    = math.sqrt(sum((v - mx)**2 for v in x))
    dy    = math.sqrt(sum((v - my)**2 for v in y))
    if dx == 0 or dy == 0:
        return float("nan")
    return num / (dx * dy)


def mean(lst: list) -> float:
    if not lst:
        return float("nan")
    return sum(lst) / len(lst)


def stdev(lst: list) -> float:
    if len(lst) < 2:
        return 0.0
    m = mean(lst)
    return math.sqrt(sum((x - m)**2 for x in lst) / (len(lst) - 1))


def linreg(x: list, y: list):
    """OLS linear regression y ~ x. Returns (beta, intercept, r2, p_value_approx)."""
    n = len(x)
    if n < 4:
        return (float("nan"), float("nan"), float("nan"), float("nan"))
    mx = mean(x)
    my = mean(y)
    sxy = sum((x[i] - mx) * (y[i] - my) for i in range(n))
    sxx = sum((x[i] - mx)**2 for i in range(n))
    if sxx == 0:
        return (0.0, my, 0.0, 1.0)
    beta  = sxy / sxx
    alpha = my - beta * mx
    y_hat = [alpha + beta * x[i] for i in range(n)]
    ss_res = sum((y[i] - y_hat[i])**2 for i in range(n))
    ss_tot = sum((y[i] - my)**2 for i in range(n))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    # t-statistic for beta, approx p-value via Student-t CDF approx
    se_res = math.sqrt(ss_res / max(n - 2, 1))
    se_beta = se_res / math.sqrt(sxx) if sxx > 0 else 1e-10
    t_stat = beta / se_beta if se_beta > 0 else 0.0
    # Two-tailed p-value approximation using normal distribution for large n
    p_val = 2 * (1 - normal_cdf(abs(t_stat)))
    return (beta, alpha, r2, p_val)


def normal_cdf(z: float) -> float:
    """Approximation of standard normal CDF using erf."""
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


# ---------------------------------------------------------------------------
# BOOTSTRAP CI
# ---------------------------------------------------------------------------

def bootstrap_mean_ci(data: list, n_boot: int = BOOTSTRAP_N, seed: int = BOOTSTRAP_SEED, ci: float = 0.95) -> tuple:
    """Bootstrap confidence interval for the mean of binary data (proportions)."""
    import random
    rng = random.Random(seed)
    n = len(data)
    if n == 0:
        return (float("nan"), float("nan"))
    boot_means = []
    for _ in range(n_boot):
        sample = [data[rng.randint(0, n-1)] for _ in range(n)]
        boot_means.append(sum(sample) / n)
    boot_means.sort()
    lo = boot_means[int((1 - ci) / 2 * n_boot)]
    hi = boot_means[int((1 + ci) / 2 * n_boot)]
    return (lo, hi)


# ---------------------------------------------------------------------------
# SYNC CANDLES BY OPEN_TIME
# ---------------------------------------------------------------------------

def align_candles(a: list, b: list) -> tuple:
    """Align two candle lists by open_time. Returns (a_aligned, b_aligned)."""
    a_map = {c["open_time"]: c for c in a}
    b_map = {c["open_time"]: c for c in b}
    common = sorted(set(a_map.keys()) & set(b_map.keys()))
    return ([a_map[t] for t in common], [b_map[t] for t in common])


def align_three(a: list, b: list, c: list) -> tuple:
    a_map = {x["open_time"]: x for x in a}
    b_map = {x["open_time"]: x for x in b}
    c_map = {x["open_time"]: x for x in c}
    common = sorted(set(a_map.keys()) & set(b_map.keys()) & set(c_map.keys()))
    return (
        [a_map[t] for t in common],
        [b_map[t] for t in common],
        [c_map[t] for t in common],
    )


# ---------------------------------------------------------------------------
# SECTION 2: RETURN CORRELATIONS
# ---------------------------------------------------------------------------

def correlation_analysis(btc: list, sol: list, xrp: list) -> dict:
    """Pearson correlation of log-returns at lag 0, 1, 2, 3."""
    btc_r = log_returns(btc)
    sol_r = log_returns(sol)
    xrp_r = log_returns(xrp)

    n = min(len(btc_r), len(sol_r), len(xrp_r))
    btc_r = btc_r[-n:]
    sol_r = sol_r[-n:]
    xrp_r = xrp_r[-n:]

    result = {
        "sync_correlation": {
            "BTC_SOL": round(pearson(btc_r, sol_r), 4),
            "BTC_XRP": round(pearson(btc_r, xrp_r), 4),
            "SOL_XRP": round(pearson(sol_r, xrp_r), 4),
        },
        "lag_correlation": {}
    }

    for lag in range(1, 5):
        if n > lag + 2:
            btc_lag = btc_r[:n - lag]
            sol_fut = sol_r[lag:]
            xrp_fut = xrp_r[lag:]
            m = min(len(btc_lag), len(sol_fut), len(xrp_fut))
            result["lag_correlation"][f"BTC_leads_SOL_{lag}"] = round(
                pearson(btc_lag[:m], sol_fut[:m]), 4
            )
            result["lag_correlation"][f"BTC_leads_XRP_{lag}"] = round(
                pearson(btc_lag[:m], xrp_fut[:m]), 4
            )
    return result


# ---------------------------------------------------------------------------
# SECTION 3: DIRECTIONAL AGREEMENT + BOOTSTRAP CI
# ---------------------------------------------------------------------------

def directional_agreement(btc: list, sol: list, xrp: list) -> dict:
    """P(alt_dir == btc_dir) same candle and lag-1."""
    btc_d = directions(btc)
    sol_d = directions(sol)
    xrp_d = directions(xrp)

    n = min(len(btc_d), len(sol_d), len(xrp_d))
    btc_d = btc_d[-n:]
    sol_d = sol_d[-n:]
    xrp_d = xrp_d[-n:]

    def agreement_rate(a: list, b: list) -> float:
        matches = [1 if a[i] == b[i] else 0 for i in range(len(a))]
        return sum(matches) / len(matches) if matches else float("nan"), matches

    # Same candle
    sol_sync_rate,  sol_sync_arr  = agreement_rate(btc_d, sol_d)
    xrp_sync_rate,  xrp_sync_arr  = agreement_rate(btc_d, xrp_d)
    # BTC[t-1] vs SOL[t] / XRP[t]
    btc_lag1 = btc_d[:-1]
    sol_lag1 = sol_d[1:]
    xrp_lag1 = xrp_d[1:]
    sol_lag_rate,  sol_lag_arr   = agreement_rate(btc_lag1, sol_lag1)
    xrp_lag_rate,  xrp_lag_arr   = agreement_rate(btc_lag1, xrp_lag1)

    ci_sol_sync  = bootstrap_mean_ci(sol_sync_arr)
    ci_xrp_sync  = bootstrap_mean_ci(xrp_sync_arr)
    ci_sol_lag1  = bootstrap_mean_ci(sol_lag_arr)
    ci_xrp_lag1  = bootstrap_mean_ci(xrp_lag_arr)

    return {
        "SOL_same_candle": round(sol_sync_rate, 4),
        "SOL_btc_lag1":    round(sol_lag_rate, 4),
        "XRP_same_candle": round(xrp_sync_rate, 4),
        "XRP_btc_lag1":    round(xrp_lag_rate, 4),
        "n":               n,
        "CI_95_lower": {
            "SOL_same_candle": round(ci_sol_sync[0], 4),
            "SOL_btc_lag1":    round(ci_sol_lag1[0], 4),
            "XRP_same_candle": round(ci_xrp_sync[0], 4),
            "XRP_btc_lag1":    round(ci_xrp_lag1[0], 4),
        },
        "CI_95_upper": {
            "SOL_same_candle": round(ci_sol_sync[1], 4),
            "SOL_btc_lag1":    round(ci_sol_lag1[1], 4),
            "XRP_same_candle": round(ci_xrp_sync[1], 4),
            "XRP_btc_lag1":    round(ci_xrp_lag1[1], 4),
        },
    }


# ---------------------------------------------------------------------------
# SECTION 4: CONDITIONAL WIN RATE WITH BB+StochRSI SIGNALS
# ---------------------------------------------------------------------------

def compute_signals_and_wr(btc: list, alt: list, os_thresh: float, bb_std: float, label: str) -> dict:
    """
    For each candle i where alt has BB+StochRSI UP signal:
    - Check BTC direction same candle (t) and previous (t-1)
    - Win = alt closes up (close > open) on candle i+1 (forward 1 candle as proxy)
    Actually: win = close_t > open_t of the alt candle itself (signal candle direction)
    But signals fire at candle close, so we use next candle's direction as the outcome.
    """
    n = min(len(btc), len(alt))
    btc = btc[-n:]
    alt = alt[-n:]

    # Need enough candles for indicators
    min_needed = BB_PERIOD + STOCHRSI_RSI_P + STOCHRSI_STOCH_P + STOCHRSI_K_P + 5

    results = {
        "btc_up_concurrent": {"wins": 0, "losses": 0},
        "btc_down_concurrent": {"wins": 0, "losses": 0},
        "btc_up_lag1": {"wins": 0, "losses": 0},
        "btc_down_lag1": {"wins": 0, "losses": 0},
    }

    for i in range(min_needed, n - 1):
        alt_closes = [alt[j]["close"] for j in range(i - BB_PERIOD - 40, i + 1)]
        upper, mid, lower = calc_bb(alt_closes, BB_PERIOD, bb_std)
        k = calc_stochrsi(alt_closes, STOCHRSI_RSI_P, STOCHRSI_STOCH_P, STOCHRSI_K_P)

        if lower is None or k is None:
            continue

        # UP signal: price <= lower BB AND stochrsi_k < threshold
        alt_price = alt[i]["close"]
        if alt_price <= lower and k < os_thresh:
            # Outcome: next candle direction
            outcome_win = 1 if alt[i+1]["close"] > alt[i+1]["open"] else 0

            # BTC direction: same candle i
            btc_concurrent_up = 1 if btc[i]["close"] > btc[i]["open"] else 0
            # BTC direction: candle i-1
            btc_lag1_up = 1 if btc[i-1]["close"] > btc[i-1]["open"] else 0

            if btc_concurrent_up:
                if outcome_win:
                    results["btc_up_concurrent"]["wins"] += 1
                else:
                    results["btc_up_concurrent"]["losses"] += 1
            else:
                if outcome_win:
                    results["btc_down_concurrent"]["wins"] += 1
                else:
                    results["btc_down_concurrent"]["losses"] += 1

            if btc_lag1_up:
                if outcome_win:
                    results["btc_up_lag1"]["wins"] += 1
                else:
                    results["btc_up_lag1"]["losses"] += 1
            else:
                if outcome_win:
                    results["btc_down_lag1"]["wins"] += 1
                else:
                    results["btc_down_lag1"]["losses"] += 1

    def wr(d):
        total = d["wins"] + d["losses"]
        return {"wr": round(d["wins"] / total, 4) if total > 0 else float("nan"),
                "n": total}

    return {
        "btc_up_concurrent":   wr(results["btc_up_concurrent"]),
        "btc_down_concurrent": wr(results["btc_down_concurrent"]),
        "btc_up_lag1":         wr(results["btc_up_lag1"]),
        "btc_down_lag1":       wr(results["btc_down_lag1"]),
    }


# ---------------------------------------------------------------------------
# SECTION 5: ROLLING CORRELATION + HOURLY BREAKDOWN
# ---------------------------------------------------------------------------

def rolling_correlation(btc: list, alt: list, window: int = 50) -> list:
    """Pearson correlation in rolling windows of `window` candles."""
    btc_r = log_returns(btc)
    alt_r = log_returns(alt)
    n = min(len(btc_r), len(alt_r))
    btc_r = btc_r[-n:]
    alt_r = alt_r[-n:]
    corrs = []
    for i in range(window, n):
        b_w = btc_r[i - window:i]
        a_w = alt_r[i - window:i]
        corrs.append(pearson(b_w, a_w))
    return corrs


def hourly_correlation(btc: list, sol: list, xrp: list) -> dict:
    """Correlation broken down by UTC hour bands."""
    # Align
    btc_a, sol_a, xrp_a = align_three(btc, sol, xrp)
    n = len(btc_a)
    bands = {
        "00-08": [],
        "08-13": [],
        "13-16": [],
        "16-24": [],
    }

    for i in range(1, n):
        ts_ms = btc_a[i]["open_time"]
        hour  = (ts_ms // 3_600_000) % 24
        btc_r = math.log(btc_a[i]["close"] / btc_a[i-1]["close"]) if btc_a[i-1]["close"] > 0 else 0
        sol_r = math.log(sol_a[i]["close"] / sol_a[i-1]["close"]) if sol_a[i-1]["close"] > 0 else 0
        xrp_r = math.log(xrp_a[i]["close"] / xrp_a[i-1]["close"]) if xrp_a[i-1]["close"] > 0 else 0

        if 0 <= hour < 8:
            bands["00-08"].append((btc_r, sol_r, xrp_r))
        elif 8 <= hour < 13:
            bands["08-13"].append((btc_r, sol_r, xrp_r))
        elif 13 <= hour < 16:
            bands["13-16"].append((btc_r, sol_r, xrp_r))
        else:
            bands["16-24"].append((btc_r, sol_r, xrp_r))

    result = {}
    for band, rows in bands.items():
        if len(rows) < 5:
            result[band] = {"BTC_SOL": float("nan"), "BTC_XRP": float("nan"), "n": len(rows)}
            continue
        b = [r[0] for r in rows]
        s = [r[1] for r in rows]
        x = [r[2] for r in rows]
        result[band] = {
            "BTC_SOL": round(pearson(b, s), 4),
            "BTC_XRP": round(pearson(b, x), 4),
            "n": len(rows)
        }
    return result


# ---------------------------------------------------------------------------
# SECTION 6: GRANGER CAUSALITY (simple OLS)
# ---------------------------------------------------------------------------

def granger_analysis(btc: list, alt: list, max_lag: int = 4) -> list:
    """Simple Granger: alt_return[t] ~ btc_return[t-k] for k in 1..max_lag."""
    btc_r = log_returns(btc)
    alt_r = log_returns(alt)
    n = min(len(btc_r), len(alt_r))
    btc_r = btc_r[-n:]
    alt_r = alt_r[-n:]
    results = []
    for lag in range(1, max_lag + 1):
        x = btc_r[:n - lag]
        y = alt_r[lag:]
        m = min(len(x), len(y))
        x, y = x[:m], y[:m]
        beta, alpha, r2, pval = linreg(x, y)
        results.append({
            "lag": lag,
            "r2":    round(r2, 6),
            "beta":  round(beta, 6),
            "pvalue": round(pval, 6),
        })
    return results


# ---------------------------------------------------------------------------
# KEY FINDINGS GENERATOR
# ---------------------------------------------------------------------------

def generate_findings(corr: dict, dir_agree: dict, cwr_sol: dict, cwr_xrp: dict,
                      granger_sol: list, granger_xrp: list) -> list:
    findings = []

    # Sync correlation
    bs = corr["sync_correlation"]["BTC_SOL"]
    bx = corr["sync_correlation"]["BTC_XRP"]
    sx = corr["sync_correlation"]["SOL_XRP"]
    findings.append(f"Correlacion sincronica: BTC-SOL={bs:.3f}, BTC-XRP={bx:.3f}, SOL-XRP={sx:.3f}")

    # Lag correlations
    l1s = corr["lag_correlation"].get("BTC_leads_SOL_1", float("nan"))
    l1x = corr["lag_correlation"].get("BTC_leads_XRP_1", float("nan"))
    l2s = corr["lag_correlation"].get("BTC_leads_SOL_2", float("nan"))
    l2x = corr["lag_correlation"].get("BTC_leads_XRP_2", float("nan"))
    findings.append(f"BTC lidera SOL (lag1={l1s:.4f}, lag2={l2s:.4f}) — BTC lidera XRP (lag1={l1x:.4f}, lag2={l2x:.4f})")

    # Leadership quality
    if abs(l1s) > 0.08:
        findings.append(f"EDGE DETECTADO: BTC lidera SOL con r={l1s:.4f} en lag-1 (15m)")
    else:
        findings.append(f"Liderazgo BTC->SOL debil en lag-1 (r={l1s:.4f}), correlacion principalmente sincronica")

    if abs(l1x) > 0.08:
        findings.append(f"EDGE DETECTADO: BTC lidera XRP con r={l1x:.4f} en lag-1 (15m)")
    else:
        findings.append(f"Liderazgo BTC->XRP debil en lag-1 (r={l1x:.4f})")

    # Directional agreement
    ssc = dir_agree["SOL_same_candle"]
    sbl = dir_agree["SOL_btc_lag1"]
    xsc = dir_agree["XRP_same_candle"]
    xbl = dir_agree["XRP_btc_lag1"]
    findings.append(f"Acuerdo direccional SOL: mismo_candle={ssc:.1%}, btc_lag1={sbl:.1%}")
    findings.append(f"Acuerdo direccional XRP: mismo_candle={xsc:.1%}, btc_lag1={xbl:.1%}")

    if ssc > 0.60:
        findings.append(f"SOL se mueve en misma direccion que BTC {ssc:.0%} de los candles (fuerte co-movimiento)")
    if xsc > 0.60:
        findings.append(f"XRP se mueve en misma direccion que BTC {xsc:.0%} de los candles")

    # Conditional WR
    sol_up = cwr_sol.get("btc_up_concurrent", {})
    sol_dn = cwr_sol.get("btc_down_concurrent", {})
    if sol_up.get("n", 0) > 3 and sol_dn.get("n", 0) > 3:
        diff = sol_up["wr"] - sol_dn["wr"]
        findings.append(f"SOL signal: WR cuando BTC UP={sol_up['wr']:.1%}(n={sol_up['n']}) vs BTC DOWN={sol_dn['wr']:.1%}(n={sol_dn['n']}) — diferencia={diff:+.1%}")
        if abs(diff) > 0.10:
            findings.append(f"RECOMENDACION SOL: Filtrar entradas segun direccion BTC (edge={diff:+.1%})")

    xrp_up = cwr_xrp.get("btc_up_concurrent", {})
    xrp_dn = cwr_xrp.get("btc_down_concurrent", {})
    if xrp_up.get("n", 0) > 3 and xrp_dn.get("n", 0) > 3:
        diff = xrp_up["wr"] - xrp_dn["wr"]
        findings.append(f"XRP signal: WR cuando BTC UP={xrp_up['wr']:.1%}(n={xrp_up['n']}) vs BTC DOWN={xrp_dn['wr']:.1%}(n={xrp_dn['n']}) — diferencia={diff:+.1%}")
        if abs(diff) > 0.10:
            findings.append(f"RECOMENDACION XRP: Filtrar entradas segun direccion BTC (edge={diff:+.1%})")

    # Granger
    g1s = next((g for g in granger_sol if g["lag"] == 1), {})
    g1x = next((g for g in granger_xrp if g["lag"] == 1), {})
    if g1s:
        findings.append(f"Granger SOL lag1: beta={g1s['beta']:.4f}, R2={g1s['r2']:.4f}, p={g1s['pvalue']:.4f}")
        if g1s["pvalue"] < 0.05:
            findings.append(f"ESTADISTICAMENTE SIGNIFICATIVO: BTC -> SOL lag1 (p={g1s['pvalue']:.4f})")
        else:
            findings.append(f"No significativo: BTC -> SOL lag1 (p={g1s['pvalue']:.4f})")
    if g1x:
        findings.append(f"Granger XRP lag1: beta={g1x['beta']:.4f}, R2={g1x['r2']:.4f}, p={g1x['pvalue']:.4f}")
        if g1x["pvalue"] < 0.05:
            findings.append(f"ESTADISTICAMENTE SIGNIFICATIVO: BTC -> XRP lag1 (p={g1x['pvalue']:.4f})")
        else:
            findings.append(f"No significativo: BTC -> XRP lag1 (p={g1x['pvalue']:.4f})")

    return findings


# ---------------------------------------------------------------------------
# PRINT SUMMARY
# ---------------------------------------------------------------------------

def print_summary(results: dict):
    sep = "=" * 70
    print(f"\n{sep}")
    print("  BTC -> SOL/XRP TEMPORAL CORRELATION RESEARCH RESULTS")
    print(sep)

    sc = results["sync_correlation"]
    lc = results["lag_correlation"]
    da = results["directional_agreement"]
    gs = results["granger_btc_sol"]
    gx = results["granger_btc_xrp"]

    print(f"\n--- CORRELACION DE RETORNOS (15m, {results['n_candles']} candles) ---")
    print(f"  Periodo: {results['period']}")
    print(f"  BTC-SOL  (sync): {sc['BTC_SOL']:+.4f}")
    print(f"  BTC-XRP  (sync): {sc['BTC_XRP']:+.4f}")
    print(f"  SOL-XRP  (sync): {sc['SOL_XRP']:+.4f}")
    print(f"\n  BTC lidera SOL lag1: {lc.get('BTC_leads_SOL_1',0):+.4f}  "
          f"lag2: {lc.get('BTC_leads_SOL_2',0):+.4f}  "
          f"lag3: {lc.get('BTC_leads_SOL_3',0):+.4f}")
    print(f"  BTC lidera XRP lag1: {lc.get('BTC_leads_XRP_1',0):+.4f}  "
          f"lag2: {lc.get('BTC_leads_XRP_2',0):+.4f}  "
          f"lag3: {lc.get('BTC_leads_XRP_3',0):+.4f}")

    print(f"\n--- ACUERDO DIRECCIONAL (n={da['n']} candles) ---")
    print(f"  P(SOL sube | mismo candle que BTC): {da['SOL_same_candle']:.1%}  "
          f"CI95=[{da['CI_95_lower']['SOL_same_candle']:.1%}, {da['CI_95_upper']['SOL_same_candle']:.1%}]")
    print(f"  P(SOL sube | BTC sube t-1):         {da['SOL_btc_lag1']:.1%}  "
          f"CI95=[{da['CI_95_lower']['SOL_btc_lag1']:.1%}, {da['CI_95_upper']['SOL_btc_lag1']:.1%}]")
    print(f"  P(XRP sube | mismo candle que BTC): {da['XRP_same_candle']:.1%}  "
          f"CI95=[{da['CI_95_lower']['XRP_same_candle']:.1%}, {da['CI_95_upper']['XRP_same_candle']:.1%}]")
    print(f"  P(XRP sube | BTC sube t-1):         {da['XRP_btc_lag1']:.1%}  "
          f"CI95=[{da['CI_95_lower']['XRP_btc_lag1']:.1%}, {da['CI_95_upper']['XRP_btc_lag1']:.1%}]")

    print(f"\n--- WR CONDICIONAL: SENALES SOL (BB+StochRSI UP, OS<{SOL_OS_THRESH}) ---")
    cws = results["conditional_wr_sol"]
    def show_cwr(d, label):
        wr_str = f"{d['wr']:.1%}" if d['n'] > 0 else "N/A"
        print(f"  {label:35s}: WR={wr_str}  (n={d['n']})")
    show_cwr(cws["btc_up_concurrent"],   "BTC UP (mismo candle)")
    show_cwr(cws["btc_down_concurrent"], "BTC DOWN (mismo candle)")
    show_cwr(cws["btc_up_lag1"],         "BTC UP (candle anterior)")
    show_cwr(cws["btc_down_lag1"],       "BTC DOWN (candle anterior)")

    print(f"\n--- WR CONDICIONAL: SENALES XRP (BB+StochRSI UP, OS<{XRP_OS_THRESH}) ---")
    cwx = results["conditional_wr_xrp"]
    show_cwr(cwx["btc_up_concurrent"],   "BTC UP (mismo candle)")
    show_cwr(cwx["btc_down_concurrent"], "BTC DOWN (mismo candle)")
    show_cwr(cwx["btc_up_lag1"],         "BTC UP (candle anterior)")
    show_cwr(cwx["btc_down_lag1"],       "BTC DOWN (candle anterior)")

    print(f"\n--- GRANGER CAUSALITY: BTC -> SOL ---")
    print(f"  {'Lag':>4} {'Beta':>10} {'R2':>8} {'p-value':>10} {'Sig?':>6}")
    for g in gs:
        sig = "YES" if g["pvalue"] < 0.05 else "no"
        print(f"  {g['lag']:>4} {g['beta']:>10.5f} {g['r2']:>8.5f} {g['pvalue']:>10.4f} {sig:>6}")

    print(f"\n--- GRANGER CAUSALITY: BTC -> XRP ---")
    print(f"  {'Lag':>4} {'Beta':>10} {'R2':>8} {'p-value':>10} {'Sig?':>6}")
    for g in gx:
        sig = "YES" if g["pvalue"] < 0.05 else "no"
        print(f"  {g['lag']:>4} {g['beta']:>10.5f} {g['r2']:>8.5f} {g['pvalue']:>10.4f} {sig:>6}")

    print(f"\n--- CORRELACION POR PERIODO UTC ---")
    hc = results["hourly_correlation"]
    print(f"  {'Periodo':>8} {'BTC-SOL':>10} {'BTC-XRP':>10} {'n':>6}")
    for period_key in ["00-08", "08-13", "13-16", "16-24"]:
        h = hc.get(period_key, {})
        print(f"  {period_key:>8} {h.get('BTC_SOL', float('nan')):>10.4f} {h.get('BTC_XRP', float('nan')):>10.4f} {h.get('n',0):>6}")

    print(f"\n--- HALLAZGOS CLAVE ---")
    for i, f in enumerate(results.get("key_findings", []), 1):
        print(f"  {i:2d}. {f}")

    print(f"\n--- RECOMENDACIONES PARA auto_sol.py / auto_xrp.py ---")
    cws_up  = cws["btc_up_concurrent"]
    cws_dn  = cws["btc_down_concurrent"]
    cwx_up  = cwx["btc_up_concurrent"]
    cwx_dn  = cwx["btc_down_concurrent"]

    if cws_up.get("n", 0) > 3 and cws_dn.get("n", 0) > 3:
        diff = cws_up["wr"] - cws_dn["wr"]
        if diff > 0.08:
            print(f"  SOL: Agregar filtro BTC_direction=='UP' antes de entrada -> +{diff:.1%} WR esperado")
            print(f"       Implementar: verificar si BTC_candle['close'] > BTC_candle['open'] en mismo candle")
        elif diff < -0.08:
            print(f"  SOL: BTC DOWN mejora WR de SOL (mean reversion!) -> considerar filtro invertido ({diff:.1%})")
        else:
            print(f"  SOL: Diferencia BTC up/down < 8% ({diff:.1%}) -> filtro BTC no agrega edge significativo")
    else:
        print(f"  SOL: Pocas senales para analisis WR condicional (n_up={cws_up.get('n',0)}, n_dn={cws_dn.get('n',0)})")

    if cwx_up.get("n", 0) > 3 and cwx_dn.get("n", 0) > 3:
        diff = cwx_up["wr"] - cwx_dn["wr"]
        if diff > 0.08:
            print(f"  XRP: Agregar filtro BTC_direction=='UP' -> +{diff:.1%} WR esperado")
        elif diff < -0.08:
            print(f"  XRP: BTC DOWN mejora WR ({diff:.1%}) -> filtro invertido")
        else:
            print(f"  XRP: Diferencia BTC up/down < 8% ({diff:.1%}) -> filtro BTC no agrega edge significativo")
    else:
        print(f"  XRP: Pocas senales para analisis (n_up={cwx_up.get('n',0)}, n_dn={cwx_dn.get('n',0)})")

    # General lead-lag recommendation
    l1s_val = lc.get("BTC_leads_SOL_1", 0)
    l1x_val = lc.get("BTC_leads_XRP_1", 0)
    g1s_p = next((g["pvalue"] for g in gs if g["lag"] == 1), 1.0)
    g1x_p = next((g["pvalue"] for g in gx if g["lag"] == 1), 1.0)

    print(f"\n  LIDERAZGO BTC->SOL: r_lag1={l1s_val:.4f}, Granger_p={g1s_p:.4f}")
    if g1s_p < 0.05 and abs(l1s_val) > 0.05:
        print(f"  -> BTC LIDERA SOL estadisticamente (p<0.05). Usar BTC como confirmacion.")
    else:
        print(f"  -> BTC NO lidera SOL significativamente. Correlacion principalmente sincronica.")

    print(f"\n  LIDERAZGO BTC->XRP: r_lag1={l1x_val:.4f}, Granger_p={g1x_p:.4f}")
    if g1x_p < 0.05 and abs(l1x_val) > 0.05:
        print(f"  -> BTC LIDERA XRP estadisticamente (p<0.05). Usar BTC como confirmacion.")
    else:
        print(f"  -> BTC NO lidera XRP significativamente. Correlacion principalmente sincronica.")

    print(f"\n{sep}\n")


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print("BTC-SOL-XRP Temporal Correlation Research")
    print("Binance 15m klines, 1000 candles (~10 dias)")
    print()

    print("[1/6] Descargando klines 15m...")
    data_15m = fetch_all_symbols(INTERVAL_15M, LIMIT)
    btc15 = data_15m.get("BTCUSDT", [])
    sol15 = data_15m.get("SOLUSDT", [])
    xrp15 = data_15m.get("XRPUSDT", [])

    print(f"  Candles descargados: BTC={len(btc15)}, SOL={len(sol15)}, XRP={len(xrp15)}")

    # Alinear por open_time
    btc15, sol15, xrp15 = align_three(btc15, sol15, xrp15)
    n_candles = len(btc15)
    print(f"  Candles alineados: {n_candles}")

    if n_candles < 100:
        print("ERROR: Datos insuficientes. Verifica conexion a internet.")
        return

    # Period string
    t_start = datetime.fromtimestamp(btc15[0]["open_time"] / 1000, tz=timezone.utc)
    t_end   = datetime.fromtimestamp(btc15[-1]["open_time"] / 1000, tz=timezone.utc)
    period_str = f"{t_start.strftime('%Y-%m-%d')} to {t_end.strftime('%Y-%m-%d')}"

    print(f"  Periodo: {period_str}")

    print("\n[2/6] Calculando correlacion de retornos...")
    corr_result = correlation_analysis(btc15, sol15, xrp15)
    print(f"  BTC-SOL sync: {corr_result['sync_correlation']['BTC_SOL']:.4f}")
    print(f"  BTC-XRP sync: {corr_result['sync_correlation']['BTC_XRP']:.4f}")
    print(f"  BTC->SOL lag1: {corr_result['lag_correlation'].get('BTC_leads_SOL_1', 0):.4f}")

    print("\n[3/6] Calculando acuerdo direccional + bootstrap CI...")
    dir_result = directional_agreement(btc15, sol15, xrp15)
    print(f"  SOL same-candle agreement: {dir_result['SOL_same_candle']:.1%}")
    print(f"  XRP same-candle agreement: {dir_result['XRP_same_candle']:.1%}")

    print("\n[4/6] Calculando WR condicional con senales BB+StochRSI...")
    cwr_sol = compute_signals_and_wr(btc15, sol15, SOL_OS_THRESH, BB_STD_SOL, "SOL")
    cwr_xrp = compute_signals_and_wr(btc15, xrp15, XRP_OS_THRESH, BB_STD_XRP, "XRP")
    n_sol_signals = sum(v["n"] for v in cwr_sol.values()) // 2  # approximate
    n_xrp_signals = sum(v["n"] for v in cwr_xrp.values()) // 2
    print(f"  Senales SOL detectadas: ~{n_sol_signals}")
    print(f"  Senales XRP detectadas: ~{n_xrp_signals}")

    print("\n[5/6] Correlacion por hora UTC...")
    hourly = hourly_correlation(btc15, sol15, xrp15)
    for band, h in hourly.items():
        print(f"  {band}: BTC-SOL={h.get('BTC_SOL',float('nan')):.4f}, BTC-XRP={h.get('BTC_XRP',float('nan')):.4f}  (n={h.get('n',0)})")

    print("\n[6/6] Test de causalidad de Granger...")
    granger_sol = granger_analysis(btc15, sol15)
    granger_xrp = granger_analysis(btc15, xrp15)
    for g in granger_sol:
        sig = "p<0.05 *" if g["pvalue"] < 0.05 else ""
        print(f"  SOL lag{g['lag']}: R2={g['r2']:.5f}, beta={g['beta']:.5f}, p={g['pvalue']:.4f} {sig}")

    # Compute rolling correlations (for stats only, not saved fully)
    roll_sol = rolling_correlation(btc15, sol15)
    roll_xrp = rolling_correlation(btc15, xrp15)
    roll_sol_valid = [x for x in roll_sol if not math.isnan(x)]
    roll_xrp_valid = [x for x in roll_xrp if not math.isnan(x)]

    # Build final results
    key_findings = generate_findings(
        corr_result, dir_result, cwr_sol, cwr_xrp, granger_sol, granger_xrp
    )

    results = {
        **corr_result,
        "directional_agreement": dir_result,
        "conditional_wr_sol":    cwr_sol,
        "conditional_wr_xrp":    cwr_xrp,
        "granger_btc_sol":       granger_sol,
        "granger_btc_xrp":       granger_xrp,
        "hourly_correlation":    hourly,
        "rolling_corr_sol_mean": round(mean(roll_sol_valid), 4) if roll_sol_valid else float("nan"),
        "rolling_corr_xrp_mean": round(mean(roll_xrp_valid), 4) if roll_xrp_valid else float("nan"),
        "rolling_corr_sol_std":  round(stdev(roll_sol_valid), 4) if len(roll_sol_valid) > 1 else float("nan"),
        "rolling_corr_xrp_std":  round(stdev(roll_xrp_valid), 4) if len(roll_xrp_valid) > 1 else float("nan"),
        "n_candles":    n_candles,
        "period":       period_str,
        "interval":     INTERVAL_15M,
        "key_findings": key_findings,
    }

    # Save JSON
    import os
    os.makedirs("research", exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\nResultados guardados en: {OUTPUT_FILE}")

    # Print full summary
    print_summary(results)


if __name__ == "__main__":
    main()
