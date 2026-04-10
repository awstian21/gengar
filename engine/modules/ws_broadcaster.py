"""
ws_broadcaster.py — GENGAR OS WebSocket Broadcast Server

Exposes a WebSocket endpoint at ws://0.0.0.0:8000/ws/stream
that the dashboard frontend consumes.

Message types emitted:
  {"type": "heartbeat",       "balance": ..., "pnl_session": ..., ...}
  {"type": "execution_log",   "action_type": "<action>", ...}
  {"type": "position_update", "open_positions": {...}}

action_type values (mapped to dashboard sounds):
  "[WIN]"           → WIN_CLOSE + streak sound
  "[LOSS]"          → LOSS_CLOSE
  "[KELLY_EXIT]"    → LOSS_CLOSE
  "[GENGAR]"        → TRADE_OPEN (copy_trader fill)
  "[GENGAR_ELITE]"  → TRADE_OPEN (elite_copy_trader fill)
  "[AUTO_BTC]"      → TRADE_OPEN (auto_btc fill)
  "[WEEKLY_CRYPTO]" → TRADE_OPEN (weekly crypto fill)
  "ORDER_FILLED"    → TRADE_OPEN (haunter/whale/arb/pattern fill)
  "[SIGNAL]"        → (signal indicator, no sound)
  "[SKIP]"          → (muted, no sound)

Architecture:
  - aiohttp WebSocket server (reuses existing aiohttp dependency)
  - Custom logging handler intercepts engine log lines → structured JSON
  - Singleton broadcaster.emit(msg) called from copy_trader, auto_btc, etc.
  - Periodic heartbeat every 5s with TG_STATE snapshot
"""

import asyncio
import json
import logging
import re
import time
from typing import Set

from aiohttp import web

# ── Singleton state ────────────────────────────────────────────────────────────
_clients: Set[web.WebSocketResponse] = set()
_loop: asyncio.AbstractEventLoop | None = None


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    if _loop is None:
        _loop = asyncio.get_event_loop()
    return _loop


async def _send_to_all(msg: dict) -> None:
    """Broadcast a JSON message to all connected dashboard clients."""
    if not _clients:
        return
    text = json.dumps(msg, default=str)
    dead = set()
    for ws in list(_clients):
        try:
            if not ws.closed:
                await ws.send_str(text)
            else:
                dead.add(ws)
        except Exception:
            dead.add(ws)
    _clients.difference_update(dead)


def emit(msg: dict) -> None:
    """
    Thread/coroutine-safe fire-and-forget broadcast.
    Call from anywhere in the engine — does not require await.
    """
    loop = _get_loop()
    if loop and not loop.is_closed():
        asyncio.run_coroutine_threadsafe(_send_to_all(msg), loop)


# ── WebSocket HTTP handler ─────────────────────────────────────────────────────

async def _ws_handler(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)

    _clients.add(ws)
    logging.info(f"[WS] Dashboard conectado ({len(_clients)} clientes)")

    # Send current state immediately on connect
    try:
        from engine.modules.tg_commands import TG_STATE
        from core.config import CONFIG
        await ws.send_str(json.dumps({
            "type": "heartbeat",
            **_build_heartbeat(TG_STATE, CONFIG),
        }, default=str))
    except Exception:
        pass

    try:
        async for msg in ws:
            pass  # Read-only — ignore any incoming messages
    except Exception:
        pass
    finally:
        _clients.discard(ws)
        logging.info(f"[WS] Dashboard desconectado ({len(_clients)} clientes)")

    return ws


# ── Heartbeat builder ──────────────────────────────────────────────────────────

