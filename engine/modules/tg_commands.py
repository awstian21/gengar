"""
tg_commands.py — Comandos de Telegram integrados en el engine.

Sin Redis, sin proceso separado. Lee el estado directamente del engine.
Comandos: /status /positions /history /help /pause /resume /daily
"""

import asyncio
import logging
import time

import aiohttp
from eth_account import Account
from web3 import Web3

from core.config import CONFIG
from engine.modules.trade_journal import TradeJournal

_USDC_ADDR = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")
_USDC_ABI  = [{"inputs":[{"name":"account","type":"address"}],"name":"balanceOf",
               "outputs":[{"name":"","type":"uint256"}],"stateMutability":"view","type":"function"}]
_WALLET    = Account.from_key(CONFIG.poly_private_key).address

async def _fetch_wallet(session: aiohttp.ClientSession) -> dict:
    """Retorna balance USDC on-chain + valor de posiciones abiertas."""
    result = {"liquid": 0.0, "positions_value": 0.0, "redeemable": 0.0, "total": 0.0}
    try:
        w3   = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com",
                                      request_kwargs={"timeout": 8}))
        usdc = w3.eth.contract(address=_USDC_ADDR, abi=_USDC_ABI)
        loop = asyncio.get_event_loop()
        bal  = await loop.run_in_executor(None, lambda: usdc.functions.balanceOf(_WALLET).call())
        result["liquid"] = bal / 1e6
    except Exception:
        pass
    try:
        url = f"https://data-api.polymarket.com/positions?user={_WALLET}&sizeThreshold=0"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
            if r.status == 200:
                for p in (await r.json() or []):
                    price = float(p.get("curPrice") or 0)
                    size  = float(p.get("size") or 0)
                    if price >= 0.95:
                        result["redeemable"] += size
                    elif price > 0.05:
                        result["positions_value"] += size * price
    except Exception:
        pass
    result["total"] = result["liquid"] + result["positions_value"] + result["redeemable"]
    return result

# Journal singleton compartido con copy_trader y haunter
_journal: TradeJournal | None = None

def get_journal() -> TradeJournal:
    global _journal
    if _journal is None:
        _journal = TradeJournal()
    return _journal

# Estado compartido — copy_trader lo actualiza directamente
TG_STATE: dict = {
    "open_positions": {},   # token_id -> dict con info del trade
    "closed":         [],   # lista de trades cerrados (ultimos 50)
    "pnl_session":    0.0,
    "wins":           0,
    "losses":         0,
    "balance":        CONFIG.bankroll_usdc,
    "kill_active":    False,
    "leaders":        {},   # name -> {"spent": x, "budget": y}
    "redeem_fn":      None, # set by CopyTrader to trigger manual redeem scan
    # Gamification fields
    "kills_today":    0,    # wins today
    "kill_streak":    0,    # consecutive wins
    "daily_pnl":      0.0,  # P&L today
    "daily_goal":     5.0,  # $5 daily goal
    "session_start":  time.time(),
    "best_trade":     {"title": "", "pnl": 0.0},  # best trade today
    # WC Intelligence
    "wc_brain":       None, # set by main.py when WCBrain initializes
}

# Solo este user ID puede ejecutar acciones — los demas solo leen
_OWNER_ID = CONFIG.telegram_chat_id  # 1195920483 = @awstian

_BASE = f"https://api.telegram.org/bot{CONFIG.telegram_token}"
_CHAT = str(CONFIG.telegram_chat_id)
_last_update_id = 0
_reconnect_requested = False  # set by /reconnect command to force a session restart

# Read-only commands — accessible by anyone
_READ_CMDS = {"status", "wallet", "positions", "history", "stats", "budget", "help", "start", "daily", "reconnect"}


async def _send(text: str, session: aiohttp.ClientSession, chat_id: str | None = None) -> None:
    target = chat_id if chat_id is not None else _CHAT
    try:
        await session.post(
            f"{_BASE}/sendMessage",
            json={"chat_id": target, "text": text, "disable_web_page_preview": False},
            timeout=aiohttp.ClientTimeout(total=8),
        )
    except Exception as e:
        logging.debug(f"[TG] send error: {e}")


