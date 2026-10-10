# Contexto descendente de AutoBTC

Fecha: 2026-10-09. Fuente de precio: velas spot públicas de Binance del mismo activo que evalúa AutoBTC. [Documentación oficial de klines](https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md#klinecandlestick-data).

## Secuencia antes de evaluar una entrada

1. Leer y almacenar **mensual → semanal → diario → 4h → 1h**. Cada vista usa únicamente velas cerradas y se conserva hasta que pueda cerrar la siguiente vela de esa temporalidad. Un error de lectura se marca `UNAVAILABLE` y se reintenta pronto. Si falta alguna de las siete vistas, la evaluación no intenta abrir posiciones.
2. Leer **15m y 5m** para los indicadores de entrada. La foto descendente completa se agrega al estado y a cada apertura y resolución paper.
3. La vista de cada temporalidad compara el último cierre con su SMA de 20 cierres y con el cierre de tres velas atrás. Si ambos apuntan arriba, `UP`; si ambos abajo, `DOWN`; si divergen, `MIXED`. Requiere 20 velas cerradas. No usa la vela en formación.
4. El sesgo del día es el de `1d`. La alineación macro muestra si mensual y semanal acompañan al diario o si el diario va a contratendencia. Cada señal conserva si va con o contra el diario y cuántas de 4h/1h/15m/5m confirman u oponen su dirección.

Estas etiquetas describen estructura de precio, **no son una probabilidad de ganar ni un filtro direccional probado**. Exigir datos completos evita operar sin la perspectiva solicitada; si están disponibles, el sesgo no altera las señales RSI, BB/StochRSI o SMA5 ni su Kelly. Antes de usar la dirección del sesgo para filtrar o dimensionar entradas, hay que compararla con mercados resueltos, precio de compra ejecutable, comisiones y exposición simultánea; una muestra favorable aislada no basta.

Validación: 104 pruebas locales correctas, incluidas vela mensual abierta, actualización al cierre, conflicto mensual/diario, caché, bloqueo por historia incompleta y persistencia del contexto en posición/journal. Una consulta pública de solo lectura confirmó 22 velas disponibles para BTCUSDT en `1M`, `1w`, `1d`, `4h` y `1h`. El proceso BTC paper reiniciado mostró `complete=true`, diario `DOWN` y macro `COUNTERTREND`; mensual `MIXED`, semanal `UP`, 4h `DOWN`, 1h `MIXED`, 15m `MIXED` y 5m `DOWN` en `logs/auto_btc_status.json`. No se enviaron órdenes reales en la validación.
