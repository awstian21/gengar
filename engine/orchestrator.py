"""
Orchestrator — coordinador central de todos los agentes del sistema.

Orden de arranque:
  1. Redis (event bus) — prerequisito
  2. BlockMonitor — establece checkpoint Polygon
  3. MemoryAgent — carga contexto histórico y conecta feeds de precio
  4. Trading agents (copy, arb, maker) — arrancan con contexto disponible

Responsabilidades:
  - Gestionar lifecycle de todos los agentes
  - Health monitoring cada 10s
  - Restart automático de agentes caídos (con backoff)
  - Graceful shutdown en SIGTERM/SIGINT
  - Publicar métricas de estado al event bus
"""

import asyncio
import logging
import signal
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from core.config import CONFIG
from core.event_bus import bus
from core.block_monitor import block_monitor
from engine.agents.base_agent import BaseAgent
from engine.agents.memory_agent import MemoryAgent

log = logging.getLogger("orchestrator")


# ── Configuración ─────────────────────────────────────────────────────────────

@dataclass
class OrchestratorConfig:
    health_check_interval_s: float = 10.0
    agent_restart_delay_s:   float = 5.0
    max_restart_attempts:    int   = 10


# ── Orchestrator ──────────────────────────────────────────────────────────────

class Orchestrator:
    """
    Coordinador central de todos los agentes del sistema.

    Uso básico:
        orchestrator = Orchestrator()
        orchestrator.register(my_agent)
        await orchestrator.run()
    """

    def __init__(self, config: OrchestratorConfig = None):
        self.cfg    = config or OrchestratorConfig()
        self.memory = MemoryAgent()

        self._agents:          Dict[str, BaseAgent]      = {}
        self._tasks:           Dict[str, asyncio.Task]   = {}
        self._restart_counts:  Dict[str, int]            = {}
        self._shutdown         = asyncio.Event()
        self._start_time       = 0.0

    # ── Registro de agentes ───────────────────────────────────

    def register(self, agent: BaseAgent):
        """
        Registra un agente para ser gestionado por el orchestrator.
        Debe llamarse antes de run().
        """
        if agent.name in self._agents:
            log.warning(f"[ORCH] Agente '{agent.name}' ya registrado — ignorado")
            return
        self._agents[agent.name]         = agent
        self._restart_counts[agent.name] = 0
        log.info(f"[ORCH] Agente registrado: {agent.name}")

    # ── Ciclo principal ───────────────────────────────────────

    async def run(self):
        """
        Orquesta el arranque completo del sistema y bloquea
        hasta que se reciba señal de shutdown.
        """
        self._start_time = time.time()
        log.info("[ORCH] Iniciando sistema de agentes...")

        # Instalar manejadores de señales
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self._handle_signal, sig)
            except NotImplementedError:
                # Windows no soporta add_signal_handler; usar signal.signal como fallback
                signal.signal(sig, lambda s, f: self._handle_signal(s))

        # 1. Conectar event bus (Redis)
        try:
            await bus.connect()
            log.info("[ORCH] Event bus conectado")
        except Exception as exc:
            log.error(f"[ORCH] No se pudo conectar al event bus: {exc}")
            log.warning("[ORCH] Continuando sin event bus...")

        # 2. Arrancar BlockMonitor
        block_task = asyncio.create_task(
            block_monitor.run(), name="block-monitor"
        )
        try:
            await asyncio.wait_for(block_monitor.wait_ready(timeout=10.0), timeout=10.0)
            log.info(
                f"[ORCH] BlockMonitor listo — "
                f"bloque #{block_monitor.latest_block:,}"
            )
        except asyncio.TimeoutError:
            log.warning("[ORCH] BlockMonitor no listo en 10s — continuando de todos modos")

        # 3. Arrancar MemoryAgent y esperar que cargue contexto histórico
        await self._start_agent(self.memory)
        try:
            await self.memory.wait_ready(timeout=30.0)
            log.info("[ORCH] MemoryAgent listo — contexto histórico cargado")
        except asyncio.TimeoutError:
            log.warning("[ORCH] MemoryAgent no completó carga en 30s — continuando")

        # 4. Arrancar todos los agentes registrados
        for agent in self._agents.values():
            await self._start_agent(agent)

        log.info(
            f"[ORCH] Sistema iniciado — "
            f"{len(self._agents)} agente(s) corriendo"
        )

        # 5. Health loop hasta shutdown
        await self._health_loop()

        # 6. Shutdown graceful
        await self.shutdown()
        if not block_task.done():
            block_task.cancel()
            try:
                await asyncio.wait_for(block_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass

        log.info("[ORCH] Sistema detenido")

    # ── Health loop ───────────────────────────────────────────

    async def _health_loop(self):
        """
        Corre cada health_check_interval_s.
        Verifica el estado de cada agente y reinicia los caídos.
        """
        while not self._shutdown.is_set():
            try:
                await asyncio.wait_for(
                    self._shutdown.wait(),
                    timeout=self.cfg.health_check_interval_s,
                )
                break  # shutdown recibido
            except asyncio.TimeoutError:
                pass  # timeout normal — hacer el check

            await self._check_agents()

    async def _check_agents(self):
        """Verifica salud de todos los agentes y reinicia los caídos."""
        all_agents = {"MEMORY": self.memory, **self._agents}
        agents_with_errors = []

        for name, agent in all_agents.items():
            health = agent.health
            task   = self._tasks.get(name)

            if task and task.done():
                # El agente terminó inesperadamente
                exc = task.exception() if not task.cancelled() else None
                restart_count = self._restart_counts.get(name, 0)

                if restart_count < self.cfg.max_restart_attempts:
                    log.warning(
                        f"[ORCH] Agente '{name}' caído "
                        f"(restart #{restart_count + 1}/{self.cfg.max_restart_attempts})"
                        + (f" — última excepción: {exc}" if exc else "")
                    )
                    self._restart_counts[name] = restart_count + 1
                    await asyncio.sleep(self.cfg.agent_restart_delay_s)
                    await self._start_agent(agent)
                else:
                    log.error(
                        f"[ORCH] Agente '{name}' superó "
                        f"{self.cfg.max_restart_attempts} reinicios — abandonado"
                    )

            if health.error_count > 0:
                agents_with_errors.append(name)

        # Log resumen
        running = [
            name for name, t in self._tasks.items()
            if t and not t.done()
        ]
        log.info(
            f"[ORCH] Health check — corriendo: {running} | "
            f"errores acumulados en: {agents_with_errors or 'ninguno'}"
        )

        # Publicar métricas si hay errores
        if agents_with_errors:
            try:
                await bus.publish("ALERT", {
                    "message": (
                        f"Agentes con errores: {agents_with_errors} | "
                        f"uptime: {time.time() - self._start_time:.0f}s"
                    )
                })
            except Exception:
                pass  # event bus puede estar caído

    # ── Signal handling ───────────────────────────────────────

    def _handle_signal(self, sig):
        """Recibe SIGTERM o SIGINT y dispara el shutdown graceful."""
        sig_name = signal.Signals(sig).name if isinstance(sig, int) else str(sig)
        log.info(f"[ORCH] Señal recibida: {sig_name} — iniciando shutdown")
        self._shutdown.set()

    # ── Arranque de agentes ───────────────────────────────────

    async def _start_agent(self, agent: BaseAgent):
        """
        Crea un asyncio.Task para el agente usando _safe_run().
        Almacena el task en _tasks.
        """
        name = agent.name
        # Si hay un task anterior terminado, limpiar
        old_task = self._tasks.get(name)
        if old_task and not old_task.done():
            log.debug(f"[ORCH] Task de '{name}' ya está corriendo — no se reinicia")
            return

        task = asyncio.create_task(
            agent._safe_run(),
            name=f"agent-{name.lower()}",
        )
        # Marcar el agente como running (sin llamar a start() para no crear doble task)
        agent._running    = True
        agent._started_at = time.time()

        self._tasks[name]         = task
        self._restart_counts.setdefault(name, 0)
        log.info(f"[ORCH] Task creada para agente '{name}'")

    # ── Shutdown ──────────────────────────────────────────────

    async def shutdown(self):
        """
        Para todos los agentes limpiamente.
        Espera hasta 5s por agente antes de forzar cancelación.
        """
        log.info("[ORCH] Iniciando shutdown de agentes...")

        # Señalar a todos que paren
        all_agents = {"MEMORY": self.memory, **self._agents}
        for agent in all_agents.values():
            agent._running = False

        # Cancelar todas las tasks
        tasks_to_cancel = [t for t in self._tasks.values() if t and not t.done()]
        for task in tasks_to_cancel:
            task.cancel()

        if tasks_to_cancel:
            try:
                await asyncio.wait(tasks_to_cancel, timeout=5.0)
            except Exception:
                pass

        uptime = time.time() - self._start_time
        log.info(
            f"[ORCH] Shutdown completado — "
            f"uptime total: {uptime:.0f}s | "
            f"agentes detenidos: {list(self._tasks.keys())}"
        )

    # ── Status ────────────────────────────────────────────────

    @property
    def status(self) -> dict:
        """
        Snapshot del estado completo del orchestrator.
        Incluye health de todos los agentes y métricas de memoria.
        """
        all_agents = {"MEMORY": self.memory, **self._agents}
        agents_status = {}

        for name, agent in all_agents.items():
            h    = agent.health
            task = self._tasks.get(name)
            agents_status[name] = {
                "running":        h.running,
                "uptime_s":       h.uptime,
                "error_count":    h.error_count,
                "last_error":     h.last_error,
                "last_heartbeat": h.last_heartbeat,
                "task_done":      task.done() if task else True,
                "restarts":       self._restart_counts.get(name, 0),
            }

        return {
            "orchestrator_uptime_s": time.time() - self._start_time,
            "agents":                agents_status,
            "memory_metrics":        self.memory.metrics,
        }
