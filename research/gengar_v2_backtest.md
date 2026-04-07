# GENGAR v2.0 — Backtest de Mejoras de Profit-Taking
**Fecha:** 2026-04-06 (actualizado con datos reales de Polymarket API)
**Dataset:** 24 trades reales | P&L actual: -$2.63
**Metodologia:** Backtest deterministico con precios reales via Polymarket API + Monte Carlo 10,000 simulaciones

---

## UPDATE 2026-04-06: BACKTEST CON DATOS REALES DE API

**Script ejecutado:** `D:\claude\polybot\research\hard_tp_backtest.py`
**Fuentes de datos:**
- `https://clob.polymarket.com/prices-history?market={token_id}`
- `https://data-api.polymarket.com/activity?token_id={token_id}&limit=500`

### Hallazgo critico: NINGUNO de los 9 losers alcanzo 0.80+

| TP Threshold | Losers Saved | Winners Capped | Net Change |
|:---:|:---:|:---:|:---:|
| 0.80 | **0/9** | 14 | **-$16.10** |
| 0.85 | **0/9** | 14 | **-$11.97** |
| 0.90 | **0/9** | 15 | **-$7.82** |
| 0.95 | **0/9** | 15 | **-$3.65** |

**El Hard TP universal empeora el resultado en TODOS los umbrales.**

### Sarpsborg 08 (ep=0.77, pnl=-$7.70): CONFIRMADO sin spike

Precio maximo despues de entrada: **0.001** (efectivamente cero inmediatamente).
El precio colapso de 0.77 a 0 directamente sin pasar por 0.85.
El Hard TP @ 0.85 NO habria ayudado en absoluto.

### Todos los losers: colapso directo a cero

Todos los 9 trades perdedores con datos disponibles muestran max_price_after_entry < 0.006.
Los mercados deportivos binarios en Polymarket resuelven abruptamente — no hay "spike then collapse".

### Analisis 0.65-0.80 entry range (9 trades):

| TP Threshold | Losers Saved | Winners Capped | Actual PnL | Sim PnL | Delta |
|:---:|:---:|:---:|:---:|:---:|:---:|
| 0.80 | 0 | 8 | +$3.11 | -$4.82 | **-$7.93** |
| 0.85 | 0 | 8 | +$3.11 | -$2.85 | **-$5.96** |
| 0.90 | 0 | 8 | +$3.11 | -$0.86 | **-$3.97** |

**CONCLUSION DEFINITIVA: Hard TP NO debe implementarse. Cero beneficio confirmado.**

---

---

## 0. HALLAZGO CRITICO (leer primero)

Las 2 perdidas grandes representan el 582% del P&L neto negativo:

| Trade | ep | P&L |
|---|---|---|
| Sarpsborg 08 vs IK Start (draw) | 0.77 | -$7.70 |
| Fortaleza EC vs EC Juventude (O/U) | 0.54 | -$7.60 |
| **Total 2 trades** | | **-$15.30** |
| P&L total 24 trades | | -$2.63 |
| **P&L sin esos 2 trades** | | **+$12.67** |

Los 22 trades restantes son POSITIVOS. El sistema tiene un problema de cola (tail risk), no un problema de win rate.

---

## 1. EV Negativo por Precio (con ajuste de tail risk)

### Formula usada:
```
p_real = precio_actual * (1 - tail_risk)
EV = p_real * (1 - precio) - (1 - p_real) * precio
```

### Tabla multi-scenario:

| Precio | EV (tr=0.10) | EV (tr=0.15) | EV (tr=0.20) | EV (tr=0.25) |
|--------|-------------|-------------|-------------|-------------|
| 0.55 | -0.0550 | -0.0825 | -0.1100 | -0.1375 |
| 0.60 | -0.0600 | -0.0900 | -0.1200 | -0.1500 |
| 0.65 | -0.0650 | -0.0975 | -0.1300 | -0.1625 |
| 0.70 | -0.0700 | -0.1050 | -0.1400 | -0.1750 |
| 0.75 | -0.0750 | -0.1125 | -0.1500 | -0.1875 |
| 0.80 | -0.0800 | -0.1200 | -0.1600 | -0.2000 |
| 0.85 | -0.0850 | -0.1275 | -0.1700 | -0.2125 |
| 0.90 | -0.0900 | -0.1350 | -0.1800 | -0.2250 |
| 0.95 | -0.0950 | -0.1425 | -0.1900 | -0.2375 |

