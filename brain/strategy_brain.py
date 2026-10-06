"""
StrategyBrain — isolated second-brain for the Polymarket trading system.
Runs completely separately from the live engine. No engine imports.

Usage:
    python brain/strategy_brain.py                    # full analysis + update memory
    python brain/strategy_brain.py --ingest paper.pdf # ingest a new PDF/TXT paper
    python brain/strategy_brain.py --report           # generate report only (no memory write)
    python brain/strategy_brain.py --status           # quick status

Reads (never writes to engine files):
    - D:/claude/polybot/logs/journal.jsonl            (read-only)
    - D:/claude/polybot/logs/engine.log               (read-only)
    - D:/claude/polybot/logs/engine_restart.log       (read-only)
    - D:/claude/polybot/research/strategy_discovery_report.txt (read-only)

Writes (only to brain/ folder):
    - D:/claude/polybot/brain/knowledge.json
    - D:/claude/polybot/brain/episodes.jsonl
    - D:/claude/polybot/brain/rules.json
    - D:/claude/polybot/brain/report.txt
"""

import sys
import io
import json
import re
import argparse
import math
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict, Counter

# Force UTF-8 output on Windows
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ─── Paths ────────────────────────────────────────────────────────────────────

POLYBOT_DIR    = Path(__file__).resolve().parents[1]
BASE_DIR       = POLYBOT_DIR / "brain"

KNOWLEDGE_FILE = BASE_DIR / "knowledge.json"
EPISODES_FILE  = BASE_DIR / "episodes.jsonl"
RULES_FILE     = BASE_DIR / "rules.json"
REPORT_FILE    = BASE_DIR / "report.txt"
PAPERS_DIR     = BASE_DIR / "papers"

JOURNAL_FILE   = POLYBOT_DIR / "logs/journal.jsonl"
ENGINE_LOG     = POLYBOT_DIR / "logs/engine.log"
RESTART_LOG    = POLYBOT_DIR / "logs/engine_restart.log"
DISCOVERY_TXT  = POLYBOT_DIR / "research/strategy_discovery_report.txt"

# ─── Price bucket helpers ──────────────────────────────────────────────────────

PRICE_BUCKETS = [
    (0.40, 0.45, "0.40-0.45"),
    (0.45, 0.50, "0.45-0.50"),
    (0.50, 0.55, "0.50-0.55"),
    (0.55, 0.60, "0.55-0.60"),
    (0.60, 0.65, "0.60-0.65"),
    (0.65, 0.70, "0.65-0.70"),
    (0.70, 0.80, "0.70-0.80"),
    (0.80, 0.93, "0.80-0.93"),
]

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def bucket_for(price: float) -> str:
    for lo, hi, label in PRICE_BUCKETS:
        if lo <= price < hi:
            return label
    return "other"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def day_of_week(ts: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%A")


def hour_utc(ts: float) -> int:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, tz=timezone.utc).hour


# ─── Market type classifier ───────────────────────────────────────────────────

def classify_market(title: str, market_type: str) -> str:
    t = title.lower()
    if market_type and market_type not in ("sports", "other", ""):
        return market_type
    draw_kw = ["draw", "empate", "both teams to score", "bts", "o/u", "over/under"]
    win_kw  = ["will ", "win on", "win?"]
    crypto_kw = ["bitcoin", "btc", "ethereum", "eth", "crypto", "price of"]
    if any(k in t for k in crypto_kw):
        return "crypto"
    if any(k in t for k in draw_kw):
        return "sports_prop"   # BTS / O/U / draw bets
    if any(k in t for k in win_kw):
        return "sports_win"
    if "draw" in t:
        return "sports_draw"
    return market_type or "other"


def is_draw_market(title: str) -> bool:
    t = title.lower()
    return "draw" in t or "empate" in t


# ─── Journal analysis ─────────────────────────────────────────────────────────

