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

# Windows UTF-8 fix — stdout must handle Unicode arrows/emoji in log messages
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/engine.log", encoding="utf-8"),  # UTF-8 for → ✓ ✗ emoji
    ],
)

from py_clob_client.client import ClobClient
from core.config import CONFIG
from core.event_bus import bus
from core.block_monitor import block_monitor
from core import live_bankroll
from engine.modules.copy_trader import CopyTrader
from engine.modules.market_maker import MarketMaker
from engine.modules.risk_manager import KillSwitch, ModuleKillSwitch
from engine.modules import tg_commands
from engine.modules.haunter.haunter import Haunter
from engine.modules import ws_broadcaster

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

_shared_log_hub_cls = None
try:
    from engine.modules.shared_log_hub import SharedLogHub
    _shared_log_hub_cls = SharedLogHub
    logging.info("[ENGINE] SharedLogHub disponible")
except Exception as e:
    logging.warning(f"[ENGINE] SharedLogHub no disponible: {e}")

_btc_copy_cls = None
try:
    from engine.modules.btc_copy_trader import BtcCopyTrader
    _btc_copy_cls = BtcCopyTrader
    logging.info("[ENGINE] BtcCopyTrader disponible")
except Exception as e:
    logging.warning(f"[ENGINE] BtcCopyTrader no disponible: {e}")

_auto_btc_cls = None
try:
    from engine.modules.auto_btc import AutoBTC
    _auto_btc_cls = AutoBTC
    logging.info("[ENGINE] AutoBTC disponible")
except Exception as e:
    logging.warning(f"[ENGINE] AutoBTC no disponible: {e}")

_auto_sol_cls = None
try:
    from engine.modules.auto_sol import AutoSOL
    _auto_sol_cls = AutoSOL
    logging.info("[ENGINE] AutoSOL disponible")
except Exception as e:
    logging.warning(f"[ENGINE] AutoSOL no disponible: {e}")

_auto_xrp_cls = None
try:
    from engine.modules.auto_xrp import AutoXRP
    _auto_xrp_cls = AutoXRP
    logging.info("[ENGINE] AutoXRP disponible")
except Exception as e:
    logging.warning(f"[ENGINE] AutoXRP no disponible: {e}")

_auto_eth_cls = None
try:
    from engine.modules.auto_eth import AutoETH
    _auto_eth_cls = AutoETH
    logging.info("[ENGINE] AutoETH disponible")
except Exception as e:
    logging.warning(f"[ENGINE] AutoETH no disponible: {e}")

_weekly_crypto_cls = None
try:
    from engine.modules.weekly_crypto_trader import WeeklyCryptoTrader
    _weekly_crypto_cls = WeeklyCryptoTrader
    logging.info("[ENGINE] WeeklyCryptoTrader disponible")
