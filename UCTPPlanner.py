# -*- coding: utf-8 -*-
"""UCTPPlanner: punto de entrada principal del flujo de horarios.

Lee el JSON de dominio, construye un horario inicial factible, asigna
estudiantes a paralelos (SSP) y mejora el horario con Tabu Search usando el
motor `uctp` (versión del manuscrito, ver ``uctp/VENDOR.md``). Exporta el
resultado al mismo JSON que consumen Apps Script y el editor web.
"""

from __future__ import annotations

import argparse
import math
import time
from pathlib import Path
from typing import Any, Dict, Optional

from src.entrada import cargar_instancia
from src.salida import a_json, exportar_json, metricas
from src.uctp_utils import (
    CLAVES_OBSOLETAS,
    configuracion_por_defecto,
    leer_json,
    mezclar_configuraciones,
    registrar_warning_log,
    ruta_json_salida_por_defecto,
)
from uctp.construction import ConstructionFailure, InitialStrategy
from uctp.planner import Approach, SolveOptions, solve

ESTRATEGIAS = {
    "compatibility matrix": InitialStrategy.COMPATIBILITY_MATRIX,
    "matriz de compatibilidad": InitialStrategy.COMPATIBILITY_MATRIX,
    "prioritization only": InitialStrategy.PRIORITIZATION_ONLY,
    "solo priorizacion": InitialStrategy.PRIORITIZATION_ONLY,
    "random": InitialStrategy.RANDOM,
    "aleatoria": InitialStrategy.RANDOM,
}


def _avisos_configuracion(cfg: Dict[str, Any]) -> list[str]:
    """Advierte por claves del planificador anterior que el motor ya no usa."""
    avisos = []
    for seccion, clave, motivo in CLAVES_OBSOLETAS:
        if clave in (cfg.get(seccion) or {}):
            avisos.append(f"Config '{seccion}.{clave}' se ignora: {motivo}")
    ssp = cfg.get("ssp", {})
    if float(ssp.get("cv_ideal", 0.1)) != 0.1 or float(ssp.get("ventana_ideal", 4)) != 4:
        avisos.append(
            "Config 'ssp.cv_ideal'/'ssp.ventana_ideal' distintos de 0.1/4 se ignoran: "
            "el motor usa los valores del manuscrito (0.1 y 4)."
        )
    return avisos


def opciones_desde_config(cfg: Dict[str, Any], semilla: Optional[int]) -> tuple[SolveOptions, list[str]]:
    """Traduce las secciones greedy/ssp/uctp del config a opciones del motor."""
    avisos = []
    greedy = cfg.get("greedy", {})
    ssp = cfg.get("ssp", {})
    uctp_cfg = cfg.get("uctp", {})
    nombre = greedy.get("estrategia")
    if nombre:
        estrategia = ESTRATEGIAS.get(str(nombre).strip().lower())
        if estrategia is None:
            raise ValueError(f"Estrategia de construcción desconocida: {nombre}")
    elif bool(greedy.get("asignacion_inteligente", True)):
        estrategia = InitialStrategy.COMPATIBILITY_MATRIX
    else:
        estrategia = InitialStrategy.PRIORITIZATION_ONLY
    iteraciones = int(uctp_cfg.get("max_iteraciones", 200))
    vecindario = int(uctp_cfg.get("tamaño_vecindario", uctp_cfg.get("tamano_vecindario", 50)))
    if vecindario > 50:
        avisos.append(f"Config 'uctp.tamaño_vecindario'={vecindario} se limita a 50 (máximo del motor).")
        vecindario = 50
    tiempo = uctp_cfg.get("tiempo_limite_segundos")
    comunes = dict(
        strategy=estrategia,
        alpha=float(ssp.get("alfa", 1)),
        max_retries=int(greedy.get("max_reintentos", 500)),
        max_stagnant_iterations=int(uctp_cfg.get("max_iteraciones_sin_mejora", 200)),
        neighborhood_size=vecindario,
        time_limit_seconds=None if tiempo in (None, "", 0) else float(tiempo),
        seed=semilla,
        local_search=bool(ssp.get("busqueda_local", True)),
        trace=True,
    )
    if bool(uctp_cfg.get("resolver_ssp", True)):
        opciones = SolveOptions(approach=Approach.EMBEDDED, iterations_per_search=iteraciones, **comunes)
    else:
        intervalo = int(uctp_cfg.get("intervalo_ssp") or iteraciones)
        bloques = max(1, math.ceil(iteraciones / intervalo))
        opciones = SolveOptions(
            approach=Approach.DECOUPLED,
            iterations_per_search=intervalo,
            search_blocks=bloques,
            total_iteration_limit=iteraciones,
            **comunes,
        )
    return opciones, avisos