def analyze_journal(journal_path: Path) -> dict:
    """Parse journal.jsonl and extract patterns."""
    if not journal_path.exists():
        return {"error": "journal not found", "trades": [], "n": 0}

    trades = []
    with open(journal_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                t = json.loads(line)
                trades.append(t)
            except json.JSONDecodeError:
                continue

    if not trades:
        return {"error": "empty journal", "trades": [], "n": 0}

    n = len(trades)
    wins = [t for t in trades if t.get("won")]
    losses = [t for t in trades if not t.get("won")]
    total_pnl = sum(t.get("pnl", 0) for t in trades)
    total_wagered = sum(t.get("size_usdc", 0) for t in trades)
    wr = len(wins) / n if n else 0

    # WR by price bucket
    bucket_stats = defaultdict(lambda: {"wins": 0, "total": 0, "pnl": 0.0})
    for t in trades:
        b = bucket_for(t.get("entry_price", 0))
        bucket_stats[b]["total"] += 1
        bucket_stats[b]["pnl"] += t.get("pnl", 0)
        if t.get("won"):
            bucket_stats[b]["wins"] += 1

    wr_by_bucket = {}
    for b, s in bucket_stats.items():
        wr_by_bucket[b] = {
            "wr": round(s["wins"] / s["total"], 3) if s["total"] else 0,
            "n": s["total"],
            "pnl": round(s["pnl"], 2),
        }

    # WR by market type
    type_stats = defaultdict(lambda: {"wins": 0, "total": 0, "pnl": 0.0})
    for t in trades:
        mtype = classify_market(t.get("title", ""), t.get("market_type", ""))
        type_stats[mtype]["total"] += 1
        type_stats[mtype]["pnl"] += t.get("pnl", 0)
        if t.get("won"):
            type_stats[mtype]["wins"] += 1

    wr_by_type = {}
    for mtype, s in type_stats.items():
        wr_by_type[mtype] = {
            "wr": round(s["wins"] / s["total"], 3) if s["total"] else 0,
            "n": s["total"],
            "pnl": round(s["pnl"], 2),
        }

    # WR by leader
    leader_stats = defaultdict(lambda: {"wins": 0, "total": 0, "pnl": 0.0})
    for t in trades:
        leader = t.get("leader", "unknown")
        leader_stats[leader]["total"] += 1
        leader_stats[leader]["pnl"] += t.get("pnl", 0)
        if t.get("won"):
            leader_stats[leader]["wins"] += 1

    wr_by_leader = {}
    for leader, s in leader_stats.items():
        wr_by_leader[leader] = {
            "wr": round(s["wins"] / s["total"], 3) if s["total"] else 0,
            "n": s["total"],
            "pnl": round(s["pnl"], 2),
        }

    # WR by day of week
    day_stats = defaultdict(lambda: {"wins": 0, "total": 0, "pnl": 0.0})
    for t in trades:
        ts = t.get("ts", 0)
        if ts:
            d = day_of_week(ts)
            day_stats[d]["total"] += 1
            day_stats[d]["pnl"] += t.get("pnl", 0)
            if t.get("won"):
                day_stats[d]["wins"] += 1

    wr_by_day = {}
    for d, s in day_stats.items():
        wr_by_day[d] = {
            "wr": round(s["wins"] / s["total"], 3) if s["total"] else 0,
            "n": s["total"],
            "pnl": round(s["pnl"], 2),
        }

    # Worst losses
    worst = sorted(trades, key=lambda t: t.get("pnl", 0))[:5]

    # Draw market analysis
    draw_trades = [t for t in trades if is_draw_market(t.get("title", ""))]
    draw_wins = [t for t in draw_trades if t.get("won")]
    draw_wr = len(draw_wins) / len(draw_trades) if draw_trades else None

    # High price losses (>= 0.68)
    high_price_losses = [
        t for t in losses
        if t.get("entry_price", 0) >= 0.68 and is_draw_market(t.get("title", ""))
    ]

    return {
        "n": n,
        "wins": len(wins),
        "losses": len(losses),
        "wr": round(wr, 3),
        "total_pnl": round(total_pnl, 2),
        "total_wagered": round(total_wagered, 2),
        "avg_entry_price": round(sum(t.get("entry_price", 0) for t in trades) / n, 3),
        "wr_by_bucket": wr_by_bucket,
        "wr_by_type": wr_by_type,
        "wr_by_leader": wr_by_leader,
        "wr_by_day": wr_by_day,
        "worst_trades": [
            {
                "title": t.get("title", "")[:60],
                "pnl": t.get("pnl", 0),
                "entry_price": t.get("entry_price", 0),
                "leader": t.get("leader", "?"),
            }
            for t in worst
        ],
        "draw_trades_n": len(draw_trades),
        "draw_wr": round(draw_wr, 3) if draw_wr is not None else None,
        "high_price_draw_losses": len(high_price_losses),
        "trades": trades,
    }


# ─── Log analysis ─────────────────────────────────────────────────────────────

def analyze_log_errors(log_path: Path) -> list:
    """Parse engine log for errors, skips, and trading blockers."""
    if not log_path.exists():
        return [{"issue": "engine log not found", "count": 1}]

    skip_reasons = Counter()
    error_types = Counter()
    stale_cache_count = 0
    warning_count = 0

    with open(log_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if "SKIP precio" in line:
                # Extract reason
                m = re.search(r"SKIP precio líder ([\d.]+) fuera de \[.*?\] (\w+)", line)
                if m:
                    skip_reasons[f"price_filter ({m.group(2)})"] += 1
                else:
                    skip_reasons["price_filter"] += 1
            elif "SKIP stale_cache" in line:
                stale_cache_count += 1
            elif "ERROR" in line.upper():
                # Grab the bracketed module name
                m = re.search(r"\[(\w+)\].*?ERROR", line)
                key = m.group(1) if m else "UNKNOWN"
                error_types[f"ERROR [{key}]"] += 1
            elif "WARNING" in line.upper() or "WARNING" in line:
                warning_count += 1

    issues = []
    for reason, count in skip_reasons.most_common(10):
        issues.append({"issue": f"SKIP: {reason}", "count": count, "severity": "info"})
    if stale_cache_count:
        issues.append({"issue": "SKIP: stale_cache", "count": stale_cache_count, "severity": "warning"})
    for err, count in error_types.most_common():
        issues.append({"issue": err, "count": count, "severity": "error"})
    if warning_count:
        issues.append({"issue": f"Total WARNING lines", "count": warning_count, "severity": "warning"})

    # Check MemoryAgent warning
    memory_agent_missing = False
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            content = f.read()
            if "MemoryAgent no disponible" in content:
                memory_agent_missing = True
    except Exception:
        pass
    if memory_agent_missing:
        issues.append({"issue": "MemoryAgent module missing (engine.modules.memory_agent)", "count": 1, "severity": "warning"})

    return issues


# ─── Bayesian calibration update ─────────────────────────────────────────────

def update_calibrations(knowledge: dict, journal_analysis: dict) -> dict:
    """Bayesian update of p_win calibrations using journal observations."""
    calibrations = knowledge.get("calibrations", {})
    pw = calibrations.get("p_win_by_price", {})

    wr_by_bucket = journal_analysis.get("wr_by_bucket", {})

    for bucket_label, jdata in wr_by_bucket.items():
        j_n = jdata["n"]
        j_wr = jdata["wr"]
        if j_n < 2:
            continue  # too few to update

        if bucket_label in pw:
            prior = pw[bucket_label]
            p_n = prior.get("n", 0)
            p_wr = prior.get("p_win", j_wr)
            # Weighted average (parquet prior + journal obs)
            combined_n = p_n + j_n
            combined_wr = (p_n * p_wr + j_n * j_wr) / combined_n if combined_n else j_wr
            # Confidence: more data = higher confidence, capped at 0.95
            conf = min(0.95, 0.5 + 0.45 * math.log10(max(combined_n, 10)) / 6)
            pw[bucket_label] = {
                "p_win": round(combined_wr, 4),
                "n": combined_n,
                "source": "parquet+journal",
                "confidence": round(conf, 2),
                "journal_n": j_n,
                "journal_wr": round(j_wr, 3),
            }
        else:
            # New bucket — journal only
            conf = min(0.7, 0.3 + 0.1 * j_n)
            pw[bucket_label] = {
                "p_win": round(j_wr, 4),
                "n": j_n,
                "source": "journal_only",
                "confidence": round(conf, 2),
                "journal_n": j_n,
                "journal_wr": round(j_wr, 3),
            }

    calibrations["p_win_by_price"] = pw
    return calibrations


# ─── Episodes ─────────────────────────────────────────────────────────────────

def build_episodes(trades: list, existing_tokens: set) -> list:
    """Convert raw journal trades into episode records."""
    episodes = []
    for t in trades:
        token_id = t.get("token_id", "")
        if token_id in existing_tokens:
            continue  # already stored
        title = t.get("title", "")
        entry = t.get("entry_price", 0)
        won = t.get("won", False)
        ts = t.get("ts", 0)

        # Auto-generate brain note
        note_parts = []
        if is_draw_market(title) and entry >= 0.68 and not won:
            note_parts.append("HIGH-PRICE DRAW LOSS: tail-flip risk, matches anti-pattern")
        if is_draw_market(title) and entry < 0.60 and won:
            note_parts.append("Draw win at low price - favorable entry")
        if entry < 0.50 and won:
            note_parts.append(f"Win below 0.50 ({entry:.2f}) - check if pre-match or mispriced")
        if t.get("pnl", 0) < -5:
            note_parts.append(f"Large loss ${t.get('pnl', 0):.2f}")
        if t.get("leader", "") == "swisstony":
            note_parts.append("swisstony signal")

        ep = {
            "ts": ts,
            "token_id": token_id,
            "leader": t.get("leader", "unknown"),
            "market": title[:80],
            "market_type": classify_market(title, t.get("market_type", "")),
            "is_draw": is_draw_market(title),
            "entry_price": round(entry, 4),
            "exit_price": round(t.get("exit_price", 0), 4),
            "size_usdc": round(t.get("size_usdc", 0), 4),
            "pnl": round(t.get("pnl", 0), 2),
            "won": won,
            "day_of_week": day_of_week(ts) if ts else None,
            "hour_utc": hour_utc(ts) if ts else None,
            "price_bucket": bucket_for(entry),
            "brain_note": "; ".join(note_parts) if note_parts else "",
        }
        episodes.append(ep)
    return episodes


def load_existing_episodes() -> tuple:
    """Returns (list_of_episodes, set_of_token_ids)."""
    episodes = []
    token_ids = set()
    if EPISODES_FILE.exists():
        with open(EPISODES_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ep = json.loads(line)
                    episodes.append(ep)
                    if ep.get("token_id"):
                        token_ids.add(ep["token_id"])
                except json.JSONDecodeError:
                    continue
    return episodes, token_ids


def save_new_episodes(new_episodes: list) -> int:
    """Append new episodes to episodes.jsonl. Returns count added."""
    if not new_episodes:
        return 0
    with open(EPISODES_FILE, "a", encoding="utf-8") as f:
        for ep in new_episodes:
            f.write(json.dumps(ep, ensure_ascii=False) + "\n")
    return len(new_episodes)


# ─── Rules generation ─────────────────────────────────────────────────────────

def generate_rules(knowledge: dict, journal_analysis: dict) -> dict:
    """Generate calibrated rules.json for potential engine integration."""
    calibrations = knowledge.get("calibrations", {})
    anti_patterns = knowledge.get("anti_patterns", [])
    patterns = knowledge.get("patterns", [])

    # Build recommended filters from knowledge + journal
    recommended_filters = []

    # Price filter from parquet data
    pw = calibrations.get("p_win_by_price", {})
    # Find the min price bucket with WR >= 0.55
    min_price_for_55wr = None
    for lo, hi, label in PRICE_BUCKETS:
        if label in pw and pw[label].get("p_win", 0) >= 0.55:
            min_price_for_55wr = lo
            break

    if min_price_for_55wr is not None:
        recommended_filters.append({
            "name": "min_price_55wr",
            "value": min_price_for_55wr,
            "description": f"Minimum price where parquet WR >= 55%",
            "basis": "parquet calibration",
            "confidence": pw.get(bucket_for(min_price_for_55wr), {}).get("confidence", 0.5),
        })

    # Draw max price from anti-patterns
    draw_ap = next((ap for ap in anti_patterns if "draw" in ap.get("name", "")), None)
    if draw_ap:
        recommended_filters.append({
            "name": "draw_max_price",
            "value": 0.68,
            "description": "Max price for draw markets (tail-flip risk above 0.68)",
            "basis": "episode memory + anti-pattern",
            "confidence": 1.0,
        })

    # Kelly adjustments
    kelly_adjustments = {
        "sports_draw_high_price": 0.0,   # Never bet draws at price > 0.68
        "sports_prop": 0.8,               # O/U and BTS: slight discount
    }

    # Sunday premium from calibrations
    day_calib = calibrations.get("p_win_by_day", {})
    sun_0_55_60 = day_calib.get("Sunday", {}).get("0.55-0.60")
    if sun_0_55_60 and sun_0_55_60 > 0.65:
        kelly_adjustments["sunday_premium_0.55-0.60"] = round(sun_0_55_60 / 0.579, 3)

    sat_calib = day_calib.get("Saturday", {}).get("0.55-0.60")
    if sat_calib and sat_calib < 0.63:
        kelly_adjustments["saturday_discount_0.55-0.60"] = round(sat_calib / 0.579, 3)

    # Warning patterns (from anti_patterns)
    warning_patterns = [
        {
            "name": ap.get("name"),
            "rule": ap.get("rule"),
            "reason": ap.get("reason"),
            "severity": "block",
        }
        for ap in anti_patterns
    ]

    # Monitoring patterns (status=monitoring or PROMISING)
    monitoring_patterns = [
        {
            "id": p.get("id"),
            "name": p.get("name"),
            "rule": p.get("rule"),
            "wr": p.get("wr"),
            "edge": p.get("edge"),
            "n": p.get("n"),
            "verdict": p.get("verdict"),
        }
        for p in patterns
        if p.get("status") == "monitoring" or p.get("verdict") in ("PROMISING", "NEEDS_MORE_DATA")
    ]

    # Journal summary for rules context
    journal_wr = journal_analysis.get("wr", 0)
    journal_n = journal_analysis.get("n", 0)

    return {
        "generated_at": now_iso(),
        "source_version": knowledge.get("version", 1),
        "journal_summary": {
            "n_trades": journal_n,
            "win_rate": journal_wr,
            "total_pnl": journal_analysis.get("total_pnl", 0),
        },
        "p_win_calibrations": pw,
        "recommended_filters": recommended_filters,
        "kelly_adjustments": kelly_adjustments,
        "warning_patterns": warning_patterns,
        "monitoring_patterns": monitoring_patterns,
        "note": "This file is generated by StrategyBrain. Review before integrating into engine.",
    }


# ─── PDF / TXT ingestion ──────────────────────────────────────────────────────

def try_extract_pdf_text(pdf_path: Path) -> str | None:
    """Try pdfplumber, then pypdf, then PyPDF2. Returns text or None."""
    try:
        import pdfplumber
        with pdfplumber.open(str(pdf_path)) as pdf:
            pages = [p.extract_text() or "" for p in pdf.pages]
        return "\n".join(pages)
    except ImportError:
        pass
    try:
        import pypdf
        reader = pypdf.PdfReader(str(pdf_path))
        return "\n".join(p.extract_text() or "" for p in reader.pages)
    except ImportError:
        pass
    try:
        import PyPDF2
        with open(pdf_path, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            return "\n".join(p.extract_text() or "" for p in reader.pages)
    except ImportError:
        pass
    return None


def extract_paper_claims(text: str, filename: str) -> dict:
    """Scan text for trading-relevant claims."""
    text_lower = text.lower()
    claims = []

    # Kelly criterion mentions
    kelly_matches = [
        m.start() for m in re.finditer(r"kelly", text_lower)
    ]
    for pos in kelly_matches[:3]:
        snippet = text[max(0, pos - 20): pos + 120].replace("\n", " ").strip()
        claims.append({"type": "kelly", "snippet": snippet[:200]})

    # Win rate mentions with numbers
    wr_matches = re.findall(r"win\s+rate[^\d]*(\d+\.?\d*)\s*%", text_lower)
    for wr in wr_matches[:5]:
        claims.append({"type": "win_rate_mentioned", "value": float(wr)})

    # Edge / alpha mentions
    edge_matches = re.findall(
        r"(?:edge|alpha|excess\s+return)[^\d]*(\d+\.?\d*)\s*%", text_lower
    )
    for e in edge_matches[:3]:
        claims.append({"type": "edge_mentioned", "value": float(e)})

    # Market efficiency
    if "efficient market" in text_lower or "market efficiency" in text_lower:
        claims.append({"type": "market_efficiency", "snippet": "Paper discusses market efficiency"})

    # Prediction market specific
    if "prediction market" in text_lower or "polymarket" in text_lower:
        claims.append({"type": "prediction_market_paper", "snippet": "Paper is about prediction markets"})

    # Risk management
    risk_matches = re.findall(r"(?:max drawdown|stop.loss|risk.of.ruin)[^\d]*(\d+\.?\d*)\s*%", text_lower)
    for r in risk_matches[:3]:
        claims.append({"type": "risk_management", "value": float(r)})

    return {
        "filename": filename,
        "ingested_at": now_iso(),
        "text_length": len(text),
        "claims": claims,
        "summary": f"{len(claims)} claims extracted from {len(text)} chars",
    }


def ingest_paper(file_path: str, knowledge: dict) -> dict:
    """Extract insights from a PDF or TXT research paper."""
    path = Path(file_path)
    if not path.exists():
        print(f"  [ERROR] File not found: {file_path}")
        return knowledge

    suffix = path.suffix.lower()
    text = None

    if suffix in {".txt", ".md"}:
        text = path.read_text(encoding="utf-8", errors="replace")
    elif suffix == ".pdf":
        text = try_extract_pdf_text(path)
        if text is None:
            print(f"  [WARN] No PDF library available (pdfplumber / pypdf / PyPDF2).")
            print(f"         Please install one: pip install pdfplumber")
            print(f"         Or convert to .txt and re-ingest.")
            return knowledge
    else:
        print(f"  [ERROR] Unsupported file type: {suffix}. Use .pdf or .txt")
        return knowledge

    print(f"  Extracted {len(text):,} characters from {path.name}")
    insights = extract_paper_claims(text, path.name)

    # Copy to papers/ directory for archiving
    dest = PAPERS_DIR / path.name
    if not dest.exists():
        dest.write_text(text, encoding="utf-8")
        print(f"  Archived to {dest}")

    # Store in knowledge
    paper_insights = knowledge.get("paper_insights", [])
    # Check if already ingested
    existing = [p for p in paper_insights if p.get("filename") == path.name]
    if existing:
        print(f"  [WARN] {path.name} already ingested — updating.")
        paper_insights = [p for p in paper_insights if p.get("filename") != path.name]

    paper_insights.append(insights)
    knowledge["paper_insights"] = paper_insights

    print(f"  Insights found:")
    for c in insights["claims"]:
        if c["type"] == "kelly":
            print(f"    [Kelly] ...{c['snippet'][:80]}...")
        elif c["type"] == "win_rate_mentioned":
            print(f"    [WinRate] {c['value']}% mentioned")
        elif c["type"] == "edge_mentioned":
            print(f"    [Edge] {c['value']}% mentioned")
        elif c["type"] == "prediction_market_paper":
            print(f"    [PredMkt] Prediction market paper confirmed")
        elif c["type"] == "risk_management":
            print(f"    [Risk] {c['value']}% risk metric mentioned")
        else:
            print(f"    [{c['type']}] {c.get('snippet', c.get('value', ''))}")

    return knowledge


# ─── Report generation ────────────────────────────────────────────────────────

def generate_report(
    knowledge: dict,
    journal_analysis: dict,
    log_issues: list,
    rules: dict,
    new_episodes_count: int = 0,
) -> str:
    lines = []
    sep = "=" * 70
    thin = "-" * 70

    def section(title):
        lines.append("")
        lines.append(sep)
        lines.append(f"  {title}")
        lines.append(sep)

    def sub(title):
        lines.append(f"\n  {thin}")
        lines.append(f"  {title}")
        lines.append(f"  {thin}")

    lines.append(sep)
    lines.append("  STRATEGY BRAIN REPORT")
    lines.append(f"  Generated: {now_iso()}")
    lines.append(f"  Brain version: {knowledge.get('version', 1)}")
    lines.append(f"  Last updated: {knowledge.get('last_updated', 'never')}")
    lines.append(sep)

    # 1. System health
    section("1. SYSTEM HEALTH")
    n = journal_analysis.get("n", 0)
    wr = journal_analysis.get("wr", 0)
    pnl = journal_analysis.get("total_pnl", 0)
    wagered = journal_analysis.get("total_wagered", 0)
    avg_price = journal_analysis.get("avg_entry_price", 0)
    lines.append(f"  Trades:        {n}")
    lines.append(f"  Win Rate:      {wr:.1%}")
    lines.append(f"  Total PnL:     ${pnl:.2f}")
    lines.append(f"  Total Wagered: ${wagered:.2f}")
    lines.append(f"  Avg Entry:     {avg_price:.3f}")
    lines.append(f"  ROI:           {pnl/wagered*100:.1f}%" if wagered else "  ROI:           N/A")
    lines.append(f"  New episodes:  {new_episodes_count} added this run")

    if journal_analysis.get("error"):
        lines.append(f"  [ERROR] {journal_analysis['error']}")

    # WR by price bucket
    sub("Win Rate by Price Bucket (journal)")
    wr_bucket = journal_analysis.get("wr_by_bucket", {})
    if wr_bucket:
        for lo, hi, label in PRICE_BUCKETS:
            if label in wr_bucket:
                d = wr_bucket[label]
                bar = "#" * int(d["wr"] * 20)
                lines.append(f"  [{label}]  WR={d['wr']:.1%}  n={d['n']}  PnL=${d['pnl']:+.2f}  {bar}")
    else:
        lines.append("  No bucket data yet.")

    # WR by market type
    sub("Win Rate by Market Type (journal)")
    wr_type = journal_analysis.get("wr_by_type", {})
    for mtype, d in sorted(wr_type.items(), key=lambda x: -x[1]["wr"]):
        bar = "#" * int(d["wr"] * 20)
        lines.append(f"  {mtype:<20}  WR={d['wr']:.1%}  n={d['n']}  PnL=${d['pnl']:+.2f}  {bar}")

    # WR by leader
    sub("Win Rate by Leader (journal)")
    wr_leader = journal_analysis.get("wr_by_leader", {})
    for leader, d in sorted(wr_leader.items(), key=lambda x: -x[1]["pnl"]):
        lines.append(f"  {leader:<20}  WR={d['wr']:.1%}  n={d['n']}  PnL=${d['pnl']:+.2f}")

    # WR by day
    sub("Win Rate by Day of Week (journal)")
    wr_day = journal_analysis.get("wr_by_day", {})
    for d in DAYS:
        if d in wr_day:
            dd = wr_day[d]
            lines.append(f"  {d:<12}  WR={dd['wr']:.1%}  n={dd['n']}  PnL=${dd['pnl']:+.2f}")

    # Worst trades
    sub("Worst Trades")
    for wt in journal_analysis.get("worst_trades", []):
        lines.append(f"  {wt['pnl']:+.2f}  [{wt['leader']}]  @{wt['entry_price']:.2f}  {wt['title']}")

    # 2. Engine log issues
    section("2. ENGINE LOG ISSUES")
    if log_issues:
        for issue in log_issues:
            sev = issue.get("severity", "info").upper()
            lines.append(f"  [{sev}]  {issue['issue']}  (count={issue['count']})")
    else:
        lines.append("  No issues detected.")

    # 3. What the brain knows
    section("3. BRAIN MEMORY")

    sub("Calibrations (p_win by price)")
    pw = knowledge.get("calibrations", {}).get("p_win_by_price", {})
    if pw:
        for lo, hi, label in PRICE_BUCKETS:
            if label in pw:
                d = pw[label]
                lines.append(
                    f"  [{label}]  p_win={d.get('p_win', 0):.3f}  "
                    f"n={d.get('n', 0):,}  "
                    f"source={d.get('source', '?')}  "
                    f"conf={d.get('confidence', 0):.2f}"
                )
    else:
        lines.append("  No calibrations stored.")

    sub("Active Patterns")
    patterns = knowledge.get("patterns", [])
    if patterns:
        for p in patterns:
            lines.append(
                f"  [{p.get('id', '?')}] {p.get('name', '?')}  "
                f"WR={p.get('wr', 0):.1%}  edge={p.get('edge', 0):+.3f}  "
                f"n={p.get('n', 0):,}  verdict={p.get('verdict', '?')}"
            )
    else:
        lines.append("  No patterns stored.")

    sub("Anti-Patterns (things to avoid)")
    anti = knowledge.get("anti_patterns", [])
    if anti:
        for ap in anti:
            lines.append(f"  [BLOCK]  {ap.get('name', '?')}")
            lines.append(f"           Rule: {ap.get('rule', '?')}")
            lines.append(f"           Why:  {ap.get('reason', '?')}")
    else:
        lines.append("  No anti-patterns stored.")

    sub("Paper Insights")
    paper_insights = knowledge.get("paper_insights", [])
    if paper_insights:
        for pi in paper_insights:
            lines.append(f"  Paper: {pi.get('filename', '?')}  ({pi.get('summary', '')})")
            for c in pi.get("claims", [])[:5]:
                lines.append(f"    [{c['type']}] {c.get('snippet', c.get('value', ''))[:100]}")
    else:
        lines.append("  No papers ingested yet.")
        lines.append("  Tip: python brain/strategy_brain.py --ingest paper.pdf")

    sub("Lessons Learned")
    lessons = knowledge.get("lessons_learned", [])
    if lessons:
        for l in lessons:
            lines.append(f"  [{l.get('date', '?')}] {l.get('lesson', '?')}")
    else:
        lines.append("  No lessons stored yet.")

    # 4. Recommended parameter changes
    section("4. RECOMMENDED PARAMETER CHANGES")
    filters = rules.get("recommended_filters", [])
    if filters:
        for f in filters:
            lines.append(f"  {f['name']:<30} = {f['value']}  (conf={f['confidence']:.2f})")
            lines.append(f"  {'':30}   basis: {f['basis']}")
    else:
        lines.append("  No parameter recommendations yet.")

    sub("Kelly Adjustments")
    kelly = rules.get("kelly_adjustments", {})
    for k, v in kelly.items():
        lines.append(f"  {k:<35} x{v}")

    # 5. Red flags
    section("5. RED FLAGS")
    red_flags = []

    # Draw markets at high price
    if journal_analysis.get("high_price_draw_losses", 0) > 0:
        red_flags.append(
            f"Draw markets at price >= 0.68: {journal_analysis['high_price_draw_losses']} losses "
            f"(anti-pattern active)"
        )

    # Overall WR below 60%
    if 0 < wr < 0.60:
        red_flags.append(f"Journal WR {wr:.1%} is below 60% target — monitor closely")

    # Negative total PnL
    if pnl < 0:
        red_flags.append(f"Negative total PnL: ${pnl:.2f} — review sizing and filters")

    # MemoryAgent missing
    memory_warn = any("MemoryAgent" in i.get("issue", "") for i in log_issues)
    if memory_warn:
        red_flags.append("MemoryAgent module missing in engine — engine.modules.memory_agent not found")

    # Draw trades WR
    draw_wr = journal_analysis.get("draw_wr")
    draw_n = journal_analysis.get("draw_trades_n", 0)
    if draw_n >= 3 and draw_wr is not None and draw_wr < 0.40:
        red_flags.append(f"Draw market WR is {draw_wr:.1%} ({draw_n} trades) — severely underperforming")

    if red_flags:
        for rf in red_flags:
            lines.append(f"  [!] {rf}")
    else:
        lines.append("  No critical red flags.")

    # 6. Next steps
    section("6. NEXT STEPS")
    next_steps = []

    if n < 50:
        next_steps.append(f"Collect more journal trades (currently {n}, target 50+) for statistical significance")
    if not paper_insights:
        next_steps.append("Ingest research papers: python brain/strategy_brain.py --ingest paper.pdf")

    # Check if draw filter is in engine
    draw_ap = next((ap for ap in anti if "draw" in ap.get("name", "")), None)
    if draw_ap:
        next_steps.append("Verify draw_max_price filter is active in engine (check engine config)")

    # Patterns needing more data
    needs_more = [p for p in patterns if p.get("verdict") == "NEEDS_MORE_DATA"]
    if needs_more:
        next_steps.append(
            f"{len(needs_more)} pattern(s) need more journal data: "
            + ", ".join(p.get("id", "?") for p in needs_more)
        )

    next_steps.append("Run brain weekly after accumulating new journal trades")
    next_steps.append("Cross-reference p_win calibrations with actual journal outcomes per bucket")

    for i, ns in enumerate(next_steps, 1):
        lines.append(f"  {i}. {ns}")

    lines.append("")
    lines.append(sep)
    lines.append("  END OF REPORT")
    lines.append(sep)

    return "\n".join(lines)


# ─── Knowledge load / save ────────────────────────────────────────────────────

def load_knowledge() -> dict:
    if KNOWLEDGE_FILE.exists():
        with open(KNOWLEDGE_FILE, encoding="utf-8") as f:
            return json.load(f)
    # Return empty structure if not found
    return {
        "version": 1,
        "last_updated": now_iso(),
        "calibrations": {"p_win_by_price": {}, "p_win_by_day": {}},
        "patterns": [],
        "paper_insights": [],
        "anti_patterns": [],
        "lessons_learned": [],
    }


def save_knowledge(knowledge: dict) -> None:
    knowledge["last_updated"] = now_iso()
    with open(KNOWLEDGE_FILE, "w", encoding="utf-8") as f:
        json.dump(knowledge, f, indent=2, ensure_ascii=False)


def save_rules(rules: dict) -> None:
    with open(RULES_FILE, "w", encoding="utf-8") as f:
        json.dump(rules, f, indent=2, ensure_ascii=False)


def save_report(report: str) -> None:
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(report)


# ─── StrategyBrain class ──────────────────────────────────────────────────────

class StrategyBrain:
    def __init__(self, base_dir: Path = BASE_DIR):
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)
        (self.base_dir / "papers").mkdir(exist_ok=True)

    def run_full_analysis(self) -> None:
        print("\n" + "=" * 70)
        print("  STRATEGY BRAIN — Full Analysis")
        print("=" * 70)

        # Load knowledge
        print("\n[1/6] Loading knowledge memory...")
        knowledge = load_knowledge()
        print(f"  Patterns: {len(knowledge.get('patterns', []))}")
        print(f"  Anti-patterns: {len(knowledge.get('anti_patterns', []))}")
        print(f"  Papers: {len(knowledge.get('paper_insights', []))}")

        # Analyze journal
        print("\n[2/6] Analyzing journal...")
        ja = analyze_journal(JOURNAL_FILE)
        if ja.get("error"):
            print(f"  [WARN] {ja['error']}")
        else:
            print(f"  {ja['n']} trades | WR={ja['wr']:.1%} | PnL=${ja['total_pnl']:.2f}")

        # Build episodes
        print("\n[3/6] Updating episode memory...")
        existing_eps, existing_tokens = load_existing_episodes()
        new_eps = build_episodes(ja.get("trades", []), existing_tokens)
        added = save_new_episodes(new_eps)
        total_eps = len(existing_eps) + added
        print(f"  {added} new episodes added | {total_eps} total in memory")

        # Update calibrations
        print("\n[4/6] Updating calibrations...")
        updated_calibrations = update_calibrations(knowledge, ja)
        knowledge["calibrations"] = updated_calibrations
        pw = updated_calibrations.get("p_win_by_price", {})
        for lo, hi, label in PRICE_BUCKETS:
            if label in pw:
                d = pw[label]
                print(f"  [{label}] p_win={d.get('p_win', 0):.3f}  n={d.get('n', 0):,}  src={d.get('source', '?')}")

        # Analyze engine logs
        print("\n[5/6] Analyzing engine logs...")
        log_issues = analyze_log_errors(ENGINE_LOG)
        if log_issues:
            for issue in log_issues[:5]:
                sev = issue.get("severity", "info").upper()
                print(f"  [{sev}] {issue['issue']} (x{issue['count']})")

        # Generate rules
        print("\n[6/6] Generating rules and report...")
        rules = generate_rules(knowledge, ja)
        report = generate_report(knowledge, ja, log_issues, rules, new_eps_count := added)

        # Save everything
        save_knowledge(knowledge)
        save_rules(rules)
        save_report(report)

        print(f"\n  Saved: {KNOWLEDGE_FILE}")
        print(f"  Saved: {RULES_FILE}")
        print(f"  Saved: {REPORT_FILE}")
        print(f"  Saved: {EPISODES_FILE} (+{added})")

        # Print the full report
        print("\n" + report)

    def ingest_paper_cmd(self, file_path: str) -> None:
        print(f"\n[INGEST] {file_path}")
        knowledge = load_knowledge()
        knowledge = ingest_paper(file_path, knowledge)
        save_knowledge(knowledge)
        print(f"  Knowledge updated: {KNOWLEDGE_FILE}")

    def report_only(self) -> None:
        knowledge = load_knowledge()
        ja = analyze_journal(JOURNAL_FILE)
        log_issues = analyze_log_errors(ENGINE_LOG)
        rules = generate_rules(knowledge, ja)
        report = generate_report(knowledge, ja, log_issues, rules)
        save_report(report)
        print(report)

    def quick_status(self) -> None:
        knowledge = load_knowledge()
        ja = analyze_journal(JOURNAL_FILE)
        existing_eps, _ = load_existing_episodes()
        print("\n" + "=" * 50)
        print("  STRATEGY BRAIN — Quick Status")
        print("=" * 50)
        print(f"  Knowledge last updated: {knowledge.get('last_updated', 'never')}")
        print(f"  Patterns:              {len(knowledge.get('patterns', []))}")
        print(f"  Anti-patterns:         {len(knowledge.get('anti_patterns', []))}")
        print(f"  Papers ingested:       {len(knowledge.get('paper_insights', []))}")
        print(f"  Episodes in memory:    {len(existing_eps)}")
        print(f"  Journal trades:        {ja.get('n', 0)}")
        print(f"  Journal WR:            {ja.get('wr', 0):.1%}")
        print(f"  Journal PnL:           ${ja.get('total_pnl', 0):.2f}")
        print(f"  Draw WR:               {ja.get('draw_wr', 'N/A')}")
        print("=" * 50)


# ─── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="StrategyBrain — Polymarket trading second-brain"
    )
    parser.add_argument("--ingest", metavar="FILE", help="PDF or TXT paper to ingest")
    parser.add_argument("--report", action="store_true", help="Generate report only (no memory write)")
    parser.add_argument("--status", action="store_true", help="Quick status summary")
    args = parser.parse_args()

    brain = StrategyBrain(base_dir=BASE_DIR)

    if args.ingest:
        brain.ingest_paper_cmd(args.ingest)
    elif args.report:
        brain.report_only()
    elif args.status:
        brain.quick_status()
    else:
        brain.run_full_analysis()
