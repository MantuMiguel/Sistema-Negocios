"""Gráficos del simulador (matplotlib), sin nada de interfaz.

Cada función recibe una Figure ya creada y la vuelve a dibujar desde cero.
Así la app solo tiene que llamar a `canvas.draw_idle()` después.
(Parecido a un "renderer" en Java: recibe datos y pinta, no sabe de botones.)
"""

import math

import matplotlib
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, PercentFormatter

from estilo import C
from vivo import asignar_servidores

FUENTE = 9


def preparar_estilo():
    """Estilo suave tipo macOS para todos los gráficos (se llama una vez)."""
    matplotlib.rcParams.update({
        "font.size": FUENTE,
        "axes.edgecolor": C["borde"],
        "axes.labelcolor": C["texto2"],
        "axes.titlecolor": C["texto"],
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": "#EEEEF2",
        "grid.linewidth": 0.8,
        "xtick.color": C["texto2"],
        "ytick.color": C["texto2"],
        "xtick.major.size": 0,
        "ytick.major.size": 0,
        "legend.frameon": False,
        "legend.fontsize": FUENTE - 1,
        # misma familia que la app si existe (si no, matplotlib usa la siguiente de la lista)
        "font.family": "sans-serif",
        "font.sans-serif": ["Helvetica Neue", "Helvetica", "Segoe UI", "Arial", "DejaVu Sans"],
    })


def _ejes_vivo(fig):
    """Ejes compactos para el panel angosto: letra chica y leyenda ARRIBA, fuera del gráfico."""
    ax = _ejes(fig)
    ax.tick_params(labelsize=FUENTE - 1.5)
    return ax


def _leyenda_arriba(ax):
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2, borderaxespad=0.1, handlelength=1.4,
              columnspacing=1.2, fontsize=FUENTE - 1)


def nueva_figura():
    return Figure(figsize=(4, 2.6), dpi=100, facecolor=C["tarjeta"], layout="constrained")


def _ejes(fig):
    fig.clear()
    ax = fig.add_subplot(111)
    ax.set_facecolor(C["tarjeta"])
    return ax


# --------------------------------------------------------------------------- #
#  Gráfico 1: evolución de las colas en el tiempo
# --------------------------------------------------------------------------- #
def dibujar_colas(fig, resultado):
    ax = _ejes(fig)
    serie = resultado.serie_colas
    if not serie:
        return
    # Varios eventos pueden ocurrir en el mismo minuto (llega y entra al instante):
    # se queda solo el último estado de cada minuto para no dibujar picos de duración 0.
    ultimo = {}
    for fila in serie:
        ultimo[fila[0]] = (fila[3], fila[4])
    t = [0.0] + list(ultimo)
    adm = [0] + [v[0] for v in ultimo.values()]
    con = [0] + [v[1] for v in ultimo.values()]

    for valores, color, nombre in ((adm, C["acento"], "Admisión"), (con, C["naranja"], "Consulta")):
        ax.step(t, valores, where="post", color=color, linewidth=1.6, label=nombre)
        ax.fill_between(t, valores, step="post", color=color, alpha=0.12, linewidth=0)

    cierre = resultado.params.duracion
    ax.axvline(cierre, color=C["texto3"], linestyle="--", linewidth=1)
    ax.annotate("cierre", (cierre, 1), xycoords=("data", "axes fraction"), xytext=(-3, -2),
                textcoords="offset points", va="top", ha="right", fontsize=FUENTE - 1, color=C["texto2"])

    ax.set_xlim(0, max(t[-1], cierre) + 5)
    ax.set_ylim(0, max(max(adm), max(con), 1) + 0.5)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_xlabel("Minuto de la jornada")
    ax.set_ylabel("Pacientes en cola")
    ax.legend(loc="upper left", ncols=2)


# --------------------------------------------------------------------------- #
#  Gráfico 2: espera por etapa (admisión vs consulta)
# --------------------------------------------------------------------------- #
def dibujar_esperas(fig, resultado, ind):
    ax = _ejes(fig)
    pacientes = resultado.pacientes
    etapas = (("Admisión", [x.espera_admision for x in pacientes], ind["espera_admision"], C["acento"]),
              ("Consulta", [x.espera_consulta for x in pacientes], ind["espera_consulta"], C["naranja"]))
    for fila, (nombre, valores, promedio, color) in enumerate(etapas):
        ax.barh(fila, promedio, height=0.55, color=color, alpha=0.25, zorder=1)
        # Un punto por paciente, con un pequeño desplazamiento vertical fijo (no aleatorio)
        desplazamiento = [((i * 37) % 11 - 5) * 0.035 for i in range(len(valores))]
        ax.scatter(valores, [fila + d for d in desplazamiento], s=12, color=color, alpha=0.75,
                   linewidths=0, zorder=2)
        ax.annotate(f"{promedio:.1f} min", (promedio, fila + 0.3), xytext=(4, 0), textcoords="offset points",
                    va="bottom", fontsize=FUENTE, fontweight="bold", color=C["texto"])

    umbral = resultado.params.umbral_espera
    ax.axvline(umbral, color=C["rojo"], linestyle="--", linewidth=1)
    ax.annotate(f"umbral {umbral:g}", (umbral, 1), xycoords=("data", "axes fraction"), xytext=(-3, -2),
                textcoords="offset points", va="top", ha="right", fontsize=FUENTE - 1, color=C["rojo"])

    ax.set_yticks([0, 1], [e[0] for e in etapas])
    ax.set_ylim(-0.6, 1.75)
    maximo = max([umbral] + [v for e in etapas for v in e[1]])
    ax.set_xlim(0, maximo * 1.1 + 1)
    ax.set_xlabel("Minutos de espera")
    ax.grid(axis="y", visible=False)