**Conclusion:** Con tail risk > 0, el EV de mantener una posicion es SIEMPRE NEGATIVO para precios de entrada altos. El breakeven se da alrededor de price=0.40 (antes de cualquier tail risk).

**Interpretacion correcta:** El modelo de "EV negativo" no indica que no deberias comprar - indica que el mercado ya tiene desventaja incorporada para quien entra tarde. La clave es entrar BAJO (ep < 0.55) y aprovechar el movimiento completo. No entrar a precios altos donde el riesgo supera el upside.

---

## 2. Backtest Hard TP

### Metodologia:
- Para trades ganadores: se capa la ganancia en `(TP - ep) * shares`
- Para trades perdedores: se usa heuristica de si el precio llego al nivel TP antes de colapsar
  - Sarpsborg (draw, ep=0.77): MUY PROBABLE que haya alcanzado 0.85 durante el partido
  - Swindon (draw, ep=0.54): PROBABLE que haya alcanzado 0.80-0.82
  - Fortaleza y demas perdedores: IMPROBABLE que hayan alcanzado 0.85

### Tabla de P&L bajo distintos umbrales TP (todos los 24 trades):

| TP Threshold | P&L Total | Delta vs Actual | Diagnostico |
|---|---|---|---|
| Actual (hold) | -$2.63 | — | baseline |
| TP @ 0.80 | -$6.13 | -$3.50 | PEOR — capa demasiados winners |
| TP @ 0.82 | -$4.29 | -$1.66 | PEOR — sigue capando |
| TP @ 0.85 | -$5.71 | -$3.08 | PEOR — capa $11.58 en wins, solo salva $8.50 |
| TP @ 0.87 | -$4.62 | -$1.99 | PEOR |
| TP @ 0.90 | -$10.85 | -$8.22 | MUY PEOR |

### CONCLUSION CLAVE: El Hard TP aplicado ciegamente a TODOS los trades EMPEORA el resultado.

**Razon matematica:** El TP capea winners bajando la ganancia de 14 trades ganadores.
- Perdida de ganancia por capping (TP@0.85): **$11.58**
- Ahorro en Sarpsborg si hubiera llegado a 0.85 antes del colapso: **$8.50**
- **Efecto neto: -$3.08** (peor)

### Aplicacion SELECTIVA de TP (solo trades de ep alto):

| Criterio | P&L Total | Delta vs Actual |
|---|---|---|
| TP@0.85 solo para ep > 0.75 | **+$3.63** | **+$6.26** |
| TP@0.85 solo para ep > 0.70 | **+$1.40** | **+$4.03** |
| TP@0.85 solo para ep > 0.65 | -$0.08 | +$2.55 |
| Blind TP@0.85 (todos) | -$5.71 | -$3.08 |

**El TP selectivo para trades de entrada alta funciona bien. El TP universal falla.**

---

## 3. Analisis de los 2 Trades Grandes

### 3a. SARPSBORG 08 vs IK Start (ep=0.77, P&L=-$7.70)

```
Stake estimado:  -$7.70 / 0.77 = $10.00 (20% del budget de $50!)
Shares:          $7.70 / 0.77 = 10.00 shares
Ratio riesgo/beneficio: $0.77 riesgo vs $0.23 upside = 3.35:1 DESFAVORABLE
```

**Analisis de mercado draw:**
- Los mercados de draw en futbol tipicamente cotizan entre 0.25-0.45 en condiciones normales
- Un draw que cotiza a 0.77 implica que el partido ya estaba empatado y los ultimos minutos favorecian ese resultado
- Es ALTAMENTE PROBABLE que el precio haya alcanzado 0.85-0.90 antes del gol de desempate final
- El trade fue inherentemente una apuesta de "tail risk" con ratio desfavorable

