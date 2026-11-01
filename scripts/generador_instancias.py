"""Generador de instancias sintéticas (generador calibrado del manuscrito).

Usa `uctp.generation`, el generador con el que se construyeron los 250
datasets del manuscrito: un programa de 30 asignaturas en seis niveles,
docentes asignados por paralelo con cargas heterogéneas y el grupo BASE
calibrado con la instancia institucional. Cada candidato se acepta solo si se
puede construir un horario institucionalmente factible (igual que en el
manuscrito) y se exporta en el formato JSON del ecosistema (editor web,
Apps Script y UCTPPlanner.py).

Ejemplo:
    python scripts/generador_instancias.py --config config/config.generador.json
    python scripts/generador_instancias.py --config config/config.generador.json --grupo Offer-High --seed 7
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import fields, replace
from pathlib import Path
from typing import Any, Dict, Optional

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from uctp.generation.cli import _accept_candidate  # noqa: E402
from uctp.generation.instance_generator import generate_instance  # noqa: E402
from uctp.generation.parameters import GROUP_PARAMETERS, DatasetGroup, GenerationOptions  # noqa: E402

HORAS_POR_BLOQUE = 2

# Nombre en el config -> campo de GenerationOptions.
PARAMETROS = {
    "cursos_por_nivel": "courses_per_level",
    "estudiantes": "student_count",
    "media_carga_estudiante": "student_load_mean",
    "de_carga_estudiante": "student_load_sd",
    "ubicacion_paralelos": "section_mean",
    "de_paralelos": "section_sd",
    "media_clases_semanales": "weekly_lectures_mean",
    "de_clases_semanales": "weekly_lectures_sd",
    "de_muestreo_curricular": "curricular_sampling_sd",
    "decaimiento_nivel": "level_decay",
    "prob_disponibilidad": "availability_probability",
    "prob_preasignacion": "preassignment_probability",
    "max_carga_diaria_bloques": "max_daily_load",
    "media_carga_docente": "teacher_load_mean",
    "de_carga_docente": "teacher_load_sd",
    "max_carga_docente": "teacher_max_load",
    "prob_dos_docentes": "co_teaching_probability",
    "prob_reutilizar_docente": "shared_teacher_probability",
}


def _leer_json(path: Path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def opciones_generacion(config: Dict[str, Any], grupo: Optional[str] = None) -> tuple[GenerationOptions, int]:
    """Parámetros del generador: preset del grupo más los valores del config."""
    nombre = grupo or config.get("grupo", "BASE")
    try:
        grupo_enum = DatasetGroup(nombre)
    except ValueError as error:
        validos = ", ".join(g.value for g in DatasetGroup)
        raise ValueError(f"Grupo desconocido '{nombre}'. Válidos: {validos}.") from error
    ubicacion, de_curricular, indice = GROUP_PARAMETERS[grupo_enum]
    opciones = replace(GenerationOptions(), section_mean=ubicacion, curricular_sampling_sd=de_curricular)
    cambios = {}
    for clave, valor in (config.get("parametros") or {}).items():
        if clave not in PARAMETROS:
            raise ValueError(f"Parámetro desconocido en config.parametros: {clave}")
        campo = PARAMETROS[clave]
        cambios[campo] = tuple(valor) if campo == "courses_per_level" else valor
    opciones = replace(opciones, **cambios)
    opciones.validate()
    return opciones, indice


def al_formato_del_ecosistema(datos: Dict[str, Any], config: Dict[str, Any], semilla: int, grupo: str) -> Dict[str, Any]:
    """Agrega metadatos y expresa la carga diaria como lo esperan el editor y el planificador.

    El generador del manuscrito guarda el límite diario en bloques; el
    ecosistema usa ``MAX_CARGA_DIARIA`` en horas PUCV (bloques x 2) y el límite
    por profesor en bloques dentro de ``restricciones.PROFESORES``.
    """
    bloques = int(datos["restricciones"]["MAX_CARGA_DIARIA"])
    metadatos = dict(config.get("metadatos") or {})
    metadatos.setdefault("institucion", "Instancia sintética")
    metadatos.setdefault("semestre", "")
    metadatos["generador"] = f"uctp.generation (grupo {grupo}, semilla {semilla})"
    restricciones = {
        "MAX_CARGA_DIARIA": bloques * HORAS_POR_BLOQUE,
        "MAX_CARGA_BLOQUE": datos["restricciones"]["MAX_CARGA_BLOQUE"],
        "CLASES_TEORICAS_DIAS_DISTINTOS": [],
        "CLASES_TEORICAS_SEPARADAS_1_DIA": [],
        "PROFESORES": [
            {
                "nombre": profesor["nombre"],
                "respeta_max_carga_diaria": True,
                "max_carga_diaria": bloques,
                "respeta_max_carga_semanal": True,
                "max_carga_semanal": "default",
            }
            for profesor in datos["recursos"]["maestros"]
        ],
    }
    return {
        "metadatos": metadatos,
        "restricciones": restricciones,
        "tiempos": datos["tiempos"],
        "eventos": {"tipo_clases": ["Cát", "Ay.", "Lab", "Tal"], "asignaturas": datos["eventos"]["asignaturas"]},
        "recursos": datos["recursos"],
    }


def generar_instancia(
    config: Dict[str, Any],
    semilla_externa: Optional[int] = None,
    grupo: Optional[str] = None,
    verbose: bool = False,
) -> Dict[str, Any]:
    """Genera una instancia aceptada a partir de la semilla dada.

    Prueba semillas consecutivas (semilla, semilla + 1, ...) hasta que un
    candidato admite un horario institucionalmente factible, como el comando
    del manuscrito; con la misma semilla y grupo se obtiene la misma instancia.
    """
    semilla = semilla_externa if semilla_externa is not None else int(config.get("seed", 1))
    opciones, indice = opciones_generacion(config, grupo)
    nombre_grupo = grupo or config.get("grupo", "BASE")
    reintentos = int(config.get("reintentos_construccion", 20))
    max_candidatos = int(config.get("max_candidatos", 1000))
    for probados in range(max_candidatos):
        candidata = semilla + probados
        datos = generate_instance(opciones, seed=candidata)
        if _accept_candidate(datos, group_index=indice, seed=candidata, retries=reintentos):
            if verbose:
                print(f"Candidata aceptada: semilla {candidata} ({probados} rechazada(s) antes).")
            return al_formato_del_ecosistema(datos, config, candidata, nombre_grupo)
    raise RuntimeError(f"Ninguna de {max_candidatos} candidatas admitió un horario factible.")


def _resolver_salida(config_path: Path, config: Dict[str, Any], salida_arg: Optional[str]) -> Path:
    salida = salida_arg or config.get("output") or "instancia_generada.json"
    salida_path = Path(str(salida))
    if salida_arg is None and not salida_path.is_absolute():
        salida_path = (config_path.parent / salida_path).resolve()
    return salida_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera una instancia UCTP sintética desde un config JSON.")
    parser.add_argument("--config", required=True, help="Ruta al config JSON.")
    parser.add_argument("--output", default=None, help="Ruta de salida del JSON generado.")
    parser.add_argument("--seed", type=int, default=None, help="Semilla; prioritaria sobre la del config.")
    parser.add_argument(
        "--grupo", choices=[g.value for g in DatasetGroup], default=None,
        help="Grupo del manuscrito; prioritario sobre el del config.",
    )
    args = parser.parse_args()

    config_path = Path(args.config).expanduser().resolve()
    if not config_path.exists():
        raise SystemExit(f"No existe el config: {config_path}")
    config = _leer_json(config_path)
    instancia = generar_instancia(config, semilla_externa=args.seed, grupo=args.grupo, verbose=True)
    salida_path = _resolver_salida(config_path, config, args.output)
    salida_path.parent.mkdir(parents=True, exist_ok=True)
    salida_path.write_text(json.dumps(instancia, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    asignaturas = instancia["eventos"]["asignaturas"]
    print("Instancia generada correctamente")
    print(f"Salida: {salida_path}")
    print(f"Asignaturas: {len(asignaturas)}")
    print(f"Paralelos: {sum(len(a['paralelos']) for a in asignaturas)}")
    print(f"Clases: {sum(len(p['clases']) for a in asignaturas for p in a['paralelos'])}")
    print(f"Maestros: {len(instancia['recursos']['maestros'])}")
    print(f"Estudiantes: {len(instancia['recursos']['estudiantes'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
