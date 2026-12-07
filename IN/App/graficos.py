"""Gráficos del simulador (matplotlib), sin nada de interfaz.

Cada función recibe una Figure ya creada y la vuelve a dibujar desde cero.
Así la app solo tiene que llamar a `canvas.draw_idle()` después.
(Parecido a un "renderer" en Java: recibe datos y pinta, no sabe de botones.)
"""

import math
import time

import matplotlib
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from matplotlib.transforms import Bbox
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.ticker import MaxNLocator, PercentFormatter

from estilo import C
from vivo import asignar_servidores
import analisis
import montecarlo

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


class LienzoSuave(FigureCanvasTkAgg):
    """Lienzo de matplotlib que se redibuja UNA vez cuando el tamaño deja de cambiar.

    Al mostrar u ocultar la barra lateral, Tk manda varios <Configure> seguidos; el
    lienzo normal redibuja el gráfico en cada uno (lento). Aquí se espera 60 ms de calma.
    """

    def __init__(self, figura, master=None):
        super().__init__(figura, master=master)
        self._pendiente = None
        self._evento = None
        # Globo con el detalle bajo el mouse: cada gráfico registra su función con activar_hover()
        self.globo = None                  # estilo.Globo de la ventana (lo asigna la app)
        self._animacion = None
        self._piezas = None
        self.al_clic = None
        self.al_redimensionar = None                # función de la app: qué hacer al hacer clic (ver activar_clic)
        self._cursor = ""
        self.mpl_connect("motion_notify_event", self._al_mover)
        self.mpl_connect("button_press_event", self._al_presionar)
        self.mpl_connect("figure_leave_event", lambda _e: self._ocultar_globo())

    def _ocultar_globo(self):
        if self.globo is not None:
            self.globo.ocultar()
        self._poner_cursor("")

    def _poner_cursor(self, cursor):
        if cursor != self._cursor:                       # "hand2" = manito: se puede hacer clic
            self._cursor = cursor
            self.get_tk_widget().configure(cursor=cursor)

    def _al_presionar(self, evento):
        funcion = self._funcion_de(getattr(self.figure, "_clic", None), evento.inaxes)
        if self.al_clic is None or funcion is None or evento.xdata is None:
            return
        elegido = funcion(evento.xdata, evento.ydata)
        if elegido is not None:
            self._ocultar_globo()
            self.al_clic(elegido)

    @staticmethod
    def _funcion_de(datos, ax):
        """fig._hover / fig._clic: (ax, función) o una lista de ellos (gráficos con varios paneles)."""
        if not datos or ax is None:
            return None
        for eje, funcion in (datos if isinstance(datos, list) else [datos]):
            if eje is ax:
                return funcion
        return None

    def _al_mover(self, evento):
        funcion = self._funcion_de(getattr(self.figure, "_hover", None), evento.inaxes)
        if self.globo is None or funcion is None:
            self._ocultar_globo()
            return
        contenido = funcion(evento.xdata, evento.ydata)
        if contenido is None:
            self._ocultar_globo()
            return
        clic = self._funcion_de(getattr(self.figure, "_clic", None), evento.inaxes)
        self._poner_cursor("hand2" if clic and self.al_clic and clic(evento.xdata, evento.ydata) is not None
                           else "")
        widget = self.get_tk_widget()
        tk_evento = getattr(evento, "guiEvent", None)
        if tk_evento is not None and hasattr(tk_evento, "x_root"):
            x_root, y_root = tk_evento.x_root, tk_evento.y_root
        else:                                            # evento simulado (pruebas)
            escala = widget.winfo_width() / max(1.0, self.figure.bbox.width)
            x_root = widget.winfo_rootx() + evento.x * escala
            y_root = widget.winfo_rooty() + widget.winfo_height() - evento.y * escala
        self.globo.mostrar(contenido, int(x_root), int(y_root), dueno=widget)

    # ------------------------------------------------------------------ #
    #  Animación de entrada: el gráfico se "construye" de izquierda a derecha
    # ------------------------------------------------------------------ #
    def animar(self, duracion=1000):
        """Construye el gráfico pieza por pieza (≈ 1 s) sin redibujar la figura entera en cada cuadro.

        Técnica "blitting": se pinta UNA vez el fondo (ejes, cuadrícula, rótulos) y en cada cuadro
        solo se dibujan encima las piezas que van apareciendo. Cada pieza puede marcarse con
        `artista._anim`: "crecer" (un bloque se estira de izquierda a derecha cuando le llega su
        turno), "subir" (una barra vertical crece desde abajo, también por turno), "barrer" (una línea se revela de izquierda a derecha), "aparecer" (se aclara al final)
        o "fondo" (no se anima). Sin marca: bloques -> crecer, líneas -> barrer, textos -> aparecer.
        """
        from matplotlib.text import Text
        self.detener_animacion()
        figura = self.figure
        widget = self.get_tk_widget()
        if not figura.axes or widget.winfo_width() < 60 or widget.winfo_height() < 60:
            return
        piezas = []
        for ax in figura.axes:
            x0, x1 = sorted(ax.get_xlim())
            rango = (x1 - x0) or 1.0
            for art in list(ax.patches) + list(ax.lines) + list(ax.collections) + list(ax.texts):
                if not art.get_visible():
                    continue
                tipo = getattr(art, "_anim", None)
                if tipo is None:
                    if isinstance(art, Text):
                        tipo = "aparecer"
                    elif hasattr(art, "get_width") and hasattr(art, "get_x"):
                        tipo = "fondo" if art.get_width() >= 0.9 * rango else "crecer"
                    else:
                        tipo = "barrer"
                if tipo == "fondo":
                    continue
                pieza = {"art": art, "ax": ax, "tipo": tipo, "alfa": art.get_alpha()}
                if tipo in ("crecer", "subir"):
                    pieza["ancho"] = art.get_width()
                    pieza["alto"] = art.get_height()
                    pieza["inicio"] = 0.6 * min(1.0, max(0.0, (art.get_x() - x0) / rango))
                elif tipo == "barrer":
                    pieza["caja"] = art.get_clip_box()
                elif isinstance(art, Text) and art.get_bbox_patch() is not None:
                    pieza["alfa_caja"] = art.get_bbox_patch().get_alpha()
                art.set_animated(True)                     # el dibujo normal lo salta: queda el fondo
                piezas.append(pieza)
        if not piezas:
            return
        piezas.sort(key=lambda q: q["art"].get_zorder())
        self._piezas = piezas
        self.draw()                                        # fondo sin las piezas (una sola vez)
        self._fondo = self.copy_from_bbox(figura.bbox)
        inicio = time.perf_counter()
        widget = self.get_tk_widget()
        alto = figura.bbox.height

        def suave(t):
            t = min(1.0, max(0.0, t))
            return 1 - (1 - t) ** 3                        # ease-out: rápido al inicio, frena al final

        def paso():
            if any(q["art"].figure is None for q in piezas[:1]):   # la figura se borró: se cancela
                self._animacion, self._piezas = None, None
                return
            avance = min(1.0, (time.perf_counter() - inicio) * 1000 / duracion)
            self.restore_region(self._fondo)
            for q in piezas:
                art, tipo = q["art"], q["tipo"]
                if tipo in ("crecer", "subir"):
                    t = (avance - q["inicio"]) / 0.3
                    if t <= 0:
                        continue
                    if tipo == "crecer":
                        art.set_width(q["ancho"] * suave(t))
                    else:                                  # barra vertical: sube desde el piso
                        art.set_height(q["alto"] * suave(t))
                    art.set_alpha((q["alfa"] if q["alfa"] is not None else 1.0) * min(1.0, t * 2.5))
                elif tipo == "barrer":
                    bbox = q["ax"].bbox
                    borde = bbox.x0 + bbox.width * suave(avance / 0.9)
                    art.set_clip_box(Bbox([[0, 0], [borde, alto]]))
                else:                                      # aparecer
                    t = (avance - 0.6) / 0.4
                    if t <= 0:
                        continue
                    art.set_alpha((q["alfa"] if q["alfa"] is not None else 1.0) * suave(t))
                    if "alfa_caja" in q:
                        a = q["alfa_caja"]
                        art.get_bbox_patch().set_alpha((a if a is not None else 1.0) * suave(t))
                q["ax"].draw_artist(art)
            self.blit(figura.bbox)
            if avance < 1.0:
                self._animacion = widget.after(16, paso)
            else:
                self._animacion = None
                self._restaurar_piezas()               # la imagen final ya está en pantalla

        paso()

    def _restaurar_piezas(self):
        for q in self._piezas or ():
            art = q["art"]
            art.set_animated(False)
            if q["tipo"] == "crecer":
                art.set_width(q["ancho"])
            if q["tipo"] == "subir":
                art.set_height(q["alto"])
            if q["tipo"] == "barrer":
                art.set_clip_box(q["caja"])
            else:
                art.set_alpha(q["alfa"])
            if "alfa_caja" in q:
                art.get_bbox_patch().set_alpha(q["alfa_caja"])
        self._piezas = None

    def detener_animacion(self):
        """Corta una animación en curso y deja el gráfico completo."""
        if self._animacion is not None:
            self.get_tk_widget().after_cancel(self._animacion)
            self._animacion = None
            self._restaurar_piezas()
            self.draw_idle()

    def resize(self, event):
        self._evento = event
        widget = self.get_tk_widget()
        if self._pendiente is not None:
            widget.after_cancel(self._pendiente)
        self._pendiente = widget.after(60, self._aplicar_tamano)

    def _aplicar_tamano(self):
        self._pendiente = None
        evento = self._evento
        if evento is None:
            return
        tamano = (evento.width, evento.height)
        if tamano == getattr(self, "_tamano", None):    # al volver a mostrar la página llega el mismo
            return                                      # tamaño: no hace falta redibujar
        self._tamano = tamano
        self.detener_animacion()                       # un cambio de tamaño termina la animación
        super().resize(evento)
        if self.al_redimensionar:                      # gráficos con márgenes en píxeles: se rehacen
            self.al_redimensionar()


