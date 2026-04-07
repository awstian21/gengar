import asyncio
import logging
import sys
import os
import time

os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/notifier.log"),
    ],
)

import aiohttp
from datetime import datetime
from eth_account import Account
from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, ContextTypes
from core.config import CONFIG
from core.event_bus import bus

# Wallet EOA derived from private key — used to query Data API
WALLET = Account.from_key(CONFIG.poly_private_key).address
DATA_API = "https://data-api.polymarket.com"
MONITOR_INTERVAL = 30   # seconds between position polls
RESOLVED_THRESH  = 0.95 # price >= this → resolved YES win

state = {
    "bankroll_start":   CONFIG.bankroll_usdc,
    "bankroll_current": CONFIG.bankroll_usdc,
    "open_positions":   {},   # token_id → trade event dict (from TRADE_OPENED)
    "live_prices":      {},   # token_id → current price from Data API
    "closed_today":     [],
    "pnl_today":        0.0,
    "wins":             0,
    "losses":           0,
    "kill_active":      False,
    "last_update":      "—",
}

def _auth(update: Update) -> bool:
    return str(update.effective_chat.id) == str(CONFIG.telegram_chat_id)

def _pnl_for(pos: dict) -> float:
    """Unrealized P&L for an open position given live price."""
    tid   = pos.get("token_id", "")
    size  = pos.get("size_usdc", 0.0)
    entry = pos.get("entry_price", 0.0)
    live  = state["live_prices"].get(tid)
    if not live or not entry:
        return 0.0
    shares = size / entry if entry else 0
    return round(shares * (live - entry), 2)

def _status_msg() -> str:
    s    = state
    pnl  = s["pnl_today"]
    pct  = (pnl / s["bankroll_start"] * 100) if s["bankroll_start"] else 0
    sign = "+" if pnl >= 0 else ""
    t    = s["wins"] + s["losses"]
    wr   = (s["wins"] / t * 100) if t else 0
    mode = "SIMULACION" if CONFIG.dry_run else "LIVE"
    status = "KILL SWITCH" if s["kill_active"] else "Operando"

    # Unrealized P&L across open positions
    unreal = sum(_pnl_for(p) for p in s["open_positions"].values())
    unreal_s = f"{'+' if unreal >= 0 else ''}${unreal:.2f}"

    return (
        f"POLYBOT — {mode}\n"
        f"{'─' * 22}\n"
        f"Estado:    {status}\n"
        f"Bankroll:  ${s['bankroll_current']:.2f} USDC\n"
        f"P&L hoy:   {sign}${pnl:.2f} ({sign}{pct:.1f}%)\n"
        f"No real.:  {unreal_s} ({len(s['open_positions'])} abiertas)\n"
        f"Trades:    {t}  (W:{s['wins']} / L:{s['losses']})\n"
        f"Win rate:  {wr:.0f}%\n"
        f"Update:    {s['last_update']}"
    )

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    await update.message.reply_text("Bienvenido a POLYBOT\n/help para ver los comandos.")

async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    state["last_update"] = datetime.utcnow().strftime("%H:%M:%S UTC")
    await update.message.reply_text(_status_msg())

