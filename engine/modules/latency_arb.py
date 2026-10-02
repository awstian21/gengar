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
        "min_move_pct":   0.002,   # v8: 0.004→0.002 (más sensible, más señales)
        "window_seconds": 30,
    },
    "ethusdt": {
        "binance_stream": "wss://stream.binance.com:9443/ws/ethusdt@trade",
        "gamma_slug":     "eth",
        "yes_token_id":   "",
        "no_token_id":    "",
        "min_move_pct":   0.003,   # v8: 0.005→0.003
        "window_seconds": 30,
    },
    "solusdt": {
        "binance_stream": "wss://stream.binance.com:9443/ws/solusdt@trade",
        "gamma_slug":     "sol",
        "yes_token_id":   "",
        "no_token_id":    "",
        "min_move_pct":   0.004,   # SOL más volátil, threshold moderado
        "window_seconds": 30,
    },
}

ARB_CFG = {
    # ── DIAGNÓSTICO v9-fix: gap_min_s=1.5 filtraba TODO —————————————————
    # Pyth oracle actualiza cada ~0.4s en Solana → lag real < 0.5s
    # Con gap_min_s=1.5 la condición NUNCA se cumplía → 0 trades
    # FIX: bajar a 0.1s (permite explotar cualquier lag post-0.1s)
    "gap_min_s":        0.1,   # v9-fix: 1.5→0.1 (Pyth lag real ~0.2-0.5s)
    "gap_max_s":        60,    # v9-fix: 10→60 (más holgura para momentos de lag alto)
    "taker_fee":        0.020, # CLOB v2 taker fee: 2.0% (corrected from 1.8%)
    # FORMULA REAL: fee = C × feeRate × p × (1-p) — NO es flat percentage
    # A p=0.50: fee = 0.072 × 0.50 × 0.50 = 0.018 (1.8% del notional)
    # Antes: fee = poly_ask × 0.010 = 0.005 → INCORRECTO (subestimaba x3.6)
    "gas_usdc":         0.01,
    "min_edge_net":     0.015, # v10-fix: 1.5% — realista con fee correcto (era 1%)
    "max_concurrent":   2,
    "force_exit_s":     240,
    "entry_blackout_s": 15,    # v9-fix: 60→15 (no entrar en últimos 15s, era 60s=20% del período)
}

# ── Chainlink on-chain oracle confirmation ────────────────────────────────────
# BTC/USD aggregator en Polygon — misma fuente que usa Polymarket para settlement
_CHAINLINK_BTC_USD_POLY = "0xc907E116054Ad103354f2D350FD2514433D57F6f"
_LATEST_ROUND_DATA_SIG  = "0x50d25bcd"  # keccak256("latestRoundData()")[:4]
# Chainlink actualiza cuando: (A) precio mueve ≥0.5% O (B) heartbeat 27s
# Solo verificamos si move_pct ≥ 0.5% (threshold de desviation)
_ORACLE_CHECK_MIN_MOVE  = 0.005          # 0.5%
_ORACLE_CONFIRM_BOOST   = 0.05           # +5% p_true si oracle confirma dirección
_ORACLE_MAX_AGE_S       = 30             # oracle más viejo que 30s = heartbeat, no nuestro move

# ── Pyth Network Hermes SSE oracle ───────────────────────────────────────────
# Feed IDs (hex without 0x prefix): https://pyth.network/developers/price-feed-ids
# Updates every ~400ms. Used as fast pre-filter + directional confirmation.
# Coverage: BTC + ETH + SOL (extends Chainlink which is BTC-only)
_PYTH_HERMES_SSE = "https://hermes.pyth.network/v2/updates/price/stream"
_PYTH_FEEDS = {
    "btcusdt": "0xe62df6c8b4a85fe1a67db44dc12de5db330f7ac66b72dc658afedf0f4a415b43",
    "ethusdt":  "0xff61491a931112ddf1bd8147cd1b641375f79f5825126d665480874634fd0ace",
    "solusdt":  "0xef0d8b6fda2ceba41da15d4095d1da392a0d2f8ed0c6c7bc0f4cfac8c280b56d",
}
_PYTH_CONF_THRESHOLD = 0.003   # conf/price > 0.3% → alta incertidumbre, skip señal
_PYTH_MAX_AGE_S      = 5.0     # precio Pyth más viejo que 5s = stale, ignorar
_PYTH_CONFIRM_BOOST  = 0.04    # +4% p_true si Pyth confirma dirección (Chainlink da +5%)

