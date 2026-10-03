# Gengar Perps + JEV: propuesta basada en evidencia

Fecha: 2026-10-02. Estado: investigación; sin ejecución ni conexión de órdenes.

## Resultado de los backtests iniciales

La lógica de AutoBTC no es portable a perps: es reversión de corto plazo con
payoff binario. El test lineal existente la encuentra negativa después de
costes en BTC, ETH, SOL, DOGE y XRP.

Se añadió `backtest_perps_trend.py`, un test independiente para tres hipótesis
de tendencia: Donchian de 20/40 barras, régimen EMA 20/80, confirmación de
volumen y salida ATR 1.5R/3R. El fill se hace al open de la barra siguiente,
con 0.13% de coste round-trip y un corte temporal 60/40 train/OOS.

Ninguna hipótesis está validada. ETH 40-bar y SOL 20-bar son positivas sólo en
la muestra OOS, pero negativas en train y con t-stat OOS de 1.11 y 0.80. Eso
es ruido posible, no una señal apta para paper. BTC, DOGE y XRP son negativos
en ambos segmentos.

## Arquitectura propuesta

1. **Datos en tiempo real.** Adaptador de Ouinex WebSocket para velas,
   precio, order book y posiciones; persistencia local de snapshots 1s/15m.
   Ouinex expone perps por GraphQL en `live-margin-api.ouinex.com/graphql` y
   suscripciones WebSocket en el mismo host.
2. **Motor determinista en el hot path.** Calcula retorno, ATR, volumen,
   spread, imbalance de libro, funding y exposición. El motor aplica los
   límites y decide si existe una señal candidata. No depende de un LLM.
3. **JEV fuera del hot path.** En cierre de vela o cada 5 minutos, JEV recibe
   un estado compacto y devuelve decisiones tipadas: régimen
   (`trend/range/event-risk`), permiso (`trade/no-trade`) y nivel de riesgo.
   La latencia medida (~0.8 s) es apropiada para ese filtro, no para decisiones
   por tick ni para el envío de órdenes.
4. **Risk firewall.** Reglas locales duras: tamaño máximo, leverage máximo,
   stop obligatorio, pérdida diaria, máximo de posiciones, kill switch y
   rechazo si faltan datos. JEV sólo puede reducir exposición o bloquear;
   nunca puede ampliar riesgo ni producir una orden.
5. **Ejecución Ouinex.** Un adaptador separado obtiene el Bearer token,
   consulta `estimate_derivatives_order`, y sólo después envía
   `create_derivatives_order`. La key inicial debe ser read-only; una key de
   trading se agrega únicamente tras completar paper.
6. **Auditoría.** Cada snapshot, señal determinista, respuesta JEV, decisión
   del firewall, fill y coste se guarda con timestamps para comparar baseline
   versus filtro JEV.

Los PDFs locales cambian qué mediremos, no ofrecen una señal desplegable por
sí solos. El trabajo de volatilidad fractal motiva añadir memoria
multiescala/volatilidad realizada al estado de régimen y validarla contra ATR
simple. El paper de mean-field games motiva registrar presión agregada de
libro y cambios de posiciones como variables de crowding. El texto de
Black-Scholes relativista trata opciones y volatilidad implícita; no aporta una
regla de entrada para perps lineales.

## Hipótesis que vale la pena medir después

La siguiente ronda no reutiliza AutoBTC. Requiere primero recopilar datos
propios durante varias semanas:

- Momentum de ruptura con filtro de funding y open interest: operar sólo si el
  breakout no está acompañado por funding extremo contra la posición.
- Impulso de microestructura: imbalance persistente de order book más expansión
  de volumen/spread, con salida rápida y costes medidos.
- Reversión únicamente en rango: señal de extrema distancia VWAP, sólo cuando
  el clasificador de régimen y un ADX determinista indiquen ausencia de trend.

Cada hipótesis debe fijar parámetros antes de correrla, pasar train y OOS con
costes reales de Ouinex y tener suficiente número de operaciones. El 0.13%
del primer test es una suposición conservadora; el colector debe sustituirlo
por `trading_fees` y `estimate_derivatives_order` de la cuenta antes de paper.
JEV se mide
en shadow contra el mismo baseline: no se asume que añade alpha por el hecho de
ser un modelo.

## Criterio de promoción

Un candidato puede pasar a paper sólo si tiene EV neto positivo en train y
OOS, profit factor superior a 1 después de costes, muestra suficiente y no
depende de un único activo o periodo. Después: paper con key read-only durante
la captura; luego paper con simulador de fills; recién entonces una key de
trading con permisos mínimos.
