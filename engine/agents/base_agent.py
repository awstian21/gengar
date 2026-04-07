"""
BaseAgent — clase abstracta base para todos los agentes del sistema.

Proporciona:
  - Lifecycle con asyncio.Task (start / stop)
  - _safe_run(): wrapper de _run() con manejo de errores y retry con backoff
  - AgentHealth dataclass con uptime calculado
  - heartbeat() para tracking de actividad
  - health property y metrics property sobreescribible
"""

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class AgentHealth:
    name:            str
    running:         bool
    started_at:      float
    last_heartbeat:  float
    error_count:     int
    last_error:      Optional[str]

    @property
    def uptime(self) -> float:
        """Segundos desde que el agente arrancó. 0 si nunca arrancó."""
        if self.started_at == 0:
            return 0.0
        return time.time() - self.started_at


class BaseAgent(ABC):
    """
    Clase abstracta base para todos los agentes.

    Subclases deben implementar:
      _run(self) — coroutine principal del agente

    Uso:
      agent = MyAgent()
      await agent.start()
      # ... más tarde ...
      await agent.stop()
    """

    # Espera entre reintentos después de una excepción en _run()
    _RETRY_DELAY_S: float = 5.0

    def __init__(self, name: str):
        self._name        = name
        self._task:       Optional[asyncio.Task] = None
        self._running     = False
        self._started_at  = 0.0
        self._heartbeat   = 0.0
        self._error_count = 0
        self._last_error: Optional[str] = None
        self._log         = logging.getLogger(f"agent.{name.lower()}")

    # ── Lifecycle ─────────────────────────────────────────────

    async def start(self) -> asyncio.Task:
        """
        Arranca el agente como asyncio.Task.
        Si ya está corriendo, no hace nada.
        """
        if self._running:
            self._log.warning(f"[{self._name}] Ya está corriendo — start() ignorado")
            return self._task

        self._running    = True
        self._started_at = time.time()
        self._task       = asyncio.create_task(
            self._safe_run(),
            name=f"agent-{self._name.lower()}",
        )
        self._log.info(f"[{self._name}] Agente iniciado")
        return self._task

    async def stop(self):
        """
        Detiene el agente cancelando su task.
        Espera hasta 5s a que termine limpiamente.
        """
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout=5.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        self._log.info(f"[{self._name}] Agente detenido")

    # ── Implementación interna ────────────────────────────────

    @abstractmethod
    async def _run(self):
        """Lógica principal del agente. Debe correr indefinidamente."""
        ...

    async def _safe_run(self):
        """
        Wrapper de _run() que:
          - Captura cualquier excepción
          - La loguea y la cuenta en error_count
          - Espera _RETRY_DELAY_S antes de reintentar
          - Respeta la flag _running para parar limpiamente
        """
        while self._running:
            try:
                await self._run()
            except asyncio.CancelledError:
                self._log.info(f"[{self._name}] Task cancelada — saliendo")
                break
            except Exception as exc:
                self._error_count += 1
                self._last_error   = str(exc)
                self._log.error(
                    f"[{self._name}] Error #{self._error_count} en _run(): {exc}",
                    exc_info=True,
                )
                if self._running:
                    self._log.info(
                        f"[{self._name}] Reintentando en {self._RETRY_DELAY_S}s..."
                    )
                    await asyncio.sleep(self._RETRY_DELAY_S)

    # ── Heartbeat ─────────────────────────────────────────────

    def heartbeat(self):
        """Actualiza el timestamp del último heartbeat. Llamar periódicamente desde _run()."""
        self._heartbeat = time.time()

    # ── Propiedades públicas ───────────────────────────────────

    @property
    def name(self) -> str:
        return self._name

    @property
    def health(self) -> AgentHealth:
        return AgentHealth(
            name           = self._name,
            running        = self._running,
            started_at     = self._started_at,
            last_heartbeat = self._heartbeat,
            error_count    = self._error_count,
            last_error     = self._last_error,
        )

    @property
    def metrics(self) -> dict:
        """
        Métricas del agente. Sobreescribible por subclases.
        Por defecto devuelve un dict vacío.
        """
        return {}

    @property
    def task(self) -> Optional[asyncio.Task]:
        return self._task
