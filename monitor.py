"""
POLYBOT - Monitor de tiempo real
Uso: venv\\Scripts\\python monitor.py
Requiere: pip install rich
"""

import re
import time
import os
import sys
import json
from collections import deque
from datetime import datetime

# Forzar UTF-8 en stdout (Windows)
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich import box

LOG_FILE    = os.path.join(os.path.dirname(__file__), "logs", "engine.log")
JOURNAL     = os.path.join(os.path.dirname(__file__), "logs", "journal.jsonl")
BTC_JOURNAL = os.path.join(os.path.dirname(__file__), "logs", "btc_copy_journal.jsonl")
PID_FILE    = os.path.join(os.path.dirname(__file__), "logs", "engine.pid")

REFRESH_S   = 1.5


# ── Parsers ───────────────────────────────────────────────────────────────────

def _tail(path: str, n: int = 500) -> list:
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return list(deque(f, maxlen=n))
    except Exception:
        return []


_RE_TS     = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
_RE_TRADE  = re.compile(r">> TRADE\s+(\S+) -> (.+?)\s{2,}\$(\S+) @ (\S+)")
_RE_WIN    = re.compile(r"\[WIN\]\s+(.+?)\s{2,}\+\$(\S+)")
_RE_LOSS   = re.compile(r"\[LOSS\]\s+(.+?)\s{2,}\$(\S+)")
_RE_STOP   = re.compile(r"\[STOP\]\s+(.+?)\s{2,}")
_RE_ARB    = re.compile(r"\[ARB\]\s+(\S+)\s+(\S+)\s+move=(\S+)\s+lag=(\S+)s\s+EV=(\S+)\s+\$(\S+)")
_RE_SKIP   = re.compile(r"\[(COPY|ELITE_COPY|BTC_COPY)\] SKIP")
_RE_SLIP   = re.compile(r"Rechazado slippage (\S+)% > \S+ \(.+?\) (.+)")
_RE_CAP    = re.compile(r"\[CAPITAL\] Balance=\$(\S+) .* P&L ([+-])?\$?(\S+)")
_RE_SIGMA  = re.compile(r"\[LAT_ARB\] sigma_(\S+)=(\S+)/tick")
_RE_BLOCK  = re.compile(r"\[BLOCK\] #([\d,]+) \| Latencia: (\d+)ms")
_RE_ORACLE = re.compile(r"\[LAT_ARB\] Oracle (contradice|confirma) (\S+)")


def parse_logs(lines: list) -> dict:
    state = {
        "trades":       [],
        "wins":         [],
        "losses":       [],
        "arbs":         [],
        "skips_5m":     0,
        "slippages":    [],
        "balance":      None,
        "pnl":          None,
        "sigma_btc":    None,
        "sigma_eth":    None,
        "block_lat":    None,
        "block_num":    None,
        "oracle_last":  None,
        "last_activity": None,
    }

    now      = time.time()
    cut5     = now - 300

    for line in lines:
        m_ts   = _RE_TS.match(line)
        ts_str = m_ts.group(1) if m_ts else ""
        try:
            ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").timestamp() if ts_str else 0
        except Exception:
            ts = 0
        short = ts_str[11:] if ts_str else ""

        m = _RE_TRADE.search(line)
        if m:
            state["trades"].append({
                "ts": short, "leader": m.group(1),
                "title": m.group(2)[:38],
                "usdc": m.group(3), "price": m.group(4),
            })
            state["last_activity"] = short

        m = _RE_WIN.search(line)
        if m:
            state["wins"].append({"ts": short, "title": m.group(1)[:38], "pnl": "+" + m.group(2)})
            state["last_activity"] = short

        m = _RE_LOSS.search(line)
        if m:
            state["losses"].append({"ts": short, "title": m.group(1)[:38], "pnl": m.group(2)})

        m = _RE_ARB.search(line)
        if m:
            state["arbs"].append({
                "ts": short, "asset": m.group(1), "dir": m.group(2),
                "move": m.group(3), "lag": m.group(4),
                "ev": m.group(5), "usdc": m.group(6),
            })
            state["last_activity"] = short

        if _RE_SKIP.search(line) and ts >= cut5:
            state["skips_5m"] += 1

        m = _RE_SLIP.search(line)
        if m:
            state["slippages"].append({"ts": short, "pct": m.group(1), "mkt": m.group(2)[:32]})

        m = _RE_CAP.search(line)
        if m:
            state["balance"] = m.group(1)
            sign = m.group(2) or "+"
            state["pnl"] = sign + m.group(3)

        m = _RE_SIGMA.search(line)
        if m:
            if "btc" in m.group(1):
                state["sigma_btc"] = m.group(2)
            else:
                state["sigma_eth"] = m.group(2)

        m = _RE_BLOCK.search(line)
        if m:
            state["block_num"] = m.group(1)
            state["block_lat"] = int(m.group(2))

        m = _RE_ORACLE.search(line)
        if m:
            state["oracle_last"] = f"{m.group(1)} {m.group(2)}"

    state["trades"]    = state["trades"][-15:]
    state["wins"]      = state["wins"][-8:]
    state["losses"]    = state["losses"][-8:]
    state["arbs"]      = state["arbs"][-5:]
    state["slippages"] = state["slippages"][-5:]
    return state


