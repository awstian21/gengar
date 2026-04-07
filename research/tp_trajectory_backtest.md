# Profit-Taking Trajectory Backtest — Polymarket
**Fecha:** 2026-04-06
**Dataset:** 500 archivos muestreados de 40,454 (~1/81), 5M trades
**Tokens con trayectoria valida:** 63,107 | **Con outcome (YES/NO):** 20,266

---

## Resumen ejecutivo

**Conclusion principal: Hold hasta expiracion es la estrategia dominante en Polymarket.**

El TP indiscriminado destruye EV porque el mercado de prediccion tiene una propiedad critica:
**los tokens que suben a 0.80+ tienen una tasa de resolucion YES del 96.1%** — no del 50-80% que intuitivamente esperariamos. El "colapso" desde precio alto es raro: solo 3.9% de los tokens que tocaron 0.80 terminaron en NO.

Sin embargo, hay **excepciones condicionales** donde el TP tiene EV positivo, y el analisis revela las condiciones exactas.

---

## 1. Tabla de escenarios de trayectoria

*Datos: todos los tokens (YES + NO + OPEN), muestra de 5M trades*

| Escenario | N tokens | YES% | NO% | OPEN% |
|-----------|----------|------|-----|-------|
| entry<0.20, peak>0.65 | 572 | 28.1% | 12.1% | 59.8% |
| entry<0.20, peak>0.70 | 500 | 32.2% | 10.6% | 57.2% |
| entry<0.20, peak>0.75 | 446 | 36.1% | 8.7% | 55.2% |
| entry<0.20, peak>0.80 | 391 | 41.2% | 7.7% | 51.2% |
| entry<0.20, peak>0.85 | 341 | 47.2% | 6.7% | 46.0% |
| entry<0.20, peak>0.90 | 269 | 59.9% | 4.5% | 35.7% |
| entry<0.30, peak>0.65 | 1,091 | 32.1% | 9.6% | 58.3% |
| entry<0.30, peak>0.70 | 942 | 37.2% | 8.3% | 54.6% |
| entry<0.30, peak>0.75 | 835 | 41.9% | 6.7% | 51.4% |
| entry<0.30, peak>0.80 | 731 | 47.9% | 5.6% | 46.5% |
| entry<0.30, peak>0.85 | 637 | 54.9% | 4.6% | 40.5% |
| entry<0.30, peak>0.90 | 512 | 68.4% | 3.3% | 28.3% |
| entry<0.40, peak>0.75 | 1,455 | 41.0% | 5.9% | 53.1% |
| entry<0.40, peak>0.80 | 1,254 | 47.5% | 4.7% | 47.8% |
| entry<0.40, peak>0.85 | 1,074 | 55.5% | 3.8% | 40.7% |
| entry<0.40, peak>0.90 | 879 | 67.8% | 3.0% | 29.2% |
| entry<0.50, peak>0.75 | 2,440 | 39.2% | 4.8% | 56.0% |
| entry<0.50, peak>0.80 | 2,092 | 45.7% | 3.8% | 50.5% |
| entry<0.50, peak>0.85 | 1,774 | 53.9% | 3.0% | 43.1% |
| entry<0.50, peak>0.90 | 1,411 | 67.8% | 2.3% | 29.9% |

**Observacion clave:** Conforme el peak es mas alto, el NO% cae drasticamente. Un token que llega a 0.90 habiendo entrado abajo de 0.30 tiene un NO% de solo 3.3% — el mercado esta "resolviendo" a medida que el precio sube.

---

## 2. Tabla de estrategias TP — todos los tokens con outcome

*N = 20,266 tokens con resolucion YES o NO*

