"""
BTC Copy Trader — Piloto experimental para mercados BTC 5m/15m/intraday.

Estrategia: copiar wallets whale identificadas como Latency Arb / Señal Privada.
Diferencias clave vs copy_trader / elite_copy_trader:
  - Solo mercados BTC (btc-updown-5m, btc-updown-15m, bitcoin-up-or-down)
  - Precio: $0.42-$0.72 (entradas tempranas antes de que el mercado resuelva)
  - Min tamaño del líder: variable por tipo ($300 para 5m, $100 para 15m)
  - Budget: $5.00 total, $1.00 por trade (HARD CAP irrompible)
  - Emergency exit: precio < $0.30 sell inmediato (vela ya fue al otro lado)
  - 5m: max_age=90s (mercado vence pronto)
  - 15m: max_age=600s (10 min de ventana cómoda)
  - Journal separado: logs/btc_copy_journal.jsonl
  - NO comparte slots de posición con copy_trader principal
  - Log prefix: [GENGAR_BTC]

Wallets 5m (Latency Arb / Señal privada — grandes trades):
  rank 8  — 0x2d8b401d2f... — avg $8,232
  rank 18 — 0x3a847382ad... — avg $3,000
  rank 23 — 0xeebde7a0e0... — avg $3,400
  rank 46 — 0x476639d984... — avg   $974
  rank 56 — 0x674887d1ac... — avg   $539
  NEW     — 0x45bc74ef...   — avg $3,130  23 bets (whale-scan v6)
  NEW     — 0xb6e9b13e...   — avg $1,148  "altsi", 15 bets
  NEW     — 0xb066420c...   — avg $1,090  14 bets
  NEW     — 0x1f3426a0...   — avg $1,033  "notabot6767", 9 bets
  NEW     — 0x7347d329...   — avg   $939  23 bets (whale-scan v6)
  NEW     — 0xe9076a87...   — avg   $716  51 bets (whale-scan v6)

Wallets 15m adicionales (especialistas BTC 15m, activos hoy):
  rank 60  — 0xa3d043b2da... — avg $487
  rank 83  — 0xd4253cf046... — avg $454
  rank 105 — 0xda8f19a077... — avg $173
  rank 122 — 0x927f7694de... — avg $234
  rank 169 — 0x28b976aa1c... — avg $436
  NEW      — 0x5be33060...   — avg $605  "minmining", 93 bets (whale-scan v6)
  NEW      — 0x8d1d5d1c...   — avg $941  "CERTova", 17 bets
  NEW      — 0xde74ffac...   — avg $345  84 bets

Version: v2 whale-scan final (2026-04-06)
"""

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Optional

import aiohttp
from eth_account import Account
from web3 import Web3
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from engine.modules.kelly_engine import (
    KellyParams, compute_kelly, estimate_p_fill,
)
from engine.modules.gas_oracle import GasOracle
from engine.modules.chain_watcher import ChainWatcher

WALLET = Account.from_key(CONFIG.poly_private_key).address

