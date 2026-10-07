# GOLD Perps: validación cruzada y Monte Carlo

Fecha: 2026-10-07. Estado: **rechazada para paper y live**.

## Alcance

Se evaluó la estrategia de oro recuperada de prop firms como sistema lineal,
separada de AutoBTC y de los mercados binarios. La regla fija es ruptura
Donchian de 40 velas con EMA 200, sesión 13:00–21:00 UTC, stop de 1.5 ATR y
target causal de 1.5R–2.5R. No hubo búsqueda ni ajuste de parámetros durante
esta validación.

## Datos y costes

| Fuente | Ventana | Uso |
|---|---:|---|
| Aster XAUUSDT, 1h | 7,018 velas | Proxy externo y largo |
| Polymarket Perps GOLD-USD, 1h | 1,423 velas, 2026-08-08 a 2026-10-07 | Cross-check nativo |

La API pública de Polymarket identificó `GOLD-USD` como instrumento 2,commodity, con nocional mínimo de $10, funding horario y apalancamiento máximo
20×. Las comisiones históricas y fills no están disponibles como serie; el
test descuenta 0.045% por lado de fee y 0.02% por lado de slippage. Es una
aproximación conservadora, no una afirmación sobre el fill futuro.

## Resultado

| Fuente / tramo | Trades | PF | Retorno | t-stat | Veredicto |
|---|---:|---:|---:|---:|---|
| Aster proxy, test final | 24 | 1.24 | +1.92% | 0.47 | Insuficiente |
| Polymarket Perps, train | 14 | 0.85 | -0.73% | -0.23 | Negativo |
| Polymarket Perps, test | 5 | 0.40 | -1.14% | -0.83 | Negativo |

El filtro exploratorio de funding extremo no cambió ninguna operación de esta
muestra. No se atribuye edge a ese filtro.

## Monte Carlo

Bootstrap IID de los retornos netos del tramo de test, 10,000 trayectorias:

| Fuente | Operaciones por trayectoria | Probabilidad de terminar positiva | Mediana | P05 retorno | P95 drawdown máximo |
|---|---:|---:|---:|---:|---:|
| Aster proxy | 24 | 66.4% | +1.78% | -4.63% | 6.49% |
| Polymarket Perps nativo | 5 | 18.0% | -1.26% | -2.95% | 2.95% |

La simulación no demuestra alpha: sólo propaga las distribuciones observadas.
El test nativo es pequeño, pero contradice el proxy y no cumple los mínimos
para paper.

## Decisión

No adaptar ni ejecutar la estrategia Donchian/EMA de oro en Polymarket Perps.
La alternativa correcta es capturar primero al menos 45 días adicionales de
velas, libro, trades, funding y costes de orden nativos, y evaluar una nueva
hipótesis pre-registrada. AutoBTC sigue aislado: sus reglas binarias no se
portan a perps.

## Artefactos

- `research/backtest_gold_perp_adaptation.py`
- `research/gold_perps_native_validation.py`
- `research/gold_perps_native_validation_results.json` (output local ignorado)
