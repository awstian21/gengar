"""
Entry point del engine.
"""
import asyncio
import logging
import sys
import os

os.makedirs("logs", exist_ok=True)

# ── PID lockfile: prevent multiple instances ──────────────────────────────────
_PID_FILE = os.path.join(os.path.dirname(__file__), "..", "logs", "engine.pid")
_PID_FILE = os.path.abspath(_PID_FILE)

def _is_pid_alive(pid: int) -> bool:
    """Windows-compatible PID liveness check."""
    try:
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        exit_code = ctypes.c_ulong(0)
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return exit_code.value == 259  # STILL_ACTIVE = 259
    except Exception:
        return False

def _check_pid_lock():
    """Exit if another instance is already running."""
    if os.path.exists(_PID_FILE):
        try:
            with open(_PID_FILE) as f:
                old_pid = int(f.read().strip())
            if _is_pid_alive(old_pid):
                print(f"[ENGINE] ABORTANDO: ya hay una instancia corriendo (PID {old_pid}). "
                      f"Borra logs/engine.pid si eso es incorrecto.", file=sys.stderr)
                sys.exit(1)
        except Exception:
            pass  # Corrupted PID file → safe to overwrite
    # Write our PID
    with open(_PID_FILE, "w") as f:
        f.write(str(os.getpid()))

def _remove_pid_lock():
    try:
        os.remove(_PID_FILE)
    except Exception:
        pass

_check_pid_lock()
import atexit
atexit.register(_remove_pid_lock)
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/engine.log"),
    ],
)

from py_clob_client.client import ClobClient
from core.config import CONFIG
from core.event_bus import bus
from core.block_monitor import block_monitor
from engine.modules.copy_trader import CopyTrader
from engine.modules.market_maker import MarketMaker
from engine.modules.risk_manager import KillSwitch
from engine.modules import tg_commands
from engine.modules.haunter.haunter import Haunter

# ── Nuevos módulos estratégicos ───────────────────────────────────────────────
_whale_detector_cls = None
_arb_scanner_cls    = None

try:
    from engine.modules.whale_detector import WhaleDetector
    _whale_detector_cls = WhaleDetector
    logging.info("[ENGINE] WhaleDetector disponible")
except Exception as e:
    logging.warning(f"[ENGINE] WhaleDetector no disponible: {e}")

try:
    from engine.modules.arb_scanner import ArbScanner
    _arb_scanner_cls = ArbScanner
    logging.info("[ENGINE] ArbScanner disponible")
except Exception as e:
    logging.warning(f"[ENGINE] ArbScanner no disponible: {e}")

_pattern_trader_cls = None
try:
    from engine.modules.pattern_trader import PatternTrader
    _pattern_trader_cls = PatternTrader
    logging.info("[ENGINE] PatternTrader disponible")
except Exception as e:
    logging.warning(f"[ENGINE] PatternTrader no disponible: {e}")

_elite_copy_trader_cls = None
try:
    from engine.modules.elite_copy_trader import EliteCopyTrader
    _elite_copy_trader_cls = EliteCopyTrader
    logging.info("[ENGINE] EliteCopyTrader disponible")
except Exception as e:
    logging.warning(f"[ENGINE] EliteCopyTrader no disponible: {e}")

_bracket_sniper_cls = None
try:
    from engine.modules.bracket_sniper import BracketSniper
    _bracket_sniper_cls = BracketSniper
    logging.info("[ENGINE] BracketSniper disponible")
except Exception as e:
    logging.warning(f"[ENGINE] BracketSniper no disponible: {e}")

# ── Módulos opcionales (no bloquean si fallan al importar) ────────────────────
_latency_arb_cls   = None
_trader_analyzer_cls = None
_memory_agent_cls   = None

try:
    from engine.modules.latency_arb import LatencyArbEngine
    _latency_arb_cls = LatencyArbEngine
    logging.info("[ENGINE] LatencyArbEngine disponible")
except Exception as e:
    logging.warning(f"[ENGINE] LatencyArbEngine no disponible: {e}")

try:
    from engine.modules.trader_analyzer import TraderAnalyzer
    _trader_analyzer_cls = TraderAnalyzer
    logging.info("[ENGINE] TraderAnalyzer disponible")
except Exception as e:
    logging.warning(f"[ENGINE] TraderAnalyzer no disponible: {e}")

try:
    from engine.modules.memory_agent import MemoryAgent
    _memory_agent_cls = MemoryAgent
    logging.info("[ENGINE] MemoryAgent disponible")
except Exception as e:
    logging.warning(f"[ENGINE] MemoryAgent no disponible: {e}")


