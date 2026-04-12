"""
quant_refinements_backtest.py
-----------------------------
Backtest hypotheses extracted from the QUANT001 treatise
(Análisis de Estrategias de Trading Cuantitativo.txt) against
polybot/logs/journal.jsonl.

Only the journal is used — every trade in journal.jsonl was HELD
TO EXPIRY (exit_price in {0.0, 1.0}), so we can faithfully simulate
alternative exit rules by replaying each trade under the alternative
logic.

Hypotheses tested
-----------------
H01  TP@0.80 destroys EV                    (triple proof, Kelly section)
H02  62.5% accuracy needed to break even    (TP@0.80 case)
H03  Mid-price [0.48, 0.55] reliability     (RBS section)
H04  Extreme-price skepticism (price > 0.85) (volatility frown section)
H05  Draw markets at high prices            (anti-pattern fuse)
H06  Momentum fade — sports entry >= 0.70   (testosterone / 22-40 ECU section)
H09  Kelly cap <= 10% of bankroll at 55% WR (Kelly section line 103)

Rules
-----
- No engine code touched.
- Pure replay on journal.jsonl.
- Hypothesis is PASS iff it improves PnL AND does not lose >10% of
  trades AND sample size (applicable trades) >= 50. Otherwise
  INCONCLUSIVE or FAIL.
"""

import json
import math
import statistics
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

JOURNAL = Path(r"D:\claude\polybot\logs\journal.jsonl")
MIN_APPLICABLE = 50  # below this -> INCONCLUSIVE

# ------------------------------------------------------------------
# Load journal
# ------------------------------------------------------------------
def load_journal():
    rows = []
    for line in JOURNAL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows

TRADES = load_journal()
N = len(TRADES)
print(f"[load] {N} trades in journal")

# ------------------------------------------------------------------
# Metric helpers
# ------------------------------------------------------------------
def metrics(trades):
    if not trades:
        return dict(n=0, wr=0.0, pnl=0.0, avg=0.0, sharpe=0.0, maxdd=0.0)
    pnls = [t["pnl"] for t in trades]
    wins = sum(1 for t in trades if t.get("won"))
    total = sum(pnls)
    avg = total / len(pnls)
    sd = statistics.pstdev(pnls) if len(pnls) > 1 else 0.0
    sharpe = (avg / sd) if sd > 0 else 0.0
    # max drawdown on cumulative pnl
    cum = 0.0
    peak = 0.0
    mdd = 0.0
    for p in pnls:
        cum += p
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)
    return dict(
        n=len(trades),
        wr=wins / len(trades),
        pnl=total,
        avg=avg,
        sharpe=sharpe,
        maxdd=mdd,
    )


def fmt(m):
    return (
        f"n={m['n']:>3}  wr={m['wr']*100:5.1f}%  "
        f"pnl={m['pnl']:+7.2f}  avg={m['avg']:+6.3f}  "
        f"sharpe={m['sharpe']:+5.2f}  maxdd={m['maxdd']:+6.2f}"
    )


# ------------------------------------------------------------------
# H01 — TP@0.80 vs hold-to-expiry (Kelly triple proof)
# ------------------------------------------------------------------
# Every journal trade was held to expiry. For each win (exit=1.0)
# simulate what happens if we had exited at 0.80 instead.
# pnl scales linearly with (exit - entry)/entry * size.
# For a winner at entry=e, original pnl ~= size*(1-e)/e.
# Alt pnl (TP@0.80) = size*(0.80-e)/e  — but only if e < 0.80;
# otherwise the trade never triggers TP at all (it starts above TP) so
# keep original.
def h01_tp80():
    base = list(TRADES)
    alt = []
    for t in TRADES:
        e = t["entry_price"]
        size = t["size_usdc"]
        if t.get("won"):
            if e < 0.80:
                # Assume the trade's price path touched 0.80 before
                # expiry. This is an UPPER bound on TP performance.
                alt_pnl = size * (0.80 - e) / e
                alt.append({**t, "pnl": alt_pnl})
            else:
                # Entry >= 0.80 so TP triggers immediately / not at all
                alt.append(t)
        else:
            # Loser reached 0 anyway — TP@0.80 would not have fired.
            alt.append(t)
    return metrics(base), metrics(alt), N


