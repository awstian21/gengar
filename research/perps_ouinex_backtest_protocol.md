# Protocolo de backtest: perps Ouinex + filtro JEV

Fecha: 2026-10-02  
Estado: pre-registro de investigación. Sin conexión de cuenta, credenciales ni órdenes.

## Decisión actual

No promover AutoBTC ni el candidato Donchian/EMA a paper de perps. Los dos
backtests existentes son negativos después de costes en la mayoría de activos:

- `bt_hyperliquid_perps.py` prueba la reversión de AutoBTC con payoff lineal;
  BTC, ETH, SOL, DOGE y XRP resultan negativos.
- `backtest_perps_trend.py` prueba ruptura Donchian + régimen EMA. ETH y SOL
  sólo son positivos fuera de muestra, pero negativos en train y con t-stat
  OOS de 1.11 y 0.80. No es evidencia suficiente.

Los resultados de `bt_microstructure.py` no se reutilizan como resultado de
perps: sus etiquetas son desenlaces binarios de Polymarket y sus datos de
funding/agresor provienen de Binance. Sí justifican registrar funding, flujo y
actividad en el siguiente conjunto de datos.

## Hipótesis a probar

**H1: continuación de 15 minutos con confirmación de libro.** Para BTC y ETH
por separado, entrar en la apertura de la vela siguiente sólo si se cumplen
todas estas reglas fijadas antes de mirar resultados:

1. `abs(ret_15m) >= 0.35 * ATR_15m` y el cierre rompe el máximo/mínimo de las
   20 velas anteriores.
2. `EMA20 > EMA80` para long o `EMA20 < EMA80` para short.
3. Imbalance medio de los cinco mejores niveles del libro tiene el mismo signo
   que la dirección durante al menos 3 de los últimos 5 snapshots de un
   segundo, y su media absoluta es `>= 0.10`.
4. El spread medio de esos snapshots es menor o igual al percentil 80 de los
   últimos siete días del mismo instrumento.
5. No abrir si funding absoluto está sobre el percentil 95 de los últimos 30
   días. Es un bloqueo de crowding, no una señal direccional.

Salida: stop de `1.5 ATR`, objetivo de `3 ATR` y máximo 24 velas. Si stop y
objetivo ocurren dentro de la misma vela, contabilizar primero el stop. Una
sola posición por activo; fill en el mejor ask/bid observado más el impacto
estimado. Ningún parámetro se ajusta entre train y OOS.

## Datos mínimos, todos de Ouinex

El adaptador de datos debe usar el host de derivados
`https://live-margin-api.ouinex.com/graphql` y suscripciones WebSocket del
mismo host. La documentación confirma instrumentos de derivados, libro de
margen, velas, estimación de orden, posiciones y funding histórico.

| Conjunto | Frecuencia | Campos mínimos | Uso |
|---|---:|---|---|
| Instrumentos | inicio y cambios | `instrument_id`, símbolo, tamaño/tick, apalancamiento permitido | normalizar tamaños y contratos |
| Precio/velas | 1 s y 15 m | timestamp UTC, OHLCV, último/mid | señal y etiquetas |
| Libro | 1 s | top-10 bids/asks, secuencia, timestamp de recepción y de exchange | imbalance, spread, coste y calidad |
| Funding | cada cambio + consulta histórica | tasa, periodo, timestamp | bloqueo de crowding y PnL neto |
| Estimación de orden | cada señal simulada | tamaño, lado, precio/fee/slippage estimados | coste realista sin crear orden |
| Estado de cuenta | sólo para paper posterior | margen libre, posiciones, límites | firewall; no usar en el backtest de alpha |

Persistir datos en UTC, en ficheros particionados por día e instrumento. Cada
snapshot necesita `exchange_ts`, `received_ts`, `sequence` y una marca de
reconexión. Descartar ventanas que tengan huecos superiores a 3 segundos,
secuencias regresivas, libro cruzado o más de 5% de snapshots perdidos.

## Diseño de evaluación

1. Capturar al menos 45 días de BTC y ETH. Los primeros 30 días son train;
   los últimos 15, OOS bloqueado por tiempo. Si se obtienen menos de 80 señales
   por activo en train, extender captura en vez de bajar umbrales.
2. Comparar tres variantes sobre exactamente las mismas señales candidatas:
   baseline de ruptura/EMA; baseline + filtros deterministas de libro/funding;
   baseline + filtros deterministas + JEV.
3. Para JEV, llamar sólo al cierre de cada vela candidata con un estado
   agregado. Sus salidas permitidas son `allow`, `block` y un score de
   confianza. El firewall local sólo acepta `allow` si la confianza supera
   `0.70`; JEV jamás define lado, tamaño, stop u orden.
4. Medir PnL neto de fee, spread, impacto estimado y funding; tasa de fills
   simulados; EV por señal; profit factor; max drawdown; t-stat y resultados
   por semana y por lado. El coste utilizado debe ser el devuelto por
   `estimate_derivatives_order` cuando exista; de lo contrario se conserva el
   peor coste observado por libro y se marca la operación como aproximada.
5. Promoción a paper sólo si la variante supera `EV > 0`, `PF > 1.10`,
   `t-stat >= 1.96`, al menos 80 operaciones OOS por activo y resultados no
   negativos en al menos 3 de 4 semanas. El filtro JEV debe mejorar o mantener
   esos valores frente al filtro determinista; no se le atribuye alpha sin esa
   comparación pareada.

## Arquitectura que sí corresponde a esos datos

```text
Ouinex WS/GraphQL -> validador de secuencia -> almacenamiento crudo
                                       |-> agregados 1s/15m -> señales deterministas
                                                                     |-> JEV shadow gate
                                                                     |-> firewall local
                                                                     `-> simulador de fills
```

JEV sirve para clasificar régimen/permiso a partir de un estado compacto y
tipado. La documentación de TypeSafe define precisamente esa interfaz:
`POST /v1/systemone` recibe `state` y preguntas tipadas; devuelve respuestas
por nombre, modelo y uso. No sustituye los cálculos de mercado ni el control de
riesgo local.

## Permisos mínimos cuando se implemente el colector

Para el colector y backtest no se requiere crear una clave de trading: sólo
permisos de lectura de instrumentos de derivados, funding y, opcionalmente,
`estimate_derivatives_order`. La documentación de Ouinex distingue esos
permisos de `create_derivatives_order`; éste queda fuera hasta que el paper
cumpla la promoción.

## Fuentes oficiales

- [Ouinex Exchange API Reference](https://api.ouinex.com/) — GraphQL,
  endpoints de derivados, WebSocket, permisos y estimación de orden.
- [TypeSafe Systemone API](https://api.typesafe.ai/redoc) — `state`, preguntas
  tipadas y descubrimiento de modelos.
