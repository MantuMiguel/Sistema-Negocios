"""
Flujo de cada paciente:

    llega -> cola de admisión -> registro (ventanilla) ->
          -> cola de consulta -> consulta (médico) -> sale

Reglas (idénticas a las del Excel con YASAI, para poder compararlos):
  * Llegan pacientes hasta el minuto 480 (duración de la jornada).
  * Los que ya entraron terminan su atención aunque pase del minuto 480.
  * Las colas se atienden por orden de llegada (FIFO).
  * Pendiente al cierre = paciente que termina su consulta después del minuto 480.
  * Utilización = minutos de consulta DENTRO de la jornada / (médicos x 480).
"""

import random
from dataclasses import dataclass
from typing import Optional

import simpy

from parametros import Parametros



#  Estructuras de datos
@dataclass
class Paciente:

    id: int
    entre_llegada: float          # minutos desde la llegada anterior (columna B)
    llegada: float                # minuto en que llega (columna C)
    t_registro: float             # duración de su registro (columna D)
    t_consulta: float             # duración de su consulta (columna H)

    # Se completan durante la simulación:
    inicio_registro: Optional[float] = None
    fin_registro: Optional[float] = None
    inicio_consulta: Optional[float] = None
    fin_consulta: Optional[float] = None

    @property
    def espera_admision(self):
        return self.inicio_registro - self.llegada

    @property
    def espera_consulta(self):
        return self.inicio_consulta - self.fin_registro

    @property
    def tiempo_sistema(self):
        return self.fin_consulta - self.llegada


@dataclass
class ResultadoJornada:

    params: Parametros
    semilla: int
    pacientes: list               # lista de Paciente, en orden de llegada
    serie_colas: list             # filas (minuto, evento, id_paciente, cola_admision, cola_consulta)
    fin_simulacion: float         # minuto en que sale el último paciente

    ENCABEZADOS = ("Paciente", "Llegada", "Inicio registro", "Fin registro", "Espera admisión",
                   "Inicio consulta", "Fin consulta", "Espera consulta", "Tiempo en sistema")

    def a_filas(self):
        filas = []
        for p in self.pacientes:
            filas.append((p.id, round(p.llegada, 2), round(p.inicio_registro, 2),
                          round(p.fin_registro, 2), round(p.espera_admision, 2),
                          round(p.inicio_consulta, 2), round(p.fin_consulta, 2),
                          round(p.espera_consulta, 2), round(p.tiempo_sistema, 2)))
        return filas



#  1) Generación de tiempos y de pacientes
def generar_tiempo_servicio(tipo, params, rng):
    """Sortea un tiempo (en minutos) según el tipo de evento.
    """
    if tipo == "llegada":
        # expovariate recibe la TASA (1/media), igual que GENEXPON en YASAI.
        return rng.expovariate(1.0 / params.media_entre_llegadas)
    if tipo == "registro":
        return rng.uniform(params.registro_min, params.registro_max)
    if tipo == "consulta":
        minimo, moda, maximo = params.consulta_triangular
        # OJO: Python pide (mínimo, MÁXIMO, moda); Excel pide (mínimo, moda, máximo).
        return rng.triangular(minimo, maximo, moda)
    raise ValueError(f"Tipo de tiempo desconocido: '{tipo}'. Usa 'llegada', 'registro' o 'consulta'.")


def _lector(lista, nombre):
    iterador = iter(lista)

    def siguiente():
        try:
            return float(next(iterador))
        except StopIteration:
            raise ValueError(
                f"Se acabaron los tiempos de «{nombre}» antes del cierre de la jornada: "
                "faltan filas en los datos externos.") from None
    return siguiente


