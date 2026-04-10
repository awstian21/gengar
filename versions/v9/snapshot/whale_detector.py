"""
WhaleDetector — Detecta compras grandes ($50+) en el CTF Exchange y las replica.

Edge: large takers (>$50 USDC) comprando a >$0.55 tienen WR ~98.9% (backtest).
No seguimos wallets predefinidas — seguimos el tamaño.

Alchemy WSS = máxima velocidad (~1s). PublicNode = fallback automático si Alchemy 429.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Optional

import aiohttp
import websockets

from core.config import CONFIG
from engine.modules.risk_manager import KillSwitch
from engine.modules.tg_commands import TG_STATE
from engine.modules.trade_journal import TradeJournal, JournalEntry

_CTF_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
_ORDER_FILLED = "0xd0a08e8c493f9c94f29311604c9de1b4e8c8d4c06bd0c789af57f2d65bfec0f6"
_USDC_ASSET_ID = 0

# ── Parámetros del detector ───────────────────────────────────────────────────
MIN_WHALE_USDC  = 15.0    # OPT-03: backtest WR=89.2% EV=$1.001 N=20567 (+20% signals)
MIN_PRICE       = 0.50    # widened range — $0.50 still has edge per backtest
MAX_PRICE       = 0.90    # near-certain cutoff
MAX_COPY_USDC = 3.00    # $3 per whale trade
COOLDOWN_S      = 120     # segundos de cooldown por token después de copiar
GAMMA_API       = "https://gamma-api.polymarket.com"
CLOB_API        = "https://clob.polymarket.com"


_PUBLICNODE_WSS = "wss://polygon-bor-rpc.publicnode.com"

def _derive_wss() -> str:
    """Derive WSS from RPC URL — supports Alchemy + Ankr Premium."""
    from core.config import derive_polygon_wss
    return derive_polygon_wss()


class WhaleDetector:
    """
    Suscribe a TODOS los OrderFilled sin filtro por wallet.
    Cuando detecta una compra >= MIN_WHALE_USDC en rango [MIN_PRICE, MAX_PRICE],
    ejecuta una orden FOK de MAX_COPY_USDC inmediatamente.
    """

    def __init__(self, client, kill_switch: KillSwitch, log_hub=None):
        from py_clob_client.client import ClobClient
        self.client = client
        self.ks     = kill_switch
        self._budget_spent   = 0.0
        self._budget_total   = getattr(CONFIG, "whale_budget_usdc", MAX_COPY_USDC * 8)
        self._cooldown: dict[str, float] = {}
        self._seen_hashes: set[str] = set()
        self._alch_wss       = _derive_wss()
        self._use_alchemy    = bool(self._alch_wss)
        self._alchemy_retry_at: float = 0.0
        self._journal        = TradeJournal()
        self._log_hub        = log_hub

    async def run(self):
        logging.info("[WHALE] Iniciado — detector de compras grandes")

        # If SharedLogHub provided, register and wait (hub feeds us logs)
        if self._log_hub is not None:
            self._log_hub.register(self._handle_log)
            logging.info("[WHALE] Usando SharedLogHub (sin WSS propio)")
            await asyncio.Event().wait()  # wait forever — hub calls _handle_log
            return

        backoff = 1.0
        while True:
            if not self._use_alchemy and self._alch_wss and time.time() >= self._alchemy_retry_at:
                logging.info("[WHALE] Reintentando premium WSS...")
                self._use_alchemy = True

            wss_url = self._alch_wss if self._use_alchemy else _PUBLICNODE_WSS
            try:
                await self._subscribe(wss_url)
                backoff = 1.0
            except Exception as e:
                err_str = str(e)
                if "429" in err_str and self._use_alchemy:
                    logging.warning("[WHALE] Premium 429 → PublicNode fallback (reintento en 5 min)")
                    self._use_alchemy   = False
                    self._alchemy_retry_at = time.time() + 300
                    backoff = 1.0
                else:
                    rpc = "Premium" if self._use_alchemy else "PublicNode"
                    logging.warning(f"[WHALE] Reconectando en {min(backoff,30):.0f}s [{rpc}] — {e}")
                await asyncio.sleep(min(backoff, 30))
                backoff = min(backoff * 2, 30)

    async def _subscribe(self, wss_url: str):
        async with websockets.connect(wss_url, ping_interval=20, ping_timeout=10) as ws:
            # Suscripción sin filtro de wallet: escuchamos TODOS los OrderFilled
            await ws.send(json.dumps({
                "jsonrpc": "2.0",
                "id":      1,
                "method":  "eth_subscribe",
                "params":  ["logs", {
                    "address": _CTF_EXCHANGE,
                    "topics":  [_ORDER_FILLED],
                }],
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=5)
            resp = json.loads(raw)
            sub_id = resp.get("result", "?")
            logging.info(f"[WHALE] Suscrito a todos los OrderFilled (sub={sub_id[:8]}...)")

            async for raw_msg in ws:
                try:
                    msg = json.loads(raw_msg)
                    if msg.get("method") != "eth_subscription":
                        continue
                    if msg["params"].get("subscription") != sub_id:
                        continue
                    log = msg["params"]["result"]
                    asyncio.create_task(self._handle_log(log))
                except Exception as e:
                    logging.info(f"[WHALE] Parse error: {e}")

    async def _handle_log(self, log: dict):
        tx_hash = log.get("transactionHash", "")
        if tx_hash in self._seen_hashes:
            return
        self._seen_hashes.add(tx_hash)
        if len(self._seen_hashes) > 20_000:
            self._seen_hashes.clear()

        data   = log.get("data", "0x")
        topics = log.get("topics", [])
        if len(topics) < 1:
            return

        try:
            raw = bytes.fromhex(data.lstrip("0x"))
            if len(raw) < 128:
                return

            maker_asset_id = int.from_bytes(raw[0:32],  "big")
            taker_asset_id = int.from_bytes(raw[32:64], "big")
            maker_amount   = int.from_bytes(raw[64:96], "big")
            taker_amount   = int.from_bytes(raw[96:128],"big")

            # BUY: maker pagó USDC, recibió CTF shares
            if not (maker_asset_id == _USDC_ASSET_ID and taker_asset_id != _USDC_ASSET_ID):
                return

            if taker_amount == 0:
                return

            price     = maker_amount / taker_amount   # USDC per share
            usdc_paid = maker_amount / 1e6            # USDC reales (6 decimales)
            token_id  = str(taker_asset_id)

        except Exception:
            return

        if usdc_paid < MIN_WHALE_USDC:
            return
        if not (MIN_PRICE <= price <= MAX_PRICE):
            return

        logging.info(
            f"[WHALE] Compra detectada ${usdc_paid:.0f} @ {price:.3f} "
            f"token={token_id[:12]}..."
        )
        await self._try_copy(token_id, price, usdc_paid)

    async def _try_copy(self, token_id: str, whale_price: float, whale_usdc: float):
        if self.ks.state.triggered:
            return

        # Kill switch / balance check
        from engine.modules.copy_trader import CAPITAL_RULES
        # Verificar que el token no esté ya en cooldown
        now = time.time()
        if token_id in self._cooldown and (now - self._cooldown[token_id]) < COOLDOWN_S:
            return

        # No copiar si ya tenemos posición en este token
        if token_id in TG_STATE["open_positions"]:
            return

        # Budget restante
        remaining = self._budget_total - self._budget_spent
        size = min(MAX_COPY_USDC, remaining)
        if size < 0.50:
            logging.info("[WHALE] Budget agotado")
            return

        # Verificar que el mercado existe y está activo via CLOB
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(
                    f"{CLOB_API}/book",
                    params={"token_id": token_id},
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as r:
                    if r.status != 200:
                        return
                    book = await r.json()
                asks = book.get("asks", [])
                if not asks:
                    return
                best_ask = float(asks[0]["price"])
                # Precio debe ser similar al de la whale (no ha subido demasiado)
                if best_ask > whale_price * 1.05:
                    logging.info(
                        f"[WHALE] Precio movido: whale={whale_price:.3f} "
                        f"actual={best_ask:.3f} — skip"
                    )
                    return
                current_price = best_ask
            except Exception as e:
                logging.info(f"[WHALE] CLOB book error: {e}")
                return

        if not (MIN_PRICE <= current_price <= MAX_PRICE):
            return

        # Ejecutar orden
        if CONFIG.dry_run:
            logging.info(
                f"[WHALE][SIM] COPIA whale ${whale_usdc:.0f} → "
                f"${size:.2f} @ {current_price:.3f} token={token_id[:12]}..."
            )
            self._cooldown[token_id] = now
            self._budget_spent += size
            TG_STATE["open_positions"][token_id] = {
                "asset":      f"WHALE:{token_id[:12]}",
                "entry_price": current_price,
                "live_price":  current_price,
                "size_usdc":   size,
                "strategy":    "WHALE",
                "_open_ts":    now,
                "market_type": "other",
            }
            asyncio.create_task(self._journal.record(JournalEntry(
                ts=now,
                leader="WHALE",
                market_type="other",
                token_id=token_id,
                title=f"WHALE:{token_id[:12]}",
                entry_price=current_price,
                exit_price=0.0,
                size_usdc=size,
                pnl=0.0,
                won=False,
                p_win_estimated=current_price,
                strategy="WHALE",
            )))
            return

        from py_clob_client.clob_types import OrderArgs, OrderType
        try:
            shares = size / current_price
            order  = self.client.create_order(OrderArgs(
                token_id  = token_id,
                price     = round(current_price + 0.01, 3),
                size      = round(shares, 2),
                side      = "BUY",
            ))
            resp = self.client.post_order(order, OrderType.FOK)
            if resp and resp.get("success"):
                self._cooldown[token_id] = now
                self._budget_spent += size
                logging.info(
                    f"[WHALE] ORDER FILLED whale ${whale_usdc:.0f} → "
                    f"${size:.2f} @ {current_price:.3f} token={token_id[:12]}..."
                )
                TG_STATE["open_positions"][token_id] = {
                    "asset":       f"WHALE:{token_id[:12]}",
                    "entry_price": current_price,
                    "live_price":  current_price,
                    "size_usdc":   size,
                    "strategy":    "WHALE",
                    "_open_ts":    now,
                    "market_type": "other",
                }
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=now,
                    leader="WHALE",
                    market_type="other",
                    token_id=token_id,
                    title=f"WHALE:{token_id[:12]}",
                    entry_price=current_price,
                    exit_price=0.0,
                    size_usdc=size,
                    pnl=0.0,
                    won=False,
                    p_win_estimated=current_price,
                    strategy="WHALE",
                )))
            else:
                logging.info(f"[WHALE] FOK no ejecutado: {resp}")
        except Exception as e:
            logging.warning(f"[WHALE] Error ejecutando orden: {e}")
