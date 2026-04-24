# Latency Optimization — Knowledge Base
_Updated: 2026-04-24 (session: eager-hellman-18faa9)_
_Purpose: Persistent learnings for future latency tuning. Don't redo work._

---

## 🎯 TL;DR — Ganancias acumuladas

**Reducción end-to-end ~2.8s** vs baseline pre-sesión:
- Detección: ~1.8s → ~0.3s (-1.5s)
- Decisión: ya estaba en paralelo (book + market_info)
- Ejecución: ~800ms → ~300ms (-500ms)
- Chain confirmation: PublicNode → dRPC (-800ms)

Stack latencia actual (Windows residencial, ~150-250ms RTT a Polymarket):
- **Signal detection (REST /activity)**: ~250-500ms
- **Chain confirmation (WSS OrderFilled)**: ~65ms (dRPC)
- **Book lookup (WS cache hit)**: ~1ms
- **Market info (prefetch cache)**: ~1ms (was ~200-400ms)
- **Order signing + POST**: ~200-400ms (in executor, non-blocking)

---

## 🔧 Optimizaciones aplicadas (todas VALIDATED y en producción)

### 1. `_place_order` → executor (Fix #1, 2026-04-24)

**Problema**: `client.create_order()` + `client.post_order()` eran SINCRONAS dentro de async function → bloqueaban el event loop 300-800ms. Durante esa ventana, NINGÚN otro leader worker podía poll.

**Fix**: envolver en `loop.run_in_executor(None, lambda: ...)`. Now runs in thread pool, event loop continues.

**Archivo**: `engine/modules/copy_trader.py:1814-1820` y `1777-1780`

**Ganancia**: -300-500ms en el segundo leader cuando hay señales paralelas

**Commit**: `8b2dacc`

### 2. Leader polling paralelo (Fix #2)

**Problema**: `for leader in LEADERS: await self._poll_leader(session, leader)` — 11 leaders × ~150ms = 1.6s secuencial

**Fix**: spawn 1 task por leader + watchlist_worker + period_tracker. Total 13 tasks paralelas vía `asyncio.gather(*tasks, return_exceptions=True)`.

**Archivo**: `engine/modules/copy_trader.py::_copy_loop` (~línea 1107+)

**Ganancia**: -1.5s por ciclo. Detección promedio cae a ceiling de poll_s individual

**Commit**: `8b2dacc`

### 3. Per-leader `poll_s_override` (Fix #3)

**Problema**: Global `poll_s = 2s` para todos los leaders. Leaders "calientes" (Lucky, GTOP) necesitan detección más rápida.

**Fix**: campo opcional `poll_s_override` en cada dict de LEADER. Hot leaders = 0.5s, resto = 2s.

**Aplicado a**: Lucky, gengar_top1/3/4/5/6/7 (7 leaders a 0.5s). Sports + gengar_top2 mantienen 2s.

**Ganancia**: detección hot leaders 1s → 250ms avg (-750ms)

**Cost**: +120 req/min a data-api (no llega a rate limit)

**Commit**: `8b2dacc`

### 4. Pre-warm `_market_cache` en prefetch loop (Fix #4)

**Problema**: cada señal crypto hacía llamada gamma fresh (~200-400ms) para obtener opp_token, days_to_expiry, side.

**Fix**: el prefetch loop ya hace gamma query cada 45s para subscribir tokens al ClobBookCache. Extendemos ese payload para también popular `self._market_cache[token_id]`.

**Archivo**: `engine/modules/copy_trader.py::_prefetch_crypto_books_loop` (~línea 996+)

**Ganancia**: -200-400ms en hot path de cada señal crypto

**Commit**: `8b2dacc`

### 5. Bug fix prefetch gamma order (Fix #5)

**Problema discovered**: prefetch loop llevaba SEMANAS devolviendo 0 tokens sin que nadie lo notara. El log de except era `.debug()` level, invisible.

**Root cause**: default gamma sort = `createdAt DESC` → los 500 mercados más antiguos creados. Los crypto-updown se crean 24h en advance y caen fuera del top-500.

**Fix**: añadir `order=endDate&ascending=true` a los params → top-500 = mercados que resuelven PRONTO = exactamente los que queremos pre-warm.

**Además**: cambiar log de except de `.debug()` → `.warning()` para que bugs futuros no silencien.