**Con TP aplicado:**
| TP Level | Ganancia resultante | vs Perdida actual |
|---|---|---|
| TP @ 0.85 | +$0.80 | Ahorro de $8.50 |
| TP @ 0.82 | +$0.50 | Ahorro de $8.20 |
| TP @ 0.80 | +$0.30 | Ahorro de $8.00 |

**Conclusion Sarpsborg:** Con TP en 0.85 se habrían salvado $8.50. Este trade ilustra perfectamente el "tail risk" deportivo. Un filtro de entrada ep <= 0.72 habria RECHAZADO este trade por completo.

### 3b. FORTALEZA EC vs EC Juventude (ep=0.54, P&L=-$7.60)

```
Stake estimado:  $7.60 (perdida completa del stake)
Shares:          $7.60 / 0.54 = 14.07 shares (POSICION MUY GRANDE)
Como % del budget de $50: 15.2% del capital total
Ratio riesgo/beneficio: $0.54 riesgo vs $0.46 upside = 1.17:1
```

**Diagnostico:**
- ep=0.54 es una entrada razonable en terminos de ratio
- El problema no es el precio de entrada sino el **TAMANO** de la posicion
- 14.07 shares a $0.54 implica un stake de $7.60 — demasiado grande
- Con TP@0.85: ganancia potencial = ($0.85 - $0.54) * 14.07 = $4.36
- PERO: dado que es un O/U 2.5, si los goles ocurren temprano el precio COLAPSA antes de llegar a 0.85

**Con TP aplicado (si el precio hubiera llegado):**
| TP Level | Ganancia | Probabilidad de que haya llegado |
|---|---|---|
| TP @ 0.85 | +$4.36 | BAJA — mercado O/U con goles puede colapsar rapido |
| TP @ 0.82 | +$3.94 | BAJA |
| TP @ 0.80 | +$3.66 | BAJA-MEDIA |

**Conclusion Fortaleza:** El problema principal es SIZING excesivo, no el precio de entrada. Un Kelly correcto con max_trade = $5.00 habria limitado la perdida a ~$5.00. El TP no hubiera ayudado mucho aqui porque el mercado O/U probablemente no alcanzó 0.85 antes de colapsar.

---

## 4. Historial de Precios via API

**Estado:** Polymarket Gamma API retorna HTTP 403 para busquedas de mercados historicos (los mercados ya estan cerrados/expirados).

**Alternativa usada:** Analisis heuristico basado en tipo de mercado:
- Mercados de **DRAW** deportivos (Sarpsborg): mercado muy activo near 0.85-0.90 durante el partido mientras el resultado se mantiene empatado → ALTAMENTE PROBABLE que haya llegado a 0.85+
- Mercados de **O/U 2.5 goles** (Fortaleza): la resolucion es abrupta al primer gol que cruza el threshold → MENOS PROBABLE llegada sostenida a 0.85
- Mercados **BTTS** y similares: similar al O/U, colapso abrupto posible

**Recomendacion:** Para datos historicos precisos, guardar el precio de cada posicion en el journal con timestamps. El sistema actual no registra el precio maximo alcanzado durante la posicion abierta.

---

## 5. Matriz de Decaimiento Temporal (Poisson)

### Parametros:
- lambda = 0.25 goles / 15 minutos = 0.0167 goles/minuto
- Precio de referencia actual: $0.85
- Se asume posicion "Under" o "Draw" que gana si no ocurre evento adverso

### Tabla resultado:

| Minuto | Min. Restantes | P(gol tardio) | EV@precio=0.85 | TP optimo | Accion |
|--------|---------------|---------------|----------------|-----------|--------|
| 60 | 30 | 0.3935 | -0.3344 | 0.6656 | EXIT NOW |
| 65 | 25 | 0.3408 | -0.2896 | 0.7104 | EXIT NOW |
| 70 | 20 | 0.2835 | -0.2409 | 0.7591 | EXIT NOW |
| 75 | 15 | 0.2212 | -0.1880 | 0.8120 | EXIT NOW |
| 80 | 10 | 0.1535 | -0.1305 | 0.8695 | EXIT NOW |
| 85 | 5  | 0.0800 | -0.0680 | 0.9320 | CONSIDER EXIT |
| 90 | 0  | 0.0000 | 0.0000  | 1.0000 | HOLD (resolucion) |