| Estrategia | TP% | EV medio | EV mediana | Win% | Delta vs Hold |
|------------|-----|----------|------------|------|---------------|
| **hold_to_expiry** | 0.0% | **+0.0021** | 0.0000 | 45.7% | baseline |
| tp_75 (exit@0.75) | 51.5% | -0.0903 | -0.0900 | 18.9% | **-0.0924** |
| tp_80 (exit@0.80) | 50.8% | -0.0701 | -0.0720 | 20.7% | -0.0722 |
| tp_85 (exit@0.85) | 50.3% | -0.0491 | -0.0521 | 23.2% | -0.0512 |
| tp_90 (exit@0.90) | 49.7% | -0.0285 | -0.0330 | 27.0% | -0.0306 |
| **tp_3x** (multiple 3x) | 6.7% | **+0.0089** | 0.0000 | 49.1% | **+0.0068** |
| tp_5x (multiple 5x) | 3.0% | +0.0073 | 0.0000 | 47.4% | +0.0052 |
| tp_7x (multiple 7x) | 2.0% | +0.0062 | 0.0000 | 46.8% | +0.0041 |
| tp_rr_0.5 (p>0.667) | 52.7% | -0.0113 | 0.0000 | 24.9% | -0.0134 |
| tp_rr_0.3 (p>0.769) | 51.2% | -0.0096 | 0.0000 | 26.8% | -0.0117 |
| tp_rr_0.25 (p>0.80) | 50.8% | -0.0089 | 0.0000 | 27.5% | -0.0110 |
| tp_smart: entry<0.20, exit@0.75 | 1.0% | +0.0018 | 0.0000 | 45.9% | -0.0003 |
| tp_smart: entry<0.30, exit@0.80 | 1.9% | +0.0006 | 0.0000 | 45.9% | -0.0015 |
| tp_smart: entry<0.40, exit@0.85 | 3.2% | +0.0001 | 0.0000 | 45.9% | -0.0020 |
| tp_smart: entry<0.50, exit@0.85 | 5.0% | -0.0017 | 0.0000 | 46.0% | -0.0038 |

**Ganador sorprendente: tp_3x** — salir cuando el precio es 3x el precio de entrada supera al hold por +0.0068 EV, con solo 6.7% de activation rate. Es la unica estrategia de TP absoluta que supera el hold.

**Perdedores claros:** Las estrategias de precio absoluto (tp_75, tp_80, tp_85) destruyen EV masivamente. TP@0.75 pierde -0.0903 por share vs hold. Esto es porque activan en el 50% de los trades, incluyendo muchos que iban a resolver YES@1.00.

---

## 3. Analisis de casos criticos (Paso 7)

### Caso A: Entry < 0.30, peak > 0.75, COLAPSO (NO)
**N = 56 tokens** (el escenario que queremos evitar)

- Entrada media: 0.144 | Peak medio: 0.861
- EV si hold: **-0.1255** (perdida neta)
- 75% de estos tokens llegaron a >= 0.80
- Si hubieran hecho TP@0.80: habrian ganado +0.6578 en promedio

Este es el escenario del "worst nightmare": entras barato, el precio explota, y luego colapsa a 0.

### Caso B: Entry < 0.30, peak > 0.75, RESOLUCION YES
**N = 350 tokens** (6.25x mas frecuente que el Caso A)

- Entrada media: 0.186
- EV si hold: **+0.7936** (ganancia masiva)
- 100% de estos tokens llegaron a >= 0.80
- Si hubieran hecho TP@0.80: solo +0.6142 (habrian dejado 17.9% de ganancia en la mesa)

**Ratio Caso B / Caso A = 350 / 56 = 6.25:1**

### Ratio global: tokens que tocaron 0.80

| Outcome | N | % |
|---------|---|---|
| Resolvieron YES | 9,895 | **96.1%** |
| Colapsaron (NO) | 397 | **3.9%** |
| Total que tocaron 0.80 | 10,292 | 100% |

---

## 4. Analisis de EV — matematica del TP@0.80

Para tokens con entry<0.30 que llegaron a 0.80+:

**Con TP@0.80:**
- 96.1% YES: ganas 0.80 - entry (vs 1.00 - entry si holds)
- 3.9% NO: ganas 0.80 - entry (vs 0.00 - entry si holds, i.e. pierdes)

