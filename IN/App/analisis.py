"""
Lectura automática de UNA jornada: convierte los números en frases para el gerente.

No tiene nada de interfaz (igual que un "service" en Spring): la app solo muestra
lo que estas funciones devuelven. Todas reciben el ResultadoJornada de modelo.py y
el diccionario de calcular_indicadores().
"""

SATURACION = 0.85        # utilización a partir de la cual el recurso se considera sobrecargado
OCIOSO = 0.50            # utilización por debajo de la cual hay capacidad de sobra


def estado_paciente(paciente, duracion):
    """('Atendido' | 'Pendiente' | 'Sin iniciar', etiqueta para colorear la fila)."""
    if paciente.inicio_consulta > duracion:
        return "Sin iniciar", "sin_iniciar"
    if paciente.fin_consulta > duracion:
        return "Pendiente", "pendiente"
    return "Atendido", ""


def _nivel_utilizacion(u):
    if u >= SATURACION:
        return "rojo", "muy cargados"
    if u < OCIOSO:
        return "naranja", "con bastante tiempo libre"
    return "verde", "con una carga equilibrada"


def pico_cola(resultado, indice):
    """(máximo, minuto en que se alcanza por primera vez) de la cola de admisión (3) o consulta (4)."""
    maximo, minuto = 0, 0.0
    for fila in resultado.serie_colas:
        if fila[indice] > maximo:
            maximo, minuto = fila[indice], fila[0]
    return maximo, minuto


def lectura_jornada(resultado, ind):
    """Cuatro ideas clave: [(color, título, texto), ...]."""
    p = resultado.params
    horas = p.duracion / 60
    esperado = 60 / p.media_entre_llegadas
    por_hora = ind["recibidos"] / horas if horas else 0
    umbral = p.umbral_espera
    pacientes = resultado.pacientes
    largos = sum(1 for x in pacientes if x.espera_consulta > umbral)
    u = ind["utilizacion_medicos"]
    color_u, texto_u = _nivel_utilizacion(u)

    # 1) Demanda
    diferencia = por_hora - esperado
    if abs(diferencia) < 0.5:
        comparacion = "lo normal"
    elif diferencia > 0:
        comparacion = "un día más cargado de lo normal"
    else:
        comparacion = "un día más tranquilo de lo normal"
    demanda = ("acento", "Demanda",
               f"Llegaron {ind['recibidos']} pacientes ({por_hora:.1f} por hora; se esperan {esperado:.1f}): "
               f"{comparacion}.")

    # 2) Cuello de botella: la etapa con más espera
    adm, con = ind["espera_admision"], ind["espera_consulta"]
    if con >= adm:
        veces = f"{con / adm:.0f} veces" if adm > 0.05 else "mucho"
        cuello = (color_u, "Cuello de botella: la consulta",
                  f"Se espera {con:.1f} min por un médico ({veces} más que en admisión, {adm:.1f} min). "
                  f"Los médicos estuvieron ocupados el {u:.0%} del horario: {texto_u}.")
    else:
        cuello = ("naranja", "Cuello de botella: la admisión",
                  f"Se espera {adm:.1f} min en ventanilla y {con:.1f} min por un médico. "
                  f"Conviene revisar la ventanilla antes que los médicos.")

    # 3) Riesgo: pacientes que superan el umbral
    if largos == 0:
        riesgo = ("verde", f"Nadie esperó más de {umbral:g} min",
                  f"Todos los pacientes empezaron su consulta en menos de {umbral:g} min. "
                  f"La espera promedio ({con:.1f} min) está bajo el umbral.")
    else:
        color = "rojo" if con > umbral else "naranja"
        riesgo = (color, f"{largos} de {len(pacientes)} esperaron más de {umbral:g} min",
                  f"La espera promedio es {con:.1f} min ({'sobre' if con > umbral else 'bajo'} el umbral), "
                  f"pero {largos / len(pacientes):.0%} de los pacientes la superó en las horas pico.")

    # 4) Cierre
    pend, sin_iniciar = ind["pendientes"], ind["sin_iniciar_al_cierre"]
    if pend == 0:
        cierre = ("verde", "Cierre a tiempo", "Todos terminaron su atención antes de la hora de cierre.")
    else:
        extra = resultado.fin_simulacion - p.duracion
        cierre = ("rojo" if sin_iniciar else "naranja", f"{pend} pendiente(s) al cierre",
                  f"{pend - sin_iniciar} ya estaban en consulta y {sin_iniciar} aún en cola. "
                  f"El último paciente salió {extra:.0f} min después del cierre.")
    return [demanda, cuello, riesgo, cierre]


def conclusion_colas(resultado):
    max_adm, _ = pico_cola(resultado, 3)
    max_con, minuto = pico_cola(resultado, 4)
    if max_con == 0 and max_adm == 0:
        return "Nunca se formó cola: los recursos sobran para esta demanda."
    hora = f"{int(minuto // 60) + 8:02d}:{int(minuto % 60):02d}"          # la jornada empieza a las 08:00
    return (f"La cola de consulta llegó a {max_con} paciente(s) en el minuto {minuto:.0f} (≈ {hora} h); "
            f"la de admisión, a {max_adm}.")


def conclusion_esperas(resultado, ind):
    umbral = resultado.params.umbral_espera
    adm, con = ind["espera_admision"], ind["espera_consulta"]
    largos = sum(1 for x in resultado.pacientes if x.espera_consulta > umbral)
    etapa = "la consulta" if con >= adm else "la admisión"
    return (f"Se espera más en {etapa}. {largos} paciente(s) a la derecha de la línea roja "
            f"(más de {umbral:g} min).")


def conclusion_utilizacion(ind):
    u = ind["utilizacion_medicos"]
    _, texto = _nivel_utilizacion(u)
    return (f"Médicos ocupados el {u:.0%} del horario ({texto}); la ventanilla, el "
            f"{ind['utilizacion_admision']:.0%}.")