def main(configuracion: Optional[Dict[str, Any]] = None):
    """Ejecuta el flujo completo y exporta el resultado.

    Devuelve ``(resultado, trazas, mejores)``: el dict de la mejor corrida
    (solución, métricas, diagnósticos), la traza de FO por iteración de cada
    corrida y la lista de métricas de las corridas que mejoraron la mejor FO.
    """
    tiempo_inicio = time.time()
    cfg = mezclar_configuraciones(configuracion_por_defecto(), configuracion)
    dominio_cfg = cfg.get("dominio", {})
    salida_cfg = cfg.get("salida", {})
    ruta_warnings = str(salida_cfg.get("ruta_warnings", "data/output/warnings_logs.txt"))

    json_path = str(dominio_cfg.get("json_path", "data/input/test.json"))
    entrada = cargar_instancia(
        json_path,
        max_carga_diaria=dominio_cfg.get("max_carga_diaria"),
        max_carga_bloque=dominio_cfg.get("max_carga_bloque"),
    )
    avisos = entrada.avisos + _avisos_configuracion(cfg)
    instancia = entrada.instancia
    print(
        f"Instancia: {len(instancia.courses)} asignaturas, "
        f"{sum(len(c.sections) for c in instancia.courses)} paralelos, "
        f"{len(instancia.teachers)} profesores, {len(instancia.students)} estudiantes."
    )

    semilla = (cfg.get("ejecucion") or {}).get("seed")
    semilla = None if semilla in (None, "") else int(semilla)
    corridas = max(1, int((cfg.get("flujo") or {}).get("max_iteraciones", 1)))

    mejor = None
    trazas = []
    mejores = []
    print("\n--- INICIO DEL FLUJO PRINCIPAL ---")
    for corrida in range(corridas):
        semilla_corrida = None if semilla is None else (semilla + corrida) % 2**32
        opciones, avisos_opciones = opciones_desde_config(cfg, semilla_corrida)
        if corrida == 0:
            avisos.extend(avisos_opciones)
        print(
            f"\n--- CORRIDA {corrida + 1}/{corridas} | {opciones.approach}, "
            f"{opciones.strategy}, alfa={opciones.alpha}, semilla={semilla_corrida} ---"
        )
        try:
            resultado = solve(instancia, opciones, collect_metrics=True)
        except ConstructionFailure as error:
            mensaje = (
                f"Corrida {corrida + 1}: no se pudo construir un horario factible con "
                f"{opciones.max_retries} reintentos ({error})."
            )
            print(mensaje)
            avisos.append(mensaje)
            continue
        diag = resultado.diagnostics
        if diag.get("retries_used"):
            avisos.append(
                f"Corrida {corrida + 1}: la construcción inicial necesitó "
                f"{diag['retries_used']} reintentos."
            )
        inicial = metricas(instancia, resultado.initial_solution, opciones.alpha)
        final = metricas(instancia, resultado.solution, opciones.alpha)
        print(f"F inicial = {inicial['fo']:.4f}, F final = {final['fo']:.4f}")
        print(
            f"Desbalance {final['desbalance']:.4f} | Insatisfacción {final['insatisfaccion']:.4f} | "
            f"Choques {final['choques']} | Iteraciones {diag['completed_iterations']} | "
            f"{diag['optimizer_seconds']:.1f} s | {resultado.stop_reason}"
        )
        trazas.append(
            {"corrida": corrida + 1, "inicial": inicial, "traza": resultado.trace}
        )
        if mejor is None or final["fo"] < mejor["metricas"]["fo"]:
            mejor = {
                "corrida": corrida + 1,
                "semilla": semilla_corrida,
                "solucion": resultado.solution,
                "metricas": final,
                "metricas_iniciales": inicial,
                "diagnosticos": diag,
                "motivo_parada": resultado.stop_reason,
                "opciones": opciones,
            }
            mejores.append(final)

    for aviso in avisos:
        registrar_warning_log(aviso, ruta_warnings)
    if avisos:
        print(f"\n{len(avisos)} aviso(s) registrados en {ruta_warnings}.")
    if mejor is None:
        print("Error: ninguna corrida obtuvo un horario factible.")
        return None, trazas, mejores

    m = mejor["metricas"]
    print("\nResultado Final:")
    print(f"Mejor Solucion Encontrada (F): {m['fo']} (corrida {mejor['corrida']})")
    print("--- FIN DEL FLUJO PRINCIPAL ---")
    tiempo_ejecucion = time.time() - tiempo_inicio
    _postprocesar_y_exportar(mejor, trazas, entrada, cfg, tiempo_ejecucion)
    return mejor, trazas, mejores


