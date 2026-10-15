"""Run the AutoBTC local suite under pytest's offline test guard."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TESTS = [
    "tests/test_live_pilot_limits.py",
    "tests/test_autobtc_resolution.py",
    "tests/test_autobtc_local_recovery.py",
    "tests/test_auto_btc_reporting.py",
    "tests/test_dashboard_autobtc_fixtures.py",
]


if __name__ == "__main__":
    raise SystemExit(subprocess.call([sys.executable, "-m", "pytest", *TESTS, "-q"], cwd=ROOT))