# --------------------------------------------------------------------------- #
#  Gráfico 3: utilización de recursos (cada ventanilla y cada médico)
# --------------------------------------------------------------------------- #
def utilizacion_por_servidor(resultado, inicio, fin, capacidad):
    """Fracción de la jornada que estuvo ocupado cada servidor (solo minutos dentro del horario)."""
    duracion = resultado.params.duracion
    asignacion = asignar_servidores(resultado.pacientes, inicio, fin, capacidad)
    ocupado = [0.0] * capacidad
    for x in resultado.pacientes:
        a, b = min(getattr(x, inicio), duracion), min(getattr(x, fin), duracion)
        ocupado[asignacion[x.id]] += max(0.0, b - a)
    return [o / duracion for o in ocupado]


def dibujar_utilizacion(fig, resultado, ind):
    ax = _ejes(fig)
    p = resultado.params
    ventanillas = utilizacion_por_servidor(resultado, "inicio_registro", "fin_registro", p.n_ventanillas)
    medicos = utilizacion_por_servidor(resultado, "inicio_consulta", "fin_consulta", p.n_medicos)

    nombres = [f"Ventan. {i + 1}" for i in range(len(ventanillas))] + \
              [f"Médico {i + 1}" for i in range(len(medicos))]
    valores = ventanillas + medicos
    colores = [C["acento"]] * len(ventanillas) + [C["naranja"]] * len(medicos)
    posiciones = list(range(len(valores)))[::-1]        # de arriba hacia abajo

    ax.barh(posiciones, [1] * len(valores), height=0.6, color=C["control"], zorder=1)
    ax.barh(posiciones, valores, height=0.6, color=colores, zorder=2)
    for y, v in zip(posiciones, valores):
        ax.annotate(f"{v:.0%}", (v, y), xytext=(4, 0), textcoords="offset points", va="center",
                    fontsize=FUENTE, fontweight="bold", color=C["texto"])

    promedio = ind["utilizacion_medicos"]
    ax.axvline(promedio, color=C["texto2"], linestyle=":", linewidth=1)
    ax.annotate(f"prom. {promedio:.0%}", (promedio, 1), xycoords=("data", "axes fraction"),
                xytext=(0, 2), textcoords="offset points", ha="center", va="bottom",
                fontsize=FUENTE - 1, color=C["texto2"])

    ax.set_yticks(posiciones, nombres)
    ax.set_xlim(0, 1.2)
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_xticks([0, 0.5, 1])
    ax.set_xlabel("Tiempo ocupado")
    ax.grid(axis="y", visible=False)


# --------------------------------------------------------------------------- #
#  Dashboard EN VIVO: los mismos datos, pero solo hasta el minuto t de la reproducción
# --------------------------------------------------------------------------- #
def estado_medicos(resultado, t, medico_de=None):
    """Por cada médico: (ocupado_ahora, pacientes_terminados, utilización hasta t).

    La utilización se mide igual que en modelo.calcular_indicadores: tiempo atendiendo dentro de la
    jornada / tiempo transcurrido de la jornada. Así, al cierre coincide con el indicador oficial.
    """
    p = resultado.params
    if medico_de is None:
        medico_de = asignar_servidores(resultado.pacientes, "inicio_consulta", "fin_consulta", p.n_medicos)
    datos = [[False, 0, 0.0] for _ in range(p.n_medicos)]
    for x in resultado.pacientes:
        k = medico_de[x.id]
        if x.inicio_consulta <= t < x.fin_consulta:
            datos[k][0] = True
        if x.fin_consulta <= t:
            datos[k][1] += 1
        dentro = min(t, p.duracion)
        datos[k][2] += max(0.0, min(x.fin_consulta, dentro) - min(x.inicio_consulta, dentro))
    for d in datos:
        d[2] = d[2] / min(t, p.duracion) if t > 0 else 0.0
    return datos


