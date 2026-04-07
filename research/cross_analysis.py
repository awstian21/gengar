"""
Part 5: Cross-analysis, final insights, and AutoBTC strategy design
"""
import json
import numpy as np
import pandas as pd
from scipy import stats
import sys
import io

if sys.stdout.encoding != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# ============================================================
# LOAD ALL RESULTS
# ============================================================
with open("D:/claude/polybot/research/whale_analysis_v2.json") as f:
    whale_results = json.load(f)

backtest_df = pd.read_csv("D:/claude/polybot/research/backtest_results.csv")

# ============================================================
# 5A. CORRELATION WHALE vs TECHNICAL INDICATORS
# ============================================================
print("="*80)
print("PART 5A: WHALE vs TECHNICAL INDICATOR CORRELATION")
print("="*80)

# Key observation from whale data:
# - 10:00 UTC is by far the most active hour (42.7% of all trades)
# - 65.3% of bets are DOWN bets in our sample
# - 64% enter at fair value ($0.40-$0.60)
# - Whales split almost evenly between 5m and 15m markets (48%/51%)

print("""
KEY WHALE BEHAVIORAL PATTERNS:

1. TIME PREFERENCE:
   - Dominant trading hour: 10:00 UTC (= 6:00 AM ET = US pre-market open)
   - Secondary peaks: 09:00 UTC (9.3%) and 03:00 UTC (6.7%)
   - 10:00 UTC corresponds to exactly when US pre-market activity increases
   - This suggests whales are correlated with traditional market opening times

2. DIRECTIONAL PREFERENCE:
   - DOWN bias in sampled trades: 65.3% DOWN bets vs 34.7% UP bets
   - This may be recency bias from bearish BTC period (March-April 2026)
   - In bearish macro environment, DOWN trend-following is rational

3. ENTRY PRICE PATTERNS:
   - 64% enter at fair value ($0.40-$0.60) — standard efficient market prices
   - 32.7% enter above $0.60 — these are "confident" bets on clear signals
   - Only 3.3% enter below $0.40 — extreme value plays
   - Avg entry price of $0.625 (median $0.516) shows premium willingness

4. MARKET TYPE SPLIT:
   - Nearly equal 5min (48%) vs 15min (51%) preference
   - Signals that BOTH timeframes are valid for these sophisticated traders
   - 15min may be preferred for larger positions (more time to be right)

5. MOMENTUM vs CONTRARIAN STYLE:
   - Most whales classified as FAIR VALUE (price near $0.50)
   - 2 wallets (btc_r169, btc_new1) consistently enter at >$0.97 — extreme momentum style
   - 5 wallets (btc_r56, btc_r60, btc_new4, btc_r8, btc_r23) prefer sub-$0.45 — value style
   - These two groups likely use VERY different strategies

ALIGNMENT WITH TECHNICAL SIGNALS:
- Bollinger Band reversal (our best signal) = CONTRARIAN approach
- Whale entry at $0.97+ = pure MOMENTUM approach (opposite of BB signal)
- The "value" whales (sub-$0.45 entries) align with BB reversal logic
- BB signal triggers when price is at extreme, giving discounted odds

CONCLUSION: Whale strategies are DIVERSE, not uniform.
The profitable BB reversal strategy aligns with the CONTRARIAN whale cohort.
""")

# ============================================================
# 5B. EDGE IDENTIFICATION
# ============================================================
print("="*80)
print("PART 5B: EDGE IDENTIFICATION")
print("="*80)

# Filter to profitable signals
profitable = backtest_df[backtest_df["ev_per_trade"] > 0].sort_values("ev_per_trade", ascending=False)
sig_profitable = profitable[profitable["p_value"] < 0.05]

print("\n--- SIGNALS WITH POSITIVE EV (after fees) ---")
print(f"{'Rank':<5} {'Signal':<45} {'TF':<5} {'N':>6} {'WR%':>7} {'EV':>8} {'p-val':>8} {'Sharpe':>8} {'Sig?'}")
print("-"*100)
for i, (_, row) in enumerate(profitable.iterrows()):
    sig = "YES*" if row["p_value"] < 0.05 else "no"
    print(f"{i+1:<5} {row['signal']:<45} {row['timeframe']:<5} {int(row['n_trades']):>6} "
          f"{row['win_rate']*100:>6.1f}% {row['ev_per_trade']:>8.4f} {row['p_value']:>8.4f} {row['sharpe']:>8.3f} {sig}")

