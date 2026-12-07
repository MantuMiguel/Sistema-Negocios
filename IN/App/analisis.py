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
    usual = p.duracion / p.media_entre_llegadas            # llegadas esperadas (480 / 5 = 96)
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
    frase += nota_recepcion(resumen["utilizacion_admision"]["media"], resumen["espera_admision"]["media"], params)
    return color, frase


def nota_recepcion(u_adm, espera_adm, params):
    """Aviso si la recepción es otro cuello de botella (más médicos no lo arreglan)."""
    if u_adm < SATURACION:
        return ""
    ventanillas = "la ventanilla" if params.n_ventanillas == 1 else f"las {params.n_ventanillas} ventanillas"
    return (f" Ojo: la recepción también está saturada ({u_adm:.0%} ocupada, {espera_adm:.1f} min de espera "
            f"para registrarse): habría que reforzar {ventanillas}.")


# --------------------------------------------------------------------------- #
#  Escenarios: ¿qué alternativa conviene? (misma muestra de días para todas)
# --------------------------------------------------------------------------- #
CASI_NUNCA = 0.03        # días con espera > meta por debajo de esto = "casi nunca" (se cumple la meta)


def horas_libres(utilizacion, params):
    """Horas al día en que los médicos (sumados) están sin atender: tiempo pagado que no se usa."""
    return (1 - utilizacion) * params.n_medicos * params.duracion / 60


def datos_escenario(resultado):
    """Los números que se comparan entre escenarios (medias de las N jornadas)."""
    r, p = resultado["resumen"], resultado["params"]
    return {"espera": r["espera_consulta"]["media"], "p_mala": r["espera_mayor_umbral"]["media"],
            "uso": r["utilizacion_medicos"]["media"], "libres": horas_libres(r["utilizacion_medicos"]["media"], p),
            "p_pend": r["hay_pendientes"]["media"], "medicos": p.n_medicos, "ventanillas": p.n_ventanillas,
            "espera_adm": r["espera_admision"]["media"], "uso_adm": r["utilizacion_admision"]["media"],
            "pend": r["pendientes"]["media"], "sistema": r["tiempo_sistema"]["media"],
            "total": r["espera_admision"]["media"] + r["espera_consulta"]["media"]}


def cumple_meta(d, umbral):
    """La espera promedio está bajo la meta y casi nunca (< 3 % de los días) se pasa."""
    return d["p_mala"] < CASI_NUNCA and d["espera"] <= umbral


def recomendacion_escenarios(resultados):
    """Nombre de la alternativa más eficiente que cumple la meta (o None si ninguna la cumple).

    Entre las que cumplen, se prefieren las de la zona eficiente (médicos ocupados entre 50 y 85 %) y,
    entre ellas, la que deja menos horas sin atender: servicio bueno sin costos innecesarios.
    """
    umbral = resultados[next(iter(resultados))]["params"].umbral_espera
    d = {n: datos_escenario(r) for n, r in resultados.items()}
    buenas = [n for n in resultados if cumple_meta(d[n], umbral)]
    if not buenas:
        return None
    eficientes = [n for n in buenas if OCIOSO <= d[n]["uso"] < SATURACION]
    sin_sobra = [n for n in buenas if d[n]["uso"] >= OCIOSO]
    return min(eficientes or sin_sobra or buenas, key=lambda n: d[n]["libres"])


def veredicto_escenarios(resultados):
    """(color, frase) corta: qué alternativa conviene. El detalle (criterios ✓/✗) va en «¿Por qué?»."""
    nombres = list(resultados)
    umbral = resultados[nombres[0]]["params"].umbral_espera
    d = {n: datos_escenario(resultados[n]) for n in nombres}
    base = d[nombres[0]]
    mejor = recomendacion_escenarios(resultados)
    recepcion = nota_recepcion(*_recepcion(resultados[nombres[0]]))
    if mejor is None:
        cerca = min(nombres, key=lambda n: d[n]["p_mala"])
        return "rojo", (f"Ninguna alternativa cumple la meta: aun con «{cerca}», la espera es de "
                        f"{d[cerca]['espera']:.0f} min y {frecuencia_dias(d[cerca]['p_mala'])} pasa de {umbral:g} min. "
                        f"Mira «¿Cuánto personal?»." + recepcion)
    m = d[mejor]
    if mejor == nombres[0]:
        frase = f"Recomendada: mantener la situación actual: ya cumple la meta ({m['espera']:.1f} min de espera)."
    else:
        contratar = "sin contratar" if m["medicos"] == base["medicos"] else f"con {m['medicos']} médicos"
        frase = (f"Recomendada: «{mejor}»: la espera baja de {base['espera']:.1f} a {m['espera']:.1f} min "
                 f"{contratar}.")
    if m["uso"] >= SATURACION:
        frase += f" Ojo: los médicos quedarían sin margen (ocupados el {m['uso']:.0%})."
    elif m["uso"] < OCIOSO:
        frase += " Pero sobra personal: revisa «¿Cuántos médicos?»."
    color = "verde" if OCIOSO <= m["uso"] < SATURACION else "naranja"
    return color, frase + recepcion


