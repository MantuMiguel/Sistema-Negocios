"""
Simulación Monte Carlo: repite la jornada muchas veces y resume los resultados.
"""

import csv
import math
import statistics

from parametros import Parametros, ConfigMonteCarlo, escenarios_predefinidos
from modelo import ejecutar_simulacion, calcular_indicadores, ETIQUETAS, INDICADORES_BINARIOS

# Indicadores que se muestran en las tablas (el orden es el de la hoja Resultados del Excel).
CLAVES_RESUMEN = ("recibidos", "atendidos", "pendientes", "espera_admision", "espera_consulta",
                  "tiempo_sistema", "cola_max_admision", "cola_max_consulta",
                  "utilizacion_medicos", "utilizacion_admision",
                  "espera_mayor_umbral", "hay_pendientes",
                  "sin_iniciar_al_cierre")          # extra: también lo calcula YASAI

# Los que se comparan entre escenarios.
CLAVES_COMPARACION = ("atendidos", "pendientes", "espera_admision", "espera_consulta", "tiempo_sistema",
                      "cola_max_consulta", "utilizacion_medicos", "espera_mayor_umbral", "hay_pendientes")

Z_95 = 1.96          # valor de la normal para un intervalo de confianza de 95 %



#  1) Repetir la jornada
def _replicar(params, config, avance):
    """Corre config.n_replicas jornadas. La réplica i usa la semilla (semilla_base + i)."""
    replicas = []
    for i in range(config.n_replicas):
        resultado = ejecutar_simulacion(params, config.semilla_base + i)
        replicas.append(calcular_indicadores(resultado))     # solo guarda los indicadores (ahorra memoria)
        avance(i + 1)
    return replicas


def ejecutar_montecarlo(params, config=None, progreso=None):

    config = config or ConfigMonteCarlo()
    total = config.n_replicas

    def avance(hechas):
        if progreso is not None:
            progreso(hechas, total)

    return _replicar(params, config, avance)



#  2) Estadísticas
def percentil(datos_ordenados, q):
    n = len(datos_ordenados)
    if n == 0:
        raise ValueError("No hay datos para calcular el percentil.")
    posicion = (n - 1) * q / 100.0
    i = int(math.floor(posicion))
    fraccion = posicion - i
    if i + 1 < n:
        return datos_ordenados[i] + (datos_ordenados[i + 1] - datos_ordenados[i]) * fraccion
    return datos_ordenados[i]


def columna(replicas, clave):
    return [r[clave] for r in replicas]


def resumen_estadistico(replicas, claves=None):
    if not replicas:
        raise ValueError("No hay réplicas para resumir.")
    claves = claves or tuple(replicas[0].keys())
    resumen = {}
    for clave in claves:
        datos = sorted(columna(replicas, clave))
        n = len(datos)
        media = statistics.fmean(datos)
        desviacion = statistics.stdev(datos) if n > 1 else 0.0
        error = desviacion / math.sqrt(n)
        resumen[clave] = {
            "n": n,
            "media": media,
            "mediana": statistics.median(datos),
            "desviacion": desviacion,
            "error_estandar": error,
            "ic95_inf": media - Z_95 * error,
            "ic95_sup": media + Z_95 * error,
            "minimo": datos[0],
            "maximo": datos[-1],
            "p5": percentil(datos, 5),
            "p95": percentil(datos, 95),
        }
    return resumen


def tabla_resumen(resumen, claves=CLAVES_RESUMEN):
    encabezados = ("Indicador", "Media", "Mediana", "Desv. est.", "Mínimo", "Máximo", "P5", "P95")
    filas = []
    for clave in claves:
        if clave in resumen:
            s = resumen[clave]
            filas.append((ETIQUETAS[clave], s["media"], s["mediana"], s["desviacion"],
                          s["minimo"], s["maximo"], s["p5"], s["p95"]))
    return encabezados, filas



#  3) Escenarios
def comparar_escenarios(escenarios, config=None, progreso=None):
    config = config or ConfigMonteCarlo()
    por_escenario = config.n_replicas
    total = por_escenario * len(escenarios)
    resultados = {}
    for k, (nombre, params) in enumerate(escenarios.items()):
        def avance(hechas, desplazamiento=k * por_escenario):
            if progreso is not None:
                progreso(desplazamiento + hechas, total)

        replicas = _replicar(params, config, avance)
        resultados[nombre] = {"params": params, "replicas": replicas,
                              "resumen": resumen_estadistico(replicas)}
    return resultados


