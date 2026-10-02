"""
Elite Copy Trader — replica trades de wallets elite cargadas desde elite_traders.json.

Diferencias clave vs copy_trader.py:
  - MAX $1.00 por trade (hard cap, nunca superable)
  - MAX $20 presupuesto total
  - Wallets cargados dinámicamente desde elite_traders.json (WR > 60%, no-crypto)
  - Budget por wallet = $20 / num_wallets, máximo $5 por wallet
  - Comparte TG_STATE y TradeJournal con el copy_trader principal
  - Log prefix: [GENGAR_ELITE]

Filtros idénticos a copy_trader.py:
  - Solo sports/politics (excluye crypto_5m, other)
  - Precio $0.40–$0.86
  - Max 1 posición de sports a la vez (max_per_type=1)
  - classify_market para clasificar tipo de mercado
  - Win rate filter: skip si WR del líder < 35% en ese tipo tras >= 5 trades
  - No averaging down: skip si ya hay posición en ese token
  - Portfolio guard: max 3 posiciones totales, max 1 por tipo
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import aiohttp
from eth_account import Account
from web3 import Web3
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType

from core.config import CONFIG
from core.event_bus import bus
from engine.modules.trade_journal import TradeJournal, JournalEntry, classify_market
from engine.modules.risk_manager import KillSwitch
from engine.modules.kelly_engine import (
    KellyParams, compute_kelly, estimate_p_fill, evaluate_arb,
    get_bayesian_p_win,
    get_range_win_prob,   # PARQUET_WIN_PROB v1
)
from engine.modules.gas_oracle import GasOracle
from engine.modules.chain_watcher import ChainWatcher
from engine.modules.tg_commands import TG_STATE, record_win, record_loss

# ── Contratos Polymarket en Polygon ───────────────────────────────────────────
_CTF_ADDR      = Web3.to_checksum_address("0x4D97DCd97eC945f40cF65F87097ACe5EA0476045")
_COLLATERAL    = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")
_NEG_RISK_ADDR = Web3.to_checksum_address("0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296")
_NEG_RISK_ABI  = [
    {
        "name": "redeemPositions", "type": "function",
        "inputs": [
            {"name": "_conditionId", "type": "bytes32"},
            {"name": "_amounts",     "type": "uint256[]"},
        ],
        "outputs": [], "stateMutability": "nonpayable",
    },
    {
        "name": "balanceOf", "type": "function",
        "inputs": [
            {"name": "_owner", "type": "address"},
            {"name": "_id",    "type": "uint256"},
        ],
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
    },
]
_CTF_ABI = [
    {
        "name": "redeemPositions", "type": "function",
        "inputs": [
            {"name": "collateralToken",    "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId",        "type": "bytes32"},
            {"name": "indexSets",          "type": "uint256[]"},
        ],
        "outputs": [], "stateMutability": "nonpayable",
    },
    {
        "name": "mergePositions", "type": "function",
        "inputs": [
            {"name": "collateralToken",    "type": "address"},
            {"name": "parentCollectionId", "type": "bytes32"},
            {"name": "conditionId",        "type": "bytes32"},
            {"name": "partition",          "type": "uint256[]"},
            {"name": "amount",             "type": "uint256"},
        ],
        "outputs": [], "stateMutability": "nonpayable",
    },
    {
        "name": "payoutDenominator", "type": "function",
        "inputs": [{"name": "conditionId", "type": "bytes32"}],
        "outputs": [{"type": "uint256"}], "stateMutability": "view",
    },
    {
        "name": "isApprovedForAll", "type": "function",
        "inputs": [{"name": "account", "type": "address"}, {"name": "operator", "type": "address"}],
        "outputs": [{"type": "bool"}], "stateMutability": "view",
    },
    {
        "name": "setApprovalForAll", "type": "function",
        "inputs": [{"name": "operator", "type": "address"}, {"name": "approved", "type": "bool"}],
        "outputs": [], "stateMutability": "nonpayable",
    },
]

WALLET = Account.from_key(CONFIG.poly_private_key).address

# ── Presupuesto ────────────────────────────────────────────────────────────────
# 20% of bankroll for elite copy, capped at $15, min $2
ELITE_TOTAL_BUDGET   = 26.00  # $1.30/wallet × 20 wallets
ELITE_MAX_PER_WALLET = 2.0    # max $2 per wallet
ELITE_MAX_TRADE_USDC = 1.50   # CAP per trade
ELITE_MAX_WALLETS    = 20     # top-20 → $10/20=$0.50 per wallet

# ── Parámetros de riesgo (idénticos a copy_trader.py excepto caps) ─────────────
RISK = {
    "min_price":          0.55,   # parquet 100M trades: 0.55-0.65 WR=72-78%, PnL/share=+0.15. 24 trades insuficientes para calibrar este rango.
    "max_price":          0.92,      # raised for O/U sports
    "max_slippage":       0.35,   # raised 0.25→0.35: sports intraday markets have high spreads
    "min_size":           5.0,
    "poll_s":             2,         # sincronizado con copy_trader principal
    "data_api":           "https://data-api.polymarket.com",
    "gamma_api":          "https://gamma-api.polymarket.com",
    "monitor_interval_s": 30,
    "kelly_max_fraction": 0.10,   # OPT-05: regression fix, cap=0.10 per CAPITAL_RULES invariant
    "stop_loss_fraction": 0.50,
}

# Fee rates por categoría (doc oficial Polymarket, april 2026)
# Formula real: fee = usdc × feeRate × (1-price)
_TAKER_FEES = {
    "crypto":      0.072,
    "sports":      0.030,
    "politics":    0.040,
    "finance":     0.040,
    "tech":        0.040,
    "mentions":    0.040,
    "geopolitics": 0.000,
    "economics":   0.050,
    "culture":     0.050,
    "weather":     0.050,
    "other":       0.050,
}

def _fee_rate(market_type: str) -> float:
    return _TAKER_FEES.get((market_type or "other").lower(), 0.050)
MIN_EV_USDC    = -0.001  # FIX 2026-04-07: lowered from 0.05 → allow slightly negative EV
                         # to start accumulating real trade data. At $1.00 hard cap per trade,
                         # even 0.05 was blocking fills at high-confidence price ranges.

# ── Reglas de cartera (espejo de copy_trader.py) ────────────────────────────────
_MAX_OPEN_POSITIONS = 8   # v6: alineado con copy_trader (era 3)
_MAX_OPEN_PER_TYPE  = 5   # v6: alineado con copy_trader (era 3)
_MAX_PER_LEADER     = 2   # v6: max 2 posiciones simultáneas por wallet elite
_DRAWDOWN_PAUSE_PCT = 0.15
_STOP_LOSS_BALANCE  = 5.0   # detener si balance elite < $5

# ── Detección de traders crypto-heavy / institucionales ───────────────────────
_CRYPTO_KEYWORDS = [
    "btc", "bitcoin", "eth", "sol", "crypto", "updown",
    "price-will", "price-on", "doge", "xrp", "matic",
    "bitcoin-up-or-down", "what-price-will", "bitcoin-price",
]

# Umbral: si avg_trade_usdc > $2000, el wallet mueve el mercado → no copiar
# Cuando un whale compra $50K en un mercado, el precio sube antes de que podamos entrar
_MAX_AVG_TRADE_USDC = 2000.0

def _is_crypto_heavy(entry: dict) -> bool:
    """True si la mayoría de mercados favoritos son de criptomonedas."""
    markets = entry.get("favorite_markets", [])
    if not markets:
        return False
    hits = sum(
        1 for m in markets
        if any(kw in m.lower() for kw in _CRYPTO_KEYWORDS)
    )
    return hits >= max(1, len(markets) // 2)

def _is_market_mover(entry: dict) -> bool:
    """True si el wallet opera con tamaños que mueven el mercado antes de que podamos copiar."""
    avg = float(entry.get("avg_trade_usdc", 0))
    return avg > _MAX_AVG_TRADE_USDC


def _load_elite_wallets(json_path: Path) -> list[dict]:
    """
    Carga elite_traders.json y filtra:
      - WR > 60%
      - No son traders principalmente crypto
    Retorna lista de dicts con shape compatible con LEADERS de copy_trader.py.
    """
    if not json_path.exists():
        logging.warning(f"[GENGAR_ELITE] {json_path} no encontrado — sin wallets elite")
        return []

    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as e:
        logging.error(f"[GENGAR_ELITE] Error leyendo {json_path}: {e}")
        return []

    if not isinstance(raw, list):
        logging.error(f"[GENGAR_ELITE] Formato inesperado en {json_path} (no es lista)")
        return []

    qualified: list[dict] = []
    skipped_crypto = skipped_whale = skipped_wr = 0
    for entry in raw:
        wr = float(entry.get("win_rate", 0))
        if wr <= 0.60:
            skipped_wr += 1
            continue
        if _is_crypto_heavy(entry):
            skipped_crypto += 1
            continue
        if _is_market_mover(entry):
            # Wallet mueve el mercado: cuando compra $50K, el precio sube antes de que copiemos
            skipped_whale += 1
            continue
        qualified.append(entry)

    logging.info(
        f"[GENGAR_ELITE] Filtros: {skipped_wr} WR<60% | {skipped_crypto} crypto | "
        f"{skipped_whale} market-movers (avg>${_MAX_AVG_TRADE_USDC:.0f}) | "
        f"{len(qualified)} calificados"
    )

    if not qualified:
        logging.warning("[GENGAR_ELITE] Ningún wallet califica — relajando filtro market-mover")
        # Fallback: permitir hasta $5K avg si no hay suficientes
        for entry in raw:
            wr = float(entry.get("win_rate", 0))
            if wr <= 0.60 or _is_crypto_heavy(entry):
                continue
            if float(entry.get("avg_trade_usdc", 0)) <= 5000:
                qualified.append(entry)
        if not qualified:
            return []

    # Limitar a top ELITE_MAX_WALLETS para que cada wallet reciba presupuesto útil.
    # El JSON ya viene ordenado por rank (mayor PNL = rank más bajo = mejor).
    # Con 30 wallets → $20/30 = $0.67/wallet, suficiente para trades FOK de $1.00.
    if len(qualified) > ELITE_MAX_WALLETS:
        logging.info(
            f"[GENGAR_ELITE] {len(qualified)} wallets calificados -> tomando top {ELITE_MAX_WALLETS}"
        )
        qualified = qualified[:ELITE_MAX_WALLETS]

    # Budget por wallet: $20 / num_wallets, máximo $5
    per_wallet = min(ELITE_MAX_PER_WALLET, ELITE_TOTAL_BUDGET / len(qualified))

    leaders = []
    for entry in qualified:
        addr = entry.get("address", "")
        if not addr:
            continue
        rank = entry.get("rank", "?")
        leaders.append({
            "name":           f"elite_{rank}",
            "wallet":         addr.lower(),
            "only_asset":     None,
            "max_age_s":      900,
            "max_slippage":   0.20,
            "budget_override": round(per_wallet, 2),
            # campos extra para logging
            "_wr":            float(entry.get("win_rate", 0)),
            "_rank":          rank,
        })

    logging.info(
        f"[GENGAR_ELITE] {len(leaders)} wallets cargados "
        f"(budget=${per_wallet:.2f}/wallet, total=${per_wallet*len(leaders):.2f})"
    )
    return leaders


# ── Telegram directo ──────────────────────────────────────────────────────────
async def _tg(msg: str) -> None:
    if not CONFIG.telegram_token or not CONFIG.telegram_chat_id:
        return
    url = f"https://api.telegram.org/bot{CONFIG.telegram_token}/sendMessage"
    try:
        async with aiohttp.ClientSession() as s:
            await s.post(
                url,
                json={"chat_id": CONFIG.telegram_chat_id, "text": msg},
                timeout=aiohttp.ClientTimeout(total=5),
            )
    except Exception:
        pass


class EliteCopyTrader:
    name = "elite_copy_trader"

    # ── Filtros estadísticos (GENGAR v2.0 backtest, 2026-04-06) ──────────────
    # Range: 0.65-0.72 para sports (journal + Monte Carlo 10K sims)
    # 0.50-0.65: WR=27.3%, -$13.72 | 0.65-0.80: WR=88.9%, +$3.11 (N=24 trades)
    # ep>0.72 (sports): 1 loss -$7.70 + 4 wins +$4.08 = -$3.62 neto → filtrar
    # Proyeccion: +$15.08 por 100 trades filtrando ep>0.72
    _MIN_COPY_PRICE  = 0.60    # OPT-02: backtest 2M trades WR=91.1% EV=+$0.644 (N=6361)
    _MAX_COPY_PRICE  = 0.92       # raised to match copy_trader
    _ALLOWED_TYPES   = {"other"}   # v4: sports+esports DESACTIVADO 2026-04-13 — neto on-chain negativo; crypto via AutoBTC/SOL/XRP/ETH
    _POLITICS_MAX_PRICE = 0.55   # politics_max: min_price=0.55 = politics_max → acceso mínimo permitido
    _SPORTS_MAX_PRICE   = 0.90   # raised 0.78→0.82→0.87→0.90: logs confirm 0.89-0.90 signals viable
    _OU_MAX_PRICE       = 0.92   # O/U / team win: WR ~100% at 0.80-0.92
    _ESPORTS_MAX_PRICE  = 0.75   # cap ligeramente menor que sports (mas volatil)
    _DRAW_MAX_PRICE     = 0.68   # draw markets: late-goal flip tail risk (Sarpsborg -$7.70)

    # WR prior por tipo — mismo calibrado que copy_trader.py
    _WR_PRIOR = {
        "sports":    None,   # precio-dependiente
        "politics":  0.580,
        "esports":   None,   # precio-dependiente (similar a sports)
        "crypto_5m": 0.480,
        "other":     0.520,
    }

    @staticmethod
    def _sports_wr_prior(price: float) -> float:
        return min(0.92, max(0.50, 0.42 + 0.52 * price))

    def __init__(self, client: ClobClient, bankroll: float, kill_switch: KillSwitch):
        self.client   = client
        # Mirror CopyTrader pattern: startup value is fallback; read-through
        # to live_bankroll via the `bankroll` property below.
        self._static_bankroll = bankroll
        self.ks       = kill_switch

        # Cargar wallets desde elite_traders.json
        _json_path = Path("elite_traders.json")
        if not _json_path.exists():
            _json_path = Path("logs/elite_traders.json")
        self._leaders: list[dict] = _load_elite_wallets(_json_path)

        if not self._leaders:
            logging.warning("[GENGAR_ELITE] Sin wallets — módulo iniciará pero no copiará nada")

        # Capital tracking por líder
        self._spent:         dict[str, float] = {L["name"]: 0.0 for L in self._leaders}
        self._pnl_by_leader: dict[str, float] = {L["name"]: 0.0 for L in self._leaders}
        self._trade_leader:  dict[str, str]   = {}   # token_id → leader name
        self._open_usdc:     float            = 0.0
        self._pnl_session:   float            = 0.0

        self._session:        Optional[aiohttp.ClientSession] = None
        self._seen_trades:    set[str] = set()
        self._seen_tokens:    set[str] = set()
        self._stale_tokens:   dict[str, float] = {}   # token_id -> ts_expiry (10 min)
        self._monitor_closed: set[str] = self._load_monitor_closed()
        self._leader_tokens:  dict[str, set[str]] = {L["name"]: set() for L in self._leaders}

        self._market_cache:    dict[str, dict] = {}
        self._market_cache_ts: float           = 0.0

        # Hit counter for stale_tokens — tokens with >15 hits get longer TTL to reduce log spam
        self._stale_hits: dict[str, int] = {}

        # Usa el mismo journal global para no contaminar estadísticas
        self._journal = TradeJournal()

        self._w3:          Optional[Web3]       = None
        self._gas_oracle:  Optional[GasOracle]  = None

    # ── Capital management ────────────────────────────────────────────────────

    @property
    def bankroll(self) -> float:
        """Live bankroll via core.live_bankroll, falls back to startup value."""
        try:
            from core import live_bankroll
            live = live_bankroll.get_live_bankroll()
            if live > 0:
                return live
        except Exception:
            pass
        return self._static_bankroll

    def _total_budget_spent(self) -> float:
        return sum(self._spent.values())

    def _total_budget_remaining(self) -> float:
        return max(0.0, ELITE_TOTAL_BUDGET - self._total_budget_spent())

    def _effective_budget(self, leader: dict) -> float:
        return leader["budget_override"]

    # ── Filtros ───────────────────────────────────────────────────────────────

    def _should_copy(self, leader: dict, title: str, price: float) -> tuple[bool, str]:
        """
        Filtro idéntico a copy_trader.py:
          1. Precio dentro del rango global
          2. Tipo de mercado en {sports, politics}
          3. Caps de precio por tipo
          4. WR observado del líder >= breakeven (si n >= 5)
        """
        if not (self._MIN_COPY_PRICE <= price <= self._MAX_COPY_PRICE):
            return False, f"precio {price:.2f} fuera de rango"

        mtype = classify_market(title)

        if mtype not in self._ALLOWED_TYPES:
            return False, f"tipo '{mtype}' excluido [{title[:40]}]"

        if mtype == "politics" and price > self._POLITICS_MAX_PRICE:
            return False, f"politics precio {price:.2f} > {self._POLITICS_MAX_PRICE}"

        if mtype == "esports" and price > self._ESPORTS_MAX_PRICE:
            return False, f"esports precio {price:.2f} > {self._ESPORTS_MAX_PRICE}"

        # Draw markets: late-goal flip tail risk especifico
        _tl = title.lower()
        if mtype == "sports" and any(k in _tl for k in ("draw", "empate", "end in a draw")):
            if price > self._DRAW_MAX_PRICE:
                return False, f"draw market precio {price:.2f} > {self._DRAW_MAX_PRICE}"

        # O/U markets: parquet 100% WR at 0.80 → allow higher entry prices
        _is_ou = any(k in _tl for k in ("o/u", "over", "under", "over/under", "total goals",
                                          "total points", "total runs", "total sets"))
        if mtype == "sports":
            max_price = self._OU_MAX_PRICE if _is_ou else self._SPORTS_MAX_PRICE
            if price > max_price:
                return False, f"sports{'(O/U)' if _is_ou else ''} precio {price:.2f} > {max_price}"

        n  = self._journal.count(leader=leader["name"], market_type=mtype)
        wr = self._journal.win_rate(leader=leader["name"], market_type=mtype, last_n=20)
        if n >= 10 and wr < price:
            return False, (
                f"WR={wr:.0%} < breakeven {price:.0%} "
                f"para {leader['name']} en {mtype} (n={n})"
            )

        return True, mtype

    def _portfolio_ok(self, market_type: str) -> tuple[bool, str]:
        """Límites de cartera: stop-loss balance, máx posiciones, drawdown."""
        if self._pnl_session < -(_STOP_LOSS_BALANCE):
            return False, f"balance elite bajo stop ${_STOP_LOSS_BALANCE}"

        # v9: only count ELITE/COPY positions, not AUTO_* (they manage own limits)
        elite_positions = {
            k: v for k, v in TG_STATE["open_positions"].items()
            if not str(v.get("strategy", "")).startswith("AUTO_")
        }
        n_open = len(elite_positions)
        if n_open >= _MAX_OPEN_POSITIONS:
            return False, f"max posiciones abiertas ({n_open})"

        open_of_type = sum(
            1 for p in elite_positions.values()
            if p.get("market_type") == market_type
        )
        if open_of_type >= _MAX_OPEN_PER_TYPE:
            return False, f"max {market_type} ({open_of_type}/{_MAX_OPEN_PER_TYPE})"

        if self._pnl_session < -(self.bankroll * _DRAWDOWN_PAUSE_PCT):
            return False, f"drawdown ${self._pnl_session:.2f} — pausado"

        return True, "ok"

    def _same_event_position_exists(self, title: str) -> bool:
        """Retorna True si ya tenemos posición en el mismo partido/evento.
        Extrae el 'evento base' quitando el tipo de apuesta (O/U, BTTS, WIN, etc.)
        y compara los primeros 15 caracteres del nombre de los equipos.
        """
        import re
        base = re.split(
            r"[:\|]|(O/U)|(BTTS)|(Both Teams)|(over/under)",
            title, flags=re.I
        )[0].strip().lower()
        if len(base) < 5:
            return False
        for pos in TG_STATE.get("open_positions", {}).values():
            existing_title = pos.get("title", "").lower()
            existing_base = re.split(
                r"[:\|]|(O/U)|(BTTS)|(Both Teams)|(over/under)",
                existing_title, flags=re.I
            )[0].strip().lower()
            if len(base) >= 10 and len(existing_base) >= 10:
                if base[:15] in existing_base or existing_base[:15] in base:
                    return True
        return False

    def _estimate_p_win(self, leader: dict, market_type: str, price: float,
                        side: str = "YES") -> float:
        """Bayesian Beta posterior — idéntico a copy_trader.py."""
        if market_type in ("sports", "esports"):
            base = self._sports_wr_prior(price)
        else:
            base = self._WR_PRIOR.get(market_type, 0.540)

        PRIOR_STRENGTH = 4.0
        prior_alpha = base * PRIOR_STRENGTH
        prior_beta  = (1.0 - base) * PRIOR_STRENGTH

        wins, losses = self._journal.beta_params(leader["name"], market_type)
        p_bayes = get_bayesian_p_win(wins, losses, prior_alpha, prior_beta)

        n = wins + losses
        w_price = max(0.10, 0.40 * (1.0 - min(n, 20) / 20.0))
        p_est   = (1.0 - w_price) * p_bayes + w_price * price

        if side == "NO":
            p_est *= 1.03

        return max(0.15, min(0.95, p_est))

    # ── Inicialización ────────────────────────────────────────────────────────

    _CLOSED_FILE = Path("logs/elite_monitor_closed.json")

    @classmethod
    def _load_monitor_closed(cls) -> set:
        try:
            if cls._CLOSED_FILE.exists():
                data = json.loads(cls._CLOSED_FILE.read_text())
                logging.info(
                    f"[GENGAR_ELITE] {len(data)} posiciones ya redimidas (cargado de disco)"
                )
                return set(data)
        except Exception:
            pass
        return set()

    def _save_monitor_closed(self):
        try:
            cls = type(self)
            cls._CLOSED_FILE.parent.mkdir(exist_ok=True)
            cls._CLOSED_FILE.write_text(json.dumps(list(self._monitor_closed)))
        except Exception as e:
            logging.debug(f"[GENGAR_ELITE] No se pudo guardar monitor_closed: {e}")

    def _get_w3(self) -> Web3:
        if self._w3 is None:
            self._w3 = Web3(Web3.HTTPProvider(
                CONFIG.polygon_rpc_url, request_kwargs={"timeout": 30}
            ))
        return self._w3

    def _get_gas_oracle(self) -> GasOracle:
        if self._gas_oracle is None:
            self._gas_oracle = GasOracle(self._get_w3())
        return self._gas_oracle

    # ── Entry point ───────────────────────────────────────────────────────────

    async def run(self):
        if not self._leaders:
            logging.warning(
                "[GENGAR_ELITE] Sin wallets válidos en elite_traders.json — "
                "módulo en standby"
            )
            # Standby loop: recarga cada 10 minutos por si el archivo aparece
            while True:
                await asyncio.sleep(600)
                _json_path = Path("elite_traders.json")
                if not _json_path.exists():
                    _json_path = Path("logs/elite_traders.json")
                new_leaders = _load_elite_wallets(_json_path)
                if new_leaders:
                    self._leaders = new_leaders
                    self._spent         = {L["name"]: 0.0 for L in self._leaders}
                    self._pnl_by_leader = {L["name"]: 0.0 for L in self._leaders}
                    self._leader_tokens = {L["name"]: set() for L in self._leaders}
                    break
            if not self._leaders:
                return

        logging.info(
            f"[GENGAR_ELITE] Iniciado | Budget total: ${ELITE_TOTAL_BUDGET:.2f} | "
            f"Max/trade: ${ELITE_MAX_TRADE_USDC:.2f} | "
            f"Wallets: {len(self._leaders)}"
        )
        for L in self._leaders:
            logging.info(
                f"[GENGAR_ELITE] {L['name']}: {L['wallet'][:12]}... "
                f"WR={L['_wr']:.0%} budget=${L['budget_override']:.2f}"
            )

        self._last_period = self._current_period()

        watcher = ChainWatcher(
            leaders=self._leaders,
            on_signal=self._on_chain_signal,
        )

        async with aiohttp.ClientSession() as session:
            self._session = session
            await self._seed_existing_positions(session)

            await asyncio.gather(
                watcher.run(),
                self._copy_loop(session),
                self._profit_monitor(session),
            )

    # ── Callback on-chain ─────────────────────────────────────────────────────

    async def _on_chain_signal(self, token_id: str, price: float,
                               leader_name: str, leader: dict):
        if self.ks.state.triggered:
            return
        if token_id in self._seen_tokens:
            return
        self._seen_tokens.add(token_id)

        remaining = self._effective_budget(leader) - self._spent[leader["name"]]
        if remaining < 0.10:
            logging.info(f"[GENGAR_ELITE] {leader_name} sin budget restante (gastado=${self._spent[leader_name]:.2f})")
            return

        try:
            await self._copy_trade(
                self._session, token_id, price,
                f"[CHAIN] {leader_name} signal", leader
            )
        except Exception as e:
            logging.error(f"[GENGAR_ELITE] _on_chain_signal error: {e}")

    # ── Startup seed ──────────────────────────────────────────────────────────

    async def _seed_existing_positions(self, session: aiohttp.ClientSession):
        pos_count = tx_count = 0
        for leader in self._leaders:
            try:
                async with session.get(
                    "https://data-api.polymarket.com/positions",
                    params={"user": leader["wallet"], "sizeThreshold": "0.01", "limit": "100"},
                    timeout=aiohttp.ClientTimeout(total=8)
                ) as r:
                    positions = await r.json()
                if isinstance(positions, list):
                    for p in positions:
                        tid = str(p.get("asset", "") or "")
                        if tid:
                            self._seen_tokens.add(tid)
                            pos_count += 1
            except Exception as e:
                logging.warning(f"[GENGAR_ELITE] seed positions {leader['name']}: {e}")

            try:
                async with session.get(
                    "https://data-api.polymarket.com/activity",
                    params={"user": leader["wallet"], "limit": "50"},
                    timeout=aiohttp.ClientTimeout(total=8)
                ) as r:
                    activity = await r.json()
                if isinstance(activity, list):
                    for t in activity:
                        tx    = t.get("transactionHash", "")
                        # SOLO tx hash — NO asset en _seen_tokens
                        # Bug fix v5: assets en _seen_tokens bloqueaban re-entradas en mercados activos
                        if tx:
                            self._seen_trades.add(tx)
                            tx_count += 1
            except Exception as e:
                logging.warning(f"[GENGAR_ELITE] seed activity {leader['name']}: {e}")

        logging.info(
            f"[GENGAR_ELITE] Seed: {pos_count} posiciones + {tx_count} txs pre-vistos"
        )

    # ── Loop de copia (REST) ──────────────────────────────────────────────────

    async def _copy_loop(self, session: aiohttp.ClientSession):
        while True:
            if self.ks.state.triggered:
                await asyncio.sleep(10)
                continue

            current = self._current_period()
            if current != self._last_period:
                self._last_period = current
                self._seen_tokens.clear()
                logging.info(f"[GENGAR_ELITE] Nuevo periodo {current}")

            for leader in self._leaders:
                try:
                    await self._poll_leader(session, leader)
                except Exception as e:
                    logging.error(f"[GENGAR_ELITE] {leader['name']} poll error: {e}")

            await asyncio.sleep(RISK["poll_s"])

    async def _poll_leader(self, session: aiohttp.ClientSession, leader: dict):
        remaining = self._effective_budget(leader) - self._spent[leader["name"]]
        # Min meaningful trade is $0.10 (price 0.40 × min 0.25 shares)
        if remaining < 0.10:
            return

        url = (
            f"{RISK['data_api']}/activity"
            f"?user={leader['wallet']}&limit=20"
        )
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status != 200:
                    return
                trades = await r.json()
        except Exception:
            return

        now = time.time()
        for t in trades:
            tx = t.get("transactionHash", "")
            if not tx or tx in self._seen_trades:
                continue
            self._seen_trades.add(tx)

            if t.get("side", "").upper() != "BUY":
                continue
            if t.get("type", "") not in ("BUY", "TRADE"):
                continue

            # Filtro de edad
            ts = t.get("timestamp") or 0
            trade_age = None
            if isinstance(ts, (int, float)) and ts > 1e9:
                trade_age = now - (ts / 1000 if ts > 1e12 else ts)
                max_age   = leader.get("max_age_s", 480)
                if trade_age > max_age:
                    logging.info(
                        f"[GENGAR_ELITE] SKIP {leader['name']} trade muy viejo "
                        f"({trade_age:.0f}s > {max_age}s) {t.get('title','?')[:35]}"
                    )
                    continue

            title = (t.get("title", "") or "").lower()
            asset = t.get("asset", "")
            price = float(t.get("price", 0) or 0)

            if not asset or price <= 0:
                continue
            if asset in self._seen_tokens:
                continue
            # No averaging down: skip si ya tenemos posición en este token
            if asset in self._leader_tokens[leader["name"]]:
                logging.info(
                    f"[GENGAR_ELITE] SKIP {leader['name']} averaging-down en token ya abierto"
                )
                continue

            if not (RISK["min_price"] <= price <= RISK["max_price"]):
                logging.info(
                    f"[GENGAR_ELITE] SKIP precio líder {price:.3f} fuera de "
                    f"[{RISK['min_price']},{RISK['max_price']}] "
                    f"{leader['name']} {title[:35]}"
                )
                continue

            # Verificar presupuesto total elite no agotado
            if self._total_budget_remaining() <= 0:
                logging.warning("[GENGAR_ELITE] Presupuesto total $20 agotado")
                return

            # Filtros estadísticos
            ok, reason = self._should_copy(leader, title, price)
            if not ok:
                logging.info(f"[GENGAR_ELITE] SKIP {leader['name']} — {reason}")
                continue

            mtype = reason
            ok2, reason2 = self._portfolio_ok(mtype)
            if not ok2:
                logging.info(f"[GENGAR_ELITE] PORTFOLIO SKIP — {reason2}")
                continue

            # Cap por líder: max _MAX_PER_LEADER posiciones simultáneas
            leader_open = sum(
                1 for tid in TG_STATE["open_positions"]
                if self._trade_leader.get(tid) == leader["name"]
            )
            if leader_open >= _MAX_PER_LEADER:
                logging.info(
                    f"[GENGAR_ELITE] SKIP {leader['name']} — max_per_leader "
                    f"({leader_open}/{_MAX_PER_LEADER})"
                )
                continue

            # Evitar copiar múltiples apuestas del mismo partido
            if self._same_event_position_exists(t.get("title", "")):
                logging.info(
                    f"[GENGAR_ELITE] SKIP {leader['name']} — ya tenemos posición "
                    f"en el mismo evento: {t.get('title','?')[:40]}"
                )
                continue

            age_str = f"{trade_age:.0f}s" if trade_age is not None else "?"
            logging.info(
                f"[GENGAR_ELITE] {leader['name']} señal: {t.get('title','?')[:40]} "
                f"@ ${price:.3f} age={age_str}"
            )
            await self._copy_trade(
                session, asset, price,
                t.get("title", "?"), leader, market_type=mtype
            )

    # ── Evaluación y ejecución de un trade ────────────────────────────────────

    async def _copy_trade(self, session: aiohttp.ClientSession,
                          token_id: str, leader_price: float,
                          title: str, leader: dict, market_type: str = "other"):
        # 0. Cache de tokens resueltos — evita HTTP /book repetidos para precio>0.90
        now = time.time()
        exp = self._stale_tokens.get(token_id, 0)
        if exp > now:
            logging.info(f"[GENGAR_ELITE] SKIP stale_cache (expira en {int(exp-now)}s) {title[:35]}")
            return
        if len(self._stale_tokens) > 200:
            self._stale_tokens = {k: v for k, v in self._stale_tokens.items() if v > now}

        # 1. Precio actual y slippage
        book_data = await self._get_book(token_id)
        if book_data is None:
            logging.info(f"[GENGAR_ELITE] SKIP book=None {title[:35]}")
            return

        current_price = book_data["ask"]

        # 1b. Detección rápida de mercado ya resuelto: si el precio actual es
        # extremo (>0.95 ó <0.05) y el líder entró en rango medio, el partido/evento
        # terminó antes de que pudiéramos copiar. Cache 1 hora — no tiene sentido reintentar.
        if current_price > 0.95 or current_price < 0.05:
            self._stale_tokens[token_id] = now + 3600   # 1h — mercado resuelto
            return   # sin log — ya logueado como "precio actual fuera de rango" abajo
        slippage = (current_price - leader_price) / max(leader_price, 0.01)

        if not (RISK["min_price"] <= current_price <= RISK["max_price"]):
            hits = self._stale_hits.get(token_id, 0) + 1
            self._stale_hits[token_id] = hits
            ttl = 600 if hits > 15 else 45   # 45s base (was 90s) — reduce log spam; 600s after 15 hits
            self._stale_tokens[token_id] = now + ttl
            if hits <= 15 or hits % 10 == 0:   # log only first 15 hits then every 10th
                logging.info(
                    f"[GENGAR_ELITE] SKIP precio actual={current_price:.3f} fuera de "
                    f"[{RISK['min_price']},{RISK['max_price']}] "
                    f"(lider={leader_price:.3f}) hits={hits} ttl={ttl}s {title[:35]}"
                )
            return

        max_slip = leader.get("max_slippage", RISK["max_slippage"])
        if slippage > max_slip:
            logging.info(
                f"[GENGAR_ELITE] Rechazado slippage {slippage:.1%} > {max_slip:.0%} "
                f"(lider=${leader_price:.3f} actual=${current_price:.3f}) {title[:30]}"
            )
            return

        # 2. Info de mercado
        market_info = await self._fetch_market_info(session, token_id)
        days_to_exp = market_info.get("days_to_expiry", 0.35)
        opp_token   = market_info.get("opp_token_id", "")
        side        = market_info.get("side", "YES")

        # v6: Pre-match vs live — si expira en <30 min, slippage máximo 5%
        _LIVE_THRESH_DAYS = 30 / 1440
        if days_to_exp < _LIVE_THRESH_DAYS and slippage > 0.05:
            logging.info(
                f"[GENGAR_ELITE] SKIP live mercado slippage {slippage:.1%} > 5% "
                f"(exp en {days_to_exp*1440:.0f}min lider={leader_price:.3f} "
                f"actual={current_price:.3f}) {title[:35]}"
            )
            self._stale_tokens[token_id] = now + 90
            return

        # Anti-live-betting: market expiring in <30min with large slippage = live bet
        if days_to_exp < (30 / 1440) and abs(slippage) > 0.15:
            self._stale_tokens[token_id] = now + 1800
            logging.info(f"[GENGAR_ELITE] SKIP live-bet: expires {days_to_exp*1440:.0f}min slippage={slippage:.1%} {title[:35]}")
            return

        # 3. Kelly sizing
        available  = await self._available_balance()
        latency_ms = self._current_latency_ms()
        book_depth = book_data.get("depth_usdc", 50.0)

        p_fill = estimate_p_fill(
            book_depth_usdc=book_depth,
            order_size_usdc=ELITE_MAX_TRADE_USDC,
            latency_ms=latency_ms,
            slippage_pct=max(0.0, slippage),
            max_slippage=RISK["max_slippage"],
        )

        B = 1.0 - current_price
        L = current_price * RISK["stop_loss_fraction"]

        p_win_range  = get_range_win_prob(current_price)   # parquet-backed WR
        kelly_result = compute_kelly(
            KellyParams(
                p_fill=p_fill, gross_profit=B, max_loss=L,
                days_to_expiry=days_to_exp, bankroll=self.bankroll,
                p_win=p_win_range,
            ),
            max_fraction=RISK["kelly_max_fraction"],
        )

        if not kelly_result.viable:
            logging.info(
                f"[GENGAR_ELITE] Rechazado Kelly "
                f"(f*={kelly_result.f_star:.4f} k={kelly_result.k_lockup:.3f}) "
                f"{title[:30]}"
            )
            return

        # Hard caps — ELITE_MAX_TRADE_USDC=$1.00 es el límite absoluto
        remaining_budget = self._effective_budget(leader) - self._spent[leader["name"]]
        budget_total_left = self._total_budget_remaining()

        usdc_to_use = min(
            kelly_result.size_usdc,
            ELITE_MAX_TRADE_USDC,       # HARD CAP $1.00 — nunca superable
            remaining_budget,
            available,
            budget_total_left,
        )

        # Sanity check: nunca debe superar $1.00
        usdc_to_use = min(usdc_to_use, ELITE_MAX_TRADE_USDC)

        if usdc_to_use <= 0:
            logging.info(
                f"[GENGAR_ELITE] SKIP budget agotado "
                f"kelly=${kelly_result.size_usdc:.2f} remaining=${remaining_budget:.2f} "
                f"{title[:25]}"
            )
            return

        # 4. Validar EV neto
        # Formula real: EV = usdc × (p_win/price - 1 - feeRate×(1-price)) - gas
        gas_cost  = await self._get_gas_oracle().estimate_usdc("buy_order")
        p_win     = self._estimate_p_win(leader, market_type, current_price, side=side)
        fee_r     = _fee_rate(market_type)
        ev_net    = usdc_to_use * (p_win / current_price - 1.0 - fee_r * (1 - current_price)) - gas_cost

        if ev_net < MIN_EV_USDC:
            logging.info(
                f"[GENGAR_ELITE] SKIP EV=${ev_net:.3f} < ${MIN_EV_USDC} "
                f"(p_win={p_win:.3f} price={current_price:.3f} fee={fee_r:.1%}) {title[:30]}"
            )
            return

        # Polymarket minimum BUY order = $1.00 USDC cost.
        # Ensure actual_usdc (= shares × price) is always >= $1.00 before sending.
        MIN_ORDER_USDC = 1.00
        size        = round(usdc_to_use / current_price, 4)
        actual_usdc = round(size * current_price, 2)

        if actual_usdc < MIN_ORDER_USDC:
            # Bump to minimum — only proceed if EV is still positive at $1
            actual_usdc = MIN_ORDER_USDC
            size        = round(MIN_ORDER_USDC / current_price, 4)
            ev_at_min   = actual_usdc * (p_win / current_price - 1.0 - fee_r * (1 - current_price)) - gas_cost
            if ev_at_min < MIN_EV_USDC:
                logging.info(
                    f"[GENGAR_ELITE] SKIP min_order_bump: EV@$1=${ev_at_min:.3f} < ${MIN_EV_USDC} "
                    f"(bankroll too low for edge at this price) {title[:30]}"
                )
                return

        # Hard cap: never exceed ELITE_MAX_TRADE_USDC
        if actual_usdc > ELITE_MAX_TRADE_USDC:
            actual_usdc = ELITE_MAX_TRADE_USDC
            size        = round(ELITE_MAX_TRADE_USDC / current_price, 4)

        net_edge = (p_fill * B - (1 - p_fill) * L) * actual_usdc

        # Optimistic lock contra race condition
        if token_id in self._seen_tokens:
            return
        self._seen_tokens.add(token_id)

        logging.info(
            f"[GENGAR_ELITE] [{leader['name']}] {title[:40]}\n"
            f"       leader={leader_price:.3f} actual={current_price:.3f} "
            f"slippage={slippage:.1%} side={side}\n"
            f"       p_fill={p_fill:.3f} p_win={p_win:.3f} "
            f"kelly=${kelly_result.size_usdc:.2f} -> ${actual_usdc:.2f} "
            f"(cap=${ELITE_MAX_TRADE_USDC:.2f})\n"
            f"       EV_net=${ev_net:.3f} gas=${gas_cost:.5f} days={days_to_exp:.1f}"
        )

        await self._place_order(
            token_id, current_price, size, actual_usdc, title, leader,
            p_fill=p_fill, ev_net=net_edge,
            strategy=f"ELITE_{leader['name'].upper()}",
            market_url=market_info.get("market_url", ""),
            market_type=market_type, p_win=p_win,
        )

    # ── Colocación de orden ────────────────────────────────────────────────────

    async def _place_order(
        self,
        token_id:    str,
        price:       float,
        size:        float,
        actual_usdc: float,
        title:       str,
        leader:      dict,
        p_fill:      float = 0.0,
        ev_net:      float = 0.0,
        strategy:    str   = "ELITE_COPY",
        market_url:  str   = "",
        market_type: str   = "other",
        p_win:       float = 0.0,
    ) -> bool:
        # Guardia final: nunca enviar más de ELITE_MAX_TRADE_USDC
        if actual_usdc > ELITE_MAX_TRADE_USDC:
            logging.error(
                f"[GENGAR_ELITE] BUG: actual_usdc=${actual_usdc:.2f} > "
                f"${ELITE_MAX_TRADE_USDC} — abortando"
            )
            return False

        # Safety net: CLOB computes cost = size × price internally.
        # Due to floating-point rounding chains, the actual CLOB cost can slip
        # below $1.00 even after the bump (e.g. remaining_budget=0.9936 → usdc_to_use=0.9936
        # → round(size*price,2)=1.00 but CLOB sees 0.9936). Always re-derive size here.
        bid = round(price + 0.001, 3)
        clob_cost = round(size * bid, 6)
        if clob_cost < 1.00:
            size = round(1.01 / bid, 4)   # $1.01 to give headroom above $1 floor
            actual_usdc = round(size * bid, 2)

        if CONFIG.dry_run:
            self._open_usdc                 += actual_usdc
            self._spent[leader["name"]]     += actual_usdc
            self._leader_tokens[leader["name"]].add(token_id)
            logging.info(
                f"[GENGAR_ELITE] [SIM] {title[:30]} "
                f"${actual_usdc:.2f} gastado=${self._spent[leader['name']]:.2f}"
                f"/${self._effective_budget(leader):.2f}"
            )
            return True

        try:
            order  = OrderArgs(token_id=token_id, price=bid, size=size, side="BUY")
            signed = self.client.create_order(order)
            resp   = self.client.post_order(signed, OrderType.GTC)

            if resp.get("success"):
                self._open_usdc             += actual_usdc
                self._spent[leader["name"]] += actual_usdc
                self._trade_leader[token_id] = leader["name"]
                self._seen_tokens.add(token_id)
                self._leader_tokens[leader["name"]].add(token_id)

                oid = resp.get("orderID", "?")[:10]
                logging.info(
                    f"[GENGAR_ELITE] ORDER FILLED  {leader['name'].upper()} -> {title[:35]}"
                    f"  ${actual_usdc:.2f} @ {price:.3f}  EV=+{ev_net:.4f}"
                    f"  [{oid}]"
                )

                TG_STATE["open_positions"][token_id] = {
                    "asset":           title,
                    "size_usdc":       actual_usdc,
                    "entry_price":     price,
                    "live_price":      price,
                    "strategy":        strategy,
                    "market_url":      market_url,
                    "market_type":     market_type,
                    "p_win_estimated": p_win,
                    "_open_ts":        time.time(),
                }
                TG_STATE["leaders"].setdefault(
                    leader["name"], {"spent": 0.0, "budget": 0.0}
                )
                TG_STATE["leaders"][leader["name"]]["spent"]  = self._spent[leader["name"]]
                TG_STATE["leaders"][leader["name"]]["budget"] = self._effective_budget(leader)
                TG_STATE["balance"] = await self._available_balance()

                mode     = " [SIM]" if CONFIG.dry_run else ""
                url_line = f"\n{market_url}" if market_url else ""
                asyncio.create_task(_tg(
                    f"[ELITE] TRADE ABIERTO{mode}\n"
                    f"{title[:40]}\n"
                    f"Lider:   {leader['name']} (WR={leader['_wr']:.0%})\n"
                    f"Monto:   ${actual_usdc:.2f} USDC\n"
                    f"Precio:  {price:.3f}\n"
                    f"EV net:  +{ev_net:.4f}\n"
                    f"Estrat:  {strategy}"
                    f"{url_line}"
                ))
                await bus.publish("TRADE_OPENED", {
                    "token_id":    token_id,
                    "asset":       title,
                    "direction":   "BUY",
                    "size_usdc":   actual_usdc,
                    "entry_price": price,
                    "ev_net":      ev_net,
                    "strategy":    strategy,
                })
                return True
            else:
                logging.warning(
                    f"[GENGAR_ELITE] Rechazada: {resp.get('errorMsg','?')}"
                )
                return False
        except Exception as e:
            logging.error(f"[GENGAR_ELITE] Error placing order: {e}")
            return False

    # ── Monitor de profit / resolución ────────────────────────────────────────

    async def _profit_monitor(self, session: aiohttp.ClientSession):
        await asyncio.sleep(25)   # desfase respecto al copy_trader principal
        while True:
            try:
                await self._scan_wallet_positions(session)
            except Exception as e:
                logging.error(f"[GENGAR_ELITE] profit_monitor: {e}")
            await asyncio.sleep(RISK["monitor_interval_s"])

    async def _scan_wallet_positions(self, session: aiohttp.ClientSession):
        url = f"{RISK['data_api']}/positions?user={WALLET}&sizeThreshold=0"
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200:
                    return
                positions = await r.json()
        except Exception:
            return

        for p in (positions or []):
            token_id = p.get("asset") or p.get("token_id") or ""
            if not token_id or token_id in self._monitor_closed:
                continue

            # Solo gestionar posiciones que abrió ESTE módulo
            if token_id not in self._trade_leader:
                continue

            title  = p.get("title", "") or ""
            price  = float(p.get("curPrice") or 0)
            size   = float(p.get("size") or 0)
            cost   = float(p.get("initialValue") or 0)

            if price >= 0.95:
                pnl = round(size - cost, 2)
                logging.info(f"[GENGAR_ELITE] [WIN]  {title[:40]}  +${pnl:.2f}")
                self._pnl_session += pnl
                self._open_usdc    = max(0.0, self._open_usdc - cost)
                if token_id in self._trade_leader:
                    self._pnl_by_leader[self._trade_leader[token_id]] += pnl
                TG_STATE["open_positions"].pop(token_id, None)
                TG_STATE["wins"] += 1
                TG_STATE["pnl_session"] = self._pnl_session
                TG_STATE["closed"].append(
                    {"asset": title, "pnl_usdc": pnl, "exit_price": price}
                )
                if len(TG_STATE["closed"]) > 50:
                    TG_STATE["closed"] = TG_STATE["closed"][-50:]

                kill_msg = record_win(title, pnl)
                asyncio.create_task(_tg(
                    f"[ELITE] {kill_msg}\n"
                    f"{title[:40]}\n"
                    f"P&L elite: +${self._pnl_session:.2f}"
                ))

                if not CONFIG.dry_run:
                    neg_risk  = p.get("negativeRisk", False)
                    redeemable = p.get("redeemable", False)
                    mergeable  = p.get("mergeable", False)
                    cid_hex    = p.get("conditionId", "")
                    o_idx      = p.get("outcomeIndex", 0)
                    opp_size   = float(p.get("oppositeSize") or 0)
                    if neg_risk and price >= 0.999 and redeemable and cid_hex:
                        await self._redeem_neg_risk(cid_hex, token_id, size, title)
                    elif neg_risk and price < 1.0:
                        asyncio.create_task(
                            self._sell_position_clob(token_id, size, price, title)
                        )
                    elif neg_risk and redeemable:
                        asyncio.create_task(
                            self._sell_position_clob(token_id, size, price, title)
                        )
                    elif cid_hex and (redeemable or mergeable):
                        await self._redeem_position(
                            cid_hex, o_idx, title,
                            mergeable=mergeable,
                            opposite_size=opp_size,
                            own_size=size,
                        )

                self._monitor_closed.add(token_id)
                self._save_monitor_closed()
                await bus.publish("TRADE_CLOSED", {
                    "token_id": token_id, "asset": title,
                    "direction": "BUY", "exit_price": 1.0,
                    "pnl_usdc": pnl, "duration_s": 300,
                    "strategy": "ELITE_COPY",
                })
                leader_name = self._trade_leader.get(token_id, "unknown")
                open_pos    = TG_STATE["open_positions"].get(token_id, {})
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=time.time(), leader=leader_name,
                    market_type=open_pos.get("market_type", classify_market(title)),
                    token_id=token_id, title=title,
                    entry_price=open_pos.get("entry_price", cost / max(size, 1)),
                    exit_price=1.0, size_usdc=cost, pnl=pnl, won=True,
                    p_win_estimated=open_pos.get("p_win_estimated", 0.0),
                    strategy="GENGAR_ELITE",
                )))

            elif price == 0 and p.get("redeemable") and not CONFIG.dry_run:
                if p.get("negativeRisk"):
                    self._monitor_closed.add(token_id)
                    self._save_monitor_closed()
                    continue
                cid_hex   = p.get("conditionId", "")
                o_idx     = p.get("outcomeIndex", 0)
                mergeable = p.get("mergeable", False)
                opp_size  = float(p.get("oppositeSize") or 0)
                if cid_hex:
                    logging.info(f"[GENGAR_ELITE] REDIMIENDO {title[:40]} ({size:.2f}sh)")
                    try:
                        await self._redeem_position(
                            cid_hex, o_idx, title,
                            mergeable=mergeable,
                            opposite_size=opp_size,
                            own_size=size,
                        )
                        self._monitor_closed.add(token_id)
                        self._save_monitor_closed()
                    except Exception as redeem_err:
                        logging.warning(
                            f"[GENGAR_ELITE] Reintentará {title[:30]}: {redeem_err}"
                        )
                    await asyncio.sleep(10)

            # ── DYNAMIC KELLY EXIT ────────────────────────────────────────────
            elif 0.05 < price < 0.95:
                p_win_dyn = get_range_win_prob(price)
                ev_hold   = p_win_dyn - price
                EV_SELL_THRESHOLD = 0.015
                if ev_hold < EV_SELL_THRESHOLD and not p.get("redeemable", False):
                    logging.info(
                        f"[ELITE_KELLY_EXIT] EV_hold={ev_hold:+.3f} < {EV_SELL_THRESHOLD} "
                        f"@ price={price:.3f} — cerrando: {title[:40]}"
                    )
                    asyncio.create_task(_tg(
                        f"ELITE KELLY EXIT\n{title[:40]}\n"
                        f"Precio: {price:.3f} | EV_hold={ev_hold:+.3f}"
                    ))
                    asyncio.create_task(self._sell_position_clob(token_id, size, price, title))
                    self._monitor_closed.add(token_id)
                    self._save_monitor_closed()
            # ─────────────────────────────────────────────────────────────────

            elif 0 < price <= 0.05:
                pnl = round(-cost, 2)
                logging.info(f"[GENGAR_ELITE] [LOSS]  {title[:40]}  ${pnl:.2f}")
                self._pnl_session += pnl
                self._open_usdc    = max(0.0, self._open_usdc - cost)
                if token_id in self._trade_leader:
                    self._pnl_by_leader[self._trade_leader[token_id]] += pnl
                TG_STATE["open_positions"].pop(token_id, None)
                TG_STATE["losses"] += 1
                TG_STATE["pnl_session"] = self._pnl_session
                TG_STATE["closed"].append(
                    {"asset": title, "pnl_usdc": pnl, "exit_price": 0.0}
                )
                if len(TG_STATE["closed"]) > 50:
                    TG_STATE["closed"] = TG_STATE["closed"][-50:]

                death_msg = record_loss(title, pnl)
                asyncio.create_task(_tg(
                    f"[ELITE] {death_msg}\n"
                    f"{title[:40]}\n"
                    f"P&L elite: ${self._pnl_session:.2f}"
                ))
                self._monitor_closed.add(token_id)
                self._save_monitor_closed()
                await bus.publish("TRADE_CLOSED", {
                    "token_id": token_id, "asset": title,
                    "direction": "BUY", "exit_price": 0.0,
                    "pnl_usdc": pnl, "duration_s": 300,
                    "strategy": "ELITE_COPY",
                })
                leader_name = self._trade_leader.get(token_id, "unknown")
                open_pos    = TG_STATE["open_positions"].get(token_id, {})
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=time.time(), leader=leader_name,
                    market_type=open_pos.get("market_type", classify_market(title)),
                    token_id=token_id, title=title,
                    entry_price=open_pos.get("entry_price", cost / max(size, 1)),
                    exit_price=0.0, size_usdc=cost, pnl=pnl, won=False,
                    p_win_estimated=open_pos.get("p_win_estimated", 0.0),
                    strategy="GENGAR_ELITE",
                )))

    # ── Sell on CLOB (negativeRisk) ───────────────────────────────────────────

    async def _sell_position_clob(self, token_id: str, size: float,
                                  current_price: float, title: str):
        try:
            sell_price = round(min(current_price, 0.999) - 0.001, 3)
            sell_size  = round(size, 2)
            if sell_size < 1.0 or sell_price < 0.90:
                logging.warning(
                    f"[GENGAR_ELITE] SELL fuera de rango "
                    f"({sell_price}/{sell_size}) {title[:30]}"
                )
                return
            order  = OrderArgs(token_id=token_id, price=sell_price,
                               size=sell_size, side="SELL")
            loop   = asyncio.get_event_loop()
            signed = await loop.run_in_executor(None, lambda: self.client.create_order(order))
            resp   = await loop.run_in_executor(
                None, lambda: self.client.post_order(signed, OrderType.GTC)
            )
            if resp.get("success"):
                logging.info(
                    f"[GENGAR_ELITE] SELL {title[:40]} {sell_size:.2f}sh "
                    f"@ ${sell_price:.3f}"
                )
            else:
                logging.warning(f"[GENGAR_ELITE] SELL rechazada: {resp.get('errorMsg','?')}")
        except Exception as e:
            logging.error(f"[GENGAR_ELITE] SELL {title[:30]}: {e}")

    # ── Redeem / Merge on-chain ───────────────────────────────────────────────

    async def _redeem_position(self, condition_id_hex: str, outcome_index: int,
                               title: str, mergeable: bool = False,
                               opposite_size: float = 0.0, own_size: float = 0.0):
        try:
            w3   = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com",
                                          request_kwargs={"timeout": 30}))
            acct = Account.from_key(CONFIG.poly_private_key)
            ctf  = w3.eth.contract(address=_CTF_ADDR, abi=_CTF_ABI)
            _hex = (condition_id_hex[2:]
                    if condition_id_hex.startswith(("0x", "0X"))
                    else condition_id_hex)
            cid  = bytes.fromhex(_hex.zfill(64))

            loop      = asyncio.get_event_loop()
            denom     = await loop.run_in_executor(
                None, lambda: ctf.functions.payoutDenominator(cid).call()
            )
            resolved  = denom > 0
            gas_price = int(w3.eth.gas_price * 1.3)
            nonce     = w3.eth.get_transaction_count(acct.address)

            if resolved:
                index_set = 2 ** outcome_index
                tx = ctf.functions.redeemPositions(
                    _COLLATERAL, b"\x00" * 32, cid, [index_set]
                ).build_transaction({
                    "from": acct.address, "nonce": nonce,
                    "gas": 200_000, "gasPrice": gas_price, "chainId": 137,
                })
                action = "REDEEM"
            elif mergeable and opposite_size > 0 and own_size > 0:
                merge_amount = min(own_size, opposite_size)
                if merge_amount < own_size * 0.95:
                    logging.info(
                        f"[GENGAR_ELITE] {title[:30]} no conviene merge, esperando oracle"
                    )
                    return
                amount = int(merge_amount * 1e6)
                if amount <= 0:
                    return
                tx = ctf.functions.mergePositions(
                    _COLLATERAL, b"\x00" * 32, cid, [1, 2], amount
                ).build_transaction({
                    "from": acct.address, "nonce": nonce,
                    "gas": 300_000, "gasPrice": gas_price, "chainId": 137,
                })
                action = "MERGE"
                logging.info(f"[GENGAR_ELITE] {title[:30]} recuperando ${merge_amount:.2f}")
            else:
                logging.info(f"[GENGAR_ELITE] {title[:30]} esperando oracle")
                return

            signed  = acct.sign_transaction(tx)
            tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
            logging.info(
                f"[GENGAR_ELITE] {action} {title[:30]} TX=0x{tx_hash.hex()[:12]}..."
            )

            for _ in range(15):
                await asyncio.sleep(2)
                receipt = await loop.run_in_executor(
                    None, lambda: w3.eth.get_transaction_receipt(tx_hash)
                )
                if receipt:
                    status = "OK" if receipt.status == 1 else "FAIL"
                    logging.info(f"[GENGAR_ELITE] {action} {status} {title[:30]}")
                    break
        except Exception as e:
            logging.error(f"[GENGAR_ELITE] REDEEM {title[:30]}: {e}")

    async def _redeem_neg_risk(self, condition_id_hex: str, token_id: str,
                               size: float, title: str):
        try:
            w3      = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com",
                                             request_kwargs={"timeout": 30}))
            acct    = Account.from_key(CONFIG.poly_private_key)
            adapter = w3.eth.contract(address=_NEG_RISK_ADDR, abi=_NEG_RISK_ABI)
            ctf     = w3.eth.contract(address=_CTF_ADDR, abi=_CTF_ABI)

            _hex   = (condition_id_hex[2:]
                      if condition_id_hex.startswith(("0x", "0X"))
                      else condition_id_hex)
            cid    = bytes.fromhex(_hex.zfill(64))
            loop   = asyncio.get_event_loop()
            pos_id = int(token_id)

            denom = await loop.run_in_executor(
                None, lambda: ctf.functions.payoutDenominator(cid).call()
            )
            if denom == 0:
                logging.info(
                    f"[GENGAR_ELITE] NEG_REDEEM {title[:30]} CTF no resuelto"
                )
                return

            approved = await loop.run_in_executor(
                None,
                lambda: ctf.functions.isApprovedForAll(acct.address, _NEG_RISK_ADDR).call()
            )
            if not approved:
                gas_price0 = int(w3.eth.gas_price * 1.3)
                nonce0     = w3.eth.get_transaction_count(acct.address)
                atx = ctf.functions.setApprovalForAll(_NEG_RISK_ADDR, True).build_transaction({
                    "from": acct.address, "nonce": nonce0,
                    "gas": 60_000, "gasPrice": gas_price0, "chainId": 137,
                })
                asigned = acct.sign_transaction(atx)
                await loop.run_in_executor(
                    None, lambda: w3.eth.send_raw_transaction(asigned.raw_transaction)
                )
                await asyncio.sleep(8)

            no_bal = await loop.run_in_executor(
                None, lambda: adapter.functions.balanceOf(acct.address, pos_id).call()
            )
            if no_bal == 0:
                return

            amounts = None
            for candidate in [[0, no_bal], [no_bal, 0]]:
                try:
                    await loop.run_in_executor(
                        None,
                        lambda c=candidate: adapter.functions.redeemPositions(cid, c).call(
                            {"from": acct.address}
                        )
                    )
                    amounts = candidate
                    break
                except Exception:
                    pass

            if amounts is None:
                return

            gas_price = int(w3.eth.gas_price * 1.3)
            nonce     = w3.eth.get_transaction_count(acct.address)
            tx        = adapter.functions.redeemPositions(cid, amounts).build_transaction({
                "from": acct.address, "nonce": nonce,
                "gas": 250_000, "gasPrice": gas_price, "chainId": 137,
            })
            signed  = acct.sign_transaction(tx)
            tx_hash = await loop.run_in_executor(
                None, lambda: w3.eth.send_raw_transaction(signed.raw_transaction)
            )
            logging.info(
                f"[GENGAR_ELITE] NEG_REDEEM {title[:30]} "
                f"TX=0x{tx_hash.hex()[:12]}... ${no_bal/1e6:.2f}"
            )

            for _ in range(15):
                await asyncio.sleep(2)
                try:
                    receipt = await loop.run_in_executor(
                        None, lambda: w3.eth.get_transaction_receipt(tx_hash)
                    )
                    if receipt:
                        status = "OK" if receipt.status == 1 else "FAIL"
                        logging.info(
                            f"[GENGAR_ELITE] NEG_REDEEM {status} {title[:30]}"
                        )
                        break
                except Exception:
                    pass
        except Exception as e:
            logging.error(f"[GENGAR_ELITE] NEG_REDEEM {title[:30]}: {e}")

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _get_book(self, token_id: str) -> Optional[dict]:
        try:
            loop = asyncio.get_event_loop()
            book = await loop.run_in_executor(
                None, lambda: self.client.get_order_book(token_id)
            )
            asks = getattr(book, "asks", []) or []
            bids = getattr(book, "bids", []) or []

            if not asks:
                return None

            best_ask   = float(asks[0].price)
            best_bid   = float(bids[0].price) if bids else best_ask - 0.01
            depth_usdc = sum(
                float(a.price) * float(a.size)
                for a in asks[:3]
                if float(a.price) <= best_ask * 1.02
            )

            if not (0.01 <= best_ask <= 0.99):
                logging.info(f"[GENGAR_ELITE] BOOK precio extremo ask={best_ask:.3f} (resuelto?) {token_id[:12]}")
                return None

            return {"ask": best_ask, "bid": best_bid, "depth_usdc": depth_usdc}
        except Exception as e:
            logging.info(f"[GENGAR_ELITE] BOOK error {token_id[:12]}: {e}")
            return None

    async def _fetch_market_info(
        self, session: aiohttp.ClientSession, token_id: str
    ) -> dict:
        if token_id in self._market_cache:
            return self._market_cache[token_id]

        result: dict = {
            "opp_token_id": "", "days_to_expiry": 0.35,
            "market_url": "", "side": "YES",
        }

        try:
            url = f"{RISK['gamma_api']}/markets?clob_token_ids={token_id}"
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=6)) as r:
                if r.status != 200:
                    return result
                markets = await r.json()

            for m in (markets or []):
                tokens = m.get("clobTokenIds") or []
                if isinstance(tokens, str):
                    try:
                        tokens = json.loads(tokens)
                    except Exception:
                        tokens = []
                if token_id not in tokens:
                    continue

                opp = [t for t in tokens if t != token_id]
                result["opp_token_id"] = opp[0] if opp else ""

                outcomes = m.get("outcomes", [])
                if isinstance(outcomes, str):
                    try:
                        outcomes = json.loads(outcomes)
                    except Exception:
                        outcomes = []
                idx          = tokens.index(token_id) if token_id in tokens else -1
                result["side"] = (
                    outcomes[idx].upper() if (0 <= idx < len(outcomes)) else "YES"
                )

                slug = m.get("marketSlug") or m.get("slug") or ""
                if slug:
                    result["market_url"] = f"https://polymarket.com/event/{slug}"

                end_str = m.get("endDate") or m.get("end_date_iso") or ""
                if end_str:
                    try:
                        end_dt  = datetime.fromisoformat(end_str.replace("Z", "+00:00"))
                        now_dt  = datetime.now(timezone.utc)
                        delta_d = (end_dt - now_dt).total_seconds() / 86400
                        result["days_to_expiry"] = max(0.01, delta_d)
                    except ValueError:
                        pass
                break

        except Exception as e:
            logging.debug(f"[GENGAR_ELITE] MARKET INFO {token_id[:12]}: {e}")

        self._market_cache[token_id] = result
        return result

    async def _available_balance(self) -> float:
        try:
            from py_clob_client.clob_types import AssetType, BalanceAllowanceParams
            loop = asyncio.get_event_loop()
            bal  = await loop.run_in_executor(
                None,
                lambda: self.client.get_balance_allowance(
                    BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
                ),
            )
            return float(bal.get("balance", 0)) / 1e6
        except Exception:
            return 0.0

    def _current_latency_ms(self) -> float:
        try:
            from core.block_monitor import block_monitor
            return float(block_monitor.latency_ms)
        except Exception:
            return 200.0

    @staticmethod
    def _current_period() -> int:
        return (int(time.time()) // 300) * 300