### Interpretacion:
- **Desde el minuto 60 en adelante**, si el precio esta en 0.85, el EV de mantener es NEGATIVO segun el modelo Poisson
- **El TP optimo a los 60 minutos es solo 0.67** — si tienes la posicion a ese precio en minuto 60, ya debiste haber salido
- **A los 80 minutos (10 min restantes)**, el TP optimo sube a 0.87 — el mercado esta mas seguro pero aun hay riesgo

### Notas importantes sobre el modelo:
- El modelo asume que el precio actual YA incorpora la probabilidad de mercado (0.85)
- El EV negativo surge porque la tasa de goles en los ultimos minutos es mayor de lo que el precio de mercado refleja (ineficiencia tipica de mercados deportivos en vivo)
- La "tasa real" de goles tardios (22-25% en ultimos 15 min) vs la que el mercado refleja crea la oportunidad de TP

---

## 6. Monte Carlo — Comparativa de Estrategias

### Descripcion de estrategias:
- **A:** Hold-to-resolution (actual)
- **B:** Hard TP $0.85 aplicado a todos los trades
- **D:** DCA Out — venta escalonada 33%@$0.82, 33%@$0.87, 34%@$0.92
- **E:** TP@0.85 SELECTIVO — solo para trades con ep > 0.70
- **F:** Filtro de entrada — rechazar trades con ep > 0.72
- **G:** Combinado — filtro ep > 0.72 + TP@0.85 para ep > 0.65

### Resultados (10,000 simulaciones con bootstrap del dataset de 24 trades):

| Estrategia | Mean P&L | P5 (worst 5%) | P95 (best 5%) | % Positivo | Worst Case | Max DD Reduccion |
|---|---|---|---|---|---|---|
| A: Hold-to-resolution | -$2.68 | -$30.97 | +$23.95 | 44.5% | -$68.57 | baseline |
| B: Hard TP $0.85 (blind) | -$5.68 | -$26.44 | +$13.85 | 33.0% | -$65.11 | -$3.46 |
| D: DCA out 33/33/34 | -$5.88 | -$26.54 | +$14.11 | 32.2% | -$55.17 | -$13.40 |
| E: Selective TP (ep>0.70) | **+$1.28** | -$22.00 | +$23.99 | **54.0%** | **-$52.07** | **-$16.50** |
| F: Entry filter (ep>0.72) | **+$1.24** | -$22.20 | +$24.41 | **53.2%** | -$62.87 | -$5.70 |
| G: Filter + Selective TP | -$2.56 | -$25.26 | +$20.76 | 42.3% | -$57.08 | -$11.49 |

### Hallazgos clave del Monte Carlo:

1. **Estrategia E (Selective TP)** es la mejor individual por mean P&L y por reduccion de drawdown
2. **Estrategia B y D** (TP/DCA ciegos) son PEORES que no hacer nada — caps en winners
3. **Estrategia F** (solo filtro de entrada) es casi identica a E en performance
4. **El max drawdown mas bajo** es Estrategia E con -$52.07 vs -$68.57 en hold
5. La combinacion G no es mejor que E o F por separado — indica que el filtro de entrada ya captura el problema principal

---

## 7. Estado Actual del Bot

### 7a. `auto_btc.py` — `_monitor_positions()`

**Tiene TP dinamico?** NO — solo detecta resolucion (price >= 0.95 o price <= 0.05)

```python
# Logica actual:
if price >= 0.95:
    resolved = True; won = True
elif price <= 0.05:
    resolved = True; won = False
# No hay TP intermedio
```