def nueva_figura():
    return Figure(figsize=(4, 2.6), dpi=100, facecolor=C["tarjeta"], layout="constrained")


def activar_hover(fig, ax, funcion):
    """funcion(x, y) -> dict para el globo, o None. La usa LienzoSuave al mover el mouse.

    Si la figura ya tiene un hover en OTRO panel, se agregan los dos (gráficos con varios paneles).
    """
    previo = getattr(fig, "_hover", None)
    if not previo:
        fig._hover = (ax, funcion)
        return
    lista = previo if isinstance(previo, list) else [previo]
    fig._hover = [(eje, f) for eje, f in lista if eje is not ax] + [(ax, funcion)]


def activar_clic(fig, ax, funcion):
    """funcion(x, y) -> lo que se le pasa a lienzo.al_clic, o None (clic fuera de algo útil)."""
    fig._clic = (ax, funcion)


def _ejes(fig):
    fig._hover = None
    fig._clic = None
    fig.clear()
    ax = fig.add_subplot(111)
    ax.set_facecolor(C["tarjeta"])
    return ax


# --------------------------------------------------------------------------- #
#  Gráfico 1: evolución de las colas en el tiempo
# --------------------------------------------------------------------------- #
def _eje_horas(ax, fin):
    """Eje X en horas del día (la jornada abre a las 08:00)."""
    paso = 120 if fin > 300 else 60
    marcas = list(range(0, int(fin) + 1, paso))
    ax.set_xticks(marcas, [analisis.hora(m) for m in marcas])


