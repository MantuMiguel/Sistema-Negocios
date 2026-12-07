"""
Lectura automática de UNA jornada: convierte los números en lo que el gerente necesita saber.

No tiene nada de interfaz (igual que un "service" en Spring): la app solo muestra
lo que estas funciones devuelven. Todas reciben el ResultadoJornada de modelo.py y
el diccionario de calcular_indicadores().
"""

SATURACION = 0.85        # utilización a partir de la cual el recurso se considera sobrecargado
OCIOSO = 0.50            # utilización por debajo de la cual hay capacidad de sobra
HORA_APERTURA = 8        # la jornada empieza a las 08:00
VARIACION_DEMANDA = 0.12 # ±12 % de pacientes respecto a lo esperado = día cargado / tranquilo


def hora(minuto):
    """Minuto de la jornada -> 'HH:MM' (la clínica abre a las 08:00)."""
    total = HORA_APERTURA * 60 + int(round(minuto))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def estado_paciente(paciente, duracion):
    """('Atendido' | 'Pendiente' | 'Sin iniciar', etiqueta para colorear la fila)."""
    if paciente.inicio_consulta > duracion:
        return "Sin iniciar", "sin_iniciar"
    if paciente.fin_consulta > duracion:
        return "Pendiente", "pendiente"
    return "Atendido", ""


def nivel_utilizacion(u):
    """Color según la carga: rojo = sobrecarga, naranja = ocioso, verde = equilibrado."""
    if u >= SATURACION:
        return "rojo"
    if u < OCIOSO:
        return "naranja"
    return "verde"


def minutos_libres(resultado, ind):
    """Minutos del horario en que el personal estuvo sin atender a nadie (sumando a todos).

    Devuelve {"medicos": ..., "recepcion": ...}. Es tiempo pagado que no se usó: si sube
    mucho al contratar a alguien más, esa persona no se aprovecha.
    """
    p = resultado.params
    return {"medicos": (1 - ind["utilizacion_medicos"]) * p.n_medicos * p.duracion,
            "recepcion": (1 - ind["utilizacion_admision"]) * p.n_ventanillas * p.duracion}


def texto_duracion(minutos):
    """95 -> '1 h 35'; 40 -> '40 min'."""
    minutos = int(round(minutos))
    return f"{minutos // 60} h {minutos % 60:02d}" if minutos >= 60 else f"{minutos} min"


def veredicto(resultado, ind):
    """(color, frase) que resume la jornada respondiendo: ¿alcanzan los médicos?"""
    umbral = resultado.params.umbral_espera
    u, u_adm = ind["utilizacion_medicos"], ind["utilizacion_admision"]
    espera = ind["espera_consulta"]
    if espera > umbral:
        color, frase = "rojo", (f"Faltan médicos: la espera promedio ({espera:.1f} min) supera "
                                f"los {umbral:g} min.")
    elif u >= SATURACION:
        color, frase = "naranja", f"Los médicos están al límite ({u:.0%} del horario ocupados)."
    elif u < OCIOSO:
        color, frase = "naranja", (f"Sobran médicos: están ocupados solo el {u:.0%} del horario "
                                   f"(se paga tiempo sin atender).")
    else:
        color, frase = "verde", (f"Capacidad equilibrada: {espera:.1f} min de espera y médicos "
                                 f"ocupados el {u:.0%}.")
    if u_adm >= SATURACION:
        frase += " La recepción también está saturada."
    elif u_adm < OCIOSO:
        frase += " La recepción tiene tiempo de sobra."
    contexto = contexto_demanda(resultado, ind)
    if contexto:
        frase += " " + contexto
    return color, frase


def contexto_demanda(resultado, ind):
    """Avisa si el día tuvo bastante más (o menos) pacientes de lo normal.

    Una sola jornada no representa un día típico: la decisión se toma con Monte Carlo.
    """
    p = resultado.params
    usual = p.duracion / p.media_entre_llegadas            # llegadas esperadas (480 / 12 = 40)
    llegaron = ind["recibidos"]
    if llegaron >= usual * (1 + VARIACION_DEMANDA):
        return f"Ojo: fue un día más cargado de lo normal ({llegaron} pacientes; lo usual, {usual:.0f})."
    if llegaron <= usual * (1 - VARIACION_DEMANDA):
        return f"Ojo: fue un día más tranquilo de lo normal ({llegaron} pacientes; lo usual, {usual:.0f})."
    return ""