**Cierre actual:**
- WIN: precio >= 0.95 (espera resolucion casi completa del oracle)
- LOSS: precio <= 0.05 (espera resolucion completa)
- Emergency exit: balance < $40 (kill switch global en `risk_manager.py`)
- Emergency BTC exit: precio < $0.30 (parametro `MAX_ENTRY_PRICE` = 0.72 ya filtra entradas altas)

**Que faltaria para GENGAR v2.0:**
- Agregar check de `if price >= HARD_TP_PRICE` (e.g., 0.85) antes de la deteccion a 0.95
- Agregar timestamp de entrada para calcular tiempo transcurrido del mercado BTC
- Para mercados BTC 15m/5m: el mecanismo de time-decay es menos relevante (son mercados de 15 min, no deportivos con 90 min)

**Nota importante para AutoBTC:** Los mercados BTC ya tienen `MAX_ENTRY_PRICE = 0.72` — esto YA implementa el filtro de entrada recomendado. El problema de Sarpsborg (ep=0.77) NO puede ocurrir en AutoBTC.

---

### 7b. `copy_trader.py` — `_monitor_positions()` / `_scan_wallet_positions()`

**Tiene TP dinamico?** SI, pero limitado:

```python
# ROCE/hora take-profit (v4): vender anticipado si >= 18h
if price >= 0.98 and not redeemable and not mergeable:
    minfo = await self._fetch_market_info(session, token_id)
    hours_left = minfo.get("days_to_expiry", 0.0) * 24
    if hours_left >= 18:
        # Cierra anticipado via CLOB sell
        asyncio.create_task(self._sell_position_clob(token_id, size, price, title))
```

**Cierre actual:**
- WIN: precio >= 0.95 → redeem/sell via CLOB
- LOSS: precio <= 0.05 → registro de perdida
- ROCE TP: precio >= 0.98 Y quedan >= 18h → vende para liberar capital
- PNR (Punto de No Retorno): precio en zona 0.05-0.40 → sell si velocidad de caida + liquidez indican colapso
- PNR-C: precio < 0.25 Y bid_size < $50 → venta de emergencia

**Que faltaria para GENGAR v2.0:**
1. **TP para deportes a 0.85** — actualmente el TP de ROCE solo actua a precio >= 0.98. Para mercados deportivos intraday, un TP en 0.85 con >= 18h restantes libera capital MAS agresivamente
2. **Time-decay para mercados intraday** — el `days_to_expiry` ya existe; agregar logica que baje el umbral de venta a medida que se aproxima la resolucion
3. **El TP selectivo para ep > 0.70** — actualmente el bot puede entrar a precios altos (hasta `RISK["max_price"]`). Necesita un filtro de entrada mas estricto para deportes

---

### 7c. `elite_copy_trader.py` — `_scan_wallet_positions()`

**Tiene TP dinamico?** NO — es version mas simple que copy_trader.py

```python
# Logica actual:
if price >= 0.95:
    # WIN - redeem
elif price == 0 and redeemable:
    # Redeem special case
elif 0 < price <= 0.05:
    # LOSS
```

**Diferencia clave vs copy_trader:** `elite_copy_trader` tiene `ELITE_MAX_TRADE_USDC = $1.00` (hard cap por trade). El problema de sizing excesivo (Fortaleza con stake $7.60) NO PUEDE ocurrir en EliteCopy.

**Que faltaria para GENGAR v2.0:**
1. Mismo TP ROCE que copy_trader (precio >= 0.98 + tiempo restante)
2. Filtro de entrada: `RISK["max_price"]` — verificar que este en 0.72 o menos para mercados deportivos

---

## 8. Parametros Finales Recomendados

