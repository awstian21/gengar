"""
watch.py — Terminal dashboard en vivo para Polybot.

Ejecutar: python watch.py
Salir:    Ctrl+C
"""

import re
import time
from pathlib import Path
from collections import defaultdict

try:
    from rich.console import Console
    from rich.table import Table
    from rich.live import Live
    from rich.panel import Panel
    from rich.columns import Columns
    from rich.text import Text
    from rich import box
except ImportError:
    print("Instala rich: pip install rich")
    raise

LOG_FILE = Path(__file__).parent / "logs" / "engine.log"
REFRESH  = 3  # segundos entre actualizaciones

console = Console()

# ── Regex de parsing ──────────────────────────────────────────────────────────
RE_CAPITAL      = re.compile(
    r"\[CAPITAL\] Balance=\$([0-9.]+).*?Desplegable=\$([0-9.]+).*?P&L ([+-]\$[0-9.]+).*?Hitos=(\d+)"
)
RE_LEADER_BUDGET = re.compile(r"(\w+)=\$([0-9.]+)")
RE_LEADER_HDR    = re.compile(r"\[COPY\] \[(\w+)\]")           # [COPY] [swisstony] title
RE_TRADE_OK      = re.compile(r"\[COPY\] OK (.{1,40}) oid=\S+ gastado=\$([0-9.]+)/\$([0-9.]+)")
RE_WIN           = re.compile(r"\[PROFIT\] WIN (.{1,40}) \+\$([0-9.]+)")
RE_LOSS          = re.compile(r"\[PROFIT\] LOSS (.{1,40}) \$(-?[0-9.]+)")
RE_SIGNAL        = re.compile(r"\[COPY\] (\w+) se.al: (.{1,40}) @ \$([0-9.]+)")
RE_CHAIN         = re.compile(r"\[CHAIN\] (\w+) BUY on-chain token=\S+ @ \$([0-9.]+)")
RE_TIMESTAMP     = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")


def read_log(n=2000) -> list[str]:
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="ignore")
        return text.splitlines()[-n:]
    except FileNotFoundError:
        return []


def parse(lines: list[str]) -> dict:
    state = {
        "balance":    "—",
        "deployable": "—",
        "pnl":        "—",
        "milestones": "—",
        "leaders":    {},   # name → {"budget": x, "spent": y}
        "open":       [],   # (ts, leader, title, usdc)
        "closed":     [],   # (ts, mark, title, pnl)
        "signals":    [],   # (ts, leader, title, price)
    }

    # ── Paso 1: leer el [CAPITAL] MÁS RECIENTE (iterar al revés) ─────────────
    for line in reversed(lines):
        if "[CAPITAL]" not in line:
            continue
        m = RE_CAPITAL.search(line)
        if not m:
            continue
        state["balance"]    = f"${float(m.group(1)):.2f}"
        state["deployable"] = f"${float(m.group(2)):.2f}"
        state["pnl"]        = m.group(3)
        state["milestones"] = m.group(4)
        # Budgets por líder — vienen después de "Siguiente=$XXX | "
        after = line.split("Siguiente=")[1] if "Siguiente=" in line else ""
        # Ignorar el valor de Siguiente, tomar solo los pares nombre=$X
        after = after.split("|", 1)[-1] if "|" in after else after
        for nm, val in RE_LEADER_BUDGET.findall(after):
            state["leaders"].setdefault(nm, {"budget": "—", "spent": "—"})
            state["leaders"][nm]["budget"] = f"${float(val):.2f}"
        break   # solo necesitamos el más reciente

    # ── Paso 2: recorrer líneas hacia adelante para trades y señales ──────────
    open_set: dict[str, tuple] = {}   # title_key → (ts, leader, title, usdc)
    last_leader   = ""                # leader del [COPY] [name] más reciente
    last_spent: dict[str, float] = {} # leader → último gastado conocido

    for line in lines:
        ts_m = RE_TIMESTAMP.match(line)
        ts   = ts_m.group(1)[-8:] if ts_m else "??:??:??"

        # Detectar qué líder genera el siguiente trade
        m = RE_LEADER_HDR.search(line)
        if m:
            last_leader = m.group(1)

        # Trade ejecutado
        m = RE_TRADE_OK.search(line)
        if m:
            title, spent, budget = m.group(1).strip(), float(m.group(2)), float(m.group(3))
            leader = last_leader
            # Calcular USDC de ESTE trade = gastado_ahora - gastado_anterior
            prev  = last_spent.get(leader, 0.0)
            usdc  = round(spent - prev, 2) if spent > prev else round(spent, 2)
            last_spent[leader] = spent
            # Actualizar spent en leaders
            if leader in state["leaders"]:
                state["leaders"][leader]["spent"] = f"${spent:.2f}"
            open_set[title] = (ts, leader, title, usdc)

        # Trade cerrado → sacar de open_set
        m = RE_WIN.search(line)
        if m:
            title = m.group(1).strip()
            open_set.pop(title, None)
            state["closed"].append((ts, "WIN", title, f"+${m.group(2)}"))

        m = RE_LOSS.search(line)
        if m:
            title = m.group(1).strip()
            open_set.pop(title, None)
            state["closed"].append((ts, "LOSS", title, f"${m.group(2)}"))

        # Señales
        m = RE_SIGNAL.search(line)
        if m:
            state["signals"].append((ts, m.group(1), m.group(2), m.group(3)))

        m = RE_CHAIN.search(line)
        if m:
            state["signals"].append((ts, m.group(1) + "[⚡]", "on-chain", m.group(2)))

    state["open"]    = list(open_set.values())[-20:]
    state["closed"]  = state["closed"][-10:]
    state["signals"] = state["signals"][-8:]

    return state


