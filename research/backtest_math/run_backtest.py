"""
run_backtest.py — CLI entry point.

Usage:
    python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou
    python run_backtest.py --domain SPORTS --agent sports_gaussian_kelly
    python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou --walk-forward
    python run_backtest.py --list-agents
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import argparse
import csv
from pathlib import Path

# Ensure package importable from research/ or research/backtest_math/
_here = Path(__file__).resolve().parent
_research = _here.parent
if str(_research) not in sys.path:
    sys.path.insert(0, str(_research))

from backtest_math import (
    ParquetDataLoader,
    BacktestEngine,
    AGENT_REGISTRY,
)
import backtest_math.agents  # noqa: F401 — triggers registration


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Polymarket Backtesting Engine",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python run_backtest.py --domain CRYPTO --agent crypto_momentum_ou\n"
            "  python run_backtest.py --domain SPORTS --agent sports_gaussian_kelly\n"
            "  python run_backtest.py --list-agents\n"
        ),
    )
    p.add_argument("--domain", choices=["CRYPTO", "SPORTS"], default="CRYPTO")
    p.add_argument("--agent", default="crypto_momentum_ou",
                   help="Agent name (from registry). Use --list-agents to see options.")
    p.add_argument("--bankroll", type=float, default=84.0,
                   help="Starting bankroll in USDC (default: 84.0)")
    p.add_argument("--train-ratio", type=float, default=0.7,
                   help="Fraction of data used for training (default: 0.7)")
    p.add_argument("--walk-forward", action="store_true",
                   help="Run walk-forward CV instead of single split")
    p.add_argument("--n-splits", type=int, default=5,
                   help="Number of walk-forward folds (default: 5)")
    p.add_argument("--limit", type=int, default=None,
                   help="Max rows to load (for quick smoke tests)")
    p.add_argument("--save-csv", type=str, default=None,
                   help="Save PnL curve to this CSV path")
    p.add_argument("--list-agents", action="store_true",
                   help="Print available agents and exit")
    return p.parse_args()


def list_agents() -> None:
    print("\nRegistered agents:")
    print("-" * 40)
    for name, cls in AGENT_REGISTRY.items():
        inst = cls()
        print(f"  {name:<35} domain={cls.domain}  v={cls.version}")
        print(f"    features: {cls.required_features}")
    print()


def save_pnl_csv(pnl_curve, path: str, agent_name: str) -> None:
    p = Path(path)
    with p.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["trade_index", "pnl_usdc", "cumulative_pnl"])
        cum = 0.0
        for i, v in enumerate(pnl_curve):
            cum += float(v)
            writer.writerow([i, round(float(v), 6), round(cum, 6)])
    print(f"PnL curve saved to: {p.resolve()}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    args = parse_args()

    if args.list_agents:
        list_agents()
        return

    # Resolve agent
    if args.agent not in AGENT_REGISTRY:
        print(f"ERROR: agent {args.agent!r} not found.")
        list_agents()
        sys.exit(1)

    AgentClass = AGENT_REGISTRY[args.agent]
    agent = AgentClass()

    if agent.domain != args.domain:
        print(
            f"WARNING: agent domain={agent.domain!r} != --domain={args.domain!r}. "
            f"Using agent's domain: {agent.domain!r}"
        )

    print(f"\nLoading data for domain={agent.domain!r} ...")
    loader = ParquetDataLoader()
    engine = BacktestEngine(loader, initial_bankroll=args.bankroll)

    if args.walk_forward:
        print(f"Running walk-forward CV ({args.n_splits} folds) ...")
        results = engine.walk_forward(agent, n_splits=args.n_splits)

        if not results:
            print("No results returned (no data for domain?).")
            return

        print(f"\nWalk-forward results ({len(results)} folds):\n")
        for r in results:
            r.print_table()
            print()

        # Aggregate stats
        import numpy as np
        sharpes = [r.sharpe for r in results]
        pnls = [r.total_pnl for r in results]
        print(f"Aggregate Sharpe: mean={float(np.mean(sharpes)):.4f}  std={float(np.std(sharpes)):.4f}")
        print(f"Aggregate PnL:    mean=${float(np.mean(pnls)):.4f}  total=${float(sum(pnls)):.4f}")

        if args.save_csv:
            import numpy as np
            all_pnl = np.concatenate([r.pnl_curve for r in results])
            save_pnl_csv(all_pnl, args.save_csv, agent.name)

    else:
        print(f"Running single backtest (train_ratio={args.train_ratio}) ...")
        result = engine.run(agent, train_ratio=args.train_ratio)
        result.print_table()

        if args.save_csv:
            save_pnl_csv(result.pnl_curve, args.save_csv, agent.name)


if __name__ == "__main__":
    main()