def generar_entidades(params, semilla=0, tiempos_externos=None):
    
    if tiempos_externos is None:
        rng_llegadas = random.Random(f"{semilla}-llegadas")
        rng_registro = random.Random(f"{semilla}-registro")
        rng_consulta = random.Random(f"{semilla}-consulta")

        def sig_llegada():
            return generar_tiempo_servicio("llegada", params, rng_llegadas)

        def sig_registro():
            return generar_tiempo_servicio("registro", params, rng_registro)

        def sig_consulta():
            return generar_tiempo_servicio("consulta", params, rng_consulta)
    else:
        sig_llegada = _lector(tiempos_externos["entre_llegadas"], "entre llegadas")
        sig_registro = _lector(tiempos_externos["registro"], "registro")
        sig_consulta = _lector(tiempos_externos["consulta"], "consulta")

    pacientes = []
    reloj = 0.0
    while True:
        entre_llegada = sig_llegada()
        reloj += entre_llegada                    # misma suma acumulada que la columna C de Excel
        if reloj > params.duracion:               # esta llegada ya es posterior al cierre
            break
        pacientes.append(Paciente(id=len(pacientes) + 1,
                                  entre_llegada=entre_llegada,
                                  llegada=reloj,
                                  t_registro=sig_registro(),
                                  t_consulta=sig_consulta()))
    return pacientes



#  2) Procesos de SimPy
_EVENTOS_CON_HORA = ("inicio_registro", "fin_registro", "inicio_consulta", "fin_consulta")


def registrar_resultados(env, paciente, evento, serie_colas, admision, medicos):
    if evento in _EVENTOS_CON_HORA:
        setattr(paciente, evento, env.now)
    serie_colas.append((env.now, evento, paciente.id, len(admision.queue), len(medicos.queue)))


def procesar_entidad(env, paciente, admision, medicos, serie_colas):
    # --- Etapa 1: admisión (ventanilla) ---------------------------------- #
    with admision.request() as turno_admision:
        registrar_resultados(env, paciente, "llegada", serie_colas, admision, medicos)
        yield turno_admision
        registrar_resultados(env, paciente, "inicio_registro", serie_colas, admision, medicos)
        yield env.timeout(paciente.t_registro)

    # --- Etapa 2: consulta (médicos) -------------------------------------- #
    with medicos.request() as turno_medico:
        registrar_resultados(env, paciente, "fin_registro", serie_colas, admision, medicos)
        yield turno_medico
        registrar_resultados(env, paciente, "inicio_consulta", serie_colas, admision, medicos)
        yield env.timeout(paciente.t_consulta)

    registrar_resultados(env, paciente, "fin_consulta", serie_colas, admision, medicos)


def generar_llegadas(env, pacientes, admision, medicos, serie_colas):
    """Proceso 'fuente': deja pasar el tiempo entre llegadas y suelta a cada paciente en el sistema."""
    for paciente in pacientes:
        yield env.timeout(paciente.entre_llegada)
        env.process(procesar_entidad(env, paciente, admision, medicos, serie_colas))



#  3) Ejecución de una jornada
def ejecutar_simulacion(params, semilla=0, tiempos_externos=None):
    if not isinstance(params, Parametros):
        raise TypeError("params debe ser un objeto Parametros.")

    pacientes = generar_entidades(params, semilla, tiempos_externos)

    env = simpy.Environment()
    admision = simpy.Resource(env, capacity=params.n_ventanillas)
    medicos = simpy.Resource(env, capacity=params.n_medicos)
    serie_colas = []

    env.process(generar_llegadas(env, pacientes, admision, medicos, serie_colas))
    env.run()          # sin 'until': corre hasta que el último paciente sale del sistema

    if any(p.fin_consulta is None for p in pacientes):
        raise RuntimeError("La simulación terminó con pacientes sin atender: revisa el modelo.")
    return ResultadoJornada(params, semilla, pacientes, serie_colas, env.now)



#  4) Indicadores (los mismos de la hoja Resultados del Excel)
ETIQUETAS = {
    "recibidos": "Pacientes recibidos",
    "pendientes": "Pendientes al cierre",
    "atendidos": "Pacientes atendidos",
    "espera_admision": "Espera prom. admisión (min)",
    "espera_consulta": "Espera prom. consulta (min)",
    "tiempo_sistema": "Tiempo prom. en sistema (min)",
    "cola_max_admision": "Cola máx. admisión",
    "cola_max_consulta": "Cola máx. consulta",
    "utilizacion_medicos": "Utilización de médicos",
    "utilizacion_admision": "Utilización de admisión",
    "espera_mayor_umbral": "Espera prom. consulta > umbral (1/0)",
    "hay_pendientes": "Hay pendientes (1/0)",
    # Extras que no estaban en Excel:
    "sin_iniciar_al_cierre": "Sin iniciar consulta al cierre (extra)",
    "hay_sin_iniciar": "Hay pacientes sin iniciar consulta (1/0, extra)",
}