def diferencia_pareada(replicas_alternativa, replicas_base, clave):
    if len(replicas_alternativa) != len(replicas_base):
        raise ValueError("Los dos escenarios deben tener el mismo número de réplicas.")
    diferencias = [a[clave] - b[clave] for a, b in zip(replicas_alternativa, replicas_base)]
    n = len(diferencias)
    media = statistics.fmean(diferencias)
    error = (statistics.stdev(diferencias) / math.sqrt(n)) if n > 1 else 0.0
    return {"media": media, "ic95_inf": media - Z_95 * error, "ic95_sup": media + Z_95 * error,
            "significativa": (media - Z_95 * error > 0) or (media + Z_95 * error < 0)}


def tabla_comparativa(resultados, claves=CLAVES_COMPARACION):
    nombres = list(resultados.keys())
    encabezados = ("Indicador",) + tuple(nombres)
    filas = []
    for clave in claves:
        filas.append((ETIQUETAS[clave],) + tuple(resultados[n]["resumen"][clave]["media"] for n in nombres))
    return encabezados, filas



#  4) Exportar a CSV (se abre bien en Excel en español)
def _texto(valor, coma_decimal):
    if isinstance(valor, float):
        texto = f"{valor:.6g}"
        return texto.replace(".", ",") if coma_decimal else texto
    return str(valor)