def render(state: dict) -> Table:
    root = Table.grid(padding=(0, 1))
    root.add_column(ratio=1)

    # ── Header ────────────────────────────────────────────────────────────────
    hdr = Table.grid(expand=True)
    hdr.add_column(ratio=1)
    hdr.add_column(ratio=1)
    hdr.add_column(ratio=1)
    hdr.add_column(ratio=1)
    pnl_color = "green" if "+" in state["pnl"] else "red" if "-" in state["pnl"] else "white"
    hdr.add_row(
        f"[bold cyan]Balance:[/] [white]{state['balance']}[/]",
        f"[bold cyan]Desplegable:[/] [yellow]{state['deployable']}[/]",
        f"[bold cyan]P&L:[/] [{pnl_color}]{state['pnl']}[/]",
        f"[bold cyan]Hitos:[/] {state['milestones']}/7",
    )
    root.add_row(Panel(hdr, title="[bold]POLYBOT[/]", border_style="cyan",
                       subtitle=f"[dim]{time.strftime('%H:%M:%S')}[/]"))

    # ── Líderes ───────────────────────────────────────────────────────────────
    if state["leaders"]:
        lt = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=True,
                   header_style="bold magenta")
        lt.add_column("Líder")
        lt.add_column("Budget",  justify="right")
        lt.add_column("Gastado", justify="right")
        lt.add_column("Libre",   justify="right")
        for name, info in state["leaders"].items():
            budget  = info.get("budget", "—")
            spent   = info.get("spent",  "—")
            # Calcular libre
            if budget != "—" and spent != "—":
                libre = round(float(budget[1:]) - float(spent[1:]), 2)
                libre_s = f"[{'green' if libre > 0 else 'red'}]${libre:.2f}[/]"
            else:
                libre_s = "—"
            lt.add_row(name, budget, spent if spent != "—" else "[dim]$0.00[/]", libre_s)
        root.add_row(Panel(lt, title="LÍDERES", border_style="magenta"))

    # ── Posiciones abiertas ───────────────────────────────────────────────────
    ot = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=True,
               header_style="bold yellow")
    ot.add_column("Hora", style="dim")
    ot.add_column("Líder")
    ot.add_column("Mercado")
    ot.add_column("USDC", justify="right")
    if state["open"]:
        for ts, leader, title, usdc in state["open"]:
            ot.add_row(ts, leader or "—", title, f"[yellow]${usdc:.2f}[/]")
    else:
        ot.add_row("—", "—", "[dim]Sin posiciones abiertas[/]", "—")
    root.add_row(Panel(ot, title=f"POSICIONES ABIERTAS ({len(state['open'])})",
                       border_style="yellow"))

    # ── Cerradas ──────────────────────────────────────────────────────────────
    if state["closed"]:
        ct = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=True,
                   header_style="bold white")
        ct.add_column("Hora", style="dim")
        ct.add_column("")
        ct.add_column("Mercado")
        ct.add_column("P&L", justify="right")
        for ts, mark, title, pnl in reversed(state["closed"]):
            color = "green" if mark == "WIN" else "red"
            ct.add_row(ts, f"[{color}]{mark}[/]", title, f"[{color}]{pnl}[/]")
        root.add_row(Panel(ct, title="ÚLTIMOS TRADES", border_style="white"))

    # ── Señales recientes ─────────────────────────────────────────────────────
    if state["signals"]:
        st = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=True,
                   header_style="bold blue")
        st.add_column("Hora", style="dim")
        st.add_column("Líder")
        st.add_column("Mercado")
        st.add_column("Precio", justify="right")
        for ts, leader, title, price in reversed(state["signals"]):
            st.add_row(ts, leader, title, f"${price}")
        root.add_row(Panel(st, title="SEÑALES RECIENTES", border_style="blue"))

    return root


def main():
    console.print("[bold cyan]POLYBOT WATCH[/] — Ctrl+C para salir\n")
    if not LOG_FILE.exists():
        console.print(f"[red]Log no encontrado:[/] {LOG_FILE}")
        console.print("Asegúrate de correr el engine primero.")
        return

    with Live(console=console, refresh_per_second=1, screen=True) as live:
        while True:
            lines = read_log()
            state = parse(lines)
            live.update(render(state))
            time.sleep(REFRESH)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print("\n[dim]Saliendo...[/]")
