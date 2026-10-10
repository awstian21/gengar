# AutoBTC: reconciliación de operaciones y avisos — 9 de octubre de 2026

**Corte:** 9 de octubre, 19:05 America/Lima. Fuentes: `logs/auto_btc_journal_live_pilot.jsonl`, `logs/auto_btc_journal.jsonl`, `logs/auto_btc_positions.json`, `core/auto_btc_reporting.py` y `core/telegram_alerts.py`. Repetir por día con `python -m research.reconcile_autobtc_journals YYYY-MM-DD`. Se cuenta **una operación por apertura**, aunque Telegram pueda enviar un aviso al abrir y otro al cerrar.

| Día de entrada (Lima) | Modo | Aperturas | Ganadas | PnL ganado $ | Perdidas | PnL perdido $ | Sin cierre | Neto journal $ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 oct | Live pilot BTC | 5 | 2 | +2.2285 | 3 | -3.0000 | 0 | -0.7715 |
| 7 oct | Paper BTC/ETH/SOL | 9 | 6 | +34.7923 | 3 | -17.2900 | 0 | +17.5023 |
| 8 oct | Paper BTC/ETH/SOL | 23 | 10 | +50.2336 | 11 | -68.4097 | 2 | -18.1761 |
| 9 oct, hasta el corte | Paper BTC | 4 | 2 | +14.2135 | 1 | -6.2100 | 1 | +8.0035 |

**Total del período:** 41 aperturas (5 live y 36 paper), 38 con cierre registrado y 3 sin cierre. Los importes paper son resultados **modelados**, no dinero de la billetera. El importe live es el valor que escribió el journal antiguo; su conciliación con gasto, shares, fees y redenciones reales aún no está acreditada y no debe llamarse beneficio realizado.

El informe anterior del 8 de octubre mostró solo ocho BTC paper con cotización capturada y omitió 15 de las 23 aperturas de ese día. También dejó fuera la entrada BTC de las 23:47, cerrada a las 23:53. El [diario corregido](daily_trading_journal_2026-10-08.md) contiene las 23 filas y separa las dos sin cierre.

## Por qué Telegram parece mostrar más

- El mensaje antiguo decía `AUTO_BTC | TRADE ABIERTO` o `AUTO_BTC | WIN/LOSS` tanto en paper como en live. No indicaba modo, señal ni mercado. Desde la corrección, el formato incluye `PAPER` o `LIVE`, señal y slug de mercado, y llama `PnL simulado` al resultado paper.
- Una posición cerrada puede generar **dos mensajes**: apertura y cierre. No se deben sumar ambos como operaciones independientes.
- El bot no guarda los IDs de mensajes entregados. Los logs registran algunos fallos de entrega, pero no cada éxito; por eso no se puede reconstruir un conteo exacto del chat de Telegram solo desde archivos locales. El journal del motor es la fuente del conteo anterior, con las salvedades señaladas.
- Hay otros módulos con sus propios mensajes y journals. La tabla cubre únicamente `AUTO_BTC` en estos dos archivos, no todos los aparatos de Gengar.

## Filas faltantes y atribución de fechas

Las dos aperturas paper del 8 de octubre a las 13:32 (RSI ETH UP y RSI SOL UP) carecen de cierre escrito. El monitor antiguo deduplicaba por título y podía suprimir un segundo cierre del mismo mercado. No se les asigna WIN/LOSS ni PnL dentro del total registrado. Véase `research/AUTOBTC_EVALUATION_AUDIT_2026-10-09.md`.

Dos aperturas del 8 de octubre (SMA5 SOL y RSI ETH de las 12:32) sí obtuvieron su cierre registrado el 9 de octubre. Se atribuyen al **día de entrada** en la tabla. El 9 de octubre también se escribió un cierre de SMA5 ETH abierto en agosto; no es una nueva apertura del 9 ni se mezcla en las 41 del período. La cuarta apertura del 9, a las 19:02, seguía en `logs/auto_btc_positions.json` al corte.

## Regla para futuros diarios

Primero leer ambos journals y agrupar por fecha de **apertura** en America/Lima. Emparejar cada cierre por token; para filas históricas sin token, usar título, señal y dirección y señalar cualquier ambigüedad. Reportar por separado live, paper, aperturas, cierres, filas sin cierre, descartes y PnL corregido por fee. No inferir ejecución real desde un aviso de Telegram ni resultados económicos de una apertura sin cierre.
