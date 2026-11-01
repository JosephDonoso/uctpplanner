"""Pruebas de compatibilidad del planificador con el formato JSON del ecosistema."""

import copy
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from scripts.generador_instancias import _leer_json, generar_instancia  # noqa: E402
from src.entrada import cargar_instancia  # noqa: E402
from src.salida import BLOQUES, DIAS, a_json, metricas  # noqa: E402
from uctp.planner import SolveOptions, solve  # noqa: E402

CONFIG_GEN = _leer_json(RAIZ / "config" / "config.generador.json")


@pytest.fixture(scope="module")
def sintetica():
    return generar_instancia(CONFIG_GEN, semilla_externa=1)


@pytest.fixture(scope="module")
def resuelta(sintetica):
    entrada = cargar_instancia(sintetica)
    resultado = solve(entrada.instancia, SolveOptions(alpha=0.25, iterations_per_search=20, seed=3))
    return entrada, resultado.solution


def _fo_planificador_original(datos, alfa, cv_ideal=0.1, ventana_ideal=4):
    """FO calculada como calc_fo_new / evaluar_fo.gs, solo desde el JSON exportado."""
    bloque = {(d, b): i * 7 + j for i, d in enumerate(DIAS) for j, b in enumerate(BLOQUES)}
    bloques_paralelo, inscritos = {}, {}
    for a in datos["eventos"]["asignaturas"]:
        for p in a["paralelos"]:
            clave = (a["codigo"], p["codigo"])
            bloques_paralelo[clave] = [
                bloque[(c["horario_predefinido"]["dia"], c["horario_predefinido"]["bloque"])]
                for c in p["clases"]
            ]
            inscritos[clave] = 0
    ventanas, activos, choques = 0.0, 0, 0
    for e in datos["recursos"]["estudiantes"]:
        ocupados = []
        for x in e["asignaturas"]:
            clave = (x["codigo"], x["paralelo"])
            inscritos[clave] += 1
            ocupados += bloques_paralelo[clave]
        if not e["asignaturas"]:
            continue
        activos += 1
        choques += len(ocupados) - len(set(ocupados))
        por_dia = {}
        for b in sorted(ocupados):
            por_dia.setdefault(b // 7, []).append(b % 7)
        total = 0
        for dia in por_dia.values():
            if len(dia) < 2:
                continue
            for i in range(len(dia) - 1):
                v = dia[i + 1] - dia[i] - 1
                total += 7 if v < 0 else v
            if dia[0] <= 3 and dia[-1] >= 4:
                total += 1
        ventanas += ventana_ideal + (total - ventana_ideal) ** 2 if total > ventana_ideal else total
    real = ideal = 0.0
    for a in datos["eventos"]["asignaturas"]:
        cuentas = [inscritos[(a["codigo"], p["codigo"])] for p in a["paralelos"]]
        if len(cuentas) > 1:
            media = sum(cuentas) / len(cuentas)
            real += (sum((n - media) ** 2 for n in cuentas) / len(cuentas)) ** 0.5
            ideal += media * cv_ideal
    r_imb = real / max(ideal, 1e-6)
    r_dis = ventanas / max(activos * ventana_ideal, 1e-6)
    return r_imb, r_dis, r_imb**alfa * r_dis, choques


def test_carga_diaria_en_horas_y_bloques(sintetica):
    datos = copy.deepcopy(sintetica)
    assert datos["restricciones"]["MAX_CARGA_DIARIA"] == 8
    reglas = datos["restricciones"]["PROFESORES"]
    reglas[0]["max_carga_diaria"] = 3
    reglas[1]["respeta_max_carga_diaria"] = False
    reglas[2]["max_carga_diaria"] = 8  # igual a MAX_CARGA_DIARIA: valor por defecto
    profesores = cargar_instancia(datos).instancia.teachers
    assert [p.max_daily_load for p in profesores[:4]] == [3, 7, 4, 4]


def test_salida_conserva_esquema_y_fo(resuelta):
    entrada, solucion = resuelta
    documento = a_json(
        entrada.instancia, entrada.datos, solucion,
        max_carga_diaria_horas=entrada.max_carga_diaria_horas, institucion="X", semestre="Y",
    )
    assert set(documento) == {"metadatos", "restricciones", "tiempos", "eventos", "recursos"}
    clases = [c for a in documento["eventos"]["asignaturas"] for p in a["paralelos"] for c in p["clases"]]
    assert all("horario_predefinido" in c and "maestros" in c for c in clases)
    m = metricas(entrada.instancia, solucion, 0.25)
    r_imb, r_dis, fo, choques = _fo_planificador_original(documento, 0.25)
    assert r_imb == pytest.approx(m["desbalance"])
    assert r_dis == pytest.approx(m["insatisfaccion"])
    assert fo == pytest.approx(m["fo"])
    assert choques == m["choques"]


def test_salida_se_puede_volver_a_cargar(resuelta, tmp_path):
    entrada, solucion = resuelta
    documento = a_json(
        entrada.instancia, entrada.datos, solucion,
        max_carga_diaria_horas=entrada.max_carga_diaria_horas, institucion="X", semestre="Y",
    )
    ruta = tmp_path / "salida.json"
    ruta.write_text(json.dumps(documento, ensure_ascii=False), encoding="utf-8")
    recargada = cargar_instancia(ruta).instancia
    fijas = {
        (c, p, k): clase.preassigned_block
        for c, curso in enumerate(recargada.courses)
        for p, paralelo in enumerate(curso.sections)
        for k, clase in enumerate(paralelo.lectures)
    }
    asignadas = {(c, p, k): b for (c, p, k, b), v in solucion.X.items() if v == 1}
    assert fijas == asignadas
    assert [t.max_daily_load for t in recargada.teachers] == [
        t.max_daily_load for t in entrada.instancia.teachers
    ]


def test_generador_reproducible():
    a = generar_instancia(CONFIG_GEN, semilla_externa=5)
    b = generar_instancia(CONFIG_GEN, semilla_externa=5)
    assert a == b
    assert all(p["max_carga_diaria"] == 4 for p in a["restricciones"]["PROFESORES"])
