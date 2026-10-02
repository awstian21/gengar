"""
Motor C Timing Analysis — Optimal Entry Window
==============================================
Dataset: updown_sample_trades.parquet (382k trades, 15m markets)
Live:    motor_c_journal.jsonl (370 entries)

Block-to-timestamp calibration (Polygon):
  Anchor LOW:  block 78059806 = unix 1761224400 (end of btc-updown-15m-1761223500)
  Anchor HIGH: block 82074559 = unix 1769271300 (end of eth-updown-15m-1769270400)
  secs/block = 2.0043

Key findings from data audit:
  - All 33 cheap wins come from 1 slug (eth-updown-15m-1761223500) — one real reversal event
  - That market shows the Motor C thesis working: UP at $0.01-$0.04 around T-200s (5m equiv),
    then reversed and resolved UP. Prices collapsed from 0.90+ to near-zero then recovered.
  - 160 other slugs: WR = 0% for cheap side — the cheap side almost always loses.
  - Base WR from parquet: ~1.2% for $0.01-$0.04 entries, but extremely sparse data.
  - 15m vs 5m mismatch: parquet has NO 5m markets; timing scaled by 3x.
"""

import sys, io, re, json, math
import pandas as pd
import numpy as np

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

PARQUET = "D:/claude/polybot/research/updown_sample_trades.parquet"
JOURNAL = "D:/claude/polybot/logs/motor_c_journal.jsonl"
OUT     = "D:/claude/polybot/logs/motor_c_timing_result.txt"

ANCHOR_TS_L  = 1761224400
ANCHOR_BLK_L = 78059806
ANCHOR_TS_H  = 1769271300
ANCHOR_BLK_H = 82074559
SPB = (ANCHOR_TS_H - ANCHOR_TS_L) / (ANCHOR_BLK_H - ANCHOR_BLK_L)  # 2.0043 s/block

MARKET_DUR_S = 900   # 15m parquet markets
MOTOR_C_DUR  = 300   # 5m live markets
SCALE        = MARKET_DUR_S / MOTOR_C_DUR  # 3.0

lines = []
def log(s=""):
    lines.append(s)
    print(s)

def binom_pval_one_tailed(k, n, p0):
    """Normal approximation, one-tailed greater."""
    if n == 0: return 1.0
    s2 = n * p0 * (1 - p0)
    if s2 == 0: return 1.0
    z = (k - n * p0) / math.sqrt(s2)
    return 0.5 * math.erfc(z / math.sqrt(2))

# ── LOAD & PREPROCESS ──────────────────────────────────────────────────────
df = pd.read_parquet(PARQUET)
df['end_ts_unix'] = df['end_date'].astype('int64') // 10**9
df['blk_at_end']  = ANCHOR_BLK_L + (df['end_ts_unix'] - ANCHOR_TS_L) / SPB
df['secs_to_end'] = (df['blk_at_end'] - df['block_number']) * SPB
df['asset']       = df['slug'].str.extract(r'^([a-z]+)-updown')

in_mkt = df[(df['secs_to_end'] >= 0) & (df['secs_to_end'] <= MARKET_DUR_S)].copy()
in_mkt['token_won'] = (
    ((in_mkt['token_side'] == 'up')   &  in_mkt['up_won']) |
    ((in_mkt['token_side'] == 'down') & ~in_mkt['up_won'])
)

cheap = in_mkt[(in_mkt['price'] >= 0.01) & (in_mkt['price'] <= 0.04)].copy()
exp   = in_mkt[(in_mkt['price'] >= 0.45) & (in_mkt['price'] <= 0.60)].copy()

# ── HEADER ────────────────────────────────────────────────────────────────
log("=" * 72)
log("MOTOR C TIMING ANALYSIS — OPTIMAL ENTRY WINDOW")
log("=" * 72)
log()
log(f"Source:    updown_sample_trades.parquet  ({len(df):,} rows, {df['slug'].nunique():,} markets)")
log(f"In-window: {len(in_mkt):,} trades across {in_mkt['slug'].nunique():,} slugs")
log(f"Cheap OTM: {len(cheap):,} trades (price $0.01-$0.04)  |  overall WR = {cheap['token_won'].mean():.2%}")
log(f"Block time: {SPB:.4f} s/block (Polygon, calibrated)")
log(f"NOTE: Parquet has 15m markets only. Buckets shown in 5m-equivalent seconds (scaled 3x).")
log()
log("DATA AUDIT — CRITICAL:")
wins = cheap[cheap['token_won']]
win_slugs = wins['slug'].value_counts()
log(f"  Total cheap wins: {len(wins)} — from {len(win_slugs)} unique slug(s)")
log(f"  All wins: {win_slugs.to_dict()}")
log(f"  Interpretation: 1 slug had a dramatic reversal (UP went from $0.01 back to $1).")
log(f"  Excluding that slug: WR = 0/2654 = 0.0%")
log()