def _guardar_csv(ruta, encabezados, filas, coma_decimal):
    with open(ruta, "w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.writer(archivo, delimiter=";")
        escritor.writerow(encabezados)
        for fila in filas:
            escritor.writerow([_texto(v, coma_decimal) for v in fila])


def guardar_replicas_csv(replicas, ruta, coma_decimal=True):
    claves = list(replicas[0].keys())
    filas = [(i + 1,) + tuple(r[c] for c in claves) for i, r in enumerate(replicas)]
    _guardar_csv(ruta, ["Replica"] + claves, filas, coma_decimal)


def guardar_resumen_csv(resumen, ruta, coma_decimal=True):
    encabezados, filas = tabla_resumen(resumen)
    _guardar_csv(ruta, encabezados, filas, coma_decimal)


def guardar_jornada_csv(resultado, ruta, coma_decimal=True):
    """Tabla de eventos de UNA jornada (un paciente por fila), como la hoja Simulación del Excel."""
    from analisis import estado_paciente
    encabezados = ["Paciente", "Entre llegadas", "Llegada", "Tiempo registro", "Inicio registro", "Fin registro",
                   "Espera admisión", "Tiempo consulta", "Inicio consulta", "Fin consulta", "Espera consulta",
                   "Tiempo en sistema", "Estado al cierre"]
    duracion = resultado.params.duracion
    filas = [(x.id, x.entre_llegada, x.llegada, x.t_registro, x.inicio_registro, x.fin_registro,
              x.espera_admision, x.t_consulta, x.inicio_consulta, x.fin_consulta, x.espera_consulta,
              x.tiempo_sistema, estado_paciente(x, duracion)[0]) for x in resultado.pacientes]
    _guardar_csv(ruta, encabezados, filas, coma_decimal)


def guardar_indicadores_csv(indicadores, ruta, coma_decimal=True):
    """Indicadores de UNA jornada (los de calcular_indicadores)."""
    filas = [(ETIQUETAS.get(clave, clave), valor) for clave, valor in indicadores.items()]
    _guardar_csv(ruta, ["Indicador", "Valor"], filas, coma_decimal)


def guardar_comparacion_csv(resultados, ruta, coma_decimal=True):
    """Medias por escenario + diferencia pareada contra el primero (actual) con su IC 95 %."""
    encabezados, filas = tabla_comparativa(resultados)
    nombres = list(resultados)
    base = resultados[nombres[0]]["replicas"]
    extra = []
    for nombre in nombres[1:]:
        extra += [f"Dif. {nombre}", "IC95 inf", "IC95 sup", "Significativa"]
    filas_completas = []
    for clave, fila in zip(CLAVES_COMPARACION, filas):
        for nombre in nombres[1:]:
            d = diferencia_pareada(resultados[nombre]["replicas"], base, clave)
            fila = fila + (d["media"], d["ic95_inf"], d["ic95_sup"], "Sí" if d["significativa"] else "No")
        filas_completas.append(fila)
    _guardar_csv(ruta, tuple(encabezados) + tuple(extra), filas_completas, coma_decimal)


# --------------------------------------------------------------------------- #
#  Autoprueba: ejecuta este archivo directamente (F5 en Thonny)
# --------------------------------------------------------------------------- #
def autoprueba():
    import os
    import tempfile
    import time

    print("AUTOPRUEBA de montecarlo.py\n" + "=" * 60)
    base = Parametros()
    config = ConfigMonteCarlo(n_replicas=1000, semilla_base=456)

    # 1) Monte Carlo del caso base --------------------------------------------- #
    inicio = time.time()
    replicas = ejecutar_montecarlo(base, config)
    segundos = time.time() - inicio
    assert len(replicas) == 1000
    resumen = resumen_estadistico(replicas)
    print(f"\n1) {len(replicas)} jornadas simuladas en {segundos:.1f} s. Estadísticas (comparables con tu Simulation Output):")
    encabezados, filas = tabla_resumen(resumen)
    print("   " + f"{encabezados[0]:<38}" + "".join(f"{h:>9}" for h in encabezados[1:]))
    for fila in filas:
        print("   " + f"{fila[0]:<38}" + "".join(f"{v:9.3f}" for v in fila[1:]))

    # 2) Coherencia de las estadísticas ----------------------------------------- #
    for clave, s in resumen.items():
        assert s["minimo"] <= s["p5"] <= s["mediana"] <= s["p95"] <= s["maximo"], f"orden de percentiles roto en {clave}"
        assert s["ic95_inf"] <= s["media"] <= s["ic95_sup"]
    for clave in INDICADORES_BINARIOS:
        assert 0.0 <= resumen[clave]["media"] <= 1.0, f"probabilidad fuera de 0 a 1 en {clave}"
    try:
        import numpy as np
        datos = sorted(columna(replicas, "espera_consulta"))
        for q in (5, 25, 50, 95):
            assert abs(percentil(datos, q) - float(np.percentile(datos, q))) < 1e-9
        print("\n2) Percentiles coinciden con numpy y el orden mínimo <= P5 <= mediana <= P95 <= máximo se cumple -> OK")
    except ImportError:
        print("\n2) Orden de percentiles correcto -> OK (numpy no está instalado, se omitió la comparación con numpy)")

    # 3) Reproducibilidad --------------------------------------------------------- #
    otra = ejecutar_montecarlo(base, ConfigMonteCarlo(n_replicas=50, semilla_base=456))
    assert otra == replicas[:50], "con la misma semilla base las primeras 50 réplicas deben ser idénticas"
    print("3) Misma semilla base -> mismas jornadas (reproducible) -> OK")

    # 4) Escenarios con las mismas semillas -------------------------------------------- #
    config_esc = ConfigMonteCarlo(n_replicas=500, semilla_base=456)
    avances = []
    resultados = comparar_escenarios(escenarios_predefinidos(base), config_esc,
                                     progreso=lambda hechas, total: avances.append((hechas, total)))
    assert avances[-1] == (1500, 1500), "la barra de progreso debe llegar al 100 %"
    nombres = list(resultados.keys())
    print("\n4) Comparación de escenarios (500 jornadas cada uno, mismas semillas):")
    encabezados, filas = tabla_comparativa(resultados)
    print("   " + f"{encabezados[0]:<38}" + "".join(f"{h[:20]:>22}" for h in encabezados[1:]))
    for fila in filas:
        print("   " + f"{fila[0]:<38}" + "".join(f"{v:22.3f}" for v in fila[1:]))

    actual, tres, mejora = (resultados[n] for n in nombres)
    for alternativa in (tres, mejora):
        d = diferencia_pareada(alternativa["replicas"], actual["replicas"], "espera_consulta")
        assert d["media"] < 0 and d["significativa"], "una alternativa debería reducir la espera de forma significativa"
    d3 = diferencia_pareada(tres["replicas"], actual["replicas"], "espera_consulta")
    print(f"\n   Cambio en la espera para consulta con médico adicional: {d3['media']:.2f} min "
          f"(IC 95 %: {d3['ic95_inf']:.2f} a {d3['ic95_sup']:.2f}) -> OK")

    # 5) Exportación CSV --------------------------------------------------------------------- #
    carpeta = tempfile.mkdtemp()
    ruta = os.path.join(carpeta, "resumen.csv")
    guardar_resumen_csv(resumen, ruta)
    guardar_replicas_csv(replicas[:5], os.path.join(carpeta, "replicas.csv"))
    guardar_comparacion_csv(resultados, os.path.join(carpeta, "comparacion.csv"))
    with open(ruta, encoding="utf-8-sig") as f:
        primeras = f.read().splitlines()[:2]
    print("\n5) CSV exportado (separador ';' y coma decimal). Primeras líneas:")
    for linea in primeras:
        print("   " + linea)

    print("\nAUTOPRUEBA OK: Monte Carlo, estadísticas, escenarios y exportación funcionan.")


if __name__ == "__main__":
    autoprueba()