def load_journal_pnl() -> tuple:
    pnl, wins, losses = 0.0, 0, 0
    for path in (JOURNAL, BTC_JOURNAL):
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        t = json.loads(line.strip())
                        pnl += float(t.get("pnl", 0))
                        if t.get("won") is True:
                            wins += 1
                        elif t.get("won") is False:
                            losses += 1
                    except Exception:
                        pass
        except Exception:
            pass
    return pnl, wins, losses


def engine_pid() -> str:
    try:
        with open(PID_FILE) as f:
            return f.read().strip()
    except Exception:
        return "---"


# ── Paneles ───────────────────────────────────────────────────────────────────

def build_header(state: dict, pnl: float, wins: int, losses: int) -> Panel:
    pid   = engine_pid()
    alive = "[ON]" if pid != "---" else "[OFF]"
    bal   = state.get("balance") or "?"
    pnl_s = state.get("pnl") or f"{pnl:+.2f}"
    wr    = f"{wins/(wins+losses)*100:.0f}%" if (wins + losses) > 0 else "--"
    sigma = state.get("sigma_btc") or "?"
    lat   = state.get("block_lat")
    lat_s = f"{lat}ms" if lat is not None else "?"
    lat_c = "red" if (lat or 0) > 2000 else ("yellow" if (lat or 0) > 500 else "green")
    oracle = state.get("oracle_last") or "--"
    now   = datetime.now().strftime("%H:%M:%S")

    pnl_color = "bold green" if pnl >= 0 else "bold red"

    t = Text()
    t.append(f"  {alive}  PID {pid}  ", style="bold cyan")
    t.append(f"|  Balance: ${bal}  ", style="white")
    t.append(f"P&L: {pnl_s}  ", style=pnl_color)
    t.append(f"|  W/L: {wins}/{losses} (WR {wr})  ", style="cyan")
    t.append(f"|  sigma BTC: {sigma}  ", style="dim")
    t.append(f"|  RPC: ", style="dim")
    t.append(lat_s, style=lat_c)
    t.append(f"  Blk: {state.get('block_num','?')}  ", style="dim")
    t.append(f"|  Oracle: {oracle}  ", style="dim")
    t.append(f"|  {now}", style="dim")

    return Panel(t, title="[bold cyan]>>> POLYBOT MONITOR v6 <<<[/bold cyan]",
                 border_style="cyan", padding=(0, 1))


def build_trades(state: dict) -> Panel:
    t = Table(box=box.SIMPLE_HEAVY, show_header=True,
              header_style="bold yellow", expand=True, padding=(0, 1))
    t.add_column("Hora",    width=10, style="dim")
    t.add_column("Lider",   width=14, style="cyan")
    t.add_column("Mercado", width=44)
    t.add_column("USDC",    width=7, style="yellow", justify="right")
    t.add_column("Precio",  width=7, justify="right")

    if not state["trades"]:
        t.add_row("--", "--", "[dim]Sin trades en este periodo[/dim]", "--", "--")
    else:
        for tr in reversed(state["trades"]):
            t.add_row(tr["ts"], tr["leader"], tr["title"],
                      f"${tr['usdc']}", tr["price"])

    return Panel(t, title="[bold yellow]>> TRADES ABIERTOS[/bold yellow]",
                 border_style="yellow")


def build_results(state: dict) -> Panel:
    t = Table(box=box.SIMPLE_HEAVY, show_header=True,
              header_style="bold white", expand=True, padding=(0, 1))
    t.add_column("Hora",       width=10, style="dim")
    t.add_column("Resultado",  width=8)
    t.add_column("Mercado",    width=40)
    t.add_column("P&L",        width=10, justify="right")

    rows = []
    for w in state["wins"]:
        rows.append((w["ts"], "[WIN]",  w["title"], "+" + w["pnl"], "bold green"))
    for l in state["losses"]:
        rows.append((l["ts"], "[LOSS]", l["title"], l["pnl"], "red"))
    rows.sort(key=lambda x: x[0], reverse=True)

    if not rows:
        t.add_row("--", "--", "[dim]Sin resultados aun[/dim]", "--")
    for ts, res, title, pnl, style in rows[:10]:
        t.add_row(ts, res, title, Text(pnl, style=style))

    return Panel(t, title="[bold white]RESULTADOS[/bold white]",
                 border_style="white")


