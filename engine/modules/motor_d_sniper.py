"""
Motor D — Oracle Sniper (winner-side entry via triple consensus).

Tesis: entrar en el lado GANADOR de mercados crypto Up/Down en los últimos 30-90s,
cuando Binance + Pyth confirman dirección y el CLOB aún no ha priceado el movimiento.

Diferencia con Motor C: Motor C entra en el lado BARATO esperando reversión (lottery).
Motor D entra en el lado GANADOR esperando resolución a $1.

Edge explotado:
  - Binance WSS ~50ms
  - Pyth Hermes ~400ms
  - Chainlink on-chain 3-8s lag  ← el CLOB usa esto para resolver
  - CLOB orderbook actualiza con taker flow → a veces 10-30s late en crypto 5m

Cuando Binance+Pyth dicen "BTC arriba del strike" pero Chainlink aún no publicó
y el CLOB sigue barato el lado UP → entrar FOK.

MODO: Paper por defecto. Activar LIVE con env MOTOR_D_LIVE=true.
"""

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import aiohttp

from engine.modules.pyth_client import PythClient

log = logging.getLogger(__name__)

# ── Endpoints ────────────────────────────────────────────────────────────────
GAMMA_API    = "https://gamma-api.polymarket.com"
CLOB_API     = "https://clob.polymarket.com"
BINANCE_REST = "https://api.binance.com/api/v3/ticker/price"
BINANCE_KLINE = "https://api.binance.com/api/v3/klines"

# ── Config (env override) ────────────────────────────────────────────────────
# v2 (2026-04-17): dip-wait entry, asset filter, EV gate, widened window
# PAPER LOCK 2026-04-19: hardcoded False. Motor C nos costó -$90 por env-var override.
# Para activar live: cambiar este valor a True directamente en código (NUNCA usar env var).
LIVE_MODE          = False  # was: os.environ.get("MOTOR_D_LIVE", "false").lower() == "true"
BUDGET_USDC        = float(os.environ.get("MOTOR_D_BUDGET",       "20.00"))
STAKE_PER_TRADE    = float(os.environ.get("MOTOR_D_STAKE",        "2.00"))
MAX_CONCURRENT     = int(  os.environ.get("MOTOR_D_MAX_CONCURRENT","6"))
ENTRY_WINDOW_MIN   = int(  os.environ.get("MOTOR_D_WINDOW_MIN",   "180"))  # T-180s (3m runway restante)
ENTRY_WINDOW_MAX   = int(  os.environ.get("MOTOR_D_WINDOW_MAX",   "270"))  # T-270s (4.5m left - 30s post-apertura)
# User directive 2026-04-17: "entrar al inicio" — shift window EARLY en market lifecycle
# Razonamiento: T-270..T-180 = primera mitad del mercado, post-apertura con direction
# confirmada pero MUCHO runway restante (3+ min) para que precio consolide.
MIN_GAP_PCT        = float(os.environ.get("MOTOR_D_MIN_GAP_PCT",  "0.0010"))  # 0.10% (más señales)
MAX_ASK_WINNER     = float(os.environ.get("MOTOR_D_MAX_ASK",      "0.60"))    # EV > +0.2 at 75% WR
MIN_ASK_WINNER     = float(os.environ.get("MOTOR_D_MIN_ASK",      "0.20"))    # catch strong dips
DD_HALT_USDC       = float(os.environ.get("MOTOR_D_DD_HALT",      "5.00"))    # pause if loss > $5
MIN_EV             = float(os.environ.get("MOTOR_D_MIN_EV",       "0.10"))    # skip if EV < +$0.10
# ── Dip-wait config (NEW v2) ─────────────────────────────────────────────────
# Entry is GATED on transient ask dips: wait N observations before trigger,
# then only enter if current ask is within TOLERANCE of min ask seen.
DIP_MIN_OBSERVATIONS = int(  os.environ.get("MOTOR_D_DIP_N",     "3"))      # min ciclos observados
DIP_TOLERANCE        = float(os.environ.get("MOTOR_D_DIP_TOL",   "0.015"))  # ask - min_seen <= 0.015
OBS_WINDOW_S         = int(  os.environ.get("MOTOR_D_OBS_WIN",   "30"))     # ventana observación
# Asset filter — user directive 2026-04-17
ASSET_WHITELIST    = set(
    a.strip().upper()
    for a in os.environ.get("MOTOR_D_ASSETS", "BTC,SOL,XRP").split(",")
    if a.strip()
)