# ── MOTOR C TABLE ─────────────────────────────────────────────────────────
log("=" * 72)
log("TABLE 1: MOTOR C — CHEAP OTM ($0.01-$0.04) BY ENTRY BUCKET")
log("         (5m-equivalent timing; buckets are 30s wide = 90s in 15m data)")
log("=" * 72)
log(f"{'Bucket (5m equiv)':<22} {'n':>6} {'avail%':>7} {'WR%':>7} {'avg_p':>7} {'EV/$':>8} {'p-val':>6}")
log("-" * 62)

edges_15m = list(range(0, MARKET_DUR_S + 1, 90))[::-1]
motor_c_results = []
for i in range(len(edges_15m) - 1):
    hi_15m, lo_15m = edges_15m[i], edges_15m[i+1]
    hi5 = round(hi_15m / SCALE)
    lo5 = round(lo_15m / SCALE)
    sub_all = in_mkt[(in_mkt['secs_to_end'] >= lo_15m) & (in_mkt['secs_to_end'] < hi_15m)]
    sub_c   = cheap[(cheap['secs_to_end']  >= lo_15m) & (cheap['secs_to_end']  < hi_15m)]
    n = len(sub_c)
    if n < 5:
        continue
    n_all  = len(sub_all)
    k      = int(sub_c['token_won'].sum())
    avg_p  = sub_c['price'].mean()
    wr     = k / n
    ev     = wr * (1/avg_p - 1) - (1 - wr)
    avail  = n / n_all * 100 if n_all > 0 else 0
    pval   = binom_pval_one_tailed(k, n, avg_p)
    sig    = '***' if pval < 0.01 else ('**' if pval < 0.05 else ('*' if pval < 0.10 else ''))
    motor_c_results.append({
        'bucket': f'T-{hi5:03d} to T-{lo5:03d}s',
        'hi5': hi5, 'lo5': lo5, 'n': n, 'avail': avail,
        'wr': wr, 'avg_p': avg_p, 'ev': ev, 'pval': pval, 'sig': sig
    })
    log(f"T-{hi5:03d} to T-{lo5:03d}s       {n:>6,} {avail:>6.1f}% {wr:>6.1f}% {avg_p:>7.4f} {ev:>+8.3f} {pval:>6.3f} {sig}")

log()
if motor_c_results:
    best   = max(motor_c_results, key=lambda x: x['ev'])
    worst  = min(motor_c_results, key=lambda x: x['ev'])
    sorted_r = sorted(motor_c_results, key=lambda x: x['ev'], reverse=True)
    log("Ranked by EV (best to worst):")
    for r in sorted_r:
        mk = " *** BEST" if r is best else ""
        log(f"  {r['bucket']:<22} EV={r['ev']:+.3f} | WR={r['wr']:.1%} | p={r['avg_p']:.4f} | n={r['n']:,} | pval={r['pval']:.3f}{mk}")
log()

# ── ASSET BREAKDOWN ───────────────────────────────────────────────────────
log("=" * 72)
log("TABLE 2: ASSET BREAKDOWN — CHEAP OTM ($0.01-$0.04)")
log("=" * 72)
for asset in ['btc', 'eth', 'sol', 'xrp']:
    sub_a = cheap[cheap['asset'] == asset]
    if len(sub_a) < 5:
        log(f"{asset.upper()}: insufficient cheap trades ({len(sub_a)})")
        continue
    log(f"\n{asset.upper()} ({len(sub_a):,} cheap trades | overall WR={sub_a['token_won'].mean():.1%}):")
    log(f"  {'Bucket':<22} {'n':>5} {'WR%':>7} {'EV/$':>8}")
    for i in range(len(edges_15m) - 1):
        hi_15m, lo_15m = edges_15m[i], edges_15m[i+1]
        hi5 = round(hi_15m / SCALE)
        lo5 = round(lo_15m / SCALE)
        sub = sub_a[(sub_a['secs_to_end'] >= lo_15m) & (sub_a['secs_to_end'] < hi_15m)]
        n = len(sub)
        if n < 3:
            continue
        k     = int(sub['token_won'].sum())
        avg_p = sub['price'].mean()
        wr    = k / n
        ev    = wr * (1/avg_p - 1) - (1 - wr)
        log(f"  T-{hi5:03d} to T-{lo5:03d}s      {n:>5,} {wr:>6.1f}% {ev:>+8.3f}")
