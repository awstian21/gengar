import asyncio
import json
import logging
import time
from collections import deque
from math import erf, sqrt
from statistics import stdev
from typing import Optional

import aiohttp
import websockets
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType

BUY  = "BUY"
SELL = "SELL"

from core.config import CONFIG
from core.event_bus import bus
from core.models import ArbSignal, PriceTick, TradeEvent
from core.block_monitor import block_monitor
from engine.modules.risk_manager import KillSwitch
from engine.modules.trade_journal import TradeJournal, JournalEntry

# ── Mapeo CEX <-> Polymarket ─────────────────────────────────
# Los token_ids se auto-descubren al arrancar via Gamma API
ASSET_MAP = {
    "btcusdt": {
        "binance_stream": "wss://stream.binance.com:9443/ws/btcusdt@trade",
        "gamma_slug":     "btc",
        "yes_token_id":   "",
        "no_token_id":    "",
        "min_move_pct":   0.004,
        "window_seconds": 30,
    },
    "ethusdt": {
        "binance_stream": "wss://stream.binance.com:9443/ws/ethusdt@trade",
        "gamma_slug":     "eth",
        "yes_token_id":   "",
        "no_token_id":    "",
        "min_move_pct":   0.005,
        "window_seconds": 30,
    },
}

ARB_CFG = {
    "gap_min_s":        3,
    "gap_max_s":        10,
    "taker_fee":        0.020,
    "gas_usdc":         0.01,
    "min_edge_net":     0.02,
    "max_concurrent":   2,
    "force_exit_s":     240,
    "entry_blackout_s": 60,
}


async def discover_token_ids():
    """Descubre los token IDs activos de mercados BTC/ETH 5min via Gamma API."""
    url = "https://gamma-api.polymarket.com/markets"
    params = {"closed": "false", "tag": "crypto", "limit": "100"}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params,
                                   timeout=aiohttp.ClientTimeout(total=10)) as r:
                markets = await r.json()
        for m in markets:
            slug = m.get("slug", "").lower()
            tokens = m.get("clobTokenIds", [])
            if len(tokens) < 2:
                continue
            if "btc" in slug and ("5m" in slug or "5-m" in slug):
                ASSET_MAP["btcusdt"]["yes_token_id"] = tokens[0]
                ASSET_MAP["btcusdt"]["no_token_id"]  = tokens[1]
                logging.info(f"[DISCOVERY] BTC market: {m.get('slug')}")
            elif "eth" in slug and ("5m" in slug or "5-m" in slug):
                ASSET_MAP["ethusdt"]["yes_token_id"] = tokens[0]
                ASSET_MAP["ethusdt"]["no_token_id"]  = tokens[1]
                logging.info(f"[DISCOVERY] ETH market: {m.get('slug')}")
    except Exception as e:
        logging.warning(f"[DISCOVERY] No se pudieron descubrir token IDs: {e}")


class LagDetector:
    def __init__(self, cfg: dict):
        self.cfg    = cfg
        self.window = deque()

    def add_tick(self, price: float):
        if not isinstance(price, (int, float)) or price <= 0:
            return
        now = time.time()
        self.window.append(PriceTick(price=float(price), timestamp=now))
        cutoff = now - self.cfg["window_seconds"]
        while self.window and self.window[0].timestamp < cutoff:
            self.window.popleft()

    def detect(self, poly_ask: float, poly_bid: float,
               poly_ts: float) -> Optional[dict]:
        if len(self.window) < 2:
            return None
        price_now = self.window[-1].price
        price_old = self.window[0].price
        move_pct  = (price_now - price_old) / price_old
        if abs(move_pct) < self.cfg["min_move_pct"]:
            return None
        lag = time.time() - poly_ts
        if not (ARB_CFG["gap_min_s"] <= lag <= ARB_CFG["gap_max_s"]):
            return None
        return {
            "move_pct":    move_pct,
            "lag_seconds": lag,
            "poly_spread": poly_ask - poly_bid,
            "direction":   "UP" if move_pct > 0 else "DOWN",
            "price_now":   price_now,
        }


_SIGMA_FALLBACK = 0.003   # BTC 5-min realized vol (empirical baseline)

def _estimate_p(move_pct: float, time_to_res: float,
                sigma_per_min: float = _SIGMA_FALLBACK) -> float:
    # QUANT_UPGRADE v4 — accepts dynamic realized vol (floor 0.001)
    sigma_per_min = max(0.001, sigma_per_min)
    t_min  = max(time_to_res / 60.0, 0.1)
    sigmas = abs(move_pct) / (sigma_per_min * sqrt(t_min))
    p_cont = 0.5 + 0.5 * erf(sigmas / sqrt(2))
    decay  = min(1.0, t_min / 2.0)
    p_true = 0.5 + (p_cont - 0.5) * decay
    return max(0.35, min(0.90, p_true))


