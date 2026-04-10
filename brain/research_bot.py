"""
Research Bot — Academic paper & market research discovery for GENGAR.

Searches the web for recent academic papers, articles, and blog posts
relevant to GENGAR's trading strategies. Ingests findings into the
brain/papers/ directory and updates brain/knowledge.json.

This bot runs as part of the self-improve audit skill (Phase 0) or
can be invoked standalone:

    python brain/research_bot.py              # auto-search all topics
    python brain/research_bot.py --topic "prediction markets"
    python brain/research_bot.py --status     # show what's already ingested
    python brain/research_bot.py --report     # generate research summary

Design principles:
  - ADDITIVE ONLY: never deletes existing knowledge
  - DETERMINISTIC: same search returns same results (dedup by title hash)
  - OFFLINE-SAFE: if web search fails, proceeds with existing knowledge
  - UTF-8 SAFE: handles Windows encoding correctly
"""

import sys
import io
import json
import hashlib
import re
import time
import argparse
import urllib.request
import urllib.parse
import urllib.error
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

# Force UTF-8 on Windows
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ─── Paths ────────────────────────────────────────────────────────────────────

BASE_DIR       = Path(__file__).parent
PAPERS_DIR     = BASE_DIR / "papers"
KNOWLEDGE_FILE = BASE_DIR / "knowledge.json"
SEARCH_LOG     = BASE_DIR / "research_log.jsonl"
REPORT_FILE    = BASE_DIR / "research_report.txt"

PAPERS_DIR.mkdir(exist_ok=True)

# ─── Search topics relevant to GENGAR strategies ─────────────────────────────

SEARCH_TOPICS = [
    # Core — prediction markets
    {
        "id": "pred_markets",
        "label": "Prediction Markets",
        "queries": [
            "prediction market microstructure pricing 2025 2026",
            "Polymarket Kalshi prediction market arbitrage",
            "prediction market efficiency information aggregation",
        ],
        "relevance": "Core venue — GENGAR trades on Polymarket",
    },
    # Sports betting quantitative
    {
        "id": "sports_quant",
        "label": "Sports Betting Models",
        "queries": [
            "quantitative sports betting models win probability",
            "soccer football over under prediction model machine learning",
            "sports betting Kelly criterion bankroll management",
        ],
        "relevance": "copy_trader sports — primary revenue source",
    },
    # Crypto microstructure
    {
        "id": "crypto_micro",
        "label": "Crypto Microstructure",
        "queries": [
            "cryptocurrency price discovery arbitrage CEX DEX 2025 2026",
            "Bitcoin oracle latency frontrunning MEV",
            "crypto market making high frequency trading",
        ],
        "relevance": "latency_arb, auto_btc, haunter — crypto strategies",
    },
    # Kelly & bankroll
    {
        "id": "kelly_bankroll",
        "label": "Kelly Criterion",
        "queries": [
            "fractional Kelly criterion optimal betting size",
            "Kelly criterion prediction markets portfolio",
            "bankroll management drawdown risk gambling",
        ],
        "relevance": "kelly_engine — sizing every trade",
    },
    # Behavioral finance
    {
        "id": "behavioral",
        "label": "Behavioral Finance in Betting",
        "queries": [
            "behavioral bias prediction markets favorite longshot",
            "wisdom of crowds prediction market calibration",
            "overconfidence bias sports betting crypto",
        ],
        "relevance": "Edge discovery — exploiting systematic biases",
    },
    # Orderbook & market making
    {
        "id": "orderbook",
        "label": "Orderbook Dynamics",
        "queries": [
            "limit order book dynamics price impact",
            "market making strategy spread capture",
            "orderbook imbalance trading signal",
        ],
        "relevance": "whale_detector, arb_scanner — reading the book",
    },
    # Latency arb
    {
        "id": "latency_arb",
        "label": "Latency Arbitrage",
        "queries": [
            "latency arbitrage fragmented markets",
            "stale quote arbitrage high frequency",
            "cross-exchange arbitrage cryptocurrency",
        ],
        "relevance": "latency_arb — core arb strategy",
    },
]


# ─── arXiv API search ────────────────────────────────────────────────────────