# --------------------------------------------------------------------------- #
#  «¿Por qué?»: los criterios con que se decide (✓ / ✗ por alternativa)
# --------------------------------------------------------------------------- #
def criterios(d, umbral):
    """[(criterio, cumple, valor)] para una alternativa (d = datos_escenario)."""
    return [(f"Espera promedio ≤ {umbral:g} min", d["espera"] <= umbral, f"{d['espera']:.1f} min"),
            (f"Casi nunca pasa de {umbral:g} min (< {CASI_NUNCA:.0%} de los días)", d["p_mala"] < CASI_NUNCA,
             f"{d['p_mala']:.1%}"),
            (f"Médicos en zona eficiente ({OCIOSO:.0%}–{SATURACION:.0%})", OCIOSO <= d["uso"] < SATURACION,
             f"{d['uso']:.0%}")]


def resultado_criterios(d, umbral):
    if not cumple_meta(d, umbral):
        return "No cumple la meta"
    if d["uso"] < OCIOSO:
        return "Sobra personal"
    if d["uso"] >= SATURACION:
        return "Sin margen"
    return "Cumple"


def tabla_por_que(resultados, elegida, etiqueta_elegida, regla):
    """{"columnas", "filas": [(criterio, [(ok, valor)...])], "resultado": [texto...], "regla"}."""
    nombres = list(resultados)
    umbral = resultados[nombres[0]]["params"].umbral_espera
    d = [datos_escenario(resultados[n]) for n in nombres]
    por_alt = [criterios(x, umbral) for x in d]
    filas = [(por_alt[0][k][0], [(c[k][1], c[k][2]) for c in por_alt]) for k in range(len(por_alt[0]))]
    resultado = [etiqueta_elegida if n == elegida else resultado_criterios(x, umbral) for n, x in zip(nombres, d)]
    return {"columnas": nombres, "filas": filas, "resultado": resultado, "elegida": nombres.index(elegida)
            if elegida in nombres else None, "regla": regla}


def por_que_escenarios(resultados):
    return tabla_por_que(
        resultados, recomendacion_escenarios(resultados), "★ Recomendada",
        "Primero, que cumpla la meta (✓ en las dos primeras filas). Entre las que cumplen, se elige la que "
        "deja a los médicos en la zona eficiente con menos horas sin atender: buen servicio sin pagar de más.")


def _recepcion(resultado):
    r = resultado["resumen"]
    return r["utilizacion_admision"]["media"], r["espera_admision"]["media"], resultado["params"]


def detalle_escenario(d, umbral):
    """Dos líneas cortas para la tarjeta de un escenario."""
    dias = frecuencia_dias(d["p_mala"])
    linea1 = f"{dias[0].upper()}{dias[1:]} pasa de {umbral:g} min"
    linea2 = f"Médicos ocupados {d['uso']:.0%} · {d['libres']:.1f} h libres"
    if d["uso"] < OCIOSO:
        linea2 = f"Ocupados {d['uso']:.0%} · {d['libres']:.1f} h libres · sobra personal"
    elif d["uso"] >= SATURACION:
        linea2 = f"Ocupados {d['uso']:.0%} · {d['libres']:.1f} h libres · sin margen"
    return linea1, linea2