def _fmt_status() -> str:
    s    = TG_STATE
    pnl  = s["pnl_session"]
    sign = "+" if pnl >= 0 else ""
    t    = s["wins"] + s["losses"]
    wr   = (s["wins"] / t * 100) if t else 0
    mode = "SIMULACION" if CONFIG.dry_run else "LIVE"
    status = "!! KILL SWITCH !!" if s["kill_active"] else "Operando"

    unreal = 0.0
    open_capital = 0.0
    for pos in s["open_positions"].values():
        entry = pos.get("entry_price", 0)
        live  = pos.get("live_price", entry)
        size  = pos.get("size_usdc", 0)
        open_capital += size
        if entry:
            shares = size / entry
            unreal += shares * (live - entry)

    pnl_total   = round(pnl + unreal, 2)
    total_sign  = "+" if pnl_total >= 0 else ""
    unreal_sign = "+" if unreal >= 0 else ""

    lines = [
        f"POLYBOT [{mode}]",
        "=" * 30,
        f"Estado:      {status}",
        f"Balance:     ${s['balance']:.2f} USDC",
        f"Capital en juego: ${open_capital:.2f} ({len(s['open_positions'])} pos)",
        "─" * 30,
        f"P&L realizado: {sign}${pnl:.2f}",
        f"P&L flotante:  {unreal_sign}${unreal:.2f}",
        f"P&L total:     {total_sign}${abs(pnl_total):.2f}",
        "─" * 30,
        f"Trades: {t}  W:{s['wins']} L:{s['losses']}  WR:{wr:.0f}%",
    ]
    if s["leaders"]:
        lines.append("─" * 30)
        lines.append("Lideres:")
        for name, info in sorted(s["leaders"].items()):
            spent  = info.get("spent", 0.0)
            budget = info.get("budget", 0.0)
            pct    = int(spent / budget * 100) if budget else 0
            bar    = "#" * (pct // 10) + "-" * (10 - pct // 10)
            lines.append(f"  {name}: ${spent:.2f}/${budget:.2f} [{bar}]")

    # Posiciones por estrategia
    by_strat: dict = {}
    for pos in s["open_positions"].values():
        st = pos.get("strategy", "?")
        by_strat[st] = by_strat.get(st, 0) + 1
    if by_strat:
        lines.append("─" * 30)
        for st, n in sorted(by_strat.items()):
            lines.append(f"  {st}: {n} pos")

    return "\n".join(lines)


def _fmt_positions() -> str:
    pos = TG_STATE["open_positions"]
    if not pos:
        return "Sin posiciones abiertas."
    lines = [f"POSICIONES ABIERTAS ({len(pos)})", "=" * 34]
    for tid, p in pos.items():
        entry  = p.get("entry_price", 0)
        live   = p.get("live_price", entry)
        size   = p.get("size_usdc", 0)
        unreal = 0.0
        shares = 0.0
        if entry:
            shares = size / entry
            unreal = round(shares * (live - entry), 2)
        sign    = "+" if unreal >= 0 else "-"
        url     = p.get("market_url", "")
        age_s   = int(time.time() - p.get("_open_ts", time.time()))
        if age_s >= 3600:
            age_str = f"{age_s//3600}h{(age_s % 3600)//60}m"
        elif age_s >= 60:
            age_str = f"{age_s//60}m{age_s%60:02d}s"
        else:
            age_str = f"{age_s}s"

        mtype  = p.get("market_type", "?")
        strat  = p.get("strategy", "?")
        side   = p.get("side", "?")          # "YES" | "NO" | "?"
        leader = p.get("leader", "")         # líder en copy trading (vacío si es estrategia propia)
        p_win  = p.get("p_win_estimated", 0.0)

        # ── Línea 1: [ESTRATEGIA]  POSICIÓN @ precio  (líder si aplica)
        leader_tag = f"  via {leader}" if leader and leader.upper() not in (strat.upper(), "?") else ""
        header = f"[{strat}]  {side} @ ${entry:.3f}{leader_tag}"

        # ── Línea 2: Título del mercado (truncado)
        title = p.get("asset", "?")[:55]

        # ── Línea 3: Barra de probabilidad YES/NO basada en precio live
        yes_pct = max(0, min(100, int(round(live * 100))))
        no_pct  = 100 - yes_pct
        bar_yes = "#" * (yes_pct // 10)
        bar_no  = "-" * (no_pct // 10)
        # Resaltar el lado que compramos
        if side == "YES":
            prob_line = f"  >>YES {yes_pct}%[{bar_yes}{bar_no}]{no_pct}% NO"
        elif side == "NO":
            prob_line = f"  YES {yes_pct}%[{bar_yes}{bar_no}]{no_pct}% NO<<"
        else:
            prob_line = f"  YES {yes_pct}%[{bar_yes}{bar_no}]{no_pct}% NO"

        # ── Línea 4: Métricas financieras
        target_pnl = round(shares * (1.0 - entry), 2) if entry else 0
        p_est_str  = f" | p={p_win:.0%}" if p_win > 0 else ""
        metrics = (
            f"  ${size:.2f}  PnL:{sign}${abs(unreal):.2f}"
            f"  target:+${target_pnl:.2f}  {age_str}{p_est_str}"
        )

        block = "\n".join([
            header,
            f"  {title}",
            prob_line,
            metrics,
        ])
        if url:
            block += f"\n  {url}"
        lines.append(block)
    return "\n\n".join(lines)


def _fmt_history() -> str:
    closed = TG_STATE["closed"]
    if not closed:
        return "Sin trades cerrados en esta sesion."
    lines = [f"TRADES SESION ({len(closed)})", "─" * 22]
    for t in closed[-10:]:
        pnl  = t.get("pnl_usdc", 0)
        sign = "+" if pnl >= 0 else ""
        mark = "W" if pnl >= 0 else "L"
        lines.append(
            f"[{mark}] {t.get('asset','?')[:32]}\n"
            f"     {sign}${pnl:.2f}  @exit={t.get('exit_price',0):.3f}"
        )
    return "\n".join(lines)


def _fmt_stats() -> str:
    return get_journal().format_stats()


def _fmt_budget() -> str:
    j    = get_journal()
    s    = TG_STATE
    lines = ["PRESUPUESTOS (ajustados por WR)", "─" * 30]
    for name, info in sorted(s.get("leaders", {}).items()):
        mult  = j.budget_multiplier(name)
        spent = info.get("spent", 0.0)
        budg  = info.get("budget", 0.0)
        libre = max(0.0, budg - spent)
        wr    = j.win_rate(leader=name)
        wr_s  = f"{int(wr*100)}%" if j.count(leader=name) >= 5 else "—"
        lines.append(
            f"{name}: WR={wr_s} x{mult:.1f}  "
            f"${budg:.2f} (libre ${libre:.2f})"
        )
    if len(lines) == 2:
        lines.append("Sin datos de lideres aun.")
    return "\n".join(lines)


async def _fmt_wallet(session: aiohttp.ClientSession) -> str:
    w = await _fetch_wallet(session)
    start = CONFIG.bankroll_usdc  # punto de referencia de config
    delta  = w["total"] - start
    sign   = "+" if delta >= 0 else ""
    lines  = [
        f"BILLETERA — {_WALLET[:10]}...{_WALLET[-6:]}",
        "=" * 30,
        f"USDC liquido:     ${w['liquid']:.2f}",
        f"Posiciones (val): ${w['positions_value']:.2f}",
        f"Redimible hoy:    ${w['redeemable']:.2f}",
        "─" * 30,
        f"TOTAL estimado:   ${w['total']:.2f}",
        f"vs inicio ${start:.0f}:    {sign}${delta:.2f}  ({sign}{delta/start*100:.1f}%)",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Gamification helpers
# ---------------------------------------------------------------------------

def _kill_announcement(wins_today: int, streak: int, pnl: float) -> str:
    """Return a Dota-style kill message based on today's win count."""
    s = TG_STATE
    session_pnl = s["pnl_session"]
    daily_pnl   = s["daily_pnl"]
    daily_goal  = s["daily_goal"]

    if wins_today == 1:
        msg = f"FIRST BLOOD! +${pnl:.2f}"
    elif wins_today == 2:
        msg = f"DOUBLE KILL! Session: +${session_pnl:.2f}"
    elif wins_today == 3:
        msg = "TRIPLE KILL! The enemy is being dominated!"
    elif wins_today == 4:
        msg = "QUADRA KILL! Unstoppable!"
    elif wins_today == 5:
        msg = "PENTA KILL! LEGENDARY!"
    else:
        msg = f"RAMPAGE! GOD-LIKE! +${daily_pnl:.2f} today"

    if streak >= 3:
        msg += " | KILLING SPREE!"

    if daily_goal > 0 and daily_pnl >= daily_goal:
        msg += " | DAILY GOAL ACHIEVED!"

    return msg


def _progress_bar(value: float, total: float, width: int = 10) -> str:
    """Return ASCII progress bar like [####------]."""
    if total <= 0:
        filled = 0
    else:
        filled = min(width, int(round(value / total * width)))
    return "[" + "#" * filled + "-" * (width - filled) + "]"


def _fmt_daily() -> str:
    s      = TG_STATE
    kills  = s["kills_today"]
    deaths = s.get("losses", 0)  # cumulative session losses used as proxy
    kd     = kills / deaths if deaths else float(kills)
    dpnl   = s["daily_pnl"]
    goal   = s["daily_goal"]
    streak = s["kill_streak"]
    pct    = min(100, int(dpnl / goal * 100)) if goal > 0 else 0
    bar    = _progress_bar(dpnl, goal)
    best   = s.get("best_trade", {})
    best_title = best.get("title", "—")[:32]
    best_pnl   = best.get("pnl", 0.0)
    sign       = "+" if dpnl >= 0 else ""

    lines = [
        "TODAY'S BATTLE",
        "=" * 26,
        f"Kills (wins):     {kills}",
        f"Deaths (losses):  {deaths}",
        f"K/D Ratio:        {kd:.1f}",
        f"Daily P&L:        {sign}${dpnl:.2f}",
        f"Daily Goal: ${goal:.2f} {bar} {pct}%",
        f"Kill Streak:      {streak} consecutive",
        "=" * 26,
        f"Top kill: {best_title} +${best_pnl:.2f}",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public API — called by copy_trader.py
# ---------------------------------------------------------------------------

def record_win(title: str, pnl: float) -> str:
    """
    Record a winning trade. Updates gamification state and returns the
    kill announcement string. Call this from copy_trader when closing a
    profitable position.
    """
    s = TG_STATE
    s["kills_today"] += 1
    s["kill_streak"] += 1
    s["daily_pnl"]   += pnl

    best = s.get("best_trade", {"title": "", "pnl": 0.0})
    if pnl > best.get("pnl", 0.0):
        s["best_trade"] = {"title": title, "pnl": pnl}

    return _kill_announcement(s["kills_today"], s["kill_streak"], pnl)


def record_loss(title: str, pnl: float) -> str:
    """
    Record a losing trade. Resets kill streak, updates daily P&L.
    Returns a simple loss message. Call this from copy_trader when
    closing a losing position.
    """
    s = TG_STATE
    s["kill_streak"] = 0
    s["daily_pnl"]  += pnl  # pnl is expected negative here

    loss_val = abs(pnl)
    return f"DEATH. -{loss_val:.2f} | Streak reset."


# ---------------------------------------------------------------------------
# Command handler
# ---------------------------------------------------------------------------

async def _handle(text: str, sender_id: int,
                  session: aiohttp.ClientSession,
                  reply_chat: str | None = None) -> None:
    is_owner = (sender_id == _OWNER_ID)
    cmd = text.strip().lower().split()[0].lstrip("/").split("@")[0]

    # Determine where to send the reply:
    # - if the message came from outside _CHAT, reply to that chat directly
    # - otherwise use the default _send which targets _CHAT
    target = reply_chat if reply_chat and reply_chat != _CHAT else None

    async def reply(msg: str) -> None:
        await _send(msg, session, chat_id=target)

    # -- Read-only commands (available to everyone) --------------------------
    if cmd == "status":
        await reply(_fmt_status())
    elif cmd == "wallet":
        await reply(await _fmt_wallet(session))
    elif cmd == "positions":
        await reply(_fmt_positions())
    elif cmd == "history":
        await reply(_fmt_history())
    elif cmd == "stats":
        await reply(_fmt_stats())
    elif cmd == "budget":
        await reply(_fmt_budget())
    elif cmd == "daily":
        await reply(_fmt_daily())
    elif cmd in ("wc", "wc_status", "mundial"):
        brain = TG_STATE.get("wc_brain")
        if brain:
            await reply(brain.get_status())
        else:
            await reply("WCBrain no disponible (arrancando o deshabilitado).")
    elif cmd in ("start", "help"):
        if is_owner:
            help_txt = (
                "POLYBOT — Comandos\n"
                "─────────────────\n"
                "/status     P&L y estado general\n"
                "/positions  Posiciones abiertas\n"
                "/history    Ultimos 10 trades cerrados\n"
                "/stats      Win rate por lider y tipo\n"
                "/wallet     Balance real on-chain\n"
                "/budget     Presupuestos con multiplicadores\n"
                "/daily      Resumen del dia (kills/deaths/P&L)\n"
                "/wc         Mundial 2026 + Copa + NBA status\n"
                "/redeem     Redimir ganancias bloqueadas ahora\n"
                "/pause      Pausar el bot\n"
                "/resume     Reanudar el bot\n"
                "/reconnect  Reconectar Telegram sin reiniciar\n"
                "/help       Esta ayuda"
            )
        else:
            help_txt = (
                "POLYBOT — Vista de solo lectura\n"
                "─────────────────────────────\n"
                "/status     Estado general\n"
                "/wallet     Balance on-chain\n"
                "/positions  Posiciones abiertas\n"
                "/history    Trades recientes\n"
                "/stats      Win rate por lider\n"
                "/daily      Resumen del dia (kills/deaths/P&L)\n"
                "/reconnect  Reconectar Telegram sin reiniciar"
            )
        await reply(help_txt)

    elif cmd == "reconnect":
        global _reconnect_requested
        _reconnect_requested = True
        await reply("Reconectando Telegram... session will restart in ~5s.")

    # -- Action commands — owner only ----------------------------------------
    elif not is_owner:
        await reply(
            "Acceso denegado. Solo el propietario puede ejecutar acciones.",
        )
    elif cmd == "pause":
        TG_STATE["kill_active"] = True
        await reply("Bot PAUSADO. /resume para reanudar.")
    elif cmd == "resume":
        TG_STATE["kill_active"] = False
        await reply("Bot REANUDADO.")
    elif cmd == "redeem":
        fn = TG_STATE.get("redeem_fn")
        if fn is None:
            await reply("Funcion de redimir no disponible aun. Espera que el bot arranque.")
        else:
            await reply("Escaneando posiciones para redimir...")
            try:
                asyncio.create_task(fn())
                await reply("Scan de redenciones lanzado. Revisa /positions en 30s.")
            except Exception as e:
                await reply(f"Error al lanzar redenciones: {e}")


# ---------------------------------------------------------------------------
# Scheduled 2-hour status broadcast
# ---------------------------------------------------------------------------

async def _scheduled_status(session: aiohttp.ClientSession) -> None:
    """Broadcast combined status+positions to _CHAT every 2 hours."""
    _INTERVAL = 2 * 60 * 60  # 2 hours in seconds
    await asyncio.sleep(_INTERVAL)  # first fire after 2h, not immediately
    while True:
        try:
            if not TG_STATE.get("kill_active", False):
                combined = _fmt_status() + "\n\n" + _fmt_positions()
                await _send(combined, session)
        except Exception as e:
            logging.debug(f"[TG] scheduled status error: {e}")
        await asyncio.sleep(_INTERVAL)


# ---------------------------------------------------------------------------
# Main run loop
# ---------------------------------------------------------------------------

async def _poll_loop(session: aiohttp.ClientSession) -> bool:
    """
    Inner polling loop. Returns True if a reconnect was requested (/reconnect
    command or recoverable connection error), False on CancelledError.
    Runs until a reconnect condition is triggered or the task is cancelled.
    """
    global _last_update_id, _reconnect_requested
    _consecutive_errors = 0

    while True:
        # /reconnect command was issued — signal outer loop to recreate session
        if _reconnect_requested:
            _reconnect_requested = False
            logging.info("[TG] Reconnect requested — restarting session")
            return True

        try:
            params = {"timeout": 20, "offset": _last_update_id + 1,
                      "allowed_updates": ["message"]}
            async with session.get(
                f"{_BASE}/getUpdates",
                params=params,
                timeout=aiohttp.ClientTimeout(total=25),
            ) as r:
                if r.status == 401:
                    logging.error("[TG] Bot token invalid (401) — stopping poll loop")
                    return False
                if r.status != 200:
                    logging.warning(f"[TG] getUpdates returned HTTP {r.status}, retrying in 5s")
                    _consecutive_errors += 1
                    await asyncio.sleep(5)
                    continue
                data = await r.json()
                _consecutive_errors = 0  # reset on success

            for upd in data.get("result", []):
                _last_update_id = upd["update_id"]
                msg       = upd.get("message", {})
                chat_id   = str(msg.get("chat", {}).get("id", ""))
                sender_id = msg.get("from", {}).get("id", 0)
                text      = msg.get("text", "")

                if not text.startswith("/"):
                    continue

                cmd = text.strip().lower().split()[0].lstrip("/").split("@")[0]

                # Read-only commands are open to anyone
                if cmd in _READ_CMDS:
                    asyncio.create_task(
                        _handle(text, sender_id, session, reply_chat=chat_id)
                    )
                    continue

                # Action commands: only allow from owner, regardless of chat
                if sender_id != _OWNER_ID:
                    # Silently drop action attempts from non-owners outside our chat
                    if chat_id == _CHAT:
                        asyncio.create_task(
                            _handle(text, sender_id, session, reply_chat=chat_id)
                        )
                    continue

                asyncio.create_task(
                    _handle(text, sender_id, session, reply_chat=chat_id)
                )

        except asyncio.CancelledError:
            return False
        except (aiohttp.ClientConnectorError, aiohttp.ServerDisconnectedError,
                aiohttp.ClientOSError, aiohttp.ClientPayloadError) as e:
            # Network-level errors — force a full session recreation
            _consecutive_errors += 1
            logging.warning(f"[TG] Connection error (#{_consecutive_errors}): {e} — reconnecting in 5s")
            await asyncio.sleep(5)
            return True  # signal outer loop to create a new session
        except Exception as e:
            _consecutive_errors += 1
            backoff = min(5 * _consecutive_errors, 60)
            logging.debug(f"[TG] poll error (#{_consecutive_errors}): {e} — retry in {backoff}s")
            await asyncio.sleep(backoff)


async def run() -> None:
    """Long-poll Telegram para responder comandos. Corre dentro del engine.

    Outer reconnect loop: recreates the aiohttp.ClientSession on connection
    errors or when /reconnect is issued, without restarting the engine process.
    """
    if not CONFIG.telegram_token or not CONFIG.telegram_chat_id:
        logging.warning("[TG] Token o chat_id no configurados — comandos desactivados")
        return

    logging.info("[TG] Comandos activos")
    _status_task: asyncio.Task | None = None

    while True:
        try:
            async with aiohttp.ClientSession() as session:
                # (Re)start the scheduled 2-hour status broadcast
                if _status_task is None or _status_task.done():
                    _status_task = asyncio.create_task(_scheduled_status(session))

                should_reconnect = await _poll_loop(session)
                # Cancel the status task so it gets restarted with the new session
                if _status_task and not _status_task.done():
                    _status_task.cancel()
                    _status_task = None

                if not should_reconnect:
                    # CancelledError or fatal error — stop entirely
                    return

            logging.info("[TG] Session closed — reconnecting in 5s")
            await asyncio.sleep(5)

        except asyncio.CancelledError:
            if _status_task and not _status_task.done():
                _status_task.cancel()
            return
        except Exception as e:
            logging.warning(f"[TG] Outer run error: {e} — restarting in 5s")
            await asyncio.sleep(5)