# Indicadores que valen 1 o 0: su MEDIA en Monte Carlo es una probabilidad.
INDICADORES_BINARIOS = ("espera_mayor_umbral", "hay_pendientes", "hay_sin_iniciar")


def _promedio(valores):
    return sum(valores) / len(valores) if valores else 0.0


def calcular_indicadores(resultado):
    p = resultado.params
    pacientes = resultado.pacientes
    duracion = p.duracion

    recibidos = len(pacientes)
    pendientes = sum(1 for x in pacientes if x.fin_consulta > duracion)
    sin_iniciar = sum(1 for x in pacientes if x.inicio_consulta > duracion)

    espera_consulta = _promedio([x.espera_consulta for x in pacientes])

    def minutos_dentro(inicio, fin):
        return max(0.0, min(fin, duracion) - min(inicio, duracion))

    trabajo_medicos = sum(minutos_dentro(x.inicio_consulta, x.fin_consulta) for x in pacientes)
    trabajo_admision = sum(minutos_dentro(x.inicio_registro, x.fin_registro) for x in pacientes)

    serie = resultado.serie_colas
    return {
        "recibidos": recibidos,
        "pendientes": pendientes,
        "atendidos": recibidos - pendientes,
        "espera_admision": _promedio([x.espera_admision for x in pacientes]),
        "espera_consulta": espera_consulta,
        "tiempo_sistema": _promedio([x.tiempo_sistema for x in pacientes]),
        "cola_max_admision": max((fila[3] for fila in serie), default=0),
        "cola_max_consulta": max((fila[4] for fila in serie), default=0),
        "utilizacion_medicos": trabajo_medicos / (p.n_medicos * duracion),
        "utilizacion_admision": trabajo_admision / (p.n_ventanillas * duracion),
        "espera_mayor_umbral": 1 if espera_consulta > p.umbral_espera else 0,
        "hay_pendientes": 1 if pendientes > 0 else 0,
        "sin_iniciar_al_cierre": sin_iniciar,
        "hay_sin_iniciar": 1 if sin_iniciar > 0 else 0,
    }


#  Autoprueba: ejecuta este archivo directamente (F5 en Thonny)
def _recursion_excel(pacientes, params):
    """La lógica de las columnas de Excel escrita SIN SimPy (solo MAX y MIN).

    Sirve de contraste: si SimPy y esta recursión dan lo mismo, el modelo SimPy
    sigue exactamente las reglas del Excel. Solo vale para 1 ventanilla.
    """
    ultimo_fin_registro = 0.0
    libres = [0.0] * params.n_medicos            # cuándo queda libre cada médico
    filas = []
    for x in pacientes:
        inicio_reg = max(x.llegada, ultimo_fin_registro)
        fin_reg = inicio_reg + x.t_registro
        ultimo_fin_registro = fin_reg
        k = libres.index(min(libres))            # el médico que se libera antes
        inicio_con = max(fin_reg, libres[k])
        fin_con = inicio_con + x.t_consulta
        libres[k] = fin_con
        filas.append((inicio_reg, fin_reg, inicio_con, fin_con))
    return filas


