# Perps BTC — captura de microestructura y siguiente hipótesis

Fecha: 2026-10-07. Estado: captura pública iniciada; investigación solamente.

## Por qué

La historia larga rechazó MIBR como breakout basado sólo en velas. La siguiente
hipótesis no modifica sus parámetros: usa un núcleo distinto, trend-pullback,
y exige microestructura nativa de Polymarket antes de cualquier paper trade.

## Captura

`research/perps_microstructure_collector.py` consulta únicamente endpoints
públicos para `BTC-USD` (instrumento 6). No carga `.env`, no crea un signer y
no contiene código de órdenes.

Cada snapshot guarda: timestamp de recepción, secuencia del libro, bid/ask,
spread, profundidad top-10, imbalance, mark/index/last, interés abierto,
funding y nuevos trades con lado. Se usa `fetch_perps_tickers()` filtrado por
instrumento; el método individual del SDK devolvió un ticker de otro activo en
la verificación de hoy.

Los datos viven en `data/perps_microstructure/YYYY-MM-DD/BTC-USD.jsonl`, que
Git ignora. Frecuencia inicial: cinco segundos. Una sesión de smoke de tres
snapshots tuvo cero errores.

## Hipótesis pre-registrada: TPL-BTC v1

En una tendencia de 15 minutos confirmada por pendiente EMA20/EMA80 y cierre
por encima/debajo de VWAP:

- esperar un pullback de 0.25–0.75 ATR hacia EMA20/VWAP;
- entrar sólo si el imbalance top-10 vuelve a favor durante tres snapshots,
  el spread está bajo el percentil 80 causal de siete días y el flujo de
  trades neto confirma;
- bloquear si volatilidad o spread entran en el estado `hazard`, y si funding
  absoluto supera el percentil 95 causal de 30 días;
- stop 1.25 ATR, salida inicial 2R y trailing sólo después de 1R.

No se ajustarán umbrales sobre el test. Se congelan antes de la primera
validación.

## Promoción

Después de 45 días se separarán 30 días de entrenamiento y 15 OOS. TPL-BTC
sólo pasa a paper con al menos 100 observaciones OOS, EV neto positivo, PF
mayor que 1.15, límite inferior bootstrap 95% positivo y rendimiento no
negativo en tres de cuatro ventanas walk-forward. El paper incluirá costes y
probabilidad de fill basada en profundidad observada.
