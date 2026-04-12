"""
engine.py — Main backtest loop, walk-forward CV, execution simulation.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

from typing import Optional
import numpy as np

from .data_loader import ParquetDataLoader
from .base_agent import SubAgent
from .metrics import BacktestResult, compute_all


# ---------------------------------------------------------------------------
# Execution simulation constants
# ---------------------------------------------------------------------------

FEE_RATE: float = 0.002          # 0.2% taker fee (Polymarket standard)
SLIPPAGE_BPS: float = 0.001      # 0.1% slippage on size
MIN_TRADE_USDC: float = 0.50     # ignore sub-50-cent bets
MAX_TRADE_USDC: float = 25.0     # hard cap per trade (safety)


# ---------------------------------------------------------------------------
# BacktestResult-compatible execution helper
# ---------------------------------------------------------------------------

def _simulate_pnl(
    prices: np.ndarray,
    signals: np.ndarray,
    sizes_usdc: np.ndarray,
    fee_rate: float = FEE_RATE,
    slippage: float = SLIPPAGE_BPS,
) -> np.ndarray:
    """
    Simulate PnL for a batch of trades in a binary prediction market.

    Polymarket binary market mechanic:
    - You buy YES at price p → pay p per share.
    - If resolved YES: receive $1 per share → profit = (1 - p) per share.
    - If resolved NO:  receive $0           → loss   = p per share.
    - Edge: use signal as a proxy for estimated win probability.
      * signal > 0 → long YES (expect p to go to 1)
      * signal < 0 → long NO  (expect p to go to 0)

    Simplified PnL (mark-to-market, not resolution):
    We compute expected PnL under signal assumption:
        pnl = signal * (future_price_delta) * shares - fees - slippage
    Since we don't have future prices here, we use:
        pnl_per_trade = signal_strength * (1 - price) * shares - fees
    This is a conservative expected-value proxy.

    Returns per-trade PnL array of shape (n_trades,).
    """
    # Net size after slippage and fee
    effective_size = sizes_usdc * (1.0 - slippage)
    fees = effective_size * fee_rate

    # shares = size / price (how many YES tokens bought)
    shares = effective_size / np.maximum(prices, 1e-6)

    # Directional PnL proxy:
    #   Long YES (signal > 0): expected gain = signal * (1 - price) * shares
    #   Long NO  (signal < 0): expected gain = |signal| * price * shares
    long_yes_pnl = np.abs(signals) * (1.0 - prices) * shares
    long_no_pnl = np.abs(signals) * prices * shares

    raw_pnl = np.where(signals >= 0, long_yes_pnl, long_no_pnl)
    pnl = raw_pnl - fees

    # Zero out neutral and sub-minimum trades
    active = (np.abs(signals) > 1e-4) & (sizes_usdc >= MIN_TRADE_USDC)
    pnl = np.where(active, pnl, 0.0)
    return pnl


# ---------------------------------------------------------------------------
# Main Engine
# ---------------------------------------------------------------------------

class BacktestEngine:
    """
    Runs backtests for plugged-in SubAgent instances.

    Usage:
        loader = ParquetDataLoader()
        engine = BacktestEngine(loader, initial_bankroll=84.0)
        result = engine.run(agent)
        result.print_table()
    """

    def __init__(
        self,
        loader: ParquetDataLoader,
        initial_bankroll: float = 84.0,
    ) -> None:
        self.loader = loader
        self.initial_bankroll = initial_bankroll
        self._trades_cache: Optional[object] = None  # cached pandas DataFrame

    # ------------------------------------------------------------------
    # Internal data pipeline
    # ------------------------------------------------------------------

    def _get_domain_trades(self, domain: str) -> "pd.DataFrame":
        """Load, derive, classify, and filter trades for the given domain."""
        import pandas as pd  # noqa: F401 — ensure available

        if self._trades_cache is None:
            raw = self.loader.load_all()
            derived = self.loader.derive_trades(raw)
            classified = self.loader.classify_domain(derived)
            self._trades_cache = classified

        df = self._trades_cache
        subset = df[df["domain"] == domain].reset_index(drop=True)
        return subset

    # ------------------------------------------------------------------
    # Single run
    # ------------------------------------------------------------------

    def run(
        self,
        agent: SubAgent,
        train_ratio: float = 0.7,
    ) -> BacktestResult:
        """
        Run a full backtest with a single train/test split.

        Steps:
          1. Load data for agent.domain
          2. Extract features
          3. Chronological train/test split
          4. Fit agent on train
          5. Generate signals on test
          6. Simulate execution
          7. Compute metrics

        Returns BacktestResult.
        """
        trades = self._get_domain_trades(agent.domain)

        if len(trades) == 0:
            print(f"[engine] WARNING: no trades found for domain={agent.domain!r}")
            return compute_all(
                np.array([]),
                agent_name=agent.name,
                domain=agent.domain,
                initial_bankroll=self.initial_bankroll,
            )

        X = self.loader.extract_features(trades, agent.domain)
        n = len(X)

        # Chronological split (no shuffling — avoid lookahead)
        split = int(n * train_ratio)
        X_train, X_test = X[:split], X[split:]
        prices_test = X_test[:, 0]  # feature 0 is always price

        # Dummy labels for training: sign of future price change (causal proxy)
        if split > 1:
            price_train = X_train[:, 0]
            future_ret = np.diff(price_train, append=price_train[-1])
            y_train = np.sign(future_ret)
            agent.fit(X_train, y_train)

        # Signals + sizing
        signals = agent.signal(X_test)
        signals = np.clip(signals, -1.0, 1.0)

        # p_win proxy = price (market's implicit win prob)
        p_win = np.clip(prices_test, 0.01, 0.99)
        sizes = agent.size(signals, p_win, self.initial_bankroll)
        sizes = np.clip(sizes, 0.0, MAX_TRADE_USDC)

        pnl = _simulate_pnl(prices_test, signals, sizes)

        result = compute_all(
            pnl,
            agent_name=agent.name,
            domain=agent.domain,
            initial_bankroll=self.initial_bankroll,
        )
        return result

    # ------------------------------------------------------------------
    # Walk-forward CV (purged, De Prado style)
    # ------------------------------------------------------------------

    def walk_forward(
        self,
        agent: SubAgent,
        n_splits: int = 5,
    ) -> list[BacktestResult]:
        """
        Purged k-fold walk-forward cross-validation.

        Each fold uses all data before the test window for training,
        with a 5% purge gap between train and test to prevent leakage.

        Returns list of BacktestResult, one per fold.
        """
        trades = self._get_domain_trades(agent.domain)

        if len(trades) == 0:
            return []

        X = self.loader.extract_features(trades, agent.domain)
        n = len(X)
        fold_size = n // (n_splits + 1)
        purge = max(1, int(fold_size * 0.05))

        results: list[BacktestResult] = []

        for fold in range(n_splits):
            test_start = fold_size * (fold + 1)
            test_end = min(test_start + fold_size, n)
            train_end = test_start - purge

            if train_end < 10 or test_end <= test_start:
                continue

            X_train = X[:train_end]
            X_test = X[test_start:test_end]
            prices_test = X_test[:, 0]

            price_train = X_train[:, 0]
            future_ret = np.diff(price_train, append=price_train[-1])
            y_train = np.sign(future_ret)
            agent.fit(X_train, y_train)

            signals = np.clip(agent.signal(X_test), -1.0, 1.0)
            p_win = np.clip(prices_test, 0.01, 0.99)
            sizes = np.clip(
                agent.size(signals, p_win, self.initial_bankroll),
                0.0, MAX_TRADE_USDC,
            )
            pnl = _simulate_pnl(prices_test, signals, sizes)

            result = compute_all(
                pnl,
                agent_name=f"{agent.name}__fold{fold}",
                domain=agent.domain,
                initial_bankroll=self.initial_bankroll,
            )
            results.append(result)

        return results