# ── Wallets BTC whale objetivo ────────────────────────────────────────────────
# Tipo "5m": grandes traders, min_age 90s, min_leader_usdc $300
# Tipo "15m": especialistas 15m, min_age 600s, min_leader_usdc $100
BTC_WHALE_WALLETS = [
    # --- 5m whales (Latency Arb / Señal privada, grandes trades) ---
    {"name": "btc_r8",  "wallet": "0x2d8b401d2f0e6937afebf18e19e11ca568a5260a",
     "rank": 8,  "avg_usdc": 8232, "type": "5m"},
    {"name": "btc_r18", "wallet": "0x3a847382ad6fff9be1db4e073fd9b869f6884d44",
     "rank": 18, "avg_usdc": 3000, "type": "5m"},
    {"name": "btc_r23", "wallet": "0xeebde7a0e019a63e6b476eb425505b7b3e6eba30",
     "rank": 23, "avg_usdc": 3400, "type": "5m"},
    {"name": "btc_r46", "wallet": "0x476639d9845d7a0261cb005dae6473f089ff5a03",
     "rank": 46, "avg_usdc": 974,  "type": "5m"},
    {"name": "btc_r56", "wallet": "0x674887d1ac838099a48b629dff53f25b7b87ee08",
     "rank": 56, "avg_usdc": 539,  "type": "5m"},
    # --- 15m specialists (menor tamaño, más tiempo, más copiable) ---
    {"name": "btc_r60",  "wallet": "0xa3d043b2da34f58045c6485d3f89b798b2b0ec04",
     "rank": 60,  "avg_usdc": 487, "type": "15m"},
    {"name": "btc_r83",  "wallet": "0xd4253cf046d1e7080c2bab443737710d55a9c0e4",
     "rank": 83,  "avg_usdc": 454, "type": "15m"},
    {"name": "btc_r105", "wallet": "0xda8f19a077db26a7c640bd5055e0a750665f83d9",
     "rank": 105, "avg_usdc": 173, "type": "15m"},
    {"name": "btc_r122", "wallet": "0x927f7694de44d19a72bce76254e628d1c141d215",
     "rank": 122, "avg_usdc": 234, "type": "15m"},
    {"name": "btc_r169", "wallet": "0x28b976aa1ca37a46bb5be373bac7677d3dda531f",
     "rank": 169, "avg_usdc": 436, "type": "15m"},
    # --- v6 NEW: candidatos detectados por whale-scan 2026-04-06 ---
    # 5m nuevos (avg >$680, >=8 bets)
    {"name": "btc_new1",    "wallet": "0x45bc74efa620b45c02308acaecdff1f7c06f978b",
     "rank": 0, "avg_usdc": 3130, "type": "5m"},   # mayor whale nuevo, avg $3130, 23 bets, max $15478
    {"name": "btc_altsi",   "wallet": "0xb6e9b13eff71f87342e8baeff56ae2afb3b53008",
     "rank": 0, "avg_usdc": 1148, "type": "5m"},   # "altsi", avg $1148, 15 bets 5m
    {"name": "btc_b066",    "wallet": "0xb066420c951615bbda3cee4092b6c06b1a1ca0d7",
     "rank": 0, "avg_usdc": 1090, "type": "5m"},   # avg $1090, 14 bets 5m
    {"name": "btc_notabot", "wallet": "0x1f3426a0283b25c59ef710d47957d3ca2fdf00f7",
     "rank": 0, "avg_usdc": 1033, "type": "5m"},   # "notabot6767", avg $1033, 9 bets 5m
    {"name": "btc_new3",    "wallet": "0x7347d3291b321d2ee8d43d24aff244e7fb8c3d35",
     "rank": 0, "avg_usdc": 939,  "type": "5m"},   # avg $939, 23 bets (17 5m + 6 15m)
    {"name": "btc_new4",    "wallet": "0xe9076a87c5ed90ef16e6fe6529c943baeca0cff6",
     "rank": 0, "avg_usdc": 716,  "type": "5m"},   # avg $716, 51 bets (43 5m + 8 15m)
    # 15m nuevos (avg >$600, >=21 bets)
    {"name": "btc_minmin",  "wallet": "0x5be33060fb3f9bd11e339dc51a16970876b6a082",
     "rank": 0, "avg_usdc": 605,  "type": "15m"},  # "minmining", avg $605, 93 bets 15m
    {"name": "btc_certova", "wallet": "0x8d1d5d1c6041b13fc708b5d9f668070e1724ed4a",
     "rank": 0, "avg_usdc": 941,  "type": "15m"},  # "CERTova", avg $941, 17 bets
    {"name": "btc_de74",    "wallet": "0xde74ffac7666be86da5126e0a1094b03932a0ef0",
     "rank": 0, "avg_usdc": 345,  "type": "15m"},  # avg $345, 84 bets 15m, max $3437
]

# ── Parámetros del piloto ─────────────────────────────────────────────────────
BTC_TOTAL_BUDGET     = 8.00   # v2: $8.00 total (16 wallets, más cobertura)
BTC_MAX_TRADE_USDC   = 1.50   # v2: $1.50 por trade (era $1.00, wallets más grandes)
BTC_MIN_PRICE        = 0.42   # solo entradas tempranas (el whale entra con edge)
BTC_MAX_PRICE        = 0.72   # si ya está > $0.72 = mercado casi resuelto, llegamos tarde
BTC_EMERGENCY_EXIT   = 0.30   # precio < $0.30 → sell (vela fue al otro lado)
BTC_MAX_OPEN         = 4      # v2: máximo 4 posiciones BTC abiertas (era 3)
BTC_POLL_S           = 4      # polling REST cada 4 segundos (mercado mueve rápido)
BTC_MONITOR_S        = 15     # scan de posiciones abiertas cada 15 segundos

# Parámetros diferenciados por tipo de mercado
_TYPE_PARAMS = {
    "5m":  {"max_age_s": 90,  "min_leader_usdc": 300.0, "days": 0.004},  # ~5-6 min
    "15m": {"max_age_s": 600, "min_leader_usdc": 100.0, "days": 0.011},  # ~15-16 min
}

TAKER_FEE_RATE = 0.072  # Crypto taker fee (doc oficial Polymarket: 7.2%)
# Formula real: fee = stake × feeRate × (1-ask)   [derivado de C×feeRate×p×(1-p)]
MIN_EV_USDC    = 0.003        # umbral mínimo — trades pequeños

