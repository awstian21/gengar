"""
POLYBOT Dashboard Server
FastAPI + WebSocket → datos en tiempo real al browser.
Estado centralizado: lee de Redis (event bus) + data-api polling.
"""

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Set

import aiohttp
from eth_account import Account
import redis.asyncio as aioredis
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from core.config import CONFIG
from core import live_bankroll
from core.copy_observer_metrics import wss_fast_path_active
from core.auto_btc_reporting import (
    load_resolved_trade_feed,
    summarize_resolved_trades_for_day,
)

# Wallet EOA derived from private key — used for Data API queries
WALLET   = Account.from_key(CONFIG.poly_private_key).address
DATA_API = "https://data-api.polymarket.com"

# ── Estado global del dashboard ───────────────────────────────
def _load_journal_stats() -> dict:
    """Read logs/journal.jsonl and compute historical performance stats."""
    journal_path = Path("logs/journal.jsonl")
    defaults = {
        "hist_total_trades":   0,
        "hist_win_rate":       0.0,
        "hist_avg_win":        0.0,
        "hist_avg_loss":       0.0,
        "hist_trades_per_day": 0.0,
        "hist_total_pnl":      0.0,
        "hist_days":           0.0,
    }
    if not journal_path.exists():
        return defaults

    wins, losses = [], []
    timestamps   = []
    try:
        with open(journal_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                pnl = rec.get("pnl") or rec.get("pnl_usdc") or 0.0
                try:
                    pnl = float(pnl)
                except (TypeError, ValueError):
                    continue
                if pnl > 0:
                    wins.append(pnl)
                else:
                    losses.append(pnl)
                # collect timestamps for day-range calculation
                for ts_key in ("closed_at", "opened_at", "timestamp", "ts"):
                    ts_val = rec.get(ts_key)
                    if ts_val:
                        try:
                            timestamps.append(float(ts_val))
                        except (TypeError, ValueError):
                            pass
                        break
    except Exception as e:
        logging.warning(f"[DASHBOARD] journal load error: {e}")
        return defaults

    total = len(wins) + len(losses)
    if total == 0:
        return defaults

    # days elapsed from first to last timestamp (min 1)
    if len(timestamps) >= 2:
        span_s   = max(timestamps) - min(timestamps)
        days     = max(span_s / 86400, 1/24)
    else:
        days = 1.0

    return {
        "hist_total_trades":   total,
        "hist_win_rate":       len(wins) / total,
        "hist_avg_win":        sum(wins)   / len(wins)   if wins   else 0.0,
        "hist_avg_loss":       sum(losses) / len(losses) if losses else 0.0,
        "hist_trades_per_day": total / max(days, 1),
        "hist_total_pnl":      sum(wins) + sum(losses),
        "hist_days":           round(days, 2),
    }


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
    "polygon_rpc":       "Desconectado",
    "kill_active":       False,
    "kill_reason":       "",
    "uptime_start":      time.time(),
    "last_update":       "",
    "leader_wallet":     "0xd84c2b6d65dc596f49c7b6aadd6d74ca91e407b9",
    # ── Historical stats (loaded from journal at startup) ──────
    "hist_total_trades":   0,
    "hist_win_rate":       0.0,
    "hist_avg_win":        0.0,
    "hist_avg_loss":       0.0,
    "hist_trades_per_day": 0.0,
    "hist_total_pnl":      0.0,
    "hist_days":           0.0,
}


def _refresh_autobtc_daily_pnl() -> None:
    """Keep today's realized AutoBTC results independent from process memory."""
    local_now = datetime.now().astimezone()
    summary = summarize_resolved_trades_for_day(
        Path("logs/auto_btc_journal_live_pilot.jsonl"),
        local_now.date(),
        local_now.tzinfo or timezone.utc,
    )
    state["pnl_today"] = float(summary["pnl"])
    state["wins"] = int(summary["wins"])
    state["losses"] = int(summary["losses"])
    total = state["wins"] + state["losses"]
    state["win_rate"] = state["wins"] / total * 100 if total else 0.0
    state["pnl_pct"] = (
        state["pnl_today"] / state["bankroll_start"] * 100
        if state["bankroll_start"] else 0.0
    )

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


