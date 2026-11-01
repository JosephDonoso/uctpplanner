"""Exportación del resultado al JSON del ecosistema y métricas de la solución.

El JSON exportado mantiene el esquema descrito en ``docs/ESTRUCTURA_JSON_UCTP.md``
y que consumen Apps Script (``appscript/``) y el editor web: el horario
generado queda en ``horario_predefinido`` de cada clase y la asignación de
estudiantes a paralelos en ``recursos.estudiantes``.
"""

from __future__ import annotations

import json
from pathlib import Path

from uctp.domain import Instance, Solution
from uctp.metrics import measure_solution

from .entrada import BLOQUES_POR_DIA, HORAS_POR_BLOQUE, _como_bool

DIAS = ["Lu", "Ma", "Mi", "Ju", "Vi"]
BLOQUES = ["1-2", "3-4", "5-6", "7-8", "9-10", "11-12", "13-14"]
TIPOS = {"Cát": "Cát", "Cat": "Cát", "Ay.": "Ay.", "Ay": "Ay.", "Lab": "Lab", "Tal": "Tal"}


def metricas(instancia: Instance, solucion: Solution, alfa: float) -> dict:
    """Desbalance, insatisfacción, FO y choques con las definiciones del manuscrito.

    ``desbalance`` (R_imb) e ``insatisfaccion`` (R_dis) son las razones respecto
    de sus referencias (CV ideal 0,10 y ventana ideal 4); ``fo`` es
    R_imb^alfa * R_dis, igual que ``calc_fo_new`` del planificador original y
    ``evaluar_fo.gs``.
    """
    medidas = measure_solution(instancia, solucion, alpha=alfa)["metrics"]
    return {
        "desbalance": medidas["R_imb"],
        "insatisfaccion": medidas["R_dis"],
        "fo": medidas["F"],
        "fo_ref": medidas["F_ref"],
        "choques": medidas["conflicts"],
    }


def _restricciones_teoricas(instancia: Instance, claves: frozenset) -> list[dict]:
    resultado = []
    for c, curso in enumerate(instancia.courses):
        for p, paralelo in enumerate(curso.sections):
            marcadas = [k for k in range(len(paralelo.lectures)) if (c, p, k) in claves]
            if not marcadas:
                continue
            base = {"codigo_asignatura": curso.course_id, "paralelo": paralelo.section_id}
            if len(marcadas) == len(paralelo.lectures):
                resultado.append(base)
            else:
                resultado.extend({**base, "clase": k + 1} for k in marcadas)
    return resultado


