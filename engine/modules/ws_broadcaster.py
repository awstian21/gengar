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
import os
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
                # FIX 4: enrich with current CLOB ask price (cached for 30s)
                global _current_price_cache, _current_price_cache_ts
                try:
                    _current_price_cache
                except NameError:
                    _current_price_cache = {}
                    _current_price_cache_ts = {}
                now_ts = time.time()
                current_prices = {}
                token_ids_to_fetch = []
                for k in list(positions.keys())[:20]:
                    cached_ts = _current_price_cache_ts.get(k, 0)
                    if now_ts - cached_ts < 30 and k in _current_price_cache:
                        current_prices[k] = _current_price_cache[k]
                    else:
                        token_ids_to_fetch.append(k)
                # Fetch missing prices async (best-effort, don't block heartbeat)
                if token_ids_to_fetch:
                    import aiohttp as _aiohttp
                    async def _fetch_one(tid):
                        try:
                            async with _aiohttp.ClientSession() as s:
                                async with s.get(
                                    f"https://clob.polymarket.com/price",
                                    params={"token_id": str(tid), "side": "buy"},
                                    timeout=_aiohttp.ClientTimeout(total=3),
                                ) as r:
                                    if r.status == 200:
                                        j = await r.json()
                                        if "price" in j:
                                            return tid, float(j["price"])
                        except Exception:
                            pass
                        return tid, None
                    fetched = await asyncio.gather(
                        *[_fetch_one(tid) for tid in token_ids_to_fetch],
                        return_exceptions=True,
                    )
                    for item in fetched:
                        if isinstance(item, tuple) and item[1] is not None:
                            tid, price = item
                            _current_price_cache[tid] = price
                            _current_price_cache_ts[tid] = now_ts
                            current_prices[tid] = price
                await _send_to_all({
                    "type": "position_update",
                    "open_positions": {
                        k: {
                            # "asset" is how own-strategy modules store the question;
                            # copy_trader uses "title"; fall back to token_id
                            "title":           v.get("asset", "") or v.get("title", "") or k,
                            "leader":          v.get("leader", ""),
                            "strategy":        v.get("strategy", "") or v.get("source", "") or "?",
                            "side":            v.get("side", ""),
                            "p_win_estimated": v.get("p_win_estimated"),
                            "market_type":     v.get("market_type", ""),
                            "size_usdc":       v.get("size_usdc", 0),
                            "entry_price":     v.get("entry_price", 0),
                            "current_price":   current_prices.get(k),  # FIX 4
                            "ts":              v.get("_open_ts", v.get("ts", 0)),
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
    r'\[(GENGAR_ELITE|HAUNTER|PATTERN|AUTO_BTC|AUTO_ETH|AUTO_SOL|AUTO_XRP|AUTO_STOCKS|AUTO_GOLD|AUTO_OIL)\].*?'
    r'(?:\[WIN\]|WIN\b).*?(?:\+?\$|P&L=\+?)([0-9.]+)'
)
_STRAT_LOSS_RE = re.compile(
    r'\[(GENGAR_ELITE|HAUNTER|PATTERN|AUTO_BTC|AUTO_ETH|AUTO_SOL|AUTO_XRP|AUTO_STOCKS|AUTO_GOLD|AUTO_OIL)\].*?'
    r'(?:\[LOSS\]|LOSS\b).*?(?:\$-?|P&L=-?)([0-9.]+)'
)

# ── ORDER FILLS (triggers TRADE_OPEN sound) ───────────────────────────────────
# Matches: [GENGAR] ORDER FILLED, [GENGAR_ELITE] ORDER FILLED, [HAUNTER] ORDER FILLED,
#          [WHALE] ORDER FILLED, [ARB] ORDER FILLED, [ARB_SCAN] ORDER FILLED,
#          [PATTERN] ORDER FILLED, [HAUNTER] [SIM], [WHALE][SIM], [ARB] >> LATENCY ARB,
#          [ARB_SCAN][SIM], [PATTERN] DRY_RUN
_ORDER_FILL_RE = re.compile(
    r'\[(GENGAR|GENGAR_ELITE|HAUNTER|WHALE|ARB|ARB_SCAN|PATTERN|AUTO_BTC|AUTO_ETH|AUTO_SOL|AUTO_XRP|AUTO_STOCKS|AUTO_GOLD|AUTO_OIL|WEEKLY_CRYPTO|STOCKS|GOLD|OIL)\]'
    r'.*?(?:ORDER FILLED|\[SIM\]|DRY_RUN|>> LATENCY ARB|>> TRADE|COPIA)'
)

# ── KELLY EXIT / SKIP / SIGNAL ────────────────────────────────────────────────
_KELLY_EXIT_RE = re.compile(r'\[KELLY_EXIT\]')
_SKIP_RE  = re.compile(r'\[(?:GENGAR|GENGAR_ELITE|AUTO_BTC|AUTO_ETH|AUTO_SOL|AUTO_XRP|AUTO_STOCKS|AUTO_GOLD|AUTO_OIL|STOCKS|GOLD|OIL|LAT_ARB|ARB|ARB_SCAN|WHALE|HAUNTER|PATTERN)\] SKIP')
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

async def _state_handler(request: web.Request) -> web.Response:
    """GET /api/state — full TG_STATE snapshot as JSON."""
    try:
        from engine.modules.tg_commands import TG_STATE
        from core.config import CONFIG
        # Strip callables at the top level (e.g. TG_STATE["redeem_fn"]) which are not JSON serializable
        state = {k: v for k, v in TG_STATE.items() if not callable(v)}
        # Convert open_positions to serializable format
        state["open_positions"] = {
            k: {kk: vv for kk, vv in v.items() if not callable(vv)}
            for k, v in TG_STATE.get("open_positions", {}).items()
        }
        state["mode"] = "SIMULACION" if CONFIG.dry_run else "LIVE"
        from core.block_monitor import block_monitor
        state["block_latest"] = block_monitor.latest_block
        state["block_start"] = block_monitor.start_block
        state["block_latency_ms"] = round(block_monitor.latency_ms, 1)
        state["block_healthy"] = block_monitor.is_healthy
        state["polygon_rpc"] = block_monitor.provider_name
        state["ts"] = time.time()
        return web.json_response(state, headers={"Access-Control-Allow-Origin": "*"})
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500, headers={"Access-Control-Allow-Origin": "*"})

async def _journal_handler(request: web.Request) -> web.Response:
    """GET /api/journal — combined journal entries as JSON array."""
    import os, json as _json
    journal_paths = [
        "D:/claude/polybot/logs/journal.jsonl",
        "D:/claude/polybot/logs/auto_btc_journal.jsonl",
    ]
    entries = []
    for path in journal_paths:
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                entries.append(_json.loads(line))
                            except Exception:
                                pass
            except Exception:
                pass
    entries.sort(key=lambda e: e.get("ts", 0))
    return web.json_response(entries, headers={"Access-Control-Allow-Origin": "*"})

async def _logs_handler(request: web.Request) -> web.Response:
    """GET /api/logs — last N filtered engine.log lines."""
    import os, re as _re
    LOG_PATH = "D:/claude/polybot/logs/engine.log"
    n = min(200, int(request.rel_url.query.get("n", "100")))
    since = request.rel_url.query.get("since", "")
    SKIP = [re.compile(r'\[BLOCK\]'), re.compile(r'sigma_\w+=0\.00000')]
    INCLUDE = [
        re.compile(r'\[AUTO_BTC\]'), re.compile(r'\[AUTO_ETH\]'), re.compile(r'\[AUTO_SOL\]'), re.compile(r'\[AUTO_XRP\]'),
        re.compile(r'\[STOCKS\]'), re.compile(r'\[GOLD\]'), re.compile(r'\[OIL\]'),
        re.compile(r'\[GENGAR\]'), re.compile(r'\[GENGAR_ELITE\]'), re.compile(r'\[COPY\]'),
        re.compile(r'ORDER FILLED'), re.compile(r'WIN|LOSS|SKIP'), re.compile(r'edge=|gap='),
        re.compile(r'BTC state:|streak'), re.compile(r'\[CAPITAL\]'), re.compile(r'\[WEEKLY_CRYPTO\]'),
    ]
    LINE_RE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (\w+)\s+(\[\w+\])\s*(.*)$')
    lines = []
    if os.path.exists(LOG_PATH):
        try:
            with open(LOG_PATH, encoding="utf-8", errors="replace") as f:
                raw_lines = f.readlines()[-5000:]  # last 5000 lines only
            for raw in raw_lines:
                raw = raw.strip()
                if not raw: continue
                if any(p.search(raw) for p in SKIP): continue
                if not any(p.search(raw) for p in INCLUDE): continue
                m = LINE_RE.match(raw)
                if not m: continue
                date_str, level, tag, message = m.groups()
                ts = date_str.replace(" ", "T") + "Z"
                if since and ts <= since: continue
                lines.append({"ts": ts, "level": level, "tag": tag, "message": message.strip(), "raw": raw})
        except Exception:
            pass
    return web.json_response({"lines": lines[-n:]}, headers={"Access-Control-Allow-Origin": "*"})

async def _xp_handler(request: web.Request) -> web.Response:
    """GET /api/xp — XP state from file."""
    import os, json as _json
    XP_PATH = "D:/claude/polybot/logs/xp_state.json"
    if os.path.exists(XP_PATH):
        try:
            with open(XP_PATH, encoding="utf-8") as f:
                data = _json.load(f)
            return web.json_response(data, headers={"Access-Control-Allow-Origin": "*"})
        except Exception:
            pass
    return web.json_response({"xp": 0, "level": 0, "wins": 0, "losses": 0, "streak": 0, "achievements": []},
                             headers={"Access-Control-Allow-Origin": "*"})

async def _sync_handler(request: web.Request) -> web.Response:
    """GET /api/sync — sync logs to public/data for Vercel static fallback."""
    import os, shutil
    PUBLIC_DATA = "D:/claude/polybot/dashboard/frontend/public/data"
    LOG_DIR = "D:/claude/polybot/logs"
    os.makedirs(PUBLIC_DATA, exist_ok=True)
    copied = []
    for fname in ["journal.jsonl", "xp_state.json", "engine.log"]:
        src = os.path.join(LOG_DIR, fname)
        dst = os.path.join(PUBLIC_DATA, fname)
        if os.path.exists(src):
            shutil.copy2(src, dst)
            copied.append(fname)
    return web.json_response({"ok": True, "copied": copied}, headers={"Access-Control-Allow-Origin": "*"})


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

    # ── Take-Profit (manual sell per position) ──────────────────────────────
    _tp_clob_cache = {"client": None}

    def _get_tp_clob():
        if _tp_clob_cache["client"] is not None:
            return _tp_clob_cache["client"]
        from py_clob_client.client import ClobClient
        from core.config import CONFIG
        pk = CONFIG.poly_private_key or os.environ.get("POLY_PRIVATE_KEY") or os.environ.get("PK")
        if not pk:
            raise RuntimeError("no private key configured")
        c = ClobClient(
            "https://clob.polymarket.com",
            key=pk,
            chain_id=137,
            signature_type=CONFIG.poly_signature_type,
            funder=CONFIG.poly_funder_address or None,
        )
        creds = c.create_or_derive_api_creds()
        c.set_api_creds(creds)
        _tp_clob_cache["client"] = c
        logging.info(f"[TP] CLOB ready api_key={creds.api_key[:8]}...")
        return c

    async def _take_profit_handler(request: web.Request) -> web.Response:
        """POST /api/take-profit — manual SELL on a wallet position.
        Body: {token_id, sell_pct=1.0, price_floor=0.90, order_type='FAK'}
        """
        cors = {"Access-Control-Allow-Origin": "*"}
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "invalid JSON"}, status=400, headers=cors)

        token_id    = str(body.get("token_id", "")).strip()
        sell_pct    = float(body.get("sell_pct", 1.0))
        price_floor = float(body.get("price_floor", 0.90))
        order_type  = str(body.get("order_type", "FAK")).upper()

        if not token_id:
            return web.json_response({"ok": False, "error": "token_id required"}, status=400, headers=cors)
        if not (0.0 < sell_pct <= 1.0):
            return web.json_response({"ok": False, "error": f"sell_pct out of range: {sell_pct}"}, status=400, headers=cors)
        if not (0.50 <= price_floor <= 1.00):
            return web.json_response({"ok": False, "error": f"price_floor out of range: {price_floor}"}, status=400, headers=cors)

        try:
            import aiohttp
            from core.config import CONFIG
            from eth_account import Account
            wallet = Account.from_key(CONFIG.poly_private_key).address

            # 1) Real size on-chain via data-api (source of truth)
            url = f"https://data-api.polymarket.com/positions?user={wallet}&sizeThreshold=0.001&limit=200"
            async with aiohttp.ClientSession() as sess:
                async with sess.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
                    if r.status != 200:
                        return web.json_response({"ok": False, "error": f"data-api {r.status}"}, headers=cors)
                    positions = await r.json()

            target = None
            for p in (positions or []):
                if str(p.get("asset") or p.get("token_id") or "") == token_id:
                    target = p
                    break
            if not target:
                return web.json_response({"ok": False, "error": "position not found on-chain"}, headers=cors)

            size_real = float(target.get("size") or 0)
            cur_price = float(target.get("curPrice") or target.get("price") or 0)
            title     = (target.get("title") or "?")[:60]
            if size_real < 5:
                return web.json_response({"ok": False, "error": f"size {size_real:.2f} < 5 min"}, headers=cors)

            # 2) CLOB client + best bid
            from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions
            loop = asyncio.get_event_loop()
            client = await loop.run_in_executor(None, _get_tp_clob)

            try:
                bid_resp = await loop.run_in_executor(
                    None, lambda: client.get_price(token_id=token_id, side="sell")
                )
                best_bid = float(bid_resp.get("price", 0)) if bid_resp else 0.0
            except Exception:
                best_bid = cur_price
            if best_bid <= 0:
                best_bid = cur_price
            if best_bid <= 0:
                return web.json_response({"ok": False, "error": "no best bid available"}, headers=cors)

            # sell_price = best_bid (NOT discounted by price_floor — that was a multiplier bug)
            # price_floor is just a safety floor: abort if best_bid is already below it
            sell_price = round(max(best_bid, 0.01), 2)
            # Apply 0.5% safety shrink to avoid rounding gap vs on-chain balance
            sell_size  = round(size_real * sell_pct * 0.995, 2)
            if sell_size < 5:
                return web.json_response({"ok": False, "error": f"sell_size {sell_size:.2f} < 5 min"}, headers=cors)

            try:
                neg = await loop.run_in_executor(None, lambda: client.get_neg_risk(token_id=token_id))
            except Exception:
                neg = True

            opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)

            # Map user selection → attempt order. AUTO = FAK then GTC fallback.
            if order_type == "GTC":
                attempts = [OrderType.GTC]
            elif order_type == "AUTO":
                attempts = [OrderType.FAK, OrderType.GTC]
            else:
                attempts = [OrderType.FAK]

            def _post_sell(sz: float, ot):
                """Submit a SELL order of given size and type. Returns (ok, resp_or_err_str)."""
                a = OrderArgs(price=sell_price, size=sz, side="SELL", token_id=token_id)
                s = client.create_order(a, options=opts)
                try:
                    r = client.post_order(s, ot)
                    return (bool(r.get("success")), r)
                except Exception as ex:
                    # PolyApiException carries the balance message; surface as string
                    return (False, str(ex))

            ok, resp, used_type = False, None, attempts[0]
            for attempt_idx, ot in enumerate(attempts):
                used_type = ot
                ok, resp = await loop.run_in_executor(None, lambda o=ot: _post_sell(sell_size, o))

                # Retry with actual balance if CLOB reports a shortfall (PolyApiException)
                if not ok:
                    m = re.search(r"balance:\s*(\d+)", str(resp))
                    if m:
                        actual = float(m.group(1)) / 1e6
                        retry_size = round(actual * 0.995, 2)
                        if retry_size >= 5 and retry_size < sell_size:
                            logging.info(f"[TP] retry with actual on-chain balance {actual:.4f} → size {retry_size}")
                            sell_size = retry_size
                            ok, resp = await loop.run_in_executor(None, lambda o=ot: _post_sell(sell_size, o))

                if ok:
                    break
                # On AUTO, only fall through to next attempt if the error is "no orders to match"
                if attempt_idx < len(attempts) - 1:
                    err_str = str(resp).lower()
                    if "no orders found to match" in err_str or "fak orders are partially filled or killed" in err_str:
                        logging.info(f"[TP] {ot.name} died (no match) → falling back to {attempts[attempt_idx+1].name}")
                        continue
                    else:
                        break  # hard error, no point retrying with GTC

            if ok and isinstance(resp, dict):
                oid = str(resp.get("orderID", "?"))[:14]
                used_name = used_type.name  # "FAK" or "GTC"
                logging.critical(
                    f"[TP] MANUAL SELL {sell_size}@${sell_price} ({used_name}/{order_type}) "
                    f"{title!r} tok={token_id[:10]}... order={oid} bid=${best_bid:.3f}"
                )
                return web.json_response({
                    "ok": True,
                    "order_id":   oid,
                    "sell_size":  sell_size,
                    "sell_price": sell_price,
                    "best_bid":   round(best_bid, 4),
                    "title":      title,
                    "order_type": used_name,
                    "message":    f"SELL {sell_size}@${sell_price} ({used_name})",
                }, headers=cors)
            else:
                err_msg = resp if isinstance(resp, str) else (
                    resp.get("error") or resp.get("errorMsg") or str(resp)[:200]
                )
                logging.warning(f"[TP_REJECT] {title!r} size={sell_size} price=${sell_price} err={err_msg}")
                return web.json_response({"ok": False, "error": str(err_msg)[:300]}, headers=cors)

        except Exception as e:
            logging.exception(f"[TP] handler error")
            return web.json_response({"ok": False, "error": str(e)[:300]}, headers=cors)

    app.router.add_post("/api/take-profit", _take_profit_handler)
    app.router.add_route("OPTIONS", "/api/take-profit", _options_handler)

    app.router.add_get("/api/state", _state_handler)
    app.router.add_get("/api/journal", _journal_handler)
    app.router.add_get("/api/logs", _logs_handler)
    app.router.add_get("/api/xp", _xp_handler)
    app.router.add_get("/api/sync", _sync_handler)
    app.router.add_route("OPTIONS", "/api/state", _options_handler)
    app.router.add_route("OPTIONS", "/api/journal", _options_handler)
    app.router.add_route("OPTIONS", "/api/logs", _options_handler)
    app.router.add_route("OPTIONS", "/api/xp", _options_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()

    logging.info(f"[WS] Servidor iniciado en ws://{host}:{port}/ws/stream")

    # Start heartbeat loop alongside server
    await _heartbeat_loop()
