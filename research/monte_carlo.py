"""
Part 3: Monte Carlo Simulation
Uses the top performing signals from backtest to simulate trading outcomes
"""
import json
import numpy as np
import pandas as pd
from scipy import stats
import sys
import io

if sys.stdout.encoding != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

np.random.seed(42)

# ============================================================
# BEST SIGNALS (from backtest results)
# Using the statistically significant, profitable signals
# ============================================================
# Signal parameters based on backtest:
# 1. BB(20,2) 15m: WR=61.2%, EV=0.0711, N=371 (BEST - statistically significant p=0.0053)
# 2. BB Squeeze 15m: WR=58.6%, EV=0.0454, N=551 (p=0.0310)
# 3. RSI+BB Ensemble 15m: WR=57.8%, EV=0.0372, N=699 (p=0.0472)

# Trade parameters
BUY_PRICE = 0.52  # Assumed entry price (between 0.40-0.65)
WIN_PAYOUT = 1 - BUY_PRICE  # = 0.48
LOSS_PAYOUT = -BUY_PRICE   # = -0.52
POLYMARKET_FEE = 0.02  # Per leg
FEE_TOTAL = POLYMARKET_FEE * BUY_PRICE * 2  # Round trip fee

# Bankroll parameters
INITIAL_BANKROLL = 64.0
STAKE = 1.50  # Per trade
RUIN_THRESHOLD = 30.0  # Fall below this = ruin

# ============================================================
# SCENARIO DEFINITIONS
# ============================================================
scenarios = {
    "BB(20,2) 15m": {
        "win_rate": 0.612,
        "n_trades_historical": 371,
        "ev_per_trade": 0.0711,
        "source": "Bollinger Bands 15m - statistically significant"
    },
    "BB Squeeze 15m": {
        "win_rate": 0.586,
        "n_trades_historical": 551,
        "ev_per_trade": 0.0454,
        "source": "BB Squeeze 15m - statistically significant"
    },
    "RSI+BB Ensemble 15m": {
        "win_rate": 0.578,
        "n_trades_historical": 699,
        "ev_per_trade": 0.0372,
        "source": "RSI+BB Ensemble 15m - statistically significant"
    },
    "RSI(14) 30/70 15m": {
        "win_rate": 0.577,
        "n_trades_historical": 300,
        "ev_per_trade": 0.0359,
        "source": "RSI tight 15m - not yet statistically significant"
    },
    "Baseline (50% WR)": {
        "win_rate": 0.50,
        "n_trades_historical": 1000,
        "ev_per_trade": -0.0408,
        "source": "Random trading baseline (NEGATIVE EV)"
    }
}

print("="*80)
print("MONTE CARLO SIMULATION — BTC Polymarket Strategy")
print("="*80)
print(f"Bankroll: ${INITIAL_BANKROLL}")
print(f"Stake per trade: ${STAKE}")
print(f"Ruin threshold: ${RUIN_THRESHOLD}")
print(f"Entry price assumed: ${BUY_PRICE}")
print(f"Win payout: ${WIN_PAYOUT}")
print(f"Fee (round trip): ${FEE_TOTAL:.4f}")
print()

N_SIMULATIONS = 10000
N_TRADES = 200

mc_results_all = {}

for scenario_name, params in scenarios.items():
    win_rate = params["win_rate"]

    # Single trade returns
    win_return = WIN_PAYOUT - FEE_TOTAL    # ~0.4596
    loss_return = LOSS_PAYOUT - FEE_TOTAL  # ~-0.5404 (normalized to stake of 1)

    # Monte Carlo bootstrap
    pnl_after_200 = []
    ruin_count = 0
    trade_results = []

    for sim in range(N_SIMULATIONS):
        bankroll = INITIAL_BANKROLL
        ruined = False
        sim_pnl = 0.0

        for t in range(N_TRADES):
            # Check ruin
            if bankroll < RUIN_THRESHOLD:
                ruined = True
                break

            # Determine trade outcome
            won = np.random.random() < win_rate
            if won:
                profit = STAKE * win_return
            else:
                profit = STAKE * loss_return

            bankroll += profit
            sim_pnl += profit

        if ruined:
            ruin_count += 1
            pnl_after_200.append(bankroll - INITIAL_BANKROLL)
        else:
            pnl_after_200.append(sim_pnl)

    pnl_array = np.array(pnl_after_200)

    p5 = np.percentile(pnl_array, 5)
    p50 = np.percentile(pnl_array, 50)
    p95 = np.percentile(pnl_array, 95)
    pct_positive = (pnl_array > 0).mean()
    ruin_prob = ruin_count / N_SIMULATIONS

    mc_results_all[scenario_name] = {
        "win_rate": win_rate,
        "p5": p5,
        "p50": p50,
        "p95": p95,
        "pct_positive": pct_positive,
        "ruin_prob": ruin_prob,
        "ev_per_trade": params["ev_per_trade"]
    }

    print(f"--- {scenario_name} ---")
    print(f"  Win Rate: {win_rate*100:.1f}%")
    print(f"  EV per trade: ${params['ev_per_trade']:.4f}")
    print(f"  After {N_TRADES} trades ({N_SIMULATIONS:,} simulations):")
    print(f"    Median P&L: ${p50:.2f}")
    print(f"    5th percentile (worst): ${p5:.2f}")
    print(f"    95th percentile (best): ${p95:.2f}")
    print(f"    % simulations positive: {pct_positive*100:.1f}%")
    print(f"    Ruin probability (below ${RUIN_THRESHOLD}): {ruin_prob*100:.2f}%")
    print()

# ============================================================
# KELLY CRITERION CALCULATION
# ============================================================
print("="*80)
print("KELLY CRITERION ANALYSIS")
print("="*80)
print()

