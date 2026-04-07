#!/usr/bin/env python3
"""
gen_context.py — Genera research_context.txt automáticamente.

Lee el estado actual del bot: config, journal, logs, posiciones abiertas.
Salida: research_context.txt listo para subir a Claude para research.

Uso: python gen_context.py
"""

import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: 'requests' no instalado. Ejecuta: pip install requests")
    sys.exit(1)

ROOT        = Path(__file__).parent
ENV_FILE    = ROOT / ".env"
JOURNAL_FILE = ROOT / "logs" / "journal.jsonl"
LOG_FILE     = ROOT / "logs" / "engine.log"
OUT_FILE     = ROOT / "research_context.txt"

DATA_API  = "https://data-api.polymarket.com"
GAMMA_API = "https://gamma-api.polymarket.com"


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _read_env() -> dict:
    """Lee .env y retorna dict de claves."""
    env = {}
    if not ENV_FILE.exists():
        return env
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    return env


def _derive_wallet(private_key: str) -> str:
    """Deriva wallet address de la clave privada. Requiere eth_account."""
    try:
        from eth_account import Account
        return Account.from_key(private_key).address
    except Exception:
        pass
    # Fallback: intentar importar desde el proyecto
    try:
        sys.path.insert(0, str(ROOT))
        os.environ.setdefault("POLY_PRIVATE_KEY", private_key)
        from eth_account import Account
        return Account.from_key(private_key).address
    except Exception:
        return "N/A — eth_account no disponible"


def _get(url: str, params: dict = None, timeout: int = 10):
    """GET con manejo de errores. Retorna (data, error_str)."""
    try:
        r = requests.get(url, params=params, timeout=timeout)
        if r.status_code == 200:
            return r.json(), None
        return None, f"HTTP {r.status_code}"
    except requests.exceptions.Timeout:
        return None, "timeout"
    except requests.exceptions.ConnectionError:
        return None, "connection error"
    except Exception as e:
        return None, str(e)


def _read_last_lines(path: Path, n: int = 200) -> list[str]:
    """Lee las últimas n líneas de un archivo de texto."""
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.readlines()[-n:]
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
# 1. ESTADO FINANCIERO
# ─────────────────────────────────────────────────────────────────────────────

def section_financial(env: dict, wallet: str) -> str:
    lines = ["## 1. Estado Financiero", ""]

    bankroll = env.get("BANKROLL_USDC", "N/A")
    dry_run  = env.get("DRY_RUN", "N/A").lower()
    mode     = "LIVE" if dry_run == "false" else "SIMULACION"
    haunter_budget = env.get("HAUNTER_BUDGET_USDC", "N/A")

    lines += [
        f"- **Bankroll configurado:** ${bankroll} USDC",
        f"- **Modo:**               {mode}",
        f"- **Haunter budget:**     ${haunter_budget} USDC",
        f"- **Wallet:**             {wallet}",
        "",
    ]

    # Balance on-chain via Data API
    if wallet and wallet != "N/A — eth_account no disponible":
        data, err = _get(f"{DATA_API}/value", params={"user": wallet})
        if data and isinstance(data, list) and data:
            bal = data[0].get("portfolioValue") or data[0].get("balance") or "?"
            lines.append(f"- **Balance on-chain (API):** ${bal} USDC")
        elif err:
            lines.append(f"- **Balance on-chain (API):** N/A — {err}")
    else:
        lines.append("- **Balance on-chain (API):** N/A — wallet no derivado")

    lines.append("")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 2. JOURNAL STATS
# ─────────────────────────────────────────────────────────────────────────────