# --------------------------------------------------------------------------- #
#  ¿Cuánto personal? (la pregunta gerencial): los mismos días con varias combinaciones de
#  ventanillas y médicos. Se evalúan juntas: con más ventanillas llegan más rápido a los médicos.
# --------------------------------------------------------------------------- #
def personal_a_probar(params):
    """(ventanillas, médicos) a probar: alrededor del mínimo que no se satura (carga < 100 %) y lo de hoy."""
    def alrededor(media_servicio, actual):
        minimo = int(media_servicio // params.media_entre_llegadas) + 1     # carga teórica < 1
        return sorted({actual} | {n for n in (minimo - 1, minimo, minimo + 1) if n >= 1})
    ventanillas = alrededor(params.media_registro, params.n_ventanillas)[:4]
    medicos = alrededor(params.media_consulta, params.n_medicos)[:5]
    return ventanillas, medicos


def nombre_personal(v, m):
    return (f"{v} ventanilla" + ("s" if v != 1 else "") + " · " + f"{m} médico" + ("s" if m != 1 else ""))


def criterios_personal(d, umbral):
    """[(criterio, cumple, valor)] de una combinación de personal."""
    return [(f"Espera total (recepción + médico) ≤ {umbral:g} min", d["total"] <= umbral, f"{d['total']:.1f} min"),
            (f"Casi nunca pasa de {umbral:g} min con el médico (< {CASI_NUNCA:.0%})", d["p_mala"] < CASI_NUNCA,
             f"{d['p_mala']:.1%}"),
            (f"Recepción sin saturar (< {SATURACION:.0%})", d["uso_adm"] < SATURACION, f"{d['uso_adm']:.0%}"),
            (f"Médicos en zona eficiente ({OCIOSO:.0%}–{SATURACION:.0%})", OCIOSO <= d["uso"] < SATURACION,
             f"{d['uso']:.0%}")]


def cumple_personal(d, umbral):
    return all(ok for _c, ok, _v in criterios_personal(d, umbral)[:3])


def recomendacion_personal(barrido):
    """((v, m) recomendado, (v, m) mínimo que cumple). barrido = {(ventanillas, médicos): resultado}.

    Se busca el equipo más chico (menos personas) que cumple la meta en recepción y con el médico.
    Si ese equipo deja a los médicos ocupados menos del 50 %, se prueba con un médico menos: si la
    espera total promedio sigue bajo la meta, esa es la respuesta (equilibrio).
    """
    umbral = next(iter(barrido.values()))["params"].umbral_espera
    d = {k: datos_escenario(r) for k, r in barrido.items()}
    buenas = [k for k in d if cumple_personal(d[k], umbral)]
    if not buenas:
        return None, None
    minimo = min(buenas, key=lambda k: (k[0] + k[1], not (OCIOSO <= d[k]["uso"] < SATURACION), d[k]["libres"]))
    v, m = minimo
    if d[minimo]["uso"] < OCIOSO and (v, m - 1) in d and d[(v, m - 1)]["total"] <= umbral \
            and d[(v, m - 1)]["uso_adm"] < SATURACION:
        return (v, m - 1), minimo
    return minimo, minimo


def veredicto_personal(barrido, actual):
    """(color, frase) corta: respuesta a «¿cuánto personal necesita la clínica?». Detalle en «¿Por qué?»."""
    umbral = next(iter(barrido.values()))["params"].umbral_espera
    d = {k: datos_escenario(r) for k, r in barrido.items()}
    rec, minimo = recomendacion_personal(barrido)
    if rec is None:
        mayor = max(d, key=lambda k: k[0] + k[1])
        return "rojo", (f"Ni con {nombre_personal(*mayor)} se cumple la meta ({d[mayor]['total']:.0f} min de espera "
                        f"total). Hay que probar con más personal o una consulta más corta.")
    r = d[rec]
    texto = nombre_personal(*rec).replace(" · ", " y ")
    detalle = (f"espera total de {r['total']:.1f} min (recepción {r['espera_adm']:.1f} + médico "
               f"{r['espera']:.1f}) y médicos ocupados el {r['uso']:.0%}")
    hoy = ""
    if actual in d and actual != rec:
        hoy = f" Hoy ({nombre_personal(*actual).replace(' · ', ' y ')}) se espera {d[actual]['total']:.0f} min."
    if rec == minimo:
        return "verde", f"Respuesta: {texto}: {detalle}.{hoy}"
    return "naranja", (f"Respuesta: {texto}: {detalle}. Con un médico más ya sobra personal "
                       f"({d[minimo]['uso']:.0%} ocupados). Ojo: {frecuencia_dias(r['p_mala'])} pasa de "
                       f"{umbral:g} min; acortar la consulta lo corrige.{hoy}")


def estado_personal(d, umbral):
    """Color y texto corto de una celda de la matriz de personal."""
    if not cumple_personal(d, umbral):
        if d["uso_adm"] >= SATURACION:
            return "rojo", "recepción saturada"
        if d["total"] > umbral:
            return "rojo", f"espera > {umbral:g} min"
        return "rojo", f"{d['p_mala']:.0%} de los días > {umbral:g} min"
    if d["uso"] < OCIOSO:
        return "naranja", "sobra personal"
    return "verde", "cumple"


def por_que_personal(barrido, actual):
    """Tabla de criterios para la respuesta y sus vecinos (un recurso menos / más) y lo de hoy."""
    elegido, _minimo = recomendacion_personal(barrido)
    umbral = next(iter(barrido.values()))["params"].umbral_espera
    d = {k: datos_escenario(r) for k, r in barrido.items()}
    rec = elegido or max(d, key=lambda k: k[0] + k[1])    # sin respuesta: se muestra el equipo más grande
    v, m = rec
    columnas = []
    for k in (actual, (v - 1, m), (v, m - 1), rec, (v, m + 1)):
        if k in d and k not in columnas:
            columnas.append(k)
    por_col = [criterios_personal(d[k], umbral) for k in columnas]
    filas = [(por_col[0][i][0], [(c[i][1], c[i][2]) for c in por_col]) for i in range(len(por_col[0]))]
    resultado = ["★ Respuesta" if k == elegido else estado_personal(d[k], umbral)[1].capitalize()
                 for k in columnas]
    nombres = [nombre_personal(*k) + (" (hoy)" if k == actual else "") for k in columnas]
    return {"columnas": nombres, "filas": filas, "resultado": resultado,
            "elegida": columnas.index(elegido) if elegido else None,
            "regla": "Se busca el equipo más chico (menos personas) que cumple las tres primeras filas. Si deja "
                     "a los médicos ocupados menos del 50 % (sobra personal), se prueba con un médico menos: si la "
                     "espera total promedio sigue bajo la meta, esa es la respuesta. Ventanillas y médicos se "
                     "evalúan juntos: con más ventanillas, los pacientes llegan antes al médico."}


# (clave, título, escala, formato, unidad del cambio). "libres" se calcula de la utilización.
METRICAS_ESCENARIO = (
    ("espera", "Espera por un médico", "espera_consulta", 1, "{:.1f} min", "min"),
    ("p_mala", "Días con espera > meta", "espera_mayor_umbral", 100, "{:.1f}%", "pts"),
    ("uso", "Médicos ocupados", "utilizacion_medicos", 100, "{:.0f}%", "pts"),
    ("libres", "Horas libres de los médicos al día", None, 1, "{:.1f} h", "h"),
)


def comparacion_escenarios(resultados):
    """{escenario: {métrica: {"valor", "texto", "dif"}}}; dif = cambio contra el actual con su IC 95 %.

    Se compara día por día (las mismas semillas en todos los escenarios): diferencia pareada.
    """
    from montecarlo import diferencia_pareada
    nombres = list(resultados)

    def serie(nombre, metrica):
        clave, escala = metrica[2], metrica[3]
        p = resultados[nombre]["params"]
        if clave is None:
            return [{"v": horas_libres(r["utilizacion_medicos"], p)} for r in resultados[nombre]["replicas"]]
        return [{"v": r[clave] * escala} for r in resultados[nombre]["replicas"]]

    salida = {}
    for nombre in nombres:
        salida[nombre] = {}
        for m in METRICAS_ESCENARIO:
            valores = serie(nombre, m)
            valor = sum(x["v"] for x in valores) / len(valores)
            dif = None
            if nombre != nombres[0]:
                dif = diferencia_pareada(valores, serie(nombres[0], m), "v")
            salida[nombre][m[0]] = {"valor": valor, "texto": m[4].format(valor), "dif": dif}
    return salida


def texto_cambio(dif, unidad):
    """{'media': -8.03, ...} -> '−8.0 min'; si es 0 -> 'igual'."""
    if dif is None:
        return "base"
    if abs(dif["media"]) < 0.05:
        return "igual"
    return f"{dif['media']:+.1f} {unidad}".replace("-", "−")
