"""Inspect the shape of one wallet's data to design the analysis."""
import json
from pathlib import Path

RAW = Path("D:/claude/polybot/research/_raw")
w = RAW / "gengar_top1"

closed = json.loads((w/"closed.json").read_text())
print("CLOSED SAMPLE (1):")
print(json.dumps(closed[0], indent=2)[:2000])

acts = json.loads((w/"activity.json").read_text())
print(f"\nACTIVITY total {len(acts)} sample keys:")
print(json.dumps(acts[0], indent=2)[:1500])
print("\nUnique 'type' values:", sorted({a.get("type") for a in acts}))
print("\nUnique 'side' values:", sorted({a.get("side") for a in acts if a.get("side")}))
