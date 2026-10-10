# Diario AutoBTC — 8 de octubre de 2026 (America/Lima)

## Alcance y corrección

Esta versión cuenta **todas las aperturas AutoBTC paper del día** en `logs/auto_btc_journal.jsonl`, no solo las ocho operaciones BTC con cotización capturada de la versión anterior. Hubo **23 aperturas simuladas**: 13 BTC, 6 ETH y 4 SOL. Se registraron 21 cierres (10 WIN, 11 LOSS) y faltan dos filas de cierre. El PnL modelado de las 21 es **-$18.1761**, atribuido al día de entrada; dos cierres se escribieron el 9 de octubre. El subtotal cerrado durante el mismo 8 de octubre es 19 (8 WIN, 11 LOSS), **-$25.8679** después de corregir fees omitidas en pérdidas antiguas con cotización. Ninguna de estas 23 aperturas fue una orden real.

La fuente es el journal local y el cálculo reproducible `python -m research.reconcile_autobtc_journals 2026-10-08`. Los avisos de Telegram contienen tanto aperturas como cierres y no prueban fills. No existe un archivo local de entregas exitosas de Telegram para cotejar cada mensaje. La versión anterior dejó fuera 15 aperturas paper y una operación BTC de las 23:47 que cerró a las 23:53.

## Hipótesis y evidencia

- **RSI 15m BTC:** el bot buscó reversión al detectar sobrecompra o sobreventa. Las 12 entradas RSI BTC acabaron 6 WIN / 6 LOSS, con **-$13.1834 paper** después del ajuste de fees. La franja de 15:35 a 23:53 mostró varias pérdidas Down consecutivas; el oscilador por sí solo no demostró reversión inmediata.
- **SMA5 15m BTC/ETH/SOL:** los seis intentos de continuación o reversión corta cruzaron tres activos. Los cierres mixtos de las 13:32 (ETH, BTC y SOL Down perdieron juntos) muestran riesgo correlacionado. El resultado de ETH/SOL a las 12:02 fue favorable, pero no hay profundidad de libro guardada para convertirlo en rentabilidad ejecutable.
- **Cotización y fee:** las primeras entradas del día no guardaron bid/ask o profundidad. En la cohorte tardía BTC sí constan bid/ask, spread y cap, pero no profundidad ni fill real. Cinco pérdidas antiguas omitían fee de match: el ajuste reduce el PnL del día en **$1.0297**. Véase `core/auto_btc_reporting.py`.

## Resultados separados

Hora = apertura en Lima. Cada posición figura una sola vez. El PnL paper se calcula con `core/auto_btc_reporting.py` y se atribuye al día de apertura aunque dos cierres se escribieron el 9 de octubre.

| Activo | Ganadas | PnL ganado $ | Perdidas | PnL perdido $ | Sin cierre | Neto registrado $ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC | 6 | +22.6663 | 7 | -42.7397 | 0 | -20.0734 |
| ETH | 2 | +12.7683 | 3 | -18.8300 | 1 | -6.0617 |
| SOL | 2 | +14.7990 | 1 | -6.8400 | 1 | +7.9590 |
| **Total** | **10** | **+50.2336** | **11** | **-68.4097** | **2** | **-18.1761** |

### Ganadas — 10

| Hora | Señal | Dir. | Stake $ | PnL paper $ | Nota |
| --- | --- | --- | ---: | ---: | --- |
| 00:02 | RSI BTC | UP | 5.95 | +2.6629 | |
| 12:02 | SMA5 ETH | UP | 6.88 | +8.8376 | |
| 12:02 | SMA5 SOL | UP | 6.66 | +11.0379 | |
| 12:32 | SMA5 SOL | UP | 7.00 | +3.7611 | Cierre escrito el 9 oct |
| 12:32 | RSI BTC | UP | 5.95 | +2.6629 | |
| 12:32 | RSI ETH | UP | 5.90 | +3.9307 | Cierre escrito el 9 oct |
| 16:17 | RSI BTC | DOWN | 6.00 | +3.2195 | |
| 23:17 | RSI BTC | DOWN | 5.64 | +6.1448 | |
| 23:32 | RSI BTC | DOWN | 5.98 | +5.3133 | |
| 23:47 | RSI BTC | DOWN | 5.95 | +2.6629 | |

### Perdidas — 11

| Hora | Señal | Dir. | Stake $ | PnL paper $ |
| --- | --- | --- | ---: | ---: |
| 12:47 | RSI ETH | UP | 5.92 | -5.9200 |
| 13:02 | RSI BTC | UP | 5.70 | -5.7000 |
| 13:02 | RSI ETH | UP | 5.98 | -5.9800 |
| 13:32 | SMA5 ETH | DOWN | 6.93 | -6.9300 |
| 13:32 | SMA5 BTC | DOWN | 6.89 | -6.8900 |
| 13:32 | SMA5 SOL | DOWN | 6.84 | -6.8400 |
| 15:35 | RSI BTC | DOWN | 5.95 | -6.1385 |
| 16:32 | RSI BTC | DOWN | 5.64 | -5.8552 |
| 22:32 | RSI BTC | DOWN | 5.95 | -6.0871 |
| 22:47 | RSI BTC | DOWN | 5.64 | -5.8552 |
| 23:02 | RSI BTC | DOWN | 5.94 | -6.2137 |

### Sin cierre registrado — 2

| Hora | Señal | Dir. | Stake $ | Estado |
| --- | --- | --- | ---: | --- |
| 13:32 | RSI ETH | UP | 5.80 | Falta fila de cierre |
| 13:32 | RSI SOL | UP | 5.98 | Falta fila de cierre |

Estas dos aperturas quedaron sin cierre por el defecto histórico de deduplicación por título. No se les asigna PnL ni se suman a las ganadas o perdidas. El detalle está en `research/AUTOBTC_EVALUATION_AUDIT_2026-10-09.md`.

## Señales descartadas y límites

En `logs/autobtc_paper_quotes.stdout.log` aparecen dos candidatos RSI BTC Down descartados a las 15:47 y 16:02 por EV modelado bajo al ask 0.70 y 0.73. Son **señales sin apertura**, no operaciones adicionales. El journal JSONL registra posiciones aceptadas y cierres; no registra de forma estructurada todos los descartes. Por eso el conteo de descartes no pretende ser exhaustivo.

## Lecciones para trading discrecional y perps

1. Un RSI extremo puede mantenerse durante una tendencia. La secuencia de pérdidas Down exige evaluar régimen, precio de entrada y exposición agregada antes de repetir la misma tesis.
2. Cinco apuestas simultáneas a las 13:32 no son cinco ideas independientes: BTC, ETH y SOL comparten el movimiento cripto. Un modelo perps debe medir correlación de cartera además del riesgo por posición.
3. Separar siempre **señal, apertura, cierre, fill y resultado económico**. Telegram puede emitir dos mensajes por posición; un WIN paper no equivale a efectivo realizado.
4. Conservar la profundidad del libro, tiempo de cotización, rechazo de orden y fee para poder probar si una señal era ejecutable. Las entradas antiguas carecen de esa evidencia.

La reconciliación de los días 7–9 y la distinción entre live y paper figuran en `research/AUTOBTC_JOURNAL_RECONCILIATION_2026-10-09.md`.
