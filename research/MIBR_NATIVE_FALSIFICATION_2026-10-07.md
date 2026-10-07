# MIBR Perps: falsación del núcleo observable

Fecha: 2026-10-07. Estado: **rechazada**.

Se probó la hipótesis pre-registrada MIBR sobre velas nativas de Polymarket
Perps a 15 minutos. La prueba cubre el núcleo observable: ruptura de 20 velas,
EMA20/80, retorno mínimo de 0.35 ATR, régimen de volatilidad causal y bloqueo
tras pico de volatilidad. La entrada es la apertura siguiente, con stop 1.5
ATR, target 3 ATR, salida máxima 24 velas y coste round-trip de 0.13%.

No se aproximaron imbalance, spread ni funding: no existen snapshots históricos
completos del libro. Esta es una falsación previa: si el núcleo no tiene edge,
no se debe promocionar sólo porque falte un filtro.

| Activo | Barras | OOS trades | PF OOS | EV / trade | t-stat | Monte Carlo P(positivo) |
|---|---:|---:|---:|---:|---:|---:|
| BTC-USD | 4,274 | 18 | 0.66 | -0.096% | -0.83 | 19.8% |
| GOLD-USD | 3,595 | 20 | 0.44 | -0.107% | -1.78 | 3.7% |

El candidato se rechaza para paper y live. El resultado no demuestra que el
libro no aporte información, pero establece que no se puede atribuir alpha a
un filtro de microestructura sin una comparación pareada sobre señales que ya
sean viables.

Artefactos:

- `research/mibr_native_skeleton_backtest.py`
- `research/mibr_native_skeleton_results.json` (output local ignorado)
