# HMA por régimen: long-only y short-only separados

Fecha: 2026-10-08. Estado: arquitectura confirmada; hipótesis actual rechazada.

La prueba separó las dos direcciones en vez de invertir la misma señal:

- **Régimen 4h:** HMA(55), precio respecto a HMA y pendiente de cuatro velas.
- **Timing 1h:** pullback y reclaim de HMA(55), sólo en la dirección del
  régimen 4h.
- **Riesgo:** stop 1.25 ATR; RR 1.5/2.0; salida máxima 6/12h.
- **Datos:** BTCUSDT 15m reagrupado, 2017-08 a 2026-10, coste 0.13%, con
  train 60%, validación 20% y test final 20%.

## Resultado representativo

| Dirección | Mejor lectura reciente | Por qué no se promueve |
| --- | --- | --- |
| Long-only | Ninguna variante positiva; PF test máximo 0.756 | Pierde en train, validación y test. |
| Short-only | RR 1.5, 6h: PF test 1.054, EV +0.023%, n=254 | Train y validación negativos; no es estable. |

El resultado reciente del short es interesante como **hipótesis de régimen
bajista**, pero no prueba edge porque fue negativo antes. Se mantiene como
shadow candidate, no paper/live.

## Decisión

La arquitectura futura conserva dos libros independientes:

1. `long_trend`: sólo en régimen expansionista alcista;
2. `short_trend`: sólo en régimen bajista, con reglas y RR propios;
3. `range`: independiente y sólo si datos de libro muestran reversión
   ejecutable.

La promoción requiere resultados positivos de cada libro en train, validación
y test, además de fills/spread/depth nativos. No se compensan pérdidas de un
lado con ganancias del otro para declarar una estrategia apta.
