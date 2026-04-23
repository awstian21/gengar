# Polybot — Informe de sesión 2026-04-23

**Destinatarios:** robertointech30@gmail.com · awstian@gmail.com
**Fecha:** 2026-04-23
**Bankroll:** $155.01 on-chain (live)

---

## 🎯 Resumen ejecutivo (30 segundos)

Sesión enfocada en (1) limpiar el bot dejando solo estrategias con track real, (2) probar si se pueden reactivar módulos en paper, (3) optimizar el filtro de GENGAR que estaba bloqueando $50+ de PnL histórico, (4) investigar migración a Polymarket CLOB V2 (cut-over 28 abril — en 5 días), y (5) aplicar el framework de StacyOnChain a 7 wallets top para ver cuáles vale la pena copiar.

**Resultado principal:** solo **1 de las 7 wallets de Stacy es copyable** (maskache2, weather). El resto son estrategias speed/HFT que fallan la regla de Stacy. V2 migration tiene adapter listo + plan para cut-over 28 abril. GENGAR filter relajado de `[0.55, 0.92]` a `[0.35, 0.92]` — recupera $43 de edge bloqueado según historial.

---

## 1. Estado actual del bot

**LIVE (operando con dinero real):**

| Módulo | Capital | Track histórico | Notas |
|--------|---------|-----------------|-------|
| AutoBTC multi-asset | $90 (BTC $55 / ETH $20 / SOL $15) | +$57.37 en 40 trades (WR pending) | Restaurado v13.MA multi-asset como v9 |
| GENGAR CopyTrader | $35 max_deployed | +$153.40 en 63 trades (peak anomalía 04-17) | Filtro precio relajado a [0.35, 0.92] |
| AutoXRP | $10 | +$8.36 en 4 trades (2W/0L decididos) | Restaurado desde paper |
| DailyBTC | $10 | 0 trades (nuevo LIVE) | Activado con reserva |
| WeeklyCrypto | $5 | 0 trades (nuevo LIVE) | Filtro nativo min EV 7% |
| **Reserva / gas** | **$5** | — | Buffer Polygon |

**PAPER (loguean, no operan):**
- AutoOil (_PAPER_LOCKED=True) · AutoGold (_PAPER_LOCKED=True)
- yfinance instalado ahora para que funcionen en paper

**Desactivados en main.py (no corren):**
- AutoSOL, AutoETH, WhaleDetector, LatencyArb, TraderAnalyzer, EliteCopyTrader, BtcCopyTrader, Haunter, WCBrain, MarketRegime, TradFi, MarketMaker, ArbScanner, MarketMaker
- **PatternTrader (tumbado)** — 2 trades live, -$0.44, muestra ínfima sin edge
- **Motor A, B, C, D** — todos cancelados
- **BracketSniper** — nunca salió de paper, MIN_OUTCOMES=5 no disparaba
- **VaticSniper** — 0 trades históricos, 105 WINDOW_OPEN snapshots sin señal

**Infra activa:**
BlockMonitor, SharedLogHub, LiveBankroll (5min), TgCommands, WSBroadcaster (:8000), SmartRedeemer (batch-redeem ganadores), AdaptiveEngine (ajusta Kelly).

---

## 2. Análisis del filtro GENGAR — descubrimiento importante

### Situación previa

GENGAR llevaba 6 días sin trades (último 2026-04-17). El filtro `price ∈ [0.55, 0.92]` estaba bloqueando prácticamente todas las señales de los líderes.

### Datos sobre el histórico completo (63 trades)

```
Distribución por precio de entrada:
bucket          n   W   L   WR     sum_pnl
[0.00, 0.15)   13   1  12   7.7%  -$13.88     ← apuestas baratas, perdedoras
[0.15, 0.45)    0   -   -    -         -      ← NO HAY trades (los líderes no
[0.25, 0.35)    0   -   -    -         -        compran aquí)
[0.35, 0.45)    0   -   -    -         -
[0.45, 0.55)   15  12   3   80.0% +$43.09     ← ⭐ sweet spot (BLOQUEADO)
[0.55, 0.65)    0   -   -    -         -
[0.65, 0.75)    2   2   0  100.0%  +$1.82
[0.75, 0.85)    3   3   0  100.0%  +$3.14
[0.85, 0.92)    6   6   0  100.0%  +$4.89
```

### Escenarios

| Filtro | N captura | W/L | WR | PnL |
|--------|-----------|-----|-----|-----|
| Antiguo `[0.55, 0.92]` | 11 | 11/0 | 100% | +$9.85 |
| **Nuevo (aplicado) `[0.35, 0.92]`** | **26** | **23/3** | **88.5%** | **+$52.94** |
| Relajar a `[0.15, 0.92]` | 26 | 23/3 | 88.5% | +$52.94 (mismo — no hay trades en [0.15, 0.35)) |
| Hasta `[0.05, 0.92]` | 27 | 23/4 | 85.2% | +$51.94 (**pierde $1**) |

### Revelación sobre la "anomalía del 04-17"

