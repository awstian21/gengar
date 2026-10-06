# BTCUSD BITSTAMP — MASTER RESEARCH FINDINGS
## Quantitative Asset Memory v1
### Venue canónico: Bitstamp BTC/USD Spot · UTC
### Cobertura base: 2012 → 2026-09-09 confirmada en daily
### Fecha de compilación: 2026-10-05

---

# 0. REGLA DE USO

Este documento NO es una estrategia de trading.

No contiene:
- entradas
- stops recomendados
- targets recomendados
- position sizing
- órdenes

Su objetivo es construir memoria estadística del comportamiento de BTC.

## Clasificación de evidencia

Cada hallazgo debe entenderse bajo una de estas categorías:

- `HECHO`
- `RELACION_ESTADISTICA`
- `POSIBLE_RELACION_PREDICTIVA`
- `HIPOTESIS`
- `VALIDATED`
- `UNSTABLE`
- `REGIME_SPECIFIC`
- `REJECTED`
- `BLOCKED_BY_DATA`

Correlación no implica causalidad.

---

# 1. FUENTE CANÓNICA Y COBERTURA

## Serie primaria

- Exchange: Bitstamp
- Par: BTC/USD
- Mercado: spot
- Quote: USD
- Zona horaria: UTC

## Dataset principal localizado

Repo:
`alessiostomeo/btc-cycle-data`

Contiene:
- 1m Bitstamp BTCUSD por año 2012–2026
- 1H agregado 2012–2026
- 1D agregado 2012–2026

Fuente original del bloque Bitstamp:
`ff137/bitstamp-btcusd-minute-data`

## Estado de cobertura

El CSV diario canónico revisado llega hasta:

`2026-09-09 00:00 UTC`

Última vela confirmada:
- open: 78,449.01
- high: 79,741.64
- low: 77,760.00
- close: 78,281.65

Por tanto:

**NO afirmar que el histórico canónico llega a 2026-10-05.**

Faltan 26 días para completar la fecha del presente estudio.

## Problema técnico

El histórico completo 1H está disponible como `.csv.gz`, pero el runtime actual no pudo decodificar directamente el binario desde GitHub.

Por ello:

- estadísticas 1D propias: disponibles
- algunos hallazgos intradía Bitstamp: validados vía literatura
- benchmark intradía 2017–2026: disponible en fuente externa M1
- matrices exactas high/low/session del Bitstamp canónico: aún no cerradas

---

# ESTUDIO 1 — COMPORTAMIENTO BASE

## Estado

`PARTIAL / OWN_CALC_2012 + EXTERNAL_VALIDATION_LONG_SAMPLE`

## Cálculo propio BTCUSD Bitstamp 1D — 2012

Observaciones:
`N = 366`

Close inicial:
`$5.00`

Close final:
`$13.24`

Retorno aproximado dentro de la muestra:
`+164.8%`

### Dirección diaria

- P(día positivo): ~53.83%
- P(día negativo): ~40.98%
- flat: ~4.92%

### Retorno diario

- media: ~+0.366%
- mediana: ~+0.203%
- volatilidad diaria: ~4.40%
- realized vol anualizada: ~85.4%

### Forma de distribución

- skew: ~-0.233
- excess kurtosis: ~11.97

## Hallazgo 1

BTC muestra colas muy gruesas.

Clasificación:
`VALIDATED`

Una distribución normal no describe adecuadamente la frecuencia de extremos.

### Confirmación externa Bitstamp 2013–2022

Un estudio sobre Bitstamp reporta:

- N daily ≈ 3,287
- media diaria ≈ +0.248%
- std ≈ 4.61%
- skew ≈ -1.368
- kurtosis ≈ 23.171
- min ≈ -66.4%
- max ≈ +33.7%

Conclusión:

La fat-tailness no es un artefacto de 2012.

---

## Drawdown

2012 close-to-close:

max drawdown aproximado:
`-40.84%`

Clasificación:
`HECHO`

---

## Extremes 2012

Peor día aproximado:
`2012-08-19 ≈ -30.16%`

Siguiente día:
`2012-08-20 ≈ +24.69%`