except Exception as e:
    logging.warning(f"[ENGINE] WeeklyCryptoTrader no disponible: {e}")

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

    # Live bankroll: query real on-chain value (CLOB cash + positions) before
    # any module initializes. Static CONFIG.bankroll_usdc from .env is only a
    # fallback for when all remote sources are unreachable.
    live_snap = live_bankroll.refresh()
    bankroll_effective = live_snap.total
    logging.info(f"[ENGINE] Bankroll source={live_snap.source} {live_snap}")

    # ── Kill switches ─────────────────────────────────────────────────────────
    # shared_ks: infraestructura (nodo Polygon, latencia) — para todos si la red falla
    # Cada auto-módulo tiene su propio límite de daily-loss independiente:
    #   AUTO_BTC  → $25  (módulo probado, 87.5% WR, genera ~$20/día)
    #   AUTO_ETH/SOL/XRP → $8  (muestras pequeñas, unproven)
    # Así un alt sangrando no detiene a AUTO_BTC.
    kill_switch  = KillSwitch()   # alias para copy_trader y módulos legacy
    ks_btc = ModuleKillSwitch(kill_switch, max_daily_loss=25.0, module_name="AUTO_BTC")
    ks_sol = ModuleKillSwitch(kill_switch, max_daily_loss=8.0,  module_name="AUTO_SOL")
    ks_xrp = ModuleKillSwitch(kill_switch, max_daily_loss=8.0,  module_name="AUTO_XRP")
    ks_eth = ModuleKillSwitch(kill_switch, max_daily_loss=8.0,  module_name="AUTO_ETH")

    # SharedLogHub — single eth_subscribe for OrderFilled, shared by 3 consumers
    log_hub = None
    if _shared_log_hub_cls is not None:
        log_hub = _shared_log_hub_cls()
        logging.info("[ENGINE] SharedLogHub creado — consolidando eth_subscribe")

    copy_trader  = CopyTrader(client=client, bankroll=bankroll_effective,
                              kill_switch=kill_switch, log_hub=log_hub)
    # market_maker = MarketMaker(client=client, bankroll=bankroll_effective,
    #                            kill_switch=kill_switch)   # INACTIVO v3: sin pares configurados
    # haunter      = Haunter(client=client, kill_switch=kill_switch)  # INACTIVO v3: nunca ejecuta trades

    mode = "SIMULACION" if CONFIG.dry_run else "LIVE"
    logging.info(f"[ENGINE] Iniciado — modo {mode} | Bankroll: ${bankroll_effective:.2f}")

    # ── Módulos opcionales ────────────────────────────────────────────────────
    # Copy Trading v2 — filtro EV-positivo implementado:
    # Solo sports/politics, precio caps por tipo, WR>breakeven estadistico.
    # EV/trade proyectado: +$0.33 (vs -$0.04 en v1). Ver portfolio_backtest.py.
    # ── MÓDULOS ACTIVOS (copy-only mode v3) ──────────────────────────────────
    # Desactivados: market_maker (sin pares), haunter (nunca ejecuta),
    #               lat_arb/whale/arb_scan/bracket/pattern (sin trades reales)
    # Para reactivar cualquiera: descomentarlo en la lista de tasks.
    tasks = [
        block_monitor.run(),
        copy_trader.run(),
        # market_maker.run(),      # INACTIVO: sin pares configurados
        # haunter.run(),           # INACTIVO: señales RSI pero nunca ejecuta
        tg_commands.run(),
        _safe_run("WSBroadcaster", ws_broadcaster.run()),  # Dashboard WebSocket ws://0.0.0.0:8000/ws/stream
        _safe_run("LiveBankrollRefresh", live_bankroll.start_refresh_loop()),  # Auto-refresh bankroll every 5min
    ]

    # MemoryAgent — DESACTIVADO (solo alimentaba haunter que está apagado)
    # Para reactivar: descomentar y descomentar haunter.run() en tasks
    # mem_agent = None
    # if _memory_agent_cls is not None: ...

    # WhaleDetector — ACTIVO: detecta compras >$15 de cualquier wallet en CTF Exchange
    if _whale_detector_cls is not None:
        try:
            whale = _whale_detector_cls(client=client, kill_switch=kill_switch,
                                        log_hub=log_hub)
            tasks.append(_safe_run("WhaleDetector", whale.run()))
            logging.info("[ENGINE] WhaleDetector añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] WhaleDetector no pudo instanciar: {e}")

    # ArbScanner — ACTIVO: dual WS+REST, detecta YES+NO < $1.00 (profit garantizado)
    if _arb_scanner_cls is not None:
        try:
            arb_scan = _arb_scanner_cls(client=client, kill_switch=kill_switch)
            tasks.append(_safe_run("ArbScanner", arb_scan.run()))
            logging.info("[ENGINE] ArbScanner añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] ArbScanner no pudo instanciar: {e}")

    # LatencyArbEngine — ACTIVO v5: se auto-regula por sigma (sin trades si sigma<0.003)
    if _latency_arb_cls is not None:
        try:
            lat_arb = _latency_arb_cls(client=client, bankroll=CONFIG.bankroll_usdc,
                                        kill_switch=kill_switch)
            tasks.append(_safe_run("LatencyArbEngine", lat_arb.run()))
            logging.info("[ENGINE] LatencyArbEngine añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] LatencyArbEngine no pudo instanciar: {e}")

    # TraderAnalyzer — ACTIVO: escanea leaderboard cada 1h, detecta nuevos wallets elite
    if _trader_analyzer_cls is not None:
        try:
            analyzer = _trader_analyzer_cls()
            tasks.append(_safe_run("TraderAnalyzer", analyzer.run()))
            logging.info("[ENGINE] TraderAnalyzer añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] TraderAnalyzer no pudo instanciar: {e}")

    # PatternTrader — DESACTIVADO: escanea cada 60s, sin trades confirmados
    # Para reactivar: descomentar
    # if _pattern_trader_cls is not None:
    #     pattern_trader = _pattern_trader_cls(client=client, kill_switch=kill_switch)
    #     tasks.append(_safe_run("PatternTrader", pattern_trader.run()))

    # EliteCopyTrader — DESACTIVADO (2026-04-12)
    # Razón: 1W/1L en sesión real, $26 capital fragmentado en 20 wallets a $1.30c/u.
    # Slippage 49-52% constante: cuando detectamos la señal el precio ya se movió.
    # Capital reasignado a módulos con edge probado (GENGAR crypto_5m 90% WR).
    # Reactivar cuando tengamos señales on-chain pre-chain (chain_watcher lag <200ms).
    # if _elite_copy_trader_cls is not None:
    #     elite_ct = _elite_copy_trader_cls(client=client, bankroll=CONFIG.bankroll_usdc, kill_switch=kill_switch)
    #     tasks.append(_safe_run("EliteCopyTrader", elite_ct.run()))

    # BracketSniper — ACTIVO v5: Fase 1 BACKTEST_MODE=True, solo logging (cero trades reales)
    # Acumula bursts para validar → Fase 2 cuando ≥20 bursts confirmados
    if _bracket_sniper_cls is not None:
        try:
            bracket = _bracket_sniper_cls(client=client, kill_switch=kill_switch,
                                          log_hub=log_hub)
            tasks.append(_safe_run("BracketSniper", bracket.run()))
            logging.info("[ENGINE] BracketSniper añadido al gather (Fase 1 BACKTEST)")
        except Exception as e:
            logging.warning(f"[ENGINE] BracketSniper no pudo instanciar: {e}")

    # BtcCopyTrader — DESACTIVADO: backtest confirma que los 19 BTC whale wallets
    # son bots de redención (WR=100%, compran a $0.95 antes del cierre).
    # 0 trades ejecutados en piloto $5. No hay alpha en crypto copy trading.
    # Para crypto: usar AutoBTC (BB+StochRSI señal técnica propia) — ver abajo.
    # if _btc_copy_cls is not None:
    #     btc_copy = _btc_copy_cls(client=client, kill_switch=kill_switch)
    #     tasks.append(_safe_run("BtcCopyTrader", btc_copy.run()))

    # AutoBTC — ACTIVO v11: kill switch propio $25/día (probado, 87.5% WR)
    if _auto_btc_cls is not None:
        try:
            auto_btc = _auto_btc_cls(client=client, kill_switch=ks_btc)
            tasks.append(_safe_run("AutoBTC", auto_btc.run()))
            logging.info("[ENGINE] AutoBTC añadido al gather [KS independiente $25/día]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoBTC no pudo instanciar: {e}")

    # AutoSOL — ACTIVO v1: kill switch propio $8/día (unproven, muestra mínima)
    if _auto_sol_cls is not None:
        try:
            auto_sol = _auto_sol_cls(client=client, kill_switch=ks_sol)
            tasks.append(_safe_run("AutoSOL", auto_sol.run()))
            logging.info("[ENGINE] AutoSOL añadido al gather [KS independiente $8/día]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoSOL no pudo instanciar: {e}")

    # AutoXRP — ACTIVO v1: kill switch propio $8/día (unproven, 2 trades)
    if _auto_xrp_cls is not None:
        try:
            auto_xrp = _auto_xrp_cls(client=client, kill_switch=ks_xrp)
            tasks.append(_safe_run("AutoXRP", auto_xrp.run()))
            logging.info("[ENGINE] AutoXRP añadido al gather [KS independiente $8/día]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoXRP no pudo instanciar: {e}")

    # AutoETH — ACTIVO v1: kill switch propio $8/día (0 trades, sin confirmar edge)
    if _auto_eth_cls is not None:
        try:
            auto_eth = _auto_eth_cls(client=client, kill_switch=ks_eth)
            tasks.append(_safe_run("AutoETH", auto_eth.run()))
            logging.info("[ENGINE] AutoETH añadido al gather [KS independiente $8/día]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoETH no pudo instanciar: {e}")

    # WeeklyCryptoTrader — ACTIVO v1: edge fundamental en mercados semanales/diarios
    # BTC/ETH price prediction (above/dip/reach). Budget=$15, MaxTrade=$2.50.
    if _weekly_crypto_cls is not None:
        try:
            weekly = _weekly_crypto_cls(client=client, bankroll=CONFIG.bankroll_usdc)
            tasks.append(_safe_run("WeeklyCryptoTrader", weekly.run()))
            logging.info("[ENGINE] WeeklyCryptoTrader añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] WeeklyCryptoTrader no pudo instanciar: {e}")

    # SharedLogHub — ACTIVO: single WSS for OrderFilled → ChainWatcher + Whale + Bracket
    if log_hub is not None and log_hub.handler_count > 0:
        tasks.append(_safe_run("SharedLogHub", log_hub.run()))
        logging.info(
            f"[ENGINE] SharedLogHub añadido al gather "
            f"({log_hub.handler_count} handlers, 1 WSS)"
        )

    # AdaptiveEngine — ACTIVO: lee journal.jsonl cada 10min y ajusta kelly fractions
    try:
        from engine.modules.adaptive_engine import get_adaptive_engine
        adaptive = get_adaptive_engine()
        tasks.append(_safe_run("AdaptiveEngine", adaptive.run()))
        logging.info("[ENGINE] AdaptiveEngine añadido al gather")
    except Exception as e:
        logging.warning(f"[ENGINE] AdaptiveEngine no disponible: {e}")

    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