def _build_heartbeat(tg_state: dict, config) -> dict:
    payload = {
        "balance":         tg_state.get("balance", 0.0),
        "pnl_session":     tg_state.get("pnl_session", 0.0),
        "wins":            tg_state.get("wins", 0),
        "losses":          tg_state.get("losses", 0),
        "kill_streak":     tg_state.get("kill_streak", 0),
        "kill_active":     tg_state.get("kill_active", False),
        "kills_today":     tg_state.get("kills_today", 0),
        "daily_pnl":       tg_state.get("daily_pnl", 0.0),
        "daily_goal":      tg_state.get("daily_goal", 5.0),
        "best_trade":      tg_state.get("best_trade", {}),
        "mode":            "SIMULACION" if config.dry_run else "LIVE",
        "open_count":      len(tg_state.get("open_positions", {})),
        "deployed_usdc":   sum(
            float(p.get("size_usdc", 0))
            for p in tg_state.get("open_positions", {}).values()
        ),
        "ts":              time.time(),
    }
    # BTC/ETH/SOL live prices for dashboard charts
    btc = tg_state.get("btc_price")
    eth = tg_state.get("eth_price")
    sol = tg_state.get("sol_price")
    if btc is not None:
        payload["btc_price"] = float(btc)
    if eth is not None:
        payload["eth_price"] = float(eth)
    if sol is not None:
        payload["sol_price"] = float(sol)
    return payload


# ── Periodic heartbeat coroutine ───────────────────────────────────────────────

async def _heartbeat_loop() -> None:
    """Broadcast TG_STATE snapshot every 5 seconds."""
    while True:
        await asyncio.sleep(5)
        if not _clients:
            continue
        try:
            from engine.modules.tg_commands import TG_STATE
            from core.config import CONFIG
            await _send_to_all({
                "type": "heartbeat",
                **_build_heartbeat(TG_STATE, CONFIG),
            })
            # Also emit open positions snapshot
            positions = TG_STATE.get("open_positions", {})
            if positions:
                await _send_to_all({
                    "type": "position_update",
                    "open_positions": {
                        k: {
                            "title":       v.get("title", ""),
                            "leader":      v.get("leader", ""),
                            "size_usdc":   v.get("size_usdc", 0),
                            "entry_price": v.get("entry_price", 0),
                            "ts":          v.get("ts", 0),
                        }
                        for k, v in list(positions.items())[:20]  # max 20
                    }
                })
        except Exception as e:
            logging.debug(f"[WS] Heartbeat error: {e}")


# ── Custom logging handler ─────────────────────────────────────────────────────

# Regex patterns to parse structured data from log lines
#
# ── WIN / LOSS ────────────────────────────────────────────────────────────────
# Primary (copy_trader profit monitor — catches ALL wallet positions):
_WIN_RE   = re.compile(r'\[PROFIT\].*\[WIN\].*?([A-Za-z0-9 /:.&\-]+?)\s+\+\$([0-9.]+)')
_LOSS_RE  = re.compile(r'\[PROFIT\].*\[LOSS\].*?([A-Za-z0-9 /:.&\-]+?)\s+\$-?([0-9.]+)')
# Secondary (per-strategy monitors — elite, haunter, pattern emit their own):
# Formats:  [GENGAR_ELITE] [WIN]  title  +$1.50
#           [HAUNTER] WIN BTC UP +$0.5000
#           [PATTERN] WIN title P&L=+1.20
_STRAT_WIN_RE  = re.compile(
    r'\[(GENGAR_ELITE|HAUNTER|PATTERN|AUTO_BTC|AUTO_SOL|AUTO_XRP)\].*?'
    r'(?:\[WIN\]|WIN\b).*?(?:\+?\$|P&L=\+?)([0-9.]+)'
)
_STRAT_LOSS_RE = re.compile(
    r'\[(GENGAR_ELITE|HAUNTER|PATTERN|AUTO_BTC|AUTO_SOL|AUTO_XRP)\].*?'
    r'(?:\[LOSS\]|LOSS\b).*?(?:\$-?|P&L=-?)([0-9.]+)'
)

