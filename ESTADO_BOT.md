# POLYBOT — ESTADO COMPLETO PARA CONTINUACION EN NUEVO CHAT
Fecha: 2026-04-05 ~14:35 UTC | Version activa: v4

---

## 1. ARQUITECTURA ACTIVA (copy-only mode)

### Modulos ENCENDIDOS
| Modulo | Archivo | Funcion |
|--------|---------|---------|
| CopyTrader | engine/modules/copy_trader.py | Copy de 6 lideres fijos via REST Data API (poll 3s) + ChainWatcher on-chain |
| EliteCopyTrader | engine/modules/elite_copy_trader.py | Copy de top-20 wallets elite desde elite_traders.json |
| ChainWatcher | engine/modules/chain_watcher.py | 2 instancias WSS Alchemy: 6 wallets (copy) + 20 wallets (elite). 1 suscripcion cada una |
| BlockMonitor | core/block_monitor.py | Health monitor Polygon via Alchemy WSS. Latencia actual: avg 584ms |
| TradeJournal | engine/modules/trade_journal.py | Persiste trades en logs/journal.jsonl. 12 trades historicos cargados |
| TgCommands | engine/modules/tg_commands.py | Comandos Telegram /status /positions /stats |
| KillSwitch | engine/modules/risk_manager.py | Para el engine si balance < $40 o latencia > 2000ms |

### Modulos APAGADOS (comentados en main.py, NO borrados)
| Modulo | Por que apagado | Como reactivar |
|--------|----------------|----------------|
| MarketMaker | Sin pares configurados, inactivo | Descomentar market_maker.run() en tasks |
| Haunter | Nunca ejecuta trade (Signal: NONE) | Descomentar haunter.run() en tasks |
| MemoryAgent | Solo alimentaba Haunter (apagado) | Descomentar bloque MemoryAgent + haunter |
| WhaleDetector | 0 trades reales, consume 1 Alchemy WSS | Descomentar bloque WhaleDetector |
| ArbScanner | Sin oportunidades regulares | Descomentar bloque ArbScanner |
| LatencyArbEngine | sigma=0 (baja volatilidad), sin trades | Descomentar cuando BTC mas volatil |
| BracketSniper | BACKTEST_MODE=True (solo observa) | Descomentar cuando >= 20 bursts validados |
| PatternTrader | Sin trades confirmados | Descomentar bloque PatternTrader |
| TraderAnalyzer | Pasivo (scan 1h), bajo impacto | Descomentar para scouting |

---

## 2. LIDERES MONITOREADOS

### CopyTrader (copy_trader.py) — 6 lideres fijos
Definidos en core/config.py -> CONFIG.leaders
```
swisstony   budget=$15   sports especialista (J-League, Europa, MLB)
wallet2     budget=$15   generico
bonereader  budget=$15   generico
newleader   budget=$10   experimental
rank450     budget=$15   top leaderboard
rank435     budget=$15   top leaderboard
```

### EliteCopyTrader — 20 wallets dinamicas
Cargadas de elite_traders.json (493 wallets pre-screened, top 20 por WR)
Budget total: $20 / 20 wallets = $1.00 por wallet, maximo $1.00 por trade
Criterio: WR > 60%, no crypto-only

---

## 3. FILTROS DE COPY TRADING (pipeline de decision, en orden)

1. Edad del trade: max_age_s del lider (default 300s). Si >5min = skip.
2. Precio global: MIN_COPY_PRICE=0.40 a MAX_COPY_PRICE=0.86.
3. Tipo de mercado: classify_market(title) debe retornar "sports" o "politics". Crypto/esports/other = skip.
4. Cap por tipo: politics max $0.55, sports max $0.86.
5. WR del lider: si >= 5 trades y WR < precio = skip (breakeven estadistico).
6. Portfolio limits: max 5 posiciones totales, max 3 del mismo tipo (v3: era 1, ahora 3).
7. Capital: balance < $40 = kill switch.
8. Mismo evento: evita 2 apuestas al mismo partido.
9. Kelly: f* > 0 requerido.
10. Precio actual CLOB: re-verificado en tiempo real antes de ejecutar.

---

## 4. CLASIFICADOR DE MERCADOS v3 (trade_journal.py)