Los "37 trades con WR 2.7% pero PnL +$100" del 04-17 resultaron ser **23 redemptions de posiciones ganadoras previas** (entry_price=$1.00, won=False pero PnL positivo). Bug de categorización en el journal — los +$100 NO fueron de entrar barato, fueron de cobrar ganadores viejos. Las 14 apuestas reales a precios bajos (<$0.08) fueron 1W/13L, **-$13 neto**.

### Cambio aplicado

```python
# engine/modules/copy_trader.py
RISK["min_price"]:     0.55 → 0.35
_MIN_COPY_PRICE class: 0.60 → 0.35
# max_price queda en 0.92
```

**Impacto esperado:** recuperar ~$43 de edge histórico bloqueado sin abrir compuerta a apuestas baratas.

---

## 3. Análisis StacyOnChain — 7 wallets

Framework aplicado: los 3 prompts de StacyOnChain sobre trade history de cada wallet + on-chain verification + test contra nuestro parquet + filtro "copyable solo si NO es speed-based".

### Resolución de addresses

| Handle | Proxy wallet | Portfolio value | Open pos | Strategy tag |
|--------|--------------|-----------------|----------|--------------|
| valibb | `0x9cb48ddd…88285` | $24,454 | 185 | Latency arb sports |
| ic4cream | `0x27f738fe…44b0` | $66,997 | 500 | HFT MM sports |
| sniper00me | `0xd48d425b…5182` | $0 (cerró todo) | 134 | Latency arb sports |
| **maskache2** | `0x1f66796b…4c8d` | **$1,828** | 500 | **Weather data-driven** |
| 0xa3c2ec | **UNRESOLVED** (6-char) | — | — | HFT weather |
| luckynumberthirteen | `0xd4253cf0…c0e4` | $824 | 110 | 15-min crypto mech |
| bjprolo | `0x46b35366…d3de` | $3,643 | 500 | HFT tail hunter |

Ninguna aparece en nuestro parquet `bt_joined_6mo.parquet` (1.57M rows) — porque el parquet recoge EOAs de eventos CTF, no proxy wallets de Polymarket. Análisis derivado de `data-api.polymarket.com/activity`.

### Veredictos

| Wallet | Verdicto | Razón |
|--------|----------|-------|
| valibb | ❌ NOT COPYABLE | Avg hold 4.6 min · 759 buys / 1 sell = latency puro |
| ic4cream | ❌ NOT COPYABLE | Ticket medio $547 (max $14K) · HFT market-making, imposible replicar |
| sniper00me | ⚠️ BORDERLINE | 2.3h median hold = copyable, pero Stacy lo flagea latency |
| **maskache2** | ✅ **COPYABLE** | 99.9% Seoul weather, entry medio $0.09, median hold 2.7h, **24% sell ratio** (gestiona posiciones) |
| 0xa3c2ec | ❔ UNKNOWN | No resuelto (prefijo 6 chars) |
| luckynumberthirteen | ⚠️ CONDITIONAL | 100% BTC-updown-15m mechanical, tickets $4-30; solapa con AutoBTC |
| bjprolo | ❌ NOT COPYABLE | 989 tickets sub-$1 @ $0.01 avg — economics no replicables con nuestro min-size |

### Recomendación de implementación

**Agregar 1 wallet al LEADERS config de copy_trader.py:**

```python
"maskache2": {
    "address": "0x1f66796b45581868376365aef54b51eb84184c8d",
    "budget_override": 1.00,      # 0.25x del size base
    "min_ticket": 5.00,            # evitar probe bets <$5
    "filter": "weather_only",      # solo copiarle weather markets
}
```

**Shadow mode (2 semanas logging sin ejecutar):**
- `sniper00me` — tennis/cricket 2.3h holds
- `luckynumberthirteen` — pero con exclusión dura contra mercados donde AutoBTC ya tenga posición

**No agregar:** valibb, ic4cream, bjprolo (speed/HFT). 0xa3c2ec no evaluable.

### Archivos generados

- `D:/claude/polybot/research/stacyonchain_wallets_analysis.md` (análisis completo, 140 líneas)
- `D:/claude/polybot/research/_stacy_wallet_analysis.json` (raw stats)

---

## 4. Migración CLOB V2 — plan y progreso

### Contexto

Polymarket migra CLOB V1 → V2 el **28 abril 2026 ~11:00 UTC** (~5 días desde hoy). V1 deja de funcionar después. Todas las órdenes abiertas se wipean durante downtime de ~1h.

### Cambios clave

- SDK: `py-clob-client` → `py-clob-client-v2==1.0.0` (side-by-side, ya instalado)
- Constructor: `ClobClient(host, key=pk, chain_id=137)` → admite `builder_config`
- `OrderArgs`: sin `feeRateBps`, `nonce`, `taker`, `expiration`; con `timestamp`, `metadata`, `builder_code`
- EIP-712 domain version `"1"` → `"2"`
- Fees calculados por protocolo al match (no embebidos en orden firmada)
- Collateral USDC.e → pUSD (wrap vía Collateral Onramp)

### Progreso Fase 1 (hecho hoy)