Hallazgo:

Los shocks extremos pueden ir seguidos inmediatamente por rebotes extremos.

Clasificación:
`RELACION_DESCRIPTIVA`

No implica automáticamente mean reversion explotable.

---

## Percentiles |retorno diario| 2012

- P50 ≈ 1.26%
- P75 ≈ 3.03%
- P90 ≈ 5.81%
- P95 ≈ 9.75%
- P97.5 ≈ 13.33%
- P99 ≈ 17.16%

Hallazgo:

Un movimiento de 5% diario era grande, pero no extraordinario, en BTC temprano.

Clasificación:
`HECHO / ERA_SPECIFIC`

---

## Percentiles range diario 2012

- P50 ≈ 3.70%
- P75 ≈ 6.39%
- P90 ≈ 11.98%
- P95 ≈ 15.10%
- P97.5 ≈ 18.46%
- P99 ≈ 32.72%

Conclusión:

Thresholds absolutos envejecen mal.

Usar:
- return_percentile
- range_percentile
- ATR_percentile
- RV_percentile

---

## ATR14 / Close — 2012

- mediana ≈ 4.25%
- P75 ≈ 5.84%
- P90 ≈ 12.08%
- P95 ≈ 14.43%
- P97.5 ≈ 15.61%
- P99 ≈ 17.37%

Clasificación:
`HECHO / ERA_SPECIFIC`

---

# ESTUDIO 1B — AUTOCORRELACIÓN Y PERSISTENCIA

## 2012 daily

ACF lag 1 retorno:
`≈ -0.264`

ACF lag 1 |retorno|:
`≈ +0.461`

Interpretación:

- dirección: tendencia a reversión corta en esa era
- magnitud: persistencia fuerte de volatilidad

Hallazgo:

**direction mean-reversion y volatility clustering pueden coexistir.**

Clasificación:
`RELACION_ESTADISTICA`

---

## Validación temporal

Bitstamp 2013–2022:

daily ACF lag 1:
`≈ -0.023`

Es decir:

la reversión diaria fuerte observada en 2012 casi desaparece en muestra más madura.

Clasificación:
`UNSTABLE / ERA_SPECIFIC`

---

## Intradía

Estudios Bitstamp/Coinbase de alta frecuencia encuentran:

- predictibilidad de returns hasta ~6H
- no predictibilidad robusta a >=1D
- predictibilidad time-varying
- realized volatility con long memory
- leverage effect
- alta frecuencia de jumps

Clasificación:
`VALIDATED_AS_LITERATURE`
`REQUIRES_RECALC_ON_CANONICAL`

---

# ESTUDIO 2 — ESTACIONALIDAD

## Estado

`PARTIAL`

## Benchmark reciente 2017–2026 — BTCUSD M1 externo

Fuente:
EV Trading Labs / Dukascopy

No es Bitstamp.

Usar solo como benchmark.

### Retorno por mes

| Mes | Retorno medio | Mediana | % meses positivos |
|---|---:|---:|---:|
| Enero | +3.67% | -2.71% | 44% |
| Febrero | +7.11% | +1.42% | 67% |
| Marzo | +2.53% | +5.41% | 67% |
| Abril | +10.70% | +11.91% | 67% |
| Mayo | +6.07% | +3.02% | 50% |
| Junio | -4.92% | -4.64% | 40% |
| Julio | +10.63% | +11.47% | 80% |
| Agosto | +5.36% | -5.55% | 40% |
| Septiembre | -3.59% | -5.15% | 30% |
| Octubre | +17.78% | +10.85% | 78% |
| Noviembre | +5.52% | -7.11% | 44% |
| Diciembre | +7.40% | -2.14% | 33% |

## Hallazgo

Octubre aparece fuerte y septiembre débil en esta ventana.

Clasificación:
`HYPOTHESIS / EXTERNAL_BENCHMARK`

No promover a señal hasta recalcular Bitstamp y corregir multiple testing.

---

## Día de semana — benchmark reciente

