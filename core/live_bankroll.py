"""
live_bankroll.py — Dynamic capital source of truth for the engine.

Replaces the static `BANKROLL_USDC` from .env with an on-chain live value
that aggregates:
  1. CLOB collateral (USDC.e deposited in the EOA for trading)
  2. Native USDC in the EOA
  3. Open position values (Polymarket Data API)

The engine calls `get_live_bankroll()` at startup and periodically via
`start_refresh_loop()`. If any source fails it falls back to the .env
static value, so the engine never crashes on a network blip.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Optional

from core.config import CONFIG

_log = logging.getLogger(__name__)

EOA = CONFIG.poly_funder_address or "0x76622FF6E56d831337c781305772004440980B03"
_REFRESH_SECONDS = 300  # 5 minutes


@dataclass
class BankrollSnapshot:
    total: float
    clob_cash: float
    native_usdc: float
    positions_value: float
    ts: float
    source: str  # "live" or "env_fallback"

    def __str__(self) -> str:
        return (
            f"${self.total:.2f} "
            f"(cash={self.clob_cash:.2f}+{self.native_usdc:.2f} "
            f"pos={self.positions_value:.2f} src={self.source})"
        )


# ── Module-level cache (thread-safe) ─────────────────────────────────────────
_cache_lock = threading.Lock()
_cached: Optional[BankrollSnapshot] = None


def _query_clob_cash() -> float | None:
    """Query CLOB collateral (USDC.e available for trading)."""
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import AssetType, BalanceAllowanceParams

        client = ClobClient(
            "https://clob.polymarket.com",
            key=CONFIG.poly_private_key,
            chain_id=137,
            signature_type=CONFIG.poly_signature_type,
            funder=CONFIG.poly_funder_address or None,
        )
        client.set_api_creds(client.create_or_derive_api_creds())
        bal = client.get_balance_allowance(
            BalanceAllowanceParams(
                asset_type=AssetType.COLLATERAL,
                signature_type=CONFIG.poly_signature_type,
            )
        )
        return float(bal.get("balance", 0)) / 1e6
    except Exception as e:
        _log.warning(f"[LIVE_BANKROLL] CLOB query failed: {e}")
        return None


def _query_positions_value() -> float | None:
    """Query open position current value via Polymarket Data API."""
    try:
        url = f"https://data-api.polymarket.com/positions?user={EOA.lower()}&sizeThreshold=0.01"
        req = urllib.request.Request(url, headers={"User-Agent": "polybot/1.0"})
        raw = urllib.request.urlopen(req, timeout=10).read()
        positions = json.loads(raw)
        return sum(
            float(p.get("currentValue", 0) or 0)
            for p in positions
            if float(p.get("currentValue", 0) or 0) > 0.01
        )
    except Exception as e:
        _log.warning(f"[LIVE_BANKROLL] positions query failed: {e}")
        return None


def _query_native_usdc() -> float:
    """Query native USDC balance via public Polygon RPC (small, non-critical)."""
    USDC_NATIVE = "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359"
    rpcs = [
        CONFIG.polygon_rpc_url,
        "https://polygon-rpc.com",
        "https://polygon.drpc.org",
    ]
    data = "0x70a08231" + "0" * 24 + EOA.lower().replace("0x", "")
    for rpc in rpcs:
        try:
            req = urllib.request.Request(
                rpc,
                data=json.dumps({
                    "jsonrpc": "2.0",
                    "method": "eth_call",
                    "params": [{"to": USDC_NATIVE, "data": data}, "latest"],
                    "id": 1,
                }).encode(),
                headers={"Content-Type": "application/json", "User-Agent": "polybot/1.0"},
            )
            res = json.loads(urllib.request.urlopen(req, timeout=5).read())
            if res.get("result"):
                return int(res["result"], 16) / 1e6
        except Exception:
            continue
    return 0.0


def refresh() -> BankrollSnapshot:
    """
    Query all sources and update the cache. Returns the new snapshot.
    On full failure, returns the .env fallback value (so engine keeps running).
    """
    global _cached

    clob_cash = _query_clob_cash()
    positions_value = _query_positions_value()
    native_usdc = _query_native_usdc()  # non-critical, defaults to 0

    # If BOTH critical sources failed, use env fallback
    if clob_cash is None and positions_value is None:
        snap = BankrollSnapshot(
            total=CONFIG.bankroll_usdc,
            clob_cash=CONFIG.bankroll_usdc,
            native_usdc=0.0,
            positions_value=0.0,
            ts=time.time(),
            source="env_fallback",
        )
        _log.warning(f"[LIVE_BANKROLL] all sources failed → env fallback ${snap.total:.2f}")
    else:
        cash = (clob_cash or 0.0) + native_usdc
        pos = positions_value or 0.0
        snap = BankrollSnapshot(
            total=cash + pos,
            clob_cash=clob_cash or 0.0,
            native_usdc=native_usdc,
            positions_value=pos,
            ts=time.time(),
            source="live",
        )
        _log.info(f"[LIVE_BANKROLL] refreshed → {snap}")

    with _cache_lock:
        _cached = snap
    return snap


def get_live_bankroll() -> float:
    """
    Return the most recent live bankroll. Triggers a refresh if cache is empty
    or older than _REFRESH_SECONDS * 2 (safety net if the refresh loop died).
    """
    with _cache_lock:
        cached = _cached

    if cached is None:
        return refresh().total

    age = time.time() - cached.ts
    if age > _REFRESH_SECONDS * 2:
        _log.warning(f"[LIVE_BANKROLL] stale cache ({age:.0f}s old) → forcing refresh")
        return refresh().total

    return cached.total


def get_snapshot() -> BankrollSnapshot:
    """Return full snapshot (cash/positions breakdown), refreshing if empty."""
    with _cache_lock:
        cached = _cached
    if cached is None:
        return refresh()
    return cached


def _sync_to_tg_state(snap: BankrollSnapshot) -> None:
    """Escribe el balance live en TG_STATE para que el heartbeat WS lo difunda.

    Bug fix: TG_STATE["balance"] solo se actualizaba cuando copy_trader ejecutaba
    un trade. Si no había trades, el dashboard mostraba un balance estancado.
    Ahora el refresh loop lo actualiza cada 5 min garantizando balance real siempre.
    """
    try:
        from engine.modules.tg_commands import TG_STATE
        TG_STATE["balance"] = snap.total
    except Exception:
        pass  # módulo aún no cargado — ignorar silenciosamente


async def start_refresh_loop(interval_seconds: int = _REFRESH_SECONDS) -> None:
    """
    Background task: refresh bankroll every `interval_seconds`.
    Fix: también sincroniza TG_STATE["balance"] tras cada refresh para que
    el dashboard muestre balance live sin depender de que haya trades activos.
    """
    _log.info(f"[LIVE_BANKROLL] refresh loop started (interval={interval_seconds}s)")
    # Initial refresh + sync to TG_STATE
    snap = await asyncio.get_event_loop().run_in_executor(None, refresh)
    _sync_to_tg_state(snap)
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            snap = await asyncio.get_event_loop().run_in_executor(None, refresh)
            _sync_to_tg_state(snap)
            _log.info(f"[LIVE_BANKROLL] TG_STATE balance → ${snap.total:.2f}")
        except asyncio.CancelledError:
            _log.info("[LIVE_BANKROLL] refresh loop cancelled")
            raise
        except Exception as e:
            _log.error(f"[LIVE_BANKROLL] refresh loop error: {e}", exc_info=True)
            await asyncio.sleep(60)