def colas_promedio(resultado, paso=15):
    """Cola promedio (ponderada por tiempo) en bloques de `paso` minutos.

    Devuelve (inicios, admision, consulta). Suaviza los escalones minuto a minuto
    para ver la tendencia del día.
    """
    serie = resultado.serie_colas
    fin = max(resultado.fin_simulacion, resultado.params.duracion)
    n = int(fin // paso) + 1
    area_adm, area_con = [0.0] * n, [0.0] * n
    # Estado por tramos: (desde, hasta, cola_adm, cola_con)
    tramos, t_prev, adm, con = [], 0.0, 0, 0
    for fila in serie:
        if fila[0] > t_prev:
            tramos.append((t_prev, fila[0], adm, con))
        t_prev, adm, con = fila[0], fila[3], fila[4]
    if fin > t_prev:
        tramos.append((t_prev, fin, adm, con))
    for a, b, qa, qc in tramos:
        k = int(a // paso)
        while a < b and k < n:
            corte = min(b, (k + 1) * paso)
            area_adm[k] += qa * (corte - a)
            area_con[k] += qc * (corte - a)
            a, k = corte, k + 1
    inicios = [k * paso for k in range(n)]
    return inicios, [x / paso for x in area_adm], [x / paso for x in area_con]


def colas_maximas(resultado, paso=15):
    """Cola MÁXIMA (en personas, número entero) dentro de cada bloque de `paso` minutos.

    Devuelve (admision, consulta). Complementa a colas_promedio(): el promedio dibuja la
    tendencia, el máximo dice "hubo hasta N personas esperando" (lo que entiende el gerente).
    """
    fin = max(resultado.fin_simulacion, resultado.params.duracion)
    n = int(fin // paso) + 1
    max_adm, max_con = [0] * n, [0] * n
    t_prev, adm, con = 0.0, 0, 0
    tramos = []
    for fila in resultado.serie_colas:
        if fila[0] > t_prev:
            tramos.append((t_prev, fila[0], adm, con))
        t_prev, adm, con = fila[0], fila[3], fila[4]
    if fin > t_prev:
        tramos.append((t_prev, fin, adm, con))
    for a, b, qa, qc in tramos:
        for k in range(int(a // paso), min(n - 1, int((b - 1e-9) // paso)) + 1):
            max_adm[k] = max(max_adm[k], qa)
            max_con[k] = max(max_con[k], qc)
    return max_adm, max_con


def ventana_pico(resultado, ancho=60, paso=15):
    """(inicio, fin) de la hora con más cola para consulta, o None si nunca hubo cola."""
    inicios, _, con = colas_promedio(resultado, paso)
    bloques = max(1, ancho // paso)
    mejor, k_mejor = 0.0, None
    for k in range(0, len(con) - bloques + 1):
        if inicios[k] >= resultado.params.duracion:
            break
        promedio = sum(con[k:k + bloques]) / bloques
        if promedio > mejor + 1e-9:
            mejor, k_mejor = promedio, k
    if k_mejor is None or mejor < 0.25:
        return None
    return inicios[k_mejor], inicios[k_mejor] + ancho


# --------------------------------------------------------------------------- #
#  Monte Carlo: lectura de MUCHAS jornadas (el "día típico" y qué tan seguido falla)
# --------------------------------------------------------------------------- #
def frecuencia_dias(p):
    """0.075 -> '1 de cada 13 días'; 0.92 -> '92 de cada 100 días'; 0 -> 'ningún día'."""
    if p <= 0:
        return "ningún día"
    if p >= 0.995:
        return "todos los días"
    if p <= 0.5:
        return f"1 de cada {round(1 / p)} días"
    return f"{round(p * 100)} de cada 100 días"


def veredicto_montecarlo(resumen, params):
    """(color, frase) sobre N jornadas: ¿la capacidad alcanza en un día típico y en los días malos?"""
    umbral = params.umbral_espera
    espera = resumen["espera_consulta"]["media"]
    p_mala = resumen["espera_mayor_umbral"]["media"]
    u = resumen["utilizacion_medicos"]["media"]
    if espera > umbral:
        color, frase = "rojo", (f"Faltan médicos: en un día típico la espera ({espera:.1f} min) ya supera "
                                f"los {umbral:g} min.")
    elif p_mala >= 0.15:
        color, frase = "rojo", (f"La espera suele estar bien ({espera:.1f} min), pero {frecuencia_dias(p_mala)} "
                                f"se pasa de {umbral:g} min: demasiado seguido.")
    elif p_mala >= 0.03:
        color, frase = "naranja", (f"En un día típico la espera es de {espera:.1f} min, pero "
                                   f"{frecuencia_dias(p_mala)} se pasa de {umbral:g} min.")
    elif u < OCIOSO:
        color, frase = "naranja", (f"Sobran médicos: la espera casi no existe ({espera:.1f} min), pero están "
                                   f"ocupados solo el {u:.0%} del horario.")
    else:
        color, frase = "verde", (f"La capacidad alcanza: {espera:.1f} min de espera y casi nunca se pasa de "
                                 f"{umbral:g} min ({frecuencia_dias(p_mala)}).")
    frase += f" Los médicos están ocupados el {u:.0%} del horario en promedio."
    return color, frase
