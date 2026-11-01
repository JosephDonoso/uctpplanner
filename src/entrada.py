"""Lectura del JSON de dominio (formato del ecosistema) para el motor `uctp`.

El motor del paper (paquete `uctp`) recibe el JSON histórico a través de
`uctp.legacy_input.convert_legacy_instance`. Este módulo agrega las reglas
propias del ecosistema que ese conversor no cubre:

* Registros incompletos (asignaturas o paralelos sin código, clases sin tipo)
  se descartan con un aviso, como hacía el planificador original.
* Carga diaria docente: ``MAX_CARGA_DIARIA`` se expresa en horas PUCV y cada
  bloque dura dos horas, así que el límite por defecto es
  ``MAX_CARGA_DIARIA // 2`` bloques (8 horas -> 4 bloques). En
  ``restricciones.PROFESORES``, ``max_carga_diaria`` se expresa en bloques
  (convención del editor web); si es igual a ``MAX_CARGA_DIARIA`` se interpreta
  como el valor por defecto, y ``respeta_max_carga_diaria: false`` elimina el
  límite diario del profesor.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from uctp.domain import Instance
from uctp.instance_io import parse_instance
from uctp.legacy_input import convert_legacy_instance

TIPOS_VALIDOS = ("Cát", "Cat", "Ay.", "Ay", "Lab", "Tal")
BLOQUES_POR_DIA = 7
HORAS_POR_BLOQUE = 2


@dataclass
class DatosEntrada:
    """Instancia para el motor, JSON depurado y avisos de la lectura."""

    instancia: Instance
    datos: dict
    max_carga_diaria_horas: int
    max_carga_bloque: int
    avisos: list[str] = field(default_factory=list)


def _como_bool(valor: Any, defecto: bool = True) -> bool:
    if valor is None:
        return defecto
    if isinstance(valor, bool):
        return valor
    texto = str(valor).strip().lower()
    if texto in ("0", "false", "f", "no", "n"):
        return False
    if texto in ("1", "true", "t", "si", "sí", "s", "yes", "y"):
        return True
    return defecto


def _como_entero(valor: Any) -> int | None:
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return None
    return numero


def depurar(datos: dict) -> tuple[dict, list[str]]:
    """Copia el JSON descartando registros que el planificador no puede usar."""
    datos = copy.deepcopy(datos)
    avisos: list[str] = []
    asignaturas = []
    for asignatura in (datos.get("eventos", {}) or {}).get("asignaturas", []) or []:
        if not isinstance(asignatura, dict) or not str(asignatura.get("codigo") or "").strip():
            avisos.append("Se omitió una asignatura sin código.")
            continue
        paralelos = []
        for paralelo in asignatura.get("paralelos", []) or []:
            if not isinstance(paralelo, dict) or not str(paralelo.get("codigo") or "").strip():
                avisos.append(f"Se omitió un paralelo sin código en {asignatura['codigo']}.")
                continue
            clases = []
            for clase in paralelo.get("clases", []) or []:
                if not isinstance(clase, dict) or clase.get("tipo") not in TIPOS_VALIDOS:
                    avisos.append(
                        f"Se omitió una clase sin tipo válido en {asignatura['codigo']}-"
                        f"{paralelo['codigo']}."
                    )
                    continue
                clases.append(clase)
            paralelo["clases"] = clases
            paralelos.append(paralelo)
        asignatura["paralelos"] = paralelos
        asignaturas.append(asignatura)
    datos.setdefault("eventos", {})["asignaturas"] = asignaturas
    datos.setdefault("recursos", {}).setdefault("maestros", [])
    datos["recursos"]["maestros"] = [
        m for m in datos["recursos"]["maestros"] if isinstance(m, dict) and m.get("nombre")
    ]
    datos["recursos"].setdefault("estudiantes", [])
    return datos, avisos


def _limites_diarios(
    convertido: dict, restricciones: dict, max_horas: int
) -> None:
    """Aplica la regla horas -> bloques a cada profesor del dict convertido."""
    por_defecto = max(1, max_horas // HORAS_POR_BLOQUE)
    profesores = {
        str(item.get("nombre", "")).strip().lower(): item
        for item in restricciones.get("PROFESORES", []) or []
        if isinstance(item, dict)
    }
    for profesor in convertido["teachers"]:
        regla = profesores.get(profesor["id"].strip().lower(), {})
        limite = por_defecto
        if not _como_bool(regla.get("respeta_max_carga_diaria"), True):
            limite = BLOQUES_POR_DIA
        else:
            valor = _como_entero(regla.get("max_carga_diaria"))
            if valor is not None and valor > 0 and valor != max_horas:
                limite = valor
        profesor["max_daily_load"] = limite


def cargar_instancia(
    origen: str | Path | dict,
    *,
    max_carga_diaria: int | None = None,
    max_carga_bloque: int | None = None,
) -> DatosEntrada:
    """Lee el JSON de dominio y construye la instancia del motor.

    Parameters
    ----------
    origen
        Ruta al JSON o el dict ya leído.
    max_carga_diaria
        Horas PUCV por día; si es None se usa ``restricciones.MAX_CARGA_DIARIA``
        del JSON (8 si falta).
    max_carga_bloque
        Clases simultáneas por bloque; si es None se usa
        ``restricciones.MAX_CARGA_BLOQUE`` (15 si falta).
    """
    if isinstance(origen, dict):
        datos_originales = origen
    else:
        with open(origen, encoding="utf-8-sig") as archivo:
            datos_originales = json.load(archivo)
    if not isinstance(datos_originales, dict):
        raise ValueError("La raíz del JSON de dominio debe ser un objeto.")
    datos, avisos = depurar(datos_originales)
    restricciones = datos.setdefault("restricciones", {}) or {}
    horas = max_carga_diaria
    if horas is None:
        horas = _como_entero(restricciones.get("MAX_CARGA_DIARIA"))
    horas = 8 if horas is None or horas <= 0 else horas
    capacidad = max_carga_bloque
    if capacidad is None:
        capacidad = _como_entero(restricciones.get("MAX_CARGA_BLOQUE"))
    capacidad = 15 if capacidad is None or capacidad <= 0 else capacidad
    restricciones["MAX_CARGA_DIARIA"] = horas
    restricciones["MAX_CARGA_BLOQUE"] = capacidad
    try:
        convertido = convert_legacy_instance(datos)
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError(f"JSON de dominio mal formado: {error}") from error
    _limites_diarios(convertido, restricciones, horas)
    instancia = parse_instance(
        convertido,
        max_daily_load=max(1, horas // HORAS_POR_BLOQUE),
        max_block_load=capacidad,
    )
    return DatosEntrada(instancia, datos, horas, capacidad, avisos)