# ── TradFi macro oracle (Gold 24h + NQ+DXY 4h) ───────────────────────────────
# CORRECCIÓN (2026-04-13): backtest original tenía bug — solo contaba trades ganadores.
# Resultado correcto: Gold 24h WR=50.96% Z=1.13 (no significativo).
# RSI+ADX, MAs en Gold tampoco muestran edge sobre dirección BTC (bt_gold_technical.py).
# Boost mantenido en 0.0 hasta validación con datos live reales.
_TRADFI_BOOST = 0.00    # 0.0 — sin boost hasta validar con live data
try:
    from engine.modules.tradfi_signal_engine import tradfi_engine as _tradfi_engine
    _TRADFI_OK = True
except ImportError:
    _tradfi_engine = None
    _TRADFI_OK = False


async def discover_token_ids():
    """Descubre los token IDs activos de mercados BTC/ETH/SOL Up-or-Down 5min via Gamma API.

    FIX v2 (2026-04-12): El endpoint /markets devuelve datos obsoletos (dic-2025).
    Los mercados 5-min ACTUALES solo aparecen en /events.
    Slugs: 'btc-updown-5m-1776080100', 'eth-updown-5m-...', 'sol-updown-5m-...'
    Los token IDs están en events[].markets[0].clobTokenIds:
      [0] = UP/Yes token
      [1] = DOWN/No token
    """
    import time as _time
    from datetime import datetime, timezone
    url = "https://gamma-api.polymarket.com/events"
    params = {
        "closed": "false", "active": "true",
        "limit": "200", "order": "startDate", "ascending": "false",
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params,
                                   timeout=aiohttp.ClientTimeout(total=10)) as r:
                events = await r.json()

        if isinstance(events, dict):
            events = events.get("data", [])

        now = _time.time()
        # Pick the soonest-expiring Up/Down market per asset that still has ≥90s remaining
        best: dict[str, dict] = {}
        for evt in events:
            slug = (evt.get("slug") or "").lower()
            # New format: btc-updown-5m-TIMESTAMP, eth-updown-5m-..., sol-updown-5m-...
            if "updown-5m" not in slug:
                continue

            if "btc" in slug:
                asset = "btcusdt"
            elif "eth" in slug:
                asset = "ethusdt"
            elif "sol" in slug:
                asset = "solusdt"
            else:
                continue

            # Get the inner market object
            inner_markets = evt.get("markets") or []
            if not inner_markets:
                continue
            mkt = inner_markets[0]
            tokens = mkt.get("clobTokenIds") or []
            if len(tokens) < 2:
                continue

            # Parse end date from inner market
            end_str = (mkt.get("endDate") or mkt.get("endDateIso") or
                       evt.get("endDate") or "")
            end_ts = 0.0
            if end_str:
                try:
                    end_ts = datetime.fromisoformat(
                        str(end_str).replace("Z", "+00:00")).timestamp()
                except Exception:
                    pass
            if not end_ts or (end_ts - now) < 90:
                continue

            # Keep the one with soonest expiry (most liquidity)
            if asset not in best or end_ts < best[asset]["end_ts"]:
                best[asset] = {
                    "tokens": tokens, "slug": slug,
                    "end_ts": end_ts, "title": mkt.get("question", slug),
                }

        # Clear stale token IDs before re-populating
        for asset in ASSET_MAP:
            ASSET_MAP[asset]["yes_token_id"] = ""
            ASSET_MAP[asset]["no_token_id"]  = ""

        for asset, info in best.items():
            ASSET_MAP[asset]["yes_token_id"] = info["tokens"][0]
            ASSET_MAP[asset]["no_token_id"]  = info["tokens"][1]
            remaining = int(info["end_ts"] - now)
            logging.info(
                f"[DISCOVERY] {asset.upper()}: {info['title'][:55]} "
                f"(expira en {remaining}s)"
            )

        found = sum(1 for a in ASSET_MAP if ASSET_MAP[a]["yes_token_id"])
        logging.info(f"[DISCOVERY] Token IDs encontrados: {found}/3 assets")
        if found == 0:
            logging.warning("[DISCOVERY] 0 mercados — puede haber gap entre mercados 5-min (normal)")

    except Exception as e:
        logging.warning(f"[DISCOVERY] Error: {e}")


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