1. ✅ `py-clob-client-v2==1.0.0` instalado en venv
2. ✅ `core/clob_factory.py` — adapter con `CLOB_VERSION` env flag, helpers `get_clob_client()`, `make_order_args()`, `make_create_order_options()`
3. ✅ `tools/test_clob_v2.py` — smoke test contra `https://clob-v2.polymarket.com`
4. ✅ `V2_MIGRATION_PLAN.md` — plan completo con 21 módulos a migrar

### Cut-over schedule propuesto

| Fecha | Tarea |
|-------|-------|
| **Hoy** (T-5) | ✅ Adapter + test + plan |
| **25 abril** (T-3) | Wire 21 módulos a `clob_factory` (cambio de imports) |
| **27 abril** (T-1) | Dry-run overnight contra clob-v2, confirmar `derive_api_key` + `get_markets` |
| **28 abril** cut-over | Set `CLOB_VERSION=v2` + `CLOB_HOST=https://clob-v2.polymarket.com`, restart, tail logs |

**Rollback:** volver a `CLOB_VERSION=v1` revierte instantáneamente (sin cambio de código).

### Blockers identificados

1. `market_maker.py` usa `MarketOrderArgs` — verificar semántica FOK en V2
2. Fee response schema puede cambiar — auditar `trade_journal.py` antes del cut-over
3. 4 módulos (`arb_scanner`, `bracket_sniper`, `whale_detector`, `ws_broadcaster`) tienen imports inline — no los capta search-and-replace naive

---

## 5. Cambios al código hoy (resumen de commits)

**Modificaciones:**
- `engine/modules/copy_trader.py`: `RISK["min_price"] 0.55→0.35`, `_MIN_COPY_PRICE 0.60→0.35`, `max_total_deployed 30→35`
- `engine/modules/auto_btc.py`: SUPPORTED_ASSETS multi-asset (BTC $55, ETH $20, SOL $15); banner v13.MA
- `engine/modules/weekly_crypto_trader.py`: `_WEEKLY_CRYPTO_PAPER_LOCKED False` (LIVE)
- `engine/modules/daily_btc.py`: `_DAILY_BTC_PAPER_LOCKED False` (LIVE)
- `engine/modules/auto_sol.py`: `SOL_LOG_ONLY True` (paper)
- `engine/modules/pattern_trader.py`: `BACKTEST_MODE True` (luego import tumbado)
- `engine/modules/vatic_sniper.py`: `BACKTEST_MODE True`
- `engine/main.py`: comentados AutoSOL, AutoETH, AutoXRP→reactivado, WhaleDetector, LatencyArb, TraderAnalyzer, PatternTrader, MotorDSniper (+import), BracketSniper (+import), VaticSniper, TradFiSignalEngine, MarketRegimeAgent; DailyBTC + WeeklyCrypto reactivados LIVE

**Archivos nuevos:**
- `core/clob_factory.py`
- `tools/test_clob_v2.py`
- `V2_MIGRATION_PLAN.md`
- `research/stacyonchain_wallets_analysis.md`
- `research/_stacy_wallet_analysis.json`
- `reports/2026-04-23_informe_completo.md` (este archivo)

---

## 6. Próximos pasos sugeridos

**Inmediatos (esta semana):**
1. Ejecutar `tools/test_clob_v2.py` contra clob-v2 para validar API V2
2. Wire `clob_factory` en los 21 módulos (T-3 en el plan)
3. Agregar `maskache2` a LEADERS con filtro `weather_only` y size 0.25x
4. Shadow-mode de `sniper00me` + `luckynumberthirteen` (logging sin ejecutar)

**Antes del 28 abril:**
5. Dry-run completo contra clob-v2.polymarket.com
6. Verificar conversión USDC.e → pUSD (tenemos ~$155 USDC.e)
7. Obtener builder_code de Polymarket profile (opcional, para atribución)

**Monitoring:**
8. Vigilar engine 24h tras cambio de filtro GENGAR — debe empezar a ejecutar trades
9. Logs específicos a revisar: `[AUTO_BTC] Iniciado v13.MA multi-asset | Assets: BTC+ETH+SOL`

---

## 7. Métricas del día

- **781 eventos GENGAR** (651 SKIPs, mayoría mercados resueltos)
- **2,620 trades** en journal histórico (antes 64)
- **Bankroll:** $155.01 (bajó de $382 el 15-abr; ~$227 perdidos en MOTOR_B/C según análisis)
- **Procesos activos:** 1 engine (PID dinámico) + 1 dashboard Next.js (:3000)

---

**Riesgos activos a vigilar:**

1. DailyBTC + WeeklyCrypto recién pasaron a LIVE — primera ejecución sin probar
2. AutoBTC multi-asset vs auto_eth/auto_sol/auto_xrp comentados — no hay doble exposure, pero si alguien reactiva los standalones, habrá conflicto
3. Ventana corta V2 migration — si 28 abril falla, bot queda inoperante hasta fix

---

*Generado automáticamente por Claude Agent SDK · 2026-04-23*