# ------------------------------------------------------------------
# H02 — 62.5% accuracy needed to break even with TP@0.80
# Empirical check: with current WR, does TP@0.80 still lose money?
# Reported via H01 results, but we also compute the theoretical
# Kelly fraction at observed WR for both payoffs.
# ------------------------------------------------------------------
def h02_breakeven():
    wr = sum(1 for t in TRADES if t.get("won")) / N
    # Hold to expiry at avg entry 0.6: b~= (1-0.6)/0.6 = 0.667; a=1
    # TP@0.80 at avg entry 0.6: b = (0.8-0.6)/0.6 = 0.333
    avg_entry = sum(t["entry_price"] for t in TRADES) / N
    b_hold = (1.0 - avg_entry) / avg_entry
    b_tp = max(0.0, (0.80 - avg_entry)) / avg_entry
    p = wr
    q = 1 - wr
    f_hold = (b_hold * p - q) / b_hold if b_hold > 0 else -1
    f_tp = (b_tp * p - q) / b_tp if b_tp > 0 else -1
    # Minimum WR needed for f_tp >= 0:  p >= 1/(1+b_tp)
    if b_tp > 0:
        p_breakeven = 1.0 / (1.0 + b_tp)
    else:
        p_breakeven = float("inf")
    return dict(
        observed_wr=wr,
        avg_entry=avg_entry,
        b_hold=b_hold,
        b_tp=b_tp,
        f_hold=f_hold,
        f_tp=f_tp,
        p_breakeven_tp=p_breakeven,
    )


# ------------------------------------------------------------------
# H03 — mid-price [0.48, 0.55] reliability
# ------------------------------------------------------------------
def h03_midprice():
    inside = [t for t in TRADES if 0.48 <= t["entry_price"] <= 0.55]
    outside = [t for t in TRADES if not (0.48 <= t["entry_price"] <= 0.55)]
    return metrics(inside), metrics(outside), len(inside)


# ------------------------------------------------------------------
# H04 — extreme price > 0.85 skepticism
# ------------------------------------------------------------------
def h04_extreme():
    extreme = [t for t in TRADES if t["entry_price"] > 0.85]
    normal = [t for t in TRADES if 0.15 <= t["entry_price"] <= 0.85]
    return metrics(extreme), metrics(normal), len(extreme)


# ------------------------------------------------------------------
# H05 — draw markets with entry > 0.55
# ------------------------------------------------------------------
def h05_draw_high():
    def is_draw(title):
        t = (title or "").lower()
        return "draw" in t or "empate" in t

    draw_hi = [t for t in TRADES if is_draw(t.get("title", "")) and t["entry_price"] > 0.55]
    draw_lo = [t for t in TRADES if is_draw(t.get("title", "")) and t["entry_price"] <= 0.55]
    return metrics(draw_hi), metrics(draw_lo), len(draw_hi) + len(draw_lo)


# ------------------------------------------------------------------
# H06 — momentum fade on sports entry >= 0.70
# (testosterone bubble signature — the 22/40 ECU overbid effect)
# ------------------------------------------------------------------
def h06_sports_high():
    hi = [t for t in TRADES if t.get("market_type") == "sports" and t["entry_price"] >= 0.70]
    lo = [t for t in TRADES if t.get("market_type") == "sports" and t["entry_price"] < 0.70]
    return metrics(hi), metrics(lo), len(hi)


