# Adaptación XAU para Polymarket GOLD Perps

## Candidato identificado

La estrategia recuperada del proyecto de prop firms no es el módulo `auto_gold` de Gengar. Ese módulo opera mercados binarios diarios de oro. El candidato de prop firms es una estrategia lineal de una hora:

- ruptura Donchian de 40 velas, alineada con EMA 200;
- señales sólo entre 13:00 y 21:00 UTC (la definición original de Nueva York);
- entrada en la apertura de la vela siguiente;
- stop de 1.5 ATR;
- objetivo causal de 1.5R, 2R o 2.5R según el percentil previo de ATR;
- stop primero cuando una vela toca stop y objetivo.

La búsqueda histórica la eligió entre 1,212 candidatos que ya superaban filtros mínimos. Por tanto, sus métricas antiguas no son una prueba independiente. El test final que se añade fija esos parámetros y no vuelve a buscar combinaciones.

## Fuente y coste

El backtest usa el cache histórico `aster_XAUUSDT_60m.csv.gz` del proyecto de prop firms como *proxy*. No emplea velas, libro, funding, fees ni ejecución nativa de Polymarket GOLD Perps. El escenario `historical_proxy_cost` replica el supuesto anterior: 0.04% de fee y 0.02% de slippage por lado. `conservative_proxy_cost` sube el fee a 0.045% por lado; también es un supuesto, no una tarifa certificada de Polymarket.

Por esa diferencia de venue, el resultado sólo decide si vale la pena capturar datos nativos. Nunca habilita una orden.

## Gate de promoción

Para pasar a paper se exigen, en el último 20% cronológico: al menos 30 trades, PF de al menos 1.15 y t-stat de al menos 1.96 después de los costes proxy. Si cualquiera falla, la decisión es `reject_for_paper`.

## Resultado reproducido

Con los costes históricos, el último tramo tuvo 24 trades, PF 1.277, retorno compuesto 2.161%, drawdown máximo 4.584% y t-stat 0.530. Con el escenario conservador, tuvo 24 trades, PF 1.243, retorno 1.916%, drawdown 4.699% y t-stat 0.473.

El PF supera el umbral, pero no alcanza ni la muestra mínima ni significancia. La decisión es **rechazar para paper**. Esto coincide con la regla de promoción original: la muestra final de 24 operaciones no era suficiente.

El resultado reproducible se escribe en `research/gold_perp_adaptation_results.json` y está ignorado por Git porque es output de investigación. La estrategia queda fuera de ejecución hasta reunir y volver a evaluar datos nativos de GOLD Perps: velas, top-of-book, funding, spreads y fills simulados.
