"""
Comprueba que el modelo SimPy (Python) equivale al modelo de Excel con YASAI.
"""

import csv
import json
import math
import os

from parametros import Parametros, ConfigMonteCarlo
from modelo import ejecutar_simulacion, calcular_indicadores, ETIQUETAS
from montecarlo import ejecutar_montecarlo, resumen_estadistico

# Ruta relativa a la carpeta de este archivo: funciona en cualquier PC.
NOMBRE_DATOS = "Datos Excel.json"
RUTA_DATOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), NOMBRE_DATOS)

# Orden de los indicadores en el bloque "Resultados" de una jornada del Excel.
ORDEN_BLOQUE_EXCEL = ("recibidos", "pendientes", "atendidos", "espera_admision", "espera_consulta",
                      "tiempo_sistema", "cola_max_admision", "cola_max_consulta", "utilizacion_medicos",
                      "espera_mayor_umbral", "hay_pendientes")

# Nombre que usa YASAI en Simulation Output -> clave del modelo Python.
NOMBRES_YASAI = {
    "recibidos": "recibidos", "atendidos": "atendidos", "pendientes": "pendientes",
    "espera admisión": "espera_admision", "espera consulta": "espera_consulta",
    "tiempo en sistema": "tiempo_sistema", "cola máx admisión": "cola_max_admision",
    "cola máx consulta": "cola_max_consulta", "utilización": "utilizacion_medicos",
    "espera>20": "espera_mayor_umbral", "hay pendientes": "hay_pendientes",
    "sin iniciar consulta al cierre": "sin_iniciar_al_cierre",
}

# Indicadores de la Prueba 2 (Python vs YASAI): los del bloque + el extra que también calcula YASAI.
# La Prueba 1 sigue usando solo ORDEN_BLOQUE_EXCEL, porque Jornada Ejemplo no trae el extra.
CLAVES_YASAI = ORDEN_BLOQUE_EXCEL + ("sin_iniciar_al_cierre",)

# Parámetros, en el orden de la hoja "Parámetros" del Excel (filas 2 a 10).
ORDEN_PARAMETROS = ("duracion", "media_entre_llegadas", "registro_min", "registro_max",
                    "consulta_min", "consulta_moda", "consulta_max", "n_medicos", "umbral_espera")



#  Datos del Excel
def cargar_datos_excel(ruta_json=None):
    """Lee el JSON con la jornada congelada y el resumen de YASAI."""
    with open(ruta_json or RUTA_DATOS, encoding="utf-8") as archivo:
        return json.load(archivo)


