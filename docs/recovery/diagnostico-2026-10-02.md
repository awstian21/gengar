# Gengar / Polymarket — recuperación local

Fecha: 2 de octubre de 2026. Carpeta inspeccionada: `C:/claude/polybot`.

## Resultado

La base recuperada conserva trabajo reciente y permite ejecutar pruebas unitarias aisladas. **43 pruebas pasan**, con dos avisos de API obsoleta de websockets. Se analizaron sintácticamente 257 archivos Python de `core`, `engine`, `tests` y `research`, sin errores. Esto no certifica el funcionamiento integral del bot, la rentabilidad de sus estrategias ni su compatibilidad actual con servicios externos.

No se arrancaron motores, dashboard, Redis, observadores continuos ni launchers. No se enviaron órdenes, transacciones o notificaciones. La instalación de dependencias sí utilizó Internet; las pruebas bloquearon conexiones y procesos hijos.

## Estado conservado

- HEAD: `c7fdb2b`, 26 de abril de 2026. El árbol de trabajo es la base de recuperación, incluyendo archivos nuevos.
- Git registra 47 archivos seguidos modificados y 4.424 archivos no seguidos al expandir todas las carpetas; esta cifra incluye material de `.claude/worktrees` y no equivale a 4.424 módulos activos.
- No hubo checkout, reset, limpieza, commit, eliminación ni sustitución del entorno recuperado.
- El inventario Git antes/después conserva exactamente las mismas entradas. Los tres archivos editados ya eran no seguidos; por eso el inventario no refleja su cambio de contenido.
- Se conservaron copias previas de esos tres archivos. Durante las pruebas, los hashes de los 257 archivos originales permanecieron intactos.
- No se encontraron `AGENTS.md` o `CLAUDE.md` aplicables en los ancestros inspeccionados y el proyecto. La ficha de recuperación y el diseño TradFi se leyeron como contexto histórico.
- `.env` existe, pero no se leyó ni copió su contenido. No se cambiaron credenciales ni configuración de trading.
- El proyecto de prop firms/MetaTrader permanece fuera de este trabajo. TradFi aquí designa contratos de Polymarket sobre oro, petróleo y acciones.

## Qué está comprobado

| Área | Evidencia local |
|---|---|
| Observador | Normalización de eventos y trades, filtro BTC 5m/15m, baseline, detección, persistencia y deduplicación con respuestas simuladas |
| AutoBTC | Generación de slugs, selección de modo piloto con configuración explícita y rechazo del modo piloto cuando dry-run está activo |
| Ejecución | Adaptador FOK probado con clientes ficticios; aceptación y rechazo |
| Reportes | Liquidación, PnL, resumen diario y formato de alertas |
| Copy observer | Métricas de slippage/latencia y clasificación |
| TradFi Polymarket | Selección de contratos diarios, fechas, ticks, horario ET, parser de precios y paper locks |
| Wallet research | Cálculos de cashflow y reglas de clasificación con fixtures |

Estos tests no prueban conectividad, liquidez, autenticación, ejecución real ni resultados económicos. El nuevo entorno de pruebas usa Python 3.11; el recuperado fue creado con Python 3.14.3. No son entornos equivalentes.

## Correcciones realizadas

1. `engine/agents/market_intelligence_observer.py`: sustitución de `D:/Obsidian/...` por `C:/Obsidian/GengarVault`, con override `GENGAR_VAULT_PATH`. Estado, eventos y heartbeat ahora se anclan al directorio del proyecto, independientemente del directorio de lanzamiento. Se comprobó que `C:/Obsidian/GengarVault/80_ops` existe; no se escribió en él.
2. `tests/test_market_intelligence_observer.py`: pruebas de rutas y ciclo de observación sin API real.
3. `tests/test_live_pilot_limits.py`: configuración explícita y temporal de `dry_run=False` para probar únicamente el constructor con cliente ficticio. La prueba original fallaba en un entorno seguro porque dependía del valor ambiental de DRY_RUN. Se agregó la comprobación inversa y se aislaron sus archivos temporales.

No se cambiaron parámetros de estrategia, límites de riesgo ni lógica de envío de órdenes.

## Pendientes concretos

### Prioridad alta: ejecución y contabilidad

