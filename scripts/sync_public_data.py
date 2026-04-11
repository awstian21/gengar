#!/usr/bin/env python3
"""
sync_public_data.py - Sync live logs to public/data for Vercel static fallback.
Run this manually or let the bot's /api/sync endpoint handle it automatically.
"""
import os, shutil, json, glob

LOG_DIR = "D:/claude/polybot/logs"
PUBLIC_DATA = "D:/claude/polybot/dashboard/frontend/public/data"

def sync():
    os.makedirs(PUBLIC_DATA, exist_ok=True)
    copied = []

    # Sync engine.log (last 5000 lines only to keep it small)
    log_src = os.path.join(LOG_DIR, "engine.log")
    log_dst = os.path.join(PUBLIC_DATA, "engine.log")
    if os.path.exists(log_src):
        with open(log_src, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        with open(log_dst, "w", encoding="utf-8") as f:
            f.writelines(lines[-5000:])
        copied.append("engine.log")

    # Sync journal (combine all journals)
    entries = []
    for jf in glob.glob(os.path.join(LOG_DIR, "*.jsonl")):
        try:
            with open(jf, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            entries.append(json.loads(line))
                        except Exception:
                            pass
        except Exception:
            pass
    entries.sort(key=lambda e: e.get("ts", 0))
    with open(os.path.join(PUBLIC_DATA, "journal.jsonl"), "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e) + "\n")
    copied.append("journal.jsonl")

    # Sync auto_btc_journal (copied verbatim — separate from main journal)
    auto_btc_src = os.path.join(LOG_DIR, "auto_btc_journal.jsonl")
    auto_btc_dst = os.path.join(PUBLIC_DATA, "auto_btc_journal.jsonl")
    if os.path.exists(auto_btc_src):
        shutil.copy2(auto_btc_src, auto_btc_dst)
        copied.append("auto_btc_journal.jsonl")

    # Sync XP state
    xp_src = os.path.join(LOG_DIR, "xp_state.json")
    xp_dst = os.path.join(PUBLIC_DATA, "xp_state.json")
    if os.path.exists(xp_src):
        shutil.copy2(xp_src, xp_dst)
        copied.append("xp_state.json")

    print(f"Synced to public/data: {', '.join(copied)}")
    return copied

if __name__ == "__main__":
    sync()
