"""
analyze_traders.py — Runner standalone del Trader Analyzer.

Uso:
    python analyze_traders.py                    # escaneo unico
    python analyze_traders.py --min-wr 0.85      # win rate minimo
    python analyze_traders.py --min-trades 50    # trades minimos
    python analyze_traders.py --top 30           # mostrar top N
    python analyze_traders.py --output out.json  # exportar JSON
    python analyze_traders.py --loop             # modo continuo cada hora

No requiere credenciales — solo lee datos publicos de Polymarket.
"""
import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path

# Fix encoding para Windows (cp1252 no soporta todos los chars)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).parent))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)


async def run_analysis(args):
    import aiohttp
    import engine.modules.trader_analyzer as _mod
    from engine.modules.trader_analyzer import TraderAnalyzer

    # Override de criterios si se pasan por CLI
    if args.min_wr is not None:
        _mod.MIN_WIN_RATE = args.min_wr
    if args.min_trades is not None:
        _mod.MIN_TRADES = args.min_trades

    analyzer = TraderAnalyzer()

    logging.info(
        f"Criterios: win_rate > {_mod.MIN_WIN_RATE:.0%} | "
        f"trades > {_mod.MIN_TRADES}"
    )

    async with aiohttp.ClientSession(
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=aiohttp.ClientTimeout(total=30),
    ) as session:
        analyzer._session = session
        report = await analyzer.scan()

    # ── Mostrar resultados ─────────────────────────────────────────────────
    sep = "-" * 72
    top_n = report.traders[:args.top]

    print(f"\n{sep}")
    print(f"  TRADERS ELITE POLYMARKET")
    print(f"  Win Rate > {_mod.MIN_WIN_RATE:.0%}  |  Trades > {_mod.MIN_TRADES}")
    print(sep)
    print(
        f"  Escaneados : {report.scanned:,}\n"
        f"  Elite      : {report.elite}\n"
        f"  Generado   : {time.strftime('%Y-%m-%d %H:%M:%S')}"
    )
    print(sep)

    if not report.traders:
        print("\n  [!] Ningún trader cumple los criterios con los datos actuales.")
        print(f"      Intenta reducir --min-wr o --min-trades.\n")
    else:
        for rank, t in enumerate(top_n, 1):
            name_disp = (t.name or t.address[:14] + "...").ljust(22)
            print(f"\n  #{rank:<3} {name_disp}")
            print(f"       Wallet   : {t.address}")
            print(f"       Win Rate : {t.win_rate:.2%}  (streak max: {t.win_streak_max})")
            print(f"       Closed   : {t.trade_count:,} operaciones resueltas")
            print(f"       PnL net  : ${t.total_pnl:+,.2f} USDC")
            print(f"       Volumen  : ${t.volume:,.0f} USDC  |  Avg: ${t.avg_trade_usdc:.2f}")
            print(f"       Abiertas : {t.open_positions}  |  Cartera: ${t.portfolio_value:,.2f}")
            print(f"       Activo   : hace {t.last_active_h}")
            if t.favorite_assets:
                print(f"       Top mkts : {' | '.join(t.favorite_assets[:3])}")

    print(f"\n{sep}\n")

    # ── Export JSON ────────────────────────────────────────────────────────
    if args.output:
        data = []
        for t in report.traders:
            data.append({
                "rank":            report.traders.index(t) + 1,
                "address":         t.address,
                "name":            t.name,
                "win_rate":        round(t.win_rate, 4),
                "trade_count":     t.trade_count,
                "total_pnl":       t.total_pnl,
                "volume":          t.volume,
                "avg_trade_usdc":  t.avg_trade_usdc,
                "open_positions":  t.open_positions,
                "portfolio_value": t.portfolio_value,
                "win_streak_max":  t.win_streak_max,
                "last_active_h":   t.last_active_h,
                "favorite_markets":t.favorite_assets,
            })
        out = Path(args.output)
        out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        logging.info(f"Exportado -> {out.resolve()} ({len(data)} traders)")

    # ── Actualizar LEADERS si se pidio ────────────────────────────────────
    if args.update_leaders and report.traders:
        _update_leaders(report.traders[:5])

    return report


def _update_leaders(elite: list):
    """
    Sobreescribe el bloque LEADERS en copy_trader.py con los top traders elite.
    """
    import re
    copy_trader = Path(__file__).parent / "engine" / "modules" / "copy_trader.py"
    if not copy_trader.exists():
        logging.warning("copy_trader.py no encontrado")
        return

    entries = []
    for t in elite:
        name = (t.name or t.address[:8]).replace('"', "").replace("'", "")
        entries.append(
            f'    {{\n'
            f'        "name":        "{name}",\n'
            f'        "wallet":      "{t.address}",\n'
            f'        "budget_usdc": 10.0,'
            f'  # wr={t.win_rate:.1%} pnl=${t.total_pnl:.0f}\n'
            f'    }},'
        )

    new_block = "LEADERS = [\n" + "\n".join(entries) + "\n]\n"
    text = copy_trader.read_text(encoding="utf-8")
    updated = re.sub(r"LEADERS\s*=\s*\[.*?\]\n", new_block, text, flags=re.DOTALL)

    if updated == text:
        logging.warning("No se pudo reemplazar LEADERS en copy_trader.py")
        return

    copy_trader.write_text(updated, encoding="utf-8")
    logging.info(f"LEADERS actualizado con {len(elite)} traders elite")


async def loop_analysis(args):
    interval = args.interval
    while True:
        try:
            await run_analysis(args)
        except Exception as e:
            logging.error(f"Error en ciclo: {e}")
        logging.info(f"Proximo analisis en {interval // 60} minutos...")
        await asyncio.sleep(interval)


def main():
    p = argparse.ArgumentParser(
        description="Analiza traders elite de Polymarket (>90%% win rate, >100 trades)"
    )
    p.add_argument("--min-wr",       type=float, default=None,   metavar="F",
                   help="Win rate minimo (ej: 0.90). Default: 0.90")
    p.add_argument("--min-trades",   type=int,   default=None,   metavar="N",
                   help="Closed positions minimas. Default: 100")
    p.add_argument("--top",          type=int,   default=20,     metavar="N",
                   help="Mostrar top N en consola. Default: 20")
    p.add_argument("--output",       type=str,   default=None,   metavar="FILE",
                   help="Exportar JSON (ej: elite_traders.json)")
    p.add_argument("--loop",         action="store_true",
                   help="Modo continuo, re-escanear periodicamente")
    p.add_argument("--interval",     type=int,   default=3600,   metavar="S",
                   help="Intervalo en segundos para --loop. Default: 3600")
    p.add_argument("--update-leaders", action="store_true",
                   help="Actualiza LEADERS en copy_trader.py con top 5")

    args = p.parse_args()

    if args.loop:
        asyncio.run(loop_analysis(args))
    else:
        asyncio.run(run_analysis(args))


if __name__ == "__main__":
    main()
