"""
Envía el informe de sesión 2026-04-23 a los 2 destinatarios.

Uso:
    set GMAIL_USER=tu.correo@gmail.com
    set GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx   # App Password 16 chars (NO tu password normal)
    D:\\claude\\polybot\\venv\\Scripts\\python tools\\send_report_email.py

Para obtener App Password:
    https://myaccount.google.com/apppasswords
    (requiere 2FA activo en la cuenta Gmail)

Para SMTP con otro proveedor, editar SMTP_HOST / SMTP_PORT.
"""
import os
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

SMTP_HOST     = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT     = int(os.environ.get("SMTP_PORT", "587"))
GMAIL_USER    = os.environ.get("GMAIL_USER")
GMAIL_PASS    = os.environ.get("GMAIL_APP_PASSWORD")

RECIPIENTS = [
    "robertointech30@gmail.com",
    "awstian@gmail.com",
]

SUBJECT = "[Polybot] Informe de sesión 2026-04-23 — GENGAR filter + V2 migration + Stacy wallets"
REPORT_PATH = Path(__file__).resolve().parent.parent / "reports" / "2026-04-23_informe_completo.md"


def _md_to_html(md: str) -> str:
    """Conversor markdown→HTML súper simple. No cubre tablas compleja; suficiente para el informe."""
    try:
        import markdown
        return markdown.markdown(md, extensions=["tables", "fenced_code"])
    except ImportError:
        # Fallback: pre en monospace
        escaped = (md.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        return f"<pre style='font-family:monospace;font-size:12px;'>{escaped}</pre>"


def main():
    if not GMAIL_USER or not GMAIL_PASS:
        print("ERROR: faltan GMAIL_USER o GMAIL_APP_PASSWORD en el entorno.", file=sys.stderr)
        print("Ver docstring del script para instrucciones.", file=sys.stderr)
        sys.exit(1)

    if not REPORT_PATH.exists():
        print(f"ERROR: no se encuentra el informe en {REPORT_PATH}", file=sys.stderr)
        sys.exit(1)

    md_content = REPORT_PATH.read_text(encoding="utf-8")
    html_content = _md_to_html(md_content)

    msg = MIMEMultipart("alternative")
    msg["From"]    = GMAIL_USER
    msg["To"]      = ", ".join(RECIPIENTS)
    msg["Subject"] = SUBJECT

    msg.attach(MIMEText(md_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    print(f"Conectando a {SMTP_HOST}:{SMTP_PORT} como {GMAIL_USER}...")
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(GMAIL_USER, GMAIL_PASS)
        server.sendmail(GMAIL_USER, RECIPIENTS, msg.as_string())
    print(f"✓ Email enviado a {len(RECIPIENTS)} destinatarios: {', '.join(RECIPIENTS)}")


if __name__ == "__main__":
    main()
