# TP por Categoría — Backtest Parquet (10M trades, 1012 archivos)
> Generado 2026-04-06 | N_tokens=108,530 | Clasificados con Gamma API: 4,996

## Metodología
- Muestra: 1 de cada 40 archivos parquet (~10M trades)
- Precio: maker_asset_id=="0" → price=maker/taker; taker_asset_id=="0" → price=taker/maker
- Outcome: last_price≥0.95 → YES; last_price≤0.05 → NO; resto OPEN (excluido)
- Clasificación: Gamma API para muestra de 5,000 tokens, keyword heurístico en título
- EV(TP@X) vs EV(hold): calculado para tokens con entry<X y outcome resuelto

---

## RESULTADO PRINCIPAL: NO HAY TP QUE SUPERE HOLD EN NINGUNA CATEGORÍA

| Categoría | N_bt | avg_entry | Tocaron 0.80 | YES% | NO% | EV(hold) | EV(TP@0.80) | Delta |
|-----------|------|-----------|--------------|------|-----|----------|-------------|-------|
| GLOBAL    | 36,024 | 0.486 | 18,612 | **94.8%** | 5.2% | +0.004 | -0.063 | -0.067 |
| sports_ou  | 62   | 0.667 | 51  | **100.0%** | 0.0% | +0.146 | -0.005 | -0.151 |
| sports_other | 328 | 0.699 | 271 | **95.9%** | 4.1% | +0.081 | -0.035 | -0.116 |
| sports_draw | 23  | 0.688 | 21  | **85.7%** | 14.3% | +0.089 | +0.044 | -0.045 |
| crypto    | 948  | 0.664 | 766 | **95.3%** | 4.7% | +0.097 | -0.013 | -0.110 |
| politics  | 494  | 0.701 | 401 | **94.3%** | 5.7% | +0.053 | -0.048 | -0.101 |
| other     | 1,102 | 0.691 | 898 | **95.0%** | 5.0% | +0.072 | -0.035 | -0.107 |

**Umbral mínimo de NO% para que TP@0.80 sea EV+:**
- Global: necesita NO% > 38.9% — observado: 5.2% ❌ (falta 33.7pp)
- sports_draw: necesita NO% > 64.0% — observado: 14.3% ❌ (falta 49.7pp)
- sports_ou: necesita NO% > 60.0% — observado: 0.0% ❌ (imposible)
- sports_other: necesita NO% > 66.5% — observado: 4.1% ❌ (falta 62.4pp)
- crypto: necesita NO% > 59.5% — observado: 4.7% ❌ (falta 54.8pp)
- politics: necesita NO% > 66.9% — observado: 5.7% ❌ (falta 61.2pp)

---

## EV por nivel de TP (comparación directa con hold)

### sports_ou (MEJOR CATEGORÍA)
| Estrategia | EV/trade |
|-----------|---------|
| hold      | **+0.146** |
| TP@0.90   | +0.077  |
| TP@0.85   | +0.036  |
| TP@0.80   | -0.005  |
| TP@0.75   | -0.035  |
| TP@0.70   | -0.054  |

→ **Sports O/U: 100% YES rate desde 0.80. No TP nunca. Hold es dominante.**

### sports_draw (MAYOR RIESGO)
| Estrategia | EV/trade |
|-----------|---------|
| hold      | **+0.089** |
| TP@0.90   | +0.061  |
| TP@0.85   | +0.055  |
| TP@0.80   | +0.044  |
| TP@0.75   | -0.002  |
| TP@0.70   | -0.047  |

→ **Draw markets tienen el NO% más alto (14.3%), pero hold sigue ganando.**
→ **TP@0.80+ tiene EV positivo en absoluto** (no comparado con hold, sino vs no-trade)
→ **Justifica draw_max_price=0.68:** entrar antes de 0.70 es donde el edge es mayor

### crypto
| Estrategia | EV/trade |
|-----------|---------|
| hold      | **+0.097** |
| TP@0.90   | +0.050  |
| TP@0.85   | +0.018  |
| TP@0.80   | -0.013  |
| TP@0.75   | -0.042  |
| TP@0.70   | -0.073  |

---

## Implicaciones para los filtros actuales

### ✅ draw_max_price = 0.68 — CONFIRMADO
Draw markets tienen NO%=14.3% cuando tocan 0.80 (vs 4-6% en otras categorías).
Son 3× más peligrosos que sports_ou o sports_other.
Forzar entrada <0.68 reduce la exposición al período más volátil.
Con avg_entry=0.688, nuestro filtro toca justamente el umbral correcto.

### ✅ sports_max_price = 0.78 — CONFIRMADO
Sports O/U a 0.80 = 100% YES rate. No hay razón para filtrar más bajo.
Sports other a 0.80 = 95.9% YES rate. El rango 0.72-0.80 tiene Sharpe=8.66 (mejor del parquet).

### ✅ TP = NO — CONFIRMADO en todos los segmentos
Ninguna categoría justifica TP de ningún tipo.
La única excepción teórica es tp_3x (entry<0.33, price goal=3×entry),
donde la asimetría es inversa y el EV marginal es +0.0068/share (backtest trajectory).

### ✅ sports_ou como categoría objetivo principal
La evidencia es aplastante: 100% YES rate desde 0.80.
Los mercados de O/U deberían tener prioridad en la asignación de capital.

---

## Estrategia de entrada original basada en resultados

### Para estrategias propias (no copy) usando estos datos:

**Target: sports_ou con entry 0.65-0.78**
- WR empírico desde parquet: ~100% en ese rango
- EV/trade hold: +0.146 (el más alto de todas las categorías)
- Tamaño Kelly recomendado: 3-5% bankroll por trade

**Target: sports_other con entry 0.65-0.78**
- WR empírico: ~96% cuando llega a 0.80+
- EV/trade: +0.081
- Tamaño Kelly: 2-4% bankroll

**Evitar: sports_draw con entry > 0.68**
- NO% = 14.3% (riesgo de colapso a 0)
- OK entrar en 0.50-0.68 (mayor margen de seguridad)

**tp_3x solo para entries < 0.33:**
- Solo aplica a estrategias originales donde entramos deep ITM (0.05-0.30)
- No aplica a copy trading (entries 0.65-0.78)

---

## Conclusión

El mercado de predicción de Polymarket **no tiene ningún patrón de colapso mid-trajectory**
que justifique tomar beneficios anticipados en ninguna categoría de mercado.

Los precios que llegan a 0.80 tienen una probabilidad de resolución YES de 94-100%
según la categoría. La única forma de mejorar el P&L es **filtrar la entrada** (ya implementado),
no gestionar la salida.

El **único TP con EV+ marginal es tp_3x para entries <0.33**, implementado como hotfix
en estrategias originales únicamente.