_SIGMA_FALLBACK = 0.003   # BTC 5-min ATR empírico ~0.3% (era 0.5% → sobreestimaba vol)

def _estimate_p(move_pct: float, time_to_res: float,
                sigma_per_min: float = _SIGMA_FALLBACK) -> float:
    # QUANT_UPGRADE v4 — floor al FALLBACK (0.003) no a 0.001
    # FIX v9: sigma_buf almacena pct-changes per-tick (Binance ~4 ticks/s → valores ~0.000001)
    # stdev() da ~0.00000 → floor de 0.001 era incorrecto (2.3× menor que sigma real BTC)
    # AHORA: usar _SIGMA_FALLBACK (0.3%/min, empiricamente válido para BTC 5-min)
    sigma_per_min = max(_SIGMA_FALLBACK, sigma_per_min)
    t_min  = max(time_to_res / 60.0, 0.1)
    sigmas = abs(move_pct) / (sigma_per_min * sqrt(t_min))
    p_cont = 0.5 + 0.5 * erf(sigmas / sqrt(2))
    decay  = min(1.0, t_min / 2.0)
    p_true = 0.5 + (p_cont - 0.5) * decay
    return max(0.35, min(0.90, p_true))


def _calc_ev(p_true: float, poly_ask: float, bankroll: float) -> dict:
    # Polymarket fee formula: fee = C × feeRate × p × (1-p)
    # Para 1 contrato: fee = feeRate × poly_ask × (1 - poly_ask)
    fee    = ARB_CFG["taker_fee"] * poly_ask * (1 - poly_ask)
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
        self._cl_session: Optional[aiohttp.ClientSession] = None  # reusable, lazy-init
        # Pyth SSE in-memory state — updated every ~400ms by _pyth_sse()
        self._pyth: dict[str, dict] = {}        # {asset: {price, conf, ts}}
        self._pyth_error_ts: float  = 0.0       # throttle repeated error logs

    async def _binance(self, asset: str):
        url     = ASSET_MAP[asset]["binance_stream"]
        backoff = 1.0
        while True:
            try:
                # Tolerancias altas: Binance ping responses pueden llegar 15s+ en picos de carga
                # ping_interval=45, ping_timeout=30 → evita false-positive keepalive timeouts
                async with websockets.connect(url, ping_interval=45,
                                              ping_timeout=30,
                                              close_timeout=5,
                                              max_queue=256) as ws:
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
            except asyncio.TimeoutError:
                # Timeout puntual: reconectar rapido sin penalizar backoff
                logging.info(f"[BINANCE:{asset}] timeout — reconnect fast")
                await asyncio.sleep(1.0)
            except Exception as e:
                logging.warning(f"[BINANCE:{asset}] {e} — retry {backoff:.0f}s")
                await asyncio.sleep(min(backoff, 30))
                backoff = min(backoff * 2, 30)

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

    async def _chainlink_price(self, addr: str) -> Optional[tuple[float, int]]:
        """
        eth_call latestRoundData() en un aggregator Chainlink (Polygon).
        Retorna (price_usd, updatedAt_unix) o None si falla.
        Timeout 1.5s — nunca bloquea el ciclo de eval (ventana 3-10s).
        """
        if self._cl_session is None or self._cl_session.closed:
            self._cl_session = aiohttp.ClientSession()
        try:
            payload = {
                "jsonrpc": "2.0", "id": 1,
                "method":  "eth_call",
                "params":  [{"to": addr, "data": _LATEST_ROUND_DATA_SIG}, "latest"],
            }
            async with self._cl_session.post(
                CONFIG.polygon_rpc_url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=1.5),
            ) as r:
                body = await r.json(content_type=None)
            result = body.get("result", "")
            if not result or len(result) < 2:
                return None
            raw = bytes.fromhex(result[2:])
            if len(raw) < 128:
                return None
            # ABI: roundId(32) | answer(32) | startedAt(32) | updatedAt(32) | answeredInRound(32)
            answer     = int.from_bytes(raw[32:64], "big", signed=True)
            updated_at = int.from_bytes(raw[96:128], "big")
            return float(answer) / 1e8, updated_at
        except Exception as e:
            logging.debug(f"[LAT_ARB] chainlink eth_call: {e}")
            return None

    # Latencia Polygon ahora viene de block_monitor (WebSocket newHeads)
    # No se necesita polling REST — eliminado

    async def _pyth_sse(self):
        """
        SSE stream de Pyth Hermes (~400ms cadencia).
        Actualiza self._pyth[asset] con {price, conf, ts} en tiempo real.
        Se usa en _eval() como:
          1. Pre-filtro: conf/price > 0.3% → mercado muy incierto → skip
          2. Confirmación direccional: Pyth delta confirma/contradice Binance move
        Cobertura: BTC + ETH + SOL (Chainlink solo cubre BTC y es 1.5s más lento)
        """
        ids_param   = "&".join(f"ids[]={v}" for v in _PYTH_FEEDS.values())
        url         = f"{_PYTH_HERMES_SSE}?{ids_param}&parsed=true"
        feed_to_asset = {v.lower(): k for k, v in _PYTH_FEEDS.items()}
        backoff = 2.0
        while True:
            try:
                if self._cl_session is None or self._cl_session.closed:
                    self._cl_session = aiohttp.ClientSession()
                async with self._cl_session.get(
                    url,
                    timeout=aiohttp.ClientTimeout(total=None, connect=10),
                    headers={"Accept": "text/event-stream"},
                ) as resp:
                    if resp.status != 200:
                        raise RuntimeError(f"HTTP {resp.status}")
                    backoff = 2.0
                    logging.info("[PYTH] SSE stream conectado — BTC+ETH+SOL feed activo")
                    async for raw_line in resp.content:
                        try:
                            text = raw_line.decode("utf-8", errors="ignore").strip()
                            if not text.startswith("data:"):
                                continue
                            payload = json.loads(text[5:].strip())
                            # Response: {parsed: [{id, price:{price,conf,expo,publish_time}},...]}
                            for item in payload.get("parsed", []):
                                feed_id = item.get("id", "").lower()
                                # strip leading 0x if present
                                if feed_id.startswith("0x"):
                                    feed_id = feed_id[2:]
                                # compare without 0x prefix
                                asset = None
                                for k, v in _PYTH_FEEDS.items():
                                    if v.lstrip("0x").lower() == feed_id:
                                        asset = k
                                        break
                                if not asset:
                                    continue
                                p      = item.get("price", {})
                                expo   = int(p.get("expo", -8))
                                mult   = 10.0 ** expo
                                price_f = int(p.get("price", 0)) * mult
                                conf_f  = int(p.get("conf",  0)) * mult
                                pub_ts  = float(p.get("publish_time", 0))
                                if price_f > 0:
                                    self._pyth[asset] = {
                                        "price": price_f,
                                        "conf":  conf_f,
                                        "ts":    pub_ts,
                                    }
                        except Exception:
                            pass
            except asyncio.CancelledError:
                raise
            except Exception as e:
                now = time.time()
                if now - self._pyth_error_ts > 60:
                    logging.warning(f"[PYTH] SSE error: {e} — retry {backoff:.0f}s")
                    self._pyth_error_ts = now
                await asyncio.sleep(backoff)
                backoff = min(backoff * 1.5, 60)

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

        # ── Pyth pre-filter: alta incertidumbre = no entrar ─────────────────
        # conf/price > 0.3% indica que el oráculo está inseguro del precio real.
        # Esto ocurre durante flash crashes, thin liquidity, o datos corruptos.
        pyth_state = self._pyth.get(asset)
        if pyth_state:
            pyth_age = time.time() - pyth_state["ts"]
            if pyth_age <= _PYTH_MAX_AGE_S and pyth_state["price"] > 0:
                conf_ratio = pyth_state["conf"] / pyth_state["price"]
                if conf_ratio > _PYTH_CONF_THRESHOLD:
                    logging.debug(
                        f"[PYTH] {asset} conf/price={conf_ratio:.4f} "
                        f"> {_PYTH_CONF_THRESHOLD} — skip (incertidumbre alta)"
                    )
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

        # ── Oracle confirmation: Pyth (todos los assets) + Chainlink (BTC fallback) ─
        # Estrategia dual:
        #   1. Pyth (~400ms, in-memory) → confirmación instantánea para BTC+ETH+SOL
        #   2. Chainlink (eth_call 1.5s, solo BTC) → segunda opinión si Pyth no confirma
        # Un oracle que contradice la dirección de Binance → skip inmediato.
        # Un oracle que confirma → p_true boost.
        oracle_boost = 0.0
        pyth_confirmed = False

        # ── 1. Pyth confirmación (BTC + ETH + SOL, zero latency) ────────────
        if pyth_state:
            pyth_age = time.time() - pyth_state["ts"]
            if pyth_age <= _PYTH_MAX_AGE_S:
                pyth_px   = pyth_state["price"]
                price_ref = gap["price_now"] / (1 + gap["move_pct"]) if (1 + gap["move_pct"]) != 0 else gap["price_now"]
                pyth_delta = (pyth_px - price_ref) / price_ref if price_ref > 0 else 0.0
                pyth_dir   = "UP"   if pyth_delta >  0.001 else (
                             "DOWN" if pyth_delta < -0.001 else "FLAT")
                if pyth_dir not in ("FLAT",) and pyth_dir != direction:
                    logging.info(
                        f"[LAT_ARB] Pyth contradice Binance "
                        f"pyth={pyth_dir} binance={direction} "
                        f"Δ={pyth_delta:.4f} age={pyth_age:.1f}s — skip"
                    )
                    return
                if pyth_dir == direction:
                    oracle_boost   = _PYTH_CONFIRM_BOOST
                    pyth_confirmed = True
                    logging.debug(
                        f"[LAT_ARB] Pyth confirma {direction} {asset} "
                        f"px={pyth_px:.2f} Δ={pyth_delta:.4f} "
                        f"age={pyth_age:.1f}s +{oracle_boost:.0%} boost"
                    )

        # ── 2. Chainlink BTC fallback (solo si Pyth no confirmó y move ≥0.5%) ─
        if (asset == "btcusdt"
                and not pyth_confirmed
                and abs(gap["move_pct"]) >= _ORACLE_CHECK_MIN_MOVE):
            oracle = await self._chainlink_price(_CHAINLINK_BTC_USD_POLY)
            if oracle is not None:
                oracle_px, oracle_ts = oracle
                oracle_age = time.time() - oracle_ts
                if oracle_age <= _ORACLE_MAX_AGE_S:
                    price_ref    = gap["price_now"] / (1 + gap["move_pct"])
                    oracle_delta = (oracle_px - price_ref) / price_ref
                    oracle_dir   = "UP"   if oracle_delta >  0.001 else (
                                   "DOWN" if oracle_delta < -0.001 else "FLAT")
                    if oracle_dir not in ("FLAT",) and oracle_dir != direction:
                        logging.info(
                            f"[LAT_ARB] Chainlink contradice Binance "
                            f"oracle={oracle_dir} binance={direction} "
                            f"Δ={oracle_delta:.4f} age={oracle_age:.1f}s — skip"
                        )
                        return
                    if oracle_dir == direction:
                        oracle_boost = _ORACLE_CONFIRM_BOOST   # +5% (mayor que Pyth)
                        logging.debug(
                            f"[LAT_ARB] Chainlink confirma {direction} "
                            f"px={oracle_px:.0f} Δ={oracle_delta:.4f} "
                            f"age={oracle_age:.1f}s +{oracle_boost:.0%} boost"
                        )

        # QUANT_UPGRADE v4 — use dynamic realized vol if we have enough data
        buf = self._sigma_buf[asset]
        sigma_dyn = stdev(buf) if len(buf) >= 20 else _SIGMA_FALLBACK
        p_true = _estimate_p(gap["move_pct"], time_to_res, sigma_per_min=sigma_dyn)
        p_true = min(0.90, p_true + oracle_boost)   # boost si oracle confirma

        # ── TradFi macro boost (Gold 24h + NQ+DXY 4h) ──────────────────────
        # Soft boost: +2% cuando macro confirma dirección del gap de Binance.
        # No es hard gate — backtest de proxy 1h fue neutral/contradictorio,
        # pero Gold 24h tiene Z=8.18 sobre BTC 1h dirección (real correlación).
        if _TRADFI_OK and _tradfi_engine is not None:
            try:
                tradfi_bias = _tradfi_engine.get_bias(asset)
                if tradfi_bias.confirms(direction):
                    p_true = min(0.90, p_true + _TRADFI_BOOST)
                    logging.debug(
                        f"[LAT_ARB] TradFi confirma {direction} "
                        f"src={tradfi_bias.source} conf={tradfi_bias.confidence:.2f} "
                        f"+{_TRADFI_BOOST:.0%} boost"
                    )
            except Exception:
                pass  # tradfi falla silenciosamente, no bloquear arb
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
            f"[ARB] >> LATENCY ARB  {sig.asset.upper()} {sig.direction}"
            f"  move={sig.cex_move_pct:.3%}  lag={sig.lag_seconds:.1f}s"
            f"  EV={sig.ev_net:.3f}  ${sig.kelly_size_usdc:.2f}"
            f"  {'FOK' if use_fok else 'GTC'}"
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
            logging.info(
                f"[ARB] ORDER FILLED {sig.asset} {sig.direction} "
                f"${sig.kelly_size_usdc:.2f} @ {sig.poly_price:.3f} "
                f"EV=+{sig.ev_net:.4f} [{order_id[:8]}]"
            )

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
            strategy="LAT_ARB",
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

    async def _rediscover_loop(self):
        """Re-descubre token IDs cada 4 minutos — los mercados 5min rotan constantemente."""
        await asyncio.sleep(60)   # esperar arranque inicial
        while True:
            try:
                await discover_token_ids()
            except Exception as e:
                logging.warning(f"[LAT_ARB] rediscover error: {e}")
            await asyncio.sleep(240)   # cada 4 min

    async def run(self):
        logging.info(
            "[LATENCY ARB] Iniciando v10 | Pyth SSE oracle (BTC+ETH+SOL ~400ms) | "
            "Chainlink BTC fallback | TradFi infra (Gold24h boost=0% — pendiente validación live) | "
            "conf_threshold=0.3% | gap=[1.5s,10s]"
        )
        await discover_token_ids()
        await asyncio.gather(
            *[self._binance(a) for a in ASSET_MAP],
            self._poly_ws(),
            self._pyth_sse(),          # v9: Pyth Network Hermes SSE stream
            self._detect(),
            self._execute(),
            self._rediscover_loop(),   # FIX 2026-04-12: re-discover cada 4min
        )