| Día | Retorno medio | % positivos | rango medio |
|---|---:|---:|---:|
| Lunes | +0.433% | 51% | 5.56% |
| Martes | +0.084% | 50% | 5.08% |
| Miércoles | +0.389% | 53% | 5.42% |
| Jueves | -0.126% | 47% | 5.41% |
| Viernes | +0.112% | 51% | 5.18% |
| Domingo | +0.128% | 54% | 2.93% |

## Hallazgo

La dirección por weekday es débil.

La estructura temporal parece mucho más fuerte en:

- actividad
- volumen
- volatilidad
- rango

que en dirección.

Clasificación:
`RELACION_ESTADISTICA`

---

## Bitstamp high-frequency literature

Se observa:

- intensidad anormal jueves/viernes
- menos actividad weekends
- efectos intradía suaves pero persistentes

Clasificación:
`VALIDATED_ACTIVITY_SEASONALITY`

---

# ESTUDIO 3 — HORAS Y SESIONES

## Estado

`PARTIAL / EXTERNAL_BENCHMARK + BITSTAMP_LITERATURE`

---

## Rango horario UTC — benchmark 2017–2026

| UTC | rango medio puntos |
|---|---:|
| 00 | 351.53 |
| 01 | 332.06 |
| 02 | 302.19 |
| 03 | 272.14 |
| 04 | 258.78 |
| 05 | 250.11 |
| 06 | 263.01 |
| 07 | 276.49 |
| 08 | 295.59 |
| 09 | 281.97 |
| 10 | 270.47 |
| 11 | 276.47 |
| 12 | 335.50 |
| 13 | 406.84 |
| 14 | 480.91 |
| 15 | 437.54 |
| 16 | 398.28 |
| 17 | 367.04 |
| 18 | 352.32 |
| 19 | 348.10 |
| 20 | 351.35 |
| 21 | 327.06 |
| 22 | 327.80 |
| 23 | 293.24 |

## Hallazgo horario

Zona más comprimida:
`03:00–06:00 UTC`

Mínimo benchmark:
`05:00 UTC`

Inicio claro de expansión:
`12:00 UTC`

Ventana de máxima actividad:
`13:00–17:00 UTC`

Pico benchmark:
`14:00 UTC`

Clasificación:
`EXTERNAL_BENCHMARK`

---

## Validación Bitstamp 2015–2018

Estudio con 2,096,640 observaciones M1 Bitstamp:

- actividad mínima ~03:00–04:00 UTC
- patrón de trading activity tipo reverse-V
- volumen y realized variance claramente mayores durante horas de Europa y EE.UU.
- weekdays > weekends

Esto confirma la estructura general:

quiet early UTC
→ rising Europe
→ maximum Europe/US overlap

Clasificación:
`VALIDATED_ACTIVITY_PATTERN`

---

## Price discovery

Investigación 2017–2021:

El overlap London + New York domina el proceso de price discovery de Bitcoin USD/EUR.

Clasificación:
`VALIDATED_AS_LITERATURE`

---

# ESTUDIO 3B — SESIONES

## Benchmark reciente

Ventanas UTC fijas y solapadas:

| sesión | UTC | rango medio puntos | % rango diario |
|---|---|---:|---:|
| Asia | 00–09 | 933.48 | 56.1% |
| London | 08–17 | 1,141.08 | 66.6% |
| New York | 13–22 | 1,191.47 | 68.3% |

Hallazgo:

NY es la sesión más ancha en el benchmark.

London y NY concentran más recorrido que Asia.

Clasificación:
`EXTERNAL_BENCHMARK`

No confundir:
mayor rango ≠ mayor retorno positivo.

---

# ESTUDIO 3C — HORA DEL HIGH Y LOW DEL DÍA

## Estado

`BLOCKED_BY_DATA`

Todavía NO tenemos cálculo canónico Bitstamp para:

- P(hour = daily high)
- P(hour = daily low)
- high-before-low
- low-before-high
- P(high in NY)
- P(low in Asia)
- range-completion by hour

No inventar.

Codex debe recalcularlo cuando tenga acceso a 1m/1H.

---

# ESTUDIO 3D — CLASIFICACIÓN DE DÍAS

## Estado