def dibujar_colas(fig, resultado):
    """Cola promedio cada 15 min (suaviza los escalones minuto a minuto)."""
    ax = _ejes(fig)
    if not resultado.serie_colas:
        return
    inicios, adm, con = analisis.colas_promedio(resultado, paso=15)
    max_adm, max_con = analisis.colas_maximas(resultado, paso=15)
    centros = [t + 7.5 for t in inicios]
    cierre = resultado.params.duracion
    fin = max(resultado.fin_simulacion, cierre) + 5

    pico = analisis.ventana_pico(resultado)
    if pico:
        ax.axvspan(*pico, color=C["naranja"], alpha=0.10, linewidth=0, zorder=0)._anim = "fondo"
    ax.axvspan(cierre, fin, color=C["control"], alpha=0.7, linewidth=0, zorder=0)._anim = "fondo"
    ax.axvline(cierre, color=C["texto3"], linestyle="--", linewidth=1)
    for valores, color, nombre in ((con, C["naranja"], "Consulta"), (adm, C["acento"], "Recepción")):
        ax.plot(centros, valores, color=color, linewidth=2, label=nombre, solid_capstyle="round")
        ax.fill_between(centros, valores, color=color, alpha=0.12, linewidth=0)

    ax.set_xlim(0, fin)
    ax.set_ylim(0, max(max(con), max(adm), 1) * 1.25)
    _eje_horas(ax, fin)
    _leyenda_arriba(ax)

    def hover(x, _y):
        k = int(x // 15)
        if not 0 <= k < len(inicios):
            return None
        nota = None
        if inicios[k] >= cierre:
            nota = "Después del cierre: solo terminan los que ya estaban"
        elif pico and pico[0] <= inicios[k] < pico[1]:
            nota = "La hora con más pacientes esperando"
        llegaron = sum(1 for q in resultado.pacientes if inicios[k] <= q.llegada < inicios[k] + 15)

        def personas(n):
            return "nadie" if n == 0 else f"hasta {n} {'persona' if n == 1 else 'personas'}"

        valor = (f"Hasta {max_con[k]} esperando al médico" if max_con[k]
                 else "Nadie esperando al médico")
        return {"encabezado": f"{analisis.hora(inicios[k])} – {analisis.hora(inicios[k] + 15)}",
                "valor": valor, "color": C["naranja"],
                "filas": [("En la fila de recepción", personas(max_adm[k])),
                          ("Llegaron en estos 15 min", f"{llegaron} paciente{'s' if llegaron != 1 else ''}"),
                          ("Promedio del tramo (la línea)", f"{con[k]:.1f} esperando")],
                "nota": nota}

    activar_hover(fig, ax, hover)


def dibujar_esperas(fig, resultado, ind):
    """Espera promedio en cada etapa contra la meta (umbral)."""
    ax = _ejes(fig)
    umbral = resultado.params.umbral_espera
    etapas = (("Recepción", ind["espera_admision"], C["acento"]), ("Consulta", ind["espera_consulta"], C["naranja"]))
    for fila, (nombre, valor, color) in enumerate(etapas):
        ax.barh(fila, valor, height=0.5, color=color)
        ax.annotate(f"{valor:.1f} min", (valor, fila), xytext=(5, 0), textcoords="offset points", va="center",
                    fontsize=FUENTE + 1, fontweight="bold", color=C["texto"])
    ax.axvline(umbral, color=C["rojo"], linestyle="--", linewidth=1)
    ax.annotate(f"meta {umbral:g} min", (umbral, 1), xycoords=("data", "axes fraction"), xytext=(-3, -2),
                textcoords="offset points", va="top", ha="right", fontsize=FUENTE - 1, color=C["rojo"])
    ax.set_yticks([0, 1], [e[0] for e in etapas])
    ax.set_ylim(-0.6, 1.8)
    ax.set_xlim(0, max(umbral, max(e[1] for e in etapas)) * 1.25)
    ax.set_xlabel("Minutos de espera (promedio)")
    ax.grid(axis="y", visible=False)

    pacientes = resultado.pacientes
    detalle = {0: [x.espera_admision for x in pacientes], 1: [x.espera_consulta for x in pacientes]}

    def hover(_x, y):
        fila = int(round(y))
        if fila not in detalle or abs(y - fila) > 0.4 or not detalle[fila]:
            return None
        esperas = detalle[fila]
        sin_esperar = sum(1 for v in esperas if v < 0.5)
        largos = sum(1 for v in esperas if v > umbral)
        nombre, promedio, color = etapas[fila]
        return {"encabezado": f"ESPERA EN {nombre.upper()}", "valor": f"{promedio:.1f} min en promedio",
                "color": color,
                "filas": [("La más larga", f"{max(esperas):.0f} min"),
                          ("Sin esperar", f"{sin_esperar} de {len(esperas)}"),
                          (f"Más de {umbral:g} min", str(largos))],
                "nota": (f"{largos} paciente(s) superaron la meta" if largos else "Todos dentro de la meta"),
                "color_nota": "rojo" if largos else "verde"}

    activar_hover(fig, ax, hover)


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

    ax.axvspan(0.85, 1.0, color=C["rojo"], alpha=0.07, linewidth=0, zorder=0)      # sobrecarga
    ax.annotate("sobrecarga", (0.925, 1), xycoords=("data", "axes fraction"), xytext=(0, 2),
                textcoords="offset points", ha="center", va="bottom", fontsize=FUENTE - 1, color=C["rojo"])
    ax.barh(posiciones, [1] * len(valores), height=0.6, color=C["control"], zorder=1, alpha=0.6)
    ax.barh(posiciones, valores, height=0.6, color=colores, zorder=2)
    for y, v in zip(posiciones, valores):
        dentro = v > 0.25
        ax.annotate(f"{v:.0%}", (v, y), xytext=(-5 if dentro else 4, 0), textcoords="offset points",
                    va="center", ha="right" if dentro else "left", fontsize=FUENTE, fontweight="bold",
                    color="white" if dentro else C["texto"], zorder=3)


    ax.set_yticks(posiciones, nombres)
    ax.set_xlim(0, 1.05)
    ax.xaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_xticks([0, 0.5, 1])
    ax.set_xlabel("% del horario ocupado")
    ax.grid(axis="y", visible=False)


def dibujar_agenda(fig, resultado, ind):
    """Gráfico 3 (utilización de recursos) como agenda: cuándo atendió cada ventanilla y cada médico.

    Cada bloque redondeado es un paciente; los huecos son tiempo libre; a la derecha, el % del
    horario ocupado en una píldora de color.
    """
    from matplotlib.patches import FancyBboxPatch
    ax = _ejes(fig)
    p = resultado.params
    pacientes = resultado.pacientes
    cierre = p.duracion
    fin = max(resultado.fin_simulacion, cierre) + 5
    filas = []      # (nombre, color, pacientes ordenados, atributo inicio, atributo fin, utilización)
    for prefijo, inicio, final, capacidad, color in (
            ("Recepción", "inicio_registro", "fin_registro", p.n_ventanillas, C["acento"]),
            ("Médico", "inicio_consulta", "fin_consulta", p.n_medicos, C["naranja"])):
        asignacion = asignar_servidores(pacientes, inicio, final, capacidad)
        uso = utilizacion_por_servidor(resultado, inicio, final, capacidad)
        for k in range(capacidad):
            atendidos = sorted((x for x in pacientes if asignacion[x.id] == k), key=lambda x: getattr(x, inicio))
            nombre = prefijo if (capacidad == 1 and prefijo == "Recepción") else f"{prefijo} {k + 1}"
            filas.append((nombre, color, atendidos, inicio, final, uso[k]))
    n = len(filas)

    # Radio de las esquinas (~3 px) convertido a minutos y a filas según el tamaño de la figura
    ancho_px = max(200.0, fig.get_size_inches()[0] * fig.dpi * 0.85)
    alto_px = max(80.0, fig.get_size_inches()[1] * fig.dpi * 0.8)
    min_por_px = fin / ancho_px
    filas_por_px = (n + 0.2) / alto_px
    aspecto = filas_por_px / min_por_px

    def bloque(x0, y0, ancho, alto, color, radio_px, zorden, alfa=1.0):
        radio = min(radio_px * min_por_px, ancho / 2)
        ax.add_patch(FancyBboxPatch((x0, y0), ancho, alto, boxstyle=f"round,pad=0,rounding_size={radio}",
                                    mutation_aspect=aspecto, facecolor=color, edgecolor="none",
                                    zorder=zorden, alpha=alfa))

    pico = analisis.ventana_pico(resultado)
    if pico:
        ax.axvspan(*pico, facecolor=C["naranja"], alpha=0.08, linewidth=0, zorder=0)._anim = "fondo"
        ax.axvspan(*pico, facecolor="none", edgecolor=C["naranja"], linestyle=(0, (3, 3)), linewidth=1,
                   zorder=3)._anim = "aparecer"
        ax.annotate(f"más pacientes esperando · {analisis.hora(pico[0])}–{analisis.hora(pico[1])}",
                    ((pico[0] + pico[1]) / 2, 1), xycoords=("data", "axes fraction"), xytext=(0, 3),
                    textcoords="offset points", ha="center", va="bottom", fontsize=FUENTE - 1, color=C["naranja"],
                    fontweight="bold")
    ax.axvspan(cierre, fin, color=C["control"], alpha=0.6, linewidth=0, zorder=0)._anim = "fondo"
    ax.axvline(cierre, color=C["texto3"], linestyle=(0, (3, 3)), linewidth=1)

    alto = 0.56
    for i, (nombre, color, atendidos, inicio, final, uso) in enumerate(filas):
        y = n - 1 - i
        bloque(0, y - alto / 2, cierre, alto, C["control"], 7, 1, 0.6)
        for x in atendidos:
            a, b = getattr(x, inicio), getattr(x, final)
            bloque(a + 0.25, y - alto / 2, max(0.4, b - a - 0.5), alto, color, 3, 2)
        nivel = analisis.nivel_utilizacion(uso)
        fondo, letra = {"rojo": (C["rojo_suave"], C["rojo"]), "naranja": (C["naranja_suave"], C["naranja"])}.get(
            nivel, (C["verde_suave"], "#248A3D"))
        ax.annotate(f"{uso:.0%}", (1.0, y), xycoords=("axes fraction", "data"), xytext=(10, 0),
                    textcoords="offset points", va="center", ha="left", fontsize=FUENTE + 1, fontweight="bold",
                    color=letra, annotation_clip=False,
                    bbox=dict(boxstyle="round,pad=0.45,rounding_size=0.9", fc=fondo, ec="none"))
    ax.set_yticks(range(n), [f[0] for f in reversed(filas)])
    ax.set_ylim(-0.6, n - 0.4)
    ax.set_xlim(0, fin)
    _eje_horas(ax, fin)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    for lado in ("left", "bottom"):
        ax.spines[lado].set_visible(False)

    def hover(x, y):
        fila = int(round(y))
        if not 0 <= fila < n or abs(y - fila) > alto / 2 + 0.05:
            return None
        nombre, color, atendidos, inicio, final, uso = filas[n - 1 - fila]
        es_recepcion = nombre.startswith("Recepción")
        en_pico = bool(pico) and pico[0] <= x <= pico[1]
        for paciente in atendidos:
            a, b = getattr(paciente, inicio), getattr(paciente, final)
            if a <= x <= b:
                espera = paciente.espera_admision if es_recepcion else paciente.espera_consulta
                nota, color_nota = None, "naranja"
                if b > cierre:
                    nota = "Terminó después del cierre"
                elif not es_recepcion and espera > p.umbral_espera:
                    nota, color_nota = f"Esperó más de {p.umbral_espera:g} min", "rojo"
                elif en_pico:
                    nota = "En la hora con más pacientes esperando"
                return {"encabezado": f"{nombre.upper()} · PACIENTE {paciente.id}",
                        "valor": f"{analisis.hora(a)} – {analisis.hora(b)}", "color": color,
                        "filas": [("Duración", f"{b - a:.0f} min"),
                                  ("Esperó antes", "nada" if espera < 0.5 else f"{espera:.0f} min"),
                                  ("Llegó a la clínica", analisis.hora(paciente.llegada))],
                        "nota": nota, "color_nota": color_nota}
        if x > cierre:
            return None
        # Hueco: tiempo libre entre el paciente anterior y el siguiente
        antes = max((getattr(q, final) for q in atendidos if getattr(q, final) <= x), default=0.0)
        despues = min(min((getattr(q, inicio) for q in atendidos if getattr(q, inicio) >= x), default=cierre), cierre)
        return {"encabezado": f"{nombre.upper()} · LIBRE", "color": "#9CA3AF",
                "valor": f"{analisis.hora(antes)} – {analisis.hora(despues)}",
                "filas": [("Tiempo libre", f"{despues - antes:.0f} min"), ("Ocupado en el día", f"{uso:.0%}")]}

    activar_hover(fig, ax, hover)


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


# --------------------------------------------------------------------------- #
#  Gráfico 4: histograma de Monte Carlo
# --------------------------------------------------------------------------- #
HISTOGRAMAS = {          # clave -> (qué mide, unidad, es porcentaje, usa el umbral de espera)
    "espera_consulta": ("Espera promedio por un médico", "min", False, True),
    "tiempo_sistema": ("Tiempo promedio en la clínica", "min", False, False),
    "utilizacion_medicos": ("Médicos ocupados", "%", True, False),
    "pendientes": ("Pacientes que terminaron después del cierre", "pacientes", False, False),
    "atendidos": ("Pacientes atendidos", "pacientes", False, False),
}


def _ancho_bonito(bruto):
    """Ancho de barra 'redondo' (0.5, 1, 2, 2.5, 5, 10, 20…) cercano al pedido."""
    escala = 10 ** math.floor(math.log10(bruto)) if bruto > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if bruto <= m * escala:
            return m * escala
    return 10 * escala


def _percentil(ordenados, q):
    k = (len(ordenados) - 1) * q / 100
    a, b = int(math.floor(k)), int(math.ceil(k))
    return ordenados[a] + (ordenados[b] - ordenados[a]) * (k - a)


def dibujar_histograma(fig, replicas, clave, params, resumen):
    """Gráfico 4: cómo varía un indicador de un día a otro en las N jornadas.

    Franja azul clara = donde cae 9 de cada 10 días (P5–P95); línea negra = promedio;
    en la espera, la línea roja es la meta y las barras que la pasan van en rojo.
    Los pocos días extremos (más allá del percentil 99) no se dibujan para no aplastar
    el gráfico: se avisan con una nota.
    """
    ax = _ejes(fig)
    titulo, unidad, es_pct, con_umbral = HISTOGRAMAS[clave]
    escala = 100 if es_pct else 1
    datos = sorted(r[clave] * escala for r in replicas)
    por_valor = sorted((r[clave] * escala, i) for i, r in enumerate(replicas))   # (valor, n° de día)
    n = len(datos)
    s = {k: resumen[clave][k] * escala for k in ("media", "p5", "p95")}
    umbral = params.umbral_espera if con_umbral else None
    enteros = all(float(v).is_integer() for v in datos)

    # Bordes de las barras y tope del eje (los extremos > P99 se resumen en una nota)
    if enteros:
        lo, hi = int(datos[0]), int(datos[-1])
        bordes = [v - 0.5 for v in range(lo, hi + 2)]
        tope = hi + 0.5
    else:
        tope = max(_percentil(datos, 99), s["p95"] * 1.1, (umbral or 0) * 1.15)
        tope = min(tope, datos[-1])
        ancho = _ancho_bonito((tope - datos[0]) / 24)
        inicio = math.floor(datos[0] / ancho) * ancho
        bordes = [inicio + k * ancho for k in range(int(math.ceil((tope - inicio) / ancho)) + 1)]
        if bordes[-1] < tope:
            bordes.append(bordes[-1] + ancho)
        tope = bordes[-1]
    fuera = sum(1 for v in datos if v > tope)
    conteos = [0] * (len(bordes) - 1)
    for v in datos:
        if v <= tope:
            k = min(len(conteos) - 1, max(0, int((v - bordes[0]) // (bordes[1] - bordes[0]))))
            conteos[k] += 1

    ax.axvspan(s["p5"], s["p95"], color=C["acento"], alpha=0.07, linewidth=0, zorder=0)._anim = "fondo"
    for k, cuenta in enumerate(conteos):
        if not cuenta:
            continue
        izq, der = bordes[k], bordes[k + 1]
        sobre = umbral is not None and izq >= umbral - 1e-9
        barra = ax.bar(izq, cuenta, width=(der - izq) * 0.9, align="edge",
                       color=C["rojo"] if sobre else C["acento"], alpha=0.9, zorder=2)[0]
        barra._anim = "subir"
    alto = max(conteos) if conteos else 1
    alto_px = fig.get_size_inches()[1] * fig.dpi * 0.8      # ~alto del área de dibujo
    ax.set_ylim(0, alto * 1.06 / max(0.45, 1 - 38 / max(alto_px, 1)))   # ~38 px arriba para los rótulos
    ax.set_xlim(bordes[0] - (bordes[1] - bordes[0]) * 0.5, tope + (bordes[1] - bordes[0]) * 0.5)

    def rotulo(x, texto, color, ha="left"):
        ax.annotate(texto, (x, 1), xycoords=("data", "axes fraction"), xytext=(4 if ha == "left" else -4, -2),
                    textcoords="offset points", ha=ha, va="top", fontsize=FUENTE - 1, color=color,
                    fontweight="bold")

    fmt = (lambda v: f"{v:.0f}%") if es_pct else (lambda v: f"{v:.0f}") if enteros else (lambda v: f"{v:.1f}")
    ax.axvline(s["media"], color=C["texto"], linewidth=1.3, zorder=3)
    media = f"{s['media']:.1f}" if enteros else fmt(s["media"])
    rotulo(s["media"], f"promedio {media}", C["texto"],
           ha="right" if umbral is not None and s["media"] < umbral else "left")
    ax.annotate(f"9 de cada 10 días: {fmt(s['p5'])} a {fmt(s['p95'])}", (0.0, 1), xycoords="axes fraction",
                xytext=(4, -16), textcoords="offset points", ha="left", va="top", fontsize=FUENTE - 1,
                color=C["acento"])
    if umbral is not None:
        ax.axvline(umbral, color=C["rojo"], linestyle=(0, (3, 3)), linewidth=1.2, zorder=3)
        mayor = sum(1 for v in datos if v > umbral) / n
        rotulo(umbral, f"meta {umbral:g} min · la pasa el {mayor:.1%} de los días", C["rojo"])
    if fuera:
        ax.annotate(f"y {fuera} día{'s' if fuera != 1 else ''} más, con más de {tope:.0f}", (1, 0.55),
                    xycoords="axes fraction", ha="right", va="center", fontsize=FUENTE - 1, color=C["texto2"])
    ax.set_xlabel(f"{titulo} en el día" + ("" if enteros else f" ({unidad})"), fontsize=FUENTE - 1)
    ax.set_ylabel("días", fontsize=FUENTE - 1)
    ax.grid(axis="x", visible=False)

    def hover(x, _y):
        for k, cuenta in enumerate(conteos):
            if bordes[k] <= x < bordes[k + 1] and cuenta:
                if enteros:
                    centro = int(round((bordes[k] + bordes[k + 1]) / 2))
                    encabezado = f"{centro} {unidad}" if unidad != "pacientes" else \
                        f"{centro} paciente{'s' if centro != 1 else ''}"
                else:
                    encabezado = f"Entre {fmt(bordes[k])} y {fmt(bordes[k + 1])}" + ("" if es_pct else f" {unidad}")
                acumulado = sum(1 for v in datos if v < bordes[k + 1]) / n
                sobre = umbral is not None and bordes[k] >= umbral - 1e-9
                return {"encabezado": f"{titulo.upper()}", "valor": encabezado,
                        "color": C["rojo"] if sobre else C["acento"],
                        "filas": [("Días", f"{cuenta} de {n}"), ("Porcentaje", f"{cuenta / n:.1%}"),
                                  ("Días con menos que esto", f"{acumulado:.0%}")],
                        "nota": ("Por encima de la meta. " if sobre else "") + "Clic: ver uno de estos días en vivo",
                        "color_nota": "rojo" if sobre else "acento"}
        return None

    def clic(x, _y):
        """El día 'del medio' de la barra (su mediana): un ejemplo típico de esos días."""
        for k, cuenta in enumerate(conteos):
            if bordes[k] <= x < bordes[k + 1] and cuenta:
                ultimo = k == len(conteos) - 1
                dias = [i for v, i in por_valor if bordes[k] <= v < bordes[k + 1] or (ultimo and v == bordes[k + 1])]
                return dias[len(dias) // 2] if dias else None
        return None

    activar_hover(fig, ax, hover)
    activar_clic(fig, ax, clic)


# --------------------------------------------------------------------------- #
#  Gráfico 5: comparación de escenarios
# --------------------------------------------------------------------------- #
COLORES_ESCENARIO = ("#8E8E93", "#0A84FF", "#34C759")     # actual (gris), +1 médico, consulta más corta


def dibujar_escenarios(fig, resultados, umbral, recomendada=None):
    """Gráfico 5: las 3 alternativas (mismos días simulados en todas). Ver dibujar_alternativas."""
    nombres = list(resultados)
    filas = [{"nombre": n, "corto": n.split(" (")[0], "color": COLORES_ESCENARIO[i % 3], "resultado": resultados[n],
              "base": i == 0} for i, n in enumerate(nombres)]
    dibujar_alternativas(fig, filas, umbral, recomendada)


GRIS_MEDICOS = "#AEAEB2"


COLOR_ESTADO = {"verde": ("verde_suave", "#248A3D"), "naranja": ("naranja_suave", "#C93400"),
                "rojo": ("rojo_suave", "#D70015")}


def dibujar_personal(fig, barrido, recomendado, actual):
    """«¿Cuánto personal?»: matriz ventanillas (filas) × médicos (columnas) con los mismos días simulados.

    Cada celda muestra la espera total promedio (recepción + médico) y su color dice si cumple la meta
    (verde), si cumple pero sobra personal (naranja) o si no cumple (rojo). La respuesta va con borde azul.
    """
    fig._hover = None
    fig.clear()
    fig.set_layout_engine("none")
    ventanillas = sorted({v for v, _m in barrido})
    medicos = sorted({m for _v, m in barrido})
    umbral = next(iter(barrido.values()))["params"].umbral_espera
    datos = {k: analisis.datos_escenario(r) for k, r in barrido.items()}
    ancho, alto = fig.get_size_inches() * fig.dpi
    ax = fig.add_axes([0.12, min(0.3, 10 / max(alto, 1)), 0.87, 1 - min(0.3, 10 / max(alto, 1)) - min(0.4, 62 / max(alto, 1))])
    ax.set_facecolor(C["tarjeta"])
    for (v, m), d in datos.items():
        x, y = medicos.index(m), ventanillas.index(v)
        color, texto = analisis.estado_personal(d, umbral)
        suave, fuerte = COLOR_ESTADO[color]
        es_rec = (v, m) == recomendado
        celda = Rectangle((x - 0.46, y - 0.42), 0.92, 0.84, facecolor=C[suave], zorder=1,
                          edgecolor=C["acento"] if es_rec else "none", linewidth=2.5 if es_rec else 0)
        celda._anim = "crecer"
        ax.add_patch(celda)
        total = d["total"]
        ax.text(x, y - 0.08, f"{total:.1f} min" if total < 10 else f"{total:.0f} min", ha="center", va="center",
                fontsize=FUENTE + 4, fontweight="bold", color=fuerte, zorder=3)
        ax.text(x, y + 0.2, "Respuesta" if es_rec else texto, ha="center", va="center", fontsize=FUENTE - 1,
                fontweight="bold" if es_rec else "normal", color=C["acento"] if es_rec else fuerte, zorder=3)
        if (v, m) == actual:
            ax.text(x - 0.42, y - 0.36, "hoy", ha="left", va="top", fontsize=FUENTE - 2, color=C["texto2"],
                    zorder=3, bbox=dict(boxstyle="round,pad=0.25", facecolor=C["tarjeta"], edgecolor="none"))
    ax.set_xlim(-0.5, len(medicos) - 0.5)
    ax.set_ylim(len(ventanillas) - 0.5, -0.5)
    ax.xaxis.tick_top()
    ax.set_xticks(range(len(medicos)), [f"{m} médico" + ("s" if m != 1 else "") for m in medicos], fontsize=FUENTE)
    ax.set_yticks(range(len(ventanillas)), [f"{v} ventanilla" + ("s" if v != 1 else "") for v in ventanillas],
                  fontsize=FUENTE)
    ax.tick_params(length=0, pad=6, colors=C["texto2"])
    ax.grid(False)
    for lado in ("left", "bottom", "top", "right"):
        ax.spines[lado].set_visible(False)
    ax.set_title("Espera total promedio (recepción + médico)",
                 fontsize=FUENTE, color=C["texto"], pad=24, loc="left")
    ax.set_title("verde: cumple · naranja: sobra personal · rojo: no cumple",
                 fontsize=FUENTE - 2, color=C["texto3"], pad=24, loc="right")
    try:                                          # margen izquierdo justo para «3 ventanillas»
        render = fig.canvas.get_renderer()
        largo = max(t.get_window_extent(render).width for t in ax.get_yticklabels())
        izq = min(0.3, (largo + 16) / max(ancho, 1))
        pos = ax.get_position()
        ax.set_position([izq, pos.y0, 0.99 - izq, pos.height])
    except Exception:
        pass

    def hover(x, y):
        i, j = int(round(x)), int(round(y))
        if not (0 <= i < len(medicos) and 0 <= j < len(ventanillas)) or abs(x - i) > 0.46 or abs(y - j) > 0.42:
            return None
        k = (ventanillas[j], medicos[i])
        if k not in datos:
            return None
        d = datos[k]
        color, texto = analisis.estado_personal(d, umbral)
        filas = [("Espera en recepción", f"{d['espera_adm']:.1f} min"),
                 ("Espera por el médico", f"{d['espera']:.1f} min"),
                 (f"Días > {umbral:g} min (médico)", f"{d['p_mala']:.1%}"),
                 ("Recepción ocupada", f"{d['uso_adm']:.0%}"),
                 ("Médicos ocupados", f"{d['uso']:.0%}"),
                 ("Pendientes al cierre", f"{d['pend']:.1f}")]
        nota = "La respuesta: mira «¿Por qué?» arriba" if k == recomendado else texto.capitalize()
        return {"encabezado": analisis.nombre_personal(*k).upper() + (" (HOY)" if k == actual else ""),
                "valor": f"{d['total']:.1f} min de espera total", "color": COLOR_ESTADO[color][1],
                "filas": filas, "nota": nota, "color_nota": "acento" if k == recomendado else color}

    activar_hover(fig, ax, hover)


def dibujar_alternativas(fig, filas, umbral, recomendada=None, etiqueta="Recomendada"):
    """Dos paneles con una fila por alternativa (arriba la base):

    1) ¿Cuánto espera el paciente?: barra con la espera promedio, la línea roja de la meta y, debajo
       del número, cada cuántos días se pasa de la meta.
    2) ¿Se aprovecha a los médicos?: % del día atendiendo, sobre la franja verde 50–85 % (zona eficiente).
    La recomendada lleva el nombre en azul y debajo «Recomendada» (o «Respuesta» en «¿Cuántos médicos?»).
    """
    fig._hover = None
    fig.clear()
    fig.set_layout_engine("none")                # márgenes fijos: mucho más rápido que "constrained"
    n = len(filas)
    ancho, alto = fig.get_size_inches() * fig.dpi
    margenes = dict(left=0.2, right=0.99, bottom=min(0.3, 22 / max(alto, 1)),
                    top=1 - min(0.3, 30 / max(alto, 1)), wspace=0.1)
    ax_e, ax_u = fig.subplots(1, 2, gridspec_kw=margenes)
    datos = [analisis.datos_escenario(f["resultado"]) for f in filas]
    esperas = [f["resultado"]["resumen"]["espera_consulta"] for f in filas]
    base = next((f for f in filas if f["base"]), filas[0])
    alto_barra = 0.5 if n <= 3 else 0.42

    # ---- Panel 1: espera promedio contra la meta ----
    tope = max(max(d["espera"] for d in datos), umbral) * 1.15
    tope = min(tope, umbral * 2.5)                # un caso extremo (p. ej. 1 médico) no aplasta al resto
    for y, (f, d) in enumerate(zip(filas, datos)):
        cortada = d["espera"] > tope
        barra = ax_e.barh(y, min(d["espera"], tope), height=alto_barra, color=f["color"], zorder=2)[0]
        barra._anim = "crecer"
        x = min(d["espera"], tope)
        if cortada:                                # se sale de la escala: el número va dentro de la barra
            ax_e.annotate(f"{d['espera']:.0f} min ›", (x, y), xytext=(-6, 0), textcoords="offset points",
                          ha="right", va="center", fontsize=FUENTE, fontweight="bold", color="white")
            continue
        fondo = dict(boxstyle="square,pad=0.1", facecolor=C["tarjeta"], edgecolor="none")
        ax_e.annotate(f"{d['espera']:.1f} min", (x, y), xytext=(6, 5), textcoords="offset points", ha="left",
                      va="center", fontsize=FUENTE, fontweight="bold", bbox=fondo, zorder=5,
                      color=C["rojo"] if d["espera"] > umbral else C["texto"])
        dias = analisis.frecuencia_dias(d["p_mala"])
        ax_e.annotate(f"{dias} pasa de {umbral:g} min", (x, y), xytext=(6, -7), textcoords="offset points",
                      ha="left", va="center", fontsize=FUENTE - 2, bbox=fondo, zorder=5,
                      color=C["naranja"] if d["p_mala"] >= analisis.CASI_NUNCA else C["texto3"])
    meta = ax_e.axvline(umbral, color=C["rojo"], linestyle=(0, (2, 2)), linewidth=1, zorder=1)
    meta._anim = "fondo"
    ax_e.annotate(f"meta {umbral:g} min", (umbral, 0), xycoords=("data", "axes fraction"), xytext=(3, 2),
                  textcoords="offset points", ha="left", va="bottom", fontsize=FUENTE - 2, color=C["rojo"])
    ax_e.set_xlim(0, tope * 1.45)                 # aire a la derecha para los textos
    ax_e.set_title("¿Cuánto espera el paciente?", fontsize=FUENTE, color=C["texto"], pad=8,
                   loc="left")

    # ---- Panel 2: médicos ocupados con la zona eficiente ----
    zona = ax_u.axvspan(analisis.OCIOSO * 100, analisis.SATURACION * 100, color="#34C759", alpha=0.10,
                        linewidth=0, zorder=0)
    zona._anim = "fondo"
    ax_u.annotate(f"zona eficiente ({analisis.OCIOSO:.0%}–{analisis.SATURACION:.0%})",
                  ((analisis.OCIOSO + analisis.SATURACION) * 50, 0), xycoords=("data", "axes fraction"),
                  xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=FUENTE - 2,
                  color="#248A3D")
    for y, (f, d) in enumerate(zip(filas, datos)):
        u = d["uso"] * 100
        barra = ax_u.barh(y, u, height=alto_barra, color=f["color"], zorder=2)[0]
        barra._anim = "crecer"
        aviso, color = (("sobra personal", C["naranja"]) if d["uso"] < analisis.OCIOSO else
                        ("sin margen", C["rojo"]) if d["uso"] >= analisis.SATURACION else ("", C["texto"]))
        ax_u.annotate(f"{u:.0f}%" + (f"  {aviso}" if aviso else ""), (u, y), xytext=(6, 0),
                      textcoords="offset points", ha="left", va="center", fontsize=FUENTE, fontweight="bold",
                      color=color)
    ax_u.set_xlim(0, 175)                         # aire a la derecha para «95%  sin margen»
    ax_u.set_title("¿Se aprovecha a los médicos?", fontsize=FUENTE, color=C["texto"],
                   pad=8, loc="left")

    for ax in (ax_e, ax_u):
        ax.set_facecolor(C["tarjeta"])
        ax.set_ylim(n - 0.4, -0.6)                   # la primera alternativa arriba
        ax.set_xticks([])
        ax.grid(False)
        for lado in ("left", "bottom", "top", "right"):
            ax.spines[lado].set_visible(False)
    ax_e.set_yticks(range(n), [f["nombre"] + (f"\n{etiqueta}" if f["nombre"] == recomendada else "")
                               for f in filas], fontsize=FUENTE)
    for etiqueta, f in zip(ax_e.get_yticklabels(), filas):
        if f["nombre"] == recomendada:          # (la fuente de los gráficos no trae la estrella ★)
            etiqueta.set_color(C["acento"])
            etiqueta.set_fontweight("bold")
        else:
            etiqueta.set_color(C["texto2"])
    ax_e.tick_params(axis="y", length=0, pad=10)
    ax_u.set_yticks([])
    try:                                          # margen izquierdo justo para el nombre más largo
        render = fig.canvas.get_renderer()
        largo = max(t.get_window_extent(render).width for t in ax_e.get_yticklabels())
        ax_e.get_gridspec().update(left=min(0.35, (largo + 18) / max(ancho, 1)))
        for ax in (ax_e, ax_u):
            ax.set_position(ax.get_subplotspec().get_position(fig))
    except Exception:
        pass

    def hover(_x, y):
        k = int(round(y))
        if not 0 <= k < n or abs(y - k) > 0.45:
            return None
        f, d, e = filas[k], datos[k], esperas[k]
        filas_globo = [("9 de cada 10 días", f"{e['p5']:.1f} a {e['p95']:.1f} min"),
                       (f"Días con espera > {umbral:g} min", f"{d['p_mala']:.1%}"),
                       ("Médicos ocupados", f"{d['uso']:.0%}"),
                       ("Horas libres al día", f"{d['libres']:.1f} h")]
        nota, color_nota = None, "acento"
        if f is base:
            nota = "Base de comparación"
        else:
            dif = montecarlo.diferencia_pareada(f["resultado"]["replicas"], base["resultado"]["replicas"],
                                                "espera_consulta")
            filas_globo.insert(0, (f"Espera vs {base['corto']}", analisis.texto_cambio(dif, "min")))
            nota, color_nota = (("El cambio es real: no es por azar", "verde") if dif["significativa"] else
                                ("Podría ser azar: no hay diferencia clara", "naranja"))
        if f["nombre"] == recomendada:
            nota, color_nota = "La elegida: mira «¿Por qué?» arriba", "acento"
        return {"encabezado": f["nombre"].upper(), "valor": f"{e['media']:.1f} min de espera promedio",
                "color": f["color"], "filas": filas_globo, "nota": nota, "color_nota": color_nota}

    activar_hover(fig, ax_e, hover)
    activar_hover(fig, ax_u, hover)


COLORES_VEREDICTO = {"Comparable": "#34C759", "Aceptable": "#FF9500", "Diferente": "#FF3B30"}


def dibujar_validacion(fig, filas):
    """Prueba 2: diferencia estandarizada z (Python - Excel) por indicador.

    Dentro de la franja verde (|z| <= 1,96) la diferencia se explica por el azar al 95 %.
    """
    fig.clear()
    ax = fig.add_subplot(111)
    ax.set_facecolor(C["tarjeta"])
    filas = list(reversed(filas))                     # el primer indicador queda arriba
    zs = [f["z"] for f in filas]
    limite = max(3.5, max(abs(z) for z in zs) * 1.15) if zs else 3.5
    ax.axvspan(-3.0, 3.0, color=COLORES_VEREDICTO["Aceptable"], alpha=0.08, linewidth=0)
    ax.axvspan(-1.96, 1.96, color=COLORES_VEREDICTO["Comparable"], alpha=0.14, linewidth=0)
    ax.axvline(0, color=C["texto3"], linewidth=0.8)
    posiciones = range(len(filas))
    ax.hlines(posiciones, 0, zs, color=C["borde"], linewidth=1.5)
    ax.scatter(zs, posiciones, s=46, zorder=3, color=[COLORES_VEREDICTO[f["veredicto"]] for f in filas],
               edgecolor="white", linewidth=0.8)
    for y, f in zip(posiciones, filas):
        ax.text(limite * 0.98, y, f"{f['diferencia_pct']:+.1f} %", ha="right", va="center",
                fontsize=FUENTE - 1, color=C["texto2"])
    ax.set_yticks(list(posiciones))
    ax.set_yticklabels([f["etiqueta"] for f in filas], fontsize=FUENTE - 1)
    ax.set_xlim(-limite, limite)
    ax.set_xlabel("z = (media Python − media Excel) / error estándar de la diferencia    ·    a la derecha: dif. %",
                  fontsize=FUENTE - 1, color=C["texto2"])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="x", labelsize=FUENTE - 1)
    ax.text(0, len(filas) - 0.35, "zona comparable (|z| ≤ 1,96)", ha="center", va="bottom",
            fontsize=FUENTE - 1, color="#248A3D")
    ax.set_ylim(-0.6, len(filas) - 0.1)


if __name__ == "__main__":
    # Prueba rápida: guarda los 3 gráficos como PNG (sin abrir la app)
    from parametros import Parametros
    from modelo import ejecutar_simulacion, calcular_indicadores

    preparar_estilo()
    res = ejecutar_simulacion(Parametros(), semilla=456)
    ind = calcular_indicadores(res)
    for nombre, dibujar in (("colas", lambda f: dibujar_colas(f, res)),
                            ("esperas", lambda f: dibujar_esperas(f, res, ind)),
                            ("utilizacion", lambda f: dibujar_utilizacion(f, res, ind)),
                            ("agenda", lambda f: dibujar_agenda(f, res, ind))):
        fig = nueva_figura()
        dibujar(fig)
        fig.savefig(f"prueba_{nombre}.png")
        print("Guardado prueba_" + nombre + ".png")
