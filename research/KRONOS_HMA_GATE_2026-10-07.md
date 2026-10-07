# Kronos + Hull Moving Average: prueba de gate

Fecha: 2026-10-07. Estado: hipótesis rechazada en su forma zero-shot.

## Regla pre-registrada

- Forecast: `Kronos-mini`, BTCUSDT 15m, 512 velas de contexto y una vela de
  horizonte.
- Estructura: `HMA(55)` calculada como
  `WMA(sqrt(n), 2*WMA(n/2)-WMA(n))`.
- Operar sólo si la pendiente de HMA en cuatro velas y la dirección de Kronos
  coinciden, y `abs(forecast) > 1.5 × 0.13%` de coste total.
- Se tomaron 60 ventanas cronológicas repartidas por 2017-08 a 2026-10.

## Resultado

| Medida | Kronos solo | Gate HMA + Kronos |
| --- | ---: | ---: |
| Ventanas / operaciones | 60 | 6 |
| EV neto | -0.199% | -0.039% |
| Fracción positiva | 18.3% | 50.0% |
| Correlación forecast/retorno | -0.525 | — |

El gate disminuye la pérdida, pero no crea expectativa positiva y seis
operaciones no permiten validación. No se invierte la señal ni se relaja el
umbral: ambas acciones usarían el resultado para redefinir la hipótesis.

## Lectura de fuentes

La fórmula de HMA proviene de Alan Hull y busca reducir el lag de una media
ponderada; el propio autor recomienda usar sus puntos de giro y desaconseja
los cruces. La investigación de Hudson y Urquhart sobre reglas técnicas en
cripto advierte que los resultados para Bitcoin fuera de muestra no persisten.
El trabajo de Bysik y Ślepaczuk (2026) encuentra que forecasts horarios por
signo fallan tras costes, y que un filtro de magnitud consciente de coste es
necesario, aunque no suficiente.

## Decisión

Kronos+HMA permanece como un posible **filtro de abstención** para una futura
estrategia respaldada por microestructura nativa. No es una señal long/short,
no se conecta a ejecución y no se promueve a paper.

Fuentes:

- https://alanhull.com/the-hull-moving-average/
- https://papers.ssrn.com/sol3/Delivery.cfm/SSRN_ID3387950_code2198228.pdf?abstractid=3387950&mirid=1
- https://arxiv.org/abs/2606.00060