`DESIGN_READY / NOT_YET_EMPIRICALLY_POPULATED`

Clasificaciones recomendadas:

- STRONG_TREND_UP
- TREND_UP
- BALANCED_UP
- RANGE
- BALANCED_DOWN
- TREND_DOWN
- STRONG_TREND_DOWN
- EXPANSION
- COMPRESSION
- REVERSAL_UP
- REVERSAL_DOWN
- TWO_SIDED_EXPANSION

Features:

- close-open
- body/range
- close-location-value
- high/low order
- directional efficiency
- range percentile
- ATR percentile
- number of directional hours

No usar la etiqueta final del día como feature en tiempo real sin versión online.

---

# ESTUDIO 4 — REGÍMENES

## Estado

`EXTERNAL_VALIDATION / REQUIRES_CANONICAL_RECALC`

La literatura reciente confirma:

- BTC presenta volatility regimes persistentes
- HMM y MS-GARCH capturan estados distintos
- macro factors modifican transición de regímenes
- relaciones BTC/macro no son lineales ni constantes

Estudio 2016–2024 con HMM + Bayesian MCMC:
evidencia de regime shifts y macroeconomic influence.

Estudio 2015–2025:
BTC presenta mayor persistencia/asimetría de volatility regimes que SPY.

Clasificación:
`VALIDATED_EXISTENCE_OF_REGIMES`

No usar todavía etiquetas específicas del paper como etiquetas canónicas.

---

# ESTUDIO 5 — DURACIÓN DE REGÍMENES

## Estado

`BLOCKED_BY_CANONICAL_REGIME_LABELS`

Hallazgo general:

BTC volatility regimes son persistentes.

Pero:

No tenemos todavía nuestra tabla:

- median duration
- p90 duration
- hazard
- survival curve
- age percentile

Por tanto:

`NO NUMBERS YET`

Codex debe producirlos después de fijar `regime_online`.

---

# ESTUDIO 6 — TRANSICIONES DE RÉGIMEN

## Estado

`PARTIAL / CONCEPT_VALIDATED`

Literatura de regime switching muestra:

- transiciones dependientes de contexto macro
- volatilidad e incertidumbre global ayudan a explicar cambios de estado
- modelo homogéneo fijo es inferior conceptualmente a non-homogeneous HMM cuando drivers cambian

Aún no tenemos nuestra matriz:

BULL→RANGE
RANGE→BEAR
etc.

Estado:
`BLOCKED_BY_REGIME_LABELS`

---

# ESTUDIO 7 — ATR / VOLATILITY STATE

## Estado

`PARTIAL`

Hallazgos ya robustos:

1. volatility clustering existe
2. escala de volatilidad cambia brutalmente por era
3. thresholds absolutos no son estables

Por tanto:

ATR debe representarse como:

- ATR%
- historical percentile
- recent percentile
- regime-conditional percentile

No basta ATR absoluto.

Clasificación:
`VALIDATED_DESIGN_DECISION`

---

# ESTUDIO 8 — MFE / MAE

## Estado

`PARTIAL_2012`

Cálculo propio 2012 desde cada cierre diario:

### 1D horizon
median MFE ≈ +1.20%
median MAE ≈ -1.74%

### 3D
MFE ≈ +2.77%
MAE ≈ -3.00%

### 5D
MFE ≈ +3.93%
MAE ≈ -3.56%

### 10D
MFE ≈ +6.30%
MAE ≈ -4.24%

10D P90 MFE:
≈ +22.39%

10D P10 MAE:
≈ -20.70%

Interpretación:

La distribución futura es muy amplia.

Estas cifras NO deben usarse como stop/target.

Se deben condicionar por:

- regime
- age
- ATR percentile
- session
- macro

---

# ESTUDIO 9 — VOLUMEN

## Estado

`VALIDATED_NONLINEAR_RELATIONSHIP`

Bitstamp daily 2011–2016:

Un estudio de causality-in-quantiles encontró:

- relación volumen→return no lineal
- volumen puede predecir returns en algunos quantiles
- excepción en ciertos bull/bear regimes
- volumen NO mejoró predicción de volatility en ese estudio

Conclusión:

El volumen no debe tratarse como señal lineal universal.

Clasificación:
`REGIME_SPECIFIC / NONLINEAR`

---

# ESTUDIO 10 — TREASURY YIELDS

## Estado

`EXTERNAL_VALIDATION / NOT_CANONICAL_QUANTIFIED`

Estudio macro 2018–2024:

- USD exchange rate: efecto negativo sobre BTC
- Treasury yields: efecto positivo en la especificación de quantile regression

Esto contradice la regla simplista:

"yields up = BTC down"

Clasificación:
`VALIDATED_REJECTION_OF_SIMPLE_RULE`

Relaciones deben estudiarse por:

- maturity
- regime
- surprise
- curve configuration
- horizon

---

# ESTUDIO 11 — YIELD CURVE

## Estado

`PARTIAL`

Existe evidencia de spillovers dinámicos entre:

- Bitcoin
- nivel
- pendiente
- curvatura de curva US

No hay soporte para una regla unidireccional simple.

Un research benchmark reciente encuentra:

6M-forward BTC return:
- curve steepening: ~36.1%
- flattening: ~24.9%

Spread:
~+11.2pp

Pero es una fuente de research privada, no paper peer-reviewed.

Clasificación:
`HYPOTHESIS / SECOND_ORDER`

Recalcular con FRED y Bitstamp.

---

# ESTUDIO 12 — XLP / XLY

## Estado

`NO_DIRECT_BTC_VALIDATION_FOUND`

XLY/XLP sí tiene valor descriptivo como gauge de risk appetite del equity market.

Pero:

No se encontró evidencia suficientemente robusta para afirmar que XLY/XLP predice BTC.

Por tanto:

`HYPOTHESIS ONLY`

Debe testearse incrementalmente vs:

- SPX
- NDX
- VIX
- yields
- BTC regime

Si no añade information gain:
rechazar.

---

# ESTUDIO 13 — CROSS-ASSET

## Estado

`VALIDATED_DYNAMIC_RELATIONSHIP`

CME analysis 2014–2025:

BTC correlation con SPX/NDX cambia radicalmente por era.

### Correlation BTC-SPX / BTC-NDX

2014–2016:
aprox 0

2017–2019:
aprox 0

2020–2022:
~0.40 / 0.42

2023–2025:
~0.30 / 0.30

Early Apr 2025 rolling:
~0.48

## Stress behavior

Correlación aumenta frecuentemente durante stress:

COVID:
~0.56

2021–2022 drawdown:
~0.69

2025 drawdown:
~0.48

Hallazgo:

BTC se volvió más equity-like post-2020.

Clasificación:
`VALIDATED / TIME_VARYING`

---

# ESTUDIO 14 — LEAD/LAG

## Estado

`PARTIAL`

Alta frecuencia:

- intraday predictability hasta ~6H documentada
- daily predictability mucho más débil
- relationships cambian con el tiempo

Macro/event:

Bitcoin responde a FOMC/CPI principalmente en era post-2020.

Conclusión:

lead/lag debe ser:

- horizon-specific
- era-specific
- event-aware

No usar correlation contemporánea como sustituto.

---

# ESTUDIO 15 — CORRELACIONES DINÁMICAS

## Estado

`VALIDATED`

Correlación BTC-equities no es estacionaria.

Evidencia:

pre-2020 ≈ zero

post-2020 positive

stress periods:
correlation tiende a subir

Estudios 2016–2025 confirman además que la relación puede:

- debilitarse
- invertirse
- fortalecerse

según:
- COVID
- FTX
- ETF approval era

Clasificación:
`VALIDATED_TIME_VARYING_CORRELATION`

---

# ESTUDIO 16 — GEX / OPTIONS

## Estado

`STRONG_EXTERNAL_VALIDATION`

Paper 2026 sobre Deribit:

Bitcoin presenta return reversals intradía alrededor de expiración de opciones.

Efecto:

- más fuerte con ATM open interest elevado
- más fuerte cuando cumulative gamma exposure es negativo
- mayor actividad en futures y spot alrededor de expiry
- consistente con dealer hedging bajo short gamma