# Mapeo asset → Binance symbol
BINANCE_SYMBOLS = {
    "BTC":  "BTCUSDT",
    "ETH":  "ETHUSDT",
    "SOL":  "SOLUSDT",
    "XRP":  "XRPUSDT",
    "BNB":  "BNBUSDT",
    "DOGE": "DOGEUSDT",
}

# Slug prefix → asset (verificado 2026-04-17 contra gamma API real)
SLUG_ASSETS = {
    "btc-updown":  "BTC",
    "eth-updown":  "ETH",
    "sol-updown":  "SOL",
    "xrp-updown":  "XRP",
    "bnb-updown":  "BNB",
    "doge-updown": "DOGE",
    # HYPE (Hyperliquid) también aparece pero no está en Pyth/Binance → skip
}

LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)
JOURNAL_FILE = LOG_DIR / "motor_d_journal.jsonl"
MAIN_JOURNAL = LOG_DIR / "journal.jsonl"


@dataclass
class SniperCandidate:
    slug:         str
    asset:        str
    condition_id: str
    start_ts:     int       # market open
    end_ts:       int       # market resolution
    yes_token:    str
    no_token:     str


@dataclass
class OracleSnapshot:
    binance: Optional[float]
    pyth:    Optional[float]
    strike:  Optional[float]