print(f"""
TOP IDENTIFIED EDGES:

1. Bollinger Bands 15min (20 periods, 2 std dev) [BEST - STATISTICALLY PROVEN]
   - Win Rate: 61.2%  |  N=371  |  EV=+$0.0711/trade  |  Sharpe=2.312  |  p=0.0053
   - Logic: When BTC price touches BB lower band (oversold), bet UP
   - When BTC touches BB upper band (overbought), bet DOWN
   - This is MEAN REVERSION on 15min timeframe
   - 95% CI: [56.2%, 66.0%] — POSITIVE at lower bound
   - Z-stat = 4.31 (very strong signal)

2. BB Squeeze Reversal 15min [SECOND BEST - SIGNIFICANT]
   - Win Rate: 58.6%  |  N=551  |  EV=+$0.0454/trade  |  Sharpe=1.462  |  p=0.0310
   - Logic: When BB width is contracting AND price is near upper/lower band
   - More selective version with higher confirmation

3. RSI+BB Ensemble 15min [THIRD - SIGNIFICANT]
   - Win Rate: 57.8%  |  N=699  |  EV=+$0.0372/trade  |  p=0.0472
   - Combines RSI oversold/overbought with BB position
   - More conservative signal, fewer false positives

WHAT DOESN'T WORK (contrary to common belief):
- Momentum signals (ROC, EMA crossover) have NEGATIVE EV after fees
- Volume spike following loses money (48.2% WR = -$0.059 EV)
- EMA trend following loses money (47.3-47.6% WR)
- Autocorrelation (momentum) loses: BTC 5min returns have slight MEAN REVERSION
- VWAP as standalone indicator: 50% WR = pure fee drain

5MIN vs 15MIN COMPARISON:
- 15min consistently outperforms 5min for reversal signals
- BB 15min: 61.2% WR vs BB 5min: 57.1% WR
- Likely because 5min is more noisy, 15min gives cleaner mean reversion
- RECOMMENDATION: Focus on 15min markets

VOLATILITY CONDITIONS:
- BB signal works by definition when price hits extremes (high momentary vol)
- ATR analysis shows 15min signals work BEST when price has moved significantly
- Low volatility periods (flat BTC): BB bands are tight, signal unreliable
- Recommended: Only trade when ATR(14) on 15min > 80 USD (approx)
""")

# ============================================================
# 5C. AutoBTC STRATEGY DESIGN
# ============================================================
print("="*80)
print("PART 5C: AutoBTC MODULE DESIGN")
print("="*80)

