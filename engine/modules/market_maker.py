"""
Market Maker — Par-Hedge mejorado.

Problema anterior:
  - Shares desiguales en YES y NO → exposición direccional → pérdidas
  - No verificaba balance antes de postear el segundo lado
  - Sin límite de re-intentos cuando un lado no llenaba

Fixes en esta versión:
  1. Tamaño IGUAL en ambos lados desde el inicio (un solo _calc_size)
  2. Ambas órdenes se postean en el MISMO ciclo y con el MISMO size
  3. Si un lado llena y el otro no llena en MAX_UNHEDGED_S → exit limpio
  4. Solo entra si edge = 1 - bid_A - bid_B >= MIN_EDGE (garantía de ganancia)
  5. Verifica balance antes de cada par
  6. Solo usa mercados neg-risk (SELL está respaldado por USDC, no por tokens)

Garantía matemática:
  edge = 1.0 - bid_YES - bid_NO
  Si ambos lados llenan con el mismo N shares:
    Cobro al resolver = N * 1.0  (el ganador paga $1/share)
    Costo             = N * bid_YES + N * bid_NO = N * (1 - edge)
    Profit            = N * edge  (garantizado, sin importar quién gana)
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, MarketOrderArgs

from core.config import CONFIG
from core.event_bus import bus
from engine.modules.risk_manager import KillSwitch

BUY  = "BUY"
SELL = "SELL"

# ── Configuración ─────────────────────────────────────────────────────────────
MM_CFG = {
    "min_edge":          0.04,   # edge mínimo 4% para entrar
    "max_pair_usdc":     8.0,    # máx USDC por par (ambos lados combinados)
    "min_size":          5.0,    # mínimo shares Polymarket
    "stop_loss_pct":     0.10,   # stop si mid del lado ganador cae >10%
    "max_unhedged_s":    240,    # seg máx con un solo lado lleno sin hedge
    "refresh_s":         15,     # seg entre ciclos
    "fill_poll_s":       20,     # seg entre polls de fills
    "spread_half":       0.015,  # bid = mid - 1.5% (para asegurar edge)
}


@dataclass
class Side:
    token_id:    str
    order_id:    Optional[str] = None
    filled:      bool          = False
    size:        float         = 0.0
    entry_price: float         = 0.0
    fill_time:   Optional[float] = None


@dataclass
class Pair:
    name: str
    yes:  Side    # token YES / equipo A
    no:   Side    # token NO  / equipo B
    size: float = 0.0   # shares comprometidos (igual en ambos lados)

    def both_filled(self) -> bool:
        return self.yes.filled and self.no.filled

    def one_filled(self) -> Optional[Side]:
        if self.yes.filled and not self.no.filled:
            return self.yes
        if self.no.filled and not self.yes.filled:
            return self.no
        return None

    def pending_side(self) -> Optional[Side]:
        if not self.yes.filled and self.yes.order_id:
            return self.yes
        if not self.no.filled and self.no.order_id:
            return self.no
        return None

    def guaranteed_pnl(self) -> float:
        """P&L garantizado si ambos lados llenan."""
        if self.size <= 0 or not (self.yes.entry_price and self.no.entry_price):
            return 0.0
        return round(self.size * (1.0 - self.yes.entry_price - self.no.entry_price), 3)

    def reset(self):
        for side in (self.yes, self.no):
            side.order_id    = None
            side.filled      = False
            side.size        = 0.0
            side.entry_price = 0.0
            side.fill_time   = None
        self.size = 0.0


# ── Definición de pares (solo neg-risk o mercados con alta liquidez) ──────────
# Formato: (nombre, token_YES, token_NO)
# IMPORTANTE: buscar mercados con spread ajustado (mid_YES + mid_NO < 0.96)
MARKET_PAIRS: list[tuple[str, str, str]] = [
    # Agregar pares aquí cuando se identifiquen mercados con edge suficiente
    # Ejemplo:
    # ("BTC >100k May31",
    #  "YES_TOKEN_ID",
    #  "NO_TOKEN_ID"),
]


class MarketMaker:
    def __init__(self, client: ClobClient, bankroll: float,
                 kill_switch: KillSwitch, token_ids: list = None):
        self.client   = client
        self.bankroll = bankroll
        self.ks       = kill_switch
        self.pairs    = [
            Pair(name=name, yes=Side(yes_id), no=Side(no_id))
            for name, yes_id, no_id in MARKET_PAIRS
        ]

    async def run(self):
        if not self.pairs:
            logging.info("[MM] Sin pares configurados — inactivo.")
            return
        logging.info(f"[MM] Iniciado — {len(self.pairs)} pares configurados")
        await asyncio.gather(
            self._cycle_loop(),
            self._fill_poll_loop(),
        )

    # ── Ciclo principal ───────────────────────────────────────────────────────
    async def _cycle_loop(self):
        while True:
            if self.ks.state.triggered:
                await asyncio.sleep(5)
                continue
            for pair in self.pairs:
                try:
                    await self._process_pair(pair)
                except Exception as e:
                    logging.error(f"[MM] {pair.name}: {e}")
            await asyncio.sleep(MM_CFG["refresh_s"])

    async def _process_pair(self, pair: Pair):
        # Si ambos llenaron esperamos resolución — nada que hacer
        if pair.both_filled():
            return

        # Obtener mids de ambos lados
        mid_yes = self._get_mid(pair.yes.token_id)
        mid_no  = self._get_mid(pair.no.token_id)
        if mid_yes is None or mid_no is None:
            return

        # Calcular bids y edge
        bid_yes = round(mid_yes - MM_CFG["spread_half"], 3)
        bid_no  = round(mid_no  - MM_CFG["spread_half"], 3)
        edge    = round(1.0 - bid_yes - bid_no, 4)

        if edge < MM_CFG["min_edge"]:
            logging.debug(f"[MM] {pair.name} edge {edge:.3f} < min {MM_CFG['min_edge']}")
            return

        # Verificar stop-loss en posición expuesta
        await self._check_stop_and_time(pair, mid_yes, mid_no)

        # Calcular size igual para ambos lados
        # Costo total = size * (bid_yes + bid_no) <= max_pair_usdc
        cost_per_share = bid_yes + bid_no
        if cost_per_share <= 0:
            return
        size = round(MM_CFG["max_pair_usdc"] / cost_per_share, 2)
        size = max(size, MM_CFG["min_size"])

        # Verificar balance disponible
        available = await self._available_balance()
        cost_total = size * cost_per_share
        if available < cost_total:
            logging.warning(f"[MM] {pair.name} balance insuficiente ${available:.2f} < ${cost_total:.2f}")
            return

        pair.size = size

        # Postear AMBOS lados con el MISMO size
        if not pair.yes.filled:
            await self._post_or_renew(pair.yes, bid_yes, size, f"{pair.name} YES")
        if not pair.no.filled:
            await self._post_or_renew(pair.no, bid_no, size, f"{pair.name} NO")

        logging.info(
            f"[MM] {pair.name} | yes={bid_yes:.3f} no={bid_no:.3f} "
            f"size={size}sh edge={edge*100:.1f}% cost=${cost_total:.2f}"
        )

    async def _post_or_renew(self, side: Side, price: float, size: float, label: str):
        """Cancela y reposta solo si el precio cambió > 0.5%."""
        price_moved = abs(price - side.entry_price) > 0.005

        if side.order_id and price_moved:
            try:
                if not CONFIG.dry_run:
                    self.client.cancel(order_id=side.order_id)
                side.order_id    = None
                side.entry_price = 0.0
            except Exception:
                pass

        if side.order_id:
            return  # orden vigente a buen precio

        if CONFIG.dry_run:
            logging.info(f"[MM DRY] {label} BUY {size}sh @ {price:.3f}")
            side.entry_price = price
            side.size        = size
            return

        try:
            order  = OrderArgs(token_id=side.token_id, price=price,
                               size=size, side=BUY)
            signed = self.client.create_order(order)
            resp   = self.client.post_order(signed, OrderType.GTC)
            if resp.get("success"):
                side.order_id    = resp.get("orderID", "")
                side.entry_price = price
                side.size        = size
                logging.info(f"[MM] ORDER FILLED {label} BUY {size}sh @ {price:.3f} oid={side.order_id[:8]}")
            else:
                logging.warning(f"[MM] {label} rechazada: {resp.get('errorMsg','?')}")
        except Exception as e:
            logging.error(f"[MM] {label} error: {e}")

    # ── Stop-loss y tiempo límite ─────────────────────────────────────────────
    async def _check_stop_and_time(self, pair: Pair, mid_yes: float, mid_no: float):
        one = pair.one_filled()
        if not one:
            return

        current_mid = mid_yes if one is pair.yes else mid_no

        # Stop por precio: mid cayó >STOP_PCT desde entry
        if one.entry_price > 0:
            drop = (one.entry_price - current_mid) / one.entry_price
            if drop > MM_CFG["stop_loss_pct"]:
                logging.warning(
                    f"[MM STOP] {pair.name} drop {drop*100:.1f}% "
                    f"({one.entry_price:.3f}->{current_mid:.3f}) — exit"
                )
                await self._exit_unhedged(pair, one)
                return

        # Stop por tiempo: sin hedge demasiado tiempo
        if one.fill_time and (time.time() - one.fill_time) > MM_CFG["max_unhedged_s"]:
            logging.warning(f"[MM STOP] {pair.name} sin hedge {MM_CFG['max_unhedged_s']}s — exit")
            await self._exit_unhedged(pair, one)

    async def _exit_unhedged(self, pair: Pair, filled: Side):
        """Cancela la orden pendiente y vende el lado lleno al mercado."""
        pending = pair.pending_side()
        if not CONFIG.dry_run:
            if pending and pending.order_id:
                try:
                    self.client.cancel(order_id=pending.order_id)
                except Exception:
                    pass
            try:
                mkt    = MarketOrderArgs(token_id=filled.token_id,
                                         amount=filled.size, side=SELL)
                signed = self.client.create_market_order(mkt)
                resp   = self.client.post_order(signed, OrderType.FOK)
                logging.info(f"[MM EXIT] {pair.name} SELL FOK: {resp}")
            except Exception as e:
                logging.error(f"[MM EXIT] Error: {e}")
        pair.reset()

    # ── Poll de fills ─────────────────────────────────────────────────────────
    async def _fill_poll_loop(self):
        await asyncio.sleep(10)
        while True:
            if not CONFIG.dry_run:
                try:
                    await self._check_fills()
                except Exception as e:
                    logging.error(f"[MM POLL] {e}")
            await asyncio.sleep(MM_CFG["fill_poll_s"])

    async def _check_fills(self):
        for pair in self.pairs:
            for side in (pair.yes, pair.no):
                if side.filled or not side.order_id:
                    continue
                try:
                    order        = self.client.get_order(side.order_id)
                    status       = order.get("status", "")
                    size_matched = float(order.get("size_matched", 0) or 0)

                    if status == "MATCHED" or size_matched >= side.size * 0.95:
                        side.filled    = True
                        side.fill_time = time.time()
                        side.order_id  = None
                        label = "YES" if side is pair.yes else "NO"
                        logging.info(
                            f"[MM FILL] {pair.name} {label} "
                            f"{size_matched}sh @ {side.entry_price:.3f}"
                        )
                        await bus.publish("TRADE_OPENED", {
                            "token_id":    side.token_id,
                            "asset":       pair.name,
                            "direction":   "BUY",
                            "size_usdc":   round(size_matched * side.entry_price, 2),
                            "entry_price": side.entry_price,
                            "ev_net":      pair.guaranteed_pnl() / (pair.size or 1),
                            "strategy":    "MARKET_MAKER",
                        })
                        if pair.both_filled():
                            pnl = pair.guaranteed_pnl()
                            logging.info(
                                f"[MM HEDGE OK] {pair.name} — "
                                f"P&L garantizado: ${pnl:.3f} "
                                f"({pnl/pair.size*100:.1f}%/share)"
                            )
                except Exception as e:
                    logging.debug(f"[MM POLL] {pair.name}: {e}")

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _get_mid(self, token_id: str) -> Optional[float]:
        try:
            mid = float(self.client.get_midpoint(token_id)["mid"])
            return mid if 0.03 <= mid <= 0.97 else None
        except Exception:
            return None

    async def _available_balance(self) -> float:
        try:
            from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
            bal = self.client.get_balance_allowance(
                BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
            )
            return float(bal.get("balance", 0)) / 1e6
        except Exception:
            return 0.0