def _postprocesar_y_exportar(mejor, trazas, entrada, cfg, tiempo_ejecucion: float) -> None:
    """Guarda resultados, valores y gráfico de la búsqueda, y exporta el JSON final."""
    salida_cfg = cfg.get("salida", {})
    dominio_cfg = cfg.get("dominio", {})
    m = mejor["metricas"]

    filas = []
    for t in trazas:
        filas.append((t["corrida"], 0, t["inicial"]["fo"], t["inicial"]["fo"]))
        mejor_fo = t["inicial"]["fo"]
        for paso in t["traza"]:
            mejor_fo = min(mejor_fo, paso["block_best_F"], paso["current_F"])
            filas.append((t["corrida"], paso["iteration"], paso["current_F"], mejor_fo))

    ruta_valores = salida_cfg.get("ruta_valores_graficos")
    if ruta_valores:
        Path(ruta_valores).parent.mkdir(parents=True, exist_ok=True)
        with open(ruta_valores, "w", encoding="utf-8") as f:
            f.write("corrida\titeracion\tfo_actual\tmejor_fo\n")
            for fila in filas:
                f.write("\t".join(str(v) for v in fila) + "\n")

    if bool(salida_cfg.get("guardar_graficos", True)):
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axs = plt.subplots(2, 1, figsize=(10, 8))
        for t in trazas:
            xs = [f[1] for f in filas if f[0] == t["corrida"]]
            actual = [f[2] for f in filas if f[0] == t["corrida"]]
            mejor_fo = [f[3] for f in filas if f[0] == t["corrida"]]
            etiqueta = f"Corrida {t['corrida']}" if len(trazas) > 1 else None
            axs[0].plot(xs, actual, alpha=0.6, label=etiqueta)
            axs[1].plot(xs, mejor_fo, label=etiqueta)
        axs[0].set_title("FO del vecino aceptado en cada iteración")
        axs[1].set_title("Mejor FO encontrada")
        for ax in axs:
            ax.set_xlabel("Iteración de Tabu Search")
            ax.set_ylabel("FO")
            ax.grid(True, linestyle="--", alpha=0.7)
            if len(trazas) > 1:
                ax.legend()
        fig.suptitle(
            f"Mejor solución: FO {m['fo']:.4f} | desbalance {m['desbalance']:.4f} | "
            f"insatisfacción {m['insatisfaccion']:.4f} | choques {m['choques']}"
        )
        ruta_graficos = str(salida_cfg.get("ruta_graficos", "data/output/graficos_optimizacion.png"))
        Path(ruta_graficos).parent.mkdir(parents=True, exist_ok=True)
        fig.tight_layout()
        fig.savefig(ruta_graficos)
        plt.close(fig)

    if bool(salida_cfg.get("guardar_resultados", True)):
        ruta = str(salida_cfg.get("ruta_resultados", "data/output/results.txt"))
        Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(
                str((m["desbalance"], m["insatisfaccion"], m["fo"], m["choques"], tiempo_ejecucion))
                + "\n"
            )

    ruta_json = salida_cfg.get("ruta_json")
    if ruta_json in (None, ""):
        ruta_json = ruta_json_salida_por_defecto(str(dominio_cfg.get("json_path", "test.json")))
    documento = a_json(
        entrada.instancia,
        entrada.datos,
        mejor["solucion"],
        max_carga_diaria_horas=entrada.max_carga_diaria_horas,
        institucion=str(dominio_cfg.get("institucion", "PUCV - Escuela de Ingeniería en Informática")),
        semestre=str(dominio_cfg.get("semestre", "2025-1")),
    )
    exportar_json(ruta_json, documento)
    print(f"Export JSON generado: {ruta_json}")


