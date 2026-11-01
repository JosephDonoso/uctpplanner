# Generador de instancias — `scripts/generador_instancias.py`

## Qué hace

Genera una instancia sintética con el **generador calibrado del manuscrito**
(`uctp.generation`) y la escribe en el formato JSON del ecosistema, lista para
`UCTPPlanner.py`, el editor web (`instancias_manuales/`) y Apps Script.

Cada instancia representa un programa de 30 asignaturas en seis niveles
curriculares (plantilla 4, 6, 6, 6, 6, 2 que aproxima los planes de estudio de
la Escuela) y 500 estudiantes. Los docentes se asignan por paralelo (uno, o dos
con probabilidad 0,07) con cargas semanales heterogéneas, y su número resulta
de la demanda docente. El grupo BASE está calibrado con la instancia
institucional: cursos por estudiante, paralelos por curso, clases por paralelo,
bloques docentes no disponibles, bloques por docente y dispersión curricular
coinciden en promedio con los observados.

Un candidato solo se acepta si admite un horario institucionalmente factible
(se prueba la construcción inicial con las tres estrategias). Si no, se prueba
la semilla siguiente. Con la misma semilla y grupo se obtiene siempre la misma
instancia; con `--seed 1` y `--grupo BASE` se obtiene exactamente la instancia
`BASE/instance_001` de los datasets del manuscrito.

## Uso

```bash
python scripts/generador_instancias.py --config config/config.generador.json
python scripts/generador_instancias.py --config config/config.generador.json --grupo Offer-High --seed 7 --output data/input/offer_high.json
```

### Argumentos

- `--config` (requerido): ruta al config JSON.
- `--output`: ruta de salida. Si se omite se usa `output` del config (relativa a la carpeta del config).
- `--seed`: semilla del primer candidato; prioritaria sobre `seed` del config.
- `--grupo`: `BASE`, `Dispersion-Low`, `Dispersion-High`, `Offer-Low` u `Offer-High`; prioritario sobre `grupo` del config.

## Estructura del config

- `seed`, `grupo`, `output`: valores por defecto de los argumentos anteriores.
- `metadatos`: `institucion` y `semestre` que se escriben en el JSON.
- `reintentos_construccion`: reintentos por estrategia al verificar la factibilidad del candidato (20, como en el manuscrito).
- `max_candidatos`: tope de semillas a probar.
- `parametros` (todos opcionales; los valores por defecto son los del manuscrito):

| Clave | Significado | Defecto |
|---|---|---|
| `cursos_por_nivel` | asignaturas por nivel curricular | `[4, 6, 6, 6, 6, 2]` |
| `estudiantes` | estudiantes por instancia | 500 |
| `media_carga_estudiante`, `de_carga_estudiante` | normal (antes de redondear y truncar a 0–9) de asignaturas por estudiante | 3,12 / 1,6 |
| `ubicacion_paralelos`, `de_paralelos` | normal (truncada a 1–4) de paralelos por asignatura | según grupo / 0,8 |
| `media_clases_semanales`, `de_clases_semanales` | normal (truncada a 2–4) de clases semanales por paralelo | 2,59 / 0,7 |
| `de_muestreo_curricular` | dispersión curricular de las asignaturas de cada estudiante | según grupo |
| `decaimiento_nivel` | decaimiento geométrico del nivel base | 0,85 |
| `prob_disponibilidad` | probabilidad de que un bloque docente esté disponible | 0,66 |
| `prob_preasignacion` | probabilidad de intentar preasignar una asignatura completa | 0,10 |
| `max_carga_diaria_bloques` | límite diario docente en bloques | 4 |
| `media_carga_docente`, `de_carga_docente`, `max_carga_docente` | carga semanal objetivo de cada docente (normal truncada a 2–12) | 2 / 3,25 / 12 |
| `prob_dos_docentes` | probabilidad de que un paralelo tenga dos docentes | 0,07 |
| `prob_reutilizar_docente` | probabilidad de que un paralelo reutilice el equipo del anterior | 0,5 |

Los grupos fijan `ubicacion_paralelos` y `de_muestreo_curricular`:

| Grupo | Ubicación de paralelos | Paralelos esperados por asignatura | Dispersión curricular |
|---|---|---|---|
| BASE | 1,17 | 1,49 | 0,31 |
| Dispersion-Low | 1,17 | 1,49 | 0,155 |
| Dispersion-High | 1,17 | 1,49 | 0,465 |
| Offer-Low | 0,36 | 1,19 | 0,31 |
| Offer-High | 1,64 | 1,78 | 0,31 |

Si `parametros` incluye esas claves, prevalecen sobre el grupo.

## Formato de salida

El JSON sigue `docs/ESTRUCTURA_JSON_UCTP.md`. `MAX_CARGA_DIARIA` se escribe en
horas PUCV (8 = 4 bloques) y cada profesor aparece en
`restricciones.PROFESORES` con `max_carga_diaria` en bloques (4). Todas las
clases son de tipo `Cát`; el generador no produce ayudantías ni restricciones de
días para clases teóricas. Los estudiantes traen un paralelo por asignatura
elegido al azar (el planificador no usa ese dato: resuelve la asignación).

## Diferencias con el generador anterior

El generador anterior (tres carreras, 70 asignaturas, 50 docentes fijos con
paralelos asignados al azar) fue reemplazado. `data/input/test.json` es una
instancia producida con él y se mantiene como ejemplo de entrada.