async def cmd_positions(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    pos = state["open_positions"]
    if not pos:
        await update.message.reply_text("Sin posiciones abiertas.")
        return

    lines = [f"POSICIONES ABIERTAS ({len(pos)})\n" + "─" * 22]
    for tid, p in pos.items():
        live  = state["live_prices"].get(tid)
        entry = p.get("entry_price", 0)
        unreal = _pnl_for(p)
        unreal_s = f"{'+' if unreal >= 0 else ''}${unreal:.2f}"
        live_s = f"{live:.3f}" if live else "—"
        age_s = ""
        if p.get("_open_ts"):
            age = int(time.time() - p["_open_ts"])
            age_s = f"  Tiempo: {age}s"

        lines.append(
            f"{p.get('asset','?')[:35]}\n"
            f"  ${p.get('size_usdc',0):.2f} @ {entry:.3f} → ahora {live_s}\n"
            f"  P&L: {unreal_s}  [{p.get('strategy','?')}]{age_s}"
        )
    await update.message.reply_text("\n\n".join(lines))

async def cmd_portfolio(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    pos = state["open_positions"]
    total_cost  = sum(p.get("size_usdc", 0) for p in pos.values())
    total_unreal = sum(_pnl_for(p) for p in pos.values())
    lines = [
        f"PORTFOLIO\n{'─' * 22}",
        f"Bankroll:   ${state['bankroll_current']:.2f}",
        f"En trades:  ${total_cost:.2f} ({len(pos)} pos.)",
        f"No-real.:   {'+' if total_unreal >= 0 else ''}${total_unreal:.2f}",
        f"Estimado:   ${state['bankroll_current'] + total_unreal:.2f}",
        f"P&L hoy:    {'+' if state['pnl_today'] >= 0 else ''}${state['pnl_today']:.2f}",
    ]
    await update.message.reply_text("\n".join(lines))

async def cmd_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    closed = state["closed_today"]
    if not closed:
        await update.message.reply_text("Sin trades cerrados hoy.")
        return
    lines = [f"TRADES HOY ({len(closed)})\n" + "─" * 22]
    for t in closed[-10:]:
        pnl  = t.get("pnl_usdc", 0)
        sign = "+" if pnl >= 0 else ""
        mark = "W" if pnl >= 0 else "L"
        dur  = t.get("duration_s", 0)
        lines.append(
            f"[{mark}] {t.get('asset','?')[:30]}\n"
            f"     {sign}${pnl:.2f}  dur={dur:.0f}s"
        )
    await update.message.reply_text("\n".join(lines))

async def cmd_pause(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    await bus.publish("KILL_SWITCH", {"reason": "Pausado manualmente", "manual": True})
    state["kill_active"] = True
    await update.message.reply_text("Bot pausado. /resume para reanudar.")

async def cmd_resume(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    state["kill_active"] = False
    await update.message.reply_text("Bot reanudado.")

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not _auth(update): return
    await update.message.reply_text(
        "POLYBOT — Comandos\n"
        "─────────────────\n"
        "/status     P&L y estado general\n"
        "/positions  Posiciones con precio en vivo\n"
        "/portfolio  Resumen total del portfolio\n"
        "/history    Ultimos 10 trades cerrados\n"
        "/pause      Pausar el bot\n"
        "/resume     Reanudar el bot\n"
        "/help       Esta ayuda"
    )

# ── Event bus listeners ───────────────────────────────────────────────────────
async def _listen(bot: Bot):
    async def on_opened(data: dict):
        data["_open_ts"] = time.time()
        state["open_positions"][data.get("token_id", "")] = data
        mode = " [SIM]" if CONFIG.dry_run else ""
        await bot.send_message(
            chat_id=CONFIG.telegram_chat_id,
            text=(
                f"TRADE ABIERTO{mode}\n"
                f"{data.get('asset','?')[:40]}\n"
                f"Dir:     {data.get('direction','?')}\n"
                f"Monto:   ${data.get('size_usdc', 0):.2f} USDC\n"
                f"Entrada: {data.get('entry_price', 0):.3f}\n"
                f"EV net:  +{data.get('ev_net', 0):.2%}\n"
                f"Estrat:  {data.get('strategy','?')}"
            )
        )

    async def on_closed(data: dict):
        tid = data.get("token_id", "")
        state["open_positions"].pop(tid, None)
        state["live_prices"].pop(tid, None)
        _record_closed(data, bot)

    async def on_kill(data: dict):
        state["kill_active"] = True
        await bot.send_message(
            chat_id=CONFIG.telegram_chat_id,
            text=f"KILL SWITCH ACTIVADO\n{data.get('reason', '?')}"
        )

    async def on_alert(data: dict):
        await bot.send_message(
            chat_id=CONFIG.telegram_chat_id,
            text=f"INFO: {data.get('message', '?')}"
        )

    await asyncio.gather(
        bus.subscribe("TRADE_OPENED", on_opened),
        bus.subscribe("TRADE_CLOSED", on_closed),
        bus.subscribe("KILL_SWITCH",  on_kill),
        bus.subscribe("ALERT",        on_alert),
    )

def _record_closed(data: dict, bot: Bot):
    """Register closed trade and send Telegram notification (fire-and-forget)."""
    state["closed_today"].append(data)
    pnl = data.get("pnl_usdc", 0)
    state["pnl_today"]        += pnl
    state["bankroll_current"] += pnl
    if pnl >= 0:
        state["wins"]   += 1
    else:
        state["losses"] += 1
    sign = "+" if pnl >= 0 else ""
    mark = "WIN" if pnl >= 0 else "LOSS"
    asyncio.create_task(bot.send_message(
        chat_id=CONFIG.telegram_chat_id,
        text=(
            f"{mark} — {data.get('asset','?')[:40]}\n"
            f"P&L:  {sign}${pnl:.2f} USDC\n"
            f"Dur:  {data.get('duration_s', 0):.0f}s\n"
            f"Exit: {data.get('exit_price', 0):.3f}"
        )
    ))

# ── Live position monitor ─────────────────────────────────────────────────────
async def _position_monitor(bot: Bot):
    """
    Polls Data API every MONITOR_INTERVAL seconds.
    - Updates live prices for unrealized P&L display
    - Detects resolved positions (price >= RESOLVED_THRESH or <= 0.05)
    - Sends WIN/LOSS notification automatically
    """
    await asyncio.sleep(15)  # wait for engine to open first trades
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                await _check_positions(session, bot)
            except Exception as e:
                logging.error(f"[MONITOR] {e}")
            await asyncio.sleep(MONITOR_INTERVAL)

async def _check_positions(session: aiohttp.ClientSession, bot: Bot):
    if not state["open_positions"]:
        return

    url = f"{DATA_API}/positions?user={WALLET}&sizeThreshold=0"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status != 200:
                logging.warning(f"[MONITOR] Data API {r.status}")
                return
            api_positions = await r.json()
    except Exception as e:
        logging.warning(f"[MONITOR] fetch error: {e}")
        return

    # Build lookup: token_id → api position
    api_by_token = {}
    for ap in (api_positions or []):
        tid = ap.get("asset") or ap.get("token_id") or ap.get("conditionId") or ""
        if tid:
            api_by_token[tid] = ap

    resolved = []
    for tid, pos in list(state["open_positions"].items()):
        ap = api_by_token.get(tid)
        if not ap:
            # Not found in API — might mean already resolved/empty
            continue

        current_price = float(ap.get("curPrice") or ap.get("price") or 0)
        if current_price > 0:
            state["live_prices"][tid] = current_price

        # Check resolution
        redeemable = ap.get("redeemable", False)
        outcome    = ap.get("outcome", "")
        size       = float(ap.get("size") or ap.get("currentValue") or 0)

        is_win  = current_price >= RESOLVED_THRESH or redeemable or outcome == "1"
        is_loss = current_price <= 0.05 and current_price > 0

        if is_win or is_loss:
            resolved.append((tid, pos, current_price, is_win))

    for tid, pos, exit_price, is_win in resolved:
        entry    = pos.get("entry_price", 0)
        size_usdc = pos.get("size_usdc", 0)
        shares   = size_usdc / entry if entry else 0
        pnl      = round(shares * (exit_price - entry), 2)
        dur      = round(time.time() - pos.get("_open_ts", time.time()), 0)

        closed_data = {
            **pos,
            "pnl_usdc":   pnl,
            "exit_price": exit_price,
            "duration_s": dur,
        }
        state["open_positions"].pop(tid, None)
        state["live_prices"].pop(tid, None)
        _record_closed(closed_data, bot)
        logging.info(f"[MONITOR] Resuelto {pos.get('asset','?')[:30]} exit={exit_price:.3f} pnl={pnl:+.2f}")

# ── Daily summary ─────────────────────────────────────────────────────────────
async def _daily_summary(bot: Bot):
    while True:
        now  = datetime.utcnow()
        secs = (23 - now.hour) * 3600 + (55 - now.minute) * 60 - now.second
        if secs < 0:
            secs += 86400
        await asyncio.sleep(secs)
        state["last_update"] = datetime.utcnow().strftime("%H:%M:%S UTC")
        await bot.send_message(
            chat_id=CONFIG.telegram_chat_id,
            text=f"RESUMEN DIARIO\n{_status_msg()}"
        )
        state.update({
            "pnl_today": 0.0, "wins": 0,
            "losses": 0, "closed_today": [],
        })

# ── Entry point ───────────────────────────────────────────────────────────────
async def start_notifier():
    await bus.connect()

    app = Application.builder().token(CONFIG.telegram_token).build()
    for cmd, fn in [
        ("start",     cmd_start),
        ("status",    cmd_status),
        ("positions", cmd_positions),
        ("portfolio", cmd_portfolio),
        ("history",   cmd_history),
        ("pause",     cmd_pause),
        ("resume",    cmd_resume),
        ("help",      cmd_help),
    ]:
        app.add_handler(CommandHandler(cmd, fn))

    bot = app.bot
    try:
        await bot.send_message(
            chat_id=CONFIG.telegram_chat_id,
            text=(
                f"POLYBOT INICIADO\n"
                f"Modo:    {'SIMULACION' if CONFIG.dry_run else 'LIVE'}\n"
                f"Bankroll: ${CONFIG.bankroll_usdc:.2f} USDC\n"
                f"Wallet:  {WALLET[:12]}...\n"
                f"/help para ver comandos"
            )
        )
    except Exception as e:
        logging.warning(f"[TELEGRAM] Startup message failed: {e}")

    await app.initialize()
    await app.updater.start_polling()
    await app.start()

    await asyncio.gather(
        _listen(bot),
        _position_monitor(bot),
        _daily_summary(bot),
    )