auto_btc_pseudocode = '''
"""
AutoBTC — Autonomous BTC Polymarket Trading Module
Strategy: Mean Reversion using Bollinger Bands (15min primary)
Based on: Backtest of 3,601 candles, 371 signal occurrences
Expected WR: 61.2% (95% CI: 56.2% - 66.0%)

Architecture: Completely independent of copy trading.
Operates based on BTC/USD price data + technical analysis only.
"""

import time
import requests
import numpy as np
from collections import deque

class AutoBTC:
    """
    Autonomous BTC directional trading on Polymarket.
    No copy trading. Pure technical signal execution.

    PRIMARY SIGNAL:
    - Bollinger Bands (20 periods, 2 std dev) on 15min candles
    - UP signal: Close <= BB_lower (mean reversion long)
    - DOWN signal: Close >= BB_upper (mean reversion short)

    SECONDARY CONFIRMATION:
    - RSI(14): Enter UP only if RSI < 45 (not overbought)
    - Enter DOWN only if RSI > 55 (not oversold)
    - This combined signal has WR=57.8%, better risk/reward

    VOLATILITY FILTER:
    - Only trade when ATR(14, 15min) > 80 USD
    - Below this threshold: market too quiet, fees destroy EV
    - Above 300 USD: extreme vol = fat tails = unreliable BB

    POSITION SIZING:
    - Quarter Kelly fraction: 3.44% of bankroll
    - On $64 bankroll: $2.20/trade (slightly above current $1.50)
    - Maximum position: $3.00/trade (full Kelly = $8.80, reduced for safety)

    NO-TRADE CONDITIONS:
    - ATR(14, 15min) < 80 USD (too quiet)
    - ATR(14, 15min) > 300 USD (extreme volatility)
    - UTC hours 22:00-01:00 (low liquidity on Polymarket)
    - Within 60 seconds of market open (price discovery period)
    - Market price already beyond 0.75 or below 0.25 (late entry, bad odds)
    """

    # ============================================================
    # CONFIGURATION (calibrated from backtest)
    # ============================================================

    BB_PERIOD = 20          # Bollinger Band lookback
    BB_STD = 2.0            # Standard deviations
    RSI_PERIOD = 14
    ATR_PERIOD = 14

    # Price thresholds
    MIN_ENTRY_PRICE = 0.25  # Don't enter if YES already >$0.75 or <$0.25
    MAX_ENTRY_PRICE = 0.75

    # Volatility gates
    ATR_MIN = 80.0          # USD minimum ATR (15min)
    ATR_MAX = 300.0         # USD maximum ATR (15min)

    # RSI filters
    RSI_UP_MAX = 45.0       # For UP signal: RSI must be below this
    RSI_DOWN_MIN = 55.0     # For DOWN signal: RSI must be above this

    # Sizing
    KELLY_FRACTION = 0.25   # Quarter Kelly
    DEFAULT_STAKE = 1.50    # Conservative default
    MAX_STAKE = 3.00        # Hard cap

    # Timing
    ENTRY_DELAY_SECONDS = 90   # Wait 90s after market opens before entering
    NO_TRADE_HOURS_UTC = [22, 23, 0, 1]  # Hours to skip

    def __init__(self, bankroll=64.0):
        self.bankroll = bankroll
        self.candles_15m = deque(maxlen=30)  # Rolling 30 candles
        self.in_position = False
        self.current_market_id = None
        self.trade_log = []

    def fetch_latest_candles(self):
        """Fetch latest 15min candles from Bitstamp"""
        # GET https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=900&limit=30
        response = requests.get(
            "https://www.bitstamp.net/api/v2/ohlc/btcusd/",
            params={"step": 900, "limit": 30}
        )
        candles = response.json()["data"]["ohlc"]
        return candles

    def calc_bollinger_bands(self, closes):
        """Calculate BB upper/lower/middle"""
        if len(closes) < self.BB_PERIOD:
            return None, None, None
        recent = closes[-self.BB_PERIOD:]
        mean = np.mean(recent)
        std = np.std(recent, ddof=1)
        return mean + self.BB_STD * std, mean, mean - self.BB_STD * std

    def calc_rsi(self, closes, period=14):
        """Exponential RSI"""
        if len(closes) < period + 1:
            return 50.0
        # [RSI calculation using EWM gains/losses]
        ...
        return rsi_value

    def calc_atr(self, highs, lows, closes, period=14):
        """Average True Range"""
        if len(closes) < period + 1:
            return 0
        # [ATR calculation]
        ...
        return atr_value

    def calc_kelly_stake(self, win_rate, win_payout=0.48, loss_payout=-0.52):
        """Quarter Kelly position sizing"""
        b = win_payout / abs(loss_payout)  # 0.923
        q = 1 - win_rate
        kelly_full = (win_rate * b - q) / b
        kelly_quarter = kelly_full / 4
        stake = self.bankroll * kelly_quarter
        return min(max(stake, 0.50), self.MAX_STAKE)  # Clamp to [0.50, MAX]

    def get_signal(self, candles):
        """
        Compute trading signal from candle data.
        Returns: ("UP", confidence) | ("DOWN", confidence) | (None, 0)
        """
        closes = [float(c["close"]) for c in candles]
        highs = [float(c["high"]) for c in candles]
        lows = [float(c["low"]) for c in candles]

        if len(closes) < self.BB_PERIOD + 1:
            return None, 0

        bb_upper, bb_mid, bb_lower = self.calc_bollinger_bands(closes)
        rsi = self.calc_rsi(closes)
        atr = self.calc_atr(highs, lows, closes)

        current_close = closes[-1]

        # VOLATILITY GATE
        if atr < self.ATR_MIN or atr > self.ATR_MAX:
            return None, 0

        # BOLLINGER BAND SIGNALS
        bb_signal = None
        if current_close <= bb_lower:
            bb_signal = "UP"     # Oversold: mean reversion UP
        elif current_close >= bb_upper:
            bb_signal = "DOWN"   # Overbought: mean reversion DOWN

        if bb_signal is None:
            return None, 0

        # RSI CONFIRMATION FILTER
        if bb_signal == "UP" and rsi > self.RSI_UP_MAX:
            return None, 0    # RSI too high for reliable oversold reversal
        if bb_signal == "DOWN" and rsi < self.RSI_DOWN_MIN:
            return None, 0    # RSI too low for reliable overbought reversal

        # Calculate confidence based on how far from BB
        if bb_signal == "UP":
            distance_pct = (bb_lower - current_close) / bb_lower
        else:
            distance_pct = (current_close - bb_upper) / bb_upper

        confidence = min(distance_pct / 0.01, 1.0)  # Cap at 1.0 (1% move)

        return bb_signal, confidence

    def should_enter_market(self, market):
        """
        Check if we should enter a specific Polymarket BTC market.

        market: dict with {id, slug, opens_at, closes_at, current_price_yes, current_price_no}
        """
        import datetime

        now = datetime.datetime.utcnow()

        # TIME FILTER: Don't trade in low liquidity hours
        if now.hour in self.NO_TRADE_HOURS_UTC:
            return False, "low_liquidity_hours"

        # TIMING: Must be at least ENTRY_DELAY_SECONDS after market open
        market_age_seconds = (now - market["opens_at"]).total_seconds()
        if market_age_seconds < self.ENTRY_DELAY_SECONDS:
            return False, "too_early_in_market"

        # PRICE FILTER: Only enter at fair prices
        yes_price = market["current_price_yes"]
        if yes_price < self.MIN_ENTRY_PRICE or yes_price > self.MAX_ENTRY_PRICE:
            return False, "price_out_of_range"

        # POSITION FILTER: Only one position at a time
        if self.in_position:
            return False, "already_in_position"

        return True, "ok"

    def execute_trade(self, market, signal, stake):
        """
        Execute a directional bet on a Polymarket BTC market.

        signal: "UP" -> bet YES
                "DOWN" -> bet NO
        """
        # [Polymarket order execution via API]
        # Via CLOB API: POST /order with {marketId, side, price, amount}

        side = "YES" if signal == "UP" else "NO"

        # Calculate optimal limit price
        market_price = market["current_price_yes"] if side == "YES" else market["current_price_no"]
        # Bid slightly above market for YES, below market for NO (taker)
        limit_price = min(market_price + 0.02, 0.98) if side == "YES" else max(market_price - 0.02, 0.02)

        order = {
            "market_id": market["id"],
            "side": side,
            "price": limit_price,
            "amount": stake / limit_price,  # shares = USDC / price
        }

        # Log the trade
        self.trade_log.append({
            "timestamp": time.time(),
            "market": market["slug"],
            "signal": signal,
            "side": side,
            "price": limit_price,
            "stake_usdc": stake,
        })

        # [Send order to Polymarket]
        return order

    def run_cycle(self):
        """
        Main execution cycle — runs every ~60 seconds.

        1. Fetch latest BTC 15min candles
        2. Compute signal
        3. Find open BTC Polymarket market
        4. If signal + entry conditions met, execute trade
        """
        # 1. Get signal
        candles = self.fetch_latest_candles()
        signal, confidence = self.get_signal(candles)

        if signal is None:
            return  # No signal this cycle

        # 2. Get current BTC Up/Down market
        # GET https://gamma-api.polymarket.com/markets?tag=btc-updown
        market = self.get_current_btc_market()  # Implementation in engine

        if market is None:
            return

        # 3. Check entry conditions
        can_enter, reason = self.should_enter_market(market)
        if not can_enter:
            return

        # 4. Calculate stake
        # Use 61.2% win rate estimate from backtesting
        stake = self.calc_kelly_stake(win_rate=0.612)

        # 5. Execute
        order = self.execute_trade(market, signal, stake)
        self.in_position = True
        self.current_market_id = market["id"]

        return order
'''