@app.get("/", include_in_schema=False)
@app.get("/demo", include_in_schema=False)
async def demo_dashboard():
    return FileResponse("dashboard/static/index.html")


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
    _clients.difference_update(dead)  # in-place: avoids UnboundLocalError por augmented assign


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


async def _live_balance_poller():
    """Mirror the engine's live bankroll source of truth every 60s."""
    await asyncio.sleep(10)  # let engine start first
    while True:
        try:
            snap = await asyncio.get_event_loop().run_in_executor(None, live_bankroll.get_snapshot)
            if snap.source == "env_fallback":
                live_balance = float(state.get("bankroll_current", CONFIG.bankroll_usdc))
                state["clob_cash"] = round(live_balance, 2)
                state["native_usdc"] = 0.0
                state["total_wallet"] = round(live_balance, 2)
            else:
                state["clob_cash"] = round(float(snap.clob_cash), 2)
                state["native_usdc"] = round(float(snap.native_usdc), 2)
                state["total_wallet"] = round(float(snap.total), 2)
                state["bankroll_current"] = round(float(snap.clob_cash), 2)
            await _broadcast({"type": "BALANCE_UPDATE", "data": {}, "state": _snapshot()})
        except Exception as e:
            logging.debug(f"[DASHBOARD] live_balance_poller: {e}")
        await asyncio.sleep(60)


# ── Block monitor polling ─────────────────────────────────────
async def _block_poller():
    while True:
        try:
            from core.block_monitor import block_monitor
            state["block_latest"]     = block_monitor.latest_block
            state["block_start"]      = block_monitor.start_block
            state["block_latency_ms"] = round(block_monitor.latency_ms, 0)
            state["block_healthy"]    = block_monitor.is_healthy
            state["polygon_rpc"]      = block_monitor.provider_name
            await _broadcast({"type": "BLOCK_UPDATE", "data": {}, "state": _snapshot()})
        except Exception:
            pass
        await asyncio.sleep(2)


async def _engine_state_poller():
    """Mirror engine telemetry without coupling dashboard work to trading."""
    await asyncio.sleep(1)
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(
                    "http://127.0.0.1:8000/api/state",
                    timeout=aiohttp.ClientTimeout(total=1.5),
                ) as response:
                    if response.status == 200:
                        engine = await response.json()
                        state["mode"] = engine.get("mode", state["mode"])
                        state["bankroll_current"] = float(
                            engine.get("balance", state["bankroll_current"])
                        )
                        state["pnl_today"] = float(
                            engine.get("pnl_session", state["pnl_today"])
                        )
                        state["wins"] = int(engine.get("wins", state["wins"]))
                        state["losses"] = int(engine.get("losses", state["losses"]))
                        total = state["wins"] + state["losses"]
                        state["win_rate"] = state["wins"] / total * 100 if total else 0.0
                        _refresh_autobtc_daily_pnl()
                        state["block_latest"] = int(engine.get("block_latest", 0))
                        state["block_start"] = int(engine.get("block_start", 0))
                        state["block_latency_ms"] = float(engine.get("block_latency_ms", 0))
                        state["block_healthy"] = bool(engine.get("block_healthy", False))
                        state["polygon_rpc"] = engine.get("polygon_rpc", state["polygon_rpc"])
                        state["last_update"] = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            except Exception:
                state["block_healthy"] = False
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
        # historical stats (already in state, but explicit for clarity)
        "hist_total_trades":   state["hist_total_trades"],
        "hist_win_rate":       state["hist_win_rate"],
        "hist_avg_win":        state["hist_avg_win"],
        "hist_avg_loss":       state["hist_avg_loss"],
        "hist_trades_per_day": state["hist_trades_per_day"],
        "hist_total_pnl":      state["hist_total_pnl"],
        "hist_days":           state["hist_days"],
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


