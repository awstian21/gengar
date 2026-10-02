"""
Launcher standalone para Motor D v2 (Predictive Sniper) — PAPER MODE.

Estrategia v2 (2026-04-17):
  - Ventana temprana T-270..T-180s (3-4.5 min de runway)
  - Consensus Binance + Pyth sobre dirección
  - Gap >= 0.10% entre spot y strike
  - Dip-wait: >= 3 observations + ask en dip del mínimo visto
  - Rango ask $0.20-$0.60 (entrada dip del winning side)
  - EV >= +$0.10 estimado
  - Solo BTC, SOL, XRP

Paper mode valida señales antes de arriesgar capital.
Live placement se implementará tras ver paper con WR > 55% sostenido.
"""
import os
import sys
import runpy
import asyncio
import logging
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Load .env (mismo patrón que Motor C live)
env_path = ROOT / ".env"
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip(); v = v.strip().strip("'\"")
        if k and k not in os.environ:
            os.environ[k] = v

# ── Motor D v2 PAPER config ────────────────────────────────────────────────
os.environ["MOTOR_D_LIVE"]           = "false"        # paper mode (NO real orders)
os.environ["MOTOR_D_BUDGET"]         = "20.00"
os.environ["MOTOR_D_STAKE"]          = "2.00"
os.environ["MOTOR_D_MAX_CONCURRENT"] = "6"
# Ventana TEMPRANA — user directive "entrar al inicio" (2026-04-17)
os.environ["MOTOR_D_WINDOW_MIN"]     = "180"   # T-180s (3m runway)
os.environ["MOTOR_D_WINDOW_MAX"]     = "270"   # T-270s (30s post-apertura)
os.environ["MOTOR_D_MIN_GAP_PCT"]    = "0.0010"   # 0.10% gap mínimo
os.environ["MOTOR_D_MAX_ASK"]        = "0.60"     # EV +0.25 a 70% WR
os.environ["MOTOR_D_MIN_ASK"]        = "0.20"     # catch strong dips
os.environ["MOTOR_D_MIN_EV"]         = "0.10"     # reject sub-dime EV
# Dip-wait
os.environ["MOTOR_D_DIP_N"]          = "3"        # ≥3 observations antes de entrar
os.environ["MOTOR_D_DIP_TOL"]        = "0.015"    # ask ≤ min_seen + $0.015
os.environ["MOTOR_D_OBS_WIN"]        = "30"       # ventana observación 30s
# Asset filter (user directive: BTC, SOL, XRP)
os.environ["MOTOR_D_ASSETS"]         = "BTC,SOL,XRP"
os.environ["MOTOR_D_DD_HALT"]        = "5.00"

# Logging standalone
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "motor_d_v2_paper.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("MOTOR_D_LAUNCHER")
log.info("=" * 70)
log.info("MOTOR D v2 PAPER LAUNCHER — dip-wait + early window")
log.info(f"  assets: {os.environ['MOTOR_D_ASSETS']}")
log.info(f"  window: T-{os.environ['MOTOR_D_WINDOW_MAX']}s..T-{os.environ['MOTOR_D_WINDOW_MIN']}s")
log.info(f"  ask range: ${os.environ['MOTOR_D_MIN_ASK']}..${os.environ['MOTOR_D_MAX_ASK']}")
log.info(f"  min gap: {float(os.environ['MOTOR_D_MIN_GAP_PCT'])*100:.2f}%")
log.info(f"  dip-wait: {os.environ['MOTOR_D_DIP_N']} obs, tol=${os.environ['MOTOR_D_DIP_TOL']}")
log.info(f"  budget: ${os.environ['MOTOR_D_BUDGET']} | stake: ${os.environ['MOTOR_D_STAKE']}")
log.info("=" * 70)

from engine.modules.motor_d_sniper import MotorDSniper

async def main():
    motor = MotorDSniper(clob_client=None, kill_switch=None)
    await motor.run()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("[MOTOR_D_LAUNCHER] shutdown via Ctrl+C")
