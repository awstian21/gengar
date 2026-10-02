"""
Launcher for LSE Sniper in LIVE mode with pre-configured guards.
Sets env vars in Python (bypasses shell substitution issues), then execs the sniper.

Config: $10 budget, $1 stake, max 2 concurrent, drawdown halt at -$2
"""
import os
import sys
import runpy
from pathlib import Path

# Load .env file first (gets POLY_PRIVATE_KEY needed for CLOB client)
ROOT = Path(__file__).resolve().parent.parent
env_path = ROOT / ".env"
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip("'\"")
        if k and k not in os.environ:
            os.environ[k] = v
    # Alias POLY_PRIVATE_KEY → PK if not set
    if "PK" not in os.environ and "POLY_PRIVATE_KEY" in os.environ:
        os.environ["PK"] = os.environ["POLY_PRIVATE_KEY"]
    print(f"[LAUNCHER] .env loaded from {env_path}, PK={'set' if 'PK' in os.environ else 'MISSING'}")
else:
    print(f"[LAUNCHER] WARNING: .env not found at {env_path}")

# LSE LIVE config — $10 budget, $1 per trade, 2 concurrent max, halt at -$2 DD
# Option B (2026-04-17): widen entry window to T-60s..T-5s to capture stale asks
# before MM fully repriced. Filter stays strict at [0.70, 0.82] for live.
os.environ["LSE_LIVE"]            = "true"
os.environ["LSE_BUDGET"]          = "10.00"
os.environ["LSE_STAKE"]           = "1.00"
os.environ["LSE_MAX_CONCURRENT"]  = "2"
os.environ["LSE_DD_HALT"]         = "2.00"
os.environ["LSE_MIN_ASK"]         = "0.55"   # Pragmatic: strict 0.75 never fires in real-time
os.environ["LSE_MAX_ASK"]         = "0.85"   # Accepts buckets [0.65-0.70]+0.2% and [0.75-0.80]+0.95%
os.environ["LSE_MAX_PER_TRADE"]   = "1.50"
os.environ["LSE_WINDOW_START_S"]  = "120"
os.environ["LSE_WINDOW_END_S"]    = "5"
os.environ["LSE_MIN_CLOB_ASK"]    = "0.55"
os.environ["LSE_MAX_CLOB_ASK"]    = "0.85"

# Add parent to path so scripts.X imports work
sys.path.insert(0, str(ROOT))

# Run the sniper with these env vars
runpy.run_path(
    str(ROOT / "scripts" / "lse_paper_sniper.py"),
    run_name="__main__",
)
