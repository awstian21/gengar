"""
POLYBOT Dashboard Server
FastAPI + WebSocket → datos en tiempo real al browser.
Estado centralizado: lee de Redis (event bus) + data-api polling.
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Set

import aiohttp
from eth_account import Account
import redis.asyncio as aioredis
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from core.config import CONFIG

# Wallet EOA derived from private key — used for Data API queries
WALLET   = Account.from_key(CONFIG.poly_private_key).address
DATA_API = "https://data-api.polymarket.com"

# ── Estado global del dashboard ───────────────────────────────
state = {
    "mode":              "SIMULACION",
    "bankroll_start":    CONFIG.bankroll_usdc,
    "bankroll_current":  CONFIG.bankroll_usdc,
    "pnl_today":         0.0,
    "pnl_pct":           0.0,
    "wins":              0,
    "losses":            0,
    "win_rate":          0.0,
    "open_positions":    [],   # list of position dicts
    "live_prices":       {},   # token_id → float
    "trade_feed":        [],   # últimos 50 trades cerrados
    "block_latest":      0,
    "block_start":       0,
    "block_latency_ms":  0.0,
    "block_healthy":     False,
    "polygon_rpc":       "Alchemy",
    "kill_active":       False,
    "kill_reason":       "",
    "uptime_start":      time.time(),
    "last_update":       "",
    "leader_wallet":     "0xd84c2b6d65dc596f49c7b6aadd6d74ca91e407b9",
}

REDIS_URL = "redis://localhost:6379/0"
CHANNELS  = {
    "bot:trade:opened": "TRADE_OPENED",
    "bot:trade:closed":  "TRADE_CLOSED",
    "bot:kill_switch":   "KILL_SWITCH",
    "bot:alert":         "ALERT",
}

app = FastAPI(title="POLYBOT Dashboard", docs_url=None, redoc_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_clients: Set[WebSocket] = set()


# ── Broadcast a todos los clientes ────────────────────────────
async def _broadcast(payload: dict):
    state["last_update"] = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
    msg = json.dumps(payload)
    dead = set()
    for ws in _clients.copy():
        try:
            await ws.send_text(msg)
        except Exception:
            dead.add(ws)
    _clients -= dead


# ── Listener de eventos Redis ─────────────────────────────────
async def _redis_listener():
    redis = await aioredis.from_url(REDIS_URL, decode_responses=True)
    pubsub = redis.pubsub()
    await pubsub.subscribe(*CHANNELS.keys())
    logging.info("[DASHBOARD] Redis listener activo")

    async for message in pubsub.listen():
        if message["type"] != "message":
            continue
        try:
            data     = json.loads(message["data"])
            channel  = message["channel"]
            evt_type = CHANNELS.get(channel, "UNKNOWN")
            _apply_event(evt_type, data)
            await _broadcast({"type": evt_type, "data": data, "state": _snapshot()})
        except Exception as e:
            logging.error(f"[DASHBOARD] Redis event error: {e}")


def _apply_event(evt_type: str, data: dict):
    if evt_type == "TRADE_OPENED":
        token_id = data.get("token_id", "")
        pos = {
            "token_id":     token_id,
            "token_id_short": token_id[:12] + "...",
            "asset":        data.get("asset", "?"),
            "direction":    data.get("direction", "?"),
            "size_usdc":    data.get("size_usdc", 0),
            "entry_price":  data.get("entry_price", 0),
            "ev_net":       data.get("ev_net", 0),
            "strategy":     data.get("strategy", "?"),
            "opened_at":    datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "open_ts":      time.time(),
            "live_price":   data.get("entry_price", 0),
            "unreal_pnl":   0.0,
        }
        state["open_positions"].append(pos)

    elif evt_type == "TRADE_CLOSED":
        tid  = data.get("token_id", "")
        pnl  = data.get("pnl_usdc", 0.0)
        state["open_positions"] = [
            p for p in state["open_positions"]
            if p["token_id"] != tid
        ]
        state["live_prices"].pop(tid, None)
        state["pnl_today"]        += pnl
        state["bankroll_current"] += pnl
        state["pnl_pct"]           = (
            state["pnl_today"] / state["bankroll_start"] * 100
            if state["bankroll_start"] else 0
        )
        if pnl >= 0:
            state["wins"]   += 1
        else:
            state["losses"] += 1
        t = state["wins"] + state["losses"]
        state["win_rate"] = state["wins"] / t * 100 if t else 0

        feed_entry = {
            "asset":       data.get("asset", "?"),
            "direction":   data.get("direction", "?"),
            "pnl":         round(pnl, 3),
            "duration_s":  data.get("duration_s", 0),
            "strategy":    data.get("strategy", "?"),
            "entry_price": data.get("entry_price", 0),
            "exit_price":  data.get("exit_price", 0),
            "time":        datetime.now(timezone.utc).strftime("%H:%M:%S"),
        }
        state["trade_feed"].insert(0, feed_entry)
        state["trade_feed"] = state["trade_feed"][:50]

    elif evt_type == "KILL_SWITCH":
        state["kill_active"] = True
        state["kill_reason"] = data.get("reason", "?")

    elif evt_type == "ALERT":
        msg = data.get("message", "")
        if "LIVE" in msg:
            state["mode"] = "LIVE"
        elif "SIMULACION" in msg:
            state["mode"] = "SIMULACION"


# ── Data API polling for live prices ─────────────────────────
async def _data_api_poller():
    """Poll Polymarket Data API every 30s for live position prices."""
    await asyncio.sleep(20)
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                await _update_live_prices(session)
            except Exception as e:
                logging.debug(f"[DASHBOARD] Data API poll error: {e}")
            await asyncio.sleep(30)


async def _update_live_prices(session: aiohttp.ClientSession):
    if not state["open_positions"]:
        return

    url = f"{DATA_API}/positions?user={WALLET}&sizeThreshold=0"
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
        if r.status != 200:
            return
        api_positions = await r.json()

    api_by_token = {}
    for ap in (api_positions or []):
        tid = ap.get("asset") or ap.get("token_id") or ap.get("conditionId") or ""
        if tid:
            api_by_token[tid] = ap

    changed = False
    resolved_ids = []

    for pos in state["open_positions"]:
        tid = pos["token_id"]
        ap  = api_by_token.get(tid)
        if not ap:
            continue

        current_price = float(ap.get("curPrice") or ap.get("price") or 0)
        if current_price <= 0:
            continue

        state["live_prices"][tid] = current_price
        pos["live_price"] = current_price

        entry  = pos.get("entry_price", 0)
        size_u = pos.get("size_usdc", 0)
        if entry > 0:
            shares = size_u / entry
            pos["unreal_pnl"] = round(shares * (current_price - entry), 2)

        # Resolution detection
        redeemable = ap.get("redeemable", False)
        outcome    = ap.get("outcome", "")
        is_win  = current_price >= 0.95 or redeemable or outcome == "1"
        is_loss = 0 < current_price <= 0.05

        if is_win or is_loss:
            dur = round(time.time() - pos.get("open_ts", time.time()), 0)
            closed_data = {
                **pos,
                "pnl_usdc":   pos["unreal_pnl"],
                "exit_price": current_price,
                "duration_s": dur,
            }
            _apply_event("TRADE_CLOSED", closed_data)
            resolved_ids.append(tid)
            logging.info(f"[DASHBOARD] Resolved: {pos.get('asset','?')[:30]} exit={current_price:.3f}")

        changed = True

    if changed or resolved_ids:
        await _broadcast({"type": "PRICE_UPDATE", "data": {}, "state": _snapshot()})


# ── Block monitor polling ─────────────────────────────────────
async def _block_poller():
    while True:
        try:
            from core.block_monitor import block_monitor
            state["block_latest"]     = block_monitor.latest_block
            state["block_start"]      = block_monitor.start_block
            state["block_latency_ms"] = round(block_monitor.latency_ms, 0)
            state["block_healthy"]    = block_monitor.is_healthy
            await _broadcast({"type": "BLOCK_UPDATE", "data": {}, "state": _snapshot()})
        except Exception:
            pass
        await asyncio.sleep(2)


def _snapshot() -> dict:
    uptime_s = int(time.time() - state["uptime_start"])
    h, rem   = divmod(uptime_s, 3600)
    m, s     = divmod(rem, 60)

    unrealized_total = sum(p.get("unreal_pnl", 0) for p in state["open_positions"])
    return {
        **state,
        "uptime":            f"{h:02d}:{m:02d}:{s:02d}",
        "open_count":        len(state["open_positions"]),
        "unrealized_total":  round(unrealized_total, 2),
        "estimated_total":   round(state["bankroll_current"] + unrealized_total, 2),
        "now_ts":            time.time(),
    }


# ── Wallets to monitor (own + leaders) ───────────────────────
WATCH_WALLETS = [
    {"label": "MY BOT",     "address": WALLET},
    {"label": "BONEREADER", "address": "0xd84c2b6d65dc596f49c7b6aadd6d74ca91e407b9"},
    {"label": "WALLET2",    "address": "0xfe787d2da716d60e8acff57fb87eb13cd4d10319"},
    {"label": "WALLET3",    "address": "0xb27bc932bf8110d8f78e55da7d5f0497a18b5b82"},
    {"label": "SWISSTONY",  "address": "0x204f72f35326db932158cba6adff0b9a1da95e14"},
]

_positions_cache: dict = {"ts": 0, "data": []}
_pos_lock = asyncio.Lock()


async def _fetch_wallet_positions(session: aiohttp.ClientSession, wallet: dict) -> list:
    try:
        url = f"{DATA_API}/positions?user={wallet['address']}&sizeThreshold=0"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status != 200:
                return []
            rows = await r.json() or []
        result = []
        for p in rows:
            cur  = float(p.get("curPrice") or p.get("price") or 0)
            size = float(p.get("size") or 0)
            cost = float(p.get("initialValue") or 0)
            pnl  = round(size * cur - cost, 3) if cur > 0 else 0.0
            if cur >= 0.95:
                status = "WIN"
            elif 0 < cur <= 0.05:
                status = "LOSS"
            else:
                status = "OPEN"
            result.append({
                "wallet":       wallet["label"],
                "asset":        (p.get("title") or p.get("market") or "?")[:60],
                "outcome":      p.get("outcome") or p.get("side") or "?",
                "size":         round(size, 2),
                "cost":         round(cost, 3),
                "cur_price":    round(cur, 4),
                "pnl":          pnl,
                "pnl_pct":      round((pnl / cost * 100) if cost > 0 else 0, 1),
                "status":       status,
                "redeemable":   bool(p.get("redeemable")),
                "mergeable":    bool(p.get("mergeable")),
                "condition_id": p.get("conditionId", "")[:16] + "...",
            })
        return result
    except Exception as e:
        logging.debug(f"[POS] {wallet['label']}: {e}")
        return []


# ── HTTP Routes ───────────────────────────────────────────────
@app.get("/api/state")
async def get_state():
    return _snapshot()


@app.get("/api/all-positions")
async def all_positions():
    async with _pos_lock:
        now = time.time()
        if now - _positions_cache["ts"] < 8:          # cache 8 s
            return _positions_cache["data"]
        async with aiohttp.ClientSession() as session:
            results = await asyncio.gather(*[
                _fetch_wallet_positions(session, w) for w in WATCH_WALLETS
            ])
        flat = [pos for wallet_rows in results for pos in wallet_rows]
        _positions_cache["ts"]   = now
        _positions_cache["data"] = flat
        return flat


@app.post("/api/redeem")
async def trigger_redeem():
    """Trigger the profit-monitor redeem scan without stopping trading."""
    try:
        from engine.modules.tg_commands import TG_STATE
        fn = TG_STATE.get("redeem_fn")
        if fn is None:
            return {"ok": False, "error": "Redeem function not available — engine may still be initializing"}
        import asyncio
        asyncio.create_task(fn())
        return {"ok": True, "message": "Redeem scan triggered — checking redeemable positions"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ── WebSocket ─────────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    _clients.add(ws)
    try:
        await ws.send_text(json.dumps({
            "type": "INIT",
            "data": {},
            "state": _snapshot()
        }))
        while True:
            await asyncio.sleep(15)
            await ws.send_text(json.dumps({
                "type": "TICK",
                "data": {},
                "state": _snapshot()
            }))
    except WebSocketDisconnect:
        pass
    finally:
        _clients.discard(ws)


# ── Startup ───────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    asyncio.create_task(_redis_listener())
    asyncio.create_task(_block_poller())
    asyncio.create_task(_data_api_poller())
    logging.info("[DASHBOARD] Iniciado en http://localhost:8080")
