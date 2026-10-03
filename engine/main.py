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

    # ── LATENCY FIX A3 (2026-04-24): Windows timer resolution ─────────────
    # Default Windows timer granularity = 15.6ms. asyncio.sleep(0.5) se
    # redondea a múltiplos de 15.6ms → los pollers calientes pueden dormir
    # 0.5-0.516s. timeBeginPeriod(1) baja la granularidad a 1ms.
    # Costo: mínimo consumo extra de CPU. Ganancia: ~7ms avg en cada sleep.
    try:
        import ctypes
        _WINMM = ctypes.WinDLL("winmm", use_last_error=True)
        if _WINMM.timeBeginPeriod(1) == 0:
            # 0 = TIMERR_NOERROR. Registramos atexit para restaurar.
            import atexit as _atexit
            _atexit.register(lambda: _WINMM.timeEndPeriod(1))
            print("[ENGINE] Windows timer resolution: 15.6ms -> 1ms (timeBeginPeriod)",
                  file=sys.stderr)
    except Exception as _e:
        print(f"[ENGINE] timeBeginPeriod skipped: {_e}", file=sys.stderr)
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/engine.log", encoding="utf-8"),  # UTF-8 for → ✓ ✗ emoji
    ],
)

from core.config import CONFIG
from core.polymarket_execution import create_live_client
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
# PatternTrader — REACTIVADO PAPER 2026-04-24 por usuario
# BACKTEST_MODE=True en pattern_trader.py:176 → solo loguea señales, no opera.
# Objetivo: acumular datos de signals para validar si vale la pena reactivar live.
try:
    from engine.modules.pattern_trader import PatternTrader
    _pattern_trader_cls = PatternTrader
    logging.info("[ENGINE] PatternTrader disponible (PAPER via BACKTEST_MODE=True)")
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
# BracketSniper — DESACTIVADO 2026-04-23 por usuario (nunca salió de paper, MIN_OUTCOMES=5 no dispara en Polymarket binario)
# try:
#     from engine.modules.bracket_sniper import BracketSniper
#     _bracket_sniper_cls = BracketSniper
#     logging.info("[ENGINE] BracketSniper disponible")
# except Exception as e:
#     logging.warning(f"[ENGINE] BracketSniper no disponible: {e}")

_wc_brain_cls = None
try:
    from engine.modules.wc.wc_brain import WCBrain
    _wc_brain_cls = WCBrain
    logging.info("[ENGINE] WCBrain disponible (WC2026 + Copa + NBA)")
except Exception as e:
    logging.warning(f"[ENGINE] WCBrain no disponible: {e}")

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

_auto_stocks_cls = None
try:
    from engine.modules.auto_stocks import AutoStocksEngine
    _auto_stocks_cls = AutoStocksEngine
    logging.info("[ENGINE] AutoStocks disponible (NVDA/TSLA/QQQ/... intraday momentum WR=92%)")
except Exception as e:
    logging.warning(f"[ENGINE] AutoStocks no disponible: {e}")

_auto_oil_cls = None
try:
    from engine.modules.auto_oil import AutoOilEngine
    _auto_oil_cls = AutoOilEngine
    logging.info("[ENGINE] AutoOil disponible (WTI CL=F intraday momentum)")
except Exception as e:
    logging.warning(f"[ENGINE] AutoOil no disponible: {e}")

_auto_gold_cls = None
try:
    from engine.modules.auto_gold import AutoGoldEngine
    _auto_gold_cls = AutoGoldEngine
    logging.info("[ENGINE] AutoGold disponible (GC=F intraday momentum WR=98.5% backtest)")
except Exception as e:
    logging.warning(f"[ENGINE] AutoGold no disponible: {e}")

_weekly_crypto_cls = None
try:
    from engine.modules.weekly_crypto_trader import WeeklyCryptoTrader
    _weekly_crypto_cls = WeeklyCryptoTrader
    logging.info("[ENGINE] WeeklyCryptoTrader disponible")