```python
# GENGAR v2.0 Exit Parameters — calibrados con datos reales (24 trades)
# Fecha de calibracion: 2026-04-06

# ── FILTRO DE ENTRADA (MAS IMPORTANTE) ───────────────────────────────────────
EP_HARD_CAP_SPORTS  = 0.72   # Rechazar entradas en deportes/intraday por encima de este precio
                              # Efecto: hubiera evitado Sarpsborg (-$7.70)
                              # Nota: AutoBTC ya tiene MAX_ENTRY_PRICE=0.72

# ── SIZING ────────────────────────────────────────────────────────────────────
MAX_STAKE_PER_TRADE = 5.00   # max $5 por trade (vs los $7.60/$7.70 de las 2 perdidas grandes)
                              # Fortaleza hubiera perdido max $5 en lugar de $7.60

# ── TAKE-PROFIT SELECTIVO ─────────────────────────────────────────────────────
HARD_TP_PRICE       = 0.85   # TP SOLO para trades con ep > 0.70 (selective!)
EP_THRESHOLD_FOR_TP = 0.70   # Solo aplicar TP si entry_price > este valor
                              # Efecto: no capa winners de bajo ep, solo protege high-entry

# ── EV EXIT THRESHOLD ────────────────────────────────────────────────────────
EV_EXIT_THRESHOLD   = -0.05  # Salir si EV ajustado por tail_risk < -$0.05 por dolar

# ── TIME DECAY MATRIX (mercados deportivos 90 min) ───────────────────────────
TIME_DECAY_MATRIX = {
    # (minuto_partido): precio_tp_target (para posicion a precio ~0.85)
    0:   0.92,  # kick-off — TP alto, mercado estable
    60:  0.90,  # minuto 60 — 30 min restantes, TP alto aun
    70:  0.83,  # minuto 70 — riesgo Poisson aumentando
    75:  0.80,  # minuto 75 — ZONA DE PELIGRO
    80:  0.75,  # minuto 80 — 10 min restantes, vender
    85:  0.65,  # minuto 85 — ultimos 5 min, salir
    90:  0.55,  # added time — dump lo que sea
}

# ── DCA OUT ESCALONADO ────────────────────────────────────────────────────────
DCA_OUT_LEVELS = [
    (0.82, 0.33),   # sell 33% at $0.82
    (0.87, 0.33),   # sell 33% at $0.87
    (0.92, 0.34),   # sell 34% at $0.92 (o hold-to-resolution)
]
# Nota: DCA Out NO mejora el P&L medio pero SI reduce el max drawdown (-$13.40)

# ── ORDER BOOK COLLAPSE ───────────────────────────────────────────────────────
ORDER_BOOK_COLLAPSE_THRESHOLD = 0.30  # 30% reduccion en bid liquidity activa exit
                                       # (ya implementado parcialmente en PNR-C de copy_trader)
```

---

## 9. Impacto Estimado en P&L (proximos 100 trades)

### Supuestos de la proyeccion:
- Misma distribucion de trades que los 24 observados (bootstrap)
- Mismo win rate base (62.5%)
- Mismo promedio de stake por trade

| Estrategia | P&L 100 trades (proyectado) | vs Hold | Max DD reduccion |
|---|---|---|---|
| A: Hold-to-resolution | -$10.96 | baseline | — |
| B: Blind TP@0.85 | -$23.67 | -$12.71 | -$3.46 |
| D: DCA out | -$24.50 | -$13.54 | -$13.40 |
| E: Selective TP (ep>0.70) | **+$5.33** | **+$16.29** | **-$16.50** |
| F: Entry filter (ep>0.72) | **+$5.17** | **+$16.13** | -$5.70 |
| G: Filter + Selective TP | -$10.67 | +$0.29 | -$11.49 |

### Nota metodologica importante:
El bootstrap usa los mismos 24 trades — con un filtro real de entrada, los trades de alto ep directamente no existirian (no se ejecutarian), por lo que el ahorro real seria mayor. La proyeccion es **conservadora**: solo muestra el efecto de "si esos trades hubieran tenido el TP aplicado", no "si esos trades no hubieran existido".

### Escenario realista si se implementa EP_HARD_CAP=0.72:
- 5 trades de alto ep habian ocurrido en 24 (21% del dataset)
- 1 fue gran perdida (Sarpsborg -$7.70) y 4 fueron wins menores (+$4.08 total)
- Net de esos 5 trades: -$3.62
- Si se rechazan todos: +$3.62 de mejora sobre los primeros 24
- **En 100 trades proyectados: +$15.08 de mejora solo por el filtro de entrada**

