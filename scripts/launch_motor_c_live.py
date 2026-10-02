"""
Launcher for Motor C Whipsaw — DISABLED 2026-04-19.

DO NOT RUN THIS SCRIPT. Motor C caused -$90+ in unauthorized live trades.
This launcher is permanently disabled. Even if you remove this guard,
motor_c_whipsaw.py has LIVE_MODE = False hardcoded.
"""
import sys
print("[LAUNCH] Motor C is permanently disabled. Exiting.", file=sys.stderr)
sys.exit(1)

# === ALL CODE BELOW IS UNREACHABLE — kept for reference only ===
import os
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env_path = ROOT / ".env"
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip("'\"")
        if k and k not in os.environ:
            os.environ[k] = v
    if "PK" not in os.environ and "POLY_PRIVATE_KEY" in os.environ:
        os.environ["PK"] = os.environ["POLY_PRIVATE_KEY"]
    print(f"[LAUNCHER] .env loaded, PK={'set' if 'PK' in os.environ else 'MISSING'}")

# Motor C LIVE config — conservative start
# NOTE: CLOB minimum size per order = 5 tokens. At ask=$0.10 → stake must be ≥ $0.50.
# Motor C upgrade: after +$51.64 profit today with 2 trades at 25x-33x.
# Scale up to $25 budget + max 15 concurrent. Focus on entry < $0.05 (33x potential).
os.environ["MOTOR_C_LIVE"]            = "true"
# v19 (2026-04-17): data 64 trades → 50% WR, avg_win=$1.51, avg_loss=$0.91, ratio 1.66x
# Hold-logic activa (v18) debería subir avg_win — esperamos +30 trades antes de subir stake.
# Mientras, damos más runway: DD_HALT 3→6 evita halts prematuros en streaks normales.
# v21 (2026-04-17): reversal confirmation filter + fear tax reduction
# Problema detectado: 6% WR, 21 posiciones abiertas simultáneamente → fear tax brutal.
# Fix: filtro AutoBTC-style (RSI+BB+StochRSI 2-of-3) antes de entrar.
# Reduce entradas ~60%, sube WR estimado de 6% → 12-15%.
# MAX_CONCURRENT 18→6: máximo 6 posiciones abiertas (reduce fear tax).
os.environ["MOTOR_C_BUDGET"]          = "15.00"  # 30→15 (menos capital en lotería hasta validar)
os.environ["MOTOR_C_STAKE"]           = "1.00"   # mantener
os.environ["MOTOR_C_MAX_CONCURRENT"]  = "6"      # 18→6 FEAR TAX REDUCTION
os.environ["MOTOR_C_DD_HALT"]         = "5.00"   # 6→5
os.environ["MOTOR_C_MAX_PER_TRADE"]   = "1.00"   # HARD CAP
os.environ["MOTOR_C_REVERSAL_FILTER"] = "true"   # v21: AutoBTC-style confirmation ON

# ── Entry window — DATA-DRIVEN v21 (2026-04-17 journal analysis, 494 trades) ────
# Bucket analysis resultado:
#   T-300..T-250: n=68  WR= 0.0%  EV=-1.00  ← BLOQUEADO (mercado no polarizado)
#   T-250..T-200: n=81  WR= 0.0%  EV=-1.00  ← BLOQUEADO (sin señal aún)
#   T-200..T-150: n=173 WR=18.5%  EV=+2.17  ← SWEET SPOT (mayor muestra positiva)
#   T-150..T-100: n=156 WR=12.8%  EV=+1.36  ← BUENO
#   T-100..T-50:  n=13  WR=46.2%  EV=+15.22 ← JACKPOT (avg $0.029, sample pequeño)
# Conclusión: NO entrar antes de T-200s. Extender hasta T-55s para capturar jackpot.
os.environ["MOTOR_C_WIN_START"]       = "200"    # start: T-200s (sweet spot begins)
os.environ["MOTOR_C_WIN_END"]         = "55"     # end: T-55s (capture jackpot bucket)

# ── Entry price range — precio + opp filtro ───────────────────────────────────
# $0.01-$0.04: cubre T-200..T-50 donde cheap side está a $0.01-$0.05
os.environ["MOTOR_C_ASK_MIN"]         = "0.01"
os.environ["MOTOR_C_ASK_MAX"]         = "0.04"   # max $0.04 (sweet spot ROI)
os.environ["MOTOR_C_OPP_MIN"]         = "0.95"   # lado caro ≥ $0.95 (confirmación fuerte)

# ── Side filter ───────────────────────────────────────────────────────────────
os.environ["MOTOR_C_YES_ONLY"]        = "true"   # YES only (NO side históricamente 0% WR)

# ── Asset weights — BTC/SOL/XRP únicamente ────────────────────────────────────
os.environ["MOTOR_C_ASSET_WEIGHTS"]   = "BTC:1.0,SOL:1.0,XRP:1.0,BNB:0.0,DOGE:0.0,ETH:0.0"

sys.path.insert(0, str(ROOT))
runpy.run_path(
    str(ROOT / "scripts" / "motor_c_whipsaw.py"),
    run_name="__main__",
)