except Exception as e:
    logging.warning(f"[ENGINE] WeeklyCryptoTrader no disponible: {e}")

_daily_btc_cls = None
try:
    from engine.modules.daily_btc import DailyBTC
    _daily_btc_cls = DailyBTC
    logging.info("[ENGINE] DailyBTC disponible")
except Exception as e:
    logging.warning(f"[ENGINE] DailyBTC no disponible: {e}")

# ── AutoBlueprint — native strategy PAPER ONLY (2026-04-24) ──────────────────
_auto_blueprint_cls = None
try:
    from engine.modules.auto_blueprint import AutoBlueprint, _BLUEPRINT_PAPER_LOCKED
    _auto_blueprint_cls = AutoBlueprint
    logging.info(f"[ENGINE] AutoBlueprint disponible (PAPER={_BLUEPRINT_PAPER_LOCKED})")
except Exception as e:
    logging.warning(f"[ENGINE] AutoBlueprint no disponible: {e}")

_vatic_sniper_cls = None
try:
    from engine.modules.vatic_sniper import VaticSniper
    _vatic_sniper_cls = VaticSniper
    logging.info("[ENGINE] VaticSniper disponible (Vatic WSS + Chainlink arb)")
except Exception as e:
    logging.warning(f"[ENGINE] VaticSniper no disponible: {e}")

# ── Módulos opcionales (no bloquean si fallan al importar) ────────────────────
_latency_arb_cls   = None
_trader_analyzer_cls = None
_memory_agent_cls   = None
_tradfi_engine     = None

try:
    from engine.modules.latency_arb import LatencyArbEngine
    _latency_arb_cls = LatencyArbEngine
    logging.info("[ENGINE] LatencyArbEngine disponible")
except Exception as e:
    logging.warning(f"[ENGINE] LatencyArbEngine no disponible: {e}")

# Motor D — CANCELADO 2026-04-23 por usuario (no ejecutaba live, solo logueaba paper sin track)
_motor_d_cls = None
# try:
#     from engine.modules.motor_d_sniper import MotorDSniper
#     _motor_d_cls = MotorDSniper
#     logging.info("[ENGINE] MotorDSniper disponible (paper mode — triple oracle winner-side)")
# except Exception as e:
#     logging.warning(f"[ENGINE] MotorDSniper no disponible: {e}")

try:
    from engine.modules.tradfi_signal_engine import tradfi_engine as _tradfi_engine
    logging.info("[ENGINE] TradFiSignalEngine disponible (Gold24h+NQ+DXY)")
except Exception as e:
    logging.warning(f"[ENGINE] TradFiSignalEngine no disponible: {e}")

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

# MarketRegimeAgent — HMM 2 estados (Hamilton 1989 + Rabiner 1989)
# Detecta si BTC está en mean-reversion (Motor C activo) o trending (Motor D activo).
# Compartido como singleton global: cualquier módulo puede importarlo y consultar el régimen.
_regime_agent_cls = None
try:
    from engine.modules.market_regime_agent import MarketRegimeAgent
    _regime_agent_cls = MarketRegimeAgent
    logging.info("[ENGINE] MarketRegimeAgent disponible (HMM BTC regime gating)")
except Exception as e:
    logging.warning(f"[ENGINE] MarketRegimeAgent no disponible: {e}")


