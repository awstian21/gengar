# Errores por trade: HMA long/short de régimen

Fecha: 2026-10-08. Alcance: trades simulados de BTCUSDT proxy; no son órdenes
reales de Polymarket.

El ledger completo se genera en `research/hma_trade_error_ledger.csv`. Clasifica
2,563 operaciones del modelo HMA 4h/1h, RR 1.5, horizonte 6h y coste 0.13%.

## Errores principales

### 1. Longs en `trend_up` no tienen movimiento suficiente

En el test, 187 de los 245 longs entran en `trend_up`. Su EV bruto es -0.005%
y neto -0.135%. No existe movimiento direccional que pagar: el problema no es
sólo la comisión. `expansion_up` tampoco paga en test (EV neto -0.123%).

**Corrección a validar:** el libro long queda bloqueado hasta hallar una fuente
adicional de edge; no se arregla subiendo el RR ni ensanchando el stop.

### 2. El short genérico mezcla estados incompatibles

`trend_down` en test tuvo EV bruto +0.119%, pero neto -0.011%; la señal casi
cubre coste, pero no llega. En cambio `expansion_down` tuvo EV neto +0.139% en train y +0.195% en test, pero -0.191% en validación con sólo
16 casos. Es prometedor, no validado.

**Corrección a validar:** tratar `short_expansion_down` como estrategia aparte;
exigir un confirmador de microestructura y ampliar su muestra antes de paper.
No mezclarlo con `trend_down`.

### 3. `hazard` destruye shorts

Los shorts en `hazard` promedian -0.629% neto en train y -0.689% en validación.
En alta volatilidad, el HMA llega tarde y el stop absorbe el movimiento.

**Corrección inmediata de investigación:** `hazard` es veto duro para cualquier
estrategia direccional, incluso cuando la tendencia parece clara.

### 4. Stops y entradas tempranas

En el test short hubo 87 stops, 87 targets y 67 salidas temporales sin
continuación. Los stops pierden -1.022% neto medio; los targets ganan +1.195%.
El balance es frágil porque muchas entradas no desarrollan movimiento después
del pullback.

**Corrección a validar:** no mover el stop después de ver estos resultados.
Exigir antes de entrar: reanudación de flujo agresor, imbalance top-10 a favor
en tres snapshots, spread dentro de su percentil causal y nueva ruptura del
mínimo/máximo de la vela de pullback.

### 5. Turnover que no paga

En test, 13 shorts y 8 longs lograron retorno bruto positivo pero menor que el
coste. Son pérdidas `cost_dominated`.

**Corrección a validar:** bloquear forecast/señal cuyo movimiento esperado no
supere dos veces el coste ejecutable, o probar entrada maker sólo si el libro
da probabilidad de fill suficiente.

## Próxima hipótesis falsable

`short_expansion_down_v1` sólo puede evaluarse si:

1. router = `expansion_down`, nunca `hazard`;
2. ruptura de continuación después del pullback;
3. imbalance, flujo agresor y spread confirman la venta;
4. coste/fill estimado deja EV esperado mayor a 2× coste.

No se activa ni se lleva a paper hasta contar con muestra nativa y superar
train, validación y test de forma independiente.
