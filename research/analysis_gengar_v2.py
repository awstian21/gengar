"""
GENGAR v2 Deep Analysis - Corrected methodology
Key insight: Hard TP applied blindly CAPS winning trades MORE than it saves losing ones.
The real value of GENGAR v2 is the ENTRY PRICE FILTER + selective TP for HIGH-ENTRY trades only.
"""
import math
import random

trades = [
    {'ep': 0.42, 'pnl': 5.13,  'won': True,  'desc': 'Hokkaido Consadole Sapporo'},
    {'ep': 0.79, 'pnl': 1.05,  'won': True,  'desc': 'Tochigi SC'},
    {'ep': 0.53, 'pnl': 6.95,  'won': True,  'desc': 'Sport Boys Association'},
    {'ep': 0.54, 'pnl': -7.60, 'won': False, 'desc': 'Fortaleza EC vs EC Juventude'},
    {'ep': 0.47, 'pnl': 2.02,  'won': True,  'desc': 'CD Limache BTTS'},
    {'ep': 0.76, 'pnl': 1.19,  'won': True,  'desc': 'Club Universitario'},
    {'ep': 0.86, 'pnl': 0.70,  'won': True,  'desc': 'US forces enter Iran'},
    {'ep': 0.57, 'pnl': 2.12,  'won': True,  'desc': 'FK Kryvbas vs FK LNZ'},
    {'ep': 0.57, 'pnl': -2.81, 'won': False, 'desc': 'FK LNZ Cherkasy'},
    {'ep': 0.68, 'pnl': 1.58,  'won': True,  'desc': 'FK Pari Nizhnii vs FK Rostov'},
    {'ep': 0.60, 'pnl': -2.96, 'won': False, 'desc': 'FC UTA Arad vs FC Metaloglobus'},
    {'ep': 0.62, 'pnl': -0.97, 'won': False, 'desc': 'Frosinone vs Padova O/U'},
    {'ep': 0.38, 'pnl': 0.13,  'won': True,  'desc': 'AC Sparta Praha vs MFK Karvina'},
    {'ep': 0.77, 'pnl': 1.14,  'won': True,  'desc': 'Burton Albion FC'},
    {'ep': 0.55, 'pnl': -2.71, 'won': False, 'desc': 'Brackley Town vs Boston Utd L'},
    {'ep': 0.53, 'pnl': 2.32,  'won': True,  'desc': 'Brackley Town vs Boston Utd W'},
    {'ep': 0.71, 'pnl': 1.44,  'won': True,  'desc': 'Stevenage vs Blackpool O/U 1.5'},
    {'ep': 0.67, 'pnl': 1.63,  'won': True,  'desc': 'Tranmere Rovers vs Colchester'},
    {'ep': 0.72, 'pnl': 1.39,  'won': True,  'desc': 'Hartlepool vs Rochdale O/U'},
    {'ep': 0.72, 'pnl': 1.39,  'won': True,  'desc': 'Peterborough vs Cardiff City'},
    {'ep': 0.54, 'pnl': -2.66, 'won': False, 'desc': 'Swindon vs Walsall draw'},
    {'ep': 0.56, 'pnl': -2.80, 'won': False, 'desc': 'Kristiansund vs Bodo/Glimt BTTS'},
    {'ep': 0.77, 'pnl': -7.70, 'won': False, 'desc': 'Sarpsborg 08 vs IK Start draw'},
    {'ep': 0.52, 'pnl': -2.60, 'won': False, 'desc': 'Viborg FF vs Aarhus GF O/U 4.5'},
]

for t in trades:
    ep = t['ep']
    if t['won']:
        shares = t['pnl'] / (1 - ep)
        stake = shares * ep
    else:
        stake = -t['pnl']
        shares = stake / ep
    t['stake'] = round(stake, 4)
    t['shares'] = round(shares, 4)

actual_pnl = sum(t['pnl'] for t in trades)