Clasificación:
`VALIDATED_OPTIONS_MICROSTRUCTURE_EFFECT`

Otro paper 2025:

Aggregate Gamma Inventory (AGI) afecta option-market illiquidity.

Una caída de 1 desviación estándar en AGI:

- aumenta spreads OTM calls ~0.12%
- aumenta spreads OTM puts ~0.19%

Conclusión:

GEX/Gamma inventory sí merece estar en la memoria del activo.

## Regla crítica

No reconstruir GEX histórico desde snapshot actual.

---

# ESTUDIO 17 — EVENTOS MACRO

## Estado

`VALIDATED`

## FOMC 2021–2026

41 scheduled FOMC statements.

Bitcoin:

mean absolute hourly return:

pre-statement:
~0.66%

announcement hour:
~1.25%

increment:
~+0.59 percentage points

p:
<0.001

USD trading volume:
~2.54x

Hallazgo:

FOMC produce un shock de volatility/volume estadísticamente fuerte.

Clasificación:
`VALIDATED_EVENT_RISK`

---

## Monetary policy sensitivity changed over time

Investigación:

Bitcoin históricamente no respondió de manera sistemática a monetary policy news.

Post-2020:

respuesta aumenta y pasa a parecerse más a risk assets.

También CPI surprises generan mayor sensibilidad post-2020.

Conclusión:

macro sensitivity es una propiedad cambiante, no constante.

Clasificación:
`VALIDATED_TIME_VARIATION`

---

# ESTUDIO 18 — HISTORICAL ANALOGS

## Estado

`METHODOLOGY_READY / NOT_POPULATED`

No hay todavía un dataset canónico de vecinos históricos construido.

Debe usar:

- regime
- regime age
- ATR percentile
- RV percentile
- volume percentile
- session
- time
- yields
- curve
- SPX
- DXY
- VIX
- GEX
- event risk

Mostrar siempre:

- N
- distance
- dates
- forward distribution
- MFE
- MAE
- tail risk

No concluir si N pequeño.

---

# ESTUDIO 19 — MASTER MATRIX

## Estado

`SCHEMA_READY / NOT_BUILT`

Campos recomendados:

timestamp
timeframe
price
return
regime
regime_age
session
hour
weekday
month
ATR
ATR_percentile
RV
RV_percentile
volume
volume_percentile
SPX
NDX
DXY
VIX
XLP
XLY
XLY_XLP
US2Y
US5Y
US10Y
US30Y
curve_regime
GEX
gamma_flip
call_wall
put_wall
event_risk
data_quality_flag

Targets separados:
1H
4H
1D
3D
1W
MFE
MAE

---

# ESTUDIO 20 — INTERACCIONES

## Estado

`DESIGN_VALIDATED / NOT_COMPUTED`

Hallazgo importante de literatura:

relaciones univariadas simples fallan con frecuencia.

Ejemplos:

- volume predictivity cambia por quantile y regime
- equity correlation cambia por stress regime
- macro sensitivity cambia post-2020
- GEX effect depende de sign/inventory/expiry

Conclusión:

el sistema debe priorizar conditional interactions.

Ejemplo:

P(BTC up |
regime,
age,
ATR bucket,
session,
yield regime,
VIX,
options state)

y comparar contra baseline mediante ablation.

---

# ESTUDIO 21 — ESTABILIDAD TEMPORAL

## Estado

`VALIDATED_AS_CORE_REQUIREMENT`

Varias relaciones demostraron inestabilidad temporal:

### autocorrelation
2012:
fuerte negativa lag1

2013–2022:
casi cero daily

### BTC-equity correlation
pre-2020:
~0

post-2020:
positiva

### macro sensitivity
pre-2020:
débil

post-2020:
mayor

### intraday structure
actividad se ha desplazado crecientemente hacia US market clock

Conclusión:

Ningún hallazgo debe guardarse sin `era stability`.

Clasificación:
`VALIDATED`

---

# ESTUDIO 22 — ROBUSTEZ

## Estado

`MANDATORY`

Todo hallazgo que Codex promueva debe guardar:

- N
- effect size
- CI
- p raw
- p adjusted
- OOS
- recent effect
- temporal stability

Métodos:

- block bootstrap
- walk-forward
- expanding window
- permutation
- FDR correction

No usar IID bootstrap cuando dependencia temporal sea fuerte.

---

# ESTUDIO 23 — MEMORIA DEL ACTIVO

## Estado

`READY_TO_POPULATE`

Jerarquía:

/asset_memory/BTC/
    PRICE_BEHAVIOR/
    REGIMES/
    SEASONALITY/
    SESSIONS/
    VOLATILITY/
    VOLUME/
    MACRO/
    BONDS/
    CROSS_ASSET/
    OPTIONS/
    EVENTS/
    HISTORICAL_ANALOGS/
    VALIDATED_RELATIONSHIPS/
    REJECTED_HYPOTHESES/

---

# VALIDATED RELATIONSHIPS — CURRENT LIST

## BTC_VAL_001 — Fat tails

Statement:
BTC returns are strongly non-normal and heavy-tailed.

Status:
`VALIDATED`

Evidence:
Bitstamp early sample + long-sample external Bitstamp research.

---

## BTC_VAL_002 — Volatility clustering

Statement:
Large absolute returns tend to cluster.

Status:
`VALIDATED`

Evidence:
2012 ACF(|return|) strong positive + broader literature.

---

## BTC_VAL_003 — Raw return autocorrelation unstable

Statement:
Directional autocorrelation is not structurally stable across eras/timeframes.

Status:
`VALIDATED_AS_UNSTABLE`

---

## BTC_VAL_004 — Intraday activity clock

Statement:
Bitcoin activity/volatility is lowest early UTC and increases substantially through European/US hours.

Status:
`VALIDATED`

---

## BTC_VAL_005 — London/NY overlap

Statement:
London–New York overlap is a major price-discovery/activity window.

Status:
`VALIDATED`

---

## BTC_VAL_006 — Weekday/weekend activity difference

Statement:
Volume and volatility are materially higher weekdays than weekends.

Status:
`VALIDATED`

---

## BTC_VAL_007 — Equity integration post-2020

Statement:
BTC became significantly more positively correlated with SPX/NDX after 2020.

Status:
`VALIDATED`

---

## BTC_VAL_008 — Stress correlation

Statement:
BTC-equity correlation frequently rises during broad risk stress.

Status:
`VALIDATED`

---

## BTC_VAL_009 — FOMC volatility shock

Statement:
Scheduled FOMC statements cause large, statistically significant increases in BTC absolute returns and trading volume.

Status:
`VALIDATED`

---

## BTC_VAL_010 — Macro sensitivity changed

Statement:
BTC became more sensitive to monetary-policy/inflation news post-2020.

Status:
`VALIDATED`

---

## BTC_VAL_011 — Options gamma matters

Statement:
Option expiry effects and negative dealer gamma states can materially affect intraday BTC price formation.

Status:
`VALIDATED_EXTERNAL`

---

## BTC_VAL_012 — Volume relation nonlinear

Statement:
Volume-return predictivity is nonlinear, quantile-specific and regime-dependent.

Status:
`VALIDATED_EXTERNAL`

---

# HYPOTHESES TO TEST

## BTC_HYP_001
October has positive seasonal edge.

Status:
`HYPOTHESIS`

Reason:
small number of independent yearly observations.

---

## BTC_HYP_002
September is structurally weak.

Status:
`HYPOTHESIS`

---

## BTC_HYP_003
XLY/XLP adds incremental predictive information for BTC.

Status:
`UNTESTED`

---

## BTC_HYP_004
Yield-curve steepening is bullish for BTC.

Status:
`HYPOTHESIS`

---

## BTC_HYP_005
14:00 UTC is the highest-probability hour for daily high or low.

Status:
`NOT SUPPORTED`

Important:
14:00 UTC has highest average RANGE in recent benchmark.

That does NOT imply it is most common daily high/low time.

Need canonical test.

---

# REJECTED / DO NOT ASSUME

## BTC_REJ_001
"Yields up means BTC down."

Rejected as universal rule.