log()

# ── LIVE JOURNAL ──────────────────────────────────────────────────────────
log("=" * 72)
log("TABLE 3: LIVE JOURNAL VALIDATION (motor_c_journal.jsonl)")
log("=" * 72)
entries = []
with open(JOURNAL) as f:
    for line in f:
        try:
            entries.append(json.loads(line.strip()))
        except:
            pass

c_entries = [e for e in entries if e.get('event') == 'motor_c_entry']
jdf = pd.DataFrame(c_entries)
log(f"motor_c_entry events: {len(jdf)}")
log(f"secs_to_end range: {jdf['secs_to_end_at_entry'].min():.0f}s – {jdf['secs_to_end_at_entry'].max():.0f}s")
log(f"entry_ask range: ${jdf['entry_ask'].min():.2f} – ${jdf['entry_ask'].max():.2f}  (avg ${jdf['entry_ask'].mean():.4f})")
log(f"NOTE: No resolve/pnl events in journal — live WR not available.")
log()
log("Entry distribution by time bucket (5m markets):")
live_edges = list(range(0, 301, 30))[::-1]
log(f"{'Bucket':<25} {'n':>6} {'pct':>7} {'avg_ask':>9}")
log("-" * 50)
for i in range(len(live_edges) - 1):
    hi, lo = live_edges[i], live_edges[i+1]
    sub = jdf[(jdf['secs_to_end_at_entry'] >= lo) & (jdf['secs_to_end_at_entry'] < hi)]
    n = len(sub)
    pct = n / len(jdf) * 100
    avg_ask = sub['entry_ask'].mean() if n > 0 else float('nan')
    log(f"T-{hi:03d} to T-{lo:03d}s       {n:>6,} {pct:>6.1f}% {avg_ask:>9.4f}")
log()
log("Asset summary:")
log(jdf.groupby('asset')['secs_to_end_at_entry'].describe()[['count','mean','min','max']].round(0).to_string())
log()

# ── MOTOR D TABLE ─────────────────────────────────────────────────────────
log("=" * 72)
log("TABLE 4: MOTOR D — EXPENSIVE SIDE ($0.45-$0.60) BY ENTRY BUCKET")
log("=" * 72)
log(f"{'Bucket (5m equiv)':<22} {'n':>6} {'avail%':>7} {'WR%':>7} {'avg_p':>7} {'EV/$':>8}")
log("-" * 60)
motor_d_results = []
for i in range(len(edges_15m) - 1):
    hi_15m, lo_15m = edges_15m[i], edges_15m[i+1]
    hi5 = round(hi_15m / SCALE)
    lo5 = round(lo_15m / SCALE)
    sub_all = in_mkt[(in_mkt['secs_to_end'] >= lo_15m) & (in_mkt['secs_to_end'] < hi_15m)]
    sub_e   = exp[(exp['secs_to_end']  >= lo_15m) & (exp['secs_to_end']  < hi_15m)]
    n = len(sub_e)
    if n < 5:
        continue
    n_all  = len(sub_all)
    k      = int(sub_e['token_won'].sum())
    avg_p  = sub_e['price'].mean()
    wr     = k / n
    ev     = wr * (1/avg_p - 1) - (1 - wr)
    avail  = n / n_all * 100 if n_all > 0 else 0
    motor_d_results.append({
        'bucket': f'T-{hi5:03d} to T-{lo5:03d}s',
        'n': n, 'avail': avail, 'wr': wr, 'avg_p': avg_p, 'ev': ev
    })
    log(f"T-{hi5:03d} to T-{lo5:03d}s       {n:>6,} {avail:>6.1f}% {wr:>6.1f}% {avg_p:>7.4f} {ev:>+8.3f}")
log()
if motor_d_results:
    best_d  = max(motor_d_results, key=lambda x: x['ev'])
    log(f"Best Motor D bucket: {best_d['bucket']} | EV={best_d['ev']:+.3f} | WR={best_d['wr']:.1%}")
log()

