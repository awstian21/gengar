# Wallet Analysis: 0x2005d16a84ceefa912d4e380cd32e7ff827875ea

**Fecha de análisis:** 2026-04-06
**Pseudónimo:** "Scary-Edible" (nombre en cadena: RN1)
**Referencia:** comparado contra "swisstony"

---

## 1. PERFIL COMPLETO

| Métrica | Valor |
|---|---|
| Wallet | `0x2005d16a84ceefa912d4e380cd32e7ff827875ea` |
| Pseudónimo | Scary-Edible (RN1) |
| Portfolio value actual | $419,935 |
| Posiciones abiertas | 100 |
| Valor posiciones abiertas | $264,982 |
| USDC líquido estimado | $154,953 |
| Realized PnL histórico (endpoint positions) | +$111,091 |
| Unrealized PnL (posiciones abiertas) | -$324,349 |
| Rank en leaderboard | No disponible (endpoint bloqueado desde Windows) |

**ADVERTENCIA CRÍTICA sobre los datos de actividad:**
El endpoint `/activity?limit=1000` devolvió exactamente 1000 registros, TODOS correspondientes a una única sesión de trading de 28 minutos (2026-04-06 19:46 – 20:14 UTC). El límite de 1000 trades se agotó con una sola sesión, lo que indica que este wallet opera con **muchos micro-trades por botching/splitting de órdenes** en cada mercado. El historial real es mucho mayor pero no accesible con un solo request.

---

## 2. ANÁLISIS DE LA SESIÓN CAPTURADA (2026-04-06)

### Estadísticas de la sesión

| Métrica | Valor |
|---|---|
| Duración de la sesión | 28 minutos |
| Total de trades | 1,000 (todos BUY) |
| Mercados únicos | 53 |
| USDC invertido en sesión | $57,488 |
| Avg USDC por trade (incluyendo micro-splits) | $53.00 |
| Median USDC por trade | $2.37 (refleja muchos micro-splits) |
| Avg precio de entrada por trade | $0.389 |
| Median precio de entrada | $0.350 |

### Distribución de tamaños (trades individuales)

| Rango | Cantidad | % |
|---|---|---|
| < $1 | 316 | 31.6% |
| $1 – $5 | 336 | 33.6% |
| $5 – $25 | 178 | 17.8% |
| $25 – $100 | 98 | 9.8% |
| $100 – $500 | 48 | 4.8% |
| > $500 | 24 | 2.4% |

**Nota:** Los micro-trades ($1-$5) no son señales individuales — son splits de una orden grande dentro del mismo mercado (p.ej. 208 trades en "SSC Napoli vs Milan O/U 1.5" totalizando $5,823). La **apuesta efectiva por mercado** oscila entre $2 y $13,560.

### Top apuestas de la sesión

| USDC | Mercado | Outcome apostado | Avg precio |
|---|---|---|---|
| $13,560 | Will Girona FC vs. Villarreal CF end in a draw? | Yes (draw) | $0.262 |
| $5,823 | SSC Napoli vs. AC Milan: O/U 1.5 | Over | $0.403 |
| $5,547 | Will Casa Pia AC win on 2026-04-06? | Yes | $0.786 |
| $5,157 | Real Sporting de Gijon vs Real Sociedad B: O/U 1.5 | Over | $0.455 |
| $5,101 | Will Villarreal CF win on 2026-04-06? | No | $0.555 |
| $3,655 | Will SSC Napoli win on 2026-04-06? | No | $0.484 |
| $2,576 | Casa Pia AC vs. Sport Lisboa e Benfica: O/U 2.5 | Over | $0.486 |
| $2,493 | Will Girona FC win on 2026-04-06? | No | $0.418 |

### Tipos de apuesta en la sesión

| Tipo | Mercados |
|---|---|
| Over/Under (totales) | 19 |
| Winner (match result) | 13 |
| Draw bet | 7 |
| Spread | 6 |
| Both Teams to Score | 4 |
| Otros (tennis/béisbol/etc) | 4 |

### Distribución de precios de entrada (trades BUY)

| Rango | Trades | % |
|---|---|---|
| < $0.40 | 642 | 64.2% |
| $0.40 – $0.65 | 168 | 16.8% |
| $0.65 – $0.85 | 104 | 10.4% |
| $0.85 – $0.95 | 46 | 4.6% |
| > $0.95 | 40 | 4.0% |

**Clave:** El 64% de los trades se ejecutan a precios < $0.40 — incluyendo draws, unders de goles bajos, y spreads improbables. El precio mediano de $0.35 refleja apuestas principalmente en "longshots" o mercados con múltiples outcomes (O/U escalonados).

---

## 3. ANÁLISIS DE WIN RATE (basado en posiciones históricas)

El endpoint `/positions` devuelve las 100 posiciones abiertas actuales, muchas de las cuales ya han resuelto (curPrice = 0.000 o 1.000).

### Resultados de posiciones resueltas