def _calc_ev(p_true: float, poly_ask: float, bankroll: float) -> dict:
    fee    = poly_ask * ARB_CFG["taker_fee"]
    gas    = ARB_CFG["gas_usdc"] / max(bankroll * 0.04, 1)
    cost   = poly_ask + fee + gas
    ev_net = p_true * 1.0 - cost
    if ev_net <= 0 or p_true <= poly_ask:
        kelly = 0.0
    else:
        f     = (p_true - poly_ask) / (1 - poly_ask) * CONFIG.kelly_fraction
        kelly = min(f * bankroll, bankroll * 0.04)
    return {
        "ev_net": ev_net,
        "kelly_usdc": round(kelly, 2),
        "ok": ev_net >= ARB_CFG["min_edge_net"] and kelly >= 0.50,
    }


class LatencyArbEngine:
    def __init__(self, client: ClobClient, bankroll: float,
                 kill_switch: KillSwitch):
        self.client      = client
        self.bankroll    = bankroll
        self.ks          = kill_switch
        self.detectors   = {a: LagDetector(c) for a, c in ASSET_MAP.items()}
        self._book       = {}
        self._queue      = asyncio.Queue()
        self._active     = {}
        # QUANT_UPGRADE v4 — rolling realized vol per asset (60 pct-change ticks)
        self._sigma_buf:   dict[str, deque] = {a: deque(maxlen=60) for a in ASSET_MAP}
        self._last_price:  dict[str, float] = {}
        self._sigma_log_ts: float = 0.0
        self._journal    = TradeJournal()

    async def _binance(self, asset: str):
        url     = ASSET_MAP[asset]["binance_stream"]
        backoff = 1.0
        while True:
            try:
                async with websockets.connect(url, ping_interval=20,
                                              ping_timeout=10) as ws:
                    backoff = 1.0
                    async for raw in ws:
                        try:
                            msg   = json.loads(raw)
                            price = float(msg["p"])
                            self.detectors[asset].add_tick(price)
                            # QUANT_UPGRADE v4 — track pct-change for realized vol
                            prev = self._last_price.get(asset)
                            if prev and prev > 0:
                                self._sigma_buf[asset].append(abs(price - prev) / prev)
                            self._last_price[asset] = price
                            buf = self._sigma_buf[asset]
                            if len(buf) >= 20:
                                now = time.time()
                                if now - self._sigma_log_ts > 300:
                                    sigma_dyn = stdev(buf) if len(buf) > 1 else _SIGMA_FALLBACK
                                    logging.info(
                                        f"[LAT_ARB] sigma_{asset}={sigma_dyn:.5f}/tick "
                                        f"(n={len(buf)}, fallback={_SIGMA_FALLBACK})"
                                    )
                                    self._sigma_log_ts = now
                        except (KeyError, ValueError, TypeError):
                            pass
            except Exception as e:
                logging.warning(f"[BINANCE:{asset}] {e} — retry {backoff}s")
                await asyncio.sleep(min(backoff, 60))
                backoff *= 2

    async def _poly_ws(self):
        while True:
            ids = [t for c in ASSET_MAP.values()
                   for t in (c["yes_token_id"], c["no_token_id"]) if t]
            if not ids:
                await asyncio.sleep(5)
                continue
            uri = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
            try:
                async with websockets.connect(uri, ping_interval=10) as ws:
                    await ws.send(json.dumps({"type": "market", "assets_ids": ids}))
                    async for raw in ws:
                        try:
                            events = json.loads(raw)
                            if not isinstance(events, list):
                                events = [events]
                            for e in events:
                                self._update_book(e)
                        except Exception:
                            pass
            except Exception as e:
                logging.warning(f"[POLY WS] {e}")
                await asyncio.sleep(2)

    def _update_book(self, event: dict):
        tid = event.get("asset_id")
        if not tid:
            return
        try:
            asks = event.get("asks", [])
            bids = event.get("bids", [])
            ask  = float(asks[0]["price"]) if asks else None
            bid  = float(bids[0]["price"]) if bids else None
            if ask and bid and 0.01 <= ask <= 0.99 and 0.01 <= bid <= 0.99:
                self._book[tid] = {"ask": ask, "bid": bid, "ts": time.time()}
        except (IndexError, KeyError, ValueError, TypeError):
            pass

    # Latencia Polygon ahora viene de block_monitor (WebSocket newHeads)
    # No se necesita polling REST — eliminado

    async def _detect(self):
        while True:
            for asset, cfg in ASSET_MAP.items():
                if not cfg["yes_token_id"]:
                    continue
                if self.ks.state.triggered:
                    break
                try:
                    await self._eval(asset, cfg)
                except Exception as e:
                    logging.error(f"[DETECT] {asset}: {e}")
            await asyncio.sleep(0.5)

    async def _eval(self, asset: str, cfg: dict):
        yes = self._book.get(cfg["yes_token_id"])
        no  = self._book.get(cfg["no_token_id"])
        if not yes or not no:
            return

        gap = self.detectors[asset].detect(yes["ask"], yes["bid"], yes["ts"])
        if not gap:
            return

        killed = await self.ks.check(
            gap["poly_spread"], abs(gap["move_pct"])
        )
        if killed:
            return

        direction = gap["direction"]
        book      = yes if direction == "UP" else no
        token_id  = cfg["yes_token_id"] if direction == "UP" else cfg["no_token_id"]

        period      = 300
        now         = time.time()
        time_to_res = (int(now / period) + 1) * period - now
        if time_to_res < ARB_CFG["entry_blackout_s"]:
            return

        # QUANT_UPGRADE v4 — use dynamic realized vol if we have enough data
        buf = self._sigma_buf[asset]
        sigma_dyn = stdev(buf) if len(buf) >= 20 else _SIGMA_FALLBACK
        p_true = _estimate_p(gap["move_pct"], time_to_res, sigma_per_min=sigma_dyn)
        ev     = _calc_ev(p_true, book["ask"], self.bankroll)
        if not ev["ok"]:
            return
        if len(self._active) >= ARB_CFG["max_concurrent"]:
            return

        signal = ArbSignal(
            asset=asset, direction=direction,
            cex_price=gap["price_now"], cex_move_pct=gap["move_pct"],
            poly_price=book["ask"], poly_spread=gap["poly_spread"],
            lag_seconds=gap["lag_seconds"], ev_net=ev["ev_net"],
            token_id=token_id, side="BUY",
            kelly_size_usdc=ev["kelly_usdc"],
        )
        await self._queue.put(signal)

    async def _execute(self):
        while True:
            sig: ArbSignal = await self._queue.get()
            if self.ks.state.triggered:
                continue
            try:
                await self._place(sig)
            except Exception as e:
                logging.error(f"[EXEC] {e}")

    async def _place(self, sig: ArbSignal):
        use_fok = sig.lag_seconds < 4.0
        price   = round(sig.poly_price + (0.0 if use_fok else 0.001), 3)
        size    = round(sig.kelly_size_usdc / sig.poly_price, 2)

        logging.info(
            f"[ARB] {sig.asset.upper()} {sig.direction} | "
            f"move={sig.cex_move_pct:.3%} lag={sig.lag_seconds:.1f}s "
            f"EV={sig.ev_net:.3f} size=${sig.kelly_size_usdc:.2f} "
            f"{'FOK' if use_fok else 'GTC'}"
            f"{' [DRY RUN]' if CONFIG.dry_run else ''}"
        )

        order_id = "DRY_RUN"
        if not CONFIG.dry_run:
            order  = OrderArgs(token_id=sig.token_id, price=price,
                               size=size, side=BUY)
            signed = self.client.create_order(order)
            resp   = self.client.post_order(
                signed, OrderType.FOK if use_fok else OrderType.GTC
            )
            if not resp.get("success"):
                logging.error(f"[ARB] Rechazada: {resp.get('errorMsg')}")
                return
            order_id = resp.get("orderID", "")

        self._active[sig.token_id] = {
            "order_id":    order_id,
            "entry_time":  time.time(),
            "size_usdc":   sig.kelly_size_usdc,
            "entry_price": sig.poly_price,
            "signal":      sig,
        }

        event = TradeEvent(
            token_id=sig.token_id, asset=sig.asset,
            direction=sig.direction, size_usdc=sig.kelly_size_usdc,
            entry_price=sig.poly_price, ev_net=sig.ev_net,
            strategy="LATENCY_ARB", order_id=order_id,
        )
        await bus.publish("TRADE_OPENED", event)
        asyncio.create_task(self._auto_exit(sig.token_id, event))
        asyncio.create_task(self._journal.record(JournalEntry(
            ts=time.time(),
            leader="LAT_ARB",
            market_type="crypto_5m",
            token_id=sig.token_id,
            title=f"LAT_ARB:{sig.asset.upper()}:{sig.direction}",
            entry_price=sig.poly_price,
            exit_price=0.0,
            size_usdc=sig.kelly_size_usdc,
            pnl=0.0,
            won=False,
            p_win_estimated=sig.ev_net + sig.poly_price,
        )))

    async def _auto_exit(self, token_id: str, event: TradeEvent):
        await asyncio.sleep(ARB_CFG["force_exit_s"])
        if token_id not in self._active:
            return
        pos      = self._active.pop(token_id)
        duration = time.time() - pos["entry_time"]
        if not CONFIG.dry_run:
            try:
                self.client.cancel(order_id=pos["order_id"])
            except Exception as e:
                logging.warning(f"[AUTO EXIT] {e}")
        closed = TradeEvent(
            token_id=token_id, asset=event.asset,
            direction=event.direction, size_usdc=event.size_usdc,
            entry_price=event.entry_price, ev_net=event.ev_net,
            strategy=event.strategy, duration_s=duration,
        )
        await bus.publish("TRADE_CLOSED", closed)

    async def run(self):
        logging.info("[LATENCY ARB] Iniciando...")
        await discover_token_ids()
        await asyncio.gather(
            *[self._binance(a) for a in ASSET_MAP],
            self._poly_ws(),
            self._detect(),
            self._execute(),
        )
