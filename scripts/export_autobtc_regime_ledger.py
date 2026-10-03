"""Copy AutoBTC journal events into an append-only Obsidian regime ledger.

No network, credentials, trading calls, or strategy changes. Each source event
is copied once with a content hash, making reruns safe after restarts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


DEFAULT_SOURCE = Path("logs/auto_btc_journal_live_pilot.jsonl")
DEFAULT_LEDGER = Path(r"C:\Obsidian\GengarVault\80_ops\autobtc_regime_ledger.jsonl")


def event_hash(event: dict) -> str:
    canonical = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_hashes(path: Path) -> set[str]:
    if not path.exists():
        return set()
    hashes = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            hashes.add(json.loads(line)["source_hash"])
        except (json.JSONDecodeError, KeyError):
            continue
    return hashes


def export(source: Path, ledger: Path) -> tuple[int, int]:
    if not source.exists():
        return 0, 0
    existing = load_hashes(ledger)
    copied = skipped = 0
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as out:
        for line in source.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            digest = event_hash(event)
            if digest in existing:
                skipped += 1
                continue
            record = {"source": "autobtc_journal", "source_hash": digest, **event}
            out.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            existing.add(digest)
            copied += 1
    return copied, skipped


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    args = parser.parse_args()
    copied, skipped = export(args.source, args.ledger)
    print(json.dumps({"copied": copied, "skipped": skipped, "ledger": str(args.ledger)}))


if __name__ == "__main__":
    main()
