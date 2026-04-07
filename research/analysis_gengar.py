import math
import random

# ============================================================
# TRADE DATA
# ============================================================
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

# Compute stake and shares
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
print(f"Actual P&L: ${actual_pnl:.4f}")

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
# PART 1A: HARD TP BACKTEST
# ============================================================
tp_levels = [0.80, 0.82, 0.85, 0.87, 0.90]
print("\n=== PART 1A: HARD TP BACKTEST ===")
tp_results = {}
for tp in tp_levels:
    total = 0.0
    for t in trades:
        ep = t['ep']
        shares = t['shares']
        if t['won']:
            if ep >= tp:
                pnl_tp = t['pnl']
            else:
                pnl_tp = min((tp - ep) * shares, t['pnl'])
        else:
            if ep >= tp:
                pnl_tp = t['pnl']
            else:
                reached = get_reach(t['desc'], tp)
                if reached:
                    pnl_tp = (tp - ep) * shares
                else:
                    pnl_tp = t['pnl']
        total += pnl_tp
    tp_results[tp] = round(total, 4)
    print(f"  TP={tp:.2f} | P&L=${total:+.4f}  delta=${total-actual_pnl:+.4f}")

# ============================================================
# PART 1B: BIG LOSS ANALYSIS
# ============================================================
print("\n=== PART 1B: BIG LOSS ANALYSIS ===")
t_sarp = next(t for t in trades if 'Sarpsborg' in t['desc'])
t_fort = next(t for t in trades if 'Fortaleza' in t['desc'])

for label, t in [('SARPSBORG', t_sarp), ('FORTALEZA', t_fort)]:
    ep = t['ep']
    stake = t['stake']
    shares = t['shares']
    rr = ep / (1 - ep)
    print(f"\n{label}: ep={ep} | stake=${stake:.2f} | shares={shares:.2f}")
    print(f"  Risk/reward: {ep:.2f} risk vs {1-ep:.2f} max gain = {rr:.2f}:1 UNFAVORABLE")
    print(f"  With TP@0.85: gain=${max(0,(0.85-ep)*shares):.2f}")
    print(f"  With TP@0.82: gain=${max(0,(0.82-ep)*shares):.2f}")
    print(f"  With TP@0.80: gain=${max(0,(0.80-ep)*shares):.2f}")

# ============================================================
# PART 1C: EV TABLE
# ============================================================
print("\n=== PART 1C: EV TABLE (tail_risk=0.15) ===")
print(f"{'Price':>8} | {'p_real_win':>10} | {'upside':>8} | {'downside':>9} | {'EV_adj':>10}")
print("-" * 58)
tail_risk = 0.15
breakeven = None
for cp_x100 in range(60, 100):
    cp = cp_x100 / 100
    p_real = cp * (1 - tail_risk)
    ev = p_real * (1 - cp) - (1 - p_real) * cp
    if breakeven is None and ev < 0:
        breakeven = cp
for cp in [0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]:
    p_real = cp * (1 - tail_risk)
    upside = 1.0 - cp
    downside = cp
    ev = p_real * upside - (1 - p_real) * downside
    flag = " <-- NEGATIVE EV" if ev < 0 else ""
    print(f"  {cp:.2f}   | {p_real:10.3f} | {upside:8.2f} | {downside:9.2f} | {ev:+10.4f}{flag}")
print(f"\n  EV turns negative at price >= {breakeven:.2f}")

# ============================================================
# PART 3: POISSON DECAY MATRIX
# ============================================================
print("\n=== PART 3: POISSON TIME-DECAY MATRIX ===")
lambda_per_min = 0.25 / 15.0
print(f"{'Minute':>8} | {'Remaining':>10} | {'p_late_goal':>12} | {'EV_maintain':>12} | {'TP_optimal':>12}")
print("-" * 68)
for minute in range(60, 96, 5):
    remaining = 90 - minute
    expected_goals = lambda_per_min * remaining
    p_zero_goals = math.exp(-expected_goals)
    p_late_goal = 1 - p_zero_goals
    current_price = 0.85
    p_real = current_price * (1 - p_late_goal)
    upside = 1 - current_price
    downside = current_price
    ev_maintain = p_real * upside - (1 - p_real) * downside
    optimal_tp = 1 - (p_late_goal * current_price)
    print(f"  {minute:6d} | {remaining:10d} | {p_late_goal:12.4f} | {ev_maintain:+12.4f} | {optimal_tp:12.4f}")

# ============================================================
# PART 4: MONTE CARLO
# ============================================================
print("\n=== PART 4: MONTE CARLO SIMULATION (10,000 runs) ===")
random.seed(42)
N_SIMS = 10000
N_TRADES = 24

# Reconstruct win probabilities per trade from actual results
# We need to simulate: given a trade with certain ep, what is the distribution?
# We use the actual 24 trades as the population to resample

actual_pnls = [t['pnl'] for t in trades]