@app.get("/api/tradfi-paper")
async def tradfi_paper_state():
    """Expose the isolated TradFi runner heartbeat and recent paper decisions."""
    log_path = Path("logs/tradfi_paper_stdout.log")
    heartbeat_path = Path("logs/tradfi_paper.heartbeat")
    journal_paths = {
        "stocks": Path("logs/auto_stocks_journal.jsonl"),
        "gold": Path("logs/auto_gold_journal.jsonl"),
        "oil": Path("logs/auto_oil_journal.jsonl"),
    }
    decisions = []
    by_model = {name: 0 for name in journal_paths}
    for model_name, journal_path in journal_paths.items():
        if not journal_path.exists():
            continue
        for raw in journal_path.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]:
            try:
                row = json.loads(raw)
                row["model"] = model_name
                if row.get("event") in {"log_only", "signal_no_market"}:
                    decisions.append(row)
                    by_model[model_name] += 1
            except (ValueError, TypeError):
                continue
    log_tail = []
    updated_at = None
    reason = "runner_idle"
    if log_path.exists():
        log_tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
        updated_at = datetime.fromtimestamp(log_path.stat().st_mtime, timezone.utc).isoformat()
        tail_blob = "\n".join(log_tail).lower()
        if "fuera de horario" in tail_blob:
            reason = "stocks_out_of_hours"
        elif "fuera de ventana" in tail_blob:
            reason = "tradfi_out_of_window"
        elif "signal-no-market" in tail_blob or "signal_no_market" in tail_blob:
            reason = "signal_without_matching_market"
        elif "tradingview" in tail_blob and "timeout" in tail_blob:
            reason = "scanner_timeout"
        elif "budget diario agotado" in tail_blob:
            reason = "daily_budget_exhausted"
    active = heartbeat_path.exists() and time.time() - heartbeat_path.stat().st_mtime < 90
    return {
        "active": active,
        "mode": "PAPER_NO_AUTH_CLIENT",
        "updated_at": updated_at,
        "reason": reason,
        "by_model": by_model,
        "recent_decisions": decisions[-20:],
        "log_tail": log_tail,
    }