async def _safe_run(name: str, coro):
    """Wraps a coroutine para que un crash no derribe todo el engine."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logging.error(f"[ENGINE] {name} se cayó: {e}", exc_info=True)


async def main():
    auto_btc_only = os.environ.get("AUTO_BTC_ONLY", "false").lower() == "true"
    if CONFIG.dry_run:
        logging.critical("[DEMO_GUARD] AutoBTC is paper-only; no live client is created")
        client = None
    else:
        if not CONFIG.poly_private_key:
            raise RuntimeError(
                "live trading requires POLYMARKET_PRIVATE_KEY for the current Polymarket SDK; "
                "Builder and Relayer API keys are configured separately"
            )
        client = create_live_client(
            private_key=CONFIG.poly_private_key,
            wallet=CONFIG.poly_account_wallet_address or None,
            builder_key=CONFIG.poly_builder_api_key,
            builder_secret=CONFIG.poly_builder_api_secret,
            builder_passphrase=CONFIG.poly_builder_api_passphrase,
            relayer_key=CONFIG.relayer_api_key,
            relayer_address=CONFIG.relayer_api_key_address,
        )
        logging.info("[ENGINE] Official Polymarket unified SDK ready")

    await bus.connect()

    # Live bankroll: query real on-chain value (CLOB cash + positions) before
    # any module initializes. Static CONFIG.bankroll_usdc from .env is only a
    # fallback for when all remote sources are unreachable.
    if CONFIG.dry_run:
        bankroll_effective = CONFIG.bankroll_usdc
        logging.info(f"[ENGINE] Bankroll source=demo ${bankroll_effective:.2f}")
    else:
        live_snap = live_bankroll.refresh()
        bankroll_effective = live_snap.total
        logging.info(f"[ENGINE] Bankroll source={live_snap.source} {live_snap}")

    # ── Kill switches ─────────────────────────────────────────────────────────
    # Distribución wallet ~$200:
    #   AUTO_BTC  → $120 mínimo garantizado (TOTAL_BUDGET en auto_btc.py)
    #   Resto $80 → distribuido abajo entre todos los demás módulos
    #   KS = límite de pérdida diaria por módulo (independientes entre sí)
    if CONFIG.dry_run:
        from core.demo_guard import DemoKillSwitch
        kill_switch = DemoKillSwitch()
        logging.info("[DEMO_GUARD] DemoKillSwitch activo; no altera controles LIVE")
    else:
        kill_switch = KillSwitch()   # alias para copy_trader y módulos legacy
    ks_btc = ModuleKillSwitch(kill_switch, max_daily_loss=40.0, module_name="AUTO_BTC")  # v17: 25→40 (budget 140→200)
    ks_sol = ModuleKillSwitch(kill_switch, max_daily_loss=6.0,  module_name="AUTO_SOL")
    ks_xrp = ModuleKillSwitch(kill_switch, max_daily_loss=6.0,  module_name="AUTO_XRP")
    ks_eth = ModuleKillSwitch(kill_switch, max_daily_loss=6.0,  module_name="AUTO_ETH")

    # ── Budget Allocation (wallet ~$200) ─────────────────────────────────────────
    # ★ AUTO_BTC        $120 mínimo (TOTAL_BUDGET=120, 8×$15 max simultáneo) — PRIORIDAD 1
    # ── Resto $80 distribuido por edge probado: ───────────────────────────────────
    #   AUTO_STOCKS     $25  KS=$15/día (WR=92%, mejor edge después de BTC)
    #   LATENCY_ARB     $10  bankroll fijo (EV+$0.07/trade backtest 320K trades)
    #   AUTO_ETH        $10  KS=$6/día (BB+StochRSI, WR=53% backtest)
    #   AUTO_SOL        $10  KS=$6/día
    #   AUTO_XRP        $8   KS=$6/día
    #   AUTO_OIL        $5   KS=$3/día
    #   COPY_TRADER     $5.5 ($1×5 leaders + $0.5 swisstony)
    #   WEEKLY_CRYPTO   $3   bankroll fijo
    #   WHALE_DETECTOR  $5   budget separado
    #   Reserve/gas     $3.5 buffer para gas Polygon
    # Total no-BTC = $80 | Total = $200 ✓
    # ─────────────────────────────────────────────────────────────────────────────

    # SharedLogHub — single eth_subscribe for OrderFilled, shared by 3 consumers
    # CU OPTIMIZATION (2026-04-25): pasar leader wallets para filter server-side.
    # Reduce CU consumption ~99% (de ~200K events/día a ~50) en dRPC.
    log_hub = None
    if _shared_log_hub_cls is not None:
        try:
            from engine.modules.copy_trader import LEADERS as _LEADERS
            _leader_wallets = [L["wallet"] for L in _LEADERS if L.get("wallet")]
        except Exception:
            _leader_wallets = []
        log_hub = _shared_log_hub_cls(leader_wallets=_leader_wallets)
        logging.info(
            f"[ENGINE] SharedLogHub creado — server-side filter: "
            f"{len(_leader_wallets)} wallets"
        )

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
    # NOTE: ALL tasks wrapped in _safe_run so a single module crash can't bring
    # down the entire engine. A bare coroutine in asyncio.gather propagates its
    # exception to the gather and kills everything (root cause of 12:05 crash).
    tasks = [
        _safe_run("BlockMonitor", block_monitor.run()),
        # market_maker.run(),      # INACTIVO: sin pares configurados
        # haunter.run(),           # INACTIVO: señales RSI pero nunca ejecuta
        _safe_run("TgCommands", tg_commands.run()),
        _safe_run("WSBroadcaster", ws_broadcaster.run()),  # Dashboard WebSocket ws://0.0.0.0:8000/ws/stream
    ]
    if auto_btc_only:
        logging.info("[ENGINE] AUTO_BTC_ONLY=True — solo AutoBTC queda habilitado en LIVE")
    else:
        tasks.append(_safe_run("CopyTrader", copy_trader.run()))
    if not CONFIG.dry_run:
        tasks.append(_safe_run("LiveBankrollRefresh", live_bankroll.start_refresh_loop()))

    # MemoryAgent — DESACTIVADO (solo alimentaba haunter que está apagado)
    # Para reactivar: descomentar y descomentar haunter.run() en tasks
    # mem_agent = None
    # if _memory_agent_cls is not None: ...

    # WhaleDetector — DESACTIVADO 2026-04-23 por usuario (sin track rentable, ejecuta LIVE)
    # if _whale_detector_cls is not None:
    #     try:
    #         whale = _whale_detector_cls(client=client, kill_switch=kill_switch,
    #                                     log_hub=log_hub)
    #         tasks.append(_safe_run("WhaleDetector", whale.run()))
    #         logging.info("[ENGINE] WhaleDetector añadido al gather")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] WhaleDetector no pudo instanciar: {e}")

    # ArbScanner — DESACTIVADO: intra-platform YES+NO<1.0 nunca ocurre en práctica
    # 0 oportunidades encontradas en toda la historia de logs. Consumía 50 req/s
    # contra CLOB API compitiendo con módulos de trading reales. Re-evaluar en futuro.
    # if _arb_scanner_cls is not None:
    #     arb_scan = _arb_scanner_cls(client=client, kill_switch=kill_switch)
    #     tasks.append(_safe_run("ArbScanner", arb_scan.run()))

    # TradFiSignalEngine — DESACTIVADO 2026-04-23 (solo alimentaba LatencyArb que ya no corre)
    # if _tradfi_engine is not None:
    #     try:
    #         tasks.append(_safe_run("TradFiSignalEngine", _tradfi_engine.run()))
    #         logging.info("[ENGINE] TradFiSignalEngine añadido al gather (Gold24h Z=8.18)")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] TradFiSignalEngine no pudo iniciar: {e}")

    # LatencyArbEngine — DESACTIVADO 2026-04-23 por usuario (solo backtest EV+$0.07, sin track live)
    # if _latency_arb_cls is not None:
    #     try:
    #         lat_arb = _latency_arb_cls(client=client, bankroll=10.0,
    #                                     kill_switch=kill_switch)
    #         tasks.append(_safe_run("LatencyArbEngine", lat_arb.run()))
    #         logging.info("[ENGINE] LatencyArbEngine añadido al gather")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] LatencyArbEngine no pudo instanciar: {e}")

    # MarketRegimeAgent — DESACTIVADO 2026-04-23 (sin Motor C/D consumidor, es innecesario)
    # if _regime_agent_cls is not None:
    #     try:
    #         regime_agent = _regime_agent_cls()
    #         tasks.append(_safe_run("MarketRegimeAgent", regime_agent.run()))
    #         logging.info("[ENGINE] MarketRegimeAgent añadido al gather (HMM BTC 5m)")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] MarketRegimeAgent no pudo instanciar: {e}")

    # MotorDSniper — DESACTIVADO 2026-04-23 por usuario (cancela motor D de todo)
    # if _motor_d_cls is not None:
    #     try:
    #         motor_d = _motor_d_cls(clob_client=client, kill_switch=kill_switch)
    #         tasks.append(_safe_run("MotorDSniper", motor_d.run()))
    #         logging.info("[ENGINE] MotorDSniper añadido al gather (paper mode)")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] MotorDSniper no pudo instanciar: {e}")

    # TraderAnalyzer — DESACTIVADO 2026-04-23 por usuario (pasivo pero innecesario sin EliteCopy activo)
    # if _trader_analyzer_cls is not None:
    #     try:
    #         analyzer = _trader_analyzer_cls()
    #         tasks.append(_safe_run("TraderAnalyzer", analyzer.run()))
    #         logging.info("[ENGINE] TraderAnalyzer añadido al gather")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] TraderAnalyzer no pudo instanciar: {e}")

    # PatternTrader — PAPER 2026-04-24 (BACKTEST_MODE=True lockeado en módulo)
    # Se añade al gather solo para LOGEAR señales, NO ejecuta órdenes reales.
    # Acumula datos para análisis futuro de sus patterns detectados.
    if (not auto_btc_only) and _pattern_trader_cls is not None:
        pattern_trader = _pattern_trader_cls(client=client, kill_switch=kill_switch)
        tasks.append(_safe_run("PatternTrader", pattern_trader.run()))
        logging.info("[ENGINE] PatternTrader añadido [PAPER — BACKTEST_MODE=True]")

    # EliteCopyTrader — DESACTIVADO (2026-04-12)
    # Razón: 1W/1L en sesión real, $26 capital fragmentado en 20 wallets a $1.30c/u.
    # Slippage 49-52% constante: cuando detectamos la señal el precio ya se movió.
    # Capital reasignado a módulos con edge probado (GENGAR crypto_5m 90% WR).
    # Reactivar cuando tengamos señales on-chain pre-chain (chain_watcher lag <200ms).
    # if _elite_copy_trader_cls is not None:
    #     elite_ct = _elite_copy_trader_cls(client=client, bankroll=CONFIG.bankroll_usdc, kill_switch=kill_switch)
    #     tasks.append(_safe_run("EliteCopyTrader", elite_ct.run()))

    # BracketSniper — PAPER RESEARCH (política + deportes multi-outcome)
    # ──────────────────────────────────────────────────────────────────────────
    # Desactivado del gather principal. Cero trades reales. Cero budget.
    # Objetivo: acumular ≥50 bursts en mercados 3+ outcomes (elecciones, torneos)
    #           y calcular WR paper antes de activar en live.
    #
    # Por qué nunca disparó antes: MIN_OUTCOMES=5 → solo mercados con 5+ tokens.
    # Polymarket es 90% binary (YES/NO = 2 tokens). Fix: MIN_OUTCOMES=3 + filtro
    # por tipo (politics/sports multi-outcome únicamente).
    #
    # Reactivar cuando: ≥50 bursts documentados con WR simulado > 65%.
    # ──────────────────────────────────────────────────────────────────────────
    # if _bracket_sniper_cls is not None:
    #     try:
    #         bracket = _bracket_sniper_cls(client=client, kill_switch=kill_switch,
    #                                       log_hub=log_hub)
    #         tasks.append(_safe_run("BracketSniper", bracket.run()))
    #         logging.info("[ENGINE] BracketSniper añadido al gather (PAPER politics+sports)")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] BracketSniper no pudo instanciar: {e}")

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

    # AutoSOL — DESACTIVADO 2026-04-23 por usuario (solo AutoBTC+GENGAR; live -$4.94, 12 días sin señal)
    # if _auto_sol_cls is not None:
    #     try:
    #         auto_sol = _auto_sol_cls(client=client, kill_switch=ks_sol)
    #         tasks.append(_safe_run("AutoSOL", auto_sol.run()))
    #         logging.info("[ENGINE] AutoSOL añadido al gather [KS independiente $8/día]")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] AutoSOL no pudo instanciar: {e}")

    # AutoXRP — REACTIVADO 2026-04-23 (LIVE, budget $10) — 100% WR histórico (2W/0L decididos, +$8.36)
    if (not auto_btc_only) and _auto_xrp_cls is not None:
        try:
            auto_xrp = _auto_xrp_cls(client=client, kill_switch=ks_xrp)
            tasks.append(_safe_run("AutoXRP", auto_xrp.run()))
            logging.info("[ENGINE] AutoXRP añadido al gather [KS $6/día | LIVE | +$8.36 track]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoXRP no pudo instanciar: {e}")

    # AutoETH — DESACTIVADO 2026-04-23 por usuario (0 trades, sin flag paper propio)
    # if _auto_eth_cls is not None:
    #     try:
    #         auto_eth = _auto_eth_cls(client=client, kill_switch=ks_eth)
    #         tasks.append(_safe_run("AutoETH", auto_eth.run()))
    #         logging.info("[ENGINE] AutoETH añadido al gather [KS independiente $8/día]")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] AutoETH no pudo instanciar: {e}")

    # WeeklyCryptoTrader — REACTIVADO 2026-04-23 (LIVE, budget $5 de reserva) — min EV 7% filtro nativo
    if (not auto_btc_only) and _weekly_crypto_cls is not None:
        try:
            from engine.modules.weekly_crypto_trader import _WEEKLY_CRYPTO_PAPER_LOCKED as _wc_locked
            weekly = _weekly_crypto_cls(client=client, bankroll=5.0)
            tasks.append(_safe_run("WeeklyCryptoTrader", weekly.run()))
            _wc_mode = "PAPER MODE — _WEEKLY_CRYPTO_PAPER_LOCKED=True" if _wc_locked else "LIVE MODE"
            logging.info(f"[ENGINE] WeeklyCryptoTrader añadido [{_wc_mode}]")
        except Exception as e:
            logging.warning(f"[ENGINE] WeeklyCryptoTrader no pudo instanciar: {e}")

    # DailyBTC — REACTIVADO 2026-04-23 (LIVE, bankroll $10 de reserva) — DOWN signal Z=3.9 asymmetric edge
    if (not auto_btc_only) and _daily_btc_cls is not None:
        try:
            daily_btc = _daily_btc_cls(client=client, bankroll=10.0)
            tasks.append(_safe_run("DailyBTC", daily_btc.run()))
            logging.info("[ENGINE] DailyBTC añadido [LIVE bankroll=$10]")
        except Exception as e:
            logging.warning(f"[ENGINE] DailyBTC no disponible: {e}")

    # AutoBlueprint — native strategy PAPER ONLY (extraído de gengar_top4 pattern)
    # _BLUEPRINT_PAPER_LOCKED=True hardcoded. Solo loguea signals, no ejecuta.
    if (not auto_btc_only) and _auto_blueprint_cls is not None:
        try:
            auto_blueprint = _auto_blueprint_cls()
            tasks.append(_safe_run("AutoBlueprint", auto_blueprint.run()))
            logging.info("[ENGINE] AutoBlueprint añadido [PAPER_LOCKED=True]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoBlueprint no pudo instanciar: {e}")

    # SharedLogHub — ACTIVO: single WSS for OrderFilled → ChainWatcher + Whale + Bracket
    # FIX 0a (apply_engine_fixes.py): removed handler_count check (race condition).
    # Hub waits for handlers internally now.
    if (not auto_btc_only) and log_hub is not None:
        tasks.append(_safe_run("SharedLogHub", log_hub.run()))
        logging.info(
            "[ENGINE] SharedLogHub añadido al gather (handlers se registran async)"
        )

    # AutoStocks — REACTIVADO 2026-04-24 (PAPER ONLY)
    # yfinance 1.3.0 verified working. STOCKS_LOG_ONLY=True en auto_stocks.py:185
    # garantiza que NO opera real. Backtest 15d 2026-04: 134 señales, WR 92.5%,
    # +$363 PnL simulado (ROI 54%) — edge valido, activar para data collection.
    ks_stocks = ModuleKillSwitch(kill_switch, max_daily_loss=25.0, module_name="AUTO_STOCKS")
    if (not auto_btc_only) and _auto_stocks_cls is not None:
        try:
            auto_stocks = _auto_stocks_cls(client=client, kill_switch=ks_stocks)
            tasks.append(_safe_run("AutoStocks", auto_stocks.run()))
            logging.info("[ENGINE] AutoStocks añadido [PAPER MODE — STOCKS_LOG_ONLY=True]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoStocks no pudo instanciar: {e}")

    # AutoOil — REACTIVADO 2026-04-23 (PAPER ONLY) — usuario pidió probar con yfinance OK
    # _PAPER_LOCKED=True en auto_oil.py:100 garantiza que NO opera real
    ks_oil = ModuleKillSwitch(kill_switch, max_daily_loss=15.0, module_name="AUTO_OIL")
    if (not auto_btc_only) and _auto_oil_cls is not None:
        try:
            auto_oil = _auto_oil_cls(client=client, kill_switch=ks_oil)
            tasks.append(_safe_run("AutoOil", auto_oil.run()))
            logging.info("[ENGINE] AutoOil añadido [PAPER MODE — _PAPER_LOCKED=True]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoOil no pudo instanciar: {e}")

    # AutoGold — REACTIVADO 2026-04-23 (PAPER ONLY) — usuario pidió probar con yfinance OK
    # _PAPER_LOCKED=True en auto_gold.py:97 garantiza que NO opera real
    ks_gold = ModuleKillSwitch(kill_switch, max_daily_loss=5.0, module_name="AUTO_GOLD")
    if (not auto_btc_only) and _auto_gold_cls is not None:
        try:
            auto_gold = _auto_gold_cls(client=client, kill_switch=ks_gold)
            tasks.append(_safe_run("AutoGold", auto_gold.run()))
            logging.info("[ENGINE] AutoGold añadido [PAPER MODE — _PAPER_LOCKED=True]")
        except Exception as e:
            logging.warning(f"[ENGINE] AutoGold no pudo instanciar: {e}")

    # VaticSniper — ACTIVO (BACKTEST_MODE=True): arb de apertura de ventana
    # Usa Vatic WebSocket para obtener precio Chainlink EXACTO al instante en que
    # abre cada ventana 5-min/15-min. Compara vs Binance live → si gap > 0.12%
    # y CLOB no actualizó → compra el token correcto en <8s.
    # Ventaja clave: Chainlink exacto (no proxy Binance) + token IDs pre-cacheados
    # (sin búsqueda Gamma de 200-500ms). BACKTEST_MODE=True → SIM logs, sin trades reales.
    # VaticSniper — DESACTIVADO 2026-04-23 por usuario (0 trades, nunca salió de backtest)
    # ks_vatic = ModuleKillSwitch(kill_switch, max_daily_loss=5.0, module_name="VATIC")
    # if _vatic_sniper_cls is not None:
    #     try:
    #         vatic = _vatic_sniper_cls(client=client, kill_switch=ks_vatic)
    #         tasks.append(_safe_run("VaticSniper", vatic.run()))
    #         logging.info("[ENGINE] VaticSniper añadido al gather [BACKTEST $15 | Vatic WSS]")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] VaticSniper no pudo instanciar: {e}")

    # AdaptiveEngine — ACTIVO: lee journal.jsonl cada 10min y ajusta kelly fractions
    if not auto_btc_only:
        try:
            from engine.modules.adaptive_engine import get_adaptive_engine
            adaptive = get_adaptive_engine()
            tasks.append(_safe_run("AdaptiveEngine", adaptive.run()))
            logging.info("[ENGINE] AdaptiveEngine añadido al gather")
        except Exception as e:
            logging.warning(f"[ENGINE] AdaptiveEngine no disponible: {e}")

    # SmartRedeemer — ACTIVO: batch-redeem posiciones ganadoras cuando hay 2+ en cola
    if CONFIG.dry_run:
        logging.info("[ENGINE] SmartRedeemer desactivado por DEMO_GUARD")
    elif auto_btc_only:
        logging.info("[ENGINE] SmartRedeemer desactivado por AUTO_BTC_ONLY")
    else:
        try:
            from engine.modules.smart_redeemer import SmartRedeemer
            smart_redeemer = SmartRedeemer()
            tasks.append(_safe_run("SmartRedeemer", smart_redeemer.run()))
            logging.info("[ENGINE] SmartRedeemer añadido al gather [min_batch=2, poll=5min]")
        except Exception as e:
            logging.warning(f"[ENGINE] SmartRedeemer no disponible: {e}")

    # MilestoneAlerter — corre tools/lucky_milestone_alert.py cada 10 min
    # Alerta Telegram cuando Lucky (o cualquier leader) alcance N=10, 20, 30, 50, 100
    # Flags persistidos en logs/alerts/ — no re-alerta al mismo milestone
    if not auto_btc_only:
        async def _milestone_loop():
            import subprocess, os as _os
            py_exe = sys.executable
            script = _os.path.join(_os.path.dirname(__file__), "..", "tools", "lucky_milestone_alert.py")
            script = _os.path.abspath(script)
            await asyncio.sleep(300)   # delay 5 min al arrancar (evitar alert on startup)
            while True:
                try:
                    proc = await asyncio.create_subprocess_exec(
                        py_exe, script,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    stdout, stderr = await proc.communicate()
                    out = stdout.decode(errors='replace').strip()
                    if out and "milestone alcanzado" in out.lower():
                        logging.info(f"[MILESTONE] {out.splitlines()[0]}")
                except Exception as _e:
                    logging.debug(f"[MILESTONE] alerter error: {_e}")
                await asyncio.sleep(600)  # cada 10 min
        tasks.append(_safe_run("MilestoneAlerter", _milestone_loop()))
        logging.info("[ENGINE] MilestoneAlerter añadido [check cada 10min → Telegram]")

    # WCBrain — PAUSADO 2026-04-15 (reactivar en Junio cuando empiece WC2026)
    # Microservicio de 5 capas: fetcher→scout→tracker→brain→signal_gen
    # Budget propio $15, cooldown 1h por mercado, señales via Redis WC_SIGNAL
    # if _wc_brain_cls is not None:
    #     try:
    #         wc_brain = _wc_brain_cls(event_bus=bus)
    #         tg_commands.TG_STATE["wc_brain"] = wc_brain
    #         tasks.append(_safe_run("WCBrain", wc_brain.run()))
    #         logging.info("[ENGINE] WCBrain añadido al gather [WC2026+Copa+NBA | $15 budget]")
    #     except Exception as e:
    #         logging.warning(f"[ENGINE] WCBrain no pudo instanciar: {e}")

    await asyncio.gather(*tasks)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("[ENGINE] Stopped by user (KeyboardInterrupt)")
    except Exception as _fatal:
        logging.critical(f"[ENGINE] FATAL CRASH: {_fatal}", exc_info=True)
        sys.exit(1)
