"""
haunter.py — Autonomous BTC Up/Down sniper for Polymarket.

Separated from copy_trader. Operates independently using:
  - Binance aggTrade micro-timing (RSI/StochRSI on 5s candles)
  - Deribit implied volatility for edge validation
  - Deep-OTM entries ($0.01–$0.10) with max $1.00 risk per trade
"""
import asyncio
import logging
import time
from typing import Optional

import aiohttp
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType

from core.config import CONFIG
from core.event_bus import bus
from engine.modules.gas_oracle import GasOracle
from engine.modules.risk_manager import KillSwitch
from engine.modules.tg_commands import TG_STATE
from engine.modules.haunter.micro_timing import MicroTiming, Signal
from engine.modules.haunter.deribit_feed import DeribitFeed
from engine.modules.haunter.market_finder import MarketFinder, BTCMarket
from engine.modules.haunter.risk_engine import RiskEngine
from engine.modules.trade_journal import TradeJournal, JournalEntry

# ── Telegram helper (same pattern as copy_trader) ────────────────────────────
async def _tg(msg: str) -> None:
    if not CONFIG.telegram_token or not CONFIG.telegram_chat_id:
        return
    url = f"https://api.telegram.org/bot{CONFIG.telegram_token}/sendMessage"
    try:
        async with aiohttp.ClientSession() as s:
            await s.post(
                url,
                json={"chat_id": CONFIG.telegram_chat_id, "text": msg},
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass


class Haunter:
    name = "haunter"

    def __init__(self, client: ClobClient, kill_switch: KillSwitch):
        self.client     = client
        self.ks         = kill_switch
        gas_oracle      = GasOracle(None)   # lazy W3 init
        budget          = CONFIG.haunter_budget_usdc
        self._timing    = MicroTiming()
        self._deribit   = DeribitFeed()
        self._finder    = MarketFinder()
        self._risk      = RiskEngine(budget_usdc=budget, gas_oracle=gas_oracle)
        self._session: Optional[aiohttp.ClientSession] = None
        self._open: dict[str, dict] = {}   # token_id → trade info
        self._journal = TradeJournal()
        self._mem_agent = None              # inyectado desde main.py si está disponible

        logging.info(
            f"[HAUNTER] Iniciado | Budget=${budget:.2f} | "
            f"Max risk/trade=${1.00} | Deep-OTM $0.01–$0.10"
        )

    async def run(self) -> None:
        async with aiohttp.ClientSession() as session:
            self._session = session
            await asyncio.gather(
                self._timing.run(on_signal=self._on_signal),
                self._monitor_loop(),
            )

    async def _on_signal(self, signal: Signal) -> None:
        if self.ks.state.triggered:
            return
        if self._session is None:
            return

        # Get Deribit edge
        p_up, p_down = await self._deribit.get_probabilities(self._session)

        # Find active BTC market
        market = await self._finder.find_active(self._session)
        if not market:
            logging.debug("[HAUNTER] No hay mercado BTC Up/Down activo")
            return

        # Determine direction
        if signal.direction == "UP":
            ask      = market.ask_up
            token_id = market.token_up
            p_deribit = p_up
        else:  # DOWN
            ask      = market.ask_down
            token_id = market.token_down
            p_deribit = p_down

        # Confirmación de volumen (backtest: vol spike reduce falsas señales)
        if signal.vol_ratio < 1.3:
            logging.debug(f"[HAUNTER] SKIP — vol_ratio={signal.vol_ratio:.2f} < 1.3 (sin momentum)")
            return

        # MemoryAgent lag check si está disponible
        if self._mem_agent is not None:
            try:
                lag = self._mem_agent.get_lag_signal("btcusdt")
                if lag is not None and lag.confidence > 0.70:
                    if lag.direction not in ("NEUTRAL", signal.direction):
                        logging.info(
                            f"[HAUNTER] SKIP — lag contradice: "
                            f"signal={signal.direction} lag={lag.direction} conf={lag.confidence:.2f}"
                        )
                        return
            except Exception:
                pass

        # Edge check: Deribit probability must exceed market price
        if p_deribit <= ask:
            logging.info(
                f"[HAUNTER] SKIP — sin edge: p_deribit={p_deribit:.4f} <= ask={ask:.3f} "
                f"dir={signal.direction}"
            )
            return

        # Deep OTM filter
        if not (0.01 <= ask <= 0.10):
            logging.debug(f"[HAUNTER] SKIP — precio fuera de rango OTM: {ask:.3f}")
            return

        # Expiry guard
        if market.expiry_ts - time.time() < 30:
            logging.debug("[HAUNTER] SKIP — mercado expira en <30s")
            return

        # Already in this market
        if token_id in self._open:
            logging.debug("[HAUNTER] SKIP — ya en posicion para este token")
            return

        # Risk sizing
        result = await self._risk.size_trade(ask)
        if result is None:
            return
        shares, actual_usdc = result

        await self._place_order(token_id, shares, ask, signal.direction, market, actual_usdc)

    async def _place_order(
        self,
        token_id:    str,
        shares:      int,
        ask:         float,
        direction:   str,
        market:      BTCMarket,
        actual_usdc: float,
    ) -> bool:
        if CONFIG.dry_run:
            self._risk.record_trade(actual_usdc)
            self._open[token_id] = {
                "direction":   direction,
                "shares":      shares,
                "entry_price": ask,
                "actual_usdc": actual_usdc,
                "slug":        market.slug,
                "market_url":  market.market_url,
                "_open_ts":    time.time(),
            }
            logging.info(
                f"[HAUNTER] [SIM] {direction} {shares}sh @ ${ask:.3f} = ${actual_usdc:.4f} "
                f"slug={market.slug}"
            )
            asyncio.create_task(_tg(
                f"TRADE ABIERTO [HAUNTER] [SIM]\n"
                f"BTC {direction}\n"
                f"Shares:  {shares} @ ${ask:.3f}\n"
                f"Riesgo:  ${actual_usdc:.4f}\n"
                f"{market.market_url}"
            ))
            return True

        try:
            bid    = round(ask + 0.001, 3)
            order  = OrderArgs(token_id=token_id, price=bid, size=float(shares), side="BUY")
            signed = self.client.create_order(order)
            resp   = self.client.post_order(signed, OrderType.FOK)

            if resp.get("success"):
                self._risk.record_trade(actual_usdc)
                self._open[token_id] = {
                    "direction":   direction,
                    "shares":      shares,
                    "entry_price": ask,
                    "actual_usdc": actual_usdc,
                    "slug":        market.slug,
                    "market_url":  market.market_url,
                    "_open_ts":    time.time(),
                }
                oid = resp.get("orderID", "?")[:10]
                logging.info(
                    f"[HAUNTER] ORDER FILLED {direction} {shares}sh @ ${ask:.3f} = ${actual_usdc:.4f} "
                    f"oid={oid}"
                )
                TG_STATE["open_positions"][token_id] = {
                    "asset":       f"BTC {direction} [HAUNTER]",
                    "size_usdc":   actual_usdc,
                    "entry_price": ask,
                    "live_price":  ask,
                    "strategy":    "HAUNTER",
                    "market_url":  market.market_url,
                    "_open_ts":    time.time(),
                }
                asyncio.create_task(_tg(
                    f"TRADE ABIERTO [HAUNTER]\n"
                    f"BTC {direction}\n"
                    f"Shares:  {shares} @ ${ask:.3f}\n"
                    f"Riesgo:  ${actual_usdc:.4f}\n"
                    f"{market.market_url}"
                ))
                await bus.publish("TRADE_OPENED", {
                    "token_id":    token_id,
                    "asset":       f"BTC {direction}",
                    "direction":   direction,
                    "size_usdc":   actual_usdc,
                    "entry_price": ask,
                    "ev_net":      0.0,
                    "strategy":    "HAUNTER",
                })
                return True
            else:
                logging.warning(f"[HAUNTER] FOK rechazada: {resp.get('errorMsg','?')}")
                return False

        except Exception as e:
            logging.error(f"[HAUNTER] Error placing order: {e}")
            return False

    async def _monitor_loop(self) -> None:
        """Polls open haunter positions every 30s for resolution."""
        await asyncio.sleep(30)
        while True:
            try:
                await self._check_positions()
            except Exception as e:
                logging.error(f"[HAUNTER] monitor error: {e}")
            await asyncio.sleep(30)

    async def _check_positions(self) -> None:
        if not self._open or self._session is None:
            return

        from engine.modules.copy_trader import WALLET
        url = f"https://data-api.polymarket.com/positions?user={WALLET}&sizeThreshold=0"
        try:
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200:
                    return
                positions = await r.json() or []
        except Exception:
            return

        api_by_token = {
            p.get("asset", ""): p for p in positions
        }

        for token_id, trade in list(self._open.items()):
            ap = api_by_token.get(token_id)
            if not ap:
                continue

            price = float(ap.get("curPrice") or 0)
            if price >= 0.95:
                shares    = trade["shares"]
                entry     = trade["entry_price"]
                pnl       = round(shares * (price - entry), 4)
                self._risk.record_close(pnl)
                del self._open[token_id]
                TG_STATE["open_positions"].pop(token_id, None)
                TG_STATE["wins"] = TG_STATE.get("wins", 0) + 1
                logging.info(f"[HAUNTER] WIN BTC {trade['direction']} +${pnl:.4f}")
                asyncio.create_task(_tg(
                    f"WIN [HAUNTER] +${pnl:.4f}\n"
                    f"BTC {trade['direction']}\n"
                    f"P&L sesion: +${self._risk.pnl_session:.4f}"
                ))
                await bus.publish("TRADE_CLOSED", {
                    "token_id": token_id, "asset": f"BTC {trade['direction']}",
                    "direction": trade["direction"], "exit_price": price,
                    "pnl_usdc": pnl, "duration_s": int(time.time() - trade["_open_ts"]),
                    "strategy": "HAUNTER",
                })
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=time.time(), leader="HAUNTER", market_type="crypto_5m",
                    token_id=token_id, title=f"BTC {trade['direction']}",
                    entry_price=trade["entry_price"], exit_price=price,
                    size_usdc=trade["actual_usdc"], pnl=pnl, won=True,
                    strategy="HAUNTER",
                )))

            elif 0 < price <= 0.05:
                pnl = round(-trade["actual_usdc"], 4)
                self._risk.record_close(pnl)
                del self._open[token_id]
                TG_STATE["open_positions"].pop(token_id, None)
                TG_STATE["losses"] = TG_STATE.get("losses", 0) + 1
                logging.info(f"[HAUNTER] LOSS BTC {trade['direction']} ${pnl:.4f}")
                asyncio.create_task(_tg(
                    f"LOSS [HAUNTER] ${pnl:.4f}\n"
                    f"BTC {trade['direction']}\n"
                    f"P&L sesion: ${self._risk.pnl_session:.4f}"
                ))
                await bus.publish("TRADE_CLOSED", {
                    "token_id": token_id, "asset": f"BTC {trade['direction']}",
                    "direction": trade["direction"], "exit_price": price,
                    "pnl_usdc": pnl, "duration_s": int(time.time() - trade["_open_ts"]),
                    "strategy": "HAUNTER",
                })
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=time.time(), leader="HAUNTER", market_type="crypto_5m",
                    token_id=token_id, title=f"BTC {trade['direction']}",
                    entry_price=trade["entry_price"], exit_price=price,
                    size_usdc=trade["actual_usdc"], pnl=pnl, won=False,
                    strategy="HAUNTER",
                )))
