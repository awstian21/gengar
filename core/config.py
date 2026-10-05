import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

def _require(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if not val:
        raise EnvironmentError(f"[CONFIG] Falta la variable: {key} en .env")
    return val

def _optional(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()

@dataclass(frozen=True)
class BotConfig:
    poly_api_key:        str
    poly_api_secret:     str
    poly_api_passphrase: str
    poly_private_key:    str
    poly_funder_address: str
    poly_account_wallet_address: str
    poly_pilot_deposit_wallet_address: str
    relayer_api_key:     str
    relayer_api_key_address: str
    poly_builder_api_key: str
    poly_builder_api_secret: str
    poly_builder_api_passphrase: str
    jev_api_key:         str
    poly_signature_type: int
    polygon_rpc_url:     str
    telegram_token:      str
    telegram_chat_id:    str
    bankroll_usdc:       float
    kelly_fraction:      float
    max_daily_loss_usdc: float
    dry_run:             bool
    haunter_budget_usdc: float

def load_config() -> BotConfig:
    relayer_api_key_address = _optional("RELAYER_API_KEY_ADDRESS")
    # The pilot signer is isolated from all legacy key names.  Never fall back
    # to a checked-in value or to an unrelated wallet.
    signer_private_key = _optional("POLYMARKET_PRIVATE_KEY")
    return BotConfig(
        poly_api_key        = _optional("POLY_API_KEY"),
        poly_api_secret     = _optional("POLY_API_SECRET"),
        poly_api_passphrase = _optional("POLY_API_PASSPHRASE"),
        poly_private_key    = signer_private_key,
        poly_funder_address = _optional("POLY_FUNDER_ADDRESS"),
        poly_account_wallet_address = _optional(
            "POLYMARKET_WALLET_ADDRESS",
            _optional("POLY_ACCOUNT_WALLET_ADDRESS"),
        ),
        poly_pilot_deposit_wallet_address = _optional("POLYMARKET_PILOT_DEPOSIT_WALLET_ADDRESS"),
        relayer_api_key     = _optional("RELAYER_API_KEY"),
        relayer_api_key_address = relayer_api_key_address,
        poly_builder_api_key = _optional("POLY_BUILDER_API_KEY"),
        poly_builder_api_secret = _optional("POLY_BUILDER_API_SECRET"),
        poly_builder_api_passphrase = _optional("POLY_BUILDER_API_PASSPHRASE"),
        jev_api_key         = _optional("JEV_API_KEY"),
        poly_signature_type = int(_optional("POLY_SIGNATURE_TYPE", "0")),
        polygon_rpc_url     = _optional("POLYGON_RPC_URL", "https://polygon-rpc.com"),
        telegram_token      = _require("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id    = _require("TELEGRAM_CHAT_ID"),
        bankroll_usdc       = float(_optional("BANKROLL_USDC", "50")),
        kelly_fraction      = float(_optional("KELLY_FRACTION", "0.25")),
        max_daily_loss_usdc = float(_optional("MAX_DAILY_LOSS_USDC", "10")),
        dry_run             = _optional("DRY_RUN", "true").lower() == "true",
        haunter_budget_usdc = float(_optional("HAUNTER_BUDGET_USDC", "5.0")),
    )

CONFIG = load_config()


def derive_polygon_wss(rpc_url: str = "") -> str:
    """
    Derive WebSocket URL from HTTP RPC URL.
    - Alchemy: soporta WSS gratis → retorna URL con key
    - Ankr:    HTTP OK pero WSS requiere plan premium → retorna "" (usa PublicNode)
    - Otros:   retorna "" (usa PublicNode)
    """
    url = rpc_url or CONFIG.polygon_rpc_url
    if "alchemy.com" in url:
        api_key = url.rstrip("/").split("/")[-1]
        return f"wss://polygon-mainnet.g.alchemy.com/v2/{api_key}"
    # Ankr requiere upgrade para WebSocket — se usa PublicNode como WSS primary
    # El HTTP de Ankr se sigue usando para REST (rápido y gratis)
    return ""
