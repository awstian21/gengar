"""
GENGAR Terminal Dashboard — Cyberpunk Hacker Edition
Polymarket Trading Bot live dashboard using Rich.
Run: python dashboard/gengar_terminal.py
"""

import asyncio
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

# Force UTF-8 on Windows stdout
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from rich.align import Align
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.progress_bar import ProgressBar

try:
    import websockets
    HAS_WS = True
except ImportError:
    HAS_WS = False

# ── Paths ─────────────────────────────────────────────────────
JOURNAL_PATH = Path("D:/claude/polybot/logs/journal.jsonl")
ENGINE_LOG   = Path("D:/claude/polybot/logs/engine.log")
WS_URL       = "ws://localhost:8000/ws/stream"

# ── Colour palette ────────────────────────────────────────────
GREEN  = "#00FF41"
RED    = "#FF0040"
CYAN   = "#00BFFF"
GOLD   = "#FFD700"
DIM    = "#555555"
WHITE  = "#E0E0E0"
PURPLE = "#BF5FFF"

# ── Agent name mapping ────────────────────────────────────────
COPY_LEADERS = {"swisstony", "newleader", "wallet2", "bonereader", "unknown"}
AGENT_MAP = {
    "swisstony":  "CopyTrader",
    "newleader":  "CopyTrader",
    "wallet2":    "CopyTrader",
    "bonereader": "CopyTrader",
    "unknown":    "CopyTrader",
    "AUTO_BTC":   "AutoBTC",
    "ARB":        "ArbScanner",
    "LAT_ARB":    "LatencyArb",
    "WHALE":      "WhaleDetector",
    "ELITE":      "EliteCopyTrader",
    "WEEKLY":     "WeeklyCrypto",
}
AGENT_DISPLAY = [
    "CopyTrader",
    "AutoBTC",
    "ArbScanner",
    "LatencyArb",
    "WhaleDetector",
    "EliteCopyTrader",
    "WeeklyCrypto",
]

# ── Killstreak labels ─────────────────────────────────────────
def killstreak_label(ks: int) -> str:
    if ks >= 10:
        return "GODLIKE [gold1]👑[/gold1]"
    if ks >= 5:
        return "RAMPAGE [red]💀[/red]"
    if ks >= 4:
        return "ULTRA KILL [bold yellow]⚡[/bold yellow]"
    if ks >= 3:
        return "TRIPLE KILL [red]🔥🔥[/red]"
    if ks >= 2:
        return "DOUBLE KILL [red]🔥[/red]"
    return ""


# ── ASCII header art ──────────────────────────────────────────
GENGAR_ART = [
    " ██████╗ ███████╗███╗   ██╗ ██████╗  █████╗ ██████╗ ",
    "██╔════╝ ██╔════╝████╗  ██║██╔════╝ ██╔══██╗██╔══██╗",
    "██║  ███╗█████╗  ██╔██╗ ██║██║  ███╗███████║██████╔╝",
    "██║   ██║██╔══╝  ██║╚██╗██║██║   ██║██╔══██║██╔══██╗",
    "╚██████╔╝███████╗██║ ╚████║╚██████╔╝██║  ██║██║  ██║",
    " ╚═════╝ ╚══════╝╚═╝  ╚═══╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝",
]