@app.get("/api/copy-observer")
async def copy_observer_state():
    journal_path = Path("logs/copy_observer_journal.jsonl")
    heartbeat_path = Path("logs/copy_observer.heartbeat")
    observer_log_path = Path("logs/copy_observer_stdout.log")
    records = []
    if journal_path.exists():
        for raw in journal_path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]:
            try:
                records.append(json.loads(raw))
            except (ValueError, TypeError):
                continue
    slips = sorted(
        float(row["slippage"]) for row in records if row.get("slippage") is not None
    )
    latencies = sorted(
        float(row["latency_s"]) for row in records if row.get("latency_s") is not None
    )
    median = lambda values: values[len(values) // 2] if values else None
    by_leader = {}
    by_source = {}
    by_executability = {}
    source_latencies = {}
    for row in records:
        name = row.get("leader", "unknown")
        by_leader[name] = by_leader.get(name, 0) + 1
        source = row.get("source", "legacy")
        by_source[source] = by_source.get(source, 0) + 1
        executability = row.get("executability")
        if not executability:
            from core.copy_observer_metrics import assess_copy_executability
            executability = assess_copy_executability(
                source=source,
                latency_s=row.get("latency_s"),
                slippage=row.get("slippage"),
            )
        by_executability[executability] = by_executability.get(executability, 0) + 1
        latency = row.get("latency_s")
        if latency is not None:
            source_latencies.setdefault(source, []).append(float(latency))
    source_latency_medians = {
        source: sorted(values)[len(values) // 2]
        for source, values in source_latencies.items()
        if values
    }
    observer_log = ""
    if observer_log_path.exists():
        observer_log = observer_log_path.read_text(
            encoding="utf-8", errors="replace"
        )[-8_000:]
    return {
        "active": heartbeat_path.exists() and time.time() - heartbeat_path.stat().st_mtime < 30,
        "mode": "PAPER_OBSERVER_NO_ORDERS",
        "trades_observed": len(records),
        "median_latency_s": median(latencies),
        "median_slippage": median(slips),
        "by_leader": by_leader,
        "by_source": by_source,
        "by_executability": by_executability,
        "paper_candidates": by_executability.get("paper_candidate", 0),
        "source_latency_medians": source_latency_medians,
        "fast_path": {
            "armed": wss_fast_path_active(observer_log),
            "source": "polygon_order_filled_wss",
        },
        "recent": records[-30:],
    }


@app.get("/api/btc-status")
async def btc_status():
    status_path = Path("logs/auto_btc_status_live_pilot.json")
    if not status_path.exists():
        status_path = Path("logs/auto_btc_status.json")
    if not status_path.exists():
        return {"active": False, "reason": "missing_status"}
    try:
        payload = json.loads(status_path.read_text(encoding="utf-8", errors="replace"))
    except (ValueError, TypeError):
        return {"active": False, "reason": "invalid_status"}
    payload["active"] = True
    return payload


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
    if CONFIG.dry_run:
        return {"ok": False, "error": "disabled by DEMO_GUARD"}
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


# ── CLOB client (lazy singleton) ─────────────────────────────
_clob_tp = {"client": None, "creds_ok": False}

def _get_tp_client():
    if _clob_tp["client"] is not None and _clob_tp["creds_ok"]:
        return _clob_tp["client"]
    from py_clob_client.client import ClobClient
    c = ClobClient(
        "https://clob.polymarket.com",
        key=CONFIG.poly_private_key,
        chain_id=137,
        signature_type=CONFIG.poly_signature_type,
        funder=CONFIG.poly_funder_address or None,
    )
    creds = c.create_or_derive_api_creds()
    c.set_api_creds(creds)
    _clob_tp["client"] = c
    _clob_tp["creds_ok"] = True
    logging.info(f"[TP] CLOB client ready api_key={creds.api_key[:8]}...")
    return c


@app.post("/api/take-profit")
async def take_profit(body: dict):
    """
    Cierra (venta) una porción de una posición al mejor bid × price_floor.
    Body: { token_id: str, sell_pct?: float (0-1, default 1.0), price_floor?: float (default 0.90), order_type?: "FAK"|"GTC" (default FAK) }

    Flujo:
      1) Trae el size real on-chain via data-api (fuente de verdad)
      2) Pregunta best bid al CLOB
      3) Coloca SELL a  max(bid × price_floor, 0.01) ; tamaño = size × sell_pct
      4) FAK por defecto (si no matchea en 2s, cancelado); GTC si se pide
    """
    if CONFIG.dry_run:
        return {"ok": False, "error": "disabled by DEMO_GUARD"}

    try:
        token_id = str(body.get("token_id", "")).strip()
        if not token_id:
            return {"ok": False, "error": "token_id required"}

        sell_pct    = float(body.get("sell_pct", 1.0))
        price_floor = float(body.get("price_floor", 0.90))
        order_type  = str(body.get("order_type", "FAK")).upper()

        if not (0.0 < sell_pct <= 1.0):
            return {"ok": False, "error": f"sell_pct must be in (0, 1], got {sell_pct}"}
        if not (0.50 <= price_floor <= 1.00):
            return {"ok": False, "error": f"price_floor must be in [0.50, 1.00], got {price_floor}"}

        # 1) Fetch real size + current price from data-api
        async with aiohttp.ClientSession() as session:
            url = f"{DATA_API}/positions?user={WALLET}&sizeThreshold=0.001&limit=200"
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status != 200:
                    return {"ok": False, "error": f"data-api status {r.status}"}
                positions = await r.json()

        target = None
        for p in (positions or []):
            asset = str(p.get("asset") or p.get("token_id") or "")
            if asset == token_id:
                target = p
                break

        if target is None:
            return {"ok": False, "error": "position not found for that token_id"}

        size_on_chain = float(target.get("size") or 0)
        title         = (target.get("title") or "?")[:60]
        cur_price     = float(target.get("curPrice") or target.get("price") or 0)

        if size_on_chain < 5:
            return {"ok": False, "error": f"size {size_on_chain:.2f} < 5 (CLOB minimum)"}

        # 2) Best bid via CLOB price endpoint
        from py_clob_client.clob_types import OrderArgs, OrderType, PartialCreateOrderOptions

        loop = asyncio.get_event_loop()
        client = await loop.run_in_executor(None, _get_tp_client)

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
            return {"ok": False, "error": "could not determine best bid"}

        sell_price = round(max(best_bid * price_floor, 0.01), 2)
        sell_size  = round(size_on_chain * sell_pct, 2)
        if sell_size < 5:
            return {"ok": False, "error": f"sell_size {sell_size:.2f} < 5 (CLOB minimum)"}

        # 3) neg_risk detection
        try:
            neg = await loop.run_in_executor(None, lambda: client.get_neg_risk(token_id=token_id))
        except Exception:
            neg = True

        # 4) Place order
        args = OrderArgs(price=sell_price, size=sell_size, side="SELL", token_id=token_id)
        opts = PartialCreateOrderOptions(tick_size="0.01", neg_risk=neg)
        signed = await loop.run_in_executor(None, lambda: client.create_order(args, options=opts))

        otype = OrderType.FAK if order_type == "FAK" else OrderType.GTC
        resp = await loop.run_in_executor(None, lambda: client.post_order(signed, otype))

        # Retry with actual balance if CLOB reports shortage (mirror Motor C logic)
        if not resp.get("success"):
            import re as _re
            err_str = str(resp)
            m = _re.search(r"balance:\s*(\d+)", err_str)
            if m:
                actual = float(m.group(1)) / 1e6
                if actual >= 5:
                    sell_size = round(actual, 2)
                    args = OrderArgs(price=sell_price, size=sell_size, side="SELL", token_id=token_id)
                    signed = await loop.run_in_executor(None, lambda: client.create_order(args, options=opts))
                    resp = await loop.run_in_executor(None, lambda: client.post_order(signed, otype))

        if resp.get("success"):
            oid = str(resp.get("orderID", "?"))[:14]
            logging.critical(
                f"[TP] MANUAL SELL {sell_size}@${sell_price} ({order_type}) "
                f"on {title!r} tok={token_id[:10]}... order={oid} bid=${best_bid:.3f}"
            )
            return {
                "ok": True,
                "order_id":   oid,
                "sell_size":  sell_size,
                "sell_price": sell_price,
                "best_bid":   best_bid,
                "title":      title,
                "message":    f"SELL {sell_size}@${sell_price} posted ({order_type})",
            }
        else:
            err = resp.get("error") or resp.get("errorMsg") or str(resp)[:200]
            logging.warning(f"[TP_REJECT] {title!r} {err}")
            return {"ok": False, "error": str(err)[:300], "response": resp}

    except Exception as e:
        logging.exception(f"[TP] error: {e}")
        return {"ok": False, "error": str(e)[:300]}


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
    # Load historical stats from journal before serving any state
    journal_stats = _load_journal_stats()
    state.update(journal_stats)
    pilot_feed = load_resolved_trade_feed(Path("logs/auto_btc_journal_live_pilot.jsonl"))
    if pilot_feed:
        state["trade_feed"] = pilot_feed
        _refresh_autobtc_daily_pnl()
        logging.info("[DASHBOARD] Restored %d AutoBTC pilot trades", len(pilot_feed))
    logging.info(
        f"[DASHBOARD] Journal: {journal_stats['hist_total_trades']} trades, "
        f"WR={journal_stats['hist_win_rate']:.1%}, "
        f"TPD={journal_stats['hist_trades_per_day']:.1f}/day, "
        f"days={journal_stats['hist_days']}"
    )
    # Initialize balance fields in state
    state["clob_cash"]    = CONFIG.bankroll_usdc
    state["native_usdc"]  = 0.0
    state["total_wallet"] = CONFIG.bankroll_usdc
    asyncio.create_task(_redis_listener())
    asyncio.create_task(_engine_state_poller())
    asyncio.create_task(_data_api_poller())
    asyncio.create_task(_live_balance_poller())
    logging.info("[DASHBOARD] Iniciado en http://localhost:8080")
