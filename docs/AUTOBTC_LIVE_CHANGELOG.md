# AutoBTC: cambios para operación real

## Wallet y colateral

- Se creó una Deposit Wallet dedicada al bot, controlada por un signer local cuya clave privada solo se carga desde `POLYMARKET_PRIVATE_KEY`.
- Las credenciales Builder y Relayer se mantienen para autenticación y transacciones gasless; no sustituyen la firma del wallet.
- El colateral fue convertido a pUSD mediante el bridge oficial de Polymarket. La wallet operativa muestra `$16.850295` de colateral.
- `.env` y los respaldos locales de secretos están ignorados por Git. No hay claves privadas, API keys ni tokens en el repositorio.

## Ejecución de AutoBTC

- El proceso real usa únicamente BTC y la Deposit Wallet dedicada.
- Se reemplazaron los límites fijos del piloto (`$1` por orden, una posición y `$2` de pérdida diaria) por sizing Kelly fraccionario basado en el colateral disponible.
- El presupuesto desplegable se calcula al inicio como 85% del colateral. Con `$16.850295`, el presupuesto actual es `$14.32`.
- Las señales conservan los filtros técnicos validados: BB/StochRSI, SMA5, RSI, ATR, volumen, precio y liquidez.
- Se eliminó la exclusión de las 13:00 UTC: AutoBTC ahora evalúa todas las sesiones UTC.

## Reportes y seguimiento

- Las aperturas y cierres de posición se notifican por `@GengarxHaunter_bot` al chat de Telegram configurado.
- Estado operativo: `logs/auto_btc_status_live_pilot.json`.
- Posiciones abiertas: `logs/auto_btc_positions_live_pilot.json`.
- Journal de operaciones: `logs/auto_btc_journal_live_pilot.jsonl`.

## Estado actual

AutoBTC está corriendo en modo real. Solo envía órdenes cuando una señal pasa todos los filtros; la ausencia de operación no equivale a un fallo del proceso.