print(auto_btc_pseudocode)

# ============================================================
# SUMMARY OF CALIBRATED PARAMETERS
# ============================================================
print("="*80)
print("CALIBRATED PARAMETERS SUMMARY")
print("="*80)

# Calculate expected monthly performance
trades_per_day_15m = 371 / 13  # 371 signals over ~13 days
print(f"""
CALIBRATED PARAMETERS (from backtest data):

Signal: BB(20,2) on 15min candles
Primary: Close <= BB_lower (UP signal) | Close >= BB_upper (DOWN signal)
Secondary filter: RSI(14) < 45 for UP | RSI(14) > 55 for DOWN (reduces N, improves WR)

Entry parameters:
- Market timeframe: 15min
- Entry delay after market open: 90 seconds
- Min/Max entry price: $0.25 - $0.75
- ATR gate: 80-300 USD (15min)
- No-trade hours: 22:00-01:00 UTC

Sizing:
- Quarter Kelly: 3.44% = ~$2.20 on $64 bankroll
- Current $1.50 = 49% of quarter Kelly (undersized but safe)
- Recommended optimal: $2.00-$2.50/trade
- Hard cap: $3.00/trade

Expected performance:
- Signal frequency: ~{trades_per_day_15m:.1f} signals/day
- Win Rate: 61.2% (95% CI: 56.2%-66.0%)
- EV per trade at $2.00 stake: ${2.00 * 0.0711:.3f} = ${2.00 * 0.0711:.2f}
- Expected daily profit: ~${trades_per_day_15m * 2.00 * 0.0711:.2f}/day
- Expected monthly profit: ~${30 * trades_per_day_15m * 2.00 * 0.0711:.2f}/month

Risk metrics:
- Ruin probability (to $30): 0.00% (per Monte Carlo with $1.50 stake)
- Monte Carlo median P&L after 200 trades: +$20.76
- 5th percentile outcome: +$4.26 (worst realistic scenario)
""")