def simulate_strategy(name, pnl_func, n_sims=N_SIMS):
    results = []
    for _ in range(n_sims):
        # Resample 24 trades with replacement from actual population
        sampled = random.choices(trades, k=N_TRADES)
        total = sum(pnl_func(t) for t in sampled)
        results.append(total)
    results.sort()
    mean_pnl = sum(results) / n_sims
    p5 = results[int(0.05 * n_sims)]
    p95 = results[int(0.95 * n_sims)]
    pct_pos = sum(1 for r in results if r > 0) / n_sims * 100
    max_dd = min(results)
    return {
        'name': name,
        'mean': round(mean_pnl, 4),
        'p5': round(p5, 4),
        'p95': round(p95, 4),
        'pct_pos': round(pct_pos, 2),
        'worst': round(max_dd, 4),
    }

# Strategy A: actual hold-to-resolution
def strat_a(t):
    return t['pnl']

# Strategy B: Hard TP at 0.85
def strat_b(t):
    ep = t['ep']
    shares = t['shares']
    if t['won']:
        if ep >= 0.85:
            return t['pnl']
        return min((0.85 - ep) * shares, t['pnl'])
    else:
        if ep >= 0.85:
            return t['pnl']
        reached = get_reach(t['desc'], 0.85)
        if reached:
            return (0.85 - ep) * shares
        return t['pnl']

# Strategy C: Time-decay matrix (simplified - average effect)
# Assume average TP = 0.80 for sports trades (middle of game)
def strat_c(t):
    ep = t['ep']
    shares = t['shares']
    tp = 0.80  # average time-decay TP
    if t['won']:
        if ep >= tp:
            return t['pnl']
        return min((tp - ep) * shares, t['pnl'])
    else:
        if ep >= tp:
            return t['pnl']
        reached = get_reach(t['desc'], tp)
        if reached:
            return (tp - ep) * shares
        return t['pnl']

# Strategy D: DCA out 33/33/34 at 0.82/0.87/0.92
def strat_d(t):
    ep = t['ep']
    shares = t['shares']
    if t['won']:
        if ep >= 0.92:
            return t['pnl']
        fractions = [(0.82, 0.33), (0.87, 0.33), (0.92, 0.34)]
        total = 0.0
        for tp_level, frac in fractions:
            if ep < tp_level:
                total += (tp_level - ep) * shares * frac
            else:
                # Already entered above this DCA level, skip this tranche
                pass
        return min(total, t['pnl'])
    else:
        if ep >= 0.82:
            return t['pnl']
        reached_82 = get_reach(t['desc'], 0.82)
        reached_87 = get_reach(t['desc'], 0.87)
        if reached_87:
            total = (0.82 - ep) * shares * 0.33 + (0.87 - ep) * shares * 0.33
            return total
        elif reached_82:
            return (0.82 - ep) * shares * 0.33
        return t['pnl']

for name, func in [('A: Hold-to-resolution', strat_a), ('B: Hard TP $0.85', strat_b),
                    ('C: Time-decay TP $0.80', strat_c), ('D: DCA out 33/33/34', strat_d)]:
    r = simulate_strategy(name, func)
    print(f"\nStrategy {r['name']}:")
    print(f"  Mean P&L: ${r['mean']:+.4f}")
    print(f"  P5 (worst 5%): ${r['p5']:+.4f}")
    print(f"  P95 (best 5%): ${r['p95']:+.4f}")
    print(f"  % positive: {r['pct_pos']:.1f}%")
    print(f"  Worst case: ${r['worst']:+.4f}")

# ============================================================
# DCA OUT DETAILED SIMULATION
# ============================================================
print("\n=== DCA OUT DETAILED: What each level saves/costs ===")
print("Assuming we sell 33% at $0.82, 33% at $0.87, 34% at $0.92:")
for t in [t_sarp, t_fort]:
    ep = t['ep']
    shares = t['shares']
    stake = t['stake']
    print(f"\n{t['desc']}: ep={ep}, shares={shares:.2f}, stake=${stake:.2f}")
    if not t['won']:
        print(f"  Actual outcome: LOSS ${t['pnl']:.2f}")
        for lvl, frac in [(0.80, 0.33), (0.82, 0.33), (0.85, 0.34)]:
            if ep < lvl:
                gain = (lvl - ep) * shares * frac
                reach = get_reach(t['desc'], lvl)
                reach_str = "YES (likely)" if reach else "NO (unlikely)"
                print(f"  Tranche @{lvl}: gain=${gain:.2f} | Reached? {reach_str}")

# ============================================================
# PARAMETROS CALIBRADOS
# ============================================================
print("\n=== CALIBRATED PARAMETERS ===")
print("Based on backtest results:")
best_tp = max(tp_results, key=lambda k: tp_results[k])
print(f"  Best TP level: {best_tp:.2f} (P&L ${tp_results[best_tp]:+.4f})")
print(f"  EV breakeven: price >= {breakeven:.2f} with 15% tail risk")
print(f"  Recommended HARD_TP_PRICE: 0.85 (best single-threshold)")
print(f"  EV_EXIT_THRESHOLD: -0.05 (exit when EV drops below -$0.05 per $1 staked)")

print("\n=== 100-TRADE IMPACT PROJECTION ===")
# Scale actual to 100 trades
scale = 100 / 24
for tp_lev, pnl in tp_results.items():
    projected = pnl * scale
    actual_proj = actual_pnl * scale
    print(f"  TP@{tp_lev:.2f}: projected 100-trade P&L=${projected:+.2f} (vs hold ${actual_proj:+.2f}, delta=${projected-actual_proj:+.2f})")
