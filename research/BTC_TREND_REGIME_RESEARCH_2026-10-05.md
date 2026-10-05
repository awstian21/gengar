# BTC Up/Down: régimen y continuación de tendencia

Fecha: 2026-10-05. Estado: investigación; no conecta con el motor live.

## Pregunta

¿Existe una estrategia de continuación que complemente AutoBTC mean reversion
en contratos BTC Up/Down de 5 y 15 minutos?

## Método

- Señal calculada sólo con velas cerradas; entrada proxy en la apertura de la
  vela siguiente y resolución en su cierre.
- 5m: Bitstamp, 25,920 velas, 2026-05-10 a 2026-08-08.
- 15m: Binance, 319,513 velas, 2017-08-17 a 2026-10-03.
- Tres folds cronológicos fuera de muestra, sin solapamiento de contratos.
- Dos familias de continuación fijadas antes de evaluar: pullback controlado
  dentro de EMA 8/21/34 + ADX/DI, y ruptura Donchian con volumen.
- El hedge es un *handoff*: se omiten extremos de Bollinger (`|z| >= 2`) para
  no abrir una posición de tendencia contra la estrategia de mean reversion.

No se modelaron quotes, spreads, fills ni comisiones históricas de CLOB. Por
eso los resultados son dirección de la resolución, no PnL ejecutable.

## Resultados OOS

| Hipótesis | N | WR | Límite inferior 95% | z vs 50% | Veredicto |
|---|---:|---:|---:|---:|---|
| Pullback trend 5m | 1,144 | 44.3% | 41.4% | -3.84 | Rechazada |
| Breakout trend 5m | 83 | 48.2% | 37.4% | -0.33 | Rechazada |
| Pullback trend 15m | 14,176 | 46.3% | 45.5% | -8.77 | Rechazada |
| Breakout trend 15m | 567 | 41.4% | 37.4% | -4.07 | Rechazada |

La validación separada contra 402 contratos BTC 15m resueltos de Polymarket
dio 55.0% para pullback (N=40). Es una muestra demasiado pequeña: el límite
inferior es 39.6%. No valida una promoción a paper ni live por sí sola.

## Qué sí funciona como hedge de régimen

El control de mean reversion de Bollinger mantiene dirección positiva en todos
los regímenes 15m del histórico largo:

| Régimen ADX | N | WR | Límite inferior 95% |
|---|---:|---:|---:|
| `<20` rango | 5,369 | 57.9% | 56.5% |
| `20–25` transición | 3,655 | 56.4% | 54.8% |
| `>=25` expansión | 7,236 | 56.0% | 54.9% |

No hay evidencia para sustituir mean reversion por tendencia cuando ADX sube.
El hedge correcto por ahora es **no añadir una posición trend-following**. El
módulo existente conserva prioridad y las entradas de tendencia quedan en
observación.

## Propuesta no ejecutable: `TrendPullback15mPaper`

Se puede observar, sin capital, el siguiente candidato:

```text
UP:   ADX(14) >= 25, +DI > -DI, EMA8 > EMA21 > EMA34,
      la vela toca EMA8 y cierra encima, RSI entre 50 y 70.
DOWN: simétrico.
Hedge: cancelar si |BB z-score| >= 2; esa zona es de AutoBTC mean reversion.
```

Promoción sólo después de 200 resoluciones reales con `WR >= 55%`, límite
inferior Wilson `>= 52%`, z-score `>= 2`, EV neto positivo con los precios de
entrada reales y sin fold negativo. Para 1m/3m falta una serie larga alineada
con resoluciones de Polymarket; no se extrapola esta evidencia 5m/15m.

## Artefactos

- `research/btc_prediction_trend_regime_backtest.py`
- `research/btc_prediction_trend_regime_results.json`