def extraer_datos_excel(ruta_xlsx, ruta_json=None, hoja_jornada="Jornada Ejemplo", hoja_yasai=None):
    from openpyxl import load_workbook          # solo hace falta al extraer

    libro = load_workbook(ruta_xlsx, data_only=True)


    hoja_param = next(h for h in libro.worksheets if h.title.lower().startswith("par"))
    parametros = {nombre: hoja_param.cell(row=2 + i, column=2).value for i, nombre in enumerate(ORDEN_PARAMETROS)}


    hoja = libro[hoja_jornada]
    columnas = {"entre_llegadas": 2, "llegada": 3, "registro": 4, "inicio_registro": 5, "fin_registro": 6,
                "consulta": 8, "inicio_consulta": 12, "fin_consulta": 13, "dentro": 16}
    jornada = {nombre: [] for nombre in columnas}
    fila = 2
    while isinstance(hoja.cell(row=fila, column=1).value, (int, float)):
        for nombre, col in columnas.items():
            jornada[nombre].append(hoja.cell(row=fila, column=col).value)
        fila += 1

    fila_bloque = next(r for r in range(fila, fila + 10) if hoja.cell(row=r, column=2).value == "Indicador")
    indicadores_jornada = {clave: hoja.cell(row=fila_bloque + 1 + i, column=3).value
                           for i, clave in enumerate(ORDEN_BLOQUE_EXCEL)}

    # --- Simulation Output de YASAI --------------------------------------------- #
    if hoja_yasai is None:
        hoja_yasai = next(h.title for h in libro.worksheets if h.title.startswith("Simulation Output"))
    salida = libro[hoja_yasai]
    fila_enc = next(c.row for fila_ in salida.iter_rows() for c in fila_ if c.value == "Output Name")
    nombres_col = [str(c.value).replace("\n", " ") if c.value is not None else "" for c in salida[fila_enc]]
    columna_de = {nombre: i + 1 for i, nombre in enumerate(nombres_col)}
    campos = {"n": "Observations", "media": "Mean", "desviacion": "Standard Deviation", "minimo": "Minimum",
              "p5": "5th Percentile", "mediana": "50th Percentile", "p95": "95th Percentile", "maximo": "Maximum"}
    indicadores_yasai = {}
    for r in range(fila_enc + 1, salida.max_row + 1):
        nombre = salida.cell(row=r, column=1).value
        if not nombre:
            continue
        clave = NOMBRES_YASAI.get(str(nombre).strip().lower())
        if clave:
            indicadores_yasai[clave] = {k: salida.cell(row=r, column=columna_de[v]).value for k, v in campos.items()}

    datos = {
        "origen": os.path.basename(ruta_xlsx),
        "parametros": parametros,
        "jornada": jornada,
        "indicadores_jornada": indicadores_jornada,
        "yasai": {"semilla": salida["D5"].value, "muestra": salida["B9"].value, "indicadores": indicadores_yasai},
    }
    with open(ruta_json or RUTA_DATOS, "w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=1)
    return datos


def revisar_datos_excel(datos):
    """(errores, avisos) del JSON recién extraído. Un error impide usarlo; un aviso solo se informa."""
    errores, avisos = [], []
    faltan = [k for k in ORDEN_PARAMETROS if not isinstance(datos["parametros"].get(k), (int, float))]
    if faltan:
        errores.append(f"la hoja Parámetros no tiene valores numéricos en: {', '.join(faltan)}")
    j = datos["jornada"]
    if not j["llegada"]:
        errores.append("la hoja «Jornada Ejemplo» no tiene pacientes")
    elif j["dentro"][-1] == 1:
        errores.append(f"la tabla de «Jornada Ejemplo» se corta: el paciente {len(j['llegada'])} (el último) "
                       "todavía llega dentro de la jornada; agrega más filas")
    faltan = [ETIQUETAS[k] for k in ORDEN_BLOQUE_EXCEL if k not in datos["yasai"]["indicadores"]]
    if faltan:
        errores.append(f"a la salida de YASAI le faltan: {', '.join(faltan)}")
    muestra = datos["yasai"]["muestra"] or 0
    if muestra < 500:
        avisos.append(f"YASAI corrió {muestra} jornadas: el enunciado pide al menos 500")
    recibidos = datos["yasai"]["indicadores"].get("recibidos", {})
    if recibidos.get("maximo") and recibidos["maximo"] >= len(j["llegada"]):
        avisos.append(f"en algún día de YASAI llegaron {recibidos['maximo']} pacientes y la tabla tiene "
                      f"{len(j['llegada'])} filas: esos días se cortan en el Excel")
    return errores, avisos


def importar_excel(ruta_xlsx, ruta_json=None):
    """Extrae un Excel nuevo y, si está bien, reemplaza el JSON (el anterior queda como copia).

    Devuelve (datos, avisos). Lanza ValueError con el motivo si el Excel no sirve: el JSON actual no se toca.
    """
    destino = ruta_json or RUTA_DATOS
    temporal = destino + ".nuevo"
    try:
        try:
            datos = extraer_datos_excel(ruta_xlsx, temporal)
        except (KeyError, StopIteration) as error:
            raise ValueError(f"no tiene el formato esperado (hojas Parámetros, Jornada Ejemplo y "
                             f"Simulation Output): {error}") from error
        errores, avisos = revisar_datos_excel(datos)
        if errores:
            raise ValueError("; ".join(errores))
        if os.path.exists(destino):
            os.replace(destino, os.path.splitext(destino)[0] + " (anterior).json")
        os.replace(temporal, destino)
        return datos, avisos
    finally:
        if os.path.exists(temporal):
            os.remove(temporal)


def parametros_del_excel(datos):
    p = dict(datos["parametros"])
    p["n_medicos"] = int(p["n_medicos"])
    return Parametros(**{k: float(v) if k != "n_medicos" else v for k, v in p.items()})


#  1) Prueba exacta: SimPy con los mismos tiempos que la jornada de Excel
def validar_jornada_exacta(datos, tolerancia=1e-6):
    """Reproduce en SimPy la jornada congelada y compara todo con Excel.

    Devuelve un diccionario con el detalle; "ok" es True si todas las horas y
    todos los indicadores coinciden dentro de la tolerancia (en minutos).
    """
    params = parametros_del_excel(datos)
    j = datos["jornada"]
    tiempos = {"entre_llegadas": j["entre_llegadas"], "registro": j["registro"], "consulta": j["consulta"]}
    resultado = ejecutar_simulacion(params, semilla=0, tiempos_externos=tiempos)

    # --- Pacientes: solo los que llegan dentro de la jornada (P = 1 en Excel) --- #
    n_excel = int(sum(j["dentro"]))
    n_python = len(resultado.pacientes)
    pares = (("llegada", "llegada"), ("inicio_registro", "inicio_registro"), ("fin_registro", "fin_registro"),
             ("inicio_consulta", "inicio_consulta"), ("fin_consulta", "fin_consulta"))
    peor = 0.0
    distintos = []
    for i, paciente in enumerate(resultado.pacientes[:n_excel]):
        for campo_excel, campo_python in pares:
            dif = abs(j[campo_excel][i] - getattr(paciente, campo_python))
            peor = max(peor, dif)
            if dif > tolerancia:
                distintos.append((i + 1, campo_excel, j[campo_excel][i], getattr(paciente, campo_python)))

    # --- Indicadores de la jornada ------------------------------------------------ #
    python = calcular_indicadores(resultado)
    indicadores = []
    for clave in ORDEN_BLOQUE_EXCEL:
        excel = datos["indicadores_jornada"][clave]
        dif = abs(excel - python[clave])
        indicadores.append({"clave": clave, "etiqueta": ETIQUETAS[clave], "excel": excel, "python": python[clave],
                            "diferencia": dif, "ok": dif <= tolerancia})

    return {
        "parametros_iguales_a_los_por_defecto": params == Parametros(),
        "pacientes_excel": n_excel,
        "pacientes_python": n_python,
        "max_diferencia_tiempos": peor,
        "tiempos_distintos": distintos,
        "indicadores": indicadores,
        "ok": n_excel == n_python and not distintos and all(f["ok"] for f in indicadores),
    }


def imprimir_validacion_exacta(res):
    print("PRUEBA 1: UNA JORNADA CON LOS MISMOS TIEMPOS QUE EXCEL")
    print("-" * 70)
    print(f"Pacientes que llegan dentro de la jornada:  Excel {res['pacientes_excel']}   Python {res['pacientes_python']}")
    print(f"Diferencia máxima en horas de inicio/fin:   {res['max_diferencia_tiempos']:.2e} minutos")
    if res["tiempos_distintos"]:
        print("  Horas distintas (paciente, campo, Excel, Python):", res["tiempos_distintos"][:5])
    print(f"\n{'Indicador':<40}{'Excel':>12}{'Python':>12}{'':>5}")
    for f in res["indicadores"]:
        print(f"{f['etiqueta']:<40}{f['excel']:>12.4f}{f['python']:>12.4f}{'OK' if f['ok'] else 'DIF':>5}")
    print("\nRESULTADO:", "COINCIDEN (mismas reglas que el Excel)" if res["ok"] else "HAY DIFERENCIAS: revisar")


#  2) Prueba estadística: muchas jornadas Python vs YASAI
def _veredicto(z):
    z = abs(z)
    if z <= 1.96:
        return "Comparable"
    if z <= 3.0:
        return "Aceptable"
    return "Diferente"


def comparar_con_yasai(resumen_python, datos):
    filas = []
    for clave in CLAVES_YASAI:
        if clave not in datos["yasai"]["indicadores"]:      # JSON antiguo sin el indicador extra
            continue
        x = datos["yasai"]["indicadores"][clave]
        p = resumen_python[clave]
        error_excel = x["desviacion"] / math.sqrt(x["n"])
        error_diferencia = math.sqrt(error_excel ** 2 + p["error_estandar"] ** 2)
        dif = p["media"] - x["media"]
        z = dif / error_diferencia if error_diferencia > 0 else 0.0
        filas.append({
            "clave": clave, "etiqueta": ETIQUETAS[clave],
            "media_excel": x["media"], "media_python": p["media"],
            "diferencia": dif,
            "diferencia_pct": 100.0 * dif / x["media"] if x["media"] else 0.0,
            "z": z, "veredicto": _veredicto(z),
            "p5_excel": x["p5"], "p5_python": p["p5"], "p95_excel": x["p95"], "p95_python": p["p95"],
        })
    return filas


def validar_estadistica(datos, config=None, replicas=None, progreso=None):
    params = parametros_del_excel(datos)
    config = config or ConfigMonteCarlo(n_replicas=int(datos["yasai"]["muestra"]))
    if replicas is None:
        replicas = ejecutar_montecarlo(params, config, progreso)
    resumen = resumen_estadistico(replicas)
    filas = comparar_con_yasai(resumen, datos)
    return {
        "n_python": len(replicas),
        "n_excel": int(datos["yasai"]["muestra"]),
        "filas": filas,
        "ok": all(f["veredicto"] != "Diferente" for f in filas),
        "resumen_python": resumen,
    }


def imprimir_validacion_estadistica(res):
    print(f"PRUEBA 2: {res['n_python']} JORNADAS EN PYTHON vs {res['n_excel']} DE YASAI")
    print("-" * 96)
    print(f"{'Indicador':<38}{'Excel':>10}{'Python':>10}{'Dif.':>9}{'Dif. %':>9}{'z':>8}   Veredicto")
    for f in res["filas"]:
        print(f"{f['etiqueta']:<38}{f['media_excel']:>10.3f}{f['media_python']:>10.3f}{f['diferencia']:>9.3f}"
              f"{f['diferencia_pct']:>8.1f}%{f['z']:>8.2f}   {f['veredicto']}")
    comparables = sum(1 for f in res["filas"] if f["veredicto"] == "Comparable")
    print(f"\n{comparables} de {len(res['filas'])} indicadores son comparables al 95 %. "
          "Por puro azar se espera que 1 de cada 20 comparaciones salga del rango.")
    print("RESULTADO:", "LOS DOS MODELOS SON ESTADÍSTICAMENTE COMPARABLES" if res["ok"]
          else "HAY INDICADORES DIFERENTES: revisar el modelo")


def guardar_validacion_csv(res_estadistica, ruta, coma_decimal=True):
    def texto(v):
        if isinstance(v, float):
            t = f"{v:.4f}"
            return t.replace(".", ",") if coma_decimal else t
        return str(v)

    encabezados = ["Indicador", "Media Excel (YASAI)", "Media Python (SimPy)", "Diferencia", "Diferencia %", "z", "Veredicto"]
    with open(ruta, "w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.writer(archivo, delimiter=";")
        escritor.writerow(encabezados)
        for f in res_estadistica["filas"]:
            escritor.writerow([texto(v) for v in (f["etiqueta"], f["media_excel"], f["media_python"], f["diferencia"],
                                                  f["diferencia_pct"], f["z"], f["veredicto"])])



#  Ejecución directa
def validar_todo():
    datos = cargar_datos_excel()
    print(f"Datos del Excel: {datos['origen']} | jornada de {len(datos['jornada']['entre_llegadas'])} filas | "
          f"YASAI: {datos['yasai']['muestra']} jornadas, semilla {datos['yasai']['semilla']}\n")

    exacta = validar_jornada_exacta(datos)
    imprimir_validacion_exacta(exacta)
    print()
    estadistica = validar_estadistica(datos)
    imprimir_validacion_estadistica(estadistica)

    print("\n" + "=" * 70)
    if exacta["ok"] and estadistica["ok"]:
        print("VALIDACIÓN OK: el modelo Python equivale al modelo de Excel con YASAI.")
    else:
        print("VALIDACIÓN CON OBSERVACIONES: revisa los puntos marcados arriba.")
    return exacta, estadistica


if __name__ == "__main__":
    validar_todo()