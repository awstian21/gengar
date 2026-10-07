# Perps: búsqueda de estrategia desde el cerebro y los PDFs

Fecha: 2026-10-07. Estado: hipótesis pre-registrada; no apta para paper ni
live hasta contar con datos de libro y fills.

## Lo que se descarta

- **AutoBTC BB/StochRSI.** La auditoría existente encuentra EV negativo en
  payoff lineal después de costes. Su edge pertenece a contratos binarios.
- **Donchian 40 + EMA 200 de oro.** Falló tanto en el proxy Aster como en la
  muestra nativa de GOLD-USD Perps.
- **Una estrategia sólo de velas.** La muestra nativa de GOLD-USD tiene 60
  días de velas, pero generó sólo 19 operaciones del candidato; no permite
  descubrir y validar parámetros con rigor.

## Evidencia que sí puede convertirse en una hipótesis

1. `aldridge_hft_practical.txt` propone que una estrategia se active sólo en
   el estado de volatilidad donde sus retornos históricos son positivos y que
   los estados se estimen de forma causal.
2. `avellaneda_stoikov_2008_hft_lob.txt` explica que spread, profundidad e
   inventario determinan el coste y la calidad de un trade. No justifica
   market-making con el bankroll actual, pero sí exige medir el libro antes
   de atribuir edge a una señal.
3. `aronson_evidence_based_ta.txt` advierte contra rebautizar una ruptura
   fallida como estrategia después de ver el resultado. Por eso el candidato
   queda fijado antes de recopilar su muestra nativa.
4. El cerebro de Gengar ya registra que la reversión corta sirve para binarios
   y que los cambios de régimen tras picos de volatilidad requieren cautela.

## Candidato: MIBR — momentum con imbalance y régimen

No es una adaptación de AutoBTC ni del sistema de oro. Es una estrategia
lineal de 15 minutos para BTC-USD o GOLD-USD Perps:

```text
Régimen:
  RV_15m = desviación estándar de retornos 1m de las últimas 15m.
  Operar sólo si RV_15m está entre los percentiles 35 y 85 de las 20d previas.
  Bloquear durante las dos velas siguientes a un salto de RV > percentil 95.

Long:
  retorno 15m >= 0.35 ATR_15m
  cierre rompe el máximo de las 20 velas previas
  EMA20 > EMA80
  imbalance medio top-5 del libro >= +0.10 en 3 de los últimos 5 snapshots
  spread <= percentil 80 causal de 7d
  funding no está por encima del percentil 95 causal de 30d

Short: simétrico.

Salida:
  entrada al ask/bid disponible, stop 1.5 ATR, target 3 ATR, máximo 24 velas;
  si stop y target ocurren en una misma vela, cuenta stop primero.
```

## Por qué ésta es la única candidata razonable ahora

El breakout simple ya fue rechazado. MIBR añade información que las velas no
contienen: coste de cruce, presión disponible cerca del precio y crowding de
funding. El filtro de volatilidad evita operar cuando el parámetro de impacto
y el spread cambian de régimen. Ninguna de esas condiciones se puede probar
de forma retrospectiva con una vela OHLCV.

## Datos y promoción

Capturar para cada instrumento, durante al menos 45 días:

- velas 1m y 15m;
- top-10 del libro cada segundo, con secuencia y timestamp de exchange;
- trades públicos, funding y snapshot de spread;
- coste estimado/fill simulado en cada señal.

División fija: 30 días train y 15 días OOS. Promover a paper sólo con al
menos 80 operaciones OOS, EV neto positivo, PF > 1.10, t-stat >= 1.96 y tres
de cuatro semanas no negativas. Comparar contra el mismo breakout sin filtros
de libro, usando exactamente las mismas ventanas.

JEV puede clasificar `trend`, `range` o `event-risk` sobre ese estado ya
calculado y bloquear operaciones. Nunca define lado, tamaño, stops ni envía
órdenes.