Evidence:
macro quantile research finds positive yield effect in some samples.

---

## BTC_REJ_002
"BTC is permanently uncorrelated to equities."

Rejected.

Post-2020 positive integration is clear.

---

## BTC_REJ_003
"One hourly pattern works across all eras."

Rejected.

Intraday center of gravity changes over time.

---

## BTC_REJ_004
"High volume always predicts high future volatility."

Rejected as universal claim.

Bitstamp quantile study found return information in some states but not volatility predictivity.

---

# MOST IMPORTANT OPEN WORK

These items MUST be recalculated from the canonical Bitstamp 1m/1H before full production use:

1. hour-of-daily-high distribution
2. hour-of-daily-low distribution
3. high-before-low / low-before-high
4. range-completion-by-hour
5. Asia→London transition matrix
6. London→NY transition matrix
7. exact daily classification frequencies
8. online regime labels
9. regime duration/survival/hazard
10. regime transition matrix
11. ATR state conditional distributions
12. MFE/MAE full-history
13. XLY/XLP incremental value
14. full FRED yield matrix
15. exact lead/lag matrix
16. rolling correlations on our own canonical panel
17. historical options/GEX panel
18. historical analog database

---

# SOURCES / REFERENCES

## Canonical data
https://github.com/alessiostomeo/btc-cycle-data

https://github.com/ff137/bitstamp-btcusd-minute-data

## Intraday Bitstamp
Wang, Liu, Hsu.
Time-of-day periodicities of trading volume and volatility in Bitcoin exchange.
Finance Research Letters.
https://doi.org/10.1016/j.frl.2019.07.016

Catania & Sandholdt.
Bitcoin at High Frequency.
Journal of Risk and Financial Management.
https://www.mdpi.com/1911-8074/12/1/36

Su, Wang, Yuan.
The intraday dynamics and intraday price discovery of bitcoin.
Research in International Business and Finance.
https://doi.org/10.1016/j.ribaf.2022.101625

## Volume
Balcilar et al.
Can volume predict Bitcoin returns and volatility?
Economic Modelling.
https://doi.org/10.1016/j.econmod.2017.03.019

## Macro
Monetary policy and Bitcoin.
Journal of International Money and Finance.
https://www.sciencedirect.com/science/article/pii/S0261560623000815

Analysis of the impact of macroeconomic factors on cryptocurrency returns.
International Review of Economics & Finance.
https://doi.org/10.1016/j.iref.2024.103757

## Regimes
Bitcoin Price Regime Shifts: Bayesian MCMC and Hidden Markov Model Analysis.
Mathematics 2025.
https://doi.org/10.3390/math13101577

## Cross-asset
CME Economics Research.
Why is Bitcoin Moving in Tandem with Equities?
https://www.cmegroup.com/insights/economic-research/2025/why-is-bitcoin-moving-in-tandem-with-equities.html

## FOMC
Scheduled FOMC statements and intraday macro event risk in cryptocurrency markets.
Finance Research Letters 2026.
https://www.sciencedirect.com/science/article/pii/S1544612326006021

## Options
Bitcoin option expiration, gamma exposure, and intraday price reversals.
Finance Research Letters 2026.
https://www.sciencedirect.com/science/article/pii/S1544612326008688

Aggregate illiquidity and crypto option returns.
Finance Research Letters 2025.
https://www.sciencedirect.com/science/article/pii/S1544612325012619

## Benchmark intraday recent
EV Trading Labs BTCUSD stats.
https://evtradelabs.com/stats/BTCUSD

---

# FINAL MEMORY PRINCIPLE

The strongest conclusion of the research so far is:

**BTC does not have one fixed statistical personality.**

Some properties are persistent:
- fat tails
- volatility clustering
- intraday activity concentration
- event-driven volatility

Other properties vary heavily by era:
- raw return autocorrelation
- equity correlation
- macro sensitivity
- session dominance
- magnitude of ranges

Therefore every future prediction engine must condition on:

- timeframe
- era
- regime
- volatility state
- session
- macro context
- event risk
- options state

and report:

- N
- historical distribution
- OOS validation
- temporal stability

before assigning confidence.