def a_json(
    instancia: Instance,
    datos: dict,
    solucion: Solution,
    *,
    max_carga_diaria_horas: int,
    institucion: str,
    semestre: str,
) -> dict:
    """Serializa dominio + solución al esquema del ecosistema."""
    bloque_de_clase = {}
    for (c, p, k, b), valor in solucion.X.items():
        if valor == 1:
            bloque_de_clase.setdefault((c, p, k), b)

    asignaturas = []
    for c, (curso, registro) in enumerate(
        zip(instancia.courses, datos["eventos"]["asignaturas"], strict=True)
    ):
        paralelos = []
        for p, (paralelo, reg_paralelo) in enumerate(
            zip(curso.sections, registro.get("paralelos", []), strict=True)
        ):
            clases = []
            for k, (clase, reg_clase) in enumerate(
                zip(paralelo.lectures, reg_paralelo.get("clases", []), strict=True)
            ):
                tipo = TIPOS[reg_clase["tipo"]]
                salida = {"tipo": tipo}
                b = bloque_de_clase.get((c, p, k))
                if b is not None:
                    salida["horario_predefinido"] = {
                        "dia": DIAS[b // BLOQUES_POR_DIA],
                        "bloque": BLOQUES[b % BLOQUES_POR_DIA],
                    }
                salida["maestros"] = (
                    None
                    if tipo == "Ay."
                    else [instancia.teachers[t].teacher_id for t in clase.teacher_indices]
                )
                clases.append(salida)
            paralelos.append(
                {
                    "codigo": paralelo.section_id,
                    "maestros": [str(m) for m in reg_paralelo.get("maestros", []) or []],
                    "restriccion_teoricas": str(reg_paralelo.get("restriccion_teoricas") or "none"),
                    "clases": clases,
                }
            )
        nivel = registro.get("curso") or {}
        asignaturas.append(
            {
                "codigo": curso.course_id,
                "nombre": str(registro.get("nombre") or ""),
                "curso": {
                    "carrera": str(nivel.get("carrera") or ""),
                    "semestre": str(nivel.get("semestre") or ""),
                },
                "paralelos": paralelos,
            }
        )

    maestros = []
    for profesor in instancia.teachers:
        disponibilidad = []
        for d, dia in enumerate(DIAS):
            disponibilidad.append(
                {
                    dia: [
                        1 if d * BLOQUES_POR_DIA + i in profesor.available_blocks else 0
                        for i in range(BLOQUES_POR_DIA)
                    ]
                }
            )
        maestros.append({"nombre": profesor.teacher_id, "disponibilidad": disponibilidad})

    reglas = {
        str(item.get("nombre", "")).strip().lower(): item
        for item in datos.get("restricciones", {}).get("PROFESORES", []) or []
        if isinstance(item, dict)
    }
    por_defecto = max(1, max_carga_diaria_horas // HORAS_POR_BLOQUE)
    profesores = []
    for profesor in instancia.teachers:
        regla = reglas.get(profesor.teacher_id.strip().lower(), {})
        respeta_diaria = _como_bool(regla.get("respeta_max_carga_diaria"), True)
        respeta_semanal = _como_bool(regla.get("respeta_max_carga_semanal"), True)
        semanal = regla.get("max_carga_semanal", "default")
        profesores.append(
            {
                "nombre": profesor.teacher_id,
                "respeta_max_carga_diaria": respeta_diaria,
                "max_carga_diaria": profesor.max_daily_load if respeta_diaria else por_defecto,
                "respeta_max_carga_semanal": respeta_semanal,
                "max_carga_semanal": profesor.max_days
                if respeta_semanal and str(semanal).strip().lower() != "default"
                else "default",
            }
        )

    por_estudiante: dict[int, list[tuple[int, int]]] = {}
    for (s, c, p), valor in solucion.Y.items():
        if valor == 1:
            por_estudiante.setdefault(s, []).append((c, p))
    estudiantes = []
    for s, estudiante in enumerate(instancia.students):
        estudiantes.append(
            {
                "id": estudiante.student_id,
                "asignaturas": [
                    {
                        "codigo": instancia.courses[c].course_id,
                        "paralelo": instancia.courses[c].sections[p].section_id,
                    }
                    for c, p in sorted(por_estudiante.get(s, []))
                ],
            }
        )

    return {
        "metadatos": {"institucion": institucion, "semestre": semestre},
        "restricciones": {
            "MAX_CARGA_DIARIA": int(max_carga_diaria_horas),
            "MAX_CARGA_BLOQUE": int(instancia.max_block_load),
            "CLASES_TEORICAS_DIAS_DISTINTOS": _restricciones_teoricas(
                instancia, instancia.distinct_day_lectures
            ),
            "CLASES_TEORICAS_SEPARADAS_1_DIA": _restricciones_teoricas(
                instancia, instancia.separated_day_lectures
            ),
            "PROFESORES": profesores,
        },
        "tiempos": {"dias": list(DIAS), "bloques": list(BLOQUES)},
        "eventos": {"tipo_clases": ["Cát", "Ay.", "Lab", "Tal"], "asignaturas": asignaturas},
        "recursos": {"maestros": maestros, "estudiantes": estudiantes},
    }


def exportar_json(ruta: str | Path, documento: dict) -> None:
    """Escribe el JSON exportado (UTF-8, indentado)."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as archivo:
        json.dump(documento, archivo, ensure_ascii=False, indent=2)