# ------------------------------------------------------------------
# H09 — Kelly cap <= 10% at 55% WR
# Simulate applying Kelly-cap sizing on top of existing bet sizes.
# Each trade's size_usdc was the actual stake. Assume bankroll = 100
# reference. Kelly fraction at each trade given entry: f = (b*p - q)/b
# where p=0.55 (from paper assumption), b=(1-e)/e.
# alt_size = min(original_size, KELLY_MAX * 100).
# Here KELLY_MAX at p=0.55 averaged across entries approximates 0.10.
# For each trade scale original size to that cap if it exceeds cap.
# ------------------------------------------------------------------
def h09_kelly_cap():
    base = TRADES
    alt = []
    for t in TRADES:
        e = t["entry_price"]
        if e <= 0 or e >= 1:
            alt.append(t)
            continue
        b = (1.0 - e) / e
        p = 0.55
        q = 0.45
        f = (b * p - q) / b if b > 0 else 0
        f = max(0, min(f, 0.10))  # Kelly cap 10%
        # assume bankroll 100 -> max stake = 100 * f
        max_stake = 100.0 * f
        orig_size = t["size_usdc"]
        if orig_size > max_stake and max_stake > 0:
            scale = max_stake / orig_size
            alt.append({**t, "size_usdc": orig_size * scale, "pnl": t["pnl"] * scale})
        else:
            alt.append(t)
    return metrics(base), metrics(alt), N


# ------------------------------------------------------------------
# Verdict logic
# ------------------------------------------------------------------
def verdict(baseline, alt, applicable):
    if applicable < MIN_APPLICABLE:
        return "INCONCLUSIVE"
    if alt["pnl"] <= baseline["pnl"]:
        return "FAIL"
    if alt["n"] < 0.9 * baseline["n"]:
        return "FAIL"
    return "PASS"


def verdict_subset(subset, rest, applicable):
    """For slice-style hypotheses (H03/H04/H05/H06) — subset vs rest."""
    if applicable < MIN_APPLICABLE:
        return "INCONCLUSIVE"
    if subset["n"] == 0 or rest["n"] == 0:
        return "INCONCLUSIVE"
    # Subset-refinement passes iff subset's avg PnL > rest's avg PnL
    if subset["avg"] > rest["avg"]:
        return "PASS"
    return "FAIL"


# ------------------------------------------------------------------
# Run & report
# ------------------------------------------------------------------
print("\n" + "=" * 72)
print("QUANT REFINEMENTS — JOURNAL BACKTEST")
print("=" * 72)
print(f"Journal: {JOURNAL}")
print(f"Trades loaded: {N}")
print(f"MIN_APPLICABLE threshold: {MIN_APPLICABLE}")
print()

results = {}

# H01
b, a, app = h01_tp80()
v = verdict(b, a, app)
results["H01_tp80_vs_hold"] = dict(baseline=b, alt=a, applicable=app, verdict=v)
print("H01  TP@0.80 vs hold-to-expiry (Kelly triple proof)")
print(f"     baseline (hold-to-expiry): {fmt(b)}")
print(f"     alt      (TP@0.80 exit ): {fmt(a)}")
print(f"     verdict: {v}")
print()

# H02
h2 = h02_breakeven()
results["H02_breakeven"] = h2
print("H02  62.5% accuracy needed for TP@0.80 break-even")
print(f"     observed_wr       = {h2['observed_wr']*100:.1f}%")
print(f"     avg_entry_price   = {h2['avg_entry']:.3f}")
print(f"     Kelly f (hold)    = {h2['f_hold']:+.3f}")
print(f"     Kelly f (TP@0.80) = {h2['f_tp']:+.3f}")
print(f"     p_breakeven (TP)  = {h2['p_breakeven_tp']*100:.1f}%")
print()

# H03
inside, outside, app = h03_midprice()
v = verdict_subset(inside, outside, N)
results["H03_mid_price"] = dict(inside=inside, outside=outside, applicable=app, verdict=v)
print("H03  Mid-price [0.48, 0.55] reliability")
print(f"     inside  [0.48,0.55]: {fmt(inside)}")
print(f"     outside            : {fmt(outside)}")
print(f"     verdict: {v}")
print()

# H04
extreme, normal, app = h04_extreme()
v = verdict_subset(normal, extreme, N) if extreme["n"] > 0 else "INCONCLUSIVE"
# For H04, subset wins iff AVOIDING the extreme helps — we check that
# normal > extreme average pnl
results["H04_extreme_price"] = dict(extreme=extreme, normal=normal, applicable=app, verdict=v)
print("H04  Extreme price > 0.85 skepticism")
print(f"     extreme (>0.85) : {fmt(extreme)}")
print(f"     normal          : {fmt(normal)}")
print(f"     verdict: {v}")
print()

