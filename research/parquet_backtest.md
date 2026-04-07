# Backtest Estadístico - Filtros de Precio Polymarket

**Fecha de análisis:** 2026-04-06
**Dataset:** 40,454 archivos parquet (~100M trades)
**Muestra:** 203 archivos (1 de cada 200)

---

## 1. Resumen de la Muestra

| Métrica | Valor |
|---------|-------|
| Archivos analizados | 203 |
| Trades totales en muestra | 2,030,000 |
| Proyección dataset completo | ~406,000,000 |
| Trades con precio válido | 2,030,000 (100.0%) |
| Tokens únicos identificados | 89,685 |
| Tokens con resolución YES | 19,847 |
| Tokens con resolución NO | 18,758 |
| Trades con outcome conocido | 965,249 |
| Trades de líderes encontrados | 0 |

---

## 2. Distribución de Precios (Todos los Trades)

| Rango Precio | N Trades | % del Total |
|-------------|----------|-------------|
| 0.00-0.20 | 487,461 | 24.0% |
| 0.20-0.40 | 285,665 | 14.1% |
| 0.40-0.50 | 228,707 | 11.3% |
| 0.50-0.60 | 243,107 | 12.0% |
| 0.60-0.65 | 85,066 | 4.2% |
| 0.65-0.70 | 72,722 | 3.6% |
| 0.70-0.72 | 29,207 | 1.4% |
| 0.72-0.80 | 101,706 | 5.0% |
| 0.80-0.90 | 122,631 | 6.0% |
| 0.90-1.00 | 373,728 | 18.4% |

---

## 3. Win Rate por Bucket de Precio

**Baseline mercado (todos):** WR=51.3% | PnL/trade=+0.0137

> Nota metodológica: WR se calcula sobre trades con resolución conocida (precio del token llegó a ≥0.95 o ≤0.05 en algún trade de la muestra).

| Rango | N Trades | Win Rate | PnL/trade (USDC/share) | Sharpe (est) |
|-------|----------|----------|----------------------|--------------|
| 0.00-0.20 | 399,710 | 1.8% | -0.0195 | -2.29 |
| 0.20-0.40 | 59,652 | 21.6% | -0.0697 | -2.73 |
| 0.40-0.50 | 23,196 | 46.4% | +0.0188 | +0.60 |
| 0.50-0.60 | 22,903 | 61.6% | +0.0723 | +2.37 |
| 0.60-0.65 | 11,682 | 78.0% | +0.1594 | +6.12 |
| 0.65-0.70 | 12,888 | 80.8% | +0.1353 | +5.44 |
| 0.70-0.72 | 6,055 | 85.1% | +0.1449 | +6.46 |
| 0.72-0.80 | 25,942 | 91.1% | +0.1538 | +8.66 |
| 0.80-0.90 | 51,673 | 97.1% | +0.1205 | +11.42 |
| 0.90-1.00 | 351,548 | 99.9% | +0.0240 | +10.33 |

---

## 4. Comparativa de Filtros

| Filtro | Rango | N Trades | Win Rate | PnL/trade | Sharpe (est) |
|--------|-------|----------|----------|-----------|--------------|
| A_anterior | 0.40-0.88 | 146,246 | 78.9% | +0.1095 | +4.75 |
| B_nuevo | 0.65-0.72 | 20,821 | 82.7% | +0.1401 | +5.88 |
| C_control | 0.50-0.80 | 83,251 | 79.4% | +0.1290 | +5.29 |

**Filtro con mayor WR:** B_nuevo (82.7%)
**Filtro con mayor PnL/trade:** B_nuevo (+0.1401)

---

## 5. Análisis Específico del Rango 0.65-0.72 (Filtro B)

| Métrica | Valor |
|---------|-------|
| Trades en rango | 20,821 |
| Resoluciones YES | 17,211 (82.7%) |
| Resoluciones NO | 3,610 (17.3%) |
| Win Rate | 82.7% |
| PnL/trade promedio | +0.1401 USDC/share |
| Precio entrada medio | 0.6866 ± 0.0219 |
| Sharpe estimado | +5.88 |

**EV teórico** (basado en WR y precio medio de entrada 0.687):
- Si WIN (prob=82.7%): +0.313 USDC/share
- Si LOSS (prob=17.3%): -0.687 USDC/share
- **EV neto: +0.1401 USDC/share**

---

## 6. Conclusiones

### 6.1 ¿Validan los datos el filtro 0.65-0.72?

**SI** — El filtro B (0.65-0.72) muestra WR=82.7% vs Filtro A (0.40-0.88) WR=78.9%.
El rango estrecho 0.65-0.72 captura un segmento con mejor performance.

### 6.2 Interpretación por rango de precio

- **0.00-0.20**: WR=1.8% → Edge NEGATIVO | PnL=-0.0195/share
- **0.20-0.40**: WR=21.6% → Edge NEGATIVO | PnL=-0.0697/share
- **0.40-0.50**: WR=46.4% → ~Neutral | PnL=+0.0188/share
- **0.50-0.60**: WR=61.6% → EDGE POSITIVO | PnL=+0.0723/share
- **0.60-0.65**: WR=78.0% → EDGE POSITIVO | PnL=+0.1594/share
- **0.65-0.70**: WR=80.8% → EDGE POSITIVO | PnL=+0.1353/share
- **0.70-0.72**: WR=85.1% → EDGE POSITIVO | PnL=+0.1449/share
- **0.72-0.80**: WR=91.1% → EDGE POSITIVO | PnL=+0.1538/share
- **0.80-0.90**: WR=97.1% → EDGE POSITIVO | PnL=+0.1205/share
- **0.90-1.00**: WR=99.9% → EDGE POSITIVO | PnL=+0.0240/share

### 6.3 Recomendación operacional

- **Mejor PnL/trade:** rango 0.60-0.65 (+0.1594/share, WR=78.0%)
- **Mayor Win Rate:** rango 0.90-1.00 (WR=99.9%, PnL=+0.0240/share)

El filtro B (0.65-0.72) con PnL=+0.1401/trade **tiene EV positivo** según los datos históricos.
Los filtros implementados en el bot están **estadísticamente respaldados** por el dataset.

### 6.4 Limitaciones del análisis

- Muestra: 203/40454 archivos (0.5% del dataset)
- La resolución se infiere por precios extremos en la muestra (no datos de resolución on-chain directos)
- Los trades de líderes pueden estar sub-representados si sus actividades son recientes
- No se captura timing (cuándo comprar vs cuándo resuelve el mercado)
- PnL calculado en USDC/share, no en USDC total (no considera tamaño de posición)

---

## Apéndice: Metodología

### Cálculo de precio de entrada
```
Si maker_asset_id == '0': price = maker_amount / taker_amount
Si taker_asset_id == '0': price = taker_amount / maker_amount
Válido si 0 < price <= 1.0
```

### Determinación de outcome
```
Si max(price_histórico_del_token) >= 0.95 → token resolvió YES
Si min(price_histórico_del_token) <= 0.05 → token resolvió NO
De lo contrario → UNKNOWN (mercado abierto o sin datos suficientes)
```

### PnL por trade (normalizado por share)
```
Si outcome == YES: pnl = 1 - price_entrada  (ganancia neta por share)
Si outcome == NO:  pnl = -price_entrada      (pérdida total)
```

### Sharpe estimado
```
Sharpe = (pnl_mean / pnl_std) * sqrt(252)  # anualizado, asume 252 trades/año
```