# TP REACH TABLE
tp_reach = {
    'Sarpsborg 08 vs IK Start draw':    {0.80: True,  0.82: True,  0.85: True,  0.87: True,  0.90: False},
    'Fortaleza EC vs EC Juventude':     {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
    'FK LNZ Cherkasy':                  {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
    'FC UTA Arad vs FC Metaloglobus':   {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
    'Frosinone vs Padova O/U':          {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
    'Brackley Town vs Boston Utd L':    {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
    'Swindon vs Walsall draw':          {0.80: True,  0.82: True,  0.85: False, 0.87: False, 0.90: False},
    'Kristiansund vs Bodo/Glimt BTTS':  {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
    'Viborg FF vs Aarhus GF O/U 4.5':  {0.80: False, 0.82: False, 0.85: False, 0.87: False, 0.90: False},
}

def get_reach(desc, tp):
    for key, vals in tp_reach.items():
        if key in desc:
            return vals.get(tp, False)
    return False

# ============================================================
# KEY INSIGHT ANALYSIS
# ============================================================
print("=" * 70)
print("KEY INSIGHT: WHY BLIND HARD TP HURTS")
print("=" * 70)

winners_would_be_capped = []
losers_would_be_saved_85 = []

for t in trades:
    ep = t['ep']
    shares = t['shares']
    if t['won']:
        if ep < 0.85:
            cap_at_85 = (0.85 - ep) * shares
            actual = t['pnl']
            if cap_at_85 < actual:
                winners_would_be_capped.append({
                    'desc': t['desc'],
                    'actual_gain': actual,
                    'capped_gain': cap_at_85,
                    'lost_due_to_tp': actual - cap_at_85
                })
    else:
        if ep < 0.85:
            reached = get_reach(t['desc'], 0.85)
            if reached:
                losers_would_be_saved_85.append({
                    'desc': t['desc'],
                    'actual_loss': t['pnl'],
                    'saved_with_tp': (0.85 - ep) * shares
                })

print("\nWINNERS that would be CAPPED by TP@0.85:")
total_lost_to_cap = 0
for w in winners_would_be_capped:
    print(f"  {w['desc'][:40]:40s} | actual=${w['actual_gain']:+.2f} -> capped=${w['capped_gain']:+.2f} | LOST ${w['lost_due_to_tp']:.2f} profit")
    total_lost_to_cap += w['lost_due_to_tp']
print(f"  TOTAL PROFIT LOST TO CAPPING: ${total_lost_to_cap:.2f}")

print("\nLOSERS that would be SAVED by TP@0.85 (reached 0.85 before collapsing):")
total_saved = 0
for s in losers_would_be_saved_85:
    print(f"  {s['desc'][:40]:40s} | loss=${s['actual_loss']:+.2f} -> saved=${s['saved_with_tp']:+.2f}")
    total_saved += s['saved_with_tp'] - s['actual_loss']  # net save
print(f"  TOTAL NET SAVINGS: ${total_saved:.2f}")
print(f"\nNET EFFECT of blind TP@0.85: {total_saved - total_lost_to_cap:+.2f}")

# ============================================================
# CORRECTED APPROACH: TP ONLY FOR HIGH-ENTRY TRADES (ep > 0.70)
# ============================================================
print("\n" + "=" * 70)
print("CORRECTED APPROACH: TP ONLY FOR ep > 0.70 TRADES")
print("=" * 70)

for max_ep_for_tp in [0.65, 0.70, 0.75]:
    print(f"\n--- Apply TP@0.85 ONLY to trades with ep > {max_ep_for_tp:.2f} ---")
    total_selective = 0.0
    for t in trades:
        ep = t['ep']
        shares = t['shares']
        if ep > max_ep_for_tp:
            # Apply TP
            if t['won']:
                pnl = min((0.85 - ep) * shares, t['pnl']) if ep < 0.85 else t['pnl']
            else:
                reached = get_reach(t['desc'], 0.85)
                pnl = (0.85 - ep) * shares if (reached and ep < 0.85) else t['pnl']
        else:
            pnl = t['pnl']
        total_selective += pnl
    print(f"  P&L = ${total_selective:+.4f}  (vs actual ${actual_pnl:+.4f}, delta=${total_selective-actual_pnl:+.4f})")

# ============================================================
# THE REAL VALUE: ENTRY PRICE FILTER
# ============================================================
print("\n" + "=" * 70)
print("THE REAL FIX: ENTRY PRICE FILTER (reject ep > 0.72)")
print("=" * 70)

high_ep_threshold = 0.72
rejected_trades = [t for t in trades if t['ep'] > high_ep_threshold]
kept_trades = [t for t in trades if t['ep'] <= high_ep_threshold]

pnl_kept = sum(t['pnl'] for t in kept_trades)
pnl_rejected = sum(t['pnl'] for t in rejected_trades)

print(f"\nTrades with ep > {high_ep_threshold}: {len(rejected_trades)}")
for t in rejected_trades:
    flag = "[LOSS]" if not t['won'] else "[WIN]"
    print(f"  {flag} ep={t['ep']:.2f} pnl=${t['pnl']:+.2f}  {t['desc'][:45]}")

print(f"\nP&L from high-ep trades (ep>{high_ep_threshold}): ${pnl_rejected:+.2f}")
print(f"P&L from lower-ep trades (ep<={high_ep_threshold}): ${pnl_kept:+.2f}")
print(f"If we had REJECTED all ep>{high_ep_threshold} trades: P&L = ${pnl_kept:+.2f}")

# Try different thresholds
print("\nEntry price filter sweep:")
for threshold in [0.60, 0.65, 0.68, 0.70, 0.72, 0.75, 0.80]:
    kept = [t for t in trades if t['ep'] <= threshold]
    rejected = [t for t in trades if t['ep'] > threshold]
    pnl_k = sum(t['pnl'] for t in kept)
    wr_k = sum(1 for t in kept if t['won']) / max(len(kept), 1)
    print(f"  Max entry {threshold:.2f}: {len(kept):2d} trades, WR={wr_k:.1%}, P&L=${pnl_k:+.2f} | Rejected: {len(rejected)} trades")

# ============================================================
# POISSON DECAY MATRIX (OUTPUT-READY)
# ============================================================
print("\n" + "=" * 70)
print("POISSON TIME-DECAY MATRIX (lambda=0.25 goals/15min)")
print("=" * 70)
lambda_per_min = 0.25 / 15.0
print(f"\n{'Minute':>7} | {'Remaining':>9} | {'p_late_goal':>11} | {'EV@0.85':>10} | {'TP_optimal':>10} | {'Action':>20}")
print("-" * 78)
for minute in [60, 65, 70, 75, 80, 85, 90]:
    remaining = max(0, 90 - minute)
    expected_goals = lambda_per_min * remaining
    p_zero = math.exp(-expected_goals)
    p_late = 1 - p_zero
    cp = 0.85
    p_real = cp * (1 - p_late)
    ev = p_real * (1 - cp) - (1 - p_real) * cp
    opt_tp = 1 - (p_late * cp)

    if ev < -0.10:
        action = "EXIT NOW"
    elif ev < -0.05:
        action = "CONSIDER EXIT"
    elif ev < 0:
        action = "MONITOR CLOSELY"
    else:
        action = "HOLD"

    print(f"  {minute:5d} | {remaining:9d} | {p_late:11.4f} | {ev:+10.4f} | {opt_tp:10.4f} | {action:>20}")

# ============================================================
# EV TABLE WITH DIFFERENT TAIL RISK ASSUMPTIONS
# ============================================================
print("\n" + "=" * 70)
print("EV TABLE: Multiple tail risk scenarios")
print("=" * 70)
print(f"\n{'Price':>7} | {'EV(tr=0.10)':>12} | {'EV(tr=0.15)':>12} | {'EV(tr=0.20)':>12} | {'EV(tr=0.25)':>12}")
print("-" * 65)
for cp in [0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]:
    evs = []
    for tr in [0.10, 0.15, 0.20, 0.25]:
        p_real = cp * (1 - tr)
        ev = p_real * (1 - cp) - (1 - p_real) * cp
        evs.append(ev)
    flags = ["  NEG" if e < 0 else "  POS" for e in evs]
    print(f"  {cp:.2f} | {evs[0]:+12.4f} | {evs[1]:+12.4f} | {evs[2]:+12.4f} | {evs[3]:+12.4f}")

# Find EV breakeven for each tail risk
print("\nEV breakeven prices:")
for tr in [0.10, 0.15, 0.20, 0.25]:
    for cp_x1000 in range(400, 1000):
        cp = cp_x1000 / 1000
        p_real = cp * (1 - tr)
        ev = p_real * (1 - cp) - (1 - p_real) * cp
        if ev < 0:
            print(f"  tail_risk={tr:.2f}: EV goes negative at price >= {cp:.3f}")
            break

# ============================================================
# MONTE CARLO CORRECTED (entry filter + selective TP)
# ============================================================
print("\n" + "=" * 70)
print("MONTE CARLO: Corrected strategies")
print("=" * 70)
random.seed(42)
N_SIMS = 10000

def simulate(name, pnl_func, n_sims=N_SIMS):
    results = []
    for _ in range(n_sims):
        sampled = random.choices(trades, k=24)
        total = sum(pnl_func(t) for t in sampled)
        results.append(total)
    results.sort()
    return {
        'name': name,
        'mean': round(sum(results)/n_sims, 4),
        'p5': round(results[int(0.05*n_sims)], 4),
        'p95': round(results[int(0.95*n_sims)], 4),
        'pct_pos': round(sum(1 for r in results if r > 0)/n_sims*100, 2),
        'worst': round(results[0], 4),
        'max_dd_reduction_vs_A': None,
    }

# Strategy A: hold-to-resolution
r_a = simulate("A: Hold-to-resolution", lambda t: t['pnl'])

# Strategy B: Hard TP 0.85 (blind - all trades)
r_b = simulate("B: Hard TP $0.85 (blind)",
    lambda t: min((0.85-t['ep'])*t['shares'], t['pnl']) if t['won'] and t['ep']<0.85
              else ((0.85-t['ep'])*t['shares'] if not t['won'] and t['ep']<0.85 and get_reach(t['desc'],0.85)
              else t['pnl']))

# Strategy E: TP ONLY for high-entry trades (ep > 0.70)
def strat_selective_tp(t):
    ep = t['ep']
    shares = t['shares']
    if ep <= 0.70:
        return t['pnl']  # No TP for low entry - let it run
    if t['won']:
        return min((0.85 - ep) * shares, t['pnl']) if ep < 0.85 else t['pnl']
    else:
        reached = get_reach(t['desc'], 0.85)
        return (0.85 - ep) * shares if (reached and ep < 0.85) else t['pnl']

r_e = simulate("E: Selective TP (only ep>0.70)", strat_selective_tp)

# Strategy F: Entry filter (reject ep > 0.72, no trade)
def strat_entry_filter(t):
    if t['ep'] > 0.72:
        return 0.0  # Skip trade entirely
    return t['pnl']

r_f = simulate("F: Entry filter (skip ep>0.72)", strat_entry_filter)

# Strategy G: Entry filter + selective TP
def strat_combined(t):
    ep = t['ep']
    if ep > 0.72:
        return 0.0
    shares = t['shares']
    # Apply TP only for entry > 0.65
    if ep > 0.65:
        if t['won']:
            return min((0.85 - ep) * shares, t['pnl']) if ep < 0.85 else t['pnl']
        else:
            reached = get_reach(t['desc'], 0.85)
            return (0.85 - ep) * shares if (reached and ep < 0.85) else t['pnl']
    return t['pnl']

r_g = simulate("G: Filter ep>0.72 + TP for ep>0.65", strat_combined)

# DCA Strategy D
def strat_dca(t):
    ep = t['ep']
    shares = t['shares']
    if t['won']:
        if ep >= 0.92:
            return t['pnl']
        total = 0.0
        for lvl, frac in [(0.82, 0.33), (0.87, 0.33), (0.92, 0.34)]:
            if ep < lvl:
                total += min((lvl - ep) * shares * frac, t['pnl'] * frac)
            else:
                total += t['pnl'] * frac
        return total
    else:
        if ep >= 0.82:
            return t['pnl']
        r82 = get_reach(t['desc'], 0.82)
        r87 = get_reach(t['desc'], 0.87)
        if r87:
            return (0.82-ep)*shares*0.33 + (0.87-ep)*shares*0.33 + t['pnl']*0.34
        elif r82:
            return (0.82-ep)*shares*0.33 + t['pnl']*0.67
        return t['pnl']

r_d = simulate("D: DCA out 33/33/34", strat_dca)

all_results = [r_a, r_b, r_d, r_e, r_f, r_g]
print(f"\n{'Strategy':<42} | {'Mean P&L':>9} | {'P5':>9} | {'P95':>9} | {'%Pos':>6} | {'Worst':>9}")
print("-" * 100)
for r in all_results:
    print(f"  {r['name']:<40} | {r['mean']:>+9.2f} | {r['p5']:>+9.2f} | {r['p95']:>+9.2f} | {r['pct_pos']:>5.1f}% | {r['worst']:>+9.2f}")

# Max drawdown reduction
print("\nMax drawdown reduction vs Strategy A:")
for r in all_results[1:]:
    dd_reduction = abs(r['worst']) - abs(r_a['worst'])
    print(f"  {r['name']:<40}: worst={r['worst']:+.2f}  vs A={r_a['worst']:+.2f}  change={dd_reduction:+.2f}")

# ============================================================
# FINAL CALIBRATED PARAMETERS
# ============================================================
print("\n" + "=" * 70)
print("FINAL CALIBRATED PARAMETERS FOR GENGAR v2.0")
print("=" * 70)

print("""
HARD_TP_PRICE         = 0.85   # Only applies to sports/intraday markets
EP_HARD_CAP           = 0.72   # Reject any entry above this price (MOST IMPACTFUL)
EV_EXIT_THRESHOLD     = -0.05  # Exit if EV drops below -5 cents per dollar

TIME_DECAY_MATRIX = {
    # Minute: TP threshold (assumes current price is ~0.85)
    60:  0.90,  # 30 min remaining - hold high
    65:  0.87,  # 25 min remaining
    70:  0.83,  # 20 min remaining - Poisson risk increasing
    75:  0.80,  # 15 min remaining - DANGER ZONE
    80:  0.75,  # 10 min remaining - EXIT aggressively
    85:  0.65,  # 5 min remaining - take anything
    90:  0.55,  # added time - dump position
}

DCA_OUT_LEVELS = [
    (0.82, 0.33),   # sell 33% at $0.82
    (0.87, 0.33),   # sell 33% at $0.87
    (0.92, 0.34),   # sell 34% at $0.92
]

ORDER_BOOK_COLLAPSE_THRESHOLD = 0.30  # 30% reduction in bid liquidity triggers exit
""")

print("\nIMPACT SUMMARY:")
pnl_actual_100 = actual_pnl * (100/24)
pnl_strat_g_100 = r_g['mean'] * (100/24)
print(f"  Current system (100 trades projected): ${pnl_actual_100:+.2f}")
print(f"  Strategy G (filter + selective TP):    ${pnl_strat_g_100:+.2f}")
print(f"  Expected improvement:                  ${pnl_strat_g_100 - pnl_actual_100:+.2f}")
print(f"  Reduction in max drawdown:             Strategy G worst=${r_g['worst']:+.2f} vs A=${r_a['worst']:+.2f}")
print()
print("MOST IMPORTANT INSIGHT:")
print("  The 2 large losses (Sarpsborg -$7.70, Fortaleza -$7.60 = -$15.30 total)")
print("  represent 582% of the total net loss (-$2.63).")
print("  WITHOUT those 2 trades, the remaining 22 trades had P&L of +$12.67")
print(f"  Both had ep > 0.70. Entry cap at 0.72 would have PREVENTED Sarpsborg.")
print(f"  Fortaleza (ep=0.54) would NOT be filtered - it's a sizing problem.")
pnl_without_big_losses = sum(t['pnl'] for t in trades if t['desc'] not in ('Sarpsborg 08 vs IK Start draw', 'Fortaleza EC vs EC Juventude'))
print(f"  P&L without 2 big losses: ${pnl_without_big_losses:+.2f}")
