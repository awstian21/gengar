"""
list_strategies.py — Catalogo REAL de estrategias con estado y datos.

Basado en:
  - journal.jsonl  (trades ejecutados + PnL real)
  - engine.log     (actividad de cada modulo)
  - engine/main.py (comentarios del codigo sobre por que cada modulo
                    esta activo/desactivado)

Uso: python scripts/list_strategies.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# TIER 1 — GANADORES CONFIRMADOS (datos reales en journal)
# ---------------------------------------------------------------------------
TIER_1 = [
    {
        "name": "AUTO_BTC",
        "file": "engine/modules/auto_btc.py",
        "mode": "LIVE",
        "data": "WR 87.5% | +$2.48/trade | 36 logs operacionales",
        "desc": "Bracket sniper BTC con BB+RSI+Stoch 5m/15m. El motor mas rentable.",
    },
    {
        "name": "AUTO_ETH",
        "file": "engine/modules/auto_eth.py",
        "mode": "LIVE",
        "data": "Familia GENGAR: +$153.40 cumulativo | 38 logs",
        "desc": "Mismo motor que AUTO_BTC para ETH.",
    },
    {
        "name": "AUTO_SOL",
        "file": "engine/modules/auto_sol.py",
        "mode": "LIVE",
        "data": "Familia GENGAR | 38 logs operacionales",
        "desc": "Bracket sniper SOL. Parte del grupo GENGAR (+$153 total).",
    },
    {
        "name": "AUTO_XRP",
        "file": "engine/modules/auto_xrp.py",
        "mode": "LIVE",
        "data": "Familia GENGAR | 41 logs operacionales",
        "desc": "Bracket sniper XRP. Activo y genera trades.",
    },
    {
        "name": "SMART_REDEEMER",
        "file": "engine/modules/smart_redeemer.py",
        "mode": "LIVE (utility)",
        "data": "141 eventos de redencion automatica",
        "desc": "Cobra ganadoras automaticamente cada 60s.",
    },
]

# ---------------------------------------------------------------------------
# TIER 2 — WR ALTO EN BACKTEST (validar en vivo)
# ---------------------------------------------------------------------------
TIER_2 = [
    {
        "name": "AUTO_GOLD",
        "file": "engine/modules/auto_gold.py",
        "mode": "LIVE",
        "data": "WR=98.5% backtest Z=12** (n=200) | 7 logs | KS $5/dia",
        "desc": "GC=F intraday momentum. Reactivo a FOMC/CPI/NFP.",
    },
    {
        "name": "AUTO_OIL",
        "file": "engine/modules/auto_oil.py",
        "mode": "LIVE",
        "data": "WR=93.47% backtest Z=14** (n=352) | 7 logs | KS $15/dia",
        "desc": "WTI CL=F intraday momentum. EIA miercoles -> stake x70%.",
    },
    {
        "name": "AUTO_STOCKS",
        "file": "engine/modules/auto_stocks.py",
        "mode": "LIVE",
        "data": "WR=92-95% backtest Z=16-17** | 7 logs | KS $25/dia",
        "desc": "NVDA/TSLA/QQQ intraday. El mayor edge del sistema.",
    },
    {
        "name": "WEEKLY_CRYPTO",
        "file": "engine/modules/weekly_crypto_trader.py",
        "mode": "LIVE",
        "data": "+$0.40/trade estimado | 149 logs operacionales",
        "desc": "BTC/ETH/SOL weekly markets. OPT-03 regex fix aplicado.",
    },
    {
        "name": "DAILY_BTC",
        "file": "engine/modules/daily_btc.py",
        "mode": "LIVE",
        "data": "+$0.30/trade | 34 logs operacionales",
        "desc": "BTC daily price prediction (UP+DOWN signals).",
    },
]

# ---------------------------------------------------------------------------
# TIER 3 — GENERAN SENIALES / ACTIVOS PERO POCO VOLUMEN
# ---------------------------------------------------------------------------
TIER_3 = [
    {
        "name": "WHALE_DETECTOR",
        "file": "engine/modules/whale_detector.py",
        "mode": "LIVE",
        "data": "4660 eventos procesados (event hub)",
        "desc": "Detecta compras grandes (>$15 USDC) on-chain y las copia.",
    },
    {
        "name": "LATENCY_ARB",
        "file": "engine/modules/latency_arb.py",
        "mode": "LIVE",
        "data": "+$0.072/trade (validado 320k trades) | 29 logs",
        "desc": "Pyth SSE + Chainlink + TradFi macro boost. Arb CEX->oracle.",
    },
    {
        "name": "VATIC_SNIPER",
        "file": "engine/modules/vatic_sniper.py",
        "mode": "BACKTEST_MODE=True (sim)",
        "data": "556 logs | BACKTEST MODE activado, 0 trades reales",
        "desc": "Vatic WSS + Chainlink arb. Aun en simulacion.",
    },
    {
        "name": "PATTERN_TRADER",
        "file": "engine/modules/pattern_trader.py",
        "mode": "LIVE (activado 2026-04-15)",
        "data": "98 logs | trades reales: TBD",
        "desc": "Detecta patrones en mercados (fix date-range query aplicado).",
    },
    {
        "name": "ML_CRYPTO_PREDICTOR",
        "file": "engine/modules/ml_crypto_predictor.py",
        "mode": "LIVE",
        "data": "122 logs operacionales",
        "desc": "Modelo ML para predicciones crypto.",
    },
]

# ---------------------------------------------------------------------------
# TIER 4 — EN PAPER (validacion)
# ---------------------------------------------------------------------------
TIER_4 = [
    {
        "name": "COPY_TRADER (5 sports leaders)",
        "file": "engine/modules/copy_trader.py",
        "mode": "PAPER LOCKED",
        "data": "rank146/89/97/450/435 | paper: True en codigo",
        "desc": "Valida 10 dias, si WR>=65% editar paper:False.",
    },
    {
        "name": "MOTOR_D_SNIPER",
        "file": "engine/modules/motor_d_sniper.py",
        "mode": "PAPER LOCKED (hardcoded)",
        "data": "2 trades paper. EV sin confirmar.",
        "desc": "Triple oracle winner-side sniper.",
    },
]

# ---------------------------------------------------------------------------
# TIER 5 — AGENTES (no tradean, alimentan otros)
# ---------------------------------------------------------------------------
TIER_5 = [
    {
        "name": "MARKET_REGIME_AGENT",
        "file": "engine/modules/market_regime_agent.py",
        "mode": "LIVE",
        "data": "8 logs | HMM 2 estados",
        "desc": "Detecta trending vs mean-reversion en BTC 5m.",
    },
    {
        "name": "TRADER_ANALYZER",
        "file": "engine/modules/trader_analyzer.py",
        "mode": "LIVE",
        "data": "38 logs | escanea leaderboard cada 1h",
        "desc": "Detecta nuevos wallets con WR >= 60%.",
    },
    {
        "name": "ADAPTIVE_ENGINE",
        "file": "engine/modules/adaptive_engine.py",
        "mode": "LIVE",
        "data": "7 logs | ajusta kelly por WR reciente",
        "desc": "Lee journal cada 10min y re-calibra fracciones Kelly.",
    },
    {
        "name": "TRADFI_SIGNAL_ENGINE",
        "file": "engine/modules/tradfi_signal_engine.py",
        "mode": "LIVE",
        "data": "18 logs | Gold24h Z=8.18",
        "desc": "Gold24h + NQ+DXY 4h macro bias. Alimenta LATENCY_ARB.",
    },
    {
        "name": "TRADE_JOURNAL",
        "file": "engine/modules/trade_journal.py",
        "mode": "LIVE",
        "data": "1536 entries registrados",
        "desc": "Persiste cada trade. Base de datos de todas las estrategias.",
    },
]

# ---------------------------------------------------------------------------
# DESACTIVADOS — razones documentadas en el codigo
# ---------------------------------------------------------------------------
DISABLED = [
    {
        "name": "MOTOR_C (whipsaw)",
        "file": "scripts/motor_c_whipsaw.py",
        "reason": "PERDIO -$109 (100% loss rate). HARDCODED paper lock.",
    },
    {
        "name": "BRACKET_SNIPER",
        "file": "engine/modules/bracket_sniper.py",
        "reason": "0 trades reales. Polymarket es 90% binary, MIN_OUTCOMES=5 nunca dispara. Comentado en engine/main.py:471.",
    },
    {
        "name": "ARB_SCANNER",
        "file": "engine/modules/arb_scanner.py",
        "reason": "0 oportunidades YES+NO<1.0 en toda la historia. Consumia 50 req/s sin resultado. Comentado en main.py:392.",
    },
    {
        "name": "ELITE_COPY_TRADER",
        "file": "engine/modules/elite_copy_trader.py",
        "reason": "1W/1L en piloto. Slippage 49-52% (precio se mueve antes de detectar senial). Comentado en main.py:455.",
    },
    {
        "name": "BTC_COPY_TRADER",
        "file": "engine/modules/btc_copy_trader.py",
        "reason": "0 trades. Los 19 BTC whale wallets son bots de redencion (compran $0.95 antes del cierre). Comentado en main.py:484.",
    },
    {
        "name": "MARKET_MAKER",
        "file": "engine/modules/market_maker.py",
        "reason": "Sin pares configurados. Comentado en main.py:346.",
    },
    {
        "name": "HAUNTER",
        "file": "engine/modules/haunter/haunter.py",
        "reason": "Senales RSI pero nunca ejecuta trades. Comentado en main.py:348.",
    },
    {
        "name": "MEMORY_AGENT",
        "file": "engine/modules/memory_agent.py",
        "reason": "Solo alimentaba Haunter (desactivado). Comentado en main.py:374. Ademas: import falla en engine actual.",
    },
    {
        "name": "WC_BRAIN",
        "file": "engine/modules/wc/wc_brain.py",
        "reason": "Pausado hasta Junio 2026 (WC2026). Comentado en main.py:626.",
    },
    {
        "name": "LSE (paper sniper)",
        "file": "scripts/lse_paper_sniper.py",
        "reason": "Standalone, PAPER LOCKED hardcoded. Sin datos suficientes.",
    },
]


def print_tier(title: str, strats: list, color_symbol: str = "[OK]"):
    print(f"### {title}")
    print()
    for s in strats:
        print(f"  {color_symbol} {s['name']}")
        print(f"           Archivo: {s['file']}")
        print(f"           Modo:    {s['mode']}")
        print(f"           Datos:   {s['data']}")
        print(f"           Desc:    {s['desc']}")
        print()


def main():
    print("=" * 90)
    print("CATALOGO DE ESTRATEGIAS — priorizado por datos reales")
    print("=" * 90)
    print()

    print_tier("TIER 1 — GANADORES CONFIRMADOS (datos reales, correr YA)", TIER_1, "[LIVE]")
    print_tier("TIER 2 — WR ALTO EN BACKTEST (validar en vivo, budgets bajos)", TIER_2, "[LIVE]")
    print_tier("TIER 3 — GENERAN SENIALES (bajo volumen de trades)", TIER_3, "[LIVE]")
    print_tier("TIER 4 — EN PAPER (validacion 10 dias)", TIER_4, "[PAPER]")
    print_tier("TIER 5 — AGENTES INTELIGENCIA (no tradean, alimentan otros)", TIER_5, "[LIVE]")

    print("=" * 90)
    print("DESACTIVADOS — razones documentadas en codigo")
    print("=" * 90)
    print()
    for d in DISABLED:
        print(f"  [OFF] {d['name']}")
        print(f"        {d['file']}")
        print(f"        Razon: {d['reason']}")
        print()

    print("=" * 90)
    print("COMO ARRANCAR — lo que REALMENTE recomiendo")
    print("=" * 90)
    print()
    print("  # Arranca engine con TODOS los modulos activos (TIER 1-5 se cargan solos):")
    print("  python -X utf8 -u -m engine.main --env both")
    print()
    print("  # Motor B stinkbids (separado, en otra terminal):")
    print("  python -u scripts/motor_b_stinkbids.py")
    print()
    print("  # Verificar que los paper locks estan en su lugar:")
    print("  python scripts/verify_paper_lock.py")
    print()
    print("  # Cobrar ganadoras manualmente:")
    print("  python scripts/redeem_all_now.py")
    print()
    print("Lo que NO cargo el engine automaticamente (comentado en main.py):")
    print("  - Motor C, Bracket, Arb Scanner, Elite Copy, Btc Copy, Market Maker,")
    print("    Haunter, Memory Agent, WC Brain — todos desactivados por razones documentadas.")
    print()
    print("=" * 90)


if __name__ == "__main__":
    main()