# Keywords que identifican un mercado BTC copy-able
_BTC_MARKET_SLUGS = (
    "btc-updown-5m",
    "btc-updown-15m",
    "btc-updown-4h",
    "bitcoin-up-or-down",
    "bitcoin-above-on",
)

def _is_btc_market(title: str, market_slug: str = "") -> tuple[bool, str]:
    """
    True si el mercado es de dirección BTC (5m, 15m, intraday).
    Retorna (es_btc: bool, tipo: str) donde tipo = '5m' | '15m' | 'intraday' | ''
    """
    t = (title + " " + market_slug).lower()
    # Excluir mercados de precio a fin de mes/año (resolución lenta, sin edge de timing)
    if any(k in t for k in ("what-price-will", "bitcoin-price-on", "will bitcoin hit")):
        return False, ""
    if "btc-updown-5m" in t:
        return True, "5m"
    if "btc-updown-15m" in t or "btc-updown-4h" in t:
        return True, "15m"
    if "bitcoin-up-or-down" in t or "bitcoin-above-on" in t:
        return True, "15m"   # intraday tratados como 15m (mayor ventana de tiempo)
    return False, ""

def _estimate_leader_usdc(trade: dict) -> float:
    """Estima el tamaño en USDC del trade del líder."""
    size  = float(trade.get("size", 0) or 0)
    price = float(trade.get("price", 0) or trade.get("curPrice", 0) or 0.5)
    cost  = float(trade.get("initialValue", 0) or 0)
    if cost > 0:
        return cost
    if size > 0 and price > 0:
        return round(size * price, 2)
    return 0.0


# ── Telegram ─────────────────────────────────────────────────────────────────
async def _tg(msg: str) -> None:
    if not CONFIG.telegram_token or not CONFIG.telegram_chat_id:
        return
    url = f"https://api.telegram.org/bot{CONFIG.telegram_token}/sendMessage"
    try:
        async with aiohttp.ClientSession() as s:
            await s.post(url,
                json={"chat_id": CONFIG.telegram_chat_id, "text": f"[BTC] {msg}"},
                timeout=aiohttp.ClientTimeout(total=5))
    except Exception:
        pass


# ── Journal propio ─────────────────────────────────────────────────────────────
_BTC_JOURNAL_PATH = Path("logs/btc_copy_journal.jsonl")