class MotorDSniper:
    def __init__(self, clob_client=None, kill_switch=None):
        self.clob_client = clob_client
        self.kill_switch = kill_switch
        self.session: Optional[aiohttp.ClientSession] = None
        self.pyth = PythClient()
        self._tracked: dict[str, SniperCandidate] = {}
        self._entered: set[str] = set()   # slugs ya sniped este ciclo
        self._open_trades: dict[str, dict] = {}  # token_id → trade info
        self._deployed = 0.0
        # v2: per-slug ask history + direction conviction tracking
        # slug → list[(ts, ask_winner, direction)]
        self._ask_obs: dict[str, list[tuple[float, float, str]]] = {}
        self._pnl_session = 0.0   # rolling session PnL for DD halt

    async def run(self) -> None:
        self.session = aiohttp.ClientSession()
        await self.pyth.start(self.session)
        mode = "LIVE" if LIVE_MODE else "PAPER"
        log.info(
            f"[MOTOR_D] booting | mode={mode} | budget=${BUDGET_USDC} "
            f"stake=${STAKE_PER_TRADE} max_concurrent={MAX_CONCURRENT} "
            f"window=T-{ENTRY_WINDOW_MAX}s..T-{ENTRY_WINDOW_MIN}s"
        )
        try:
            while True:
                try:
                    await self._scan_and_evaluate()
                except Exception as e:
                    log.error(f"[MOTOR_D] scan err: {e}")
                await asyncio.sleep(3)  # poll cada 3s (suficiente para ventana 30-90s)
        finally:
            await self.pyth.close()
            if self.session:
                await self.session.close()

    async def _scan_and_evaluate(self) -> None:
        """Descubre mercados Up/Down en ventana de entrada y los evalúa."""
        # DD halt check (v2)
        if self._pnl_session <= -DD_HALT_USDC:
            return
        markets = await self._discover_candidates()
        now = time.time()
        for m in markets:
            secs_left = m.end_ts - now
            if not (ENTRY_WINDOW_MIN <= secs_left <= ENTRY_WINDOW_MAX):
                continue
            # v2: asset whitelist (BTC/SOL/XRP default)
            if m.asset not in ASSET_WHITELIST:
                continue
            if m.slug in self._entered:
                continue
            if len(self._open_trades) >= MAX_CONCURRENT:
                continue
            if self._deployed >= BUDGET_USDC:
                continue
            await self._evaluate_entry(m, secs_left)

    async def _discover_candidates(self) -> list[SniperCandidate]:
        """Fetch active Up/Down crypto markets ending in <= ENTRY_WINDOW_MAX.

        NOTA: gamma API devuelve mercados stale/closed-but-not-marked en los
        primeros 500. Paginamos con offset hasta encontrar los activos reales.
        """
        out: list[SniperCandidate] = []
        data = []
        for offset in range(0, 5000, 500):
            try:
                async with self.session.get(
                    f"{GAMMA_API}/markets",
                    params={
                        "limit":     "500",
                        "closed":    "false",
                        "order":     "endDate",
                        "ascending": "true",
                        "offset":    str(offset),
                    },
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as r:
                    if r.status != 200:
                        break
                    batch = await r.json()
            except Exception as e:
                log.debug(f"[MOTOR_D] discover err: {e}")
                break
            if not batch:
                break
            data.extend(batch)
            if len(batch) < 500:
                break

        now = time.time()
        for m in data:
            slug = m.get("slug", "")
            # match slugs tipo `btc-updown-5m-<ts>`
            asset = None
            for prefix, a in SLUG_ASSETS.items():
                if slug.startswith(prefix):
                    asset = a
                    break
            if not asset:
                continue
            # parse timestamp from slug final segment
            try:
                ts_str = slug.rsplit("-", 1)[-1]
                start_ts = int(ts_str)
            except Exception:
                continue
            # tokens
            outcomes = m.get("outcomes")
            token_ids = m.get("clobTokenIds")
            if isinstance(outcomes, str):
                outcomes = json.loads(outcomes)
            if isinstance(token_ids, str):
                token_ids = json.loads(token_ids)
            if not (outcomes and token_ids and len(outcomes) == len(token_ids) >= 2):
                continue
            yes_idx = no_idx = None
            for i, o in enumerate(outcomes):
                ol = str(o).lower()
                if ol in ("up", "yes"):
                    yes_idx = i
                elif ol in ("down", "no"):
                    no_idx = i
            if yes_idx is None or no_idx is None:
                continue
            end_ts_iso = m.get("endDate") or ""
            try:
                from datetime import datetime
                iso = end_ts_iso[:-1] + "+00:00" if end_ts_iso.endswith("Z") else end_ts_iso
                end_ts = int(datetime.fromisoformat(iso).timestamp())
            except Exception:
                continue
            if end_ts - now > ENTRY_WINDOW_MAX + 30:
                continue   # aún muy temprano
            if end_ts - now < 0:
                continue   # ya resolvió
            out.append(SniperCandidate(
                slug=slug, asset=asset,
                condition_id=m.get("conditionId",""),
                start_ts=start_ts, end_ts=end_ts,
                yes_token=str(token_ids[yes_idx]),
                no_token=str(token_ids[no_idx]),
            ))
        return out

    async def _get_strike_price(self, asset: str, start_ts: int) -> Optional[float]:
        """Fetch Binance 1m kline open at market start timestamp."""
        sym = BINANCE_SYMBOLS.get(asset)
        if not sym:
            return None
        try:
            async with self.session.get(
                BINANCE_KLINE,
                params={
                    "symbol": sym, "interval": "1m",
                    "startTime": start_ts * 1000,
                    "limit": "1",
                },
                timeout=aiohttp.ClientTimeout(total=5),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
                if data and len(data) > 0:
                    return float(data[0][1])   # kline open
        except Exception:
            return None
        return None

    async def _get_binance_now(self, asset: str) -> Optional[float]:
        sym = BINANCE_SYMBOLS.get(asset)
        if not sym:
            return None
        try:
            async with self.session.get(
                BINANCE_REST,
                params={"symbol": sym},
                timeout=aiohttp.ClientTimeout(total=3),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
                return float(data.get("price", 0))
        except Exception:
            return None

    async def _get_clob_ask(self, token_id: str) -> Optional[float]:
        try:
            async with self.session.get(
                f"{CLOB_API}/price",
                params={"token_id": token_id, "side": "sell"},  # sell side = ask for buyer
                timeout=aiohttp.ClientTimeout(total=3),
            ) as r:
                if r.status != 200:
                    return None
                data = await r.json()
                return float(data.get("price", 0))
        except Exception:
            return None

    async def _evaluate_entry(self, m: SniperCandidate, secs_left: float) -> None:
        """v2: 3-oracle consensus + dip-wait gate + EV filter.

        Entry requiere:
          1. Consensus Binance+Pyth sobre dirección (unchanged)
          2. gap >= MIN_GAP_PCT (0.10%)
          3. Ask del winning side dentro de [MIN_ASK_WINNER, MAX_ASK_WINNER]
          4. DIP-WAIT: >= DIP_MIN_OBSERVATIONS readings + ask <= min_seen + DIP_TOLERANCE
          5. EV estimado >= MIN_EV ($0.10 mínimo profit esperado)
          6. Dirección estable en últimas N observations (no flips)
        """
        # 1. Strike (market open)
        strike = await self._get_strike_price(m.asset, m.start_ts)
        if not strike:
            return
        # 2. Binance + Pyth
        binance_px, pyth_px = await asyncio.gather(
            self._get_binance_now(m.asset),
            self.pyth.get_price(m.asset),
        )
        if not binance_px or not pyth_px:
            return
        # 3. Consensus
        binance_up = binance_px > strike
        pyth_up    = pyth_px    > strike
        if binance_up != pyth_up:
            return  # oráculos divergen
        direction = "UP" if binance_up else "DOWN"
        gap_binance = (binance_px - strike) / strike
        gap_pyth    = (pyth_px    - strike) / strike
        gap_min = min(abs(gap_binance), abs(gap_pyth))
        if gap_min < MIN_GAP_PCT:
            return  # gap insuficiente

        # 4. CLOB ask del lado ganador
        winner_token = m.yes_token if binance_up else m.no_token
        winner_side  = "YES" if binance_up else "NO"
        ask = await self._get_clob_ask(winner_token)
        if not ask:
            return

        # ── v2 DIP-WAIT OBSERVATION ─────────────────────────────────────────
        # Record observation (ask, direction) for this slug
        now = time.time()
        obs_list = self._ask_obs.setdefault(m.slug, [])
        obs_list.append((now, ask, direction))
        # prune to OBS_WINDOW_S
        cutoff = now - OBS_WINDOW_S
        obs_list = [o for o in obs_list if o[0] >= cutoff]
        self._ask_obs[m.slug] = obs_list

        # Not enough observations yet — wait
        if len(obs_list) < DIP_MIN_OBSERVATIONS:
            return

        # Direction stability check (last 3 observations must agree)
        last_dirs = [o[2] for o in obs_list[-DIP_MIN_OBSERVATIONS:]]
        if not all(d == direction for d in last_dirs):
            return  # dirección flip → no confiable

        # Range gate + dip gate
        if not (MIN_ASK_WINNER <= ask <= MAX_ASK_WINNER):
            return  # fuera de rango de entrada

        # DIP: ask tiene que estar cerca del mínimo observado en la ventana
        asks_seen = [o[1] for o in obs_list]
        min_ask = min(asks_seen)
        if ask - min_ask > DIP_TOLERANCE:
            return  # ask subió — no estamos en dip

        # 5. EV estimado con WR calibrado al gap
        # WR base 0.65 + bonus por gap (cap 0.85)
        wr_est = min(0.85, 0.65 + (gap_min - MIN_GAP_PCT) * 50)
        ev_per_token = wr_est * 1.0 - (1 - wr_est) * 0.0 - ask
        tokens_to_buy = STAKE_PER_TRADE / ask
        ev_trade = ev_per_token * tokens_to_buy

        # EV gate — no disparar si EV < MIN_EV
        if ev_trade < MIN_EV:
            return

        decision = {
            "ts": now,
            "slug": m.slug,
            "asset": m.asset,
            "direction": direction,
            "winner_side": winner_side,
            "secs_left": round(secs_left),
            "strike": round(strike, 4),
            "binance": round(binance_px, 4),
            "pyth": round(pyth_px, 4),
            "gap_pct": round(gap_min * 100, 3),
            "ask": round(ask, 4),
            "min_ask_seen": round(min_ask, 4),
            "observations": len(obs_list),
            "ev_est": round(ev_trade, 3),
            "wr_est": round(wr_est, 3),
            "mode": "LIVE" if LIVE_MODE else "PAPER",
        }
        log.critical(
            f"[MOTOR_D_SIGNAL] {m.asset} {direction} strike=${strike:.2f} "
            f"bin=${binance_px:.2f} pyth=${pyth_px:.2f} gap={gap_min*100:.2f}% "
            f"ask=${ask:.3f} (min_seen={min_ask:.3f} n={len(obs_list)}) "
            f"secs={secs_left:.0f} wr={wr_est:.2f} ev=${ev_trade:+.2f} [{decision['mode']}]"
        )
        self._entered.add(m.slug)

        if LIVE_MODE and self.clob_client is not None:
            # v2: FOK placement — TODO implementar en siguiente iteración
            # tras validación de paper signals v2
            log.warning(f"[MOTOR_D] LIVE mode habilitado pero placement diferido hasta validar paper v2")

        # Journal the signal (paper or live)
        decision["token_id"] = winner_token
        decision["tokens_intended"] = round(tokens_to_buy, 2)
        self._append_journal(decision)

        # Track for resolution polling
        self._open_trades[winner_token] = {
            **decision, "end_ts": m.end_ts, "stake": STAKE_PER_TRADE,
        }
        self._deployed += STAKE_PER_TRADE

        # Schedule resolution check
        asyncio.create_task(self._track_resolution(m, winner_token, winner_side, ask))

    async def _track_resolution(self, m: SniperCandidate, token_id: str,
                                 winner_side: str, entry_ask: float) -> None:
        """Espera la resolución del mercado y journaleá WIN/LOSS vs estimación."""
        # Wait hasta end + 30s buffer para que Chainlink publique
        await asyncio.sleep(max(0, m.end_ts - time.time() + 30))
        # Fetch resolved market
        try:
            async with self.session.get(
                f"{GAMMA_API}/markets",
                params={"slug": m.slug, "closed": "true"},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as r:
                if r.status != 200:
                    return
                data = await r.json()
        except Exception:
            return
        if not data or not isinstance(data, list):
            return
        market = data[0] if data else {}
        if not market.get("closed"):
            return
        outcome_prices = market.get("outcomePrices")
        if isinstance(outcome_prices, str):
            outcome_prices = json.loads(outcome_prices)
        if not (outcome_prices and len(outcome_prices) >= 2):
            return
        yes_final = float(outcome_prices[0])
        winner_up = yes_final >= 0.5
        we_won = (winner_side == "YES" and winner_up) or (winner_side == "NO" and not winner_up)

        # Record outcome
        tokens_intended = STAKE_PER_TRADE / entry_ask
        pnl = (1.0 - entry_ask) * tokens_intended if we_won else -entry_ask * tokens_intended

        result = {
            "ts": time.time(),
            "slug": m.slug,
            "asset": m.asset,
            "token_id": token_id,
            "winner_side": winner_side,
            "entry_ask": entry_ask,
            "outcome": "WIN" if we_won else "LOSS",
            "pnl": round(pnl, 4),
            "stake": STAKE_PER_TRADE,
            "won": we_won,
            "mode": "LIVE" if LIVE_MODE else "PAPER",
            "strategy": "MOTOR_D",
            "leader": "motor_d",
            "market_type": "crypto_5m",
        }
        log.critical(
            f"[MOTOR_D_RESOLVE] {m.asset} {result['outcome']} pnl=${pnl:+.2f} "
            f"entry=${entry_ask:.3f}"
        )
        self._append_journal(result)
        # Also append to main journal so dashboard sees it
        try:
            main_entry = {
                "ts":              time.time(),
                "leader":          "motor_d",
                "market_type":     "crypto_5m",
                "token_id":        token_id,
                "title":           m.slug,
                "entry_price":     entry_ask,
                "exit_price":      1.0 if we_won else 0.0,
                "size_usdc":       STAKE_PER_TRADE,
                "pnl":             round(pnl, 4),
                "won":             we_won,
                "p_win_estimated": 0.70,
                "strategy":        "MOTOR_D",
                "note":            result["outcome"],
            }
            MAIN_JOURNAL.parent.mkdir(parents=True, exist_ok=True)
            with MAIN_JOURNAL.open("a", encoding="utf-8") as f:
                f.write(json.dumps(main_entry) + "\n")
        except Exception as e:
            log.warning(f"[MOTOR_D] main journal write err: {e}")
        # Release budget + update session PnL (DD halt tracking)
        self._deployed = max(0.0, self._deployed - STAKE_PER_TRADE)
        self._pnl_session += pnl
        self._open_trades.pop(token_id, None)
        # Halt notification
        if self._pnl_session <= -DD_HALT_USDC:
            log.critical(f"[MOTOR_D_DD_HALT] session pnl ${self._pnl_session:+.2f} <= -${DD_HALT_USDC} — PAUSING entries")

    def _append_journal(self, entry: dict) -> None:
        try:
            with JOURNAL_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            log.warning(f"[MOTOR_D] journal err: {e}")
