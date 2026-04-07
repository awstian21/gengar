import csv, json, sys
from datetime import datetime
sys.stdout.reconfigure(encoding='utf-8')

# ── MA backtest results ──────────────────────────────────────────────────────
rows = list(csv.DictReader(open('research/ma_backtest_full.csv', encoding='utf-8')))
top = sorted([r for r in rows if float(r['n']) >= 15], key=lambda x: float(x['wr']), reverse=True)[:25]
print(f"=== MA BACKTEST RESULTS ===")
print(f"Total rows: {len(rows)} | N>=15: {len([r for r in rows if float(r['n'])>=15])}")
print()
print(f"{'Signal':<55} {'N':>5} {'WR%':>7} {'EV':>8} {'p_val':>8}")
for r in top:
    sig = '*' if float(r['p_val']) < 0.05 else ' '
    print(f"{r['signal_name'][:55]:<55} {float(r['n']):>5.0f} {float(r['wr'])*100:>6.1f}% {float(r['ev']):>+8.4f} {float(r['p_val']):>8.4f} {sig}")

# Also show best by signal type
print("\n=== TOP BY TYPE ===")
by_type = {}
for r in rows:
    if float(r['n']) < 10: continue
    t = r.get('type', 'unknown')
    if t not in by_type or float(r['wr']) > float(by_type[t]['wr']):
        by_type[t] = r
for t, r in sorted(by_type.items(), key=lambda x: float(x[1]['wr']), reverse=True):
    print(f"{t:<30} {r['signal_name'][:40]:<40} N={float(r['n']):.0f} WR={float(r['wr'])*100:.1f}% EV={float(r['ev']):+.4f}")

# ── Data coverage ────────────────────────────────────────────────────────────
print("\n=== DATA COVERAGE ===")
d15 = json.load(open('research/btc_ohlcv_15m_binance.json'))
print(f"15m Binance: {len(d15)} candles | {datetime.fromtimestamp(d15[0]['timestamp'])} → {datetime.fromtimestamp(d15[-1]['timestamp'])}")
d5 = json.load(open('research/btc_ohlcv_5m_binance.json'))
print(f"5m  Binance: {len(d5)} candles  | {datetime.fromtimestamp(d5[0]['timestamp'])} → {datetime.fromtimestamp(d5[-1]['timestamp'])}")
pm = json.load(open('research/polymarket_btc_markets.json'))
resolved = [m for m in pm if m.get('winner') in ('Up','Down')]
print(f"Polymarket BTC markets: {len(pm)} total | {len(resolved)} resolved")
if resolved:
    ts_list = [m['start_ts'] for m in resolved if 'start_ts' in m]
    if ts_list:
        print(f"  Range: {datetime.fromtimestamp(min(ts_list))} → {datetime.fromtimestamp(max(ts_list))}")