# ─────────────────────────────────────────────────────────────
class GENGARTerminal:
    def __init__(self):
        self.console = Console(markup=True, highlight=False)
        self.running = True
        self._compact = False

        # Live heartbeat state
        self.state = {
            "balance":      0.0,
            "pnl_session":  0.0,
            "wins":         0,
            "losses":       0,
            "kill_streak":  0,
            "kills_today":  0,
            "daily_pnl":    0.0,
            "daily_goal":   5.0,
            "best_trade":   {"title": "—", "pnl": 0.0},
            "mode":         "SIMULACION",
            "open_count":   0,
            "ts":           time.time(),
        }

        # Execution radar feed (last 15)
        self.execution_log: list[dict] = []

        # Open positions dict
        self.positions: dict = {}

        # Journal
        self.journal_entries: list[dict] = []

        # Agent XP: agent_name → {"xp": int, "wins": int, "losses": int, "pnl": float}
        self.agent_stats: dict = defaultdict(lambda: {"xp": 0, "wins": 0, "losses": 0, "pnl": 0.0, "signals": 0})

        # Session stats by market_type
        self.market_stats: dict = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": 0.0})

        # Engine log tail
        self.log_lines: list[str] = []

        # WS connection status
        self.ws_connected = False
        self.rpc_ms       = 0
        self._last_refresh = 0.0

    # ── Journal loading ───────────────────────────────────────
    def load_journal(self):
        if not JOURNAL_PATH.exists():
            return
        entries = []
        with open(JOURNAL_PATH, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        self.journal_entries = entries
        self._compute_stats_from_journal()

    def _compute_stats_from_journal(self):
        agent_stats  = defaultdict(lambda: {"xp": 0, "wins": 0, "losses": 0, "pnl": 0.0, "signals": 0})
        market_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": 0.0})

        # Track consecutive wins per agent for streak XP
        agent_streak: dict[str, int] = defaultdict(int)

        for e in self.journal_entries:
            leader      = e.get("leader", "unknown")
            agent_name  = AGENT_MAP.get(leader, "CopyTrader")
            market_type = e.get("market_type", "other")
            pnl         = float(e.get("pnl", 0))
            won         = e.get("won", pnl > 0)
            size        = float(e.get("size_usdc", 0))

            # XP calculation
            if won:
                xp = 20
                if pnl > 5:
                    xp = 50
                streak = agent_streak[agent_name] + 1
                agent_streak[agent_name] = streak
                xp += max(0, (streak - 1)) * 10
                agent_stats[agent_name]["wins"]   += 1
                market_stats[market_type]["wins"] += 1
            else:
                xp = -5
                agent_streak[agent_name] = 0
                agent_stats[agent_name]["losses"]   += 1
                market_stats[market_type]["losses"] += 1

            agent_stats[agent_name]["xp"]  = max(0, agent_stats[agent_name]["xp"] + xp)
            agent_stats[agent_name]["pnl"] += pnl
            market_stats[market_type]["pnl"] += pnl

        self.agent_stats  = agent_stats
        self.market_stats = market_stats

    # ── Engine log tailer ─────────────────────────────────────
    def _tail_engine_log(self, n: int = 8) -> list[str]:
        if not ENGINE_LOG.exists():
            return []
        try:
            with open(ENGINE_LOG, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            return [l.rstrip() for l in lines[-n:]]
        except Exception:
            return []

    # ── Helpers ───────────────────────────────────────────────
    @staticmethod
    def _xp_to_level(xp: int) -> tuple[int, int, int]:
        """Returns (level, xp_in_level, xp_needed_for_next)."""
        level  = (xp // 100) + 1
        in_lvl = xp % 100
        needed = 100
        return level, in_lvl, needed

    @staticmethod
    def _xp_bar(xp_in: int, needed: int, width: int = 10) -> str:
        filled = int(xp_in / needed * width)
        empty  = width - filled
        return "[" + "█" * filled + "░" * empty + "]"

    @staticmethod
    def _pnl_color(v: float) -> str:
        return GREEN if v >= 0 else RED

    @staticmethod
    def _fmt_pnl(v: float) -> str:
        sign = "+" if v >= 0 else ""
        return f"{sign}${v:.2f}"

    @staticmethod
    def _win_rate(w: int, l: int) -> float:
        t = w + l
        return (w / t * 100) if t > 0 else 0.0

    def _now_utc(self) -> str:
        return datetime.now(timezone.utc).strftime("%H:%M:%S")

    # ── PANEL: Header ─────────────────────────────────────────
    def make_header(self) -> Panel:
        s = self.state
        mode_color  = GREEN  if s["mode"] == "LIVE" else GOLD
        mode_label  = f"[bold {mode_color}]{s['mode']}[/bold {mode_color}]"
        balance_str = f"[bold {GREEN}]${s['balance']:.2f} USDC[/bold {GREEN}]"

        art = Text()
        for i, line in enumerate(GENGAR_ART):
            if i < 4:
                art.append(line + "\n", style=f"bold {GREEN}")
            else:
                art.append(line + "\n", style=f"bold {DIM}")

        # Side annotations on lines 2-4
        annotations = [
            "",
            "",
            f"  // POLYBOT",
            f"  v3.0 {mode_label}",
            f"  {balance_str}",
            "",
        ]
        # Rebuild with side text
        art2 = Text()
        for i, line in enumerate(GENGAR_ART):
            col = f"bold {GREEN}" if i < 4 else f"bold {DIM}"
            ann = annotations[i] if i < len(annotations) else ""
            art2.append(line, style=col)
            if ann:
                art2.append(ann)
            art2.append("\n")

        # Progress bar row
        goal  = max(s["daily_goal"], 0.01)
        pct   = min(s["daily_pnl"] / goal, 1.0)
        bars  = int(pct * 20)
        empty = 20 - bars
        bar_str  = f"[{GREEN}][$[/][bold {CYAN}]{'█' * bars}[/][{DIM}]{'░' * empty}[/][{GREEN}]][/]"
        pct_str  = f"[{GOLD}]{int(pct * 100)}%[/] TO GOAL"
        utc_str  = f"[{CYAN}]UTC {self._now_utc()}[/]"
        rpc_str  = f"[{GREEN}]RPC: [bold]✓ ALCHEMY {self.rpc_ms}ms[/bold][/]"
        ws_icon  = f"[{GREEN}]WS: ●[/]" if self.ws_connected else f"[{RED}]WS: ○[/]"

        status_row = Text.from_markup(
            f" {bar_str} {pct_str}  │  {utc_str}  │  {rpc_str}  │  {ws_icon}"
        )

        content = Text()
        for seg in art2._spans:
            pass
        # Use Align to centre the art
        combined = Text()
        for i, line in enumerate(GENGAR_ART):
            col = f"bold {GREEN}" if i < 4 else f"bold {DIM}"
            ann = annotations[i] if i < len(annotations) else ""
            combined.append(line, style=col)
            if ann:
                if i == 3:
                    combined.append(f"  // POLYBOT  v3.0 ", style=WHITE)
                    combined.append(f"{s['mode']}", style=f"bold {mode_color}")
                elif i == 4:
                    combined.append(f"  ", style=WHITE)
                    combined.append(f"${s['balance']:.2f} USDC", style=f"bold {GREEN}")
            combined.append("\n")
        combined.append("\n")
        combined.append_text(status_row)

        return Panel(
            combined,
            border_style=GREEN,
            style=f"on #000000",
            padding=(0, 1),
        )

    # ── PANEL: Execution Radar ────────────────────────────────
    def make_radar(self) -> Panel:
        lines = Text()
        lines.append(f"{'━' * 36}\n", style=DIM)

        if not self.execution_log:
            lines.append("  awaiting signals...\n", style=DIM)
        else:
            for entry in self.execution_log[-12:]:
                action   = entry.get("action_type", "[INFO]")
                pnl      = entry.get("pnl_usdc", 0.0)
                market   = entry.get("market_name", "")[:34]
                severity = entry.get("severity", "info")
                message  = entry.get("message", "")[:50]
                ts_raw   = entry.get("timestamp", time.time())
                t_str    = datetime.fromtimestamp(ts_raw, tz=timezone.utc).strftime("%H:%M")

                if severity == "success":
                    action_col = GREEN
                    icon       = "✓"
                elif severity == "error":
                    action_col = RED
                    icon       = "✗"
                elif severity == "signal":
                    action_col = CYAN
                    icon       = "⚡"
                elif severity == "muted":
                    action_col = DIM
                    icon       = "→"
                else:
                    action_col = WHITE
                    icon       = "·"

                pnl_str   = self._fmt_pnl(pnl) if pnl != 0 else ""
                pnl_color = self._pnl_color(pnl) if pnl != 0 else WHITE

                lines.append(f" [{t_str}] ", style=DIM)
                lines.append(f"{icon} ", style=f"bold {action_col}")
                lines.append(f"{action} ", style=f"bold {action_col}")
                if pnl_str:
                    lines.append(f"{pnl_str}\n", style=f"bold {pnl_color}")
                else:
                    lines.append("\n")

                if market:
                    lines.append(f"   {market}\n", style=WHITE)
                if message and message != market:
                    lines.append(f"   {message}\n", style=DIM)

                # Killstreak annotation
                ks = self.state.get("kill_streak", 0)
                if severity == "success" and ks >= 2:
                    label = killstreak_label(ks)
                    lines.append(f"   {label}\n", style=f"bold {GOLD}")

        return Panel(
            lines,
            title=f"[bold {GREEN}]◉ EXECUTION RADAR[/bold {GREEN}]",
            border_style=DIM,
            style="on #000000",
        )

    # ── PANEL: Agent Status (RPG) ─────────────────────────────
    def make_agents(self) -> Panel:
        content = Text()
        content.append(f"{'━' * 36}\n", style=DIM)

        for agent_name in AGENT_DISPLAY:
            stats = self.agent_stats.get(agent_name)
            if stats is None:
                # Show placeholder for agents with no data
                stats = {"xp": 0, "wins": 0, "losses": 0, "pnl": 0.0, "signals": 0}

            xp          = max(0, stats["xp"])
            wins        = stats["wins"]
            losses      = stats["losses"]
            pnl         = stats["pnl"]
            level, xp_in, xp_needed = self._xp_to_level(xp)
            bar         = self._xp_bar(xp_in, xp_needed, width=10)
            wr          = self._win_rate(wins, losses)
            pnl_color   = self._pnl_color(pnl)
            pnl_str     = self._fmt_pnl(pnl)

            content.append(f" ┌─", style=DIM)
            content.append(f"{agent_name}", style=f"bold {CYAN}")
            pad = max(0, 26 - len(agent_name))
            content.append("─" * pad + "┐\n", style=DIM)

            content.append(f" │ ", style=DIM)
            content.append(f"LVL {level:>2}  ", style=f"bold {GOLD}")
            content.append(f"{bar} ", style=CYAN)
            content.append(f"{xp_in:>3} XP", style=DIM)
            content.append(" │\n", style=DIM)

            content.append(f" │ ", style=DIM)
            content.append(f"WR: {wr:.0f}%", style=WHITE)
            content.append(f" │ ", style=DIM)
            content.append(f"PnL: ", style=WHITE)
            content.append(f"{pnl_str}", style=f"bold {pnl_color}")
            content.append(" │\n", style=DIM)

            content.append(f" │ ", style=DIM)
            content.append(f"W:{wins} L:{losses}", style=WHITE)
            content.append(f" │ ", style=DIM)
            content.append(f"Trades: {wins + losses}", style=DIM)
            content.append(" │\n", style=DIM)

            content.append(f" └{'─' * 28}┘\n", style=DIM)

        return Panel(
            content,
            title=f"[bold {GOLD}]⚔ AGENT STATUS [RPG][/bold {GOLD}]",
            border_style=DIM,
            style="on #000000",
        )

    # ── PANEL: Open Positions ─────────────────────────────────
    def make_positions(self) -> Panel:
        content = Text()
        content.append(f"{'━' * 36}\n", style=DIM)

        if not self.positions:
            content.append("  no open positions\n", style=DIM)
        else:
            for i, (tid, pos) in enumerate(list(self.positions.items())[:8], 1):
                title  = (pos.get("title", "?"))[:28]
                leader = pos.get("leader", "?")[:10]
                size   = pos.get("size_usdc", 0.0)
                entry  = pos.get("entry_price", 0.0)
                age_s  = time.time() - pos.get("ts", time.time())
                age_m  = int(age_s / 60)

                content.append(f" {i}. ", style=f"bold {CYAN}")
                content.append(f"{title}\n", style=WHITE)
                content.append(f"    ", style=DIM)
                content.append(f"@{entry:.3f}", style=GOLD)
                content.append(f"  ${size:.2f}", style=f"bold {GREEN}")
                content.append(f"  via {leader}", style=DIM)
                content.append(f"  [{age_m}m]\n", style=DIM)

        return Panel(
            content,
            title=f"[bold {CYAN}]📊 OPEN POSITIONS ({len(self.positions)})[/bold {CYAN}]",
            border_style=DIM,
            style="on #000000",
        )

    # ── PANEL: Session Stats ──────────────────────────────────
    def make_stats(self) -> Panel:
        s   = self.state
        w   = s["wins"]
        l   = s["losses"]
        wr  = self._win_rate(w, l)
        pnl = s["pnl_session"]
        pnl_col = self._pnl_color(pnl)
        ks  = s["kill_streak"]
        best_t = s["best_trade"].get("title", "—")[:22]
        best_p = s["best_trade"].get("pnl", 0.0)

        content = Text()
        content.append(f"{'━' * 36}\n", style=DIM)

        content.append(" W: ", style=WHITE)
        content.append(f"{w}", style=f"bold {GREEN}")
        content.append("  L: ", style=WHITE)
        content.append(f"{l}", style=f"bold {RED}")
        content.append("  WR: ", style=WHITE)
        content.append(f"{wr:.1f}%\n", style=f"bold {GOLD}")

        content.append(" PnL: ", style=WHITE)
        content.append(f"{self._fmt_pnl(pnl)}", style=f"bold {pnl_col}")
        content.append("  │  Best: ", style=WHITE)
        content.append(f"{self._fmt_pnl(best_p)}\n", style=f"bold {GREEN}")

        if ks >= 2:
            ks_label = killstreak_label(ks)
            content.append(f" Streak: {ks_label}\n", style=f"bold {GOLD}")
        else:
            content.append(f" Streak: {ks} wins\n", style=DIM)

        if best_t and best_t != "—":
            content.append(f" Best: {best_t}\n", style=DIM)

        content.append(f"\n", style=DIM)
        content.append(" BY TYPE:\n", style=f"bold {CYAN}")

        type_display = {
            "sports":   "Sports  ",
            "crypto_5m": "Crypto  ",
            "politics": "Politics",
            "esports":  "Esports ",
            "other":    "Other   ",
        }
        for mtype, label in type_display.items():
            ms = self.market_stats.get(mtype)
            if ms is None:
                continue
            mw   = ms["wins"]
            ml   = ms["losses"]
            mpnl = ms["pnl"]
            if mw + ml == 0:
                continue
            mwr     = self._win_rate(mw, ml)
            mpnl_c  = self._pnl_color(mpnl)
            content.append(f"  {label}: ", style=WHITE)
            content.append(f"{mw}W/{ml}L ", style=DIM)
            content.append(f"({mwr:.0f}%) ", style=GOLD)
            content.append(f"{self._fmt_pnl(mpnl)}\n", style=f"bold {mpnl_c}")

        return Panel(
            content,
            title=f"[bold {GREEN}]📈 SESSION STATS[/bold {GREEN}]",
            border_style=DIM,
            style="on #000000",
        )

    # ── PANEL: Live Log Console ───────────────────────────────
    def make_log(self) -> Panel:
        self.log_lines = self._tail_engine_log(n=8)

        content = Text()
        content.append(f"{'━' * 78}\n", style=DIM)

        if not self.log_lines:
            content.append(f"  [{self._now_utc()}] awaiting engine.log...\n", style=DIM)
        else:
            for line in self.log_lines:
                # Colorise by keyword
                if "[WIN]" in line or "won" in line.lower():
                    col = GREEN
                elif "[LOSS]" in line or "loss" in line.lower():
                    col = RED
                elif "[COPY]" in line or "COPY" in line:
                    col = CYAN
                elif "[SIGNAL]" in line or "signal" in line.lower():
                    col = PURPLE
                elif "[WHALE]" in line or "WHALE" in line:
                    col = GOLD
                elif "ERROR" in line or "error" in line:
                    col = RED
                elif "heartbeat" in line or "HEARTBEAT" in line:
                    col = DIM
                else:
                    col = WHITE

                # Truncate long lines
                display = line[:120]
                content.append(f" {display}\n", style=col)

        return Panel(
            content,
            title=f"[bold {GREEN}]> LIVE LOG CONSOLE[/bold {GREEN}]",
            border_style=DIM,
            style="on #000000",
        )

    # ── Layout builder ────────────────────────────────────────
    def build_layout(self) -> Layout:
        layout = Layout()

        if self._compact:
            # Compact: header + two columns
            layout.split_column(
                Layout(name="header", size=9),
                Layout(name="body"),
            )
            layout["body"].split_row(
                Layout(name="left"),
                Layout(name="right"),
            )
            layout["header"].update(self.make_header())
            layout["left"].update(self.make_radar())
            layout["right"].update(self.make_stats())
            return layout

        # Full layout
        layout.split_column(
            Layout(name="header", size=10),
            Layout(name="middle"),
            Layout(name="bottom", size=12),
        )
        layout["middle"].split_row(
            Layout(name="left_col"),
            Layout(name="right_col"),
        )
        layout["left_col"].split_column(
            Layout(name="radar", ratio=2),
            Layout(name="positions", ratio=1),
        )
        layout["right_col"].split_column(
            Layout(name="agents", ratio=2),
            Layout(name="stats", ratio=1),
        )

        layout["header"].update(self.make_header())
        layout["radar"].update(self.make_radar())
        layout["positions"].update(self.make_positions())
        layout["agents"].update(self.make_agents())
        layout["stats"].update(self.make_stats())
        layout["bottom"].update(self.make_log())

        return layout

    # ── WebSocket listener ────────────────────────────────────
    async def ws_listener(self):
        if not HAS_WS:
            return
        retry_delay = 2
        while self.running:
            try:
                async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=10) as ws:
                    self.ws_connected = True
                    retry_delay = 2
                    async for raw in ws:
                        if not self.running:
                            break
                        try:
                            msg = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        self._handle_ws_message(msg)
            except Exception:
                self.ws_connected = False
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 30)

    def _handle_ws_message(self, msg: dict):
        mtype = msg.get("type", "")

        if mtype == "heartbeat":
            self.state.update({
                "balance":     msg.get("balance", self.state["balance"]),
                "pnl_session": msg.get("pnl_session", self.state["pnl_session"]),
                "wins":        msg.get("wins", self.state["wins"]),
                "losses":      msg.get("losses", self.state["losses"]),
                "kill_streak": msg.get("kill_streak", self.state["kill_streak"]),
                "kills_today": msg.get("kills_today", self.state["kills_today"]),
                "daily_pnl":   msg.get("daily_pnl", self.state["daily_pnl"]),
                "daily_goal":  msg.get("daily_goal", self.state["daily_goal"]),
                "best_trade":  msg.get("best_trade", self.state["best_trade"]),
                "mode":        msg.get("mode", self.state["mode"]),
                "open_count":  msg.get("open_count", self.state["open_count"]),
                "ts":          msg.get("ts", time.time()),
            })

        elif mtype == "execution_log":
            entry = {
                "action_type": msg.get("action_type", "[INFO]"),
                "pnl_usdc":    msg.get("pnl_usdc", 0.0),
                "market_name": msg.get("market_name", ""),
                "severity":    msg.get("severity", "info"),
                "message":     msg.get("message", ""),
                "timestamp":   msg.get("timestamp", time.time()),
            }
            self.execution_log.append(entry)
            if len(self.execution_log) > 50:
                self.execution_log = self.execution_log[-50:]

            # Also update agent XP in real-time from execution log
            action = entry["action_type"]
            pnl    = entry["pnl_usdc"]
            msg_text = entry["message"].lower()
            agent  = "CopyTrader"
            for a in AGENT_DISPLAY:
                if a.lower() in msg_text or a.lower() in entry["market_name"].lower():
                    agent = a
                    break
            if "[WIN]" in action:
                xp = 50 if pnl > 5 else 20
                self.agent_stats[agent]["xp"]   += xp
                self.agent_stats[agent]["wins"]  += 1
                self.agent_stats[agent]["pnl"]   += pnl
            elif "[LOSS]" in action:
                self.agent_stats[agent]["xp"]    = max(0, self.agent_stats[agent]["xp"] - 5)
                self.agent_stats[agent]["losses"] += 1
                self.agent_stats[agent]["pnl"]   += pnl

        elif mtype == "position_update":
            raw = msg.get("open_positions", {})
            self.positions = raw

    # ── Log tailer coroutine ──────────────────────────────────
    async def log_tailer(self):
        while self.running:
            self.log_lines = self._tail_engine_log(n=8)
            await asyncio.sleep(2)

    # ── Keyboard listener ─────────────────────────────────────
    async def keyboard_listener(self):
        """Non-blocking stdin reader for hotkeys."""
        loop = asyncio.get_event_loop()
        try:
            import msvcrt

            async def _win_read():
                while self.running:
                    await asyncio.sleep(0.1)
                    if msvcrt.kbhit():
                        ch = msvcrt.getch()
                        if ch in (b"q", b"Q", b"\x1b"):  # q or ESC
                            self.running = False
                        elif ch == b"\x00" or ch == b"\xe0":
                            # Function keys are two bytes on Windows
                            ch2 = msvcrt.getch()
                            if ch2 == b";":  # F1
                                self._compact = not self._compact
                            elif ch2 == b"<":  # F2
                                self.load_journal()

            await _win_read()
        except ImportError:
            # Unix fallback
            while self.running:
                await asyncio.sleep(0.5)

    # ── Simulated demo data when WS not available ─────────────
    def _inject_demo_state(self):
        """Populate state with realistic demo data from journal."""
        if not self.journal_entries:
            return

        wins   = sum(1 for e in self.journal_entries if e.get("won"))
        losses = sum(1 for e in self.journal_entries if not e.get("won"))
        pnl    = sum(e.get("pnl", 0) for e in self.journal_entries)
        best   = max(self.journal_entries, key=lambda e: e.get("pnl", 0), default={})

        # Simulate a balance around a plausible number
        self.state.update({
            "balance":     84.00,
            "pnl_session": round(pnl, 2),
            "wins":        wins,
            "losses":      losses,
            "kill_streak": 2,
            "kills_today": wins,
            "daily_pnl":   round(pnl, 2),
            "daily_goal":  5.0,
            "best_trade":  {
                "title": best.get("title", "—")[:30],
                "pnl":   best.get("pnl", 0.0),
            },
            "mode":        "SIMULACION",
            "open_count":  0,
        })

        # Inject a few demo execution log entries from journal
        for e in self.journal_entries[-8:]:
            won    = e.get("won", False)
            pnl_v  = e.get("pnl", 0.0)
            action = "[WIN]" if won else "[LOSS]"
            sev    = "success" if won else "error"
            self.execution_log.append({
                "action_type": action,
                "pnl_usdc":    pnl_v,
                "market_name": e.get("title", "")[:40],
                "severity":    sev,
                "message":     e.get("leader", "unknown"),
                "timestamp":   e.get("ts", time.time()),
            })

    # ── Main run loop ─────────────────────────────────────────
    async def run(self):
        self.load_journal()
        self._inject_demo_state()

        refresh_rate = 1  # seconds

        async def _ws_task():
            await self.ws_listener()

        async def _log_task():
            await self.log_tailer()

        async def _kb_task():
            await self.keyboard_listener()

        # Spin up background tasks
        ws_task  = asyncio.create_task(_ws_task())
        log_task = asyncio.create_task(_log_task())
        kb_task  = asyncio.create_task(_kb_task())

        with Live(
            self.build_layout(),
            console=self.console,
            refresh_per_second=refresh_rate,
            screen=True,
        ) as live:
            while self.running:
                try:
                    live.update(self.build_layout())
                    await asyncio.sleep(1.0)
                except KeyboardInterrupt:
                    self.running = False
                    break
                except Exception:
                    await asyncio.sleep(1.0)

        ws_task.cancel()
        log_task.cancel()
        kb_task.cancel()
        await asyncio.gather(ws_task, log_task, kb_task, return_exceptions=True)

        self.console.print(f"\n[bold {GREEN}]GENGAR TERMINAL — session ended[/bold {GREEN}]")


# ── Entry point ───────────────────────────────────────────────
if __name__ == "__main__":
    terminal = GENGARTerminal()
    try:
        asyncio.run(terminal.run())
    except KeyboardInterrupt:
        pass