def dibujar_flujo_vivo(fig, resultado, t):
    """Pacientes que llegaron vs. atendidos (acumulado) hasta el minuto t."""
    ax = _ejes_vivo(fig)
    fin = resultado.fin_simulacion
    llegadas = sorted(x.llegada for x in resultado.pacientes if x.llegada <= t)
    salidas = sorted(x.fin_consulta for x in resultado.pacientes if x.fin_consulta <= t)
    for tiempos, color, nombre in ((llegadas, C["acento"], "Llegaron"), (salidas, C["verde"], "Atendidos")):
        xs = [0.0] + tiempos + [t]
        ys = [0] + list(range(1, len(tiempos) + 1)) + [len(tiempos)]
        ax.step(xs, ys, where="post", color=color, linewidth=1.8, label=f"{nombre}: {len(tiempos)}")
    ax.axvline(resultado.params.duracion, color=C["texto3"], linestyle="--", linewidth=1)
    ax.set_xlim(0, fin + 5)
    ax.set_ylim(0, len(resultado.pacientes) + 2)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=4))
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
    _leyenda_arriba(ax)


def dibujar_donas_vivo(fig, resultado, t, estados):
    """Una dona por médico (ocupado vs libre hasta t) y otra para admisión, como en FlexSim."""
    fig.clear()
    n = len(estados)
    columnas = min(5, n) if n > 4 else n
    filas = math.ceil(n / columnas)
    escala = 1.0 if columnas <= 3 else 0.8
    for k, (ocupado_ahora, atendidos, fraccion) in enumerate(estados):
        ax = fig.add_subplot(filas, columnas, k + 1)
        ax.set_facecolor(C["tarjeta"])
        color = C["verde"] if ocupado_ahora else C["acento"]
        ax.pie([fraccion, max(0.0, 1 - fraccion)] if t > 0 else [0, 1], colors=[color, C["control"]],
               startangle=90, counterclock=False, wedgeprops={"width": 0.28, "linewidth": 0})
        ax.text(0, 0.08, f"{fraccion:.0%}", ha="center", va="center", fontsize=(FUENTE + 3) * escala,
                fontweight="bold", color=C["texto"])
        ax.text(0, -0.28, "utilización", ha="center", va="center", fontsize=(FUENTE - 2) * escala,
                color=C["texto2"])
        # Debajo, el estado EN ESTE MOMENTO (no confundir con la utilización acumulada)
        ax.text(0, -1.32, "● atendiendo" if ocupado_ahora else "● libre", ha="center", va="center",
                fontsize=(FUENTE - 1.5) * escala, color=C["verde"] if ocupado_ahora else C["texto3"])
        ax.set_title(f"Médico {k + 1}" if columnas <= 3 else f"M{k + 1}", fontsize=(FUENTE - 0.5) * escala,
                     color=C["texto2"], pad=2)
        ax.set_aspect("equal")
        ax.set_ylim(-1.5, 1.1)


def dibujar_colas_vivo(fig, resultado, t):
    """Colas de admisión y consulta hasta el minuto t (eje fijo para que no salte)."""
    ax = _ejes_vivo(fig)
    ultimo = {}
    for fila in resultado.serie_colas:
        if fila[0] > t:
            break
        ultimo[fila[0]] = (fila[3], fila[4])
    xs = [0.0] + list(ultimo) + [t]
    adm = [0] + [v[0] for v in ultimo.values()]
    con = [0] + [v[1] for v in ultimo.values()]
    adm.append(adm[-1])
    con.append(con[-1])
    for valores, color, nombre in ((adm, C["acento"], "Admisión"), (con, C["naranja"], "Consulta")):
        ax.step(xs, valores, where="post", color=color, linewidth=1.5, label=nombre)
        ax.fill_between(xs, valores, step="post", color=color, alpha=0.12, linewidth=0)
    maximo = max((fila[3] for fila in resultado.serie_colas), default=0)
    maximo = max(maximo, max((fila[4] for fila in resultado.serie_colas), default=0), 1)
    ax.set_xlim(0, resultado.fin_simulacion + 5)
    ax.set_ylim(0, maximo + 0.5)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=3))
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
    _leyenda_arriba(ax)


if __name__ == "__main__":
    # Prueba rápida: guarda los 3 gráficos como PNG (sin abrir la app)
    from parametros import Parametros
    from modelo import ejecutar_simulacion, calcular_indicadores

    preparar_estilo()
    res = ejecutar_simulacion(Parametros(), semilla=456)
    ind = calcular_indicadores(res)
    for nombre, dibujar in (("colas", lambda f: dibujar_colas(f, res)),
                            ("esperas", lambda f: dibujar_esperas(f, res, ind)),
                            ("utilizacion", lambda f: dibujar_utilizacion(f, res, ind))):
        fig = nueva_figura()
        dibujar(fig)
        fig.savefig(f"prueba_{nombre}.png")
        print("Guardado prueba_" + nombre + ".png")