**Sin TP@0.80 (hold):**
- 96.1% YES: ganas 1.00 - entry
- 3.9% NO: ganas 0.00 - entry = pierdes

Calculo EV con entry = 0.15 (tipico de Caso A/B):

```
EV_TP   = 1.000 * (0.80 - 0.15) = +0.650
EV_Hold = 0.961 * (1.00 - 0.15) + 0.039 * (0.00 - 0.15)
        = 0.961 * 0.85 + 0.039 * (-0.15)
        = 0.8169 - 0.0059
        = +0.8110
Delta   = 0.650 - 0.811 = -0.161 (HOLD GANA)
```

El TP@0.80 pierde 16.1 centavos por share frente a hold, porque el 96.1% de resolucion YES es demasiado alto.

**Para que TP tenga EV positivo, necesitariamos que NO% > umbral:**

```
EV_TP > EV_Hold
0.80 - entry > p_YES*(1.00 - entry) + p_NO*(0.00 - entry)
0.80 - entry > p_YES*(1.00 - entry) - p_NO*entry
```

Con entry = 0.15 y precio_tp = 0.80:
```
0.65 > (1 - p_NO)*0.85 - p_NO*0.15
0.65 > 0.85 - 0.85*p_NO - 0.15*p_NO
0.65 > 0.85 - p_NO
p_NO > 0.20
```

**El NO% necesitaria ser > 20% para que TP@0.80 tenga EV positivo. El observado es 3.9%.**

---

## 5. Umbral optimo de TP por bucket de entrada

*Todos los EV son medias sobre tokens con outcome YES/NO*

| Bucket entrada | N | TP@0.60 | TP@0.70 | TP@0.80 | TP@0.90 | Hold | Optimo |
|----------------|---|---------|---------|---------|---------|------|--------|
| [0.00, 0.20) | 7,686 | -0.0168 | -0.0171 | -0.0170 | -0.0166 | -0.0164 | **Hold** (o TP@0.95) |
| [0.20, 0.30) | 1,013 | -0.0791 | -0.0756 | -0.0660 | -0.0515 | -0.0410 | **Hold** |
| [0.30, 0.40) | 835 | -0.0932 | -0.0853 | -0.0756 | -0.0535 | -0.0397 | **Hold** |
| [0.40, 0.50) | 850 | -0.1051 | -0.0962 | -0.0753 | -0.0438 | -0.0177 | **Hold** |

**En todos los buckets de entrada, HOLD domina sobre cualquier TP por precio absoluto.**

La tendencia es clara: cuanto mas bajo es el TP threshold, mas dano hace. Y conforme el TP se acerca a 1.0, converge al hold.

---

## 6. Estrategia optima por categoria

La API de Gamma retorno datos clasificados para solo 50 tokens de la muestra, con distribucion insuficiente para comparacion categorica robusta (sports=16, crypto=14, politics=3). Sin embargo, el analisis de los 20,252 tokens "unknown" replica los hallazgos globales:

| Categoria | N (entry<0.40 que tocaron 0.80+) | YES% | NO% | EV Hold | EV TP@0.80 | Mejor estrategia |
|-----------|----------------------------------|------|-----|---------|------------|------------------|
| unknown (todos) | 654 | 91.0% | 9.0% | +0.6448 | +0.5522 | **Hold** (tp_3x segunda opcion) |

**Con solo 9% NO rate en tokens que tocaron 0.80+, el TP destruye EV incluso en la categoria "unknown".**

Para una comparacion categorica robusta se necesitaria un bulk lookup de Gamma API o una clasificacion por heuristicos del token_id con mas datos. La hipotesis de que sports tiene mayor colapso que politics NO se puede confirmar con la muestra API actual.

---

## 7. La excepcion: cuando TP SI tiene EV positivo

### Estrategia tp_3x (unica ganadora vs hold)

