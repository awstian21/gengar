# RSI 15m + interés abierto: observación paper

Fecha: 2026-10-09. Alcance: AutoBTC, señales RSI de BTC/ETH/SOL en mercados de predicción de 15 minutos.

## Motivo

El diario del 8 de octubre registró 23 aperturas paper y 11 pérdidas; 8 de esas pérdidas pertenecen a RSI 15m. RSI detecta extremos de precio, pero no distingue un cierre de posiciones apalancadas de la entrada de nuevas posiciones. Fuente: `research/daily_trading_journal_2026-10-08.md` y `logs/auto_btc_journal.jsonl`.

## Factor añadido

Al producirse una señal RSI, AutoBTC consulta las estadísticas de interés abierto de futuros USD-M de Binance para el mismo activo y periodo de 15 minutos. Compara **cantidad de contratos abiertos** entre dos periodos consecutivos. Guarda el cambio de valor en USD por separado, porque el valor también se mueve con el precio. Solo acepta periodos terminados antes de la vela spot cerrada que disparó RSI y descarta lecturas con más de 30 minutos de antigüedad. Una respuesta ausente o defectuosa queda marcada `unavailable`.

Las etiquetas son hipótesis de microestructura: precio abajo + OI abajo = `flush_candidate`; precio abajo + OI arriba = `short_build`; precio arriba + OI abajo = `short_cover_candidate`; precio arriba + OI arriba = `long_build`. El cambio mínimo para separar subida/bajada de la banda neutral es 0,1 %. La clasificación y el `shadow_decision` se guardan junto a la apertura y la resolución paper, y se muestran en el estado de la señal. **Aún no bloquean entradas ni cambian tamaño, EV o Kelly**: esa regla necesita una comparación prospectiva con suficientes resultados y cotizaciones ejecutables. RSI autónomo sigue sin probabilidad validada para live.

La fuente oficial de la API es [Binance Open Interest Statistics](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data). Su historial disponible es de aproximadamente un mes; los registros antiguos del 8 de octubre no contienen OI capturado al entrar y no se presentan como prueba retrospectiva de este factor.

## Comparación pendiente

Para cada señal RSI con resultado final, agrupar por etiqueta OI y comparar cantidad, tasa de acierto y PnL neto con bid/ask, fee y profundidad. Comparar además la selección hipotética `ALLOW`/`SKIP` con la cohorte completa usando el mismo periodo y activo. Reportar por separado `UNSCORED`, señales sin mercado, posiciones sin cierre y cambios en exposición simultánea. No usar el OI de una vela futura ni promover el filtro por un único día favorable.

Validación técnica: `python -m pytest -q tests` → 99 pruebas correctas; incluye periodos futuros, datos obsoletos, cantidad frente a valor USD, lectura de vela cerrada y persistencia al resolver. Esto comprueba el flujo de software, no la rentabilidad.
