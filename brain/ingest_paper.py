"""
Convenience wrapper to ingest a PDF or TXT research paper into StrategyBrain.

Usage:
    python brain/ingest_paper.py path/to/paper.pdf
    python brain/ingest_paper.py path/to/notes.txt

Equivalent to:
    python brain/strategy_brain.py --ingest path/to/paper.pdf
"""

import sys
import io
from pathlib import Path

# Force UTF-8 on Windows
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Ensure brain module is importable
brain_dir = Path(__file__).parent
if str(brain_dir) not in sys.path:
    sys.path.insert(0, str(brain_dir))

from strategy_brain import StrategyBrain, BASE_DIR


def main():
    if len(sys.argv) < 2:
        print("Usage: python brain/ingest_paper.py <path/to/paper.pdf|.txt>")
        print("")
        print("Supported formats:")
        print("  .pdf  — Extracts text using pdfplumber/pypdf (must be installed)")
        print("  .txt  — Reads directly")
        print("")
        print("After ingesting, run full analysis:")
        print("  python brain/strategy_brain.py")
        sys.exit(1)

    file_path = sys.argv[1]
    path = Path(file_path)

    print(f"\n{'='*60}")
    print(f"  INGEST PAPER: {path.name}")
    print(f"{'='*60}")

    if not path.exists():
        print(f"[ERROR] File not found: {file_path}")
        sys.exit(1)

    brain = StrategyBrain(base_dir=BASE_DIR)
    brain.ingest_paper_cmd(file_path)

    print(f"\nDone. Run full analysis:")
    print(f"  python brain/strategy_brain.py")


if __name__ == "__main__":
    main()
