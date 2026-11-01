# Uso de `UCTPPlanner.py`

Este archivo ejecuta el flujo completo de planificación con el motor del
manuscrito (`uctp/`, ver `uctp/VENDOR.md`):

1. Carga el dominio desde un JSON UCTP (`src/entrada.py`).
2. Construye un horario inicial institucionalmente factible (matriz de compatibilidad, con reintentos).
3. Asigna estudiantes a paralelos resolviendo el SSP (backtracking con la regla institucional de preinscripción y búsqueda local de ajuste estudiantil).
4. Mejora el horario con Tabu Search, evaluando cada vecino con el SSP (enfoque *Embedded*).
5. Exporta el resultado al JSON del ecosistema (`src/salida.py`), junto con resultados, gráfico y avisos.

La función objetivo es `FO = desbalance^alfa × insatisfacción`, con las mismas
definiciones que el planificador anterior y que `appscript/evaluar_fo.gs`
(desbalance respecto de un CV ideal de 0,10 e insatisfacción respecto de una
ventana ideal de 4).

## Ejecución rápida

```bash
python UCTPPlanner.py --config config/config.modelo.json
python UCTPPlanner.py --config config/config.modelo.json --no-plot --alfa 0.25 --iteraciones-ts 500
```

## Argumentos disponibles

- `--config`: JSON con las secciones de configuración.
- `--json-path`: JSON de dominio de entrada.
- `--output-json`: ruta del JSON exportado.
- `--max-iteraciones`: corridas independientes (`flujo.max_iteraciones`).
- `--iteraciones-ts`: iteraciones de Tabu Search (`uctp.max_iteraciones`).
- `--tiempo-limite`: segundos de optimización (`uctp.tiempo_limite_segundos`).
- `--alfa`: peso del desbalance (`ssp.alfa`).
- `--seed`: semilla de la primera corrida.
- `--no-plot`: no genera el gráfico.

Los argumentos tienen prioridad sobre el config.

## Estructura del archivo de configuración

- `dominio`
  - `json_path`: JSON de entrada.
  - `institucion`, `semestre`: metadatos del JSON exportado.
  - `max_carga_diaria`: horas PUCV por día (cada bloque son 2 horas). `null` usa `restricciones.MAX_CARGA_DIARIA` del JSON.
  - `max_carga_bloque`: clases simultáneas por bloque. `null` usa `restricciones.MAX_CARGA_BLOQUE` del JSON.
- `greedy` (construcción inicial)
  - `asignacion_inteligente`: `true` usa la matriz de compatibilidad; `false`, solo priorización de cursos.
  - `estrategia` (opcional): `"Compatibility Matrix"`, `"Prioritization Only"` o `"Random"`; prevalece sobre `asignacion_inteligente`.
  - `max_reintentos`: reintentos de construcción antes de abortar (500 en el manuscrito).
- `ssp`
  - `alfa`: exponente del desbalance en la FO. El manuscrito selecciona 0,25 en las instancias sintéticas.
  - `busqueda_local`: `true` modela el ajuste de los estudiantes después de la preinscripción; `false` toma la preinscripción como definitiva.
- `uctp` (Tabu Search)
  - `max_iteraciones`: movimientos aceptados.
  - `max_iteraciones_sin_mejora`: parada por estancamiento.
  - `tamaño_vecindario`: vecinos evaluados por iteración (máximo 50).
  - `resolver_ssp`: `true` resuelve el SSP para cada vecino (*Embedded*). `false` mantiene fija la asignación de estudiantes dentro de bloques de `intervalo_ssp` iteraciones y la vuelve a resolver entre bloques (*Decoupled*); sin `intervalo_ssp`, se resuelve solo al inicio y al final.
  - `tiempo_limite_segundos`: límite de tiempo de optimización (sin contar la construcción); `null` sin límite.
- `flujo`
  - `max_iteraciones`: número de corridas independientes con semillas `seed`, `seed+1`, …; se exporta la de menor FO.
- `salida`
  - `ruta_json`: JSON exportado; `null` usa `data/output/<entrada>.generado.json`.
  - `ruta_graficos`: gráfico de la FO por iteración.
  - `ruta_resultados`: se agrega una línea por ejecución con `(desbalance, insatisfaccion, fo, choques, tiempo_ejecucion)` de la mejor solución.
  - `ruta_valores_graficos`: TSV con `corrida`, `iteracion`, `fo_actual` (vecino aceptado) y `mejor_fo`.
  - `ruta_warnings`: avisos (registros descartados del JSON, claves de config obsoletas, reintentos de construcción).
  - `guardar_graficos`, `guardar_resultados`.
- `ejecucion`
  - `seed`: semilla para reproducibilidad.

### Carga diaria docente

`MAX_CARGA_DIARIA` está en horas PUCV; el límite por defecto de cada profesor es
`MAX_CARGA_DIARIA / 2` bloques (8 → 4 bloques, el límite institucional). En
`restricciones.PROFESORES`, `max_carga_diaria` está en bloques, como en el
editor web; si es igual a `MAX_CARGA_DIARIA` se interpreta como el valor por
defecto, y `respeta_max_carga_diaria: false` elimina el límite diario de ese
profesor. `max_carga_semanal` es el máximo de días con clases (`"default"`: 3
días con hasta seis clases semanales, 4 si tiene más).

### Claves del planificador anterior

`greedy.umbral_varianza_aceptable`, `greedy.umbral_compatibilidad_intercurso`,
`uctp.tamaño_lista_tabu`, `uctp.busqueda_guiada` y `uctp.proporcion_guiada` ya
no se usan: el motor aplica los parámetros del manuscrito (tolerancia de CV
0,10, beta 0,25, lista tabú de tamaño √(clases movibles)) y no incluye la
búsqueda guiada. Si aparecen en el config se registran en los avisos. Lo mismo
ocurre con `ssp.cv_ideal` y `ssp.ventana_ideal` distintos de 0,1 y 4.

## Rendimiento

En `data/input/test.json` (70 asignaturas, 1200 estudiantes), 200 iteraciones
de Tabu Search tardan unos 12 s con Numba, frente a unos 260 s del planificador
anterior. Sin Numba el motor funciona igual, pero más lento.