def _load_journal() -> list[dict]:
    if not JOURNAL_FILE.exists():
        return []
    entries = []
    try:
        with open(JOURNAL_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except Exception:
        pass
    return entries


def section_journal() -> str:
    lines = ["## 2. Journal Stats (trades cerrados)", ""]
    entries = _load_journal()

    if not entries:
        lines.append("N/A — logs/journal.jsonl vacío o no existe")
        lines.append("")
        return "\n".join(lines)

    lines.append(f"Total trades registrados: **{len(entries)}**")
    lines.append("")

    # Agrupar por líder
    by_leader: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by_leader[e.get("leader", "unknown")].append(e)

    # Tabla por líder
    lines.append("### Por líder")
    lines.append("")
    lines.append(f"{'Líder':<18} {'Trades':>7} {'WR%':>7} {'PnL $':>8} {'EV/trade':>10} {'Último':>20}")
    lines.append("-" * 75)

    for leader, elist in sorted(by_leader.items(),
                                key=lambda x: -sum(1 for e in x[1] if e.get("won"))):
        total  = len(elist)
        wins   = sum(1 for e in elist if e.get("won"))
        wr     = wins / total if total else 0
        pnl    = sum(e.get("pnl", 0) for e in elist)
        ev_avg = pnl / total if total else 0
        last   = max((e.get("ts", 0) for e in elist), default=0)
        last_s = datetime.fromtimestamp(last, tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if last else "—"
        lines.append(
            f"{leader:<18} {total:>7} {wr*100:>6.1f}% {pnl:>+8.2f} "
            f"{ev_avg:>+9.3f}  {last_s:>20}"
        )

    lines.append("")

    # Por tipo de mercado
    by_type: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by_type[e.get("market_type", "other")].append(e)

    lines.append("### Por tipo de mercado")
    lines.append("")
    lines.append(f"{'Tipo':<14} {'Trades':>7} {'WR%':>7} {'PnL $':>8} {'EV/trade':>10}")
    lines.append("-" * 50)
    for mtype, elist in sorted(by_type.items()):
        total  = len(elist)
        wins   = sum(1 for e in elist if e.get("won"))
        wr     = wins / total if total else 0
        pnl    = sum(e.get("pnl", 0) for e in elist)
        ev_avg = pnl / total if total else 0
        lines.append(
            f"{mtype:<14} {total:>7} {wr*100:>6.1f}% {pnl:>+8.2f} {ev_avg:>+9.3f}"
        )

    lines.append("")

    # Últimos 5 trades
    recent = sorted(entries, key=lambda e: e.get("ts", 0), reverse=True)[:5]
    lines.append("### Últimos 5 trades")
    lines.append("")
    for e in recent:
        ts    = datetime.fromtimestamp(e.get("ts", 0), tz=timezone.utc).strftime("%m-%d %H:%M")
        mark  = "WIN" if e.get("won") else "LOSS"
        title = (e.get("title") or e.get("token_id", "?"))[:40]
        lines.append(
            f"[{mark}] {e.get('leader','?'):12} | {e.get('market_type','?'):10} | "
            f"{title} | {e.get('pnl', 0):+.2f} USDC  [{ts}]"
        )

    lines.append("")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 3. BUGS CONOCIDOS
# ─────────────────────────────────────────────────────────────────────────────

BUGS = [
    # (id, status, description)
    ("P1", "RESUELTO",  "kelly_engine.py: _TAKER_FEE = 0.016 → corregido a 0.020"),
    ("P2", "RESUELTO",  "latency_arb.py: sigma_per_min = 0.005 → corregido a 0.003"),
    ("P3", "RESUELTO",  "profit_monitor solo redimía crypto ('Up or Down') — ahora redime todos los tipos"),
    ("P4", "RESUELTO",  "BANKROLL_USDC = 38 era incorrecto — corregido a 64 (saldo real)"),
    ("P5", "RESUELTO",  "swisstony averaging down en Blaublitz (3 entradas) — bloqueado via _leader_tokens"),
    ("P6", "RESUELTO",  "presupuestos estáticos independientes de performance → dinámicos via TradeJournal"),
    ("P7", "RESUELTO",  "MIN_COPY_PRICE = 0.12 copiaba entradas deep OTM (WR 0.6%) → subido a 0.40"),
    ("P8", "RESUELTO",  "wallet3 era market-maker BTC (0 trades ejecutados) → reemplazada por newleader"),
    ("P9", "PENDIENTE", "BlockMonitor 429 en WebSocket — usa polygon-rpc.com como fallback (Alchemy a veces falla)"),
    ("P10","PENDIENTE", "TraderAnalyzer puede retornar 404 en algunos endpoints del leaderboard de Polymarket"),
]


def section_bugs() -> str:
    lines = ["## 3. Bugs conocidos", ""]
    for pid, status, desc in BUGS:
        icon = "✓" if status == "RESUELTO" else "⚠"
        lines.append(f"- [{icon} {status}] **{pid}**: {desc}")
    lines.append("")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 4. PERFORMANCE DEL DÍA
# ─────────────────────────────────────────────────────────────────────────────

def section_performance() -> str:
    lines = ["## 4. Performance de la sesión (últimas 24h en logs)", ""]
    log_lines = _read_last_lines(LOG_FILE, n=500)

    if not log_lines:
        lines.append("N/A — logs/engine.log no existe o está vacío")
        lines.append("")
        return "\n".join(lines)

    # Filtrar últimas 24h
    cutoff_ts = time.time() - 86400
    log_lines_24h = []
    ts_pat = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
    for ln in log_lines:
        m = ts_pat.match(ln)
        if m:
            try:
                dt = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                if dt.timestamp() >= cutoff_ts:
                    log_lines_24h.append(ln)
            except Exception:
                pass
    if not log_lines_24h:
        log_lines_24h = log_lines  # usar todo si no hay timestamps recientes

    # Contadores
    fills_ok   = sum(1 for l in log_lines_24h if "[COPY] OK" in l or "[HAUNTER] OK" in l or "[WHALE] COPIADA" in l)
    fills_fail = sum(1 for l in log_lines_24h if "FOK" in l and ("rechazada" in l or "no ejecutado" in l))
    skips      = sum(1 for l in log_lines_24h if "[COPY] SKIP" in l or "[HAUNTER] SKIP" in l)
    wins       = sum(1 for l in log_lines_24h if ("[PROFIT] WIN" in l or "[HAUNTER] WIN" in l))
    losses     = sum(1 for l in log_lines_24h if ("[PROFIT] LOSS" in l or "[HAUNTER] LOSS" in l))
    errs_429   = sum(1 for l in log_lines_24h if "429" in l)
    errs_to    = sum(1 for l in log_lines_24h if "timeout" in l.lower() or "Timeout" in l)
    errs_conn  = sum(1 for l in log_lines_24h if "connection" in l.lower() and "ERROR" in l.upper())

    lines += [
        f"- Fills exitosos:     {fills_ok}",
        f"- Fills fallidos (FOK rechazado): {fills_fail}",
        f"- Señales skipped:    {skips}",
        f"- Trades cerrados WIN:  {wins}",
        f"- Trades cerrados LOSS: {losses}",
        f"- Errores 429 (rate limit): {errs_429}",
        f"- Errores timeout:    {errs_to}",
        f"- Errores conexión:   {errs_conn}",
        "",
    ]

    # Último mensaje de CAPITAL
    capital_lines = [l.strip() for l in log_lines_24h if "[CAPITAL]" in l]
    if capital_lines:
        lines.append(f"**Último estado de capital:**")
        lines.append(f"```")
        lines.append(capital_lines[-1])
        lines.append(f"```")
        lines.append("")

    # Últimas señales de timing
    timing_lines = [l.strip() for l in log_lines_24h if "[TIMING] Signal:" in l][-3:]
    if timing_lines:
        lines.append("**Últimas señales RSI/StochRSI:**")
        for t in timing_lines:
            lines.append(f"  {t.split(' INFO ')[-1] if ' INFO ' in t else t}")
        lines.append("")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 5. CONFIG ACTUAL
# ─────────────────────────────────────────────────────────────────────────────

def _extract_from_copy_trader() -> dict:
    """Extrae valores clave de copy_trader.py via regex (sin importar)."""
    ct = ROOT / "engine" / "modules" / "copy_trader.py"
    if not ct.exists():
        return {}

    text = ct.read_text(encoding="utf-8", errors="replace")
    out  = {}

    # LEADERS array
    leaders_match = re.search(r"LEADERS\s*=\s*\[(.*?)\]", text, re.DOTALL)
    if leaders_match:
        block = leaders_match.group(1)
        names     = re.findall(r'"name"\s*:\s*"([^"]+)"', block)
        wallets   = re.findall(r'"wallet"\s*:\s*"([^"]+)"', block)
        budgets   = re.findall(r'"budget_override"\s*:\s*([\d.]+)', block)
        max_ages  = re.findall(r'"max_age_s"\s*:\s*(\d+)', block)
        slippages = re.findall(r'"max_slippage"\s*:\s*([\d.]+)', block)
        out["leaders"] = []
        for i, name in enumerate(names):
            out["leaders"].append({
                "name":          name,
                "wallet":        wallets[i]  if i < len(wallets)   else "?",
                "budget":        budgets[i]  if i < len(budgets)   else "N/A",
                "max_age_s":     max_ages[i] if i < len(max_ages)  else "?",
                "max_slippage":  slippages[i]if i < len(slippages) else "?",
            })

    # RISK dict
    risk_match = re.search(r"RISK\s*=\s*\{(.*?)\}", text, re.DOTALL)
    if risk_match:
        block = risk_match.group(1)
        for key in ("max_trade_usdc", "min_price", "max_price", "kelly_max_fraction",
                    "monitor_interval_s", "stop_loss_fraction"):
            m = re.search(rf'"{key}"\s*:\s*([\d.]+)', block)
            if m:
                out[key] = m.group(1)

    # CAPITAL_RULES
    cr_match = re.search(r"CAPITAL_RULES\s*=\s*\{(.*?)\}", text, re.DOTALL)
    if cr_match:
        block = cr_match.group(1)
        for key in ("hard_reserve_pct", "per_trade_max_pct", "stop_loss_balance",
                    "max_open_positions", "max_per_type", "drawdown_pause"):
            m = re.search(rf'"{key}"\s*:\s*([\d.]+)', block)
            if m:
                out[key] = m.group(1)

    # MIN/MAX COPY PRICE class constants
    for const in ("_MIN_COPY_PRICE", "_MAX_COPY_PRICE"):
        m = re.search(rf"{const}\s*=\s*([\d.]+)", text)
        if m:
            out[const] = m.group(1)

    return out


def _extract_from_latency_arb() -> dict:
    """Extrae gap_min_s, gap_max_s, taker_fee, sigma_per_min."""
    la = ROOT / "engine" / "modules" / "latency_arb.py"
    if not la.exists():
        return {}
    text = la.read_text(encoding="utf-8", errors="replace")
    out  = {}
    for key in ("gap_min_s", "gap_max_s", "taker_fee", "min_edge_net"):
        m = re.search(rf'"{key}"\s*:\s*([\d.]+)', text)
        if m:
            out[key] = m.group(1)
    m = re.search(r"sigma_per_min\s*=\s*([\d.]+)", text)
    if m:
        out["sigma_per_min"] = m.group(1)
    return out


def section_config(env: dict) -> str:
    lines = ["## 5. Configuración Activa", ""]

    # .env values
    lines += [
        "### .env",
        f"- BANKROLL_USDC:       {env.get('BANKROLL_USDC', 'N/A')}",
        f"- KELLY_FRACTION:      {env.get('KELLY_FRACTION', 'N/A')}",
        f"- MAX_DAILY_LOSS_USDC: {env.get('MAX_DAILY_LOSS_USDC', 'N/A')}",
        f"- DRY_RUN:             {env.get('DRY_RUN', 'N/A')}",
        f"- HAUNTER_BUDGET_USDC: {env.get('HAUNTER_BUDGET_USDC', 'N/A')}",
        "",
    ]

    # copy_trader.py values
    ct = _extract_from_copy_trader()

    if ct.get("leaders"):
        lines.append("### Líderes activos (copy_trader.py)")
        lines.append("")
        lines.append(f"{'Nombre':<14} {'Wallet':>44} {'Budget':>8} {'MaxAge':>8} {'Slip':>6}")
        lines.append("-" * 85)
        for L in ct["leaders"]:
            lines.append(
                f"{L['name']:<14} {L['wallet']:>44} "
                f"${L['budget']:>7} {L['max_age_s']:>7}s {L['max_slippage']:>5}"
            )
        lines.append("")

    lines.append("### Parámetros de riesgo (copy_trader.py)")
    for k in ("max_trade_usdc", "min_price", "max_price", "_MIN_COPY_PRICE", "_MAX_COPY_PRICE",
              "kelly_max_fraction", "stop_loss_fraction"):
        if k in ct:
            lines.append(f"- {k}: {ct[k]}")
    lines.append("")

    lines.append("### Capital Rules (copy_trader.py)")
    for k in ("hard_reserve_pct", "per_trade_max_pct", "stop_loss_balance",
              "max_open_positions", "max_per_type", "drawdown_pause"):
        if k in ct:
            lines.append(f"- {k}: {ct[k]}")
    lines.append("")

    # latency_arb.py values
    la = _extract_from_latency_arb()
    if la:
        lines.append("### LatencyArb (latency_arb.py)")
        for k in ("gap_min_s", "gap_max_s", "taker_fee", "min_edge_net", "sigma_per_min"):
            if k in la:
                lines.append(f"- {k}: {la[k]}")
        lines.append("")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 6. ERRORES RECIENTES
# ─────────────────────────────────────────────────────────────────────────────

def section_errors() -> str:
    lines = ["## 6. Errores y Warnings Recientes (últimas 50 líneas del log)", ""]
    log_lines = _read_last_lines(LOG_FILE, n=50)

    if not log_lines:
        lines.append("N/A — logs/engine.log no existe")
        lines.append("")
        return "\n".join(lines)

    warnings_errors = [
        l.strip() for l in log_lines
        if " WARNING " in l or " ERROR " in l or " CRITICAL " in l
    ]

    if not warnings_errors:
        lines.append("Sin errores ni warnings en las últimas 50 líneas.")
    else:
        lines.append(f"```")
        for l in warnings_errors[-20:]:
            # truncar líneas largas
            lines.append(l[:200])
        lines.append("```")

    lines.append("")

    # Últimas 10 líneas INFO para contexto
    info_lines = [l.strip() for l in log_lines if " INFO " in l][-10:]
    if info_lines:
        lines.append("**Últimas 10 líneas INFO:**")
        lines.append("```")
        for l in info_lines:
            lines.append(l[:200])
        lines.append("```")

    lines.append("")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 7. POSICIONES ABIERTAS Y REDIMIBLES
# ─────────────────────────────────────────────────────────────────────────────

def section_positions(wallet: str) -> str:
    lines = ["## 7. Posiciones Abiertas y Redimibles", ""]

    if not wallet or wallet.startswith("N/A"):
        lines.append("N/A — wallet no derivado (ejecutar desde el venv del proyecto)")
        lines.append("")
        return "\n".join(lines)

    data, err = _get(f"{DATA_API}/positions", params={"user": wallet, "sizeThreshold": "0"})

    if err:
        lines.append(f"N/A — {err}")
        lines.append("")
        return "\n".join(lines)

    if not data:
        lines.append("Sin posiciones.")
        lines.append("")
        return "\n".join(lines)

    open_pos  = []
    redeemable = []

    for p in data:
        title     = p.get("title") or p.get("asset") or "?"
        price     = float(p.get("curPrice") or 0)
        size      = float(p.get("size") or 0)
        cost      = float(p.get("initialValue") or 0)
        redem     = p.get("redeemable") or False
        mergeable = p.get("mergeable") or False
        cid       = p.get("conditionId") or ""

        pnl = round(size - cost, 2)

        entry = {
            "title":    title[:50],
            "price":    price,
            "size":     size,
            "cost":     cost,
            "pnl":      pnl,
            "redeemable": redem or mergeable,
            "cid":      cid[:20] + "..." if len(cid) > 20 else cid,
        }

        if price >= 0.95 or redem or mergeable:
            redeemable.append(entry)
        elif 0.05 < price < 0.95:
            open_pos.append(entry)

    if open_pos:
        lines.append(f"### Posiciones abiertas activas ({len(open_pos)})")
        lines.append("")
        for p in sorted(open_pos, key=lambda x: x["price"], reverse=True):
            sign = "+" if p["pnl"] >= 0 else ""
            lines.append(
                f"  {p['title']}\n"
                f"    precio={p['price']:.3f}  size=${p['size']:.2f}  "
                f"cost=${p['cost']:.2f}  PnL no-real={sign}${p['pnl']:.2f}"
            )
        lines.append("")
    else:
        lines.append("Sin posiciones activas.")
        lines.append("")

    if redeemable:
        lines.append(f"### Posiciones REDIMIBLES ({len(redeemable)}) ← ACCIÓN REQUERIDA")
        lines.append("")
        total_recoverable = sum(p["size"] for p in redeemable if p["price"] >= 0.95)
        lines.append(f"**Total recuperable estimado: ${total_recoverable:.2f} USDC**")
        lines.append("")
        for p in redeemable:
            marker = "WIN" if p["price"] >= 0.95 else "MERGE"
            lines.append(
                f"  [{marker}] {p['title']}\n"
                f"    precio={p['price']:.3f}  size=${p['size']:.2f}  conditionId={p['cid']}"
            )
        lines.append("")
    else:
        lines.append("Sin posiciones redimibles.")
        lines.append("")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def build_header(env: dict, wallet: str) -> str:
    mode = "LIVE" if env.get("DRY_RUN", "true").lower() == "false" else "SIMULACION"
    return "\n".join([
        "# POLYBOT — Contexto para Research Agent",
        f"# Generado: {_now()}",
        "",
        "## Resumen",
        "",
        f"- Bankroll: ${env.get('BANKROLL_USDC', 'N/A')} USDC",
        f"- Modo: {mode}",
        f"- Wallet: {wallet}",
        f"- Engine: asyncio.gather(copy_trader, haunter, latency_arb, whale_detector, arb_scanner, trader_analyzer, memory_agent)",
        "",
        "---",
        "",
    ])


def main():
    print("Generando research_context.txt...")

    env    = _read_env()
    pk     = env.get("POLY_PRIVATE_KEY", "")
    wallet = _derive_wallet(pk) if pk else "N/A — POLY_PRIVATE_KEY no encontrado"

    sections = [
        build_header(env, wallet),
        section_financial(env, wallet),
        section_journal(),
        section_bugs(),
        section_performance(),
        section_config(env),
        section_errors(),
        section_positions(wallet),
    ]

    # Footer
    sections.append("\n".join([
        "---",
        "",
        "## Preguntas de Research Abiertas",
        "",
        "1. ¿Cuáles líderes tienen WR > 60% en los últimos 20 trades?",
        "2. ¿El filtro MIN_COPY_PRICE=0.40 está bloqueando señales válidas de swisstony?",
        "3. ¿LatencyArbEngine está generando fills o solo detectando sin ejecutar?",
        "4. ¿WhaleDetector ha detectado alguna compra >= $50?",
        "5. ¿ArbScanner encontró alguna oportunidad YES+NO < $1?",
        "6. ¿Qué porcentaje de señales de Haunter tienen vol_ratio >= 1.3?",
        "7. ¿Hay correlación entre horario (hora UTC) y WR de los líderes?",
        "",
        "---",
        f"*Generado automáticamente por gen_context.py — {_now()}*",
        "",
    ]))

    output = "\n".join(sections)

    OUT_FILE.write_text(output, encoding="utf-8")
    print(f"research_context.txt generado — listo para subir a Claude")
    print(f"  Ruta: {OUT_FILE}")
    print(f"  Tamaño: {len(output):,} caracteres")


if __name__ == "__main__":
    main()
