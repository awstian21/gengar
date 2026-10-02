"""
Verifica que todos los modulos en PAPER MODE esten hardcoded (no dependan de env vars).

Lo que se haya marcado como PAPER en codigo, NUNCA debe poder activarse via env var.
Este script lee el codigo fuente y muestra el estado real.

Uso: python scripts/verify_paper_lock.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Modulos con flag de modo (live/paper)
MODULES = {
    "Motor C (whipsaw crypto sniper)": {
        "file": "scripts/motor_c_whipsaw.py",
        "pattern": r"^LIVE_MODE\s*=\s*(.+?)(?:\s*#|$)",
        "expected": "False",
    },
    "Motor D (oracle sniper)": {
        "file": "engine/modules/motor_d_sniper.py",
        "pattern": r"^LIVE_MODE\s*=\s*(.+?)(?:\s*#|$)",
        "expected": "False",
    },
    "LSE (paper sniper)": {
        "file": "scripts/lse_paper_sniper.py",
        "pattern": r"^LIVE_MODE\s*=\s*(.+?)(?:\s*#|$)",
        "expected": "False",
    },
    "OPT-01 (auto_btc quiet market)": {
        "file": "engine/modules/auto_btc.py",
        "pattern": r"_OPT01_PAPER_LOCKED\s*=\s*(\w+)",
        "expected": "True",  # True = paper locked
    },
}

# Sports leaders en copy_trader
LEADERS_FILE = "engine/modules/copy_trader.py"
LEADERS_PATTERN = re.compile(r'"name":\s*"(rank\d+)".+?"paper":\s*(True|False)', re.S)


def check_module(name: str, cfg: dict) -> tuple[bool, str]:
    path = ROOT / cfg["file"]
    if not path.exists():
        return False, f"NO ENCONTRADO: {path}"
    text = path.read_text(encoding="utf-8")
    matches = re.findall(cfg["pattern"], text, re.M)
    if not matches:
        return False, f"flag no encontrado en {cfg['file']}"
    actual = matches[0].strip()
    if actual == cfg["expected"]:
        return True, f"OK: {actual}"
    return False, f"FAIL: encontrado={actual} esperado={cfg['expected']}"


def check_leaders():
    path = ROOT / LEADERS_FILE
    text = path.read_text(encoding="utf-8")
    leaders = LEADERS_PATTERN.findall(text)
    return leaders


def main():
    print("=" * 70)
    print("PAPER LOCK VERIFICATION")
    print("=" * 70)
    print()

    all_ok = True

    print("MODULOS HARDCODED:")
    for name, cfg in MODULES.items():
        ok, msg = check_module(name, cfg)
        symbol = "[OK]" if ok else "[FAIL]"
        print(f"  {symbol} {name:40s} {msg}")
        if not ok:
            all_ok = False
    print()

    print("SPORTS LEADERS (copy_trader):")
    leaders = check_leaders()
    paper_count = sum(1 for _, p in leaders if p == "True")
    live_count = sum(1 for _, p in leaders if p == "False")
    for name, paper_flag in leaders:
        symbol = "[PAPER]" if paper_flag == "True" else "[LIVE]"
        print(f"  {symbol:8s} {name}")
    print(f"  Total: {paper_count} en paper, {live_count} en live")
    print()

    print("=" * 70)
    if all_ok:
        print("[OK] TODOS LOS LOCKS DE PAPER ESTAN HARDCODED.")
        print("     Ningun env var puede activar live trading en estos modulos.")
    else:
        print("[FAIL] Hay locks rotos. Revisa los modulos marcados con FAIL.")
    print("=" * 70)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