**Archivo**: `engine/modules/copy_trader.py:987-992`

**Commit**: `083209c`

**Lección general**: **logging.debug en except handlers es silent killer**. Usar `.warning()` para excepciones no-esperadas.

### 6. RPC jerarquía post-Alchemy (fix urgente)

**Contexto**: usuario indicó Alchemy premium ya no está activo.

**Problema**: `chain_watcher.py` y `shared_log_hub.py` tenían solo 2 niveles: Alchemy premium O PublicNode (~870ms). Sin premium → caían directo a PublicNode lento.

**Fix**: nueva jerarquía en ambos módulos:
1. Premium (si hay, ~50ms)
2. **dRPC** `wss://polygon.drpc.org` (~65ms, free, sin auth)
3. **BlockPI** `wss://polygon.blockpi.network/v1/ws/public` (~100ms, free)
4. **PublicNode** `wss://polygon-bor-rpc.publicnode.com` (~870ms, backup)

Fallback automático 5 min si uno falla. Cada escalón con logging claro del RPC name.

**.env**: `POLYGON_RPC_URL=https://polygon.drpc.org` (antes Alchemy URL)

**Ganancia**: detección on-chain OrderFilled **-800ms** (PublicNode → dRPC)

**Commits**: `4ff4b7f` (chain_watcher), `dcb7cd1` (shared_log_hub)

### 7. Tier A1 — Signer cache prewarm (py_clob_client internals)

**Problema**: primera `create_order()` por cada token hacía 2-3 HTTP calls internos:
- `get_tick_size(token)` → HTTP /book si no cached (~100-300ms)
- `get_neg_risk(token)` → HTTP /markets si no cached (~100-200ms)

**Fix**: gamma API devuelve `orderPriceMinTickSize` + `negRisk` en cada market. En el prefetch loop (ya tenemos payload gamma), populamos directamente los dicts INTERNOS de py_clob_client:

```python
self.client._ClobClient__tick_sizes[tid] = str(tick_size_raw)
self.client._ClobClient__neg_risk[tid] = neg_risk_raw
```

**Ganancia**: -200-400ms en la primera create_order() por token (cold path eliminado)

**Riesgo**: name-mangled access a privates de py_clob_client. Si upstream cambia API interna, break silently. Wrap en try/except `AttributeError`.

**Commit**: `4ff4b7f`

### 8. Tier A2 — Short-circuit filters pre-HTTP

**Problema**: `_on_chain_signal` y `_poll_positions_watchlist` llamaban `_copy_trade` directo sin pasar por filtros baratos (daily_loss_limit, max_per_leader, same_event_dedup). Desperdiciaban 300-500ms en HTTP book/market_info solo para luego rechazar.

**Fix**: añadir filtros baratos al TOP de `_copy_trade`, antes de HTTP:
- Daily KS per-leader
- Max positions per leader
- Deployable capital
- Same-event dedup (clasificando market_type desde title)
- Budget per-leader restante

Costo del check: ~10-30µs. Redundante para REST path (ya filtrado arriba) pero insignificante.

**Archivo**: `engine/modules/copy_trader.py::_copy_trade` inicio

**Ganancia**: -300-500ms en el 30-40% de señales que serían rechazadas post-HTTP

**Commit**: `4ff4b7f`

### 9. Tier A3 — Windows timer resolution

**Problema**: Windows default timer granularity = 15.6ms. `asyncio.sleep(0.5)` redondea a ese grid. Leaders con `poll_s=0.5s` realmente duermen 0.5-0.516s.

**Fix**: llamar `winmm.timeBeginPeriod(1)` al startup. Baja granularidad a 1ms. Registrar atexit para restaurar.

**Archivo**: `engine/main.py` (post sys.platform check)

**Ganancia**: -7ms avg en cada sleep. Sobre 11 leader workers + watchlist loop = acumulativo.

**Costo**: mínimo extra CPU usage (~2-3% en quiet)

**Commit**: `4ff4b7f`

---

## ❌ Optimizaciones INTENTADAS y REVERTIDAS

### HTTP/2 experiment
**Try**: httpx con `http2=True` vs aiohttp http1.1
**Resultado**: NO improvement. RTT físico residencial (~150-250ms) domina. H/2 multiplexing ayuda cuando hay decenas de requests concurrentes, pero nuestras calls son secuenciales per-poll.
**Lección**: HTTP/2 es ganancia en server-to-server (bajo RTT), no en residential.

