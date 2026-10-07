# BTC Perps: búsqueda de estrategia positiva — límite de la señal de precio

Fecha: 2026-10-07. Estado: no hay estrategia precio-sola promovible.

Se probaron dos hipótesis con una historia externa BTCUSDT de 2021-09 a
2026-08, coste de ida y vuelta de 0.13% y un último 20% cronológico reservado:

1. **Trend-pullback EMA20/EMA80**, con stop 1.25 ATR y RR de 1.0 a 3.0. Todas
   las variantes fallaron; el mejor test tuvo PF 0.649 y EV -0.201%.
2. **Long-only de tendencia amplia**, para separar la posible deriva alcista de
   BTC de los shorts. Se exigió cierre sobre EMA200, EMA50 sobre EMA200 y
   ruptura de 20/40 velas de 4h. Se probaron RR fijos y trailing Chandelier de
   2.5/3/4 ATR. Ninguna variante supera train+validación+test. Los trailing
   tuvieron PF test 0.107–0.266.

La segunda hipótesis responde a una razón económica válida, pero su fallo
reciente demuestra que no basta. La rentabilidad aislada de train/validación
no es evidencia porque revierte en el test.

## Decisión operativa

No se promoverá una estrategia de precio sola, ni se seguirán ajustando RR,
EMAs o sesiones para buscar un resultado verde retrospectivo. La siguiente
familia será `microstructure-conditioned`: tendencias o reversión sólo cuando
el libro top-10, spread, imbalance, flujo agresor y coste/fill estimado
presenten el patrón medido en Polymarket Perps. El capturador público ya
recolecta dichas variables; se necesitan al menos 45 días para validar la
hipótesis sin inventar datos.

No se afectó AutoBTC ni se enviaron órdenes Perps.