- **Activation rate:** 6.7% de los trades
- **EV:** +0.0089 vs hold +0.0021 = **Delta +0.0068**
- **Logica:** sale cuando el precio es 3x el de entrada (ej: entro a 0.10, sale a 0.30)

Esta estrategia funciona porque sale ANTES de que el precio llegue a niveles altos donde la dispersion entre YES y NO se comprime. Sale en rangos medios donde todavia hay asimetria informacional.

### Condicion de TP con EV positivo (hallazgo critico)

El TP tiene EV positivo SOLO cuando la tasa de colapso desde el precio de TP supera el umbral matematico. Para precio_tp = P y entry = E:

```
p_NO_requerido > (P - E) / (1 - E)
```

Ejemplos:
- entry=0.10, tp=0.80: p_NO > (0.80-0.10)/(1-0.10) = **77.8%** — imposible
- entry=0.10, tp=0.50: p_NO > (0.50-0.10)/(1-0.10) = **44.4%** — posible en ciertos mercados
- entry=0.30, tp=0.80: p_NO > (0.80-0.30)/(1-0.30) = **71.4%** — imposible con datos actuales
- entry=0.30, tp=0.65: p_NO > (0.65-0.30)/(1-0.30) = **50.0%** — posible en mercados inciertos

**El observado en Polymarket es ~3.9-9% NO rate para tokens que llegan a 0.80. Ninguna de las estrategias absolutas alcanza el umbral minimo.**

---

## 8. Casos de interes adicionales — Paso 9 (Escenario del problema original)

Calculos para el problema planteado: entry=0.10, precio actual=0.80, max posible=1.00

```
Upside: +$0.20 (25% sobre precio actual)
Downside: -$0.80 (100% del valor actual)
Risk/Reward ratio actual: 4:1 contra el holder

Pero la pregunta correcta es: ¿con que probabilidad colapsa?

P(colapso desde 0.80) = 3.9% (dato observado)
P(YES desde 0.80) = 96.1%

EV_hold  = 0.961 * (+0.90) + 0.039 * (-0.10) = 0.865 - 0.004 = +0.861 (desde entry 0.10)
EV_TP80  = 1.000 * (+0.70) = +0.700 (desde entry 0.10)

Hold GANA por +0.161 por share.
```

El Risk/Reward de 4:1 es engañoso porque ignora la probabilidad real de cada escenario.

---

## 9. Analisis de escenarios de trayectoria — insights clave

### Patron 1: El precio alto predice YES con alta confianza

Cuanto mas alto llega el precio, mas probable es YES. Un token que llega a 0.90+ habiendo entrado debajo de 0.30 tiene un NO% de solo 3.3% (sobre outcomes conocidos). Este es el efecto de "precio como signal": el mercado ya incorporo toda la informacion.

### Patron 2: La mayoria de posiciones NO tienen outcome resuelto

67.9% de los tokens en la muestra son OPEN. Esto significa que el analisis se basa en el 32.1% que ya resolvio. Los tokens que quedan abiertos probablemente sean mercados de largo plazo donde la dinamica de precios es diferente.

### Patron 3: Entry bajo NO implica mas riesgo de colapso a precio alto

El NO% disminuye cuando el peak aumenta, independientemente del nivel de entrada. Esto sugiere que una vez que el precio supera 0.80-0.85, el mercado ha convergido y el riesgo de colapso es minimal.

---

## 10. Recomendacion de implementacion

### Estrategia principal: NO hacer TP por precio absoluto

```python
# PSEUDOCODE para _monitor_positions()
def should_take_profit(position) -> bool:
    """
    RESULTADO DEL BACKTEST: TP por precio absoluto (>0.80) DESTRUYE EV.
    El 96.1% de tokens que llegaron a 0.80+ resolvieron YES.

    REGLA PRINCIPAL: NO hacer TP automatico por precio.
    """
    return False
```

