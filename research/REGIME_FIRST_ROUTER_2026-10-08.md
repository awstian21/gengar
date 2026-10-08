# Router de régimen antes de estrategia

Fecha: 2026-10-08. Estado: implementado para investigación; ninguna estrategia aprobada.

El router se evalúa antes de cualquier estrategia:

```text
vela cerrada → régimen 4h/1h → hazard gate → estrategia permitida → entrada → sizing
```

## Definición causal

- HMA(55) en 4h: precio y pendiente para tendencia de contexto.
- HMA(55) en 1h: pendiente para confirmar dirección.
- Eficiencia de recorrido de 12h: distingue `trend` de `expansion`.
- Volatilidad realizada frente al percentil 95 causal de 30 días: `hazard`;
  bloquea operaciones.
- La prueba mide retorno de las seis horas posteriores y usa train 60%,
  validación 20% y test final 20% (2017-08 a 2026-10).

## Hallazgos

| Estado | Train | Validación | Test | Lectura |
| --- | ---: | ---: | ---: | --- |
| `expansion_up` | +0.223% | +0.317% | +0.047% | La deriva se debilita en test. |
| `trend_up` | +0.088% | +0.096% | -0.013% | No estable. |
| `trend_down` | -0.005% | -0.005% | +0.051% | Invierte signo; bloquear short. |
| `expansion_down` | -0.149% | -0.120% | -0.115% | Direccionalmente estable, pero no cubre 0.13% de coste en test. |
| `hazard` | positivo y volátil | positivo y volátil | positivo y volátil | Bloqueo: el sentido no es una estrategia. |

## Decisión

El router queda como requisito para futuras estrategias. No habilita operaciones
por sí solo:

- `long_trend`: bloqueado hasta que una regla de entrada supere costes en
  `expansion_up` de test.
- `short_trend`: `expansion_down` queda como hipótesis para ejecución maker o
  con una ventaja de microestructura; no pasa con coste taker actual.
- `range_reversion`: bloqueado; su retorno cambia de signo entre periodos.
- `hazard`: siempre bloqueado.

Con esto no se elige una estrategia por intuición. Cada libro se prueba sólo
contra el régimen que le corresponde y debe superar coste neto en cada bloque.