| Resultado | Posiciones | PnL acumulado |
|---|---|---|
| Gana (curPrice ≥ 0.999) | 11 | +$50,877 |
| Pierde (curPrice ≤ 0.001) | 74 | -$386,142 |
| Todavía abierta | 15 | N/A |

**Win Rate (posiciones resueltas): 12.9% (11/85)**

**Este es un número devastadoramente bajo.** Incluso con las ganancias de los 11 mercados ganados ($50,877), las 74 pérdidas generan -$386,142, produciendo una pérdida neta de -$335,265 en las posiciones visibles.

### Win Rate por categoría (posiciones resueltas)

| Categoría | Posiciones | Ganas | Pérdidas | Win Rate | PnL total |
|---|---|---|---|---|---|
| Football/Fútbol | 52 | 7 | 32 | 17.9% | -$90,892 |
| Tenis (ATP/WTA) | 19 | 3 | 14 | 17.6% | -$83,088 |
| Esports (CS/LoL) | 19 | 0 | 19 | 0.0% | -$113,791 |
| Béisbol (MLB) | 2 | 0 | 2 | 0.0% | -$16,861 |
| Basketball/Hockey | 5 | 0 | 5 | 0.0% | -$13,695 |
| Otros | 3 | 1 | 2 | 33.3% | -$8,809 |

**Ninguna categoría supera el 20% de win rate en la muestra disponible.**

### Pérdidas más grandes (posiciones ya resueltas a $0)

| Pérdida | Mercado |
|---|---|
| -$18,517 | Will Torino FC win on 2026-04-05? [No] |
| -$14,456 | Rolex Monte Carlo Masters Qual: Arnaldi vs... [Arnaldi] |
| -$14,011 | CS: B8 vs 3DMAX - PGL Bucharest [B8] |
| -$11,994 | Atlanta Braves vs. Arizona Diamondbacks [Braves] |
| -$10,342 | Will Fenerbahce SK win on 2026-04-05? [No] |
| -$10,186 | CS: PARIVISION vs FUT Esports - Map 2 [PARIVISION] |
| -$9,913 | FC Internazionale Milano vs. AS Roma: O/U 2.5 [Under] |
| -$9,331 | Rolex Monte Carlo Masters: Rinderknech vs Khachanov [Khachanov] |

---

## 4. DETECCIÓN DE PATRONES

### Categoría de mercados
- **100% deportes** — fútbol europeo, tenis ATP/WTA, esports (CS, LoL), béisbol MLB, basketball NBA, hockey NHL
- **Predominio fútbol** (52% de posiciones): ligas española, italiana, portuguesa, inglesa Championship, noruega, egipcia
- **Sin crypto, sin política, sin cultura**

### Sesgo direccional
- Apuesta tanto YES como NO / Over como Under — **no tiene sesgo claro**
- En la sesión analizada: 12 YES, 12 NO, 13 Over, 6 Under — muy equilibrado
- Parece operar basado en modelos de probabilidad o liquidez, no en dirección

### Horario de operación
- **100% concentrado en 19:00-20:00 UTC** en la muestra
- Esto corresponde a tarde/noche europeas (21:00 CEST), típico de horario de partidos europeos
- Sugiere bot automatizado que lanza órdenes masivas al inicio de una sesión

### Comportamiento de splitting de órdenes
- Hasta 208 trades en un único mercado en 28 minutos
- Rango de precios por market: desde $0.25 hasta $0.97 en el mismo mercado
- Esto indica una **estrategia de market making o liquidity harvesting** — compra a múltiples niveles de precio

### Tamaño de posición efectivo
- Avg inicial por posición: $5,865
- Median: $4,726
- Rango: $195 – $26,779
- Las apuestas grandes ($10K-$18K) en mercados que luego pierden sugieren alta convicción incorrecta o modelo defectuoso

### Concentración vs diversificación
- 53 mercados en una sesión → muy diversificado intradía
- Históricamente: 6 categorías de deporte diferentes
- No hay "especialidad" clara — este wallet es **puro generalist**

### Señales de información privilegiada
- No detectadas. El estilo coincide con un modelo de ML/estadístico que apuesta a odds en múltiples mercados simultáneamente
- Los precios de entrada bajos (mediana $0.35) sugieren que apuesta a outcomes de baja probabilidad con expectativa positiva según su modelo

---

## 5. COMPARACIÓN CON SWISSTONY

| Dimensión | Swisstony | 0x2005d16 (Scary-Edible) |
|---|---|---|
| Especialidad | Fútbol europeo, ligas menores | Generalista (fútbol, tenis, esports, MLB, NBA) |
| Entry price típico | $0.65 – $0.85 | Mediana $0.35, mayormente < $0.40 |
| Trade size efectivo | $3 – $15 | $195 – $26,779 (órdenes grandes) |
| Win Rate | ~67-72% en deportes | ~13% (posiciones resueltas) |
| Frecuencia | Varias señales/día | 1000 trades en 28 min (bot) |
| Estilo | Favoritos con precio justo | Múltiples outcomes, market coverage |
| Categorías | Fútbol europeo | 6+ deportes simultáneos |
| Solapamiento potencial | — | Alto en fútbol europeo |