Orden de evaluacion (primero gana):
1. crypto_5m: bitcoin, btc, eth, xrp, "up or down", "5-min"
2. esports: cs:go, dota, valorant, lol, overwatch
3. sports (keywords + PATRONES):
   - Keywords: win, score, goals, o/u, nfl, nba, nhl, mlb, champions, ufc, tour de...
   - Equipos NBA: cavaliers, celtics, lakers, clippers, suns... (30 equipos)
   - Equipos NHL: bruins, rangers, capitals, penguins... (30 equipos)
   - Club sufijos regex: CF, FK, SK, JK, UD, AFC, RFC, BK
   - Patron "X vs. Y": re.search(r'\bvs\.?\s+\w', t)
4. politics: president, election, trump, congress, referendum, coalition
5. other: weather, meme markets, etc.

Resultado: 678/680 "other" -> "sports" (99.7% reduccion falsos negativos)

---

## 5. METRICAS ACTUALES

Journal (logs/journal.jsonl):
  Trades unicos: 12
  Win Rate: 66.7% (8W / 4L)
  P&L neto: +$6.40 USDC
  Balance wallet: ~$84 USDC

Posicion abierta:
  AC Sparta Praha vs. MFK Karvina: O/U 2.5 — $3.75 @ ~$0.760 (swisstony, 13:15 UTC)

---

## 6. LATENCIA Y RPC

Block Monitor:
  RPC primario: Alchemy WSS polygon-mainnet.g.alchemy.com
  Fallback: PublicNode WSS polygon-bor-rpc.publicnode.com
  Latencia: min=261ms, p50=471ms, p90=1007ms, avg=584ms

Chain Watcher:
  Suscripciones: 2 (1 por instancia, cada una cubre todos los OrderFilled)
  Latencia senal: ~2-4 segundos (1-2 bloques Polygon)

Alchemy WSS activas (v3, modulos reducidos):
  block_monitor: 1 (newHeads)
  copy_trader chain_watcher: 1 (OrderFilled)
  elite_copy chain_watcher: 1 (OrderFilled)
  TOTAL: 3 suscripciones (antes con todos los modulos: ~5-7)

---

## 7. ARCHIVOS CLAVE

D:/claude/polybot/
  engine/
    main.py                       <- Entry point. Modulos activos/comentados aqui.
    modules/
      copy_trader.py              <- Logica principal. CAPITAL_RULES, RISK dict.
      elite_copy_trader.py        <- Copia top-20 wallets dinamicas.
      trade_journal.py            <- Clasificador v3 + persistencia trades.
      chain_watcher.py            <- On-chain OrderFilled WSS.
      kelly_engine.py             <- Sizing con Kelly modificado.
      gas_oracle.py               <- Gas price Polygon (TTL 30s).
      tg_commands.py              <- TG_STATE global compartido.
  core/
    config.py                     <- CONFIG.leaders, bankroll, private_key.
    block_monitor.py              <- Health monitor Polygon WSS.
  logs/
    engine.log                    <- Log principal (append, ~228k lineas).
    journal.jsonl                 <- 12 trades cerrados unicos.
    engine.pid                    <- PID del proceso activo.
    monitor_closed.json           <- 20 tokens ya procesados (profit monitor).
    elite_monitor_closed.json     <- 1 token elite procesado.
  elite_traders.json              <- 493 wallets, top 20 activos.
  versions/CATALOG.txt            <- Historial v1/v2/v3.
  ESTADO_BOT.md                   <- ESTE ARCHIVO.

---

## 8. PARAMETROS CRITICOS

### copy_trader.py -> CAPITAL_RULES (linea ~198)
  hard_reserve_pct:   0.20   # 20% nunca se toca
  max_deployed_pct:   0.80   # max 80% en juego total
  per_trade_max_pct:  0.04   # max 4% bankroll por trade (~$3.36 a $84)
  stop_loss_balance:  40.0   # kill switch si balance < $40
  max_open_positions: 5      # max posiciones abiertas simultaneas
  max_per_type:       3      # max posiciones mismo tipo (sports/politics) -- v3: era 1
  drawdown_pause:     0.15   # pausa si P&L sesion < -15%

### copy_trader.py -> RISK (linea ~208)
  min_price:      0.40   # no copiar si lider compro < $0.40
  max_price:      0.86   # no copiar si lider compro > $0.86
  poll_s:         3      # frecuencia polling REST Data API (segundos)
  monitor_interval_s: 30 # frecuencia scan posiciones abiertas

