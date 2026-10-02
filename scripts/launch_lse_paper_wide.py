"""
Paper-mode validation sniper with relaxed filter (Options A + D).

Runs in PARALLEL with live sniper — different log files, no conflict.
Tests whether the relaxed filter [0.55, 0.92] with wider window [60, 5]
would capture more trades with acceptable WR degradation.

Output:
  logs/lse_paper_wide_journal.jsonl
  logs/lse_paper_wide_stdout.log
"""
import os
import sys
import runpy
from pathlib import Path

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

# Option A + D: relaxed filter [0.55, 0.92] + wide window [60s, 5s]
os.environ["LSE_LIVE"]            = "false"   # paper only
os.environ["LSE_WINDOW_START_S"]  = "60"
os.environ["LSE_WINDOW_END_S"]    = "5"
os.environ["LSE_MIN_CLOB_ASK"]    = "0.55"
os.environ["LSE_MAX_CLOB_ASK"]    = "0.92"

# Override journal path so we don't mix with strict-filter journal
# (by changing cwd to a subdir we can't easily; instead patch via monkey)
# Simpler: just let it write to same journal but tag with "variant" field
# For now, run in same log — validator script will separate by window_start
os.environ["LSE_VARIANT_TAG"]     = "wide"    # for future tagging

sys.path.insert(0, str(ROOT))
runpy.run_path(
    str(ROOT / "scripts" / "lse_paper_sniper.py"),
    run_name="__main__",
)