# ── ORDER FILLS (triggers TRADE_OPEN sound) ───────────────────────────────────
# Matches: [GENGAR] ORDER FILLED, [GENGAR_ELITE] ORDER FILLED, [HAUNTER] ORDER FILLED,
#          [WHALE] ORDER FILLED, [ARB] ORDER FILLED, [ARB_SCAN] ORDER FILLED,
#          [PATTERN] ORDER FILLED, [HAUNTER] [SIM], [WHALE][SIM], [ARB] >> LATENCY ARB,
#          [ARB_SCAN][SIM], [PATTERN] DRY_RUN
_ORDER_FILL_RE = re.compile(
    r'\[(GENGAR|GENGAR_ELITE|HAUNTER|WHALE|ARB|ARB_SCAN|PATTERN|AUTO_BTC|AUTO_SOL|AUTO_XRP|WEEKLY_CRYPTO)\]'
    r'.*?(?:ORDER FILLED|\[SIM\]|DRY_RUN|>> LATENCY ARB|>> TRADE|COPIA)'
)

# ── KELLY EXIT / SKIP / SIGNAL ────────────────────────────────────────────────
_KELLY_EXIT_RE = re.compile(r'\[KELLY_EXIT\]')
_SKIP_RE  = re.compile(r'\[(?:GENGAR|GENGAR_ELITE|AUTO_BTC|AUTO_SOL|AUTO_XRP|LAT_ARB|ARB|ARB_SCAN|WHALE|HAUNTER|PATTERN)\] SKIP')
_SIGNAL_RE = re.compile(r'\[AUTO_BTC\].*SIGNAL (UP|DOWN)')


