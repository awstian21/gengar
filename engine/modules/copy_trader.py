"""
Copy Trader — monitorea wallets líderes y replica sus trades BTC Up/Down.

Mejoras cuantitativas v2:
  - Sizing por Criterio de Kelly con Capital Lock-up Penalty (k dinámico)
  - p_fill estimado desde profundidad del order book + latencia RPC
  - Validación de edge neto tras deducir gas de Polygon
  - Detección de arbitraje de suma-cero (YES + NO < $1.00)
  - Fetch de fecha de expiración del mercado para penalizar lock-up

Fórmula de sizing:
    f* = (p_fill · B - (1 - p_fill) · L) / B
    size_usdc = f* · k(days_to_expiry) · bankroll

Gestión de riesgo:
  - MAX_TRADE_USDC como hard cap sobre Kelly
  - MAX_OPEN_USDC como límite de exposición simultánea
  - Gas check: si gas > edge neto → abort
  - Nunca copiar trades que ya resolvieron (price >= 0.95)
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from engine.modules.trade_journal import TradeJournal, JournalEntry, classify_market

import aiohttp
from eth_account import Account
from web3 import Web3
from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType

from core.config import CONFIG
from core.event_bus import bus

# ── Telegram directo (sin Redis) ──────────────────────────────────────────────
async def _tg(msg: str) -> None:
    """Envía notificación a Telegram directo vía HTTP. Fire-and-forget."""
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
from engine.modules.risk_manager import KillSwitch
from engine.modules.kelly_engine import (
    KellyParams, compute_kelly, estimate_p_fill, evaluate_arb,
    get_bayesian_p_win,   # QUANT_UPGRADE v1
    get_range_win_prob,   # PARQUET_WIN_PROB v1
)
from engine.modules.gas_oracle import GasOracle
from engine.modules.chain_watcher import ChainWatcher
from engine.modules.tg_commands import TG_STATE, record_win, record_loss

# ── Contratos Polymarket en Polygon ───────────────────────────────────────────
_CTF_ADDR        = Web3.to_checksum_address("0x4D97DCd97eC945f40cF65F87097ACe5EA0476045")
_COLLATERAL      = Web3.to_checksum_address("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174")
_NEG_RISK_ADDR   = Web3.to_checksum_address("0xd91E80cF2E7be2e162c6513ceD06f1dD0dA35296")
_NEG_RISK_ABI    = [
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
_CTF_ABI    = [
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

# ── Wallets líderes ───────────────────────────────────────────────────────────
# v2 — Recomposición 2026-04-07 basada en análisis estadístico de 493 wallets
#
# ELIMINADOS (dead weight):
#   bonereader  → cripto 5-min puro, nunca produce señal de sports/politics
#   wallet2     → no en leaderboard actual, 0 trades en journal
#   newleader   → no en leaderboard actual, 0 trades en journal
#
# AÑADIDOS (verificados en elite_traders.json, avg trade <$2K = no mueven mercado):
#   rank146     → Turkish Süper Lig + EPL, activo hace 17min, avg $224/trade
#   rank89      → Champions League (ManCity/Liverpool), avg $611/trade
#   rank97      → Serie A + EPL (Fiorentina/Milan/Manchester United), avg $228/trade
#
# AJUSTADOS:
#   swisstony   → budget $15→$10 (caído del leaderboard, monitoreando)
#   rank450     → budget $12→$15 (performer verificado, genera señales reales)
#   rank435     → budget $15→$18 (mejor WR del grupo, NBA + lower-leagues)
LEADERS = [
    # ── KS per-leader FORMULA (2026-04-24) ──────────────────────────────────
    # daily_loss_limit = max(budget × 0.30, 2 × max_trade_usdc) salvo:
    #   - experimentales (Lucky) → max 67% budget (dejar variance capture)
    #   - mini leaders (≤$3 budget) → 50% budget (single bet kills otherwise)
    # Global KS: CONFIG.max_daily_loss_usdc = $10/día (6% de $155 bankroll)
    # Orden de aplicación: per-leader KS pausa ese leader; global KS detiene todo.
    # ── 2026-04-24 AUDITORÍA SURVIVORSHIP BIAS ──────────────────────────────
    # /closed-positions solo muestra top wins. Cross-reference con /activity
    # BUY + REDEEM reveló PnL real MUY diferente al claimed:
    #   rank146: REAL -$56,587 (ROI -39.2%)  ❌ — DESACTIVADO
    #   rank89:  REAL -$19,264 (ROI -16.0%)  ❌ — DESACTIVADO
    #   rank97:  REAL +$388 (ROI +6.0%)      ✓ — mantenido budget reducido
    # {
    #     "name":        "rank146",
    #     "wallet":      "0x38807741f9f8a18dd257286e7539b3175be5ab7d",
    #     "budget_override": 10.0,
    # },
    # {
    #     "name":        "rank89",
    #     "wallet":      "0x9902cc1ffb582e079c902380b655fdc3afb534b3",
    #     "budget_override": 15.0,
    # },
    {
        "name":        "rank97",      # Audit 2026-04-24: ROI real +6.0% (marginal positivo)
        "wallet":      "0x5eeb2911bf927d7ded5fccf150293105ef7e01b2",
        "only_asset":  None,
        "max_age_s":   1800,
        "max_slippage": 0.18,
        "budget_override": 5.0,       # reducido $12→$5 post-audit
        "paper":       True,
        "daily_loss_limit": 2.00,     # 40% del budget
    },
    # swisstony eliminado 2026-04-17: WR live -$5.16 neto, sustituido por GENGAR budget
    {
        "name":        "rank450",     # WR=95.8% | $34K PNL | EU lower-leagues + spreads
        "wallet":      "0x50e9c0d387c3889eb457d0d0071fcd258e055efe",
        "only_asset":  None,
        "max_age_s":   3600,
        "max_slippage": 0.15,
        "budget_override": 8.0,       # escalado $1.50→$8 | PAPER
        "paper":       True,
        "daily_loss_limit": 2.50,     # 31% del budget
    },
    {
        "name":        "rank435",     # WR=97.6% | $32K PNL | NBA + EU lower-leagues
        "wallet":      "0xe6a3e2f9af2bc666692a6da98009659ad8aa04be",
        "only_asset":  None,
        "max_age_s":   3600,
        "max_slippage": 0.15,
        "budget_override": 10.0,      # escalado $1.50→$10 | PAPER (mejor WR del grupo)
        "paper":       True,
        "daily_loss_limit": 3.00,     # 30% del budget
    },
    # ── GENGAR top 7 wallets — budget 2x 2026-04-17 (validado +$71 en 46 trades) ──
    # Backtest GENGAR 100M trades: WR=1.00, Sharpe MC>51, Kelly>0.97, p_ruin=0
    # Live audit: +$71.09 en 46 trades (WR 50%) — principal fuente de ganancia.
    # Budget subido $1→$2 (top1-6) y $1.5→$3 (top7 whale) tras milestone validado.
    # 2026-04-24 RE-AUDIT — agent anterior tenía cálculo INCORRECTO.
    # Método directo: sum(price×size de BUYs) vs sum(usdcSize de REDEEMs) por conditionId.
    # gengar_top1: ROI +355% (+$789, 137 resolved, 1.5% hedge = DIRECCIONAL)  ⭐⭐⭐
    # gengar_top3: ROI +28.5% (+$883, 251 resolved, 76% hedge)  ⭐
    # gengar_top4: ROI +17.4% (+$820, 906 resolved, 78% hedge)  ✓
    # gengar_top5: ROI +84.2% (+$1374, 157 resolved, 17% hedge) ⭐⭐
    # gengar_top6: ROI +171% (+$667, 208 resolved, 3% hedge = DIRECCIONAL) ⭐⭐
    # gengar_top7: ROI +72.4% (+$10K, 58 resolved, 19% hedge) ⭐⭐
    {
        # 2026-04-26 AUDIT MATEMÁTICO: revertir RE-AUDIT inflado.
        # Claimed +355% (re-audit con phantom redeems en 3000-event window).
        # Deep-analysis cross-referenced TRUE ROI: -17.4% (NEGATIVE EV).
        # Budget $10 → $0.01 paper effective. Mantenemos polling para data.
        "name":        "gengar_top1",
        "wallet":      "0x2055b6a642839e86644d381c619aabc0afec1d9d",
        "only_asset":  None,
        "max_age_s":   120,
        "max_slippage": 0.20,
        "budget_override": 0.01,       # PAPER (era $10, true ROI -17.4%)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_GTOP1",
        "max_concurrent_override": 1,
        "price_range_override":    (0.10, 0.95),
        "daily_loss_limit":        0.05,  # KS instant
        "poll_s_override":         0.5,
    },
    {
        # 2026-04-27 AUDIT v2 (cashflow-only + slug-based): TRUE ROI -4.9% (N=1276, ~3σ).
        # Survivorship-bias bug en legacy audit ocultaba pérdida real. KILL.
        "name":        "gengar_top2",
        "wallet":      "0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246",
        "only_asset":  None,
        "max_age_s":   600,
        "max_slippage": 0.20,
        "budget_override": 0.01,        # PAPER (era $2, true ROI -4.9%)
        "daily_loss_limit": 0.05,       # KS instant
    },
    {
        # 2026-04-27 AUDIT v2 (cashflow-only + slug-based): TRUE ROI -7.6%, hedge 41.6%.
        # Survivorship-bias bug ocultaba pérdida + hedge bot pattern. KILL.
        "name":        "gengar_top3",
        "wallet":      "0xaf2ebcdfadc60f8c56549d2663ce05fc3d66dd28",
        "only_asset":  None,
        "max_age_s":   120,
        "max_slippage": 0.20,
        "budget_override": 0.01,        # PAPER (era $5, true ROI -7.6%)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_GTOP3",
        "max_concurrent_override": 1,
        "price_range_override":    (0.10, 0.95),
        "daily_loss_limit":        0.05,  # KS instant
        "poll_s_override":         0.5,
    },
    {
        # 2026-04-27 AUDIT v2 (cashflow-only + slug-based): TRUE ROI -0.96%, hedge 49%.
        # Negative EV after fees, also hedge bot pattern. KILL.
        "name":        "gengar_top4",
        "wallet":      "0x636a7413ab8cee5e5689c038aeb5abc432e41140",
        "only_asset":  None,
        "max_age_s":   180,             # 15m markets, más tiempo
        "max_slippage": 0.20,
        "budget_override": 0.01,        # PAPER (era $5, true ROI -0.96%)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_GTOP4",
        "max_concurrent_override": 1,
        "price_range_override":    (0.30, 0.65),
        "daily_loss_limit":        0.05,  # KS instant
        "poll_s_override":         0.5,
    },
    {
        # 2026-04-27 AUDIT v2 (cashflow-only + slug-based + currentValue):
        # TRUE ROI +19.23% / DIR ROI +23.66% / N=221 / WR Wilson lo 50.01% / hedge 9.7%.
        # ÚNICO leader genuinamente +EV post-bug-fix. Subimos $3 → $5.
        "name":        "gengar_top5",
        "wallet":      "0x0a67dce598eded48079fa02d3fa9745cd08988e2",
        "only_asset":  None,
        "max_age_s":   120,
        "max_slippage": 0.20,
        "budget_override": 5.00,        # único viable (era $3, true DIR ROI +23.66%)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_GTOP5",
        "max_concurrent_override": 2,
        "price_range_override":    (0.10, 0.95),
        "daily_loss_limit":        2.00,  # 40% de $5
        "poll_s_override":         0.5,
    },
    {
        # 2026-04-26 AUDIT MATEMÁTICO: revertir RE-AUDIT inflado.
        # Claimed +171% era PHANTOM REDEEM (RE-AUDIT incorrecto).
        # Deep-analysis cross-referenced TRUE ROI: -1.3% (NEGATIVE/break-even).
        # Budget $8 → $0.01 paper effective.
        "name":        "gengar_top6",
        "wallet":      "0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc",
        "only_asset":  None,
        "max_age_s":   120,
        "max_slippage": 0.20,
        "budget_override": 0.01,        # PAPER (era $8, true ROI -1.3%)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_GTOP6",
        "max_concurrent_override": 1,
        "price_range_override":    (0.10, 0.95),
        "daily_loss_limit":        0.05,
        "poll_s_override":         0.5,
    },
    {
        # GTOP7 — DESACTIVADO 2026-04-25 tras 486 señales 0 fills:
        # Patrón actual: bet contrarian DOWN @ 0.23 cuando market resuelve UP
        # → 100% rejected por "precio extremo 0.99" (correctamente).
        # Histórico +72.4% ROI ya no se materializa, edge parece decaído.
        # Budget $0.01 = paper effective. Re-auditar en 30 días.
        "name":        "gengar_top7",
        "wallet":      "0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7",
        "only_asset":  None,
        "max_age_s":   120,
        "max_slippage": 0.20,
        "budget_override": 0.01,          # DESACTIVADO (era $15)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_GTOP7",
        "max_concurrent_override": 1,
        "price_range_override":    (0.10, 0.95),
        "daily_loss_limit":        0.05,  # KS instantáneo
        "poll_s_override":         0.5,   # sigue logueando para data
    },
    # ── fin GENGAR top 7 ─────────────────────────────────────────────────────
    # ── SCIENCE_SPEC_A — NEW PAPER LEADER 2026-04-27 ───────────────────────
    # Discovery: multi-sector hunt round 4, especialista politics+tech+geopolitics+macro.
    # AUDIT v2 (cashflow-only + slug-based + currentValue):
    #   N=148 resolved, DIR ROI +39.9%, WR 61.5% [Wilson 95% 53.5%-68.7%],
    #   hedge ratio 4.9%, avg ticket $6.13, days_since_last_buy 0.5 (ACTIVE).
    # Tier: $50K wallet ($9012 open positions) → portfolio-style trader.
    # Top wins: ChatGPT outage (+$430), Crude oil $120 (+$349), Iran-Bahrain (+$136),
    #   crude oil $130 (+$135), Republicans NY-21 (+$131), Alphabet 2nd largest (+$95).
    # Caveats:
    #   - Mezcla algunos hedges (~5%) — leg-filter no implementado todavía
    #   - Mucho intra-mercado SELL → copy infra debe handle exits (allow_event_overlap=True)
    #   - Categorías diversas (politics 39%, tech 15%, oil/macro, geo)
    # Plan: PAPER 14 días. Si N≥30 con DIR ROI sostenido >25% → promote a $3 LIVE.
    {
        "name":        "science_spec_a",
        "wallet":      "0x8b4410e877fa826c7e986dfb30a5be73d72163fb",
        "only_asset":  None,
        "max_age_s":   3600,                          # 1h — markets de días, ok delay
        "max_slippage": 0.18,
        "budget_override": 0.01,                      # PAPER tier ($0.01 effective)
        "allowed_types_override":  {"other", "weather", "tech"},  # excluir crypto_5m, sports
        "allow_event_overlap":     True,              # él sí escala mismo cid
        "strategy_tag":            "COPY_SCIENCE",
        "max_concurrent_override": 3,                 # múltiples markets en paralelo
        "price_range_override":    (0.10, 0.90),      # opera amplio
        "daily_loss_limit":        0.05,              # KS instant (paper)
        "poll_s_override":         60.0,              # slow poll, no es 5m
        "max_days_to_expiry":      30.0,              # max 30 días resolución
    },
    # ── LUCKY — EXPERIMENTAL 2026-04-24 (budget $3 después audit) ───────────
    # Contradicción aparente:
    #   - Histórico wallet (1000+ trades): ROI real -45.6% ($-8,608)
    #   - Nuestros 5 trades hoy (muestra chica): 3W/2L, +$5.51, 60% WR
    # Posible que nuestros filtros [0.15, 0.85] excluyan sus peores trades.
    # Experimental: $3 budget + KS diario $2 para acumular 30+ trades y concluir.
    # Si WR<50% o pérdidas en 30 trades → desactivar definitivamente.
    {
        "name":        "lucky",
        "wallet":      "0xd4253cf046d1e7080c2bab443737710d55a9c0e4",
        "only_asset":  None,
        "max_age_s":   60,
        "max_slippage": 0.20,
        # 2026-04-24 23:XX UTC — DESACTIVADO tras 0W/3L consecutive
        # (-$4.60 en últimos 3 trades hoy: ETH 12:19, SOL 20:31, SOL 21:48)
        # Histórico wallet -45.6% ROI confirmando en nuestra muestra.
        # Budget a $0.01 = paper effective. Seguimos logueando signals vía
        # MilestoneAlerter. Re-activar cuando N=30 validation dispare.
        "budget_override": 0.01,                    # DESACTIVADO (era $3)
        "allowed_types_override":  {"crypto_5m", "other"},
        "allow_event_overlap":     True,
        "strategy_tag":            "COPY_LUCKY_EXP",
        "max_concurrent_override": 1,                # minimo (era 2)
        "price_range_override":    (0.15, 0.85),
        "daily_loss_limit":        0.05,             # stop at 5c (era $2)
        "poll_s_override":         0.5,              # sigue detectando para data
    },
    # ── JoeTheMeteorologist — WEATHER SHADOW-COPY (2026-04-24) ──────────────
    # Especialista weather con on-chain portfolio $8,441.24, 400/500 BUYs weather,
    # avg ticket $1.55 (retail-friendly), ROI histórico weather sub-book +643% real.
    # Ver research/shadow_watch_candidates.md + WALLET_ANALYSIS_KNOWLEDGE_BASE.md
    # Restricción: allowed_types={"weather"} — solo weather sub-book, el resto
    # de su actividad (earthquakes/health markets) requiere validación separada.
    # Poll cada 30s (no hot leader — mercados weather resuelven en 24-48h).
    {
        "name":        "joemeteorologist",
        "wallet":      "0x1838cca016850ac7185a9b149fe7d0bd2d6629b4",
        "only_asset":  None,
        "max_age_s":   7200,                         # 2h — weather es lento, ok copiar con delay
        "max_slippage": 0.15,                        # tight slippage en weather
        "budget_override": 3.00,                     # experimental, pequeño
        "allowed_types_override":  {"weather"},      # SOLO weather, resto pendiente
        "allow_event_overlap":     True,             # él escala en mismo mercado
        "strategy_tag":            "COPY_JOEMET",    # tag para logs propios
        "max_concurrent_override": 3,                # permite seguir su DCA pattern
        "price_range_override":    (0.08, 0.92),     # él bet longshots Y favorites
        "daily_loss_limit":        1.50,             # 50% budget (weather es volátil)
        "poll_s_override":         30.0,             # slow poll — weather no es crypto 5m
        # 2026-04-24 23:XX UTC — añadido tras Joe copió "hottest year 2026"
        # que resuelve diciembre (8 meses atascado). Solo copiar weather
        # corto. 2026-04-25: 3→7 días tras 670 SKIPs por max_days (97%
        # señales rechazadas). 7 días captura weather diario+semanal sin
        # quedarse en markets mensuales/anuales.
        "max_days_to_expiry":      7.0,              # máx 7 días hasta resolución
    },
]

# ── Plan de capital ────────────────────────────────────────────────────────────
#
#  Estructura:
#   - $20 base por líder (ambos activos)
#   - Resto ON HOLD hasta alcanzar cada hito
#   - Cada hito desbloquea $20 extra al líder con mejor P&L
#   - Reserva mínima: max(30% del balance, floor por hito)
#
# ── Capital allocation v9 ─────────────────────────────────────────────────────
#
#  Total bankroll: $149.84
#  AUTO_BTC:  $100.00 (67%) — best performer, 83% WR, +$2.73 PnL
#  Remaining: $49.84 split below based on backtest performance:
#
#  Sports copy:    15W/10L WR=60% PnL=-$4.69 → REDUCED, $2/trade, $20 total
#  Elite copy:     untested → minimal $10 total ($0.50/wallet)
#  ARB/WHALE:      zero-risk or high-edge → $10
#  WEEKLY_CRYPTO:  0 trades so far → $5
#  Reserve:        ~$5 buffer for gas
#
CAPITAL_PLAN = {
    "base_budget": 1.00,       # v3: $1.00 per leader (5 activos + swisstony $0.50 = $5.50 max)
    "unlock_per_milestone":  5.0,
    "milestones":            [200, 300, 500, 1000],
    "reserve_pct":           0.10,    # 10% reserve on copy budget only
    "reserve_floors":        [],
}

# ── Reglas de protección de capital ───────────────────────────────────────────
CAPITAL_RULES = {
    "hard_reserve_pct":   0.10,   # 10% of copy budget reserved
    "max_deployed_pct":   0.90,   # 90% deployable
    "per_trade_max_pct":  0.03,   # 3% of copy budget per trade (~$1.50 max) — reducido de 5%
    "stop_loss_balance":  5.00,   # stop copy if copy-budget drops below $5
    "max_open_positions": 4,      # max 4 copy positions at once — reducido de 5
    "max_per_type":       2,      # max 2 del mismo tipo simultáneo — reducido de 3
    "max_per_leader":     1,      # 1 position per leader (no averaging down)
    "drawdown_pause":     0.15,   # pause if session PnL < -15% of copy budget — más estricto
    # Hard caps de gasto total (previene acumulación silenciosa)
    "max_daily_spend":    15.00,  # máx $15 gastado en nuevas posiciones por día
    "max_total_deployed": 55.00,  # 2026-04-24 re-audit: $35→$55 (más leaders confirmados ganadores)
}

# ── Parámetros de riesgo ──────────────────────────────────────────────────────
RISK = {
    "max_trade_usdc":      1.00,      # v3: $1.00 max per copy trade (reducido de $1.50)
    "min_price":           0.35,      # 2026-04-23: 0.55→0.35 — hist [0.35,0.55) = 12W/3L (80% WR, +$43.09)
    "max_price":           0.92,
    "max_slippage":        0.20,
    "min_size":            5.0,
    "poll_s":              2,
    "data_api":            "https://data-api.polymarket.com",
    "gamma_api":           "https://gamma-api.polymarket.com",
    "monitor_interval_s":  30,
    # Kelly
    "kelly_max_fraction":  0.08,      # conservative — sports has negative EV historically
    "stop_loss_fraction":  0.50,
}

# ── Fee-aware EV filter ────────────────────────────────────────────────────────
# Polymarket taker fee — por categoría (doc oficial, april 2026)
# Formula real: fee = C × feeRate × p × (1-p)
# Simplificado con C=usdc/p: fee = usdc × feeRate × (1-p)
# EV corregido: EV = usdc × (p_win/price - 1 - feeRate×(1-price)) - gas
_TAKER_FEES = {
    "crypto":      0.072,  # 7.2%
    "sports":      0.030,  # 3.0%
    "politics":    0.040,  # 4.0%
    "finance":     0.040,  # 4.0%
    "tech":        0.040,  # 4.0%
    "mentions":    0.040,  # 4.0%
    "geopolitics": 0.000,  # 0.0%
    "economics":   0.050,  # 5.0%
    "culture":     0.050,  # 5.0%
    "weather":     0.050,  # 5.0%
    "other":       0.050,  # 5.0% (default)
}

def _fee_rate(market_type: str) -> float:
    return _TAKER_FEES.get((market_type or "other").lower(), 0.050)
MIN_EV_USDC    = 0.05   # threshold absoluto para otros tipos (stake ≥ $1)
MIN_EV_PCT_SPORTS = 0.015  # sports: EV ≥ 1.5% del stake (proporcional al budget $0.50)
                           # Justificacion: fee sports = 3% × (1-price) → 0.36-0.75% en golden zone
                           # Con WR=91% y price=0.80: EV=13.1% stake → muy por encima del 1.5%
                           # Con WR=91% y price=0.88: EV=3.0% stake → pasa 1.5%
                           # Breakeven WR por precio (fee 3%):
                           #   p=0.75 → BE=75.56% | p=0.80 → BE=80.48%
                           #   p=0.85 → BE=85.38% | p=0.88 → BE=88.32%
# ── Budget máximo de sports ───────────────────────────────────────────────────
SPORTS_MAX_BUDGET  = 10.0   # máx $10 desplegados en sports simultáneamente
                            # Limitado hasta demostrar 30 wins con WR ≥ 70%


class CopyTrader:
    name = "copy_trader"

    def __init__(self, client: ClobClient, bankroll: float, kill_switch: KillSwitch,
                 log_hub=None):
        self.client   = client
        # _static_bankroll is the value at startup (fallback if live query fails)
        self._static_bankroll = bankroll
        self.ks       = kill_switch
        self._log_hub = log_hub

        # Gas Oracle (lazy)
        self._w3: Optional[Web3] = None
        self._gas_oracle: Optional[GasOracle] = None

        # Capital tracking
        self._spent:          dict[str, float] = {L["name"]: 0.0 for L in LEADERS}
        self._pnl_by_leader:  dict[str, float] = {L["name"]: 0.0 for L in LEADERS}
        # Daily PnL per-leader tracking — para enforce daily_loss_limit override (Lucky $4/día)
        self._pnl_leader_today: dict[str, float] = {L["name"]: 0.0 for L in LEADERS}
        self._pnl_leader_day:   str               = ""   # fecha YYYY-MM-DD del último reseteo
        self._trade_leader:   dict[str, str]   = self._load_trade_leader()  # token_id → leader name (persiste en disco)
        self._milestones_hit: int              = 0
        self._open_usdc:      float            = 0.0
        self._pnl_session:    float            = 0.0
        # FIX 2026-04-26 (audit): asyncio lock para budget state
        # Prevents race condition: 12 parallel leader workers reading
        # self._open_usdc + self._spent without serialization. Worst-case
        # double-spend was $12/cycle (8% bankroll). Lock cost: <1ms/trade.
        self._budget_lock:    asyncio.Lock     = asyncio.Lock()

        self._session:        Optional[aiohttp.ClientSession] = None
        self._seen_trades:    set[str] = set()
        self._seen_tokens:    set[str] = set()
        # Cache de tokens ya vistos a precio fuera de rango (>0.90 o <min).
        # Evita llamar HTTP /book para cada señal del mismo token resuelto.
        # TTL 10 min: se auto-expira para no bloquear re-entradas legítimas.
        self._stale_tokens:   dict[str, float] = {}   # token_id -> ts_expiry
        self._monitor_closed: set[str] = self._load_monitor_closed()
        self._journaled_resolved: set[str] = set()  # dedup: tokens ya journaled como WIN/LOSS
        # Tokens ya comprados por leader — evita entrar al mismo mercado 2 veces
        self._leader_tokens:  dict[str, set[str]] = {L["name"]: set() for L in LEADERS}
        # Pyramiding tracking: entry price por token + tokens ya piramiados
        self._entry_prices:   dict[str, float]    = {}   # token_id -> our entry price
        self._pyramid_done:   set[str]            = set()  # tokens ya piramiados (1 vez max)

        # Caché de info de mercados
        self._market_cache:    dict[str, dict] = {}
        self._market_cache_ts: float           = 0.0

        # Journal de aprendizaje
        self._journal = TradeJournal()

        # Per-leader consecutive loss tracking — reduce stake after 3 consec losses
        self._leader_consec_losses: dict[str, int] = {L["name"]: 0 for L in LEADERS}

        # PNR: historial de precios para detección de velocity (Criterio A)
        # token_id → [(timestamp, price), ...]  (últimos 10 min)
        self._price_snapshots: dict[str, list] = {}   # # PNR_MODEL v2

    # ── Capital management ────────────────────────────────────────────────────

    @property
    def bankroll(self) -> float:
        """
        Live bankroll = CLOB cash + open positions, refreshed every 5 min by
        core.live_bankroll. Falls back to the startup value if the live
        source is empty (never returns 0 unless both the env default and the
        live source are truly zero).
        """
        try:
            from core import live_bankroll
            live = live_bankroll.get_live_bankroll()
            if live > 0:
                return live
        except Exception:
            pass
        return self._static_bankroll

    def _total_balance(self) -> float:
        return self.bankroll + self._pnl_session

    def _reserve_floor(self, balance: float) -> float:
        for threshold, floor in CAPITAL_PLAN["reserve_floors"]:
            if balance >= threshold:
                return floor
        return 0.0

    def _reserve(self, balance: float) -> float:
        return max(balance * CAPITAL_PLAN["reserve_pct"],
                   self._reserve_floor(balance))

    def _deployable(self) -> float:
        bal = self._total_balance()
        return max(0.0, bal - self._reserve(bal))

    def _best_leader(self) -> Optional[str]:
        if not any(v != 0 for v in self._pnl_by_leader.values()):
            return None
        return max(self._pnl_by_leader, key=lambda k: self._pnl_by_leader[k])

    def _effective_budget(self, leader: dict) -> float:
        """Budget total ajustado por win rate rolling del journal."""
        if "budget_override" in leader:
            base = leader["budget_override"]
        else:
            base  = CAPITAL_PLAN["base_budget"]
            bonus = 0.0
            if self._milestones_hit > 0 and leader["name"] == self._best_leader():
                bonus = self._milestones_hit * CAPITAL_PLAN["unlock_per_milestone"]
            base = base + bonus

        # Multiplicador dinámico basado en win rate (backtest: WR 65.7% mid-range)
        mult = self._journal.budget_multiplier(leader["name"])
        if mult != 1.0:
            logging.debug(
                f"[JOURNAL] {leader['name']} budget x{mult:.1f} "
                f"(WR={self._journal.win_rate(leader['name']):.0%})"
            )
        raw = base * mult
        return min(raw, self._deployable())

    def _check_milestones(self):
        bal = self._total_balance()
        new_hits = sum(1 for m in CAPITAL_PLAN["milestones"] if bal >= m)
        if new_hits > self._milestones_hit:
            best = self._best_leader()
            for m in CAPITAL_PLAN["milestones"][self._milestones_hit:new_hits]:
                logging.info(
                    f"[CAPITAL] Hito ${m} alcanzado! "
                    f"Desbloqueando +${CAPITAL_PLAN['unlock_per_milestone']:.0f} "
                    f"para '{best or 'mejor lider'}'"
                )
            self._milestones_hit = new_hits

    # ── Filtros estadísticos (backtest-driven) ────────────────────────────────

    # Journal real 32 trades (2026-04-03..09): cumulative PnL por MIN_COPY_PRICE:
    #   0.55 → WR 70% PnL -$3.69   |  0.60 → WR 76% PnL -$0.20
    #   0.65 → WR 92% PnL +$5.09   |  0.70 → WR 91% PnL +$1.88
    # Bucket [0.55,0.65): 25-33% WR, -$8.78 neto. 0.65 es el punto optimo
    # donde el edge emerge (4 buckets consecutivos >=80% WR desde ahi).
    _MIN_COPY_PRICE     = 0.35      # 2026-04-23: 0.60→0.35 — recuperar rango rentable [0.35,0.55) en journal histórico
    _MAX_COPY_PRICE     = 0.92      # raised: RISK max_price now 0.92 for O/U
    _MAX_OPEN_POSITIONS = CAPITAL_RULES["max_open_positions"]   # 8
    _MAX_OPEN_PER_TYPE  = CAPITAL_RULES["max_per_type"]         # 5
    _MAX_PER_LEADER     = CAPITAL_RULES["max_per_leader"]       # 2
    _DRAWDOWN_PAUSE_PCT = CAPITAL_RULES["drawdown_pause"]       # 0.15

    # Copy Trading v3 — solo categorias con EV positivo demostrado
    # Matematica: breakeven_WR(p) = (p + fee) / 1.0  → a price=0.65, BE=66.3%
    # Sports prior WR = 0.42 + 0.52*price → a price=0.65 → 75.8% (supera BE)
    # GENGAR backtest: sports cap en 0.72 — ep>0.72 (Sarpsborg) genera tail risk desproporcionado
    #   5 trades ep>0.72 en 24: 1 perdida grande (-$7.70) + 4 wins (+$4.08) = -$3.62 neto
    #   Filtro en 0.72 proyecta +$15.08 de mejora en 100 trades (Monte Carlo 10K sims)
    # Politics WR = 0.58 → con min_price=0.65, politics queda fuera de rango (WR < BE)
    # Crypto_5m WR = 0.48 → negativo en price > 0.47 → SIEMPRE EXCLUIDO
    # Other WR prior = 0.52 → Kelly filtra automaticamente segun p_win real del lider
    # v5 2026-04-14: sports RE-HABILITADO con filtro crítico de market type
    # HALLAZGO PARQUET (295K trades, top-20 traders):
    #   MONEYLINE  [0.75-0.88]: WR=91-96%, EV=+$6-20/trade ← GOLDEN ZONE
    #   OVER/UNDER [0.70-0.85]: WR=10-12%, EV=-$8-10/trade ← CATASTRÓFICO (prohibido)
    #   La razón de las pérdidas anteriores: O/U a precio>0.65 con WR ~12%
    #   Fix: permitir sports SOLO si es moneyline O si es O/U con precio <0.65
    # ── Sports validation budget ──────────────────────────────────────────────
    # Fase 1: $0.50/trade max en sports hasta demostrar ≥30 wins con WR ≥ 70%
    # Fase 2: upgrade automático a $1.00/trade cuando se alcance el umbral
    SPORTS_VALIDATION_MAX  = 0.50    # max USDC por trade en fase de validación
    SPORTS_WIN_THRESHOLD   = 30      # wins requeridos para upgrade a Fase 2
    SPORTS_WR_THRESHOLD    = 0.70    # WR mínimo para upgrade a Fase 2
    # Moneyline golden zone [0.75-0.88] tiene WR=91-96% en parquet 295K trades
    SPORTS_MIN_PRICE_VAL   = 0.75    # durante validación: solo golden zone
    _ALLOWED_TYPES     = {"crypto_5m", "other"}   # 2026-04-23: crypto_5m desbloqueado — pre-04-17 WR=88% +$52.68 en 25 trades (gengar_top1-7 especialistas)
    _POLITICS_MAX_PRICE = 0.55   # politics WR=58% pierde ventaja sobre price>0.55
    _SPORTS_MAX_PRICE   = 0.88   # moneyline golden zone: 0.75-0.88, WR=91-96%
    _OU_MAX_PRICE       = 0.65   # O/U CATASTROPHIC at price>0.65 (WR=10-12% parquet)
    # Sarpsborg -$7.70 era DRAW a 0.77 — filtrar por keyword 'draw'/'empate'
    _DRAW_MAX_PRICE     = 0.68   # draw markets: tail risk especifico (late goal flip)

    def _should_copy(self, leader: dict, title: str, price: float) -> tuple[bool, str]:
        """
        Copy Trading v5 — filtro EV-positivo con market-type crítico.

        Solo ejecuta si:
          1. Tipo de mercado en {sports, other}  (crypto excluido)
          2. Precio dentro del rango rentable por tipo
          3. SPORTS: MONEYLINE en [0.60-0.88] O Over/Under en [0.60-0.65] SOLAMENTE
             → Parquet 295K trades: O/U a precio>0.65 tiene WR=10-12% (catastrófico)
             → MONEYLINE a precio 0.75-0.88 tiene WR=91-96% (golden zone)
          4. WR del lider en este tipo >= breakeven (si hay >= 10 trades)
        """
        # Filtro de precio — per-leader override (p.ej. Lucky usa [0.10, 0.95])
        _price_range = leader.get("price_range_override")
        if _price_range:
            _min_p, _max_p = _price_range
            if not (_min_p <= price <= _max_p):
                return False, f"precio {price:.2f} fuera de rango leader [{_min_p:.2f}, {_max_p:.2f}]"
        else:
            if not (self._MIN_COPY_PRICE <= price <= self._MAX_COPY_PRICE):
                return False, f"precio {price:.2f} fuera de rango global"

        mtype = classify_market(title)

        # Solo tipos con EV positivo demostrado — override per-leader para casos como Lucky (crypto_5m)
        allowed_types = leader.get("allowed_types_override", self._ALLOWED_TYPES)
        if mtype not in allowed_types:
            return False, f"tipo '{mtype}' excluido [{title[:40]}]"

        # Per-leader daily_loss_limit — pausa el leader si acumuló demasiada pérdida hoy
        exceeded, loss_today = self._leader_daily_loss_exceeded(leader)
        if exceeded:
            return False, f"{leader['name']} daily_loss ${loss_today:.2f} >= ${leader['daily_loss_limit']:.0f} (pausado hoy)"

        # Caps por tipo: politics pierde ventaja a precios altos
        if mtype == "politics" and price > self._POLITICS_MAX_PRICE:
            return False, f"politics precio {price:.2f} > {self._POLITICS_MAX_PRICE} (WR=58% < breakeven)"

        _tl = title.lower()

        # ── Sports-specific filters (derived from real trade backtest) ──────────
        if mtype == "sports":
            # Ban ALL draw markets — WR=25% en nuestro journal, -$10.75 acumulado
            if any(k in _tl for k in ("draw", "empate", "end in a draw", "the draw")):
                return False, "draw ban — WR=25% (-$10.75 histórico, sin excepciones)"

            _is_ou = any(k in _tl for k in ("o/u", "over", "under", "over/under",
                                             "total goals", "total points", "total runs"))

            # Ban O/U 4.5+ goals — demasiados goles (WR=0%)
            if _is_ou and any(g in _tl for g in [" 4.5", " 5.5", " 6.5", " 7.5", "/4.5", "/5.5"]):
                return False, "O/U 4.5+ ban — WR=0% en nuestro journal"

            # Ban BTTS at price < 0.70
            if any(k in _tl for k in ("btts", "both teams to score")) and price < 0.70:
                return False, f"BTTS precio {price:.2f} < 0.70 — EV marginal"

            # O/U catastrophic at price > _OU_MAX_PRICE (parquet 295K trades: WR=10-12%)
            max_price = self._OU_MAX_PRICE if _is_ou else self._SPORTS_MAX_PRICE
            if price > max_price:
                reason = (f"O/U precio {price:.2f} > {max_price} [WR=10-12% catastrófico]"
                          if _is_ou else
                          f"moneyline precio {price:.2f} > {max_price}")
                return False, reason

            # Validación Fase 1: moneyline solo en golden zone [0.75-0.88]
            # Parquet data: 0.75-0.88 WR=91-96%, fuera de ese rango WR cae drásticamente
            sports_wins = self._journal.count(leader=None, market_type="sports", won=True)
            sports_wr   = self._journal.win_rate(leader=None, market_type="sports", last_n=50)
            in_validation = sports_wins < self.SPORTS_WIN_THRESHOLD or sports_wr < self.SPORTS_WR_THRESHOLD
            if in_validation and not _is_ou and price < self.SPORTS_MIN_PRICE_VAL:
                return False, (
                    f"sports validacion: moneyline {price:.2f} < {self.SPORTS_MIN_PRICE_VAL} "
                    f"golden zone (wins={sports_wins}/{self.SPORTS_WIN_THRESHOLD})"
                )

        # Filtro estadistico: si tenemos >= 10 trades del lider en este tipo,
        # el WR observado debe superar el breakeven (= precio de entrada).
        # Requiere n>=10 para significancia estadistica (n<10 es ruido puro)
        n  = self._journal.count(leader=leader["name"], market_type=mtype)
        wr = self._journal.win_rate(leader=leader["name"], market_type=mtype, last_n=20)
        if n >= 10 and wr < price:
            return False, f"WR={wr:.0%} < breakeven {price:.0%} para {leader['name']} en {mtype} (n={n})"

        return True, mtype

    def _portfolio_ok(self, market_type: str) -> tuple[bool, str]:
        """Límites de cartera: stop-loss balance, máx posiciones, drawdown."""
        # Hard stop si balance total cae bajo el floor de protección
        if self._total_balance() < CAPITAL_RULES["stop_loss_balance"]:
            return False, f"balance ${self._total_balance():.2f} bajo stop ${CAPITAL_RULES['stop_loss_balance']}"

        # v9: only count COPY positions, not AUTO_BTC/SOL/XRP (they manage own limits)
        copy_positions = {
            k: v for k, v in TG_STATE["open_positions"].items()
            if not str(v.get("strategy", "")).startswith("AUTO_")
        }
        n_open = len(copy_positions)
        if n_open >= self._MAX_OPEN_POSITIONS:
            return False, f"max posiciones abiertas ({n_open})"

        open_of_type = sum(
            1 for p in copy_positions.values()
            if p.get("market_type") == market_type
        )
        if open_of_type >= self._MAX_OPEN_PER_TYPE:
            return False, f"max {market_type} ({open_of_type}/{self._MAX_OPEN_PER_TYPE})"

        if self._pnl_session < -(self.bankroll * self._DRAWDOWN_PAUSE_PCT):
            return False, f"drawdown ${self._pnl_session:.2f} — pausado"

        # Hard cap: total deployed in copy positions (prevent silent accumulation)
        total_deployed_copy = sum(
            p.get("stake", p.get("size_usdc", 0))
            for p in copy_positions.values()
        )
        if total_deployed_copy >= CAPITAL_RULES.get("max_total_deployed", 30.0):
            return False, f"max capital copy desplegado (${total_deployed_copy:.2f} >= ${CAPITAL_RULES['max_total_deployed']})"

        # Sports budget cap: máx $10 desplegados en sports hasta superar umbral de validación
        if market_type == "sports":
            total_sports = sum(
                p.get("stake", p.get("size_usdc", 0))
                for p in copy_positions.values()
                if p.get("market_type") == "sports"
            )
            if total_sports >= SPORTS_MAX_BUDGET:
                return False, f"sports budget cap ${total_sports:.2f} >= ${SPORTS_MAX_BUDGET} (validacion)"

        return True, "ok"

    def _update_leader_pnl(self, leader_name: str, pnl: float) -> None:
        """Actualiza PnL cumulativo y diario por leader. Auto-reset al cambiar de día UTC."""
        if not leader_name: return
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._pnl_leader_day:
            self._pnl_leader_today = {L["name"]: 0.0 for L in LEADERS}
            self._pnl_leader_day   = today
        self._pnl_by_leader[leader_name]    = self._pnl_by_leader.get(leader_name, 0.0) + pnl
        self._pnl_leader_today[leader_name] = self._pnl_leader_today.get(leader_name, 0.0) + pnl

    def _leader_daily_loss_exceeded(self, leader: dict) -> tuple[bool, float]:
        """True si el leader tiene daily_loss_limit configurado Y lo ha excedido hoy."""
        limit = leader.get("daily_loss_limit")
        if not limit: return (False, 0.0)
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._pnl_leader_day:
            # Auto-reset si cambió el día sin que aún haya cerrado un trade
            self._pnl_leader_today = {L["name"]: 0.0 for L in LEADERS}
            self._pnl_leader_day   = today
        loss_today = -self._pnl_leader_today.get(leader["name"], 0.0)  # loss en positivo
        return (loss_today >= limit, loss_today)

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

    # Prior bayesiano por tipo — WR histórico base (backtest 10M+ trades)
    # Sports: precio-dependiente WR=0.42+0.52*price (calibrado, ver portfolio_backtest.py)
    # Politics: flat 58% (no correlacion con precio observada)
    # crypto_5m/other: excluidos via _ALLOWED_TYPES, pero mantenidos por si se reactivan
    _WR_PRIOR = {
        "sports":    None,    # precio-dependiente: ver _sports_wr_prior()
        "politics":  0.580,
        "crypto_5m": 0.480,
        "other":     0.520,
    }

    @staticmethod
    def _sports_wr_prior(price: float) -> float:
        """WR prior para sports: calibrado empiricamente = 0.42 + 0.52 * price."""
        return min(0.92, max(0.50, 0.42 + 0.52 * price))

    def _estimate_p_win(self, leader: dict, market_type: str, price: float,
                        side: str = "YES") -> float:
        """
        Bayesian Beta posterior — shrinks toward calibrated prior as n grows.
        # QUANT_UPGRADE v1 (Beta posterior replaces frequentist blending)
        # QUANT_UPGRADE v3 (YES-side bias: NO tokens systematically underpriced +3%)
        """
        if market_type == "sports":
            base = self._sports_wr_prior(price)
        else:
            base = self._WR_PRIOR.get(market_type, 0.540)

        # Prior pseudo-counts: 4 virtual observations at prior rate
        PRIOR_STRENGTH = 4.0
        prior_alpha = base * PRIOR_STRENGTH
        prior_beta  = (1.0 - base) * PRIOR_STRENGTH

        wins, losses = self._journal.beta_params(leader["name"], market_type)
        p_bayes = get_bayesian_p_win(wins, losses, prior_alpha, prior_beta)

        # Blend posterior with price signal (price = market's probability estimate)
        # More data -> trust posterior more; less data -> trust price more
        n = wins + losses
        w_price = max(0.10, 0.40 * (1.0 - min(n, 20) / 20.0))   # 40% -> 10%
        p_est   = (1.0 - w_price) * p_bayes + w_price * price

        # QUANT_UPGRADE v3 — YES-side bias: market participants systematically
        # overprice YES tokens; NO tokens resolve 3% more often than priced
        if side == "NO":
            p_est *= 1.03

        return max(0.15, min(0.95, p_est))


    def _log_capital_status(self):
        bal        = self._total_balance()
        reserve    = self._reserve(bal)
        deployable = self._deployable()
        next_m     = next((m for m in CAPITAL_PLAN["milestones"] if m > bal), None)
        budgets    = {L["name"]: self._effective_budget(L) for L in LEADERS}
        pnl_sign   = "+" if self._pnl_session >= 0 else ""
        logging.info(
            f"[CAPITAL] Balance=${bal:.2f} | "
            f"Reserva=${reserve:.2f} ({reserve/bal*100:.0f}%) | "
            f"Desplegable=${deployable:.2f} | "
            f"P&L {pnl_sign}${self._pnl_session:.2f} | "
            f"Hitos={self._milestones_hit} | "
            f"Siguiente=${next_m or 'MAX'} | "
            + " | ".join(f"{n}=${b:.2f}" for n, b in budgets.items())
        )

    # ── Inicialización ────────────────────────────────────────────────────────

    _CLOSED_FILE      = Path("logs/monitor_closed.json")
    _LEADER_MAP_FILE  = Path("logs/trade_leader_map.json")

    @classmethod
    def _load_monitor_closed(cls) -> set:
        try:
            if cls._CLOSED_FILE.exists():
                data = json.loads(cls._CLOSED_FILE.read_text())
                logging.info(f"[PROFIT] {len(data)} posiciones ya redimidas (cargado de disco)")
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
            logging.debug(f"[PROFIT] No se pudo guardar monitor_closed: {e}")

    @classmethod
    def _load_trade_leader(cls) -> dict:
        """Carga token_id→leader_name de disco para sobrevivir restarts."""
        try:
            if cls._LEADER_MAP_FILE.exists():
                data = json.loads(cls._LEADER_MAP_FILE.read_text())
                if isinstance(data, dict):
                    logging.info(f"[PROFIT] {len(data)} posiciones con leader conocido (cargado de disco)")
                    return data
        except Exception:
            pass
        return {}

    def _save_trade_leader(self):
        """Persiste _trade_leader a disco — evita leader='unknown' post-restart."""
        try:
            cls = type(self)
            cls._LEADER_MAP_FILE.parent.mkdir(exist_ok=True)
            cls._LEADER_MAP_FILE.write_text(json.dumps(self._trade_leader))
        except Exception as e:
            logging.debug(f"[PROFIT] No se pudo guardar trade_leader_map: {e}")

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
        logging.info(
            f"[GENGAR] Iniciado v2 | Balance: ${self.bankroll:.2f} | "
            f"Hitos: {CAPITAL_PLAN['milestones']}"
        )
        for L in LEADERS:
            logging.info(
                f"[GENGAR] {L['name']}: {L['wallet'][:12]}... "
                f"budget_base=${CAPITAL_PLAN['base_budget']:.2f} "
                f"filter={L.get('only_asset') or 'ALL'}"
            )
        self._last_period = self._current_period()
        watcher = ChainWatcher(
            leaders=LEADERS,
            on_signal=self._on_chain_signal,
        )
        # LATENCY OPT 2026-04-23 (Fase 1): TCPConnector con pool + keepalive agresivo
        # - 30 conexiones por host → evita tear-down/handshake repetidos al CLOB/gamma/dataAPI
        # - DNS cache 5 min → evita resolver A-record en cada request
        # - keepalive 60s → Polymarket/CF suelen mantener hasta 90s
        # Beneficio medido: ~30-100ms/request en path crítico (book, market_info, activity).
        _connector = aiohttp.TCPConnector(
            limit=100, limit_per_host=30,
            ttl_dns_cache=300, keepalive_timeout=60,
            enable_cleanup_closed=True,
        )
        _timeout = aiohttp.ClientTimeout(total=10, connect=3, sock_read=5)
        async with aiohttp.ClientSession(connector=_connector, timeout=_timeout) as session:
            self._session = session
            # Pre-seed _seen_tokens with ALL existing leader positions at startup.
            # Prevents re-firing stale signals for positions already held before bot started.
            await self._seed_existing_positions(session)
            # Expose redeem trigger to Telegram commands
            async def _tg_redeem():
                await self._scan_wallet_positions(session)
                self._log_capital_status()
            TG_STATE["redeem_fn"] = _tg_redeem

            # If SharedLogHub provided, register ChainWatcher handler (no own WSS)
            # PERF Fase 2: arrancar ClobBookCache WS para reducir latencia /book
            # de ~320ms a ~1ms en cache hits. Auto-subscribe dinámico desde _get_book.
            try:
                from core.clob_book_cache import get_clob_book_cache
                _book_cache = get_clob_book_cache()
                logging.info("[GENGAR] ClobBookCache WS iniciando...")
            except Exception as _e:
                _book_cache = None
                logging.warning(f"[GENGAR] ClobBookCache no disponible: {_e}")

            if self._log_hub is not None:
                self._log_hub.register(watcher._handle_log)
                logging.info("[GENGAR] ChainWatcher usando SharedLogHub (sin WSS propio)")
                tasks = [self._copy_loop(session), self._profit_monitor(session)]
                if _book_cache is not None:
                    tasks.append(_book_cache.run())
                    tasks.append(self._prefetch_crypto_books_loop(session, _book_cache))
                await asyncio.gather(*tasks)
            else:
                tasks = [
                    watcher.run(),                  # on-chain WebSocket
                    self._copy_loop(session),       # REST backup cada 8s
                    self._profit_monitor(session),
                ]
                if _book_cache is not None:
                    tasks.append(_book_cache.run())
                    tasks.append(self._prefetch_crypto_books_loop(session, _book_cache))
                await asyncio.gather(*tasks)

    async def _prefetch_crypto_books_loop(self, session: aiohttp.ClientSession, book_cache):
        """
        PERF Fase 2.5 — Pre-subscribe a mercados crypto-updown-5m/15m activos.

        Objetivo: cuando Lucky/AutoBTC hagan BUY on-chain, el token ya está
        en el WS cache → primera consulta = cache hit <1ms (sin fallback HTTP).

        Loop cada 45s:
          1. GET gamma /markets con filtro crypto-updown activos
          2. Extract clobTokenIds (YES + NO por cada mercado)
          3. Subscribe tokens nuevos al ClobBookCache
          4. El cache maneja dedup — OK re-invocar subscribe()
        """
        import json as _json
        gamma_url = f"{RISK['gamma_api']}/markets"
        # Slugs que queremos pre-cargar (crypto Up/Down 5-min y 15-min = los
        # mercados que Lucky y AutoBTC copian)
        target_slug_keys = ("btc-updown", "eth-updown", "sol-updown", "xrp-updown", "doge-updown", "bnb-updown")
        while True:
            try:
                # BUG FIX 2026-04-24: sin order=endDate, gamma devuelve los 500
                # mercados más antiguos creados — los crypto-updown quedan fuera.
                # Con order=endDate&ascending=true, el top-500 son los que
                # resuelven pronto = justo los que queremos pre-warm.
                async with session.get(
                    gamma_url,
                    params={
                        "closed": "false", "limit": 500, "active": "true",
                        "order": "endDate", "ascending": "true",
                    },
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as r:
                    if r.status != 200:
                        await asyncio.sleep(45)
                        continue
                    markets = await r.json()
                new_tokens: list[str] = []
                warmed_market_info = 0
                for m in markets or []:
                    slug = (m.get("slug") or "").lower()
                    if not any(k in slug for k in target_slug_keys):
                        continue
                    tokens = m.get("clobTokenIds")
                    if isinstance(tokens, str):
                        try: tokens = _json.loads(tokens)
                        except Exception: tokens = []
                    if not tokens or not isinstance(tokens, list):
                        continue
                    for tid in tokens:
                        if isinstance(tid, str) and tid:
                            new_tokens.append(tid)

                    # ── LATENCY FIX #4 (2026-04-24): pre-warm _market_cache ──
                    # Gamma ya nos devolvió todo el metadata. En vez de que el
                    # hot path haga otra llamada gamma (~200-400ms) cuando
                    # evalúa una señal crypto, rellenamos el cache ahora.
                    try:
                        outcomes = m.get("outcomes", [])
                        if isinstance(outcomes, str):
                            try: outcomes = _json.loads(outcomes)
                            except Exception: outcomes = []
                        market_slug = m.get("marketSlug") or m.get("slug") or ""
                        market_url = f"https://polymarket.com/event/{market_slug}" if market_slug else ""
                        end_str = m.get("endDate") or m.get("end_date_iso") or ""
                        days_to_expiry = 0.01
                        if end_str:
                            try:
                                end_dt = datetime.fromisoformat(end_str.replace("Z", "+00:00"))
                                now_dt = datetime.now(timezone.utc)
                                days_to_expiry = max(0.01, (end_dt - now_dt).total_seconds() / 86400)
                            except (ValueError, AttributeError):
                                pass
                        # ── LATENCY FIX A1 (2026-04-24): pre-warm py_clob_client caches
                        # Gamma también devuelve orderPriceMinTickSize y negRisk.
                        # Normalmente client.create_order() haría 2 HTTP calls
                        # la PRIMERA vez que ve un token (~200-400ms antes de
                        # firmar). Populando aquí los dicts internos del
                        # client (name-mangled: __tick_sizes / __neg_risk)
                        # eliminamos esas llamadas del hot path.
                        tick_size_raw = m.get("orderPriceMinTickSize")
                        neg_risk_raw  = bool(m.get("negRisk", False))
                        for idx, tid in enumerate(tokens):
                            if not (isinstance(tid, str) and tid):
                                continue
                            opp_list = [t for t in tokens if t != tid]
                            opp_tid = opp_list[0] if opp_list else ""
                            side = outcomes[idx].upper() if (0 <= idx < len(outcomes) and isinstance(outcomes[idx], str)) else "YES"
                            # Solo pre-warm si no hay entrada ya (no invalidamos
                            # datos recientes del hot path).
                            if tid not in self._market_cache:
                                self._market_cache[tid] = {
                                    "opp_token_id":   opp_tid,
                                    "days_to_expiry": days_to_expiry,
                                    "market_url":     market_url,
                                    "side":           side,
                                }
                                warmed_market_info += 1
                            # Pre-warm py_clob_client caches (name-mangled)
                            try:
                                if tick_size_raw is not None:
                                    _ts = self.client._ClobClient__tick_sizes
                                    if tid not in _ts:
                                        _ts[tid] = str(tick_size_raw)
                                _nr = self.client._ClobClient__neg_risk
                                if tid not in _nr:
                                    _nr[tid] = neg_risk_raw
                            except AttributeError:
                                # py_clob_client cambió su API interna — no es fatal
                                pass
                    except Exception as _we:
                        logging.debug(f"[PREFETCH] market_cache warm skipped: {_we}")

                if new_tokens:
                    book_cache.subscribe(new_tokens)
                    logging.info(
                        f"[PREFETCH] {len(new_tokens)} crypto-updown tokens → ClobBookCache"
                        f" | market_cache warmed +{warmed_market_info}"
                    )
            except Exception as _e:
                # WARNING en vez de DEBUG — silencio masked un bug por semanas
                logging.warning(f"[PREFETCH] loop error: {_e}")
            await asyncio.sleep(45)

    # ── Callback on-chain (ChainWatcher) ─────────────────────────────────────

    async def _on_chain_signal(self, token_id: str, price: float,
                               leader_name: str, leader: dict):
        """Llamado por ChainWatcher cuando detecta un BUY on-chain de un líder."""
        if self.ks.state.triggered:
            return
        # Leaders con allow_event_overlap (Lucky) usan dedup per-leader en vez del global
        # (permite coexistir con AutoBTC o con otros leaders en el mismo token).
        if leader.get("allow_event_overlap", False):
            if token_id in self._leader_tokens.get(leader_name, set()):
                logging.info(f"[CHAIN] {leader_name} token ya en este leader: {token_id[:12]}")
                return
        else:
            if token_id in self._seen_tokens:
                logging.info(f"[CHAIN] {leader_name} token ya procesado (seen): {token_id[:12]}")
                return
        # Don't add to _seen_tokens yet — wait for _copy_trade result
        # to avoid blocking REST poll if chain signal evaluation fails

        budget    = self._effective_budget(leader)
        remaining = budget - self._spent[leader["name"]]
        if remaining < RISK["min_size"] * RISK["min_price"]:
            logging.info(f"[CHAIN] SKIP {leader_name} sin budget restante (gastado=${self._spent[leader['name']]:.2f})")
            self._seen_tokens.add(token_id)  # budget exhausted = skip permanently
            return

        title = f"[CHAIN] {leader_name} signal"
        logging.info(
            f"[CHAIN] Señal on-chain {leader_name}: "
            f"token={token_id[:12]}... @ ${price:.4f}"
        )
        try:
            placed = await self._copy_trade(self._session, token_id, price, title, leader)
            if not placed:
                # Trade was rejected (price out of range, EV negative, etc.)
                # Do NOT add to _seen_tokens so REST poll can retry with updated price
                logging.info(f"[CHAIN] {leader_name} trade no colocado — token libre para REST retry")
            # If placed=True, _copy_trade already added to _seen_tokens internally
        except Exception as e:
            logging.error(f"[CHAIN] _copy_trade error: {e}")
            # On error, don't block — allow REST retry

    # ── Startup: pre-seed seen_tokens with existing leader positions ──────────

    async def _seed_existing_positions(self, session: aiohttp.ClientSession):
        """
        Al arrancar, pre-llena _seen_tokens y _seen_trades con toda la actividad
        existente de los líderes. Evita replicar trades viejos (precio $0.99) en restart.
        Solo actúa sobre señales genuinamente NUEVAS que aparezcan tras el arranque.
        """
        pos_count = tx_count = 0
        for leader in LEADERS:
            try:
                # 1. Posiciones actuales → _seen_tokens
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
                logging.warning(f"[GENGAR] seed positions {leader['name']}: {e}")

            try:
                # 2. Actividad reciente → _seen_trades (bloquear re-procesamiento)
                async with session.get(
                    f"https://data-api.polymarket.com/activity",
                    params={"user": leader["wallet"], "limit": "50"},
                    timeout=aiohttp.ClientTimeout(total=8)
                ) as r:
                    activity = await r.json()
                if isinstance(activity, list):
                    for t in activity:
                        tx = t.get("transactionHash", "")
                        # SOLO añadir tx hash a _seen_trades (evitar re-procesar la misma tx)
                        # NO añadir asset a _seen_tokens — bloquearía mercados donde el líder
                        # vuelve a entrar con una posición nueva (bug crítico: 0 trades ejecutados)
                        if tx:
                            self._seen_trades.add(tx)
                            tx_count += 1
            except Exception as e:
                logging.warning(f"[GENGAR] seed activity {leader['name']}: {e}")

        logging.info(
            f"[GENGAR] Startup seed: {pos_count} posiciones propias + {tx_count} txs pre-vistos"
            f" — tokens de líderes NO bloqueados (fix v5)"
        )

    # ── Loop de copia (REST backup) ───────────────────────────────────────────

    async def _copy_loop(self, session: aiohttp.ClientSession):
        """
        LATENCY FIX #2+#3 (2026-04-24): reemplaza el loop serial por N workers
        paralelos (uno por leader) + watchlist worker + period tracker.

        Antes: loop secuencial; 11 leaders × ~150ms = 1.6s por ciclo. poll_s
        global de 2s → ciclo real ~3.6s.
        Ahora: paralelo. Cada leader corre a su propio poll_s_override
        (Lucky/GTOP7 = 0.5s, resto = 2s). Detección promedio Lucky ~250ms.
        """
        tasks = [
            asyncio.create_task(self._period_tracker_worker()),
            asyncio.create_task(self._watchlist_worker(session)),
        ]
        for leader in LEADERS:
            tasks.append(asyncio.create_task(
                self._leader_poll_worker(session, leader)
            ))
        logging.info(
            f"[GENGAR] _copy_loop spawneados: {len(LEADERS)} leader workers "
            f"+ watchlist + period-tracker (total {len(tasks)} tasks)"
        )
        # Ejecutar forever. Si uno falla, log y continua; un gather sin
        # return_exceptions podría tirar todos, protegemos con wrappers.
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _leader_poll_worker(self, session: aiohttp.ClientSession, leader: dict):
        """Worker dedicado a un único leader con su propio poll_s."""
        poll_s = leader.get("poll_s_override", RISK["poll_s"])
        name = leader.get("name", "unknown")
        logging.info(f"[GENGAR] leader-worker {name} inicia (poll_s={poll_s}s)")
        while True:
            if self.ks.state.triggered:
                await asyncio.sleep(10)
                continue
            try:
                await self._poll_leader(session, leader)
            except asyncio.TimeoutError:
                logging.warning(f"[GENGAR] {name} poll timeout (8s)")
            except aiohttp.ClientError as e:
                logging.warning(f"[GENGAR] {name} poll client error: {type(e).__name__}: {e}")
            except Exception as e:
                # Antes: f'poll error: {e}' → mensaje vacío si exc no tiene str
                # Ahora: type + repr para diagnóstico real
                logging.error(f"[GENGAR] {name} poll error: {type(e).__name__}: {e or repr(e)}")
            await asyncio.sleep(poll_s)

    async def _watchlist_worker(self, session: aiohttp.ClientSession):
        """Escanea posiciones abiertas de los líderes cada 60s."""
        # Pequeño delay inicial para dejar que el startup_seed termine
        await asyncio.sleep(20)
        while True:
            if self.ks.state.triggered:
                await asyncio.sleep(10)
                continue
            for leader in LEADERS:
                try:
                    await self._poll_positions_watchlist(session, leader)
                except Exception as e:
                    logging.debug(f"[WATCHLIST] {leader.get('name','?')} error: {type(e).__name__}: {e or repr(e)}")
            await asyncio.sleep(60)

    async def _period_tracker_worker(self):
        """Limpia _seen_tokens cuando cambia el periodo (5min boundary)."""
        while True:
            try:
                current = self._current_period()
                if current != self._last_period:
                    self._last_period = current
                    self._seen_tokens.clear()
                    logging.info(f"[GENGAR] Nuevo periodo {current}")
            except Exception as e:
                logging.debug(f"[PERIOD] tracker error: {e}")
            await asyncio.sleep(5)

    async def _poll_leader(self, session: aiohttp.ClientSession, leader: dict):
        budget    = self._effective_budget(leader)
        remaining = budget - self._spent[leader["name"]]
        if remaining < RISK["min_size"] * RISK["min_price"]:
            return

        url = f"{RISK['data_api']}/activity?user={leader['wallet']}&limit=20"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
            if r.status != 200:
                return
            trades = await r.json()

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

            # Filtro de edad — evita copiar trades cuyos precios ya se movieron
            ts = t.get("timestamp") or 0
            if isinstance(ts, (int, float)) and ts > 1e9:
                trade_age = now - (ts / 1000 if ts > 1e12 else ts)
                max_age   = leader.get("max_age_s", 300)
                if trade_age > max_age:
                    logging.info(
                        f"[GENGAR] SKIP {leader['name']} trade muy viejo "
                        f"({trade_age:.0f}s > {max_age}s) {t.get('title','?')[:35]}"
                    )
                    continue

            title = (t.get("title", "") or "").lower()
            asset = t.get("asset", "")
            price = float(t.get("price", 0) or 0)

            only = leader.get("only_asset")
            if only and not any(kw in title for kw in (only, only.replace(" ", ""))):
                continue
            if not asset or price <= 0:
                continue
            # Dedup: per-leader si allow_event_overlap (Lucky), global si no
            if not leader.get("allow_event_overlap", False) and asset in self._seen_tokens:
                continue
            # Un líder no puede entrar al mismo mercado dos veces en la misma sesión
            if asset in self._leader_tokens[leader["name"]]:
                # Pyramiding: solo si precio SUBIÓ ≥5¢ desde nuestra entrada y no hemos piramiado aún
                entry_p = self._entry_prices.get(asset, 0.0)
                if (entry_p > 0
                        and price >= entry_p + 0.05
                        and asset not in self._pyramid_done
                        and price <= RISK["max_price"]):
                    logging.info(
                        f"[PYRAMID] {leader['name']} confirma {asset[:12]}... "
                        f"entry={entry_p:.3f} now={price:.3f} (+{price-entry_p:.3f}) "
                        f"-> pyramiding 30%"
                    )
                    asyncio.create_task(
                        self._execute_pyramid(asset, price, leader)
                    )
                    self._pyramid_done.add(asset)
                else:
                    logging.info(
                        f"[GENGAR] SKIP {leader['name']} averaging-down en token ya abierto"
                    )
                continue

            # Filtro de precio — per-leader override (p.ej. Lucky [0.10, 0.95])
            _lr = leader.get("price_range_override")
            _lmin, _lmax = _lr if _lr else (RISK["min_price"], RISK["max_price"])
            if not (_lmin <= price <= _lmax):
                logging.info(
                    f"[GENGAR] SKIP precio líder {price:.3f} fuera de "
                    f"[{_lmin},{_lmax}] {leader['name']} {title[:35]}"
                )
                continue
            if self._open_usdc >= self._deployable():
                logging.warning(
                    f"[GENGAR] Capital desplegable agotado "
                    f"${self._open_usdc:.1f}/${self._deployable():.1f}"
                )
                continue

            # ── Filtros estadísticos (backtest-driven) ──────────────────────
            ok, reason = self._should_copy(leader, title, price)
            if not ok:
                logging.info(f"[GENGAR] SKIP {leader['name']} — {reason}")
                continue

            mtype = reason  # _should_copy retorna mtype en reason cuando ok=True
            ok2, reason2 = self._portfolio_ok(mtype)
            if not ok2:
                logging.info(f"[GENGAR] PORTFOLIO SKIP — {reason2}")
                continue

            # Cap por líder: max posiciones simultáneas del mismo wallet.
            # Override per-leader via `max_concurrent_override` (p.ej. Lucky con 15-min mkts se solapan).
            leader_open = sum(
                1 for tid in TG_STATE["open_positions"]
                if self._trade_leader.get(tid) == leader["name"]
            )
            _max_per_leader = leader.get("max_concurrent_override", self._MAX_PER_LEADER)
            if leader_open >= _max_per_leader:
                logging.info(
                    f"[GENGAR] SKIP {leader['name']} — max_per_leader "
                    f"({leader_open}/{_max_per_leader})"
                )
                continue

            # Evitar copiar múltiples apuestas del mismo partido — NO aplica a crypto_5m
            # (ventanas cortas 5-15min distintas cuentan como eventos distintos) ni a leaders
            # con allow_event_overlap=True. Dedup sí aplica a sports/politics (mismo partido).
            if mtype != "crypto_5m" and not leader.get("allow_event_overlap", False):
                if self._same_event_position_exists(t.get("title", "")):
                    logging.info(
                        f"[GENGAR] SKIP {leader['name']} — ya tenemos posición "
                        f"en el mismo evento: {t.get('title','?')[:40]}"
                    )
                    continue
            # ────────────────────────────────────────────────────────────────

            logging.info(
                f"[GENGAR] {leader['name']} señal: {t.get('title','?')[:40]} "
                f"@ ${price:.3f} age={trade_age if ts else '?'}s"
            )
            await self._copy_trade(session, asset, price,
                                   t.get("title", "?"), leader, market_type=mtype)

    # ── Watchlist: posiciones abiertas del líder que subieron al rango ──────────

    async def _poll_positions_watchlist(self, session: aiohttp.ClientSession,
                                        leader: dict):
        """
        Escanea las POSICIONES ACTUALES del líder (no solo su actividad reciente).

        Problema que resuelve:
          - El líder entró a $0.31 (bajo nuestro floor) → _poll_leader SKIP
          - El mercado subió a $0.68 → **nunca lo detectamos** porque no hay
            nueva actividad en el feed
          - Con este scan: vemos curPrice=0.68 en su posición → entramos

        Complementa _poll_leader sin reemplazarlo.
        No usa seen_trades (no hay tx hash en posiciones), deduplicado por
        seen_tokens + stale_cache.
        """
        leader_min = self._leader_min_price(leader.get("name", "unknown"))
        try:
            url = (f"{RISK['data_api']}/positions"
                   f"?user={leader['wallet']}&sizeThreshold=5&limit=50")
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
                if r.status != 200:
                    return
                positions = await r.json()
        except Exception as e:
            logging.debug(f"[WATCHLIST] {leader['name']} error: {e}")
            return

        now = time.time()
        evaluated = 0
        for p in (positions or []):
            asset = str(p.get("asset", ""))
            if not asset or asset in self._seen_tokens:
                continue

            cur_price = float(p.get("curPrice") or 0)
            if not (leader_min <= cur_price <= RISK["max_price"]):
                continue

            # Solo posiciones con convicción real del líder (≥10 tokens)
            size = float(p.get("size") or 0)
            if size < 10:
                continue

            # Respetar stale_cache
            if self._stale_tokens.get(asset, 0) > now:
                continue

            title = str(p.get("title") or "").lower()
            avg_price = float(p.get("avgPrice") or 0)
            logging.info(
                f"[WATCHLIST] {leader['name']} posición subió al rango: "
                f"size={size:.0f} avg={avg_price:.3f}→cur={cur_price:.3f} "
                f"{title[:40]}"
            )
            await self._copy_trade(
                session, asset, cur_price,
                f"[WATCHLIST] {leader['name']} {title[:30]}", leader
            )
            evaluated += 1
            if evaluated >= 3:   # max 3 por ciclo para no saturar
                break

    # ── Per-leader adaptive thresholds ───────────────────────────────────────

    def _leader_min_price(self, leader_name: str) -> float:
        """Return per-leader min_price based on observed WR AND per-bucket analysis.

        Backtest 2026-04-18 (journal 307 trades):
          - Entradas <0.65 tienen WR≈0% para la mayoría de líderes sports
          - Entradas ≥0.65 tienen WR≈70-100%
          - Por eso se eleva el mínimo a 0.65 cuando hay datos suficientes.
        """
        entries = self._journal._entries
        wins  = sum(1 for t in entries if t.leader == leader_name and t.won)
        total = sum(1 for t in entries if t.leader == leader_name)
        if total < 5:
            return RISK["min_price"]  # sin suficientes datos → default 0.55

        # Análisis por bucket de precio (solo entradas ≥0.40 y ≤0.90)
        low_range = [t for t in entries
                     if t.leader == leader_name and 0.40 <= (t.entry_price or 0) < 0.65]
        low_wins  = sum(1 for t in low_range if t.won)
        low_wr    = low_wins / len(low_range) if low_range else 0.5

        # Si el líder tiene ≥3 entradas en rango 0.40-0.65 y WR < 40% → elevar mínimo
        if len(low_range) >= 3 and low_wr < 0.40:
            return 0.65   # datos muestran que las entradas mid-range pierden

        wr = wins / total
        if wr >= 0.70:
            return 0.50   # alta confianza: rango amplio
        elif wr >= 0.60:
            return 0.53   # confianza moderada
        return RISK["min_price"]  # default 0.55

    # ── Evaluación y ejecución de un trade ────────────────────────────────────

    async def _copy_trade(self, session: aiohttp.ClientSession,
                          token_id: str, leader_price: float,
                          title: str, leader: dict, market_type: str = "other") -> bool:
        """Returns True if order was placed, False if rejected at any stage."""
        # ── 0. Cache de tokens resueltos: evita HTTP /book si ya sabemos precio>0.90
        # Leaders con allow_event_overlap (Lucky) bypass el cache global — siempre
        # revisan el book fresh (evita que un scan previo del WATCHLIST contamine
        # la ventana de Lucky con tokens cacheados a $0.99 heredados de otros flujos).
        now = time.time()
        if not leader.get("allow_event_overlap", False):
            exp = self._stale_tokens.get(token_id, 0)
            if exp > now:
                logging.info(f"[GENGAR] SKIP stale_cache (expira en {int(exp-now)}s) {title[:35]}")
                return False
        # Limpiar entradas expiradas periódicamente (cada ~200 llamadas aprox)
        if len(self._stale_tokens) > 200:
            self._stale_tokens = {k: v for k, v in self._stale_tokens.items() if v > now}

        # ── A2 SHORT-CIRCUIT FILTERS (LATENCY OPT 2026-04-24) ─────────────────
        # Corre filtros baratos ANTES de HTTP book/market_info. Antes, estos
        # checks solo aplicaban en _poll_leader (REST). _on_chain_signal y
        # _poll_positions_watchlist saltaban los filtros → desperdiciaban
        # ~300-500ms en HTTP para señales que luego rechazábamos.
        # Ahora aplican universalmente. Coste del check: ~10-30µs.
        leader_name = leader.get("name", "unknown")

        # Daily KS per-leader
        exceeded, loss_today = self._leader_daily_loss_exceeded(leader)
        if exceeded:
            logging.info(
                f"[GENGAR] SKIP {leader_name} daily KS ${loss_today:.2f}/"
                f"${leader.get('daily_loss_limit', 0):.0f} {title[:30]}"
            )
            return False

        # Max positions per leader (override o default _MAX_PER_LEADER)
        leader_open = sum(
            1 for tid in TG_STATE.get("open_positions", {})
            if self._trade_leader.get(tid) == leader_name
        )
        _max_per_leader = leader.get("max_concurrent_override", self._MAX_PER_LEADER)
        if leader_open >= _max_per_leader:
            logging.info(
                f"[GENGAR] SKIP {leader_name} max_per_leader "
                f"({leader_open}/{_max_per_leader}) {title[:30]}"
            )
            return False

        # Deployable capital agotado
        if self._open_usdc >= self._deployable():
            logging.debug(
                f"[GENGAR] SKIP {leader_name} deployable agotado "
                f"${self._open_usdc:.1f}/${self._deployable():.1f}"
            )
            return False

        # Same-event dedup (solo para markets NO crypto_5m y leaders sin overlap)
        # Clasificamos market_type por título si caller no pasó uno explícito
        _mtype_early = classify_market(title) if market_type == "other" else market_type

        # ── SAFETY FIX (2026-04-24): allowed_types check universal ─────────
        # Antes: solo _poll_leader (REST) aplicaba allowed_types via _should_copy.
        # _poll_positions_watchlist y _on_chain_signal saltaban esta verificación.
        # Joe detectó "Will 2026 be the hottest year on record?" en watchlist —
        # clasificado "other" pero su allowed_types={"weather"}. Solo el filtro
        # price-extreme lo salvó por coincidencia. Ahora allowed_types aplica
        # universalmente en cualquier entrada a _copy_trade.
        _allowed = leader.get("allowed_types_override", self._ALLOWED_TYPES)
        if _mtype_early not in _allowed:
            logging.info(
                f"[GENGAR] SKIP {leader_name} mtype={_mtype_early} not in "
                f"allowed={sorted(_allowed)} {title[:35]}"
            )
            return False
        # ────────────────────────────────────────────────────────────────────

        if _mtype_early != "crypto_5m" and not leader.get("allow_event_overlap", False):
            if self._same_event_position_exists(title):
                logging.info(
                    f"[GENGAR] SKIP {leader_name} same_event: {title[:40]}"
                )
                return False

        # Budget per-leader restante
        _budget_ = self._effective_budget(leader)
        _spent_  = self._spent.get(leader_name, 0.0)
        if _budget_ - _spent_ < RISK["min_size"] * RISK["min_price"]:
            logging.debug(
                f"[GENGAR] SKIP {leader_name} budget restante "
                f"${_budget_ - _spent_:.2f} insuficiente"
            )
            return False
        # ── Fin A2 short-circuit ──────────────────────────────────────────────

        # ── 1. Precio actual + market_info en PARALELO (LATENCY OPT Fase 1) ─────
        # Antes: book_data (serial) → checks → market_info (serial) = ~500-700ms
        # Ahora: book_data + market_info en paralelo = ~250-350ms
        # Cost: en caso skip (precio extremo) desperdicia 1 call gamma; beneficio
        # ~200ms en caso hit compensa (hit ratio esperado tras fixes Lucky: ~15%).
        book_task = asyncio.create_task(self._get_book(token_id))
        minfo_task = asyncio.create_task(self._fetch_market_info(session, token_id))
        book_data = await book_task
        if book_data is None:
            minfo_task.cancel()  # cancel market_info si book fallo — no lo vamos a usar
            logging.info(f"[GENGAR] SKIP book=None {title[:35]}")
            return False

        current_price = book_data["ask"]
        slippage = (current_price - leader_price) / max(leader_price, 0.01)

        # Resolver rango efectivo: per-leader override (p.ej. Lucky [0.10, 0.95]) o global
        _leader_range = leader.get("price_range_override")
        if _leader_range:
            _eff_min, _eff_max = _leader_range
            # Extremos "resuelto" se amplían: 0.01 bajo min y 0.01 sobre max
            _extreme_lo, _extreme_hi = max(0.01, _eff_min - 0.04), min(0.99, _eff_max + 0.04)
        else:
            _eff_min = self._leader_min_price(leader.get("name", "unknown"))
            _eff_max = RISK["max_price"]
            _extreme_lo, _extreme_hi = 0.05, 0.95

        # Detección rápida de mercado ya resuelto: precio extremo = evento terminado.
        # Cache 1h — no tiene sentido reintentar un partido que ya acabó.
        if current_price > _extreme_hi or current_price < _extreme_lo:
            self._stale_tokens[token_id] = now + 3600
            logging.info(
                f"[GENGAR] SKIP precio extremo ask={current_price:.3f} "
                f"(lider={leader_price:.3f}) — resuelto, cacheado 1h {title[:35]}"
            )
            return False

        # Precio actual fuera de rango efectivo → no entrar.
        # Cachear por 45s — precio puede volver al rango rápido en sports/intraday.
        if not (_eff_min <= current_price <= _eff_max):
            self._stale_tokens[token_id] = now + 45
            logging.info(
                f"[GENGAR] SKIP precio actual={current_price:.3f} fuera de [{_eff_min},{_eff_max}] "
                f"(lider={leader_price:.3f}) {title[:35]}"
            )
            return False

        max_slip = leader.get("max_slippage", RISK["max_slippage"])
        if slippage > max_slip:
            logging.info(
                f"[GENGAR] Rechazado slippage {slippage:.1%} > {max_slip:.0%} "
                f"(lider=${leader_price:.3f} actual=${current_price:.3f}) {title[:30]}"
            )
            return False

        # ── 2. Info de mercado (ya fetcheado en paralelo arriba) ───────────────
        try:
            market_info = await minfo_task
        except asyncio.CancelledError:
            market_info = {}
        except Exception as _e:
            logging.warning(f"[GENGAR] market_info parallel fetch error: {_e}")
            market_info = {}
        days_to_exp = market_info.get("days_to_expiry", 0.35)  # ~8h si unknown
        opp_token   = market_info.get("opp_token_id", "")
        side        = market_info.get("side", "YES")  # QUANT_UPGRADE v3

        # ── SAFETY FIX (2026-04-24): per-leader max_days_to_expiry ──────────
        # Evita que Joe copie markets "hottest year 2026" (8 meses resolución).
        # Aplicable a cualquier leader con max_days_to_expiry en config.
        _max_days = leader.get("max_days_to_expiry")
        if _max_days is not None and days_to_exp > _max_days:
            logging.info(
                f"[GENGAR] SKIP {leader.get('name','?')} days_to_exp={days_to_exp:.1f}d "
                f"> max_days={_max_days:.1f}d {title[:35]}"
            )
            # Cache para no re-evaluar constantemente
            self._stale_tokens[token_id] = now + 3600
            return False

        # ── 2b. Sports filter universal (aplica a chain/whale/REST por igual) ──
        # Obtener título real del mercado (chain signals tienen title genérico)
        _real_title = (market_info.get("question") or market_info.get("title") or title).lower()
        _mtype_real = classify_market(_real_title)
        if _mtype_real == "sports":
            # Ban draws — WR=25% (-$10.75 histórico). Sarpsborg -$7.70 era chain signal
            if any(k in _real_title for k in ("draw", "empate", "end in a draw", "the draw")):
                logging.info(f"[GENGAR] SKIP sports draw ban (chain/whale): {_real_title[:45]}")
                return False
            # Ban O/U 4.5+ (WR=0%)
            _is_ou_r = any(k in _real_title for k in ("o/u", "over", "under", "over/under"))
            if _is_ou_r and any(g in _real_title for g in [" 4.5", " 5.5", " 6.5", "/4.5", "/5.5"]):
                logging.info(f"[GENGAR] SKIP O/U 4.5+ ban (chain/whale): {_real_title[:45]}")
                return False
            # Ban BTTS at price < 0.70
            if any(k in _real_title for k in ("btts", "both teams to score")) and current_price < 0.70:
                logging.info(f"[GENGAR] SKIP BTTS precio {current_price:.2f} < 0.70 (chain/whale): {_real_title[:40]}")
                return False
            # Hard cap sports: max $1.00 per trade regardless of source
            # Se aplica más adelante en el sizing (variable market_type actualizada aquí)

        # ── v6: Pre-match vs live detection ──────────────────────────────────
        # Mercados live (<30 min): slippage máximo 5% — no entrar tarde en live sports
        # Mercados pre-partido (>30 min): slippage ya validado arriba (20%)
        _LIVE_THRESH_DAYS = 30 / 1440   # 30 minutos expresados en fracción de día
        if days_to_exp < _LIVE_THRESH_DAYS and slippage > 0.05:
            logging.info(
                f"[GENGAR] SKIP live mercado slippage {slippage:.1%} > 5% "
                f"(exp en {days_to_exp*1440:.0f}min lider={leader_price:.3f} "
                f"actual={current_price:.3f}) {title[:35]}"
            )
            self._stale_tokens[token_id] = now + 90   # TTL corto: reintenta en 90s
            return False

        # Anti-live-betting: if market expires in <30min AND slippage > 15%
        # → leader bet live (near resolution), price already moved to 0.99x, skip
        if days_to_exp < (30 / 1440) and abs(slippage) > 0.15:
            self._stale_tokens[token_id] = now + 1800  # 30 min cache
            logging.info(f"[GENGAR] SKIP live-bet detected: expires in {days_to_exp*1440:.0f}min slippage={slippage:.1%} {title[:35]}")
            return False

        # ── 3. Detectar arbitraje suma-cero (YES + NO < 1.00) ─────────────────
        if opp_token:
            opp_book = await self._get_book(opp_token)
            if opp_book:
                gas_cost = await self._get_gas_oracle().estimate_usdc("buy_order")
                arb = evaluate_arb(
                    yes_ask=current_price,
                    no_ask=opp_book["ask"],
                    gas_cost_usdc=gas_cost * 2,   # dos legs
                    position_usdc=RISK["max_trade_usdc"],
                )
                if arb.viable:
                    logging.info(
                        f"[ARB] Suma-cero detectada! YES={arb.yes_ask:.3f} "
                        f"NO={arb.no_ask:.3f} edge_neto={arb.net_edge:.4f}"
                    )
                    await self._execute_arb(
                        token_id, opp_token, arb,
                        title, leader, days_to_exp,
                    )
                    return True  # arb tiene prioridad sobre copy direccional

        # ── 4. Kelly sizing para trade direccional ────────────────────────────
        available   = await self._available_balance()
        latency_ms  = self._current_latency_ms()
        book_depth  = book_data.get("depth_usdc", 50.0)

        p_fill = estimate_p_fill(
            book_depth_usdc=book_depth,
            order_size_usdc=RISK["max_trade_usdc"],
            latency_ms=latency_ms,
            slippage_pct=max(0.0, slippage),
            max_slippage=RISK["max_slippage"],
        )

        # B = profit si gana (1.0 - precio de compra, por share)
        # L = stake completo perdido si resuelve contra (binary hold-to-resolution)
        # 2026-04-26 AUDIT FIX: era L = price × 0.50 (medio stake) lo cual oversize
        # Kelly 5×. Polymarket binary markets resolve a 0 o 1 — no hay early exit
        # parcial. Loss = full stake (price per share, $1 lost per losing share).
        B = 1.0 - current_price
        L = current_price   # full stake lost per share (FIX 2026-04-26)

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
                f"[GENGAR] Rechazado Kelly (f*={kelly_result.f_star:.4f} "
                f"k={kelly_result.k_lockup:.3f} p_fill={p_fill:.3f} "
                f"B={B:.3f} L={L:.3f}) {title[:30]}"
            )
            return False

        # Per-leader consecutive loss multiplier — reduce stake 50% after 3 consec losses
        leader_name_key = leader.get("name", "")
        consec = self._leader_consec_losses.get(leader_name_key, 0)
        if consec >= 3:
            stake_multiplier = 0.5
            logging.info(
                f"[GENGAR] {leader_name_key} consec_losses={consec} → stake×0.5"
            )
        else:
            stake_multiplier = 1.0

        # Hard caps sobre Kelly
        remaining_budget = self._effective_budget(leader) - self._spent[leader["name"]]

        # Sports cap: $0.50/trade durante validación (< 30 wins & WR ≥ 70%)
        #             $1.00/trade una vez superado el umbral (Fase 2)
        if _mtype_real == "sports":
            sports_wins = self._journal.count(leader=None, market_type="sports", won=True)
            sports_wr   = self._journal.win_rate(leader=None, market_type="sports", last_n=50)
            in_validation = sports_wins < self.SPORTS_WIN_THRESHOLD or sports_wr < self.SPORTS_WR_THRESHOLD
            _sports_cap = self.SPORTS_VALIDATION_MAX if in_validation else 1.00
            if in_validation:
                logging.debug(
                    f"[GENGAR] sports validacion cap=${_sports_cap:.2f} "
                    f"(wins={sports_wins}/{self.SPORTS_WIN_THRESHOLD} WR={sports_wr:.0%})"
                )
        else:
            _sports_cap = RISK["max_trade_usdc"]

        usdc_to_use = min(
            kelly_result.size_usdc * stake_multiplier,
            _sports_cap * stake_multiplier,
            remaining_budget,
            available,
            max(0.0, self._deployable() - self._open_usdc),   # FIX: no puede ser negativo
        )
        if usdc_to_use <= 0:
            logging.info(
                f"[GENGAR] SKIP budget agotado "
                f"kelly=${kelly_result.size_usdc:.2f} remaining=${remaining_budget:.2f} "
                f"deployable=${max(0.0, self._deployable()-self._open_usdc):.2f} {title[:25]}"
            )
            return False

        # ── 5. Validar EV neto (fees + gas) ──────────────────────────────────────
        # Formula: EV = usdc × (p_win/price - 1 - feeRate×(1-price)) - gas
        # Sports fee = 3% × (1-price) → 0.36-0.75% en golden zone [0.75-0.88]
        # Breakeven WR = price × (1 + feeRate × (1-price))
        gas_cost  = await self._get_gas_oracle().estimate_usdc("buy_order")
        p_win     = self._estimate_p_win(leader, market_type, current_price, side=side)
        fee_r     = _fee_rate(market_type)
        fee_usdc  = usdc_to_use * fee_r * (1 - current_price)
        ev_net    = usdc_to_use * (p_win / current_price - 1.0 - fee_r * (1 - current_price)) - gas_cost

        # Threshold: proporcional para sports (stake pequeño $0.50), absoluto para otros
        if _mtype_real == "sports":
            be_wr       = current_price * (1 + fee_r * (1 - current_price))  # breakeven WR exacto
            ev_min      = max(usdc_to_use * MIN_EV_PCT_SPORTS, 0.01)
            ev_pct      = ev_net / usdc_to_use if usdc_to_use > 0 else 0
            if ev_net < ev_min:
                logging.info(
                    f"[GENGAR] SKIP sports EV=${ev_net:.3f} ({ev_pct:.1%}/stake) < ${ev_min:.3f} "
                    f"| p_win={p_win:.3f} BE_WR={be_wr:.3f} price={current_price:.3f} "
                    f"fee=${fee_usdc:.4f}({fee_r:.1%}x{1-current_price:.2f}) gas=${gas_cost:.4f} | {title[:30]}"
                )
                return False
            logging.info(
                f"[GENGAR] sports EV OK ${ev_net:.3f} ({ev_pct:.1%}/stake) "
                f"| p_win={p_win:.3f} BE_WR={be_wr:.3f} price={current_price:.3f} "
                f"fee=${fee_usdc:.4f} gas=${gas_cost:.4f}"
            )
        else:
            if ev_net < MIN_EV_USDC:
                logging.info(
                    f"[GENGAR] SKIP EV=${ev_net:.3f} < ${MIN_EV_USDC} "
                    f"(p_win={p_win:.3f} price={current_price:.3f} "
                    f"fee={fee_r:.1%} gas=${gas_cost:.4f}) {title[:30]}"
                )
                return False

        size        = max(round(usdc_to_use / current_price, 2), RISK["min_size"])
        actual_usdc = round(size * current_price, 2)
        net_edge    = (p_fill * B - (1 - p_fill) * L) * actual_usdc  # Kelly edge (for logging)

        # Optimistic lock — prevents race condition between ChainWatcher + REST loop
        # placing the same order before _seen_tokens is updated (asyncio cooperative)
        if token_id in self._seen_tokens:
            return False
        self._seen_tokens.add(token_id)

        logging.info(
            f"[GENGAR] [{leader['name']}] {title[:40]}\n"
            f"       leader={leader_price:.3f} actual={current_price:.3f} "
            f"slippage={slippage:.1%} side={side}\n"
            f"       p_fill={p_fill:.3f} p_win={p_win:.3f} f*={kelly_result.f_star:.4f} "
            f"k={kelly_result.k_lockup:.3f} kelly=${kelly_result.size_usdc:.2f}\n"
            f"       size={size}sh ${actual_usdc:.2f} "
            f"EV_net=${ev_net:.3f} gas=${gas_cost:.5f} "
            f"days={days_to_exp:.1f}"
        )

        # ── PAPER MODE gate: log señal sin colocar orden real ────────────────────
        if leader.get("paper", False):
            logging.info(
                f"[PAPER-SPORTS] {leader['name'].upper()} WOULD-BUY {title[:45]}\n"
                f"               price={current_price:.3f} side={side} ${actual_usdc:.2f} "
                f"EV={ev_net:.3f} p_win={p_win:.1%} days={days_to_exp:.1f}\n"
                f"               → Sin orden real. Monitorear resolución para validar WR."
            )
            # Registrar en TG_STATE con flag _paper para que /positions lo muestre
            TG_STATE["open_positions"][token_id] = {
                "asset":           title,
                "leader":          leader["name"],
                "side":            side,
                "size_usdc":       actual_usdc,
                "entry_price":     current_price,
                "live_price":      current_price,
                "strategy":        f"PAPER_{leader['name'].upper()}",
                "market_url":      market_info.get("market_url", ""),
                "market_type":     market_type,
                "p_win_estimated": p_win,
                "_open_ts":        time.time(),
                "_paper":          True,   # flag: no real money
            }
            return True  # tratar como "colocado" para dedup de _seen_tokens
        # ─────────────────────────────────────────────────────────────────────

        # Strategy tag: usar override explícito del leader si existe (p.ej. Lucky → "COPY_LUCKY"),
        # si no el default `COPY_{leader.name.upper()}`
        _strategy_tag = leader.get("strategy_tag") or f"COPY_{leader['name'].upper()}"
        await self._place_order(
            token_id, current_price, size, actual_usdc, title, leader,
            p_fill=p_fill, ev_net=net_edge, strategy=_strategy_tag,
            market_url=market_info.get("market_url", ""),
            market_type=market_type, p_win=p_win, side=side,  # QUANT_UPGRADE v2, v3
        )
        return True

    # ── Ejecución de arbitraje suma-cero ──────────────────────────────────────

    async def _execute_arb(self, yes_token: str, no_token: str, arb,
                           title: str, leader: dict, days_to_exp: float):
        """
        Coloca ambas patas del arb (YES + NO) lo más cerca posible del mismo bloque.
        Sin soporte de smart contract FOK real → GTC con ventana de 5s.
        """
        available = await self._available_balance()
        # Capital para cada pata: dividimos equitativamente
        per_leg_usdc = min(
            RISK["max_trade_usdc"] / 2,
            available / 2,
        )
        if per_leg_usdc < 1.0:
            return

        size_yes = max(round(per_leg_usdc / arb.yes_ask, 2), RISK["min_size"])
        size_no  = max(round(per_leg_usdc / arb.no_ask,  2), RISK["min_size"])

        logging.info(
            f"[ARB] Ejecutando YES+NO | "
            f"YES={arb.yes_ask:.3f}×{size_yes}sh "
            f"NO={arb.no_ask:.3f}×{size_no}sh | "
            f"edge_neto={arb.net_edge:.4f}"
        )

        if CONFIG.dry_run:
            cost = round(size_yes * arb.yes_ask + size_no * arb.no_ask, 2)
            self._open_usdc += cost
            return

        # Pata YES
        yes_ok = await self._place_order(
            yes_token, arb.yes_ask, size_yes,
            round(size_yes * arb.yes_ask, 2),
            f"{title} [ARB-YES]", leader,
            p_fill=0.9, ev_net=arb.net_edge, strategy="ARB_ZERO_SUM",
        )

        if not yes_ok:
            logging.warning("[ARB] Pata YES fallida — abortando NO para no quedar expuesto")
            return

        # Pata NO (leg risk: si falla, tenemos exposición direccional YES)
        no_ok = await self._place_order(
            no_token, arb.no_ask, size_no,
            round(size_no * arb.no_ask, 2),
            f"{title} [ARB-NO]", leader,
            p_fill=0.9, ev_net=arb.net_edge, strategy="ARB_ZERO_SUM",
        )

        if not no_ok:
            logging.error(
                "[ARB] Pata NO fallida con YES ejecutada — "
                "posición YES abierta sin hedge. Revisar manualmente."
            )

    # ── Colocación de orden individual ────────────────────────────────────────

    async def _execute_pyramid(self, token_id: str, current_price: float, leader: dict):
        """
        Añade 30% del tamaño original a una posición ganadora (pyramiding).
        Solo se ejecuta cuando el líder confirma la misma posición y el precio
        subió ≥0.05 desde nuestra entrada original.
        """
        try:
            available = await self._available_balance()
            original_usdc = self._entry_prices.get(token_id, 0.0) * RISK["min_size"]
            pyramid_usdc  = round(min(
                original_usdc * 0.30,       # 30% del tamaño original estimado
                RISK["max_trade_usdc"] * 0.5,  # nunca más de 50% del max_trade
                available * 0.03,           # max 3% del balance disponible
                2.00,                       # hard cap $2.00 para pyramiding
            ), 2)
            if pyramid_usdc < 0.50:
                logging.debug(f"[PYRAMID] Tamaño insuficiente ${pyramid_usdc:.2f} — skip")
                return

            size = round(pyramid_usdc / current_price, 2)
            bid  = round(current_price + 0.001, 3)

            if CONFIG.dry_run:
                logging.info(
                    f"[PYRAMID] [SIM] {token_id[:12]}... ${pyramid_usdc:.2f} @ {bid:.3f}"
                )
                return

            order = OrderArgs(token_id=token_id, price=bid, size=size, side="BUY")
            # LATENCY FIX #1: non-blocking
            _loop = asyncio.get_event_loop()
            resp  = await _loop.run_in_executor(None, lambda: self.client.post_order(order, OrderType.FOK))
            if resp and resp.get("success"):
                self._open_usdc += pyramid_usdc
                logging.info(
                    f"[PYRAMID] >> ADD ${pyramid_usdc:.2f} @ {bid:.3f} "
                    f"token={token_id[:12]}... entry_orig={self._entry_prices.get(token_id, 0):.3f}"
                )
            else:
                logging.debug(f"[PYRAMID] FOK no ejecutado: {resp}")
        except Exception as e:
            logging.warning(f"[PYRAMID] Error: {e}")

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
        strategy:    str   = "COPY_TRADE",
        market_url:  str   = "",
        market_type: str   = "other",
        p_win:       float = 0.0,   # QUANT_UPGRADE v2
        side:        str   = "YES", # "YES" or "NO" from market outcomes
    ) -> bool:
        """Coloca una orden GTC. Retorna True si fue aceptada.

        AUDIT FIX 2026-04-26: budget reservation atómico.
        Reservamos capital ANTES de placement (con lock), luego ejecutamos.
        Si placement falla, devolvemos la reserva.
        Esto previene race con 12 workers paralelos sin lock.
        """
        # ── ATOMIC BUDGET RESERVATION (audit fix) ─────────────────────────
        async with self._budget_lock:
            # Re-check deployable bajo lock (otros workers pueden haber gastado)
            if self._open_usdc + actual_usdc > self._deployable():
                logging.info(
                    f"[GENGAR] SKIP {leader.get('name','?')} budget race-blocked: "
                    f"reserve ${actual_usdc:.2f} excede deployable "
                    f"${self._deployable() - self._open_usdc:.2f}"
                )
                return False
            # Reservar
            self._open_usdc             += actual_usdc
            self._spent[leader["name"]] += actual_usdc

        if CONFIG.dry_run:
            # DRY_RUN: ya se hizo la "reserva" arriba. Solo persistir.
            self._leader_tokens[leader["name"]].add(token_id)
            self._entry_prices[token_id]     = price   # registrar para pyramiding
            return True

        order_placed = False
        try:
            bid    = round(price + 0.001, 3)
            order  = OrderArgs(token_id=token_id, price=bid, size=size, side="BUY")
            # LATENCY FIX #1 (2026-04-24): ambos client.* son sync blocking.
            # Antes bloqueaban el event loop 300-800ms → ningún otro leader
            # podía ser polled. Ahora corren en executor thread (no async-IO
            # pero al menos no bloquea).
            loop   = asyncio.get_event_loop()
            signed = await loop.run_in_executor(None, lambda: self.client.create_order(order))
            resp   = await loop.run_in_executor(None, lambda: self.client.post_order(signed, OrderType.GTC))

            if resp.get("success"):
                # Reserva ya hecha; solo confirmar el resto del state
                order_placed = True
                self._trade_leader[token_id] = leader["name"]
                self._save_trade_leader()   # persistir para sobrevivir restarts
                self._seen_tokens.add(token_id)        # bloquear mismo token este periodo
                self._leader_tokens[leader["name"]].add(token_id)  # bloquear para este lider toda la sesion
                self._entry_prices[token_id] = price   # registrar precio de entrada para pyramiding
                oid = resp.get("orderID", "?")[:10]
                logging.info(
                    f"[GENGAR] ORDER FILLED  {leader['name'].upper()} -> {title[:35]}"
                    f"  ${actual_usdc:.2f} @ {price:.3f}  EV=+{ev_net:.4f}"
                    f"  [{oid}]"
                )
                # Actualizar estado compartido para comandos Telegram
                TG_STATE["open_positions"][token_id] = {
                    "asset":           title,
                    "leader":          leader["name"],
                    "side":            side,    # "YES" or "NO" — from market outcomes
                    "size_usdc":       actual_usdc,
                    "entry_price":     price,
                    "live_price":      price,
                    "strategy":        strategy,
                    "market_url":      market_url,
                    "market_type":     market_type,
                    "p_win_estimated": p_win,   # QUANT_UPGRADE v2
                    "_open_ts":        time.time(),
                }
                TG_STATE["leaders"].setdefault(leader["name"], {"spent": 0.0, "budget": 0.0})
                TG_STATE["leaders"][leader["name"]]["spent"]  = self._spent[leader["name"]]
                TG_STATE["leaders"][leader["name"]]["budget"] = self._effective_budget(leader)
                TG_STATE["balance"] = await self._available_balance()

                mode = " [SIM]" if CONFIG.dry_run else ""
                url_line = f"\n{market_url}" if market_url else ""
                asyncio.create_task(_tg(
                    f"TRADE ABIERTO{mode}\n"
                    f"{title[:40]}\n"
                    f"Lider:   {leader['name']}\n"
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
                logging.warning(f"[GENGAR] Rechazada: {resp.get('errorMsg','?')}")
                # AUDIT FIX 2026-04-26: refund la reserva si placement falla
                async with self._budget_lock:
                    self._open_usdc             -= actual_usdc
                    self._spent[leader["name"]] -= actual_usdc
                return False
        except Exception as e:
            logging.error(f"[GENGAR] Error placing order: {type(e).__name__}: {e}")
            # AUDIT FIX 2026-04-26: refund la reserva en exception
            if not order_placed:
                async with self._budget_lock:
                    self._open_usdc             -= actual_usdc
                    self._spent[leader["name"]] -= actual_usdc
            return False

    # ── Monitor de profit / resolución ────────────────────────────────────────

    async def _profit_monitor(self, session: aiohttp.ClientSession):
        await asyncio.sleep(20)
        while True:
            try:
                await self._scan_wallet_positions(session)
                self._check_milestones()
                self._log_capital_status()
            except Exception as e:
                logging.error(f"[PROFIT] {e}")
            await asyncio.sleep(RISK["monitor_interval_s"])

    async def _scan_wallet_positions(self, session: aiohttp.ClientSession):
        url = f"{RISK['data_api']}/positions?user={WALLET}&sizeThreshold=0"
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status != 200:
                return
            positions = await r.json()

        _bracket_watch: dict[str, dict] = {}  # v5: bracket rebalanceo tracking

        for p in (positions or []):
            token_id = p.get("asset") or p.get("token_id") or ""
            if not token_id or token_id in self._monitor_closed:
                continue

            title     = p.get("title", "") or ""
            price     = float(p.get("curPrice") or 0)
            size      = float(p.get("size") or 0)
            cost      = float(p.get("initialValue") or 0)

            # ── PNR: track price snapshot para velocity (Criterio A) ──────────
            now = time.time()
            if token_id not in self._price_snapshots:
                self._price_snapshots[token_id] = []
            self._price_snapshots[token_id].append((now, price))
            # Mantener solo últimos 10 min de snapshots
            self._price_snapshots[token_id] = [
                (ts, pr) for ts, pr in self._price_snapshots[token_id]
                if now - ts <= 600
            ]
            # ─────────────────────────────────────────────────────────────────

            if price >= 0.95:
                pnl = round(size - cost, 2)
                logging.info(f"[PROFIT] [WIN]  {title[:40]}  +${pnl:.2f}")
                self._pnl_session += pnl
                self._open_usdc    = max(0.0, self._open_usdc - cost)
                if token_id in self._trade_leader:
                    self._update_leader_pnl(self._trade_leader[token_id], pnl)
                TG_STATE["open_positions"].pop(token_id, None)
                TG_STATE["wins"] += 1
                TG_STATE["pnl_session"] = self._pnl_session
                TG_STATE["closed"].append({"asset": title, "pnl_usdc": pnl, "exit_price": price})
                if len(TG_STATE["closed"]) > 50:
                    TG_STATE["closed"] = TG_STATE["closed"][-50:]
                kill_msg = record_win(title, pnl)
                asyncio.create_task(_tg(
                    f"{kill_msg}\n"
                    f"{title[:40]}\n"
                    f"P&L sesion: +${self._pnl_session:.2f}"
                ))
                if not CONFIG.dry_run:
                    neg_risk = p.get("negativeRisk", False)
                    redeemable = p.get("redeemable", False)
                    mergeable  = p.get("mergeable", False)
                    cid_hex    = p.get("conditionId", "")
                    o_idx      = p.get("outcomeIndex", 0)
                    opp_size   = float(p.get("oppositeSize") or 0)
                    # ── ROCE/hora take-profit (v4): vender anticipado si ≥18h ──────
                    # Quant: hold-to-expiry SIEMPRE gana vs cierre < $0.98.
                    # Solo cerrar si precio >= 0.98 Y aún quedan ≥18h → capital libre.
                    if price >= 0.98 and not redeemable and not mergeable:
                        minfo      = await self._fetch_market_info(session, token_id)
                        hours_left = minfo.get("days_to_expiry", 0.0) * 24
                        if hours_left >= 18:
                            logging.info(
                                f"[ROCE] Take-profit anticipado {title[:35]} "
                                f"@ {price:.3f} ({hours_left:.0f}h restantes)"
                            )
                            asyncio.create_task(_tg(
                                f"ROCE TAKE-PROFIT\n{title[:40]}\n"
                                f"Precio: {price:.3f} | {hours_left:.0f}h restantes\n"
                                f"Cerrando anticipado (ROCE/hora optimizado)"
                            ))
                            asyncio.create_task(self._sell_position_clob(
                                token_id, size, price, title
                            ))
                    # ─────────────────────────────────────────────────────────────
                    if neg_risk and price >= 0.999 and redeemable and cid_hex:
                        # negativeRisk fully resolved → NegRiskAdapter (CTF estándar da $0)
                        await self._redeem_neg_risk(cid_hex, token_id, size, title)
                    elif neg_risk and price < 1.0:
                        # negativeRisk NO position still moving toward $1 → sell on CLOB
                        asyncio.create_task(self._sell_position_clob(token_id, size, price, title))
                    elif neg_risk and redeemable:
                        # negativeRisk redeemable but no cid → try CLOB as fallback
                        asyncio.create_task(self._sell_position_clob(token_id, size, price, title))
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
                    "strategy": "COPY_TRADE",
                })
                leader_name = self._trade_leader.get(token_id, "unknown")
                open_pos    = TG_STATE["open_positions"].get(token_id, {})
                # Reset consecutive loss counter on WIN
                if leader_name in self._leader_consec_losses:
                    self._leader_consec_losses[leader_name] = 0
                # Only journal positions that copy_trader actually bought
                # (token_id in self._trade_leader means we placed this buy).
                # Motor C and other external strategies have their own journals.
                if token_id not in self._journaled_resolved and (token_id in self._trade_leader or open_pos):
                    self._journaled_resolved.add(token_id)
                    asyncio.create_task(self._journal.record(JournalEntry(
                        ts=time.time(), leader=leader_name,
                        market_type=open_pos.get("market_type", classify_market(title)),
                        token_id=token_id, title=title,
                        entry_price=open_pos.get("entry_price", cost / max(size, 1)),
                        exit_price=1.0, size_usdc=cost, pnl=pnl, won=True,
                        p_win_estimated=open_pos.get("p_win_estimated", 0.0),
                        strategy=open_pos.get("strategy", "GENGAR"),
                    )))

            # ── Caso especial: redeemable con curPrice=0 (mercado expirado ganado)
            # La API devuelve curPrice=0 para mercados ya resueltos aunque ganamos.
            # Si redeemable=True y price=0 → el outcome que compramos ganó.
            elif price == 0 and p.get("redeemable") and not CONFIG.dry_run:
                # negativeRisk positions at price=0 are losses ($0 payout) — skip, don't waste gas
                if p.get("negativeRisk"):
                    self._monitor_closed.add(token_id)
                    self._save_monitor_closed()
                    continue
                cid_hex   = p.get("conditionId", "")
                o_idx     = p.get("outcomeIndex", 0)
                mergeable = p.get("mergeable", False)
                opp_size  = float(p.get("oppositeSize") or 0)
                if cid_hex:
                    logging.info(f"[PROFIT] REDIMIENDO {title[:40]} ({size:.2f}sh)")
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
                        logging.warning(f"[PROFIT] Reintentará {title[:30]}: {redeem_err}")
                    await asyncio.sleep(10)  # espaciar redenciones para evitar 429

            # ── DYNAMIC KELLY EXIT — backtest 10M: Sharpe 0.500 vs Hold 0.281 ──
            # Salir cuando EV_hold < EV_MIN_THRESHOLD (capital mejor usado en otro trade)
            # EV_hold = p_win(current_price) - current_price
            # Crossover empírico: EV vuelve negativo en price > 0.98 (calibración parquet)
            # Caso especial: price > 0.98 Y redeemable=False → sell anticipado para liberar capital
            elif 0.05 < price < 0.95:
                # ── Stop-Loss @0.30 (v2-sl) ─────────────────────────────────────
                # backtest 80 parquet files: SL@0.30 mejora PnL +36% vs Hold
                if price <= 0.30 and not p.get("redeemable", False):
                    open_pos_sl = TG_STATE["open_positions"].get(token_id, {})
                    entry_px_sl = open_pos_sl.get("entry_price", 1.0)
                    if entry_px_sl >= 0.35:  # solo SL si entramos mid-range (no deep OTM copia)
                        pnl_sl = round(price * size - cost, 2)
                        logging.info(
                            f"[SL] STOP_LOSS @ {price:.3f} — {title[:40]} "
                            f"(entry={entry_px_sl:.3f} pnl~${pnl_sl:+.2f})"
                        )
                        asyncio.create_task(_tg(
                            f"STOP-LOSS\n{title[:40]}\n"
                            f"Precio: {price:.3f} (entrada: {entry_px_sl:.3f})\n"
                            f"SL@0.30 — backtest +36% PnL vs Hold"
                        ))
                        asyncio.create_task(self._sell_position_clob(token_id, size, price, title))
                        self._monitor_closed.add(token_id)
                        self._save_monitor_closed()
                        self._pnl_session   += pnl_sl
                        self._open_usdc      = max(0.0, self._open_usdc - cost)
                        TG_STATE["open_positions"].pop(token_id, None)
                        TG_STATE["losses"]  += 1
                        TG_STATE["pnl_session"] = self._pnl_session
                        leader_name_sl = self._trade_leader.get(token_id, "unknown")
                        if leader_name_sl in self._leader_consec_losses:
                            self._leader_consec_losses[leader_name_sl] += 1
                        # Only journal positions THIS copy_trader opened (guard against
                        # Motor C / external strategies being misattributed to GENGAR)
                        if token_id not in self._journaled_resolved and (
                            token_id in self._trade_leader or open_pos_sl
                        ):
                            self._journaled_resolved.add(token_id)
                            asyncio.create_task(self._journal.record(JournalEntry(
                                ts=time.time(), leader=leader_name_sl,
                                market_type=open_pos_sl.get("market_type", classify_market(title)),
                                token_id=token_id, title=title,
                                entry_price=entry_px_sl, exit_price=price,
                                size_usdc=cost, pnl=pnl_sl, won=False,
                                p_win_estimated=open_pos_sl.get("p_win_estimated", 0.0),
                                strategy=open_pos_sl.get("strategy", "GENGAR"),
                            )))
                        continue  # posición cerrada → siguiente
                # ── Kelly exit ───────────────────────────────────────────────────
                p_win_dyn = get_range_win_prob(price)
                ev_hold   = p_win_dyn - price
                EV_SELL_THRESHOLD = 0.015  # backtest: Kelly sale cuando EV_hold < 0.02
                if ev_hold < EV_SELL_THRESHOLD and not p.get("redeemable", False):
                    # EV cruzó el umbral mínimo — capital puede usarse mejor
                    logging.info(
                        f"[KELLY_EXIT] EV_hold={ev_hold:+.3f} < {EV_SELL_THRESHOLD} "
                        f"@ price={price:.3f} — cerrando anticipado: {title[:40]}"
                    )
                    asyncio.create_task(_tg(
                        f"KELLY EXIT (EV dinámico)\n{title[:40]}\n"
                        f"Precio: {price:.3f} | EV_hold={ev_hold:+.3f} → SELL"
                    ))
                    asyncio.create_task(self._sell_position_clob(token_id, size, price, title))
                    self._monitor_closed.add(token_id)
                    self._save_monitor_closed()
            # ─────────────────────────────────────────────────────────────────

            elif 0 < price <= 0.05:
                # Capture ownership BEFORE pop (Motor C / external strategies won't be in _trade_leader
                # or open_positions, so we skip writing their positions to our journal)
                _is_ours_loss = (token_id in self._trade_leader or
                                 bool(TG_STATE["open_positions"].get(token_id)))
                pnl = round(-cost, 2)
                logging.info(f"[PROFIT] [LOSS]  {title[:40]}  ${pnl:.2f}")
                self._pnl_session += pnl
                self._open_usdc    = max(0.0, self._open_usdc - cost)
                if token_id in self._trade_leader:
                    self._update_leader_pnl(self._trade_leader[token_id], pnl)
                TG_STATE["open_positions"].pop(token_id, None)
                TG_STATE["losses"] += 1
                TG_STATE["pnl_session"] = self._pnl_session
                TG_STATE["closed"].append({"asset": title, "pnl_usdc": pnl, "exit_price": 0.0})
                if len(TG_STATE["closed"]) > 50:
                    TG_STATE["closed"] = TG_STATE["closed"][-50:]
                death_msg = record_loss(title, pnl)
                asyncio.create_task(_tg(
                    f"{death_msg}\n"
                    f"{title[:40]}\n"
                    f"P&L sesion: ${self._pnl_session:.2f}"
                ))
                self._monitor_closed.add(token_id)
                self._save_monitor_closed()
                await bus.publish("TRADE_CLOSED", {
                    "token_id": token_id, "asset": title,
                    "direction": "BUY", "exit_price": 0.0,
                    "pnl_usdc": pnl, "duration_s": 300,
                    "strategy": "COPY_TRADE",
                })
                leader_name = self._trade_leader.get(token_id, "unknown")
                open_pos    = TG_STATE["open_positions"].get(token_id, {})
                # Increment consecutive loss counter on LOSS
                if leader_name in self._leader_consec_losses:
                    self._leader_consec_losses[leader_name] += 1
                    consec_now = self._leader_consec_losses[leader_name]
                    if consec_now >= 3:
                        logging.warning(
                            f"[GENGAR] {leader_name} ha acumulado {consec_now} pérdidas "
                            f"consecutivas — próximo trade con stake×0.5"
                        )
                if token_id not in self._journaled_resolved and _is_ours_loss:
                    self._journaled_resolved.add(token_id)
                    asyncio.create_task(self._journal.record(JournalEntry(
                        ts=time.time(), leader=leader_name,
                        market_type=open_pos.get("market_type", classify_market(title)),
                        token_id=token_id, title=title,
                        entry_price=open_pos.get("entry_price", cost / max(size, 1)),
                        exit_price=0.0, size_usdc=cost, pnl=pnl, won=False,
                        p_win_estimated=open_pos.get("p_win_estimated", 0.0),
                        strategy=open_pos.get("strategy", "GENGAR"),
                    )))

            # ── PNR: zona intermedia (0.05 < precio < 0.40) ─────────────────
            elif 0.05 < price < 0.40 and not CONFIG.dry_run:
                pnr_triggered, pnr_reason = self._check_pnr(token_id, price)
                # Criterio C: liquidez baja en zona de distress (PNR_MODEL v4)
                if not pnr_triggered and price < 0.25:
                    residual_usdc = round(size * price, 2)
                    if residual_usdc >= 0.50:
                        try:
                            book = await self.client.get_order_book(token_id)
                            bids = sorted(book.bids or [], key=lambda x: -float(x.price))
                            if bids:
                                bid_sz_usd = float(bids[0].price) * float(bids[0].size)
                                if bid_sz_usd < 50.0:
                                    pnr_triggered = True
                                    pnr_reason = (
                                        f"PNR-C: bid_size=${bid_sz_usd:.1f}<$50 "
                                        f"@ {price:.3f} residual=${residual_usdc:.2f}"
                                    )
                        except Exception as _pnr_e:
                            logging.debug(f"[PNR-C] book {token_id[:10]}: {_pnr_e}")
                if pnr_triggered:
                    asyncio.create_task(self._pnr_sell(token_id, size, price, cost, title))
                else:
                    logging.debug(f"[PNR] Monitoreando {title[:35]} @ {price:.3f}")

            # v5: acumular posiciones activas para bracket rebalanceo
            if 0.15 < price < 0.95 and token_id not in self._monitor_closed:
                _bracket_watch[token_id] = {
                    "price": price, "title": title, "size": size, "cost": cost
                }
            # ─────────────────────────────────────────────────────────────────

        # ── Bracket Rebalanceo (v5): cerrar perdedora si hay ganadora en mismo evento ──
        if len(_bracket_watch) >= 2 and not CONFIG.dry_run:
            import re as _re

            def _evt_base(t: str) -> str:
                return _re.split(
                    r"[:\|]|(O/U)|(BTTS)|(Both Teams)|(over/under)",
                    t, flags=_re.I
                )[0].strip().lower()

            winners = [(tid, pd) for tid, pd in _bracket_watch.items()
                       if pd["price"] > 0.80]
            losers  = [(tid, pd) for tid, pd in _bracket_watch.items()
                       if pd["price"] < 0.30]
            _closed_by_bracket: set[str] = set()

            for w_tid, w_pos in winners:
                w_base = _evt_base(w_pos["title"])
                if len(w_base) < 10:
                    continue
                for l_tid, l_pos in losers:
                    if l_tid in _closed_by_bracket or l_tid in self._monitor_closed:
                        continue
                    l_base = _evt_base(l_pos["title"])
                    if len(l_base) < 10:
                        continue
                    if w_base[:15] in l_base or l_base[:15] in w_base:
                        residual = round(l_pos["size"] * l_pos["price"], 2)
                        if residual < 0.30:
                            continue  # no vale el gas
                        logging.info(
                            f"[BRACKET] Cerrando perdedora: {l_pos['title'][:35]} "
                            f"@ {l_pos['price']:.3f} "
                            f"(ganadora: {w_pos['title'][:25]} @ {w_pos['price']:.3f})"
                        )
                        asyncio.create_task(_tg(
                            f"BRACKET REBALANCEO\n"
                            f"Ganadora: {w_pos['title'][:40]} @ {w_pos['price']:.3f}\n"
                            f"Cerrando: {l_pos['title'][:40]} @ {l_pos['price']:.3f}"
                        ))
                        asyncio.create_task(self._pnr_sell(
                            l_tid, l_pos["size"], l_pos["price"],
                            l_pos["cost"], l_pos["title"]
                        ))
                        _closed_by_bracket.add(l_tid)
        # ─────────────────────────────────────────────────────────────────────


    # ── PNR: Punto de No Retorno — stop-loss probabilístico ──────────────────

    def _check_pnr(self, token_id: str, price: float) -> tuple:
        """
        Retorna (triggered: bool, reason: str).
        Calibrado con journal: 4/4 losers → $0.00, recovery rate = 0%.
        # PNR_MODEL v2
        """
        # Criterio B: umbral de reversión estadística absoluto
        if price < 0.15:
            return True, f"PNR-B: precio {price:.3f} < 0.15 (recovery_rate=0%)"

        # Criterio A: velocity (requiere historial de ≥3 min)
        snaps = self._price_snapshots.get(token_id, [])
        now   = time.time()
        # Buscar snapshot más cercano al punto de 3 min atrás
        three_min_ago = now - 180
        older = [(ts, pr) for ts, pr in snaps if ts <= three_min_ago]
        if older:
            # El más reciente de los "viejos" = referencia de 3 min
            ref_ts, ref_price = max(older, key=lambda x: x[0])
            delta = price - ref_price
            if delta < -0.22 and price < 0.35:
                return True, f"PNR-A: Δ3min={delta:.3f} precio={price:.3f}"

        return False, ""

    async def _pnr_sell(self, token_id: str, size: float, price: float,
                        cost: float, title: str):
        """
        Stop-loss de emergencia: vende tokens en CLOB al mejor bid disponible.
        Captura 24-36% del capital vs pérdida total a $0.
        # PNR_MODEL v2
        """
        # Re-verificar que no se haya cerrado ya (carrera entre monitor y PNR)
        if token_id in self._monitor_closed:
            return

        # Guard: solo actuar en posiciones que copy_trader abrió.
        # Motor C y otras estrategias tienen sus propios journals y stop-loss.
        # Si el token no está en _trade_leader, no es nuestro — saltar.
        if token_id not in self._trade_leader and token_id not in TG_STATE.get("open_positions", {}):
            return

        reason = f"precio={price:.3f}"
        pnr_triggered, reason = self._check_pnr(token_id, price)
        if not pnr_triggered:
            return   # Condición mejoró entre detección y ejecución

        sell_price = max(0.01, round(price - 0.005, 3))   # tick de margen
        sell_size  = round(size, 2)

        if sell_size < 1.0:
            logging.warning(f"[PNR] {title[:30]}: size {sell_size:.2f} < 1 token, skip")
            return

        logging.info(f"[PNR] [STOP]  {title[:40]}  {reason}  sell {sell_size:.1f}sh @ {sell_price:.3f}")

        try:
            order  = OrderArgs(token_id=token_id, price=sell_price,
                               size=sell_size, side="SELL")
            loop   = asyncio.get_event_loop()
            signed = await loop.run_in_executor(None, lambda: self.client.create_order(order))
            resp   = await loop.run_in_executor(None, lambda: self.client.post_order(signed, OrderType.GTC))

            if resp.get("success"):
                proceeds = sell_size * sell_price
                pnl      = round(proceeds - cost, 2)
                logging.info(
                    f"[PNR] EJECUTADO {title[:40]} -> ${proceeds:.2f} recuperados | "
                    f"P&L={pnl:+.2f} vs pérdida total -${cost:.2f}"
                )
                asyncio.create_task(_tg(
                    f"🛑 PNR STOP-LOSS\n{title[:40]}\n"
                    f"{reason}\n"
                    f"Recuperado: ${proceeds:.2f} / P&L={pnl:+.2f}"
                ))
                # Registrar en journal como LOSS parcial
                open_pos    = TG_STATE["open_positions"].pop(token_id, {})
                leader_name = self._trade_leader.get(token_id, "unknown")
                asyncio.create_task(self._journal.record(JournalEntry(
                    ts=time.time(), leader=leader_name,
                    market_type=open_pos.get("market_type", classify_market(title)),
                    token_id=token_id, title=title,
                    entry_price=open_pos.get("entry_price", cost / max(size, 1)),
                    exit_price=sell_price, size_usdc=cost, pnl=pnl, won=False,
                    p_win_estimated=open_pos.get("p_win_estimated", 0.0),
                    strategy="GENGAR",
                )))
                self._monitor_closed.add(token_id)
                self._save_monitor_closed()
                self._pnl_session += pnl
                self._open_usdc    = max(0.0, self._open_usdc - cost)
                if token_id in self._trade_leader:
                    self._update_leader_pnl(self._trade_leader[token_id], pnl)
                TG_STATE["losses"]      += 1
                TG_STATE["pnl_session"]  = self._pnl_session
                TG_STATE["closed"].append({"asset": title, "pnl_usdc": pnl, "exit_price": sell_price})
            else:
                logging.warning(f"[PNR] Venta rechazada: {resp.get('errorMsg','?')}")

        except Exception as e:
            logging.error(f"[PNR] Error vendiendo {title[:30]}: {e}")

    # ── Sell on CLOB (negativeRisk positions) ────────────────────────────────

    async def _sell_position_clob(self, token_id: str, size: float,
                                  current_price: float, title: str):
        """Vende posición en CLOB al precio de mercado (para negativeRisk NO positions)."""
        try:
            # Precio de venta: bid actual menos un tick de margen (0.001)
            sell_price = round(min(current_price, 0.999) - 0.001, 3)
            sell_size  = round(size, 2)
            if sell_size < 1.0 or sell_price < 0.90:
                logging.warning(f"[SELL] {title[:30]}: precio/size fuera de rango ({sell_price}/{sell_size})")
                return
            order  = OrderArgs(token_id=token_id, price=sell_price,
                               size=sell_size, side="SELL")
            loop   = asyncio.get_event_loop()
            signed = await loop.run_in_executor(None, lambda: self.client.create_order(order))
            resp   = await loop.run_in_executor(None, lambda: self.client.post_order(signed, OrderType.GTC))
            if resp.get("success"):
                logging.info(f"[SELL] {title[:40]} {sell_size:.2f}sh @ ${sell_price:.3f} "
                             f"-> ${sell_size*sell_price:.2f} USDC order={resp.get('orderID','')[:8]}")
            else:
                logging.warning(f"[SELL] Rechazada: {resp.get('errorMsg','?')}")
        except Exception as e:
            logging.error(f"[SELL] {title[:30]}: {e}")

    # ── Redeem / Merge on-chain ───────────────────────────────────────────────

    async def _redeem_position(self, condition_id_hex: str, outcome_index: int,
                               title: str, mergeable: bool = False,
                               opposite_size: float = 0.0, own_size: float = 0.0):
        try:
            # Usar RPC público para redenciones — no consume cuota de Alchemy
            w3   = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com",
                                          request_kwargs={"timeout": 30}))
            acct = Account.from_key(CONFIG.poly_private_key)
            ctf  = w3.eth.contract(address=_CTF_ADDR, abi=_CTF_ABI)
            _hex = condition_id_hex[2:] if condition_id_hex.startswith(("0x","0X")) else condition_id_hex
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
                    logging.info(f"[MERGE] {title[:30]} no conviene, esperando oracle")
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
                logging.info(f"[MERGE] {title[:30]} recuperando ${merge_amount:.2f}")
            else:
                logging.info(f"[REDEEM] {title[:30]} esperando oracle")
                return

            signed  = acct.sign_transaction(tx)
            tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
            logging.info(f"[{action}] {title[:30]} TX=0x{tx_hash.hex()[:12]}...")

            for _ in range(15):
                await asyncio.sleep(2)
                receipt = await loop.run_in_executor(
                    None, lambda: w3.eth.get_transaction_receipt(tx_hash)
                )
                if receipt:
                    status = "OK" if receipt.status == 1 else "FAIL"
                    logging.info(f"[{action}] {status} {title[:30]}")
                    break
        except Exception as e:
            logging.error(f"[REDEEM] {title[:30]}: {e}")

    # ── NegRisk redemption via NegRiskAdapter ─────────────────────────────────

    async def _redeem_neg_risk(self, condition_id_hex: str, token_id: str,
                               size: float, title: str):
        """
        Redime una posición NO de negativeRisk usando el NegRiskAdapter.
        El CTF estándar devuelve $0; el NegRiskAdapter maneja el unwrap correcto.
        Requiere que NegRiskAdapter sea operator del CTF (setApprovalForAll = True).
        Simula primero con ambos orderings de amounts para encontrar el correcto.
        """
        try:
            w3      = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com",
                                             request_kwargs={"timeout": 30}))
            acct    = Account.from_key(CONFIG.poly_private_key)
            adapter = w3.eth.contract(address=_NEG_RISK_ADDR, abi=_NEG_RISK_ABI)
            ctf     = w3.eth.contract(address=_CTF_ADDR, abi=_CTF_ABI)

            _hex    = condition_id_hex[2:] if condition_id_hex.startswith(("0x","0X")) else condition_id_hex
            cid     = bytes.fromhex(_hex.zfill(64))
            loop    = asyncio.get_event_loop()
            pos_id  = int(token_id)

            # Verificar que el CTF condition esté resuelto
            denom = await loop.run_in_executor(
                None, lambda: ctf.functions.payoutDenominator(cid).call()
            )
            if denom == 0:
                logging.info(f"[NEG_REDEEM] {title[:30]} CTF aún no resuelto, esperando oracle")
                return

            # Verificar aprobación (y corregirla si hace falta)
            approved = await loop.run_in_executor(
                None, lambda: ctf.functions.isApprovedForAll(acct.address, _NEG_RISK_ADDR).call()
            )
            if not approved:
                logging.info(f"[NEG_REDEEM] Aprobando NegRiskAdapter en CTF...")
                gas_price0 = int(w3.eth.gas_price * 1.3)
                nonce0 = w3.eth.get_transaction_count(acct.address)
                atx = ctf.functions.setApprovalForAll(_NEG_RISK_ADDR, True).build_transaction({
                    "from": acct.address, "nonce": nonce0,
                    "gas": 60_000, "gasPrice": gas_price0, "chainId": 137,
                })
                asigned = acct.sign_transaction(atx)
                await loop.run_in_executor(
                    None, lambda: w3.eth.send_raw_transaction(asigned.raw_transaction)
                )
                await asyncio.sleep(8)   # esperar confirmación

            # Leer balance real on-chain
            no_bal = await loop.run_in_executor(
                None, lambda: adapter.functions.balanceOf(acct.address, pos_id).call()
            )
            if no_bal == 0:
                logging.warning(f"[NEG_REDEEM] {title[:30]} balance=0, nada que redimir")
                return

            # Simular con [0, bal] y [bal, 0] para encontrar el ordering correcto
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
                logging.warning(f"[NEG_REDEEM] {title[:30]} simulación fallida, skip")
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
            logging.info(f"[NEG_REDEEM] {title[:30]} TX=0x{tx_hash.hex()[:12]}... ${no_bal/1e6:.2f}")

            for _ in range(15):
                await asyncio.sleep(2)
                try:
                    receipt = await loop.run_in_executor(
                        None, lambda: w3.eth.get_transaction_receipt(tx_hash)
                    )
                    if receipt:
                        status = "OK" if receipt.status == 1 else "FAIL"
                        logging.info(f"[NEG_REDEEM] {status} {title[:30]} ~${no_bal/1e6:.2f} USDC")
                        break
                except Exception:
                    pass
        except Exception as e:
            logging.error(f"[NEG_REDEEM] {title[:30]}: {e}")

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _get_book(self, token_id: str) -> Optional[dict]:
        """
        Retorna ask, bid y profundidad estimada en USDC del mejor nivel del book.

        PERF Fase 2 (WebSocket):
          1. Intenta cache WS primero (~1ms si fresh <5s)
          2. Auto-subscribe el token si no estaba suscrito (para siguientes consultas)
          3. Fallback a py_clob_client HTTP sync (~320ms) si cache miss/stale
        """
        # ── 1. Cache WS (cache hit = latencia ~1ms) ───────────────────────────
        try:
            from core.clob_book_cache import get_clob_book_cache
            _cache = get_clob_book_cache()
            if _cache.is_fresh(token_id, max_age_ms=5000):
                b = _cache.get_book(token_id)
                if b and 0.01 <= b["ask"] <= 0.99:
                    return {"ask": b["ask"], "bid": b["bid"], "depth_usdc": b["depth_usdc"]}
            # No está suscrito o stale → suscribir ahora para próximas consultas
            _cache.subscribe([token_id])
        except Exception as e:
            logging.debug(f"[BOOK] WS cache unavailable: {e}")

        # ── 2. Fallback HTTP (py_clob_client sync) ───────────────────────────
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
                logging.info(f"[GENGAR] BOOK precio extremo ask={best_ask:.3f} (resuelto?) {token_id[:12]}")
                return None

            return {"ask": best_ask, "bid": best_bid, "depth_usdc": depth_usdc}
        except Exception as e:
            logging.info(f"[BOOK] error {token_id[:12]}: {e}")
            return None

    async def _fetch_market_info(
        self, session: aiohttp.ClientSession, token_id: str
    ) -> dict:
        """
        Obtiene de Gamma API:
          - opp_token_id: token del lado opuesto (para arb)
          - days_to_expiry: días hasta resolución del mercado

        Resultado cacheado por 5 minutos.
        """
        if token_id in self._market_cache:
            return self._market_cache[token_id]

        result = {"opp_token_id": "", "days_to_expiry": 0.35,
                  "market_url": "", "side": "YES"}  # QUANT_UPGRADE v3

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
                        import json as _j; tokens = _j.loads(tokens)
                    except Exception:
                        tokens = []
                if token_id not in tokens:
                    continue

                # Token opuesto
                opp = [t for t in tokens if t != token_id]
                result["opp_token_id"] = opp[0] if opp else ""

                # YES/NO side detection — QUANT_UPGRADE v3
                outcomes = m.get("outcomes", [])
                if isinstance(outcomes, str):
                    try:
                        import json as _j; outcomes = _j.loads(outcomes)
                    except Exception:
                        outcomes = []
                idx  = tokens.index(token_id) if token_id in tokens else -1
                side = outcomes[idx].upper() if (0 <= idx < len(outcomes)) else "YES"
                result["side"] = side

                # URL del mercado en Polymarket
                slug = m.get("marketSlug") or m.get("slug") or ""
                if slug:
                    result["market_url"] = f"https://polymarket.com/event/{slug}"

                # Días a vencimiento
                end_str = m.get("endDate") or m.get("end_date_iso") or ""
                if end_str:
                    try:
                        end_dt  = datetime.fromisoformat(
                            end_str.replace("Z", "+00:00")
                        )
                        now_dt  = datetime.now(timezone.utc)
                        delta_d = (end_dt - now_dt).total_seconds() / 86400
                        result["days_to_expiry"] = max(0.01, delta_d)
                    except ValueError:
                        pass
                break

        except Exception as e:
            logging.debug(f"[MARKET INFO] {token_id[:12]}: {e}")

        self._market_cache[token_id] = result
        return result

    async def _get_price(self, token_id: str) -> Optional[float]:
        try:
            loop = asyncio.get_event_loop()
            mid  = await loop.run_in_executor(
                None, lambda: self.client.get_midpoint(token_id)
            )
            return float(mid["mid"])
        except Exception:
            return None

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
            return max(0.0, float(bal.get("balance", 0)) / 1e6 - 0.05)
        except Exception:
            return 0.0

    def _current_latency_ms(self) -> float:
        """Lee la latencia del block_monitor (ya calculada en background)."""
        try:
            from core.block_monitor import block_monitor
            return float(block_monitor.latency_ms)
        except Exception:
            return 200.0   # fallback conservador

    @staticmethod
    def _current_period() -> int:
        return (int(time.time()) // 300) * 300