### elite_copy_trader.py (lineas ~136-137)
  _MAX_OPEN_POSITIONS = 3
  _MAX_OPEN_PER_TYPE  = 1   # OJO: elite tiene su propio limite = 1
  ELITE_TOTAL_BUDGET  = 20.0
  ELITE_MAX_PER_WALLET = 5.0

NOTA: TG_STATE["open_positions"] es COMPARTIDO entre copy_trader y elite_copy_trader.
Una posicion sports de elite cuenta para el limite de copy_trader y viceversa.
Pendiente alinear _MAX_OPEN_PER_TYPE de elite_copy_trader a 3 tambien (v4).

---

## 9. PROXIMAS MEJORAS PENDIENTES (v5 backlog)

### Implementado en v4 (ya activo):
- elite_copy_trader _MAX_OPEN_PER_TYPE 1→3 ✅
- PNR Criterio C: bid_size<$50 AND precio<0.25 → cerrar si residual>$0.50 ✅
- ROCE/hora take-profit: precio>=0.98 AND NOT redeemable AND horas>=18 ✅

### Pendiente v5:
1. Bracket rebalanceo: si A > 0.80 y B < 0.30 → cerrar B
2. BracketSniper Fase 2: cuando >= 20 bursts validados → BACKTEST_MODE=False
3. LatencyArb: reactivar cuando sigma BTC > 0.003

---

## 10. COMANDOS UTILES

### Entry points
  engine/main.py   = entry point real (CopyTrader + EliteCopy + BlockMonitor + TG)
  run_engine.py    = entry point VIEJO/separado (solo LatencyArb + MarketMaker) ��� NO usar

### Iniciar bot (correcto, desde bash):
  # Matar todos los procesos Python del bot:
  ps -W | grep python  # ver WINPID de los procesos
  # Matar por POSIX PID (los visibles en bash):
  ps aux | grep "venv/Scripts/python" | grep -v grep | awk '{print $1}' | xargs -r kill -9
  # Si quedan procesos Windows viejos (no visibles desde bash): usar Task Manager
  rm -f /d/claude/polybot/logs/engine.pid
  cd "D:/claude/polybot" && venv/Scripts/python -m engine.main >> logs/engine.log 2>&1 &

### IMPORTANTE — Procesos zombie de Windows:
  Procesos iniciados via start.bat NO se pueden matar desde bash.
  Si ves [TIMING]/[MM] persistentes en el log = proceso viejo corriendo.
  Solucion: abrir Task Manager (Ctrl+Shift+Esc) -> cerrar python.exe viejos manualmente.
  El proceso correcto (v3) crea logs/engine.pid con su PID.

Ver logs tiempo real (bash):
  tail -f /d/claude/polybot/logs/engine.log

Ver solo trades ejecutados:
  grep "OK\|gastado" /d/claude/polybot/logs/engine.log | tail -20

Ver portfolio skips:
  grep "PORTFOLIO SKIP\|max sports" /d/claude/polybot/logs/engine.log | tail -10

Ver clasificaciones en vivo (para debug):
  grep "tipo 'other'" /d/claude/polybot/logs/engine.log | tail -20

Ver procesos Python activos:
  ps -W | grep -i python   # muestra WINPID y ruta
  cat /d/claude/polybot/logs/engine.pid  # PID del engine actual

---

## 11. BUGS CONOCIDOS

1. engine.pid puede ser stale: verificar con tail -f logs/engine.log
2. TG_STATE compartido: copy_trader y elite_copy_trader comparten limites de posicion
3. "precio fuera de rango actual=$0.990": correcto, el mercado ya resolvio
4. Journal dedup con _GLOBAL_RECORDED: correcto, evita duplicados de Frosinone
5. GAS oracle 429 ocasional: tiene fallback, no afecta trades

---

## 12. HISTORIAL DE VERSIONES

v1 | Baseline estable | 66.7% WR, $6.40 P&L
v2 | 2026-04-05 | +35 keywords sports, PNR Criterio A+B, chain_watcher 1 suscripcion
v3 | 2026-04-05 | Clasificador pattern-based (FK/CF/NBA/NHL/UFC/vs.), block_monitor fix, max_per_type 1->3, modulos muertos apagados
v4 | 2026-04-05 | PNR Criterio C (liquidez), ROCE/hora take-profit, elite max_per_type 1->3
v5 | PENDIENTE | Bracket rebalanceo, BracketSniper Fase 2, LatencyArb reactivar