### `MAX_ENTRY_PRICE_5M` 0.52 → 0.58 (AutoBTC)
**Try propuesto**: restaurar valor peak (commit peak era 0.55)
**Validación backtest**: `research/auto_btc_backtest_v2.csv` — EV por precio sensitivity mostró:
- Entry 0.45: EV +$0.1113/trade (Binance 5m)
- Entry 0.55: EV +$0.0093 ← marginal
- Entry 0.58: EV estimado ~-$0.015 ← **NEGATIVO**
- Entry 0.60: EV -$0.0417
- OOS (Bitstamp) fue PEOR: 0.55 ya negativo
**Decision**: NOT applied. Backtest rechazó.
**Lección**: el commit `3487b3b` bajó 0.55→0.52 con "OPT-C audit 2026-04-16" — audit real de trades en vivo. No relajar sin backtest positivo.

### `BTC_DAILY_VOL` 0.025 → 0.015 (DailyBTC)
**Try propuesto**: alinear modelo lognormal con realidad actual
**Backtest**: BTC vol realizada 30d = 2.13% (< 2.5% del modelo). Modelo ya es CONSERVADOR en régimen actual.
**Decision**: NOT applied. 0.025 es defensivo correcto para mixed regimes. Bajar a 0.015 sería demasiado agresivo.
**Lección**: los thresholds defensivos que "sobreestiman vol" protegen contra regime change.

### Lucky `price_range_override` 0.15-0.85 → 0.28-0.48
**Try propuesto**: narrow al sweet spot empírico de N=9 trades nuestros
**Validación**: N=15 resolved del wallet Lucky full activity mostró patrón OPUESTO (0.20-0.50 = 0% WR, 0.60-0.95 = 100% WR). N=9 fue ruido.
**Decision**: NOT applied. Mantener (0.15, 0.85).
**Lección**: N<30 por bucket es ruido. El wallet Lucky tiene ROI -45.6% histórico — copiar con filtros chicos no cambia eso.

---

## 🔬 Optimizaciones NO intentadas (listado para futuro)

### Tier S (ganancia potencial alta, no validated)

1. **Cloud VM us-east-1** — migrar bot a VM cercano a Polymarket infra
   - Ganancia esperada: -100-150ms RTT residencial → VM
   - Costo: $10-15/mes + ~2h migración
   - Barrera: Windows deps específicas, debería correr WSL2 o Linux

2. **Premium Alchemy / QuickNode pagado** — WSS dedicado sin rate-limit
   - Ganancia esperada: -15-30ms en ChainWatcher (vs dRPC free)
   - Costo: $49/mo (Alchemy Growth)
   - Marginal si dRPC funciona estable

3. **Book ASK depletion signal** — detectar fills en WS cache sin esperar a /activity
   - Si Lucky compra $500 en 200ms y vemos ask depth caer en WS, es señal pre-REST
   - Ganancia: detección ~50-200ms antes del REST lag
   - Riesgo: muchos falsos positivos (cualquier trader grande lo triggerea)

### Tier B (ganancia media, costosos)

4. **Reemplazar `py_clob_client.post_order` con aiohttp directo** al endpoint /order
   - Ya tenemos signed order desde create_order, podríamos POST via nuestra session aiohttp reusada
   - Ganancia: evitar requests session re-init + TLS handshake (-50-100ms)
   - Costo: 40 LOC + testing, riesgo medio

5. **Pre-compute OrderArgs skeleton durante detection** (parallelize con _get_book)
   - Al fire de señal, construir order base en paralelo con fetching de book
   - Ganancia: -20-30ms por concurrencia
   - Costo: 15 LOC

---

## 📋 Checklist — próxima sesión de tuning

Cuando se haga futuro tuning, ejecutar en este orden:

### Baseline check
1. [ ] Medir latencia REAL actual: wget https://clob.polymarket.com en loop para RTT
2. [ ] Contar detecciones/hora y FILLs/hora en last 24h
3. [ ] Identificar el cuello de botella más grande ANTES de tocar