def construir_configuracion_desde_args(args: argparse.Namespace) -> Dict[str, Any]:
    configuracion = configuracion_por_defecto()
    if args.config:
        ruta_config = Path(args.config).expanduser().resolve()
        if not ruta_config.exists():
            raise SystemExit(f"No existe el config: {ruta_config}")
        configuracion = mezclar_configuraciones(configuracion, leer_json(ruta_config))
    if args.json_path:
        configuracion.setdefault("dominio", {})["json_path"] = args.json_path
    if args.output_json:
        configuracion.setdefault("salida", {})["ruta_json"] = args.output_json
    if args.max_iteraciones is not None:
        configuracion.setdefault("flujo", {})["max_iteraciones"] = args.max_iteraciones
    if args.iteraciones_ts is not None:
        configuracion.setdefault("uctp", {})["max_iteraciones"] = args.iteraciones_ts
    if args.tiempo_limite is not None:
        configuracion.setdefault("uctp", {})["tiempo_limite_segundos"] = args.tiempo_limite
    if args.alfa is not None:
        configuracion.setdefault("ssp", {})["alfa"] = args.alfa
    if args.seed is not None:
        configuracion.setdefault("ejecucion", {})["seed"] = args.seed
    if args.no_plot:
        configuracion.setdefault("salida", {})["guardar_graficos"] = False
    return configuracion


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Genera, evalúa y optimiza un horario UCTP a partir de un JSON de dominio.",
    )
    parser.add_argument("--config", help="Ruta a un JSON con secciones dominio/greedy/ssp/uctp/flujo/salida.")
    parser.add_argument("--json-path", help="Sobrescribe la ruta del JSON de dominio.")
    parser.add_argument("--output-json", help="Sobrescribe la ruta del JSON exportado.")
    parser.add_argument(
        "--max-iteraciones", type=int, help="Sobrescribe flujo.max_iteraciones (corridas con semillas consecutivas)."
    )
    parser.add_argument("--iteraciones-ts", type=int, help="Sobrescribe uctp.max_iteraciones.")
    parser.add_argument("--tiempo-limite", type=float, help="Sobrescribe uctp.tiempo_limite_segundos.")
    parser.add_argument("--alfa", type=float, help="Sobrescribe ssp.alfa.")
    parser.add_argument("--seed", type=int, help="Semilla de la primera corrida.")
    parser.add_argument("--no-plot", action="store_true", help="Desactiva la generación del gráfico final.")
    args = parser.parse_args()
    main(construir_configuracion_desde_args(args))
