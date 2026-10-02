import asyncio
import logging
import time
from core.models import KillSwitchState
from core.config import CONFIG


class ModuleKillSwitch:
    """
    Kill switch por módulo: infraestructura compartida (nodo/latencia) +
    daily-loss independiente por estrategia.

    AUTO_BTC tiene límite alto (módulo probado, genera $20/día).
    Alts tienen límite bajo (muestras pequeñas, sin edge confirmado).
    Así un alt sangrando no para a AUTO_BTC.
    """

    def __init__(self, shared_ks: 'KillSwitch', max_daily_loss: float, module_name: str):
        self._shared       = shared_ks
        self.max_daily_loss = max_daily_loss
        self.module_name   = module_name
        self._daily_loss   = 0.0
        self._lock         = asyncio.Lock()

    # ── KillSwitch-compatible interface ───────────────────────────────────────

    @property
    def state(self):
        """Proxy al estado de infraestructura compartido."""
        return self._shared.state

    async def check(self, poly_spread: float, gap_pct: float) -> bool:
        # 1. Infraestructura compartida (nodo Polygon, latencia) — aplica a todos
        if await self._shared.check(poly_spread, gap_pct):
            return True
        # 2. Daily loss del módulo individual
        async with self._lock:
            if self._daily_loss >= self.max_daily_loss:
                logging.warning(
                    f"[{self.module_name}] Daily loss ${self._daily_loss:.2f} "
                    f">= límite ${self.max_daily_loss:.0f} — módulo pausado"
                )
                return True
        return False

    async def record_loss(self, loss_usdc: float):
        """Acumula pérdida diaria del módulo."""
        if loss_usdc > 0:
            async with self._lock:
                self._daily_loss += loss_usdc
                logging.info(
                    f"[{self.module_name}] daily_loss acumulada "
                    f"${self._daily_loss:.2f} / ${self.max_daily_loss:.0f}"
                )

    def reset_daily(self):
        self._daily_loss = 0.0
        logging.info(f"[{self.module_name}] Daily loss reset.")


class KillSwitch:
    def __init__(self):
        self.state       = KillSwitchState()
        self._daily_loss = 0.0
        self._lock       = asyncio.Lock()

    async def check(self, poly_spread: float, gap_pct: float) -> bool:
        async with self._lock:
            from core.block_monitor import block_monitor

            # Si está disparado por razón recuperable (nodo/latencia), auto-reset si ya mejoró
            if self.state.triggered:
                reason = self.state.reason or ""
                recoverable = "nodo" in reason or "latency" in reason or "latencia" in reason
                if recoverable:
                    # latency_ms puede ser negativa (reloj local atrasado vs Polygon) → abs()
                    lat = abs(block_monitor.latency_ms)
                    healthy = block_monitor.is_healthy and lat < 2000
                    # Safety: si lleva >10 min y el nodo ya recibe bloques, forzar reset
                    stuck_min = (time.time() - (self.state.triggered_at or 0)) / 60
                    timeout_reset = stuck_min > 10 and block_monitor.is_healthy
                    logging.info(
                        f"[KILL SWITCH] auto-reset check: healthy={block_monitor.is_healthy} "
                        f"lat={block_monitor.latency_ms:.0f}ms stuck={stuck_min:.1f}min"
                    )
                    if healthy or timeout_reset:
                        why = "nodo saludable" if healthy else f"timeout {stuck_min:.0f}min"
                        logging.info(f"[KILL SWITCH] Auto-reset: {why}")
                        self.state = KillSwitchState()
                    else:
                        return True
                else:
                    return True

            polygon_latency_ms = block_monitor.latency_ms

            # Regla 1: nodo Polygon no saludable — soft (no permanente si es arranque)
            if not block_monitor.is_healthy:
                # Si llevamos menos de 30s corriendo, solo bloquear sin disparar
                if block_monitor.last_block_ts == 0:
                    return True   # bloquear sin set triggered — es race condition de arranque
                await self._trigger("Polygon nodo no saludable — sin bloques recientes")
                return True

            # Regla 2: latencia de bloque alta
            if polygon_latency_ms > 2000:
                await self._trigger(f"Polygon latency {polygon_latency_ms:.0f}ms > 2000ms")
                return True

            # Regla 3: spread >= gap (no hay edge real)
            if gap_pct > 0 and poly_spread >= gap_pct:
                await self._trigger(f"Spread {poly_spread:.4f} >= Gap {gap_pct:.4f}")
                return True

            # Regla 4: pérdida diaria excedida
            if self._daily_loss >= CONFIG.max_daily_loss_usdc:
                await self._trigger(f"Daily loss ${self._daily_loss:.2f} >= limite ${CONFIG.max_daily_loss_usdc}")
                return True

            return False

    async def _trigger(self, reason: str):
        self.state = KillSwitchState(
            triggered=True, reason=reason, triggered_at=time.time()
        )
        logging.critical(f"[KILL SWITCH] {reason}")
        # publicar al bus de eventos
        try:
            from core.event_bus import bus
            await bus.publish("KILL_SWITCH", {"reason": reason})
        except Exception:
            pass

    async def record_loss(self, loss_usdc: float):
        async with self._lock:
            if loss_usdc > 0:
                self._daily_loss += loss_usdc

    def reset_daily(self):
        self._daily_loss = 0.0
        if "Daily loss" in self.state.reason:
            self.state = KillSwitchState()


class RiskManager:
    @staticmethod
    def kelly_size(p: float, m: float, bankroll: float,
                   kelly_fraction: float = None,
                   max_pct: float = 0.04) -> float:
        kf = kelly_fraction or CONFIG.kelly_fraction
        if p <= m:
            return 0.0
        f_full = (p - m) / (1 - m)
        f_frac = f_full * kf
        return min(f_frac * bankroll, bankroll * max_pct)

    @staticmethod
    def validate(edge: float, liquidity: float,
                 position_sz: float, p_true: float) -> bool:
        return all([
            edge > 0.02,
            liquidity > 500,
            position_sz >= 0.50,
            p_true < 0.98,
        ])