### Excepcion 1: TP por multiplo de retorno (tp_3x tiene EV positivo)

```python
def should_take_profit_3x(position) -> bool:
    """
    La unica estrategia con EV positivo vs hold: salir cuando el precio
    es >= 3x el precio de entrada.

    Activation rate: 6.7% de posiciones
    Delta EV vs hold: +0.0068 por share

    Logica: sale en zona media (ej: entry 0.10 -> sale a 0.30) antes
    de que el precio converja y se comprima la asimetria informacional.
    """
    current_price = position.current_price
    entry_price = position.entry_price

    if entry_price <= 0 or current_price is None:
        return False

    multiple = current_price / entry_price
    return multiple >= 3.0
```

### Excepcion 2: TP basado en analisis categorico (requiere mas datos)

```python
def should_take_profit_category_aware(position, category: str) -> bool:
    """
    Si en futuro se confirma que ciertas categorias (ej: sports intraday)
    tienen NO rate > 20% desde precio 0.80, implementar TP categorico.

    Umbral teorico: NO rate > (tp_price - entry) / (1 - entry)

    Con datos actuales: NO rate observado (3.9-9%) << umbral necesario (>50%)
    Por tanto, NO activar para ninguna categoria actualmente.
    """
    # Umbrales teoricos por categoria (requieren validacion con mas datos)
    CATEGORY_TP_CONFIG = {
        'sports_live': {'max_rr_threshold': 0.20},  # hipotetico: mercados live con volatilidad
        # otros: None (no TP)
    }
    config = CATEGORY_TP_CONFIG.get(category)
    if config is None:
        return False

    current_price = position.current_price
    if current_price <= 0:
        return False

    rr_ratio = (1 - current_price) / current_price  # upside/downside
    return rr_ratio < config['max_rr_threshold']
```

### Implementacion completa sugerida para `_monitor_positions()`

```python
def _monitor_positions(self):
    for position in self.open_positions:
        # 1. TP por multiplo (unica estrategia con EV+)
        if position.entry_price > 0:
            multiple = position.current_price / position.entry_price
            if multiple >= 3.0:
                self._close_position(
                    position,
                    reason=f"TP 3x multiple ({multiple:.1f}x)",
                    partial=False
                )
                continue

        # 2. Stop-loss normal (no cambia con este analisis)
        # ... logica existente ...

        # 3. NO hacer TP por precio absoluto (>0.80, >0.85, etc.)
        # El backtest muestra que DESTRUYE EV.

        # 4. Para categorias con alta volatilidad intraday (futuro):
        # if position.category == 'sports_live' and position.current_price > 0.80:
        #     self._close_position(position, reason="TP sports high-price")
```

---

## 11. Conclusion final

| Pregunta | Respuesta |
|----------|-----------|
| ¿TP@0.80 tiene EV positivo en general? | **NO** — pierde -0.0722 vs hold |
| ¿TP por precio absoluto alguna vez gana? | **NO** — todos los niveles testados pierden |
| ¿Hay alguna estrategia de TP con EV+? | **SI** — tp_3x (salir cuando precio = 3x entry) |
| ¿Cuanto colapsan los tokens que tocan 0.80? | **Solo 3.9%** — mucho menos de lo intuitivo |
| ¿Para sports tiene mas colapso? | **Sin datos suficientes** — API solo clasifico 16 tokens sports |
| ¿El RR de 4:1 justifica TP? | **NO** — el RR ignora la probabilidad real (96.1% YES) |
| Umbral minimo de NO% para TP con EV+@0.80 | **>78%** (con entry=0.10) — imposible en datos observados |

**Recomendacion final:** Mantener posiciones hasta expiracion o usar tp_3x como unica regla de salida automatica. Evitar cualquier TP basado en precio absoluto.

---

*Script: D:/claude/polybot/research/tp_trajectory_backtest.py*
*Datos: 5M trades, 500 archivos, 63,107 tokens con trayectoria, 20,266 con outcome*