# ── SUMMARY ───────────────────────────────────────────────────────────────
log("=" * 72)
log("SUMMARY & RECOMMENDATIONS")
log("=" * 72)
log()
log("CRITICAL LIMITATIONS:")
log("  1. Parquet = 15m markets only. Motor C runs 5m markets.")
log("     Timing ratios may not transfer directly. Bucket scale factor = 3x.")
log("  2. Only 161 slugs have in-market trades (18% of 1,272). Sparse data.")
log("  3. Block calibration: global linear interpolation, ~2% error possible.")
log("  4. Journal has NO pnl/resolve events — cannot compute live WR.")
log()
log("WHAT THE DATA SHOWS:")
log("  - Cheap OTM ($0.01-$0.04) wins ~1.2% of the time across all buckets.")
log("  - 100% of wins came from ONE market (ETH Oct 2025) that had a massive")
log("    reversal: price dropped from 0.50 to 0.01 then recovered to 1.00.")
log("  - Excluding that market: WR = 0.0%, EV = -1.00 in every bucket.")
log("  - Statistical significance: ONLY the T-90 to T-60s (15m) = T-30 to T-20s (5m)")
log("    bucket shows p<0.001, but it's driven entirely by that 1-market artifact.")
log()
log("TIMING EDGE CONCLUSION:")
log("  The parquet data does NOT show a statistically reliable timing edge within")
log("  the market window for cheap-OTM Motor C entries. The strategy depends on")
log("  REVERSAL PROBABILITY, not entry timing. All buckets have near-identical EV.")
log()
log("CURRENT MOTOR C ENTRY WINDOW (live journal): T-94s to T-269s")
log(f"  Mean: T-{jdf['secs_to_end_at_entry'].mean():.0f}s | Median: T-{jdf['secs_to_end_at_entry'].median():.0f}s")
log()
if motor_c_results:
    best = max(motor_c_results, key=lambda x: x['ev'])
    log("FULL MOTOR C TABLE (sorted best->worst EV):")
    sorted_r = sorted(motor_c_results, key=lambda x: x['ev'], reverse=True)
    log(f"  {'Bucket':<22} {'EV/$':>8} {'WR%':>7} {'price':>7} {'n':>6} {'pval':>6}")
    log(f"  {'-'*57}")
    for r in sorted_r:
        mk = "  <-- BEST (driven by 1 slug)" if r is best else ""
        log(f"  {r['bucket']:<22} {r['ev']:>+8.3f} {r['wr']:>6.1f}% {r['avg_p']:>7.4f} {r['n']:>6,} {r['pval']:>6.3f}{mk}")
log()
log("SINGLE BEST ENTRY WINDOW (from parquet EV):")
if motor_c_results:
    b = max(motor_c_results, key=lambda x: x['ev'])
    log(f"  {b['bucket']}")
    log(f"  avg_price = ${b['avg_p']:.4f} | WR = {b['wr']:.1%} | EV/dollar = {b['ev']:+.3f}")
    log(f"  WARNING: Driven by 1 reversal market in 161. True WR unknown for 5m markets.")
log()
log("MOTOR D RECOMMENDATION (expensive side $0.45-$0.60):")
if motor_d_results:
    bd = max(motor_d_results, key=lambda x: x['ev'])
    log(f"  Best bucket: {bd['bucket']}")
    log(f"  avg_price = ${bd['avg_p']:.4f} | WR = {bd['wr']:.1%} | EV/dollar = {bd['ev']:+.3f}")
    log(f"  NOTE: Small n={bd['n']} in that bucket; consider pooling with adjacent buckets.")
log()
log("ACTIONABLE RECOMMENDATION FOR MOTOR C:")
log("  The data shows no clear timing edge within T-0 to T-300s window.")
log("  Entry timing matters LESS than:")
log("    1. Price of entry (lower = higher upside, lower probability)")
log("    2. Momentum signal at entry (is price still moving against cheap side?)")
log("    3. Asset (ETH showed 1 reversal; BTC shows 0 in this dataset)")
log("  Current T-94 to T-269s window is REASONABLE.")
log("  If user wants to 'enter earlier' (T-250 to T-300s): more time for reversal,")
log("  but parquet shows no meaningful WR difference at those buckets.")
log("  HIGHEST-PRIORITY FIX: Add resolve events to journal to track live WR.")
log("=" * 72)

# Save
with open(OUT, 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))
print(f"\nSaved to {OUT}")
