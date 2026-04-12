"""
metrics.py — BacktestResult dataclass + metric computation functions.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

from dataclasses import dataclass, field
import numpy as np


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------

@dataclass
class BacktestResult:
    agent_name: str
    domain: str
    n_trades: int
    n_wins: int
    n_losses: int
    win_rate: float
    total_pnl: float
    avg_pnl: float
    sharpe: float
    sortino: float
    max_drawdown: float
    calmar: float
    pnl_curve: np.ndarray = field(repr=False)
    bankroll_curve: np.ndarray = field(repr=False)

    def summary_dict(self) -> dict:
        return {
            "agent": self.agent_name,
            "domain": self.domain,
            "n_trades": self.n_trades,
            "n_wins": self.n_wins,
            "n_losses": self.n_losses,
            "win_rate": round(self.win_rate, 4),
            "total_pnl": round(self.total_pnl, 4),
            "avg_pnl": round(self.avg_pnl, 6),
            "sharpe": round(self.sharpe, 4),
            "sortino": round(self.sortino, 4),
            "max_drawdown": round(self.max_drawdown, 4),
            "calmar": round(self.calmar, 4),
        }

    def print_table(self) -> None:
        d = self.summary_dict()
        width = 40
        print("=" * width)
        print(f"  Backtest: {d['agent']}  [{d['domain']}]")
        print("=" * width)
        print(f"  Trades       : {d['n_trades']}")
        print(f"  Wins / Losses: {d['n_wins']} / {d['n_losses']}")
        print(f"  Win Rate     : {d['win_rate']:.2%}")
        print(f"  Total PnL    : ${d['total_pnl']:.4f}")
        print(f"  Avg PnL/trade: ${d['avg_pnl']:.6f}")
        print(f"  Sharpe       : {d['sharpe']:.4f}")
        print(f"  Sortino      : {d['sortino']:.4f}")
        print(f"  Max Drawdown : {d['max_drawdown']:.4f}")
        print(f"  Calmar       : {d['calmar']:.4f}")
        print("=" * width)


# ---------------------------------------------------------------------------
# Pure metric functions
# ---------------------------------------------------------------------------

def sharpe_ratio(pnl_series: np.ndarray, periods_per_year: float = 252.0) -> float:
    """Annualised Sharpe assuming i.i.d. trades."""
    mu = pnl_series.mean()
    sig = pnl_series.std()
    if sig < 1e-10:
        return 0.0
    return float((mu / sig) * np.sqrt(periods_per_year))


def sortino_ratio(pnl_series: np.ndarray, periods_per_year: float = 252.0) -> float:
    """Annualised Sortino (downside deviation)."""
    mu = pnl_series.mean()
    downside = pnl_series[pnl_series < 0.0]
    if len(downside) == 0 or downside.std() < 1e-10:
        return float("inf") if mu > 0 else 0.0
    dsd = downside.std()
    return float((mu / dsd) * np.sqrt(periods_per_year))


def max_drawdown(equity_curve: np.ndarray) -> float:
    """Maximum peak-to-trough drawdown (as a positive fraction)."""
    peak = np.maximum.accumulate(equity_curve)
    dd = (peak - equity_curve) / np.maximum(peak, 1e-12)
    return float(dd.max())


def calmar_ratio(pnl_series: np.ndarray, equity_curve: np.ndarray) -> float:
    """Calmar = annualised return / max drawdown."""
    ann_return = pnl_series.mean() * 252.0
    mdd = max_drawdown(equity_curve)
    if mdd < 1e-10:
        return float("inf") if ann_return > 0 else 0.0
    return float(ann_return / mdd)


def compute_all(
    pnl_series: np.ndarray,
    agent_name: str = "unknown",
    domain: str = "UNKNOWN",
    initial_bankroll: float = 84.0,
) -> BacktestResult:
    """
    Compute all metrics from a PnL series (one value per trade).

    Parameters
    ----------
    pnl_series      : np.ndarray — per-trade PnL in USDC
    agent_name      : str
    domain          : str
    initial_bankroll: float — starting bankroll in USDC

    Returns
    -------
    BacktestResult
    """
    n = len(pnl_series)
    if n == 0:
        return BacktestResult(
            agent_name=agent_name, domain=domain,
            n_trades=0, n_wins=0, n_losses=0,
            win_rate=0.0, total_pnl=0.0, avg_pnl=0.0,
            sharpe=0.0, sortino=0.0, max_drawdown=0.0, calmar=0.0,
            pnl_curve=np.array([]),
            bankroll_curve=np.array([initial_bankroll]),
        )

    n_wins = int((pnl_series > 0).sum())
    n_losses = int((pnl_series < 0).sum())
    equity_curve = initial_bankroll + np.cumsum(pnl_series)

    return BacktestResult(
        agent_name=agent_name,
        domain=domain,
        n_trades=n,
        n_wins=n_wins,
        n_losses=n_losses,
        win_rate=n_wins / n,
        total_pnl=float(pnl_series.sum()),
        avg_pnl=float(pnl_series.mean()),
        sharpe=sharpe_ratio(pnl_series),
        sortino=sortino_ratio(pnl_series),
        max_drawdown=max_drawdown(equity_curve),
        calmar=calmar_ratio(pnl_series, equity_curve),
        pnl_curve=pnl_series.copy(),
        bankroll_curve=equity_curve,
    )