class WSBroadcastHandler(logging.Handler):
    """
    Intercepts Python logging records and emits structured
    WebSocket messages to connected dashboard clients.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
            ts  = record.created

            # ── [WIN] from copy_trader profit monitor ────────────────────────
            if '[PROFIT]' in msg and '[WIN]' in msg:
                m = _WIN_RE.search(msg)
                pnl = float(m.group(2)) if m else 0.0
                title = m.group(1).strip() if m else ""
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[WIN]",
                        "pnl_usdc":    pnl,
                        "market_name": title,
                        "market_id":   "",
                        "severity":    "success",
                        "message":     msg,
                        "timestamp":   ts,
                    }),
                    _get_loop(),
                )
                return

            # ── [LOSS] from copy_trader profit monitor ───────────────────────
            if '[PROFIT]' in msg and '[LOSS]' in msg:
                m = _LOSS_RE.search(msg)
                pnl = -float(m.group(2)) if m else 0.0
                title = m.group(1).strip() if m else ""
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[LOSS]",
                        "pnl_usdc":    pnl,
                        "market_name": title,
                        "market_id":   "",
                        "severity":    "error",
                        "message":     msg,
                        "timestamp":   ts,
                    }),
                    _get_loop(),
                )
                return

            # ── [WIN] from per-strategy monitors (elite, haunter, pattern) ───
            m = _STRAT_WIN_RE.search(msg)
            if m:
                strategy = m.group(1)
                pnl = float(m.group(2))
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[WIN]",
                        "pnl_usdc":    pnl,
                        "market_name": "",
                        "market_id":   "",
                        "severity":    "success",
                        "message":     msg,
                        "timestamp":   ts,
                        "strategy":    strategy,
                    }),
                    _get_loop(),
                )
                return

            # ── [LOSS] from per-strategy monitors ────────────────────────────
            m = _STRAT_LOSS_RE.search(msg)
            if m:
                strategy = m.group(1)
                pnl = -float(m.group(2))
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[LOSS]",
                        "pnl_usdc":    pnl,
                        "market_name": "",
                        "market_id":   "",
                        "severity":    "error",
                        "message":     msg,
                        "timestamp":   ts,
                        "strategy":    strategy,
                    }),
                    _get_loop(),
                )
                return

            # ── ORDER FILLED — trade execution (all strategies) ──────────────
            # Triggers TRADE_OPEN sound on dashboard.
            # Maps strategy prefix → action_type that useAudioTriggers expects:
            #   [GENGAR]       → "[GENGAR]"
            #   [GENGAR_ELITE] → "[GENGAR_ELITE]"
            #   [HAUNTER/WHALE/ARB/PATTERN/etc] → "ORDER_FILLED"
            m = _ORDER_FILL_RE.search(msg)
            if m:
                strategy = m.group(1)  # GENGAR, GENGAR_ELITE, HAUNTER, etc.
                action_map = {
                    "GENGAR":       "[GENGAR]",
                    "GENGAR_ELITE": "[GENGAR_ELITE]",
                    "AUTO_BTC":     "[AUTO_BTC]",
                    "WEEKLY_CRYPTO":"[WEEKLY_CRYPTO]",
                }
                action_type = action_map.get(strategy, "ORDER_FILLED")
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": action_type,
                        "pnl_usdc":    0.0,
                        "market_name": "",
                        "market_id":   "",
                        "severity":    "info",
                        "message":     msg[:150],
                        "timestamp":   ts,
                        "strategy":    strategy,
                    }),
                    _get_loop(),
                )
                return

            # ── KELLY_EXIT — dynamic EV sell ─────────────────────────────────
            if _KELLY_EXIT_RE.search(msg):
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[KELLY_EXIT]",
                        "pnl_usdc":    0.0,
                        "market_name": "",
                        "market_id":   "",
                        "severity":    "warning",
                        "message":     msg[:150],
                        "timestamp":   ts,
                    }),
                    _get_loop(),
                )
                return

            # ── AUTO_BTC SIGNAL ──────────────────────────────────────────────
            if '[AUTO_BTC]' in msg and 'SIGNAL' in msg:
                m = _SIGNAL_RE.search(msg)
                direction = m.group(1) if m else ""
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[SIGNAL]",
                        "pnl_usdc":    0.0,
                        "market_name": f"BTC {direction}",
                        "severity":    "signal",
                        "message":     msg[:120],
                        "timestamp":   ts,
                    }),
                    _get_loop(),
                )
                return

            # ── SKIP / low-priority ──────────────────────────────────────────
            if _SKIP_RE.search(msg):
                asyncio.run_coroutine_threadsafe(
                    _send_to_all({
                        "type":        "execution_log",
                        "action_type": "[SKIP]",
                        "pnl_usdc":    0.0,
                        "market_name": "",
                        "severity":    "muted",
                        "message":     msg[:100],
                        "timestamp":   ts,
                    }),
                    _get_loop(),
                )

        except Exception:
            pass  # Never crash the engine from a logging handler


# ── Server entrypoint ─────────────────────────────────────────────────────────

async def run(host: str = "0.0.0.0", port: int = 8000) -> None:
    """
    Start the WebSocket server and heartbeat loop.
    Add this coroutine to main.py's asyncio.gather().
    """
    global _loop
    _loop = asyncio.get_running_loop()

    # Attach our log handler to the root logger
    handler = WSBroadcastHandler()
    handler.setLevel(logging.INFO)
    logging.getLogger().addHandler(handler)

    app = web.Application()
    app.router.add_get("/ws/stream", _ws_handler)

    # CORS — allow browser connections from any origin (Vercel + localhost)
    async def _options_handler(request):
        return web.Response(headers={
            "Access-Control-Allow-Origin":  "*",
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        })
    app.router.add_route("OPTIONS", "/ws/stream", _options_handler)

    async def _redeem_handler(request: web.Request) -> web.Response:
        """REST endpoint so dashboard can trigger redeem scan."""
        try:
            from engine.modules.tg_commands import TG_STATE
            fn = TG_STATE.get("redeem_fn")
            if fn is None:
                return web.json_response({"ok": False, "error": "Redeem not available — engine initializing"})
            asyncio.create_task(fn())
            return web.json_response({"ok": True, "message": "Redeem scan triggered"})
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)})

    app.router.add_post("/api/redeem", _redeem_handler)
    app.router.add_route("OPTIONS", "/api/redeem", _options_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()

    logging.info(f"[WS] Servidor iniciado en ws://{host}:{port}/ws/stream")

    # Start heartbeat loop alongside server
    await _heartbeat_loop()