def build_arb(state: dict) -> Panel:
    t = Table(box=box.SIMPLE_HEAVY, show_header=True,
              header_style="bold magenta", expand=True, padding=(0, 1))
    t.add_column("Hora",  width=10, style="dim")
    t.add_column("Asset", width=8)
    t.add_column("Dir",   width=5)
    t.add_column("Move",  width=8,  justify="right")
    t.add_column("Lag",   width=6,  justify="right")
    t.add_column("EV",    width=7,  justify="right")
    t.add_column("USDC",  width=7,  justify="right")

    if not state["arbs"]:
        t.add_row("--", "--", "--", "--", "--",
                  "[dim]Esperando volatilidad BTC (sigma=0)[/dim]", "--")
    else:
        for a in reversed(state["arbs"]):
            dir_s = " UP " if a["dir"] == "UP" else "DOWN"
            t.add_row(a["ts"], a["asset"], dir_s,
                      a["move"], a["lag"] + "s", a["ev"], "$" + a["usdc"])

    return Panel(t, title="[bold magenta]>> LATENCY ARB[/bold magenta]",
                 border_style="magenta")


def build_sidebar(state: dict) -> Panel:
    lines = []

    skips = state["skips_5m"]
    sc    = "green" if skips < 20 else ("yellow" if skips < 100 else "dim")
    lines.append(Text(f"Skips/5min: {skips}", style=sc))
    lines.append(Text(""))

    if state["slippages"]:
        lines.append(Text("Slippage blocks:", style="bold red"))
        for s in state["slippages"][-3:]:
            lines.append(Text(f"  {s['ts']} {s['pct']}%", style="red"))
            lines.append(Text(f"  {s['mkt']}", style="dim red"))
    else:
        lines.append(Text("Slippage blocks: 0", style="dim green"))

    lines.append(Text(""))
    lines.append(Text("-" * 28, style="dim"))
    lines.append(Text(""))

    lines.append(Text(f"sigma BTC: {state.get('sigma_btc','?')}", style="cyan"))
    lines.append(Text(f"sigma ETH: {state.get('sigma_eth','?')}", style="cyan"))
    lines.append(Text(""))
    lines.append(Text(f"Oracle: {state.get('oracle_last','--')}", style="dim"))

    lines.append(Text(""))
    lines.append(Text("-" * 28, style="dim"))
    lines.append(Text(""))

    lines.append(Text("Ultima actividad:", style="dim"))
    act = state.get("last_activity") or "--"
    lines.append(Text(f"  {act}", style="bold"))

    lines.append(Text(""))
    lines.append(Text("-" * 28, style="dim"))
    lines.append(Text(""))
    lines.append(Text("[Ctrl+C] salir", style="dim"))

    content = Text("\n").join(lines)
    return Panel(content, title="[bold]INFO[/bold]", border_style="blue")


def build_layout(state: dict, pnl: float, wins: int, losses: int) -> Layout:
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=3),
        Layout(name="main"),
        Layout(name="bottom", size=12),
    )
    layout["main"].split_row(
        Layout(name="center", ratio=3),
        Layout(name="sidebar", ratio=1),
    )
    layout["center"].split_column(
        Layout(name="trades",  ratio=2),
        Layout(name="results", ratio=2),
    )
    layout["header"].update(build_header(state, pnl, wins, losses))
    layout["trades"].update(build_trades(state))
    layout["results"].update(build_results(state))
    layout["bottom"].update(build_arb(state))
    layout["sidebar"].update(build_sidebar(state))
    return layout


def main():
    console = Console(force_terminal=True)
    console.clear()
    try:
        with Live(console=console, refresh_per_second=1, screen=True) as live:
            while True:
                lines     = _tail(LOG_FILE, 500)
                state     = parse_logs(lines)
                pnl, w, l = load_journal_pnl()
                live.update(build_layout(state, pnl, w, l))
                time.sleep(REFRESH_S)
    except KeyboardInterrupt:
        console.clear()
        console.print("[cyan]Monitor cerrado.[/cyan]")


if __name__ == "__main__":
    main()