def search_arxiv(query: str, max_results: int = 5) -> list[dict]:
    """Search arXiv API for papers matching query."""
    results = []
    try:
        encoded = urllib.parse.quote(query)
        url = (
            f"http://export.arxiv.org/api/query?"
            f"search_query=all:{encoded}&start=0&max_results={max_results}"
            f"&sortBy=submittedDate&sortOrder=descending"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "GENGAR-ResearchBot/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read().decode("utf-8")

        # Simple XML parsing without external deps
        entries = data.split("<entry>")[1:]  # skip header
        for entry in entries:
            title = _xml_text(entry, "title").strip().replace("\n", " ")
            summary = _xml_text(entry, "summary").strip().replace("\n", " ")[:500]
            published = _xml_text(entry, "published")[:10]
            arxiv_id = _xml_text(entry, "id").split("/abs/")[-1]
            authors_raw = entry.split("<author>")
            authors = []
            for a in authors_raw[1:4]:  # max 3 authors
                name = _xml_text(a, "name")
                if name:
                    authors.append(name)

            if title:
                results.append({
                    "title": title,
                    "summary": summary,
                    "date": published,
                    "source": "arxiv",
                    "id": arxiv_id,
                    "authors": authors,
                    "url": f"https://arxiv.org/abs/{arxiv_id}",
                })
    except Exception as e:
        print(f"  [WARN] arXiv search failed for '{query[:40]}': {e}")
    return results


def _xml_text(xml: str, tag: str) -> str:
    """Extract text between <tag> and </tag>."""
    pattern = f"<{tag}[^>]*>(.*?)</{tag}>"
    m = re.search(pattern, xml, re.DOTALL)
    return m.group(1).strip() if m else ""


# ─── Deduplication ────────────────────────────────────────────────────────────

def _paper_hash(title: str) -> str:
    """Deterministic hash for dedup."""
    normalized = re.sub(r"\s+", " ", title.lower().strip())
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def _already_ingested(title: str) -> bool:
    """Check if a paper with this title is already in brain/papers/."""
    h = _paper_hash(title)
    # Check search log
    if SEARCH_LOG.exists():
        with open(SEARCH_LOG, encoding="utf-8", errors="replace") as f:
            for line in f:
                if h in line:
                    return True
    # Check existing paper files by hash prefix in name
    for p in PAPERS_DIR.glob("*.txt"):
        if h in p.stem:
            return True
    return False


# ─── Paper ingestion ─────────────────────────────────────────────────────────

def ingest_finding(finding: dict, topic: dict) -> Optional[str]:
    """Save a research finding to brain/papers/ and log it."""
    title = finding["title"]
    if _already_ingested(title):
        return None

    h = _paper_hash(title)
    safe_name = re.sub(r"[^\w\s-]", "", title[:60]).strip().replace(" ", "_")
    filename = f"{safe_name}_{h}.txt"
    filepath = PAPERS_DIR / filename

    content = f"""RESEARCH FINDING
================
Title: {title}
Source: {finding.get('source', 'web')}
Date: {finding.get('date', 'unknown')}
Authors: {', '.join(finding.get('authors', ['unknown']))}
URL: {finding.get('url', 'N/A')}
Topic: {topic['label']}
Relevance to GENGAR: {topic['relevance']}
Ingested: {datetime.now(timezone.utc).isoformat()}

ABSTRACT / SUMMARY
-------------------
{finding.get('summary', 'No summary available.')}

KEY INSIGHTS FOR GENGAR
-----------------------
(To be analyzed by StrategyBrain on next run)

RAW QUERY: {finding.get('query', 'N/A')}
"""
    filepath.write_text(content, encoding="utf-8")

    # Log the ingestion
    log_entry = {
        "ts": time.time(),
        "hash": h,
        "title": title,
        "source": finding.get("source"),
        "topic_id": topic["id"],
        "file": filename,
    }
    with open(SEARCH_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")

    return filename


# ─── Knowledge.json updater ──────────────────────────────────────────────────

def update_knowledge_research_feed(new_papers: list[dict]) -> None:
    """Add research_feed section to knowledge.json (additive only)."""
    if not new_papers:
        return

    knowledge = {}
    if KNOWLEDGE_FILE.exists():
        try:
            with open(KNOWLEDGE_FILE, encoding="utf-8") as f:
                knowledge = json.load(f)
        except (json.JSONDecodeError, IOError):
            knowledge = {}

    # Initialize research_feed if not present
    if "research_feed" not in knowledge:
        knowledge["research_feed"] = {
            "last_search": None,
            "total_papers": 0,
            "papers_by_topic": {},
            "recent_findings": [],
        }

    feed = knowledge["research_feed"]
    feed["last_search"] = datetime.now(timezone.utc).isoformat()

    for p in new_papers:
        topic_id = p.get("topic_id", "unknown")
        feed["papers_by_topic"][topic_id] = feed["papers_by_topic"].get(topic_id, 0) + 1
        feed["total_papers"] = feed.get("total_papers", 0) + 1

    # Keep last 20 recent findings (title + date + topic)
    for p in new_papers:
        feed["recent_findings"].append({
            "title": p["title"][:80],
            "date": p.get("date", "unknown"),
            "topic": p.get("topic_id"),
            "ingested_at": datetime.now(timezone.utc).isoformat(),
        })
    feed["recent_findings"] = feed["recent_findings"][-20:]

    # Write back
    with open(KNOWLEDGE_FILE, "w", encoding="utf-8") as f:
        json.dump(knowledge, f, indent=2, ensure_ascii=False)


# ─── Main search loop ────────────────────────────────────────────────────────

def run_search(topics: Optional[list[str]] = None, max_per_query: int = 3) -> dict:
    """Run searches across all (or filtered) topics. Returns summary."""
    summary = {
        "searched_at": datetime.now(timezone.utc).isoformat(),
        "topics_searched": 0,
        "queries_run": 0,
        "papers_found": 0,
        "papers_new": 0,
        "papers_skipped_dup": 0,
        "new_papers": [],
        "errors": [],
    }

    for topic in SEARCH_TOPICS:
        if topics and topic["id"] not in topics:
            continue

        summary["topics_searched"] += 1
        print(f"\n{'='*60}")
        print(f"  TOPIC: {topic['label']}")
        print(f"  Relevance: {topic['relevance']}")
        print(f"{'='*60}")

        for query in topic["queries"]:
            summary["queries_run"] += 1
            print(f"\n  Searching: '{query[:50]}...'")

            results = search_arxiv(query, max_results=max_per_query)
            print(f"  Found: {len(results)} results")

            for r in results:
                summary["papers_found"] += 1
                r["query"] = query
                r["topic_id"] = topic["id"]

                if _already_ingested(r["title"]):
                    summary["papers_skipped_dup"] += 1
                    print(f"    [SKIP] Already ingested: {r['title'][:50]}")
                    continue

                filename = ingest_finding(r, topic)
                if filename:
                    summary["papers_new"] += 1
                    summary["new_papers"].append({
                        "title": r["title"],
                        "file": filename,
                        "topic_id": topic["id"],
                        "date": r.get("date"),
                    })
                    print(f"    [NEW] Ingested: {r['title'][:50]}")

            # Rate limit between queries
            time.sleep(1.0)

    # Update knowledge.json with new findings
    if summary["new_papers"]:
        update_knowledge_research_feed(summary["new_papers"])
        print(f"\n  Updated knowledge.json with {len(summary['new_papers'])} new papers")

    return summary


# ─── Status report ────────────────────────────────────────────────────────────

def show_status() -> None:
    """Show current research library status."""
    print(f"\n{'='*60}")
    print(f"  GENGAR RESEARCH LIBRARY STATUS")
    print(f"{'='*60}\n")

    # Count papers
    papers = list(PAPERS_DIR.glob("*.txt"))
    print(f"  Papers ingested: {len(papers)}")

    # Count by topic (from search log)
    topic_counts: dict[str, int] = {}
    if SEARCH_LOG.exists():
        with open(SEARCH_LOG, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                    tid = entry.get("topic_id", "unknown")
                    topic_counts[tid] = topic_counts.get(tid, 0) + 1
                except json.JSONDecodeError:
                    continue

    if topic_counts:
        print(f"\n  By topic:")
        for tid, count in sorted(topic_counts.items(), key=lambda x: -x[1]):
            label = next((t["label"] for t in SEARCH_TOPICS if t["id"] == tid), tid)
            print(f"    {label}: {count}")

    # Knowledge.json research feed
    if KNOWLEDGE_FILE.exists():
        try:
            with open(KNOWLEDGE_FILE, encoding="utf-8") as f:
                k = json.load(f)
            feed = k.get("research_feed", {})
            last = feed.get("last_search", "never")
            total = feed.get("total_papers", 0)
            print(f"\n  Last search: {last}")
            print(f"  Total indexed in knowledge: {total}")

            recent = feed.get("recent_findings", [])
            if recent:
                print(f"\n  Last 5 findings:")
                for r in recent[-5:]:
                    print(f"    [{r.get('date', '?')}] {r['title'][:55]}")
        except (json.JSONDecodeError, IOError):
            pass

    print()


# ─── Report generation ────────────────────────────────────────────────────────

def generate_report() -> str:
    """Generate a research summary report for the self-improve skill."""
    lines = []
    lines.append("GENGAR RESEARCH REPORT")
    lines.append(f"Generated: {datetime.now(timezone.utc).isoformat()}")
    lines.append("=" * 60)

    papers = list(PAPERS_DIR.glob("*.txt"))
    lines.append(f"\nTotal papers: {len(papers)}")

    # Group by topic from search log
    by_topic: dict[str, list[dict]] = {}
    if SEARCH_LOG.exists():
        with open(SEARCH_LOG, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                    tid = entry.get("topic_id", "unknown")
                    if tid not in by_topic:
                        by_topic[tid] = []
                    by_topic[tid].append(entry)
                except json.JSONDecodeError:
                    continue

    for topic in SEARCH_TOPICS:
        tid = topic["id"]
        entries = by_topic.get(tid, [])
        lines.append(f"\n--- {topic['label']} ({len(entries)} papers) ---")
        lines.append(f"Relevance: {topic['relevance']}")
        for e in entries[-5:]:  # last 5 per topic
            lines.append(f"  [{e.get('ts', 0):.0f}] {e.get('title', '?')[:60]}")

    report = "\n".join(lines)

    REPORT_FILE.write_text(report, encoding="utf-8")
    print(f"\nReport written to {REPORT_FILE}")
    return report


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="GENGAR Research Bot")
    parser.add_argument("--auto", action="store_true",
                        help="Auto-search all topics (used by self-improve skill)")
    parser.add_argument("--topic", type=str, default=None,
                        help="Search specific topic ID (e.g. 'pred_markets')")
    parser.add_argument("--status", action="store_true",
                        help="Show current research library status")
    parser.add_argument("--report", action="store_true",
                        help="Generate research summary report")
    parser.add_argument("--max-per-query", type=int, default=3,
                        help="Max results per search query (default: 3)")

    args = parser.parse_args()

    if args.status:
        show_status()
        return

    if args.report:
        generate_report()
        return

    # Search mode
    topics_filter = [args.topic] if args.topic else None

    print(f"\n{'='*60}")
    print(f"  GENGAR RESEARCH BOT")
    print(f"  Searching for academic papers & market research...")
    print(f"{'='*60}")

    summary = run_search(topics=topics_filter, max_per_query=args.max_per_query)

    print(f"\n{'='*60}")
    print(f"  SEARCH COMPLETE")
    print(f"  Topics searched: {summary['topics_searched']}")
    print(f"  Queries run: {summary['queries_run']}")
    print(f"  Papers found: {summary['papers_found']}")
    print(f"  New papers ingested: {summary['papers_new']}")
    print(f"  Duplicates skipped: {summary['papers_skipped_dup']}")
    if summary["errors"]:
        print(f"  Errors: {len(summary['errors'])}")
    print(f"{'='*60}")

    if summary["papers_new"] > 0:
        print(f"\n  New papers ingested:")
        for p in summary["new_papers"]:
            print(f"    [{p.get('date', '?')}] {p['title'][:55]}")
        print(f"\n  Run 'python brain/strategy_brain.py' to analyze new papers")
    else:
        print(f"\n  No new papers found (all already ingested)")


if __name__ == "__main__":
    main()