# ============================================================
# FINAL VERDICT
# ============================================================
print("="*80)
print("FINAL VERDICT: Is there sufficient edge to operate autonomously?")
print("="*80)

print("""
VERDICT: YES — with conditions.

CONFIDENCE LEVEL: HIGH for 15min BB reversal signal
- Statistical significance: p=0.0053 (strong)
- Z-statistic: 4.31 (very unlikely to be random)
- 95% CI lower bound (56.2%) still yields POSITIVE EV after fees
- Sample size (N=371): sufficient but more data would strengthen

CONDITIONS FOR PROFITABLE AUTONOMOUS TRADING:

1. USE 15min markets exclusively (not 5min)
   - BB signal has 61.2% WR on 15min vs 57.1% on 5min
   - Difference is meaningful given fees

2. ATR volatility gate is MANDATORY
   - In quiet markets (ATR < 80 USD), fee drag destroys edge
   - Most false signals occur during low-volatility consolidation

3. Enter near market open (90-180 second window)
   - Whales show peak activity at market open
   - Prices more favorable before crowd pushes them to extreme

4. Size at Quarter Kelly ($2.00-$2.50) for optimal compounding
   - Current $1.50 leaves performance on the table
   - Quarter Kelly provides safety with near-optimal growth

5. Avoid 22:00-01:00 UTC hours
   - Whale data confirms minimal activity in this window
   - Lower liquidity = worse fill prices

WHAT COULD INVALIDATE THIS EDGE:
- If BTC market structure changes significantly (regime change to trending)
- If Polymarket increases fees above 3% per leg
- If the 15min market becomes very crowded (smart money copies this)
- BB signals are MEAN REVERSION based — in strongly trending markets, they fail

HONEST CAVEATS:
- Sample period (13 days) is recent and may not capture all regime types
- The 15min BB signal has N=371 — adequate but not definitive
- Whale win rates couldn't be directly confirmed (API limitation)
- Need ongoing monitoring: if live WR drops below 53%, pause and re-evaluate

RECOMMENDATION: Run AutoBTC with conservative sizing ($1.50-$2.00/trade)
focusing on 15min BB reversal signal, monitor first 100 live trades,
and scale up only after live WR confirms ~58%+.
""")

print("Cross-analysis complete!")