def _journal_record(entry: dict) -> None:
    try:
        _BTC_JOURNAL_PATH.parent.mkdir(exist_ok=True)
        with open(_BTC_JOURNAL_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as e:
        logging.warning(f"[GENGAR_BTC] journal error: {e}")

def _journal_stats() -> dict:
    try:
        if not _BTC_JOURNAL_PATH.exists():
            return {"trades": 0, "wins": 0, "pnl": 0.0}
        trades = [json.loads(l) for l in _BTC_JOURNAL_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
        wins = sum(1 for t in trades if t.get("won"))
        pnl  = sum(t.get("pnl", 0) for t in trades)
        return {"trades": len(trades), "wins": wins, "pnl": pnl}
    except Exception:
        return {"trades": 0, "wins": 0, "pnl": 0.0}


class BtcCopyTrader:
    """Piloto BTC: copia trades de 5 wallets whale en mercados BTC 5m/15m."""

    name = "btc_copy_trader"

    def __init__(self, client: ClobClient, kill_switch: KillSwitch):
        self.client     = client
        self.ks         = kill_switch

        # Capital tracking
        self._spent:       float = 0.0   # USDC gastado en esta sesión
        self._open_usdc:   float = 0.0
        self._pnl:         float = 0.0
        self._open_positions: dict[str, dict] = {}  # token_id → {title, size, cost, ts}

        # Dedup
        self._seen_trades:  set[str] = set()
        self._seen_tokens:  set[str] = set()

        self._gas_oracle: Optional[GasOracle] = None
        self._w3:         Optional[Web3]      = None
        self._session:    Optional[aiohttp.ClientSession] = None

        logging.info(
            f"[GENGAR_BTC] Iniciado — Budget=${BTC_TOTAL_BUDGET:.2f} "
            f"| MaxTrade=${BTC_MAX_TRADE_USDC:.2f} "
            f"| Precio={BTC_MIN_PRICE:.2f}–{BTC_MAX_PRICE:.2f} "
            f"| Wallets={len(BTC_WHALE_WALLETS)}"
        )

    # ── Utilidades ───────────────────────────────────────────────────────────

    def _budget_remaining(self) -> float:
        return max(0.0, BTC_TOTAL_BUDGET - self._spent)

    def _get_gas_oracle(self) -> GasOracle:
        if self._gas_oracle is None:
            self._gas_oracle = GasOracle()
        return self._gas_oracle

    def _current_latency_ms(self) -> float:
        try:
            from engine.modules.tg_commands import TG_STATE
            return TG_STATE.get("latency_ms", 600.0)
        except Exception:
            return 600.0

    async def _available_balance(self) -> float:
        """Balance USDC on-chain (lectura rápida via REST)."""
        try:
            url = f"https://data-api.polymarket.com/positions?user={WALLET}&sizeThreshold=0"
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=6)) as r:
                if r.status != 200:
                    return 0.0
                # No usamos esto para balance — usamos budget restante como proxy
                pass
        except Exception:
            pass
        return self._budget_remaining()

    # ── Book / precio actual ──────────────────────────────────────────────────

    async def _get_ask(self, token_id: str) -> Optional[float]:
        """Retorna el mejor ask actual del CLOB."""
        try:
            url = f"https://clob.polymarket.com/book?token_id={token_id}"
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status != 200:
                    return None
                data = await r.json()
            asks = sorted(data.get("asks", []), key=lambda x: float(x.get("price", 1)))
            if asks:
                return float(asks[0]["price"])
        except Exception:
            pass
        return None

    async def _get_book_depth(self, token_id: str) -> tuple[float, float]:
        """Retorna (best_ask, depth_usdc) del mejor nivel ask."""
        try:
            url = f"https://clob.polymarket.com/book?token_id={token_id}"
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status != 200:
                    return 0.0, 0.0
                data = await r.json()
            asks = sorted(data.get("asks", []), key=lambda x: float(x.get("price", 1)))
            if asks:
                best_ask = float(asks[0]["price"])
                depth = sum(float(a["price"]) * float(a.get("size", 0)) for a in asks[:3])
                return best_ask, depth
        except Exception:
            pass
        return 0.0, 0.0

    # ── Info de mercado (title, days_to_expiry) ───────────────────────────────

    async def _fetch_market_info(self, token_id: str) -> dict:
        """Obtiene title y days_to_expiry para un token."""
        try:
            url = f"https://gamma-api.polymarket.com/markets?clob_token_ids={token_id}"
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=6)) as r:
                if r.status != 200:
                    return {}
                data = await r.json()
            mkts = data if isinstance(data, list) else data.get("markets", [])
            if not mkts:
                return {}
            mkt = mkts[0]
            end_ts = float(mkt.get("endDate") or mkt.get("end_date_iso") or 0)
            if not end_ts:
                end_str = mkt.get("end_date_iso") or mkt.get("endDate") or ""
                if isinstance(end_str, str) and end_str:
                    from datetime import datetime, timezone
                    try:
                        end_ts = datetime.fromisoformat(
                            end_str.replace("Z", "+00:00")
                        ).timestamp()
                    except Exception:
                        end_ts = 0
            days = max(0.003, (end_ts - time.time()) / 86400) if end_ts else 0.003
            title = mkt.get("question") or mkt.get("title") or ""
            slug  = mkt.get("slug") or mkt.get("market_slug") or ""
            return {"title": title, "slug": slug, "days_to_expiry": days}
        except Exception as e:
            logging.debug(f"[GENGAR_BTC] market_info error {token_id[:10]}: {e}")
            return {}

    # ── Sell en CLOB ─────────────────────────────────────────────────────────

    async def _sell_clob(self, token_id: str, size: float, price: float, title: str,
                         reason: str = "exit") -> None:
        sell_price = max(0.01, price - 0.05)   # vender con spread a favor de fill
        logging.info(
            f"[GENGAR_BTC] SELL {reason} {title[:35]} "
            f"size={size:.2f}sh @ {sell_price:.3f}"
        )
        try:
            if CONFIG.dry_run:
                logging.info("[GENGAR_BTC] DRY RUN — sell simulado")
                return
            loop = asyncio.get_event_loop()
            order = await loop.run_in_executor(None, lambda: self.client.create_order(
                OrderArgs(
                    token_id=token_id,
                    price=sell_price,
                    size=size,
                    side="SELL",
                ),
                options={"tick_size": 0.01}
            ))
            resp = await loop.run_in_executor(None, lambda: self.client.post_order(
                order, OrderType.GTC
            ))
            logging.info(f"[GENGAR_BTC] Sell {reason} submitted: {resp}")
        except Exception as e:
            logging.warning(f"[GENGAR_BTC] Sell {reason} error {title[:25]}: {e}")

    # ── Place buy order ───────────────────────────────────────────────────────

    async def _place_buy(self, token_id: str, price: float, size: float,
                         actual_usdc: float, title: str, leader: dict,
                         ev_net: float, p_win: float) -> bool:
        logging.info(
            f"[GENGAR_BTC] [{leader['name']}] {title[:40]}\n"
            f"       price={price:.3f} size={size:.2f}sh ${actual_usdc:.2f} "
            f"p_win={p_win:.3f} EV_net=${ev_net:.3f}"
        )

        if CONFIG.dry_run:
            self._spent       += actual_usdc
            self._open_usdc   += actual_usdc
            self._open_positions[token_id] = {
                "title": title, "size": size,
                "cost": actual_usdc, "ts": time.time(),
                "leader": leader["name"],
            }
            asyncio.create_task(_tg(
                f"DRY BUY {title[:40]}\n"
                f"${actual_usdc:.2f} @ {price:.3f} p_win={p_win:.2f}"
            ))
            return True

        try:
            loop  = asyncio.get_event_loop()
            order = await loop.run_in_executor(None, lambda: self.client.create_order(
                OrderArgs(token_id=token_id, price=price, size=size, side="BUY"),
                options={"tick_size": 0.01}
            ))
            resp = await loop.run_in_executor(None, lambda: self.client.post_order(
                order, OrderType.FOK
            ))
            logging.info(
                f"[GENGAR_BTC] ORDER FILLED  {leader_name.upper()} -> {title[:35]}"
                f"  ${actual_usdc:.2f} @ {price:.3f}"
            )

            self._spent       += actual_usdc
            self._open_usdc   += actual_usdc
            self._open_positions[token_id] = {
                "title": title, "size": size,
                "cost": actual_usdc, "ts": time.time(),
                "leader": leader["name"],
            }
            asyncio.create_task(_tg(
                f"BTC BUY [{leader['name']}]\n{title[:40]}\n"
                f"${actual_usdc:.2f} @ {price:.3f} | p_win={p_win:.2f} EV=${ev_net:.3f}\n"
                f"Budget restante: ${self._budget_remaining():.2f}"
            ))
            return True

        except Exception as e:
            logging.warning(f"[GENGAR_BTC] place_buy error {title[:25]}: {e}")
            return False

    # ── Evaluación de una señal de un líder ──────────────────────────────────

    async def _evaluate_signal(self, leader: dict, token_id: str,
                                leader_price: float, leader_usdc: float,
                                title: str, trade_age_s: float) -> None:
        """Evalúa si copiar una señal BTC whale y ejecuta si pasa todos los filtros."""

        # 0. Dedup
        if token_id in self._seen_tokens:
            return

        # 3. Verificar que es mercado BTC y obtener tipo (5m vs 15m)
        is_btc, mtype = _is_btc_market(title)
        if not is_btc:
            logging.debug(f"[GENGAR_BTC] SKIP — no es BTC market: {title[:40]}")
            return

        # Params diferenciados según tipo de mercado
        tparams = _TYPE_PARAMS.get(mtype, _TYPE_PARAMS["15m"])
        max_age_s      = tparams["max_age_s"]
        min_leader_usdc = tparams["min_leader_usdc"]
        days_to_exp    = tparams["days"]

        # Override de tipo según el líder si lo tiene declarado
        leader_type = leader.get("type", "5m")
        if leader_type != mtype and leader_type in _TYPE_PARAMS:
            # El líder es especialista de otro tipo — OK, usar params del mercado real
            pass

        # 1. Tamaño mínimo del líder (diferenciado por tipo)
        if leader_usdc < min_leader_usdc:
            logging.debug(
                f"[GENGAR_BTC] SKIP {leader['name']} — tamaño ${leader_usdc:.0f} "
                f"< ${min_leader_usdc} mínimo ({mtype})"
            )
            return

        # 2. Edad de la señal (diferenciada por tipo)
        if trade_age_s > max_age_s:
            logging.debug(
                f"[GENGAR_BTC] SKIP — señal vieja {trade_age_s:.0f}s > {max_age_s}s ({mtype})"
            )
            return

        # 4. Portfolio: max 3 posiciones BTC abiertas
        if len(self._open_positions) >= BTC_MAX_OPEN:
            logging.info(f"[GENGAR_BTC] SKIP — max {BTC_MAX_OPEN} posiciones BTC abiertas")
            return

        # 5. Budget disponible
        if self._budget_remaining() < BTC_MAX_TRADE_USDC:
            logging.warning(
                f"[GENGAR_BTC] Budget agotado — gastado=${self._spent:.2f} / ${BTC_TOTAL_BUDGET:.2f}"
            )
            return

        # 6. Precio actual del CLOB
        ask, depth = await self._get_book_depth(token_id)
        if ask <= 0:
            logging.debug(f"[GENGAR_BTC] SKIP — book vacío {title[:30]}")
            return

        if not (BTC_MIN_PRICE <= ask <= BTC_MAX_PRICE):
            logging.info(
                f"[GENGAR_BTC] SKIP — precio actual {ask:.3f} fuera de "
                f"[{BTC_MIN_PRICE},{BTC_MAX_PRICE}] {title[:30]}"
            )
            return

        # 7. Slippage desde precio del líder
        slippage = (ask - leader_price) / max(leader_price, 0.01)
        if slippage > 0.15:
            logging.info(
                f"[GENGAR_BTC] SKIP — slippage {slippage:.1%} > 15% "
                f"(lider={leader_price:.3f} actual={ask:.3f})"
            )
            return

        # 8. Kelly sizing
        latency_ms = self._current_latency_ms()
        p_fill = estimate_p_fill(
            book_depth_usdc=max(depth, 5.0),
            order_size_usdc=BTC_MAX_TRADE_USDC,
            latency_ms=latency_ms,
            slippage_pct=max(0.0, slippage),
            max_slippage=0.15,
        )

        # days_to_expiry diferenciado: 5m~4min, 15m~14min — Kelly con lockup mínimo
        # Hard cap $1.00 controla el sizing independientemente
        B = 1.0 - ask   # ganancia bruta por USDC si gana
        L = ask * 0.80  # pérdida máxima (podemos vender a $0.30 en emergencia)

        kelly_result = compute_kelly(
            KellyParams(
                p_fill=p_fill, gross_profit=B, max_loss=L,
                days_to_expiry=days_to_exp, bankroll=BTC_TOTAL_BUDGET,
            ),
            max_fraction=0.20,  # más permisivo: hasta 20% del budget BTC por trade
        )

        # p_win: para BTC whale, usamos price como señal fuerte + prior 0.60
        # (backtest: wallets Tipo 2/3 tienen WR real estimado 65-75%)
        PRIOR_ALPHA = 0.60 * 4.0   # prior Beta(2.4, 1.6) = WR prior 60%
        PRIOR_BETA  = 0.40 * 4.0
        stats = _journal_stats()
        wins   = stats["wins"]
        losses = stats["trades"] - wins
        from engine.modules.kelly_engine import get_bayesian_p_win
        p_bayes = get_bayesian_p_win(wins, losses, PRIOR_ALPHA, PRIOR_BETA)

        n       = wins + losses
        w_price = max(0.10, 0.35 * (1.0 - min(n, 20) / 20.0))
        p_win   = (1.0 - w_price) * p_bayes + w_price * ask
        p_win   = max(0.40, min(0.90, p_win))

        # 9. EV neto
        gas_cost = await self._get_gas_oracle().estimate_usdc("buy_order")
        usdc_to_use = min(BTC_MAX_TRADE_USDC, self._budget_remaining(), kelly_result.size_usdc)
        usdc_to_use = min(usdc_to_use, BTC_MAX_TRADE_USDC)   # doble verificación

        if usdc_to_use <= 0.10:
            logging.debug(f"[GENGAR_BTC] SKIP — usdc_to_use=${usdc_to_use:.2f} demasiado bajo")
            return

        # Formula real: fee = stake × feeRate × (1-ask)  →  EV = usdc×(p/ask - 1 - fee_rate×(1-ask)) - gas
        ev_net = usdc_to_use * (p_win / ask - 1.0 - TAKER_FEE_RATE * (1 - ask)) - gas_cost

        if ev_net < MIN_EV_USDC:
            logging.info(
                f"[GENGAR_BTC] SKIP EV=${ev_net:.3f} < ${MIN_EV_USDC} "
                f"(p_win={p_win:.3f} ask={ask:.3f}) {title[:30]}"
            )
            return

        # 10. Lock optimista (race condition entre ChainWatcher + REST)
        self._seen_tokens.add(token_id)

        size        = max(round(usdc_to_use / ask, 2), 1.0)
        actual_usdc = round(size * ask, 2)
        actual_usdc = min(actual_usdc, BTC_MAX_TRADE_USDC)   # nunca > $1.00

        logging.info(
            f"[GENGAR_BTC] SEÑAL OK [{leader['name']}] {title[:40]}\n"
            f"       lider_usdc=${leader_usdc:.0f} age={trade_age_s:.0f}s "
            f"slippage={slippage:.1%}\n"
            f"       ask={ask:.3f} p_win={p_win:.3f} EV=${ev_net:.3f} "
            f"size={size:.2f}sh ${actual_usdc:.2f}"
        )

        await self._place_buy(
            token_id, ask, size, actual_usdc, title, leader, ev_net, p_win
        )

    # ── On-chain signal (ChainWatcher callback) ───────────────────────────────

    async def _on_chain_signal(self, token_id: str, price: float,
                                usdc_size: float, wallet: str,
                                tx_hash: str = "") -> None:
        if tx_hash and tx_hash in self._seen_trades:
            return
        if tx_hash:
            self._seen_trades.add(tx_hash)

        leader = next(
            (l for l in BTC_WHALE_WALLETS if l["wallet"].lower() == wallet.lower()),
            None
        )
        if not leader:
            return

        # Obtener título del mercado para verificar que es BTC
        minfo = await self._fetch_market_info(token_id)
        title = minfo.get("title", "") or ""
        slug  = minfo.get("slug", "") or ""

        is_btc, _ = _is_btc_market(title, slug)
        if not is_btc:
            return

        logging.info(
            f"[GENGAR_BTC] On-chain: {leader['name']} → {title[:40]} "
            f"@ ${price:.3f} (${usdc_size:.0f})"
        )

        await self._evaluate_signal(
            leader=leader,
            token_id=token_id,
            leader_price=price,
            leader_usdc=usdc_size,
            title=title or slug,
            trade_age_s=2.0,   # on-chain = siempre fresco
        )

    # ── REST polling loop ─────────────────────────────────────────────────────

    async def _poll_leader(self, session: aiohttp.ClientSession, leader: dict) -> None:
        """Consulta actividad reciente del líder y evalúa señales nuevas."""
        try:
            url = "https://data-api.polymarket.com/activity"
            async with session.get(
                url,
                params={"user": leader["wallet"], "limit": "20"},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return
                activity = await r.json()

            now = time.time()
            for t in (activity or []):
                tx    = t.get("transactionHash", "")
                asset = str(t.get("asset", "") or "")
                if not asset or tx in self._seen_trades:
                    continue

                ts    = float(t.get("timestamp", 0) or t.get("createdAt", 0) or 0)
                price = float(t.get("price", 0) or 0)
                ttype = (t.get("type") or t.get("side") or "").upper()

                if ttype not in ("BUY", "TAKER_BUY", "MAKER_FILL", ""):
                    if tx:
                        self._seen_trades.add(tx)
                    continue

                if ts > 0 and (now - ts) > BTC_MAX_AGE_S:
                    if tx:
                        self._seen_trades.add(tx)
                    continue

                leader_usdc = _estimate_leader_usdc(t)
                age_s = now - ts if ts > 0 else 0.0

                # Obtener título si no viene en activity
                title = t.get("title") or t.get("question") or ""
                slug  = t.get("market_slug") or t.get("slug") or ""

                if not title and not slug:
                    minfo = await self._fetch_market_info(asset)
                    title = minfo.get("title", "")
                    slug  = minfo.get("slug", "")

                is_btc, _ = _is_btc_market(title, slug)
                if not is_btc:
                    if tx:
                        self._seen_trades.add(tx)
                    continue

                if tx:
                    self._seen_trades.add(tx)

                await self._evaluate_signal(
                    leader=leader,
                    token_id=asset,
                    leader_price=price,
                    leader_usdc=leader_usdc,
                    title=title or slug,
                    trade_age_s=age_s,
                )

        except Exception as e:
            logging.debug(f"[GENGAR_BTC] poll {leader['name']}: {e}")

    # ── Monitor de posiciones abiertas ────────────────────────────────────────

    async def _monitor_positions(self, session: aiohttp.ClientSession) -> None:
        """
        Scan de posiciones abiertas BTC cada BTC_MONITOR_S segundos.
        Acciones:
          - precio >= 0.92 → WIN: registrar y cerrar (sell CLOB o esperar resolución)
          - precio <= 0.05 → LOSS definitivo: registrar
          - precio < BTC_EMERGENCY_EXIT (0.30) → vela fue al otro lado → sell inmediato
        """
        closed = []
        for token_id, pos in list(self._open_positions.items()):
            ask = await self._get_ask(token_id)
            if ask is None:
                continue

            title  = pos["title"]
            size   = pos["size"]
            cost   = pos["cost"]
            ts_in  = pos["ts"]
            leader = pos["leader"]
            age_m  = (time.time() - ts_in) / 60

            if ask >= 0.92:
                pnl = round(size * ask - cost, 2)
                logging.info(
                    f"[GENGAR_BTC] [WIN]  {title[:35]}"
                    f"  exit={ask:.3f}  pnl=${pnl:+.2f}  ({age_m:.1f}m)"
                )
                self._pnl += pnl
                self._open_usdc = max(0.0, self._open_usdc - cost)
                _journal_record({
                    "ts": time.time(), "leader": leader, "market": "btc_5m",
                    "token_id": token_id, "title": title,
                    "entry_price": cost / max(size, 0.01),
                    "exit_price": ask, "size_usdc": cost,
                    "pnl": pnl, "won": True, "age_min": round(age_m, 1),
                })
                asyncio.create_task(_tg(
                    f"BTC WIN {title[:35]}\n"
                    f"P&L: ${pnl:+.2f} en {age_m:.1f}m | exit={ask:.3f}\n"
                    f"Sesión BTC: ${self._pnl:+.2f}"
                ))
                closed.append(token_id)

            elif ask <= 0.05:
                pnl = round(-cost, 2)
                logging.info(
                    f"[GENGAR_BTC] [LOSS]  {title[:35]}"
                    f"  price={ask:.3f}  pnl=${pnl:+.2f}"
                )
                self._pnl += pnl
                self._open_usdc = max(0.0, self._open_usdc - cost)
                _journal_record({
                    "ts": time.time(), "leader": leader, "market": "btc_5m",
                    "token_id": token_id, "title": title,
                    "entry_price": cost / max(size, 0.01),
                    "exit_price": ask, "size_usdc": cost,
                    "pnl": pnl, "won": False, "age_min": round(age_m, 1),
                })
                asyncio.create_task(_tg(
                    f"BTC LOSS {title[:35]}\n"
                    f"P&L: ${pnl:+.2f} | vela fue al otro lado\n"
                    f"Sesion BTC: ${self._pnl:+.2f}"
                ))
                closed.append(token_id)

            elif ask < BTC_EMERGENCY_EXIT and not CONFIG.dry_run:
                logging.warning(
                    f"[GENGAR_BTC] [STOP]  EMERGENCY EXIT  {title[:35]}"
                    f"  price={ask:.3f} < {BTC_EMERGENCY_EXIT}"
                )
                asyncio.create_task(self._sell_clob(token_id, size, ask, title, "emergency"))
                residual = round(size * ask - cost, 2)
                _journal_record({
                    "ts": time.time(), "leader": leader, "market": "btc_5m",
                    "token_id": token_id, "title": title,
                    "entry_price": cost / max(size, 0.01),
                    "exit_price": ask, "size_usdc": cost,
                    "pnl": residual, "won": False,
                    "exit_reason": "emergency_exit",
                    "age_min": round(age_m, 1),
                })
                closed.append(token_id)

        for tid in closed:
            self._open_positions.pop(tid, None)
            self._seen_tokens.discard(tid)

    # ── Main run loop ─────────────────────────────────────────────────────────

    async def run(self) -> None:
        wallets_str = ", ".join(l["name"] for l in BTC_WHALE_WALLETS)
        logging.info(f"[GENGAR_BTC] Wallets: {wallets_str}")
        stats = _journal_stats()
        if stats["trades"]:
            logging.info(
                f"[GENGAR_BTC] Journal previo: {stats['trades']} trades "
                f"| {stats['wins']}W/{stats['trades']-stats['wins']}L "
                f"| P&L=${stats['pnl']:+.2f}"
            )

        connector = aiohttp.TCPConnector(limit=20, ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            self._session = session

            # Iniciar ChainWatcher on-chain para las 5 wallets BTC
            # ChainWatcher espera lista de dicts con clave "wallet"
            watcher = ChainWatcher(
                leaders=BTC_WHALE_WALLETS,   # ya tienen "wallet" y "name"
                on_signal=self._on_chain_signal,
            )
            asyncio.create_task(watcher.run())
            logging.info("[GENGAR_BTC] ChainWatcher BTC iniciado")

            monitor_ts = 0.0
            poll_ts    = 0.0

            while True:
                try:
                    if self.ks.state.triggered:
                        await asyncio.sleep(15)
                        continue

                    if self._budget_remaining() <= 0:
                        logging.info(
                            f"[GENGAR_BTC] Budget $5.00 agotado — "
                            f"P&L sesion: ${self._pnl:+.2f}"
                        )
                        await asyncio.sleep(60)
                        continue

                    now = time.time()

                    # REST polling para cada wallet
                    if now - poll_ts >= BTC_POLL_S:
                        poll_ts = now
                        for leader in BTC_WHALE_WALLETS:
                            await self._poll_leader(session, leader)
                            await asyncio.sleep(0.3)   # no martillar la API

                    # Monitor de posiciones abiertas
                    if now - monitor_ts >= BTC_MONITOR_S:
                        monitor_ts = now
                        if self._open_positions:
                            await self._monitor_positions(session)

                    await asyncio.sleep(1)

                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logging.error(f"[GENGAR_BTC] run loop error: {e}", exc_info=True)
                    await asyncio.sleep(10)
