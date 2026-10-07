# MIBR: validación con historia ampliada

Fecha: 2026-10-07. Estado: **rechazada** para paper y live.

La primera falsación nativa de Polymarket Perps usó 45 días de velas de 15 minutos. Esa ventana sirve para detectar fallos evidentes, pero no para validar una estrategia. Se ejecutó por ello la misma regla pre-registrada sobre la historia externa disponible de Aster, sin retocar entradas, salidas o costes después de ver los resultados.

## Método fijo

- Fuente externa: velas Aster `BTCUSDT` y `XAUUSDT`, 1h.
- El candidato de 15m se convirtió por horizonte temporal, no por ajuste: rompimiento de 20h, EMA 20/80h, volatilidad de 15h, percentiles causales de 20 días, y salida máxima de 6h (equivale a 24 velas de 15m).
- Stop 1.5 ATR, objetivo 3 ATR, stop primero si ambos niveles se tocan.
- Coste total conservador fijo: 0.13% por operación.
- Tres segmentos cronológicos sin selección posterior. Cada indicador sólo usa información anterior a la vela evaluada.

## Resultado

| Serie | Periodo | Operaciones OOS | PF | EV neto | t | Prob. MC positiva |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| BTCUSDT | 2021-09-01 a 2026-08-27 | 760 | 0.752 | -0.140% | -3.283 | 0.04% |
| XAUUSDT | 2025-11-07 a 2026-08-27 | 136 | 0.871 | -0.038% | -0.687 | 22.27% |

BTC pierde en los bloques 2021–2023 y 2025–2026; el tramo 2023–2025 quedó cerca de cero (PF 1.044) y no compensa. Oro pierde en dos de los tres bloques y queda plano en el restante.

## Decisión

No se implementa MIBR, ni como paper ni como orden real. El filtro de libro, spread y funding sigue siendo útil para evaluar una hipótesis nueva, pero no hay evidencia de que pueda rescatar este núcleo de ruptura; añadirlo ahora sería ajuste posterior al resultado.

Los artefactos reproducibles son:

- `research/mibr_external_hourly_backtest.py`
- `research/mibr_external_btc_hourly_results.json`
- `research/mibr_external_hourly_results.json`

Para la siguiente búsqueda se necesita una hipótesis distinta y datos de microestructura nativos de Polymarket recolectados prospectivamente. La historia externa no sustituye sus spreads, profundidad ni fills.
