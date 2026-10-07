# Trend-pullback BTC: barrido de RR

Fecha: 2026-10-07. Estado: rechazado como señal de precio sola.

Se evaluó el núcleo pre-registrado `EMA20/EMA80 + pullback y reclaim de EMA20`
en el histórico horario externo de BTCUSDT (2021-09 a 2026-08). La posición
entra en la apertura siguiente, usa stop fijo de 1.25 ATR, horizonte máximo de
12 horas y coste total de 0.13%. Los RR se fijaron a 1.0, 1.25, 1.5, 2.0, 2.5
y 3.0. La selección debía hacerse en train+validación; el último 20% quedó
como test final.

| RR | PF train | PF validación | PF test | EV test |
| ---: | ---: | ---: | ---: | ---: |
| 1.00 | 0.697 | 0.675 | 0.556 | -0.212% |
| 1.25 | 0.736 | 0.737 | 0.597 | -0.205% |
| 1.50 | 0.752 | 0.775 | 0.636 | -0.192% |
| 2.00 | 0.808 | 0.816 | 0.622 | -0.212% |
| 2.50 | 0.794 | 0.816 | 0.627 | -0.212% |
| 3.00 | 0.807 | 0.843 | 0.649 | -0.201% |

Ningún RR pasa la puerta antes del test. Incluso el RR 3.0 tiene EV bruto
aproximado de -0.071% por operación al retirar el coste de 0.13%; por tanto
el problema no es sólo comisión/slippage ni se soluciona elevando el target.

## Decisión

No se optimizará más esta señal de velas. Variar de nuevo EMAs, stops o RR
hasta encontrar una celda verde sería ajuste retrospectivo. La siguiente
hipótesis debe demostrar una fuente adicional de edge con datos nativos de
Polymarket: imbalance sostenido, flujo agresor, spread/depth ejecutable y
respuesta posterior del precio. El capturador de microestructura ya conserva
esas variables para que esa prueba sea posible sin inventarlas.

Artefactos:

- `research/trend_pullback_rr_sweep.py`
- `research/trend_pullback_rr_sweep_results.json`
