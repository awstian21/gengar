#!/usr/bin/env python3
"""
export_public.py — Genera una copia limpia del repo para compartir públicamente.

Copia todos los archivos trackeados por git a una carpeta destino,
reemplazando cualquier dato sensible (tokens, llaves, IDs) por placeholders.

Uso:
    python scripts/export_public.py                     # exporta a ./public_export/
    python scripts/export_public.py --out ../gengar-public
"""
import re
import sys
import shutil
import argparse
import subprocess
from pathlib import Path

# ── Configuración de reemplazos ────────────────────────────────────────────────
#
# Cada entrada es (patron_regex, reemplazo).
# El script aplica todos los patrones sobre cada línea de cada archivo de texto.

REPLACEMENTS = [
    # Telegram bot token  (formato: 123456789:AABBcc...)
    (r'\d{8,12}:AA[A-Za-z0-9_\-]{30,}',            'YOUR_TELEGRAM_BOT_TOKEN'),

    # Telegram chat ID (número de 9-10 dígitos standalone en asignación)
    (r'(TG_CHAT\s*=\s*)\d{7,12}',                   r'\g<1>YOUR_TELEGRAM_CHAT_ID'),

    # Polymarket / Ethereum private key (0x + 64 hex chars)
    (r'0x[a-fA-F0-9]{64}',                           '0xYOUR_PRIVATE_KEY_HERE'),

    # Polymarket API key (UUID format)
    (r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}',
                                                      'xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'),

    # Ngrok auth token
    (r'[a-zA-Z0-9]{20,}_[a-zA-Z0-9]{20,}',          'YOUR_NGROK_AUTH_TOKEN'),

    # Serveo / ngrok URLs con subdominios únicos
    (r'wss?://[a-z0-9\-]+\.serveousercontent\.com[^\s\'"]*',
                                                      'wss://YOUR_TUNNEL_URL/ws/stream'),
    (r'https?://[a-z0-9\-]+\.serveousercontent\.com[^\s\'"]*',
                                                      'https://YOUR_TUNNEL_URL'),
    (r'wss?://[a-z0-9\-]+\.ngrok-free\.dev[^\s\'"]*',
                                                      'wss://YOUR_TUNNEL_URL/ws/stream'),
    (r'https?://[a-z0-9\-]+\.ngrok-free\.dev[^\s\'"]*',
                                                      'https://YOUR_TUNNEL_URL'),

    # Polygon RPC URLs con clave incrustada
    (r'https://polygon[^\s\'"]*[a-zA-Z0-9]{20,}[^\s\'"]*',
                                                      'https://polygon-rpc.com'),

    # IP privadas del usuario (192.168.x.x / 10.x.x.x)
    (r'\b(?:192\.168|10\.\d+)\.\d+\.\d+\b',         'YOUR_LOCAL_IP'),
]

# Archivos/extensiones que se copian sin escanear (binarios, sonidos, imágenes)
BINARY_EXTENSIONS = {'.mp3', '.wav', '.png', '.jpg', '.jpeg', '.gif',
                     '.ico', '.woff', '.woff2', '.ttf', '.eot', '.lock'}

# ── Lógica principal ───────────────────────────────────────────────────────────

def get_tracked_files(root: Path) -> list[Path]:
    """Devuelve todos los archivos trackeados por git (relativos a root)."""
    result = subprocess.run(
        ['git', 'ls-files'],
        cwd=root, capture_output=True, text=True, check=True
    )
    return [root / line for line in result.stdout.splitlines() if line.strip()]


def sanitize_text(text: str) -> str:
    """Aplica todos los patrones de reemplazo sobre un bloque de texto."""
    for pattern, replacement in REPLACEMENTS:
        text = re.sub(pattern, replacement, text)
    return text


def export(src_root: Path, dst_root: Path) -> None:
    if dst_root.exists():
        shutil.rmtree(dst_root)
    dst_root.mkdir(parents=True)

    files = get_tracked_files(src_root)
    changed = []
    copied  = []

    for src_path in files:
        rel      = src_path.relative_to(src_root)
        dst_path = dst_root / rel
        dst_path.parent.mkdir(parents=True, exist_ok=True)

        # Binarios → copia directa
        if src_path.suffix.lower() in BINARY_EXTENSIONS:
            shutil.copy2(src_path, dst_path)
            copied.append(str(rel))
            continue

        # Texto → sanitizar
        try:
            text = src_path.read_text(encoding='utf-8', errors='replace')
        except Exception:
            shutil.copy2(src_path, dst_path)
            copied.append(str(rel))
            continue

        clean = sanitize_text(text)
        dst_path.write_text(clean, encoding='utf-8')

        if clean != text:
            changed.append(str(rel))
        else:
            copied.append(str(rel))

    # Crear .env.example en la raíz del export
    env_example = dst_root / '.env.example'
    env_example.write_text(
        "# Copia este archivo a .env y rellena tus valores\n"
        "POLY_API_KEY=your_polymarket_api_key\n"
        "POLY_API_SECRET=your_polymarket_api_secret\n"
        "POLY_API_PASSPHRASE=your_polymarket_passphrase\n"
        "POLY_PRIVATE_KEY=0xYOUR_PRIVATE_KEY\n"
        "POLYGON_RPC_URL=https://polygon-rpc.com\n"
        "TELEGRAM_BOT_TOKEN=your_telegram_bot_token\n"
        "TELEGRAM_CHAT_ID=your_telegram_chat_id\n"
        "BANKROLL_USDC=50\n"
        "KELLY_FRACTION=0.25\n"
        "MAX_DAILY_LOSS_USDC=10\n"
        "DRY_RUN=true\n"
        "HAUNTER_BUDGET_USDC=5.0\n"
        "\n"
        "# Dashboard tunnel (usa serveo, ngrok, cloudflare tunnel, etc.)\n"
        "# NEXT_PUBLIC_GENGAR_WS_URL=wss://your-tunnel-url/ws/stream\n",
        encoding='utf-8'
    )

    print(f"\nExport completado → {dst_root}")
    print(f"  {len(copied)} archivos copiados sin cambios")
    print(f"  {len(changed)} archivos sanitizados:")
    for f in changed:
        print(f"    ✓ {f}")
    print(f"  .env.example generado")


def main():
    parser = argparse.ArgumentParser(description='Exportar repo sin datos sensibles')
    parser.add_argument('--out', default='public_export',
                        help='Carpeta destino (default: ./public_export)')
    args = parser.parse_args()

    src_root = Path(__file__).parent.parent.resolve()
    dst_root = (src_root / args.out).resolve()

    print(f"Fuente:  {src_root}")
    print(f"Destino: {dst_root}")
    export(src_root, dst_root)


if __name__ == '__main__':
    main()