async def _safe_run(name: str, coro):
    """Wraps a coroutine para que un crash no derribe todo el engine."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logging.error(f"[ENGINE] {name} se cayó: {e}", exc_info=True)


async def main():
    client = ClobClient(
        "https://clob.polymarket.com",
        key=CONFIG.poly_private_key,
        chain_id=137,
    )
    client.set_api_creds(client.create_or_derive_api_creds())

    await bus.connect()

    kill_switch  = KillSwitch()
    copy_trader  = CopyTrader(client=client, bankroll=CONFIG.bankroll_usdc,
                              kill_switch=kill_switch)
    market_maker = MarketMaker(client=client, bankroll=CONFIG.bankroll_usdc,
                               kill_switch=kill_switch)
    haunter      = Haunter(client=client, kill_switch=kill_switch)

    mode = "SIMULACION" if CONFIG.dry_run else "LIVE"
    logging.info(f"[ENGINE] Iniciado — modo {mode} | Bankroll: ${CONFIG.bankroll_usdc}")

    # ── Módulos opcionales ────────────────────────────────────────────────────
    # Copy Trading v2 — filtro EV-positivo implementado:
    # Solo sports/politics, precio caps por tipo, WR>breakeven estadistico.
    # EV/trade proyectado: +$0.33 (vs -$0.04 en v1). Ver portfolio_backtest.py.
    tasks = [
        block_monitor.run(),
        copy_trader.run(),
        market_maker.run(),
        haunter.run(),
        tg_commands.run(),
    ]

    # MemoryAgent — señales de lag Binance/Chainlink + contexto de wallets
    mem_agent = None
    if _memory_agent_cls is not None:
        try:
            mem_agent = _memory_agent_cls()
            haunter._mem_agent = mem_agent   # inyectar en haunter para lag check
            # MemoryAgent extiende BaseAgent → start() crea asyncio.Task interno
            await mem_agent.start()
            logging.info("[ENGINE] MemoryAgent iniciado")
        except Exception as e:
            logging.warning(f"[ENGINE] MemoryAgent no pudo iniciar: {e}")
            mem_agent = None

    # WhaleDetector — replica compras grandes ($50+) anónimas, WR ~98.9%
    if _whale_detector_cls is not None:
        try:
            whale = _whale_detector_cls(client=client, kill_switch=kill_switch)
            tasks.append(_safe_run("WhaleDetector", whale.run()))
            logging.info("[ENGINE] WhaleDetector añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] WhaleDetector no pudo instanciar: {e}")

    # ArbScanner — suma-cero YES+NO<$1 garantizado, escanea cada 90s
    if _arb_scanner_cls is not None:
        try:
            arb_scan = _arb_scanner_cls(client=client, kill_switch=kill_switch)
            tasks.append(_safe_run("ArbScanner", arb_scan.run()))
            logging.info("[ENGINE] ArbScanner añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] ArbScanner no pudo instanciar: {e}")

    # LatencyArbEngine — detecta gap CEX→oracle, EV +$0.072/trade (backtest)
    if _latency_arb_cls is not None:
        try:
            lat_arb = _latency_arb_cls(client=client, bankroll=CONFIG.bankroll_usdc, kill_switch=kill_switch)
            tasks.append(_safe_run("LatencyArbEngine", lat_arb.run()))
            logging.info("[ENGINE] LatencyArbEngine añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] LatencyArbEngine no pudo instanciar: {e}")

    # TraderAnalyzer — escanea leaderboard cada 1h, alerta sobre élites >60% WR
    if _trader_analyzer_cls is not None:
        try:
            analyzer = _trader_analyzer_cls()
            tasks.append(_safe_run("TraderAnalyzer", analyzer.run()))
            logging.info("[ENGINE] TraderAnalyzer añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] TraderAnalyzer no pudo instanciar: {e}")

    # PatternTrader — autónomo, aprende de patrones históricos, $15 budget
    # Opera independientemente de copy_trader. Escanea mercados deportivos cada 60s.
    if _pattern_trader_cls is not None:
        try:
            pattern_trader = _pattern_trader_cls(client=client, kill_switch=kill_switch)
            tasks.append(_safe_run("PatternTrader", pattern_trader.run()))
            logging.info("[ENGINE] PatternTrader añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] PatternTrader no pudo instanciar: {e}")

    # EliteCopyTrader — replica wallets de elite_traders.json (WR>60%, no-crypto)
    # $20 presupuesto total, max $1.00 por trade. Solo sports/politics.
    if _elite_copy_trader_cls is not None:
        try:
            elite_ct = _elite_copy_trader_cls(
                client=client,
                bankroll=CONFIG.bankroll_usdc,
                kill_switch=kill_switch,
            )
            tasks.append(_safe_run("EliteCopyTrader", elite_ct.run()))
            logging.info("[ENGINE] EliteCopyTrader añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] EliteCopyTrader no pudo instanciar: {e}")

    # BracketSniper — Fase 1: detecta bracket bots, BACKTEST_MODE=True por defecto
    if _bracket_sniper_cls is not None:
        try:
            bracket = _bracket_sniper_cls(client=client, kill_switch=kill_switch)
            tasks.append(_safe_run("BracketSniper", bracket.run()))
            logging.info("[ENGINE] BracketSniper añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] BracketSniper no pudo instanciar: {e}")

    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