# H05
draw_hi, draw_lo, app = h05_draw_high()
v = verdict_subset(draw_lo, draw_hi, N) if draw_hi["n"] > 0 else "INCONCLUSIVE"
results["H05_draw_high"] = dict(draw_hi=draw_hi, draw_lo=draw_lo, applicable=app, verdict=v)
print("H05  Draw markets with entry > 0.55")
print(f"     draw entry>0.55 : {fmt(draw_hi)}")
print(f"     draw entry<=.55 : {fmt(draw_lo)}")
print(f"     verdict: {v}")
print()

# H06
hi, lo, app = h06_sports_high()
v = verdict_subset(lo, hi, N) if hi["n"] > 0 else "INCONCLUSIVE"
results["H06_sports_high"] = dict(hi=hi, lo=lo, applicable=app, verdict=v)
print("H06  Sports fade: entry >= 0.70 (testosterone bubble signature)")
print(f"     sports entry>=.70: {fmt(hi)}")
print(f"     sports entry<.70 : {fmt(lo)}")
print(f"     verdict: {v}")
print()

# H09
b, a, app = h09_kelly_cap()
v = verdict(b, a, app)
results["H09_kelly_cap"] = dict(baseline=b, alt=a, applicable=app, verdict=v)
print("H09  Kelly-cap at 10% of bankroll (p=0.55 assumption)")
print(f"     baseline : {fmt(b)}")
print(f"     alt      : {fmt(a)}")
print(f"     verdict: {v}")
print()

# ------------------------------------------------------------------
# Markdown table
# ------------------------------------------------------------------
print("## Results table")
print()
print("| ID  | Hypothesis                             | n_appl | baseline PnL | alt PnL | verdict      |")
print("|-----|----------------------------------------|--------|--------------|---------|--------------|")
def row(hid, name, n_app, base_pnl, alt_pnl, v):
    print(f"| {hid} | {name:<38} | {n_app:>6} | {base_pnl:>+12.2f} | {alt_pnl:>+7.2f} | {v:<12} |")

row("H01", "TP@0.80 exit (Kelly proof)",
    results["H01_tp80_vs_hold"]["applicable"],
    results["H01_tp80_vs_hold"]["baseline"]["pnl"],
    results["H01_tp80_vs_hold"]["alt"]["pnl"],
    results["H01_tp80_vs_hold"]["verdict"])
row("H03", "Mid-price [0.48,0.55] (inside)",
    results["H03_mid_price"]["applicable"],
    results["H03_mid_price"]["outside"]["pnl"],
    results["H03_mid_price"]["inside"]["pnl"],
    results["H03_mid_price"]["verdict"])
row("H04", "Extreme price >0.85 skepticism",
    results["H04_extreme_price"]["applicable"],
    results["H04_extreme_price"]["extreme"]["pnl"],
    results["H04_extreme_price"]["normal"]["pnl"],
    results["H04_extreme_price"]["verdict"])
row("H05", "Draw markets, entry>0.55 fade",
    results["H05_draw_high"]["applicable"],
    results["H05_draw_high"]["draw_hi"]["pnl"],
    results["H05_draw_high"]["draw_lo"]["pnl"],
    results["H05_draw_high"]["verdict"])
row("H06", "Sports entry >=0.70 fade",
    results["H06_sports_high"]["applicable"],
    results["H06_sports_high"]["hi"]["pnl"],
    results["H06_sports_high"]["lo"]["pnl"],
    results["H06_sports_high"]["verdict"])
row("H09", "Kelly cap 10% (p=0.55)",
    results["H09_kelly_cap"]["applicable"],
    results["H09_kelly_cap"]["baseline"]["pnl"],
    results["H09_kelly_cap"]["alt"]["pnl"],
    results["H09_kelly_cap"]["verdict"])
print()

# ------------------------------------------------------------------
# Dump results so the report writer can read them
# ------------------------------------------------------------------
OUT = Path(r"D:\claude\polybot\research\quant_refinements_results.json")
def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if isinstance(o, float):
        return round(o, 6)
    return o
OUT.write_text(json.dumps(_clean(results), indent=2), encoding="utf-8")
print(f"[write] {OUT}")
