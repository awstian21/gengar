# Evaluación inicial de Kronos para Gengar Perps

Fecha: 2026-10-07. Estado: útil para investigación; no apto como señal directa.

## Qué se evaluó

Se clonó `shiyu-coder/Kronos` fuera del repositorio activo y se ejecutó
`Kronos-mini` en CPU contra 30 puntos temporales espaciados del histórico
BTCUSDT de 15 minutos (2017-08 a 2026-10). Cada punto usó 512 velas de
contexto, horizonte de una vela, cuatro muestras y coste total de 0.13%.

| Métrica | Resultado |
| --- | ---: |
| Acierto direccional | 50.0% |
| Correlación forecast/retorno | -0.173 |
| EV direccional neto | -0.132% por operación |
| Fracción neta positiva | 23.3% |

La prueba es una calibración inicial pequeña, no una validación de
rentabilidad. Aun así basta para rechazar conectar el forecast zero-shot a
órdenes: no supera coste ni una línea base de moneda al aire.

## Uso que sí tiene sentido

Kronos puede generar una distribución de retornos para una capa de
**abstención y régimen**, siempre fuera del hot path. Sólo se volverá a probar
cuando existan datos nativos de Perps que permitan condicionar su forecast por
spread, depth, imbalance, flujo agresor y fill. Si se hace fine-tuning, la
separación train/validation/test seguirá siendo cronológica y la última
ventana quedará intacta.

El adaptador `research/kronos_btc_research_gate.py` no carga credenciales, no
importa ejecución y no puede enviar órdenes.

Fuente: [Kronos en GitHub](https://github.com/shiyu-coder/Kronos), licenciado
bajo MIT. Su README advierte que sus predicciones son señales crudas y que un
sistema robusto requiere evaluación y construcción de cartera adicionales.