**Diferencias fundamentales:**
1. Win rate de 13% vs 70%+ de swisstony — diferencia enorme
2. Swisstony hace apuestas direccionales simples; este wallet hace cobertura de múltiples outcomes del mismo partido
3. Precio de entrada promedio ($0.35) fuera del rango óptimo ($0.40-$0.90)
4. Este wallet parece un bot de market making / liquidity provision, no un trader con edge informacional

---

## 6. ELIGIBILIDAD PARA COPY TRADER

### Evaluación contra criterios

| Criterio | Requisito | Scary-Edible | Resultado |
|---|---|---|---|
| Win Rate mínimo | ≥ 60% (ideal >65%) | 12.9% (posiciones resueltas) | **FALLA** |
| Avg trade size | > $2 (señal real) | $53 avg (por splits), ~$5K por mercado real | Ambiguo |
| Mínimo 20 trades verificables | ≥ 20 | Solo 1 sesión visible, 85 posiciones históricas | **INSUFICIENTE** |
| Especialidad clara | Sí | No — generalista amplio | **FALLA** |
| No solapamiento >50% | No coincide con swisstony | Alto solapamiento en fútbol europeo | **FALLA** |
| Precio entrada | $0.40 – $0.90 | 64% de trades < $0.40 | **FALLA** |

### Resultado: **DESCARTAR**

**Razones específicas:**

1. **Win rate catastrófico.** 12.9% en posiciones resueltas (11 de 85). Aunque la muestra de posiciones es parcial, las pérdidas realizadas (-$386K) vs ganancias ($51K) muestran un ratio de 7.6:1 en contra. Incluso si hay historial no visible que mejora este ratio, los números observables son prohibitivos.

2. **Comportamiento de bot, no trader.** 1000 trades en 28 minutos, hasta 208 micro-trades en un solo mercado. Este wallet no genera señales copiables — genera liquidez fragmentada. Intentar copiar cualquier transacción individual sería replicar un micro-split de $1-$5, no la intención real.

3. **Pérdidas absolutas grandes.** Incluso con $419K en portfolio, tiene -$324K de unrealized PnL y ha destruido ~$335K en posiciones ya resueltas. El realized PnL positivo de $111K es inconsistente con las pérdidas actuales — probablemente refleja ganancias de sesiones anteriores antes de una racha negativa reciente.

4. **Sin especialidad.** Opera en fútbol, tenis, esports, MLB, NBA, NHL simultáneamente. No hay edge concentrado.

5. **Precios de entrada erróneos.** Mediana de $0.35 indica apuestas sistemáticas a odds largos (longshots) o cobertura total de un mercado, ninguno de los dos es apropiado para copy trading.

6. **Alto solapamiento con swisstony** en mercados de fútbol europeo sin el win rate de swisstony.

---

## 7. PARÁMETROS DE COPY TRADER

**No se proponen parámetros.** Este wallet es **DESCARTADO** para copy_trader.

```python
# NO AÑADIR — DESCARTADO
# {
#     "name": "scary_edible",
#     "wallet": "0x2005d16a84ceefa912d4e380cd32e7ff827875ea",
#     # Win rate: ~13% (muy por debajo del mínimo del 60%)
#     # Comportamiento: bot de market making, no trader copiable
#     # Razón de descarte: WR catastrófico + splitting masivo de órdenes
# }
```

---

## 8. NOTAS TÉCNICAS SOBRE LA INVESTIGACIÓN

### Limitaciones del análisis
- El endpoint `/activity?limit=1000` sólo capturó **una única sesión** (28 min). El historial completo del wallet no es accesible con un solo request sin paginación por timestamp.
- El endpoint `/profile` respondió 404 — no hay datos públicos de perfil.
- El endpoint de leaderboard (`leaderboard-api.polymarket.com`) no respondió desde este entorno (timeout de red).
- Las 100 posiciones del endpoint `/positions` son las **actualmente abiertas** — no el historial completo de trades cerrados. El wallet ha operado en muchos más mercados que los 100 visibles.

### Confianza del análisis
- **Alta** para: comportamiento de bot confirmado, categorías de mercado, precios de entrada, tamaños de posición
- **Media-alta** para: win rate (85 posiciones resueltas es muestra significativa aunque no exhaustiva)
- **Baja** para: P&L histórico total (no accesible sin paginación completa)

### Lo que el análisis confirma
A pesar de las limitaciones, los datos son suficientes para la decisión:
- 12.9% WR en 85 posiciones es estadísticamente significativo y muy lejos del 60% requerido
- El patrón de splitting masivo hace el wallet no copiable operativamente
- Las pérdidas brutas observables (-$335K en posiciones resueltas) superan las ganancias por un factor de 7.6x

---

*Análisis generado: 2026-04-06 | Datos obtenidos de: data-api.polymarket.com/activity, /positions, /value*
