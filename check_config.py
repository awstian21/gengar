from dotenv import load_dotenv
load_dotenv()
from core.config import CONFIG

print("CONFIG OK")
print(f"  Bankroll:  ${CONFIG.bankroll_usdc}")
print(f"  DRY_RUN:   {CONFIG.dry_run}")
print(f"  API_KEY:   {CONFIG.poly_api_key[:8]}...")
print(f"  TG_TOKEN:  {CONFIG.telegram_token[:10]}...")
print(f"  TG_CHAT:   {CONFIG.telegram_chat_id}")
print(f"  PRIV_KEY:  {CONFIG.poly_private_key[:6]}...")
print("Todo OK — listo para arrancar")