for scenario_name, params in scenarios.items():
    wr = params["win_rate"]
    # Kelly formula: f* = (p*b - q) / b
    # where p = win prob, q = 1-p, b = win/loss ratio
    # Win: WIN_PAYOUT (net), Loss: BUY_PRICE (net)
    # b = WIN_PAYOUT / BUY_PRICE (odds)
    b = WIN_PAYOUT / BUY_PRICE  # = 0.48 / 0.52 = 0.923
    q = 1 - wr
    kelly_full = (wr * b - q) / b
    kelly_quarter = kelly_full / 4  # Quarter Kelly (conservative)

    # Current stake as fraction of bankroll
    current_fraction = STAKE / INITIAL_BANKROLL

    kelly_dollar_full = kelly_full * INITIAL_BANKROLL
    kelly_dollar_quarter = kelly_quarter * INITIAL_BANKROLL

    print(f"{scenario_name}:")
    print(f"  Win rate: {wr*100:.1f}%, Odds ratio (b): {b:.3f}")
    print(f"  Full Kelly fraction: {kelly_full*100:.1f}% (${kelly_dollar_full:.2f}/trade)")
    print(f"  Quarter Kelly: {kelly_quarter*100:.2f}% (${kelly_dollar_quarter:.2f}/trade)")
    print(f"  Current sizing: {current_fraction*100:.2f}% (${STAKE}/trade)")
    if kelly_quarter > 0:
        if current_fraction < kelly_quarter:
            pct_of_kelly = current_fraction / kelly_quarter * 100
            print(f"  Assessment: UNDER-sized ({pct_of_kelly:.0f}% of quarter Kelly) - can size up")
        elif current_fraction < kelly_full:
            pct_of_kelly = current_fraction / kelly_full * 100
            print(f"  Assessment: MODERATE ({pct_of_kelly:.0f}% of full Kelly) - reasonable sizing")
        else:
            print(f"  Assessment: OVER-sized vs Kelly - reduce size")
    else:
        print(f"  Assessment: Kelly is NEGATIVE - do not trade this signal!")
    print()

# ============================================================
# RUIN ANALYSIS ACROSS WIN RATES
# ============================================================
print("="*80)
print("RUIN PROBABILITY vs WIN RATE (200 trades, $64 bankroll, $1.50 stake)")
print("="*80)

win_rates = [0.45, 0.47, 0.49, 0.50, 0.51, 0.53, 0.55, 0.57, 0.59, 0.61, 0.63]
print(f"{'WR%':>6} | {'Ruin%':>8} | {'Median P&L':>12} | {'% Positive':>10}")
print("-"*45)
for wr in win_rates:
    pnls = []
    ruins = 0
    for _ in range(5000):
        br = INITIAL_BANKROLL
        ruined = False
        total_pnl = 0
        for t in range(N_TRADES):
            if br < RUIN_THRESHOLD:
                ruined = True
                break
            won = np.random.random() < wr
            profit = STAKE * (win_return if won else loss_return)
            br += profit
            total_pnl += profit
        if ruined:
            ruins += 1
            pnls.append(br - INITIAL_BANKROLL)
        else:
            pnls.append(total_pnl)
    median_pnl = np.median(pnls)
    pct_pos = np.mean(np.array(pnls) > 0) * 100
    ruin_pct = ruins / 5000 * 100
    print(f"{wr*100:>5.1f}% | {ruin_pct:>7.2f}% | ${median_pnl:>10.2f} | {pct_pos:>9.1f}%")

print()
print("Note: Win rate > ~56% appears needed for consistently positive outcomes")

# ============================================================
# CONFIDENCE INTERVALS FOR BEST SIGNAL
# ============================================================
print()
print("="*80)
print("STATISTICAL CONFIDENCE — Best Signal: BB(20,2) 15m")
print("="*80)
best_wr = 0.612
best_n = 371

# Wilson confidence interval for proportion
z_95 = 1.96
center = best_wr
n = best_n
ci_lower = (center + z_95**2/(2*n) - z_95 * np.sqrt(center*(1-center)/n + z_95**2/(4*n**2))) / (1 + z_95**2/n)
ci_upper = (center + z_95**2/(2*n) + z_95 * np.sqrt(center*(1-center)/n + z_95**2/(4*n**2))) / (1 + z_95**2/n)

print(f"Win Rate: {best_wr*100:.1f}%")
print(f"Sample size: {best_n}")
print(f"95% Wilson CI: [{ci_lower*100:.1f}%, {ci_upper*100:.1f}%]")
print(f"Lower CI win rate EV: {ci_lower*WIN_PAYOUT + (1-ci_lower)*LOSS_PAYOUT - FEE_TOTAL:.4f}")
print(f"Upper CI win rate EV: {ci_upper*WIN_PAYOUT + (1-ci_upper)*LOSS_PAYOUT - FEE_TOTAL:.4f}")

# Even at lower CI bound, is it profitable?
ev_lower = ci_lower*WIN_PAYOUT + (1-ci_lower)*LOSS_PAYOUT - FEE_TOTAL
if ev_lower > 0:
    print(f"CONCLUSION: Even at lower 95% CI bound ({ci_lower*100:.1f}% WR), EV is POSITIVE (${ev_lower:.4f})")
else:
    print(f"CAUTION: At lower 95% CI bound ({ci_lower*100:.1f}% WR), EV becomes NEGATIVE (${ev_lower:.4f})")

# How many more trades to confirm edge?
current_z = (best_wr - 0.50) / np.sqrt(0.50 * 0.50 / best_n)
print(f"Current z-statistic: {current_z:.2f}")
print(f"Trades needed for z=3.0 (99.7% confidence): {int((3.0 / (best_wr - 0.50))**2 * 0.25)}")

print("\nMonte Carlo simulation complete!")