def autoprueba(n_replicas=300):
    base = Parametros()
    print("AUTOPRUEBA de modelo.py\n" + "=" * 60)

    # 1) Una jornada de ejemplo ------------------------------------------- #
    res = ejecutar_simulacion(base, semilla=456)
    ind = calcular_indicadores(res)
    print("\n1) Una jornada (semilla 456). Primeros 5 pacientes:")
    cortos = ("Paciente", "Llegada", "Ini reg", "Fin reg", "Esp adm", "Ini cons", "Fin cons", "Esp cons", "T sistema")
    print("   " + " | ".join(f"{h:>9}" for h in cortos))
    for fila in res.a_filas()[:5]:
        print("   " + " | ".join(f"{v:>9}" for v in fila))
    print(f"   ... {ind['recibidos']} recibidos, {ind['atendidos']} atendidos, {ind['pendientes']} pendientes; "
          f"espera consulta {ind['espera_consulta']:.2f} min; "
          f"utilización médicos {ind['utilizacion_medicos']:.1%}")

    # 2) SimPy == lógica de Excel ------------------------------------------ #
    peor = 0.0
    casos = 0
    for semilla in range(200):
        for params in (base, base.con(n_medicos=3), base.con(media_entre_llegadas=6.0)):  # incluye sobrecarga
            r = ejecutar_simulacion(params, semilla)
            filas = _recursion_excel(r.pacientes, params)
            for x, (ir, fr, ic, fc) in zip(r.pacientes, filas):
                peor = max(peor, abs(x.inicio_registro - ir), abs(x.fin_registro - fr),
                           abs(x.inicio_consulta - ic), abs(x.fin_consulta - fc))
            # Colas con la definición de Excel (incluye al que espera)
            cola_adm = max((sum(1 for y, (iry, _, _, _) in zip(r.pacientes, filas)
                                if y.llegada <= x.llegada and iry > x.llegada) for x in r.pacientes), default=0)
            cola_con = max((sum(1 for (_, fry, icy, _) in filas if fry <= fx and icy > fx)
                            for (_, fx, _, _) in filas), default=0)
            ind_r = calcular_indicadores(r)
            assert ind_r["cola_max_admision"] == cola_adm, f"cola admisión distinta (semilla {semilla})"
            assert ind_r["cola_max_consulta"] == cola_con, f"cola consulta distinta (semilla {semilla})"
            casos += 1
    assert peor < 1e-9, f"SimPy difiere de la lógica de Excel en {peor}"
    print(f"\n2) SimPy vs lógica de Excel: {casos} jornadas comparadas (con 2 y 3 médicos y con sobrecarga)."
          f"\n   Diferencia máxima en tiempos: {peor:.1e} min -> OK")

    # 3) Reproducibilidad --------------------------------------------------- #
    a = ejecutar_simulacion(base, 7)
    b = ejecutar_simulacion(base, 7)
    c = ejecutar_simulacion(base, 8)
    assert [x.fin_consulta for x in a.pacientes] == [x.fin_consulta for x in b.pacientes]
    assert [x.llegada for x in a.pacientes] != [x.llegada for x in c.pacientes]
    print("\n3) Reproducibilidad: misma semilla -> mismos resultados; otra semilla -> otros -> OK")

    # 4) Números aleatorios comunes entre escenarios ------------------------ #
    e2 = generar_entidades(base, 11)
    e3 = generar_entidades(base.con(n_medicos=3), 11)
    ec = generar_entidades(base.con(factor_consulta=0.8), 11)
    assert [(x.llegada, x.t_registro, x.t_consulta) for x in e2] == [(x.llegada, x.t_registro, x.t_consulta) for x in e3]
    assert all(abs(x.t_consulta * 0.8 - y.t_consulta) < 1e-9 and x.llegada == y.llegada for x, y in zip(e2, ec))
    print("4) Escenarios con la misma semilla reciben los mismos pacientes (consulta -20 % = 0,8 x) -> OK")

    # 5) Sentido estadístico -------------------------------------------------- #
    sumas = {k: 0.0 for k in ("recibidos", "atendidos", "pendientes", "espera_admision", "espera_consulta",
                              "tiempo_sistema", "utilizacion_medicos", "espera_mayor_umbral")}
    for i in range(n_replicas):
        ind_i = calcular_indicadores(ejecutar_simulacion(base, 456 + i))
        for k in sumas:
            sumas[k] += ind_i[k]
    medias = {k: v / n_replicas for k, v in sumas.items()}
    print(f"\n5) Promedios de {n_replicas} jornadas (referencia del Excel/YASAI entre paréntesis):")
    referencia = {"recibidos": 40.04, "atendidos": 36.96, "pendientes": 3.08, "espera_admision": 1.79,
                  "espera_consulta": 9.02, "tiempo_sistema": 34.16, "utilizacion_medicos": 0.720,
                  "espera_mayor_umbral": 0.073}
    for k, v in medias.items():
        print(f"   {ETIQUETAS[k]:<40} {v:8.3f}   ({referencia[k]})")
    assert abs(medias["recibidos"] - 40) < 1.5, "el promedio de pacientes recibidos se aleja de 40"
    assert abs(medias["utilizacion_medicos"] - 0.72) < 0.04, "la utilización se aleja de 72 %"
    assert abs(medias["espera_consulta"] - 9.0) < 2.0, "la espera para consulta se aleja de 9 min"

    print("\nAUTOPRUEBA OK: el modelo SimPy cumple las reglas del Excel.")


if __name__ == "__main__":
    autoprueba()