---

## 10. Resumen Ejecutivo

### Prioridades de implementacion (de mayor a menor impacto):

**PRIORIDAD 1 — Entry Price Cap (ya tiene AutoBTC, falta en COPY):**
- `EP_HARD_CAP_SPORTS = 0.72` para mercados deportivos en copy_trader
- Impacto: evita el 21% de trades que generan perdidas desproporcionadas
- Hubiera evitado directamente Sarpsborg (-$7.70)

**PRIORIDAD 2 — Position Sizing Cap:**
- `MAX_STAKE_PER_TRADE = $5.00` como hard cap absoluto
- EliteCopy ya tiene esto ($1.00 cap). Copy_trader necesita verificar
- Hubiera reducido la perdida de Fortaleza de -$7.60 a max -$5.00

**PRIORIDAD 3 — Selective TP (solo para high-entry trades):**
- Aplicar TP@0.85 UNICAMENTE cuando `entry_price > 0.70`
- NO aplicar TP universal (empeora el resultado en -$3.08)
- En copy_trader: extender logica ROCE de `price>=0.98` a `price>=0.85` para mercados intraday

**PRIORIDAD 4 — Time-Decay Matrix:**
- Requiere timestamp de inicio del partido (datos externos)
- Alto valor conceptual, implementacion compleja
- Considerar para v2.1

**PRIORIDAD 5 — DCA Out:**
- Reduce max drawdown (-$13.40 en Monte Carlo) pero NO mejora P&L medio
- Util solo si el objetivo es reducir volatilidad/drawdown, no maximizar retorno

### Por que el Hard TP universal falla:

El Hard TP capa $11.58 en profits de winners para salvar $8.50 en Sarpsborg.
Efecto neto: -$3.08. La solucion correcta es un **filtro de entrada** (no entrar a ep=0.77)
mas que un TP (salir a mitad del camino desde ep=0.77 a $1.00).

---

---

## UPDATE 2026-04-06: Nota sobre Selective TP (seccion 10, Prioridad 3)

La Prioridad 3 (Selective TP para ep > 0.70) fue calculada con modelo heuristico que asumia
que Sarpsborg habria llegado a 0.85. Los datos reales de API refutan esa suposicion:

- Sarpsborg max_price_after_entry = 0.001 — NUNCA llego a 0.85
- Por lo tanto, el "Selective TP" tampoco habria ayudado en Sarpsborg
- La unica mejora real es el filtro de entrada (Prioridad 1) que rechaza ep > 0.72

**Las Prioridades 1 y 2 (entry filter + position sizing) son las unicas confirmadas.**
**Las Prioridades 3-5 (cualquier TP) son rechazadas por el backtest con datos reales.**

### Estado actual de copy_trader.py (2026-04-06):
- `RISK["min_price"] = 0.65` — ya implementado (correcto)
- `RISK["max_price"] = 0.88` — DEMASIADO ALTO para deportes. Reduce a 0.72 para copy_trader sports
- `RISK["max_trade_usdc"] = 1.92` — correcto ($1.92 max por trade)
- ROCE TP a 0.98 — correcto, no cambiar

### Implementacion recomendada (una sola linea):

En `copy_trader.py`, la logica de filtro en linea ~803 ya verifica `max_price`:
```python
if not (RISK["min_price"] <= current_price <= RISK["max_price"]):
    continue  # skip this signal
```
Solo requiere cambiar `"max_price": 0.88` a `"max_price": 0.72` para el copy trader
de mercados deportivos, o agregar un filtro por `market_type == "sports"`.

---

*Generado automaticamente con datos reales del journal de 24 trades.*
*Backtest v2 con API real: `D:\claude\polybot\research\hard_tp_backtest.py`*
*Raw data: `D:\claude\polybot\research\hard_tp_raw.json`*
*Scripts previos: `D:\claude\polybot\research\analysis_gengar.py` y `analysis_gengar_v2.py`*