### Safe improvements (no validation needed)
4. [ ] Verificar Windows timer resolution activa (log "[ENGINE] Windows timer resolution")
5. [ ] Verificar dRPC primario en WSS (log "[LOG_HUB] Suscrito a OrderFilled [dRPC]")
6. [ ] Verificar market_cache warmed > 0 (log "market_cache warmed +N")
7. [ ] Verificar 11 leader workers spawneados con poll_s correcto

### Experimental improvements (require backtest)
8. [ ] Revisar entries históricos cuando Alchemy premium regrese (cambiar .env)
9. [ ] Si aparecen mercados crypto-updown nuevos (DOGE, LINK): añadir a `SUPPORTED_ASSETS` AutoBTC/AutoXRP
10. [ ] Si rate-limit data-api llega: spread requests entre varios API keys

### Never do without backtest
- [ ] No relajar MAX_ENTRY_PRICE (cualquier módulo) — backtest de EV sensitivity es mandatorio
- [ ] No tocar BB_PERIOD/BB_STD (validados por grid-search extenso)
- [ ] No bajar VOL_SPIKE_MULT < 0.5 (under-filtering en quiet markets causa whipsaws)
- [ ] No cambiar BTC_DAILY_VOL sin measuring realized vol actual

---

## 🗂️ Archivos clave

| Path | Qué hace |
|---|---|
| `engine/main.py` | Entry point. Timer resolution + gather de tasks |
| `engine/modules/copy_trader.py` | LEADERS config + _copy_loop + _copy_trade + prefetch |
| `engine/modules/chain_watcher.py` | WSS OrderFilled subscriber con jerarquía RPC |
| `engine/modules/shared_log_hub.py` | Shared WSS para OrderFilled (1 subscripción → N handlers) |
| `core/clob_book_cache.py` | WS book cache (reemplaza HTTP /book en hot path) |
| `core/block_monitor.py` | Polygon block monitor con WSS fallback chain |
| `.env` | POLYGON_RPC_URL (dRPC ahora) + fallbacks |
| `research/WALLET_ANALYSIS_KNOWLEDGE_BASE.md` | Wallet-specific learnings |
| `research/auto_btc_backtest_v2*` | EV sensitivity datos |
| `tools/lucky_milestone_alert.py` | Auto-alert al hitar N=30 |

---

## 💡 Principios generales aprendidos

1. **Measure before optimize**: varias propuestas fueron revertidas tras backtest. Sin medición, tuning = gambling.
2. **Don't overfit small N**: N<30 por bucket es ruido. Cualquier "patrón" desaparece con más datos.
3. **Silent logs mask bugs**: `logging.debug` en except handlers ocultó bug de prefetch por semanas. Usar `.warning()` para no-expected errors.
4. **Regime-aware thresholds**: valores conservadores protegen contra regime change. "Modelo sobre-conservador" es feature, no bug.
5. **Infra latency has floors**: fixes de código pueden dar -800ms, pero RTT residencial agrega 150-250ms mínimos. Cloud VM es la única forma de bajar de ese floor.
6. **Free-tier RPC is good enough**: dRPC (free) está ~65ms, vs PublicNode (free) 870ms. Elegir RPC free bien > desesperarse por premium.
7. **Prefetch aprovecha ventanas de idle**: el 45s entre ticks es tiempo perfecto para warmup sin blocking hot path.
8. **Keep alive retries**: 5 min disable para RPCs flaky, retry premium cada 30 min. Balance entre aggressive re-try y cache miss.

---

## 📌 Para el próximo agent

Cuando trabajes latency:

1. Lee este KB primero
2. Si usuario dice "la detección está lenta" → mide baseline con wget loop + correlaciona con engine log timestamps
3. Si usuario dice "optimizar AutoBTC/lucky/etc" → consulta `WALLET_ANALYSIS_KNOWLEDGE_BASE.md` PRIMERO
4. Nunca relajar filtros defensivos sin backtest
5. Siempre commit después de validar (nunca editar + no testear)
6. Si 4 changes en fila → 1 restart atómico al final, no 4 restarts
7. Update este KB con nuevas optimizaciones probadas (funcionen O fallen)

**Golden rule**: el usuario tiene bankroll pequeño. Cada ms de latencia ahorrado se traduce en mejores entries. Pero cada filtro relajado se traduce en pérdidas amplificadas. Tune latencia, NO filtros de edge.