- **Orden antes de reserva**: en `engine/modules/auto_btc.py`, alrededor de las líneas 1103–1160, se llama a `submit_fok_buy` antes de `_gb.reserve`. Si el presupuesto ya no alcanza tras una orden aceptada, el código retorna antes de persistir la posición. Requiere reservar antes del envío, liberar en rechazo y probar reconciliación/persistencia ante fallos.
- **SDK mezclado**: `core/polymarket_execution.py` espera `place_market_order` y crea `polymarket.SecureClient`; `engine/live_pilot.py` aún entrega `py_clob_client.ClobClient`. Otros módulos y endpoints del dashboard también siguen usando el cliente anterior. No se verificó compatibilidad con la API remota ni se creó un cliente autenticado.
- `engine/main.py` produce efectos al importarse: lock PID, log y ajustes del temporizador. No debe utilizarse como prueba de importación indiscriminada.

### Entorno y dependencias

- El `venv/pyvenv.cfg` recuperado apunta a `C:/Users/W10/.../Python314` y documenta creación en `D:/claude/polybot/venv`. Se conservó intacto; se creó un entorno nuevo separado para tests.
- `requirements.txt` no declara todas las dependencias importadas: por ejemplo `py-clob-client`, `fastapi`, `yfinance`, `scikit-learn` y pytest. El paquete `polymarket-client==0.6.0` figura en requirements, pero no apareció entre las distribuciones del venv recuperado inspeccionado. Falta reconstruir un entorno completo y fijar versiones verificadas.
- Los dos avisos de websockets corresponden a `WebSocketClientProtocol` y `websockets.legacy`. Las pruebas no cubren el protocolo en vivo.
- `engine/tradfi_paper.py` se describe como libre de credenciales, pero sus módulos importan `core.config`, que exige claves y datos de Telegram al importarse. Separar la configuración pública/paper de la autenticada.

### Rutas antiguas y datos

- `engine/modules/ml_crypto_predictor.py`: rutas de modelo y parquet hacia D: y el usuario W10.
- `engine/modules/ws_broadcaster.py`: journals, XP, logs y snapshots públicos hacia D:.
- `dashboard/gengar_terminal.py` y `scripts/sync_public_data.py`: rutas hacia D:.
- `start_engine.ps1`, `start.bat`, `restart_engine.bat`, `brain/run_brain.bat`, `research/run_discovery.bat`: carpeta o intérprete antiguos. El launcher PowerShell además detiene procesos y trunca logs; no se ejecutó.
- Otros scripts de investigación, ventas y redemption conservan rutas antiguas. No se aplicó un reemplazo masivo: algunas rutas describen fuentes externas que aún deben identificarse.
- `research/market_intelligence` conserva estado, pools y primeras entradas hasta agosto. No se reiniciaron ni modificaron esos archivos. El observador solicita solo 100 eventos por consulta y no pagina: después de una interrupción larga no garantiza recuperar todos los eventos omitidos.
- `C:/gengar-data/normalized` existe, pero no se demostró equivalencia entre sus datasets y las fuentes históricas. No se cambió el origen del entrenamiento ni se cargó el pickle recuperado.

### Dashboard

Existe frontend Next.js con lockfile y artefactos recuperados. `next.config.mjs` dirige `/bot` y `/engine` al puerto 8000 y los hooks esperan `/ws/stream`; un comentario menciona la capa compatible de gengar-pro. Falta verificar el contrato con el backend de esta variante. No se reutilizó `.next`, no se compiló ni arrancó el frontend, y no se activaron endpoints de trading/redemption.

## Repetir las pruebas

Desde `C:/Users/Usuario/Documents/Codex/2026-10-02/gengar-polymarket`:

```powershell
& work/recovery/venv/Scripts/python.exe outputs/test_local_seguro.py
```

El runner copia únicamente fuentes Python a una carpeta nueva en `work/recovery`, limpia variables heredadas, usa valores ficticios, bloquea lectura de `.env`, conexiones, procesos hijos y escrituras fuera de esa carpeta. Permite el socketpair interno de asyncio. No es una sandbox del sistema operativo: está diseñado para los tests revisados, no para ejecutar código arbitrario. Conserva XML de resultados, hashes y logs por ejecución.

`dependencias-pruebas.txt` registra las versiones instaladas para esta ejecución; no sustituye las dependencias completas del producto. `pruebas-locales.txt` contiene el resultado verificable. `rutas-pendientes.txt` recoge coincidencias en código y comentarios; no es un mapa validado de sustituciones.

## Siguiente tramo recomendado

Corregir reserva/persistencia de AutoBTC y unificar el contrato del cliente mediante tests con fallos simulados; después completar configuración paper sin credenciales, migrar rutas con fuentes verificadas y comprobar dashboard con fixtures. Mantener cualquier ejecución real fuera de ese tramo.
