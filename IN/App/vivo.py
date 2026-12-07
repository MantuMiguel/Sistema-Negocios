"""
vivo.py
=======
Simulación en vivo: la clínica en vista ISOMÉTRICA (2.5D) con personas que caminan.

Idea clave: NO se simula de nuevo. Se toma la jornada que ya calculó SimPy
(modelo.ejecutar_simulacion, validada contra el Excel) y se REPRODUCE como una
película: en cada cuadro se pregunta "¿dónde está cada paciente en el minuto t?"
según sus horas de llegada, registro y consulta.

Cómo se dibuja:
  * El "mundo" es un piso de W x D baldosas. iso(x, y, z) lo pasa a la pantalla
    (proyección isométrica: así se logra la sensación de profundidad).
  * La escena fija (piso, paredes, mostrador, sillas, consultorios) se dibuja dos veces:
    en el Canvas (nítida) y en una imagen Pillow, que sirve para los paneles de vidrio
    esmerilado (se recorta, se desenfoca y se aclara, como en Mapas de Mac).
  * Cada persona es un grupo de figuras con una etiqueta; para moverla basta un
    canvas.move() por cuadro. Las más cercanas se dibujan encima (orden por profundidad).
"""

import math
import time
import tkinter as tk
from bisect import bisect_right
from itertools import accumulate

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

from estilo import C, fuente

HORA_APERTURA = 8 * 60          # la jornada empieza a las 08:00
VELOCIDADES = (("x1", 1), ("x5", 5), ("x10", 10), ("x30", 30))     # minutos simulados por segundo
CUADROS_MS = 33                 # ~30 cuadros por segundo
ESCALA_PIL = 2                  # la escena se pinta al doble y se reduce (bordes suaves)

# Mundo (en baldosas). x crece hacia abajo-derecha, y hacia abajo-izquierda, z hacia arriba.
W_BASE, D, ALTO_PARED = 28, 16, 3.0   # ancho base: crece con médicos y ventanillas (ver _calcular_planta)
ANCHO_MIN_CONSULTORIO = 4.6
ANCHO_VENTANILLA = 1.7
DISTANCIA_TABIQUE = 2.8         # el escritorio queda al menos a esta distancia del tabique derecho
PUERTA_FUERA, PUERTA_DENTRO = (-1.2, 13.0), (0.8, 13.0)     # los pacientes entran por la puerta de vidrio
# Fila en zigzag (como en el cine o el banco) frente a admisión. Puntos desde la CABEZA de la fila
# (junto al mostrador) hasta la COLA (la entrada de la fila): carril 1 -> carril 2 -> carril 3.
FILA_ZIGZAG = ((5.8, 4.9), (1.4, 4.9), (1.4, 5.8), (5.8, 5.8), (5.8, 6.7), (1.4, 6.7), (1.4, 7.6))
ENTRADA_FILA, SALIDA_FILA = (1.4, 8.4), (5.8, 4.0)
ESPACIO_FILA = 0.75
COLOR_TURNO = "#FFC93C"
SILLAS_POR_FILA, FILAS_SILLAS = 7, 4   # sala "base": 28 sillas (la de 2 médicos con 5 pacientes/h)
SILLAS_FILA_MIN, SILLAS_FILA_MAX = 4, 14    # la sala se achica o se agranda según la jornada
SEPARACION_SILLAS = 1.1
ESCALA_PERSONA = 1.3            # tamaño de las personas respecto de la baldosa

COLOR_ESTADO = {"cola_adm": C["celeste"], "registro": C["acento"], "sala": C["naranja"],
                "sala_larga": C["rojo"], "consulta": C["verde"], "salida": "#8E8E93"}
PIELES = ("#F2C9A8", "#DDA67E", "#B67E58", "#8C5B3D")
PELOS = ("#2B2B2B", "#5A3825", "#9C5B2E", "#1C1C1C", "#C9A26B")


def sillas_por_fila(cola_maxima):
    """Sillas por fila de la sala (4 filas) para que se sienten todos los que esperan a la vez.

    cola_maxima = el máximo de pacientes esperando al médico en la jornada (lo registra SimPy).
    Se deja un poco de margen; si aún así no alcanza (más de 56), los demás esperan de pie.
    """
    necesarias = math.ceil((cola_maxima + 2) / FILAS_SILLAS)
    return max(SILLAS_FILA_MIN, min(SILLAS_FILA_MAX, necesarias))


def _rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


_FUENTES = {}


def _fuente_pil(tam, negrita=True):
    """Fuente de Pillow que exista en Windows, macOS o Linux (si no, la que trae Pillow)."""
    clave = (tam, negrita)
    if clave not in _FUENTES:
        nombres = (("arialbd.ttf", "segoeuib.ttf", "/System/Library/Fonts/SFNS.ttf", "DejaVuSans-Bold.ttf")
                   if negrita else ("arial.ttf", "segoeui.ttf", "/System/Library/Fonts/SFNS.ttf", "DejaVuSans.ttf"))
        for nombre in nombres:
            try:
                _FUENTES[clave] = ImageFont.truetype(nombre, tam)
                break
            except OSError:
                continue
        else:
            _FUENTES[clave] = ImageFont.load_default(tam)
    return _FUENTES[clave]


def _oscurecer(color, factor):
    """El mismo color, un poco más oscuro (para mangas y sombras de la ropa)."""
    return "#" + "".join(f"{int(v * factor):02X}" for v in _rgb(color))


def _f(tamano, peso="normal"):
    """Fuente para el Canvas (tamaño negativo = píxeles, igual en Mac y Windows)."""
    return (fuente().cget("family"), -max(7, int(tamano)), peso)


def rect_redondeado(canvas, x0, y0, x1, y1, r, **kwargs):
    """Rectángulo con esquinas redondeadas en un Canvas (polígono suavizado)."""
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    puntos = (x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
              x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0)
    return canvas.create_polygon(puntos, smooth=True, **kwargs)


def asignar_servidores(pacientes, inicio, fin, capacidad):
    """Qué ventanilla/médico atendió a cada paciente (SimPy solo dice CUÁNDO, no QUIÉN).

    Se recorre en orden de inicio y se da el primer servidor libre en ese momento.
    """
    libre_desde = [0.0] * capacidad
    asignacion = {}
    for p in sorted(pacientes, key=lambda x: getattr(x, inicio)):
        t = getattr(p, inicio)
        libres = [k for k in range(capacidad) if libre_desde[k] <= t + 1e-9]
        k = libres[0] if libres else min(range(capacidad), key=lambda j: libre_desde[j])
        asignacion[p.id] = k
        libre_desde[k] = getattr(p, fin)
    return asignacion


class BotonCanvas:
    """Botón dibujado dentro del Canvas (para que viva sobre el vidrio esmerilado)."""

    def __init__(self, canvas, caja, texto, comando, tipo="secundario", radio=10, tamano=13):
        self.canvas, self.tipo, self.comando = canvas, tipo, comando
        self.etiqueta = f"boton{id(self)}"
        x0, y0, x1, y1 = caja
        self.fondo = rect_redondeado(canvas, x0, y0, x1, y1, radio, outline="", tags=self.etiqueta)
        self.texto = canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=texto, font=_f(tamano, "bold"),
                                        tags=self.etiqueta)
        self.activo = False
        self._pintar(False)
        canvas.tag_bind(self.etiqueta, "<Button-1>", lambda _e: self.comando())
        canvas.tag_bind(self.etiqueta, "<Enter>", lambda _e: self._pintar(True))
        canvas.tag_bind(self.etiqueta, "<Leave>", lambda _e: self._pintar(False))

    def _pintar(self, encima):
        self.canvas.configure(cursor="hand2" if encima else "")
        if self.tipo == "principal":
            fondo, texto = (C["acento_hover"] if encima else C["acento"]), "white"
        elif self.tipo == "plano":
            fondo, texto = (C["control"] if encima else "#F7F7F9"), C["texto"]
        elif self.activo:
            fondo, texto = C["tarjeta"], C["acento"]
        else:
            fondo, texto = (C["control_hover"] if encima else C["control"]), C["texto"]
        self.canvas.itemconfigure(self.fondo, fill=fondo)
        self.canvas.itemconfigure(self.texto, fill=texto)

    def cambiar(self, texto=None, activo=None):
        if texto is not None:
            self.canvas.itemconfigure(self.texto, text=texto)
        if activo is not None:
            self.activo = activo
            self._pintar(False)


class VistaEnVivo(tk.Canvas):

    def __init__(self, master, al_ver_dashboard=None, al_otra_jornada=None, al_parametros=None,
                 al_cambiar_recurso=None, al_quitar_escenario=None):
        super().__init__(master, highlightthickness=0, bd=0, bg=C["fondo"])
        self.al_quitar_escenario = al_quitar_escenario
        self.escenario = None            # nombre del escenario aplicado (desde Escenarios) o None
        self.al_ver_dashboard = al_ver_dashboard
        self.al_otra_jornada = al_otra_jornada
        self.al_parametros = al_parametros
        self.al_cambiar_recurso = al_cambiar_recurso
        self.con_panel = True            # panel de vidrio a la izquierda (se oculta si hay dashboard en vivo)
        self.resultado = None
        self.t = 0.0
        self.reproduciendo = False
        self.velocidad = 5
        self.cola_max = 0
        self._imagenes = []              # Tkinter borra las imágenes si nadie guarda una referencia
        self._cache_escena = {}          # (ancho, alto, panel, médicos, ventanillas) -> escena ya pintada
        self._personas = {}              # id paciente -> {"tag", "estado", "pantalla"}
        self._mundo = {}                 # id paciente -> [x, y] actual en baldosas
        self._rutas = {}                 # id paciente -> puntos que le faltan recorrer (puertas, pasillos)
        self._meta = {}                  # id paciente -> (etapa, destino) hacia donde va
        self._d_fila = {}                # id paciente -> distancia (sobre la fila en zigzag) de su lugar
        self._d_fila_meta = {}           # id paciente -> distancia hacia la que ya está caminando
        self._d_fila_ahora = {}
        self._d_fila_destino = 0.0
        self._asiento_sala = {}
        self._dt = 0.0
        self._ultimo_cuadro = time.perf_counter()
        self._trabajo_redimensionar = None
        self._panel_cambiado_en = -10.0
        self._tamano_dibujado = None
        self.L = None
        self.bind("<Configure>", self._al_redimensionar)
        self.after(CUADROS_MS, self._cuadro)

    # ======================================================================= #
    #  Datos y controles
    # ======================================================================= #
    def cargar(self, resultado):
        """Recibe un ResultadoJornada y reinicia la reproducción desde el minuto 0."""
        self.resultado = resultado
        pac = resultado.pacientes
        p = resultado.params
        self.ventanilla_de = asignar_servidores(pac, "inicio_registro", "fin_registro", p.n_ventanillas)
        self.medico_de = asignar_servidores(pac, "inicio_consulta", "fin_consulta", p.n_medicos)
        self.fin_total = resultado.fin_simulacion + 8
        # Cola máxima exacta hasta el minuto t, tomada de la serie que registra SimPy
        # (contarla cuadro a cuadro fallaría a velocidad alta: se saltaría picos cortos).
        self._minutos_serie = [fila[0] for fila in resultado.serie_colas]
        self._cola_max_hasta = list(accumulate((fila[4] for fila in resultado.serie_colas), max))
        self.sillas_por_fila = sillas_por_fila(max(self._cola_max_hasta, default=0))
        self.t = 0.0
        self._borrar_personas()
        self._redibujar()

    def reiniciar(self):
        self.t = 0.0
        self._borrar_personas()

    def alternar(self):
        if self.resultado is None:
            return
        if not self.reproduciendo and self.t >= self.fin_total:
            self.reiniciar()
        self.reproduciendo = not self.reproduciendo
        self._actualizar_boton_play()

    def poner_velocidad(self, valor):
        self.velocidad = valor
        for (_, v), boton in zip(VELOCIDADES, self.botones_velocidad):
            boton.cambiar(activo=v == valor)

    def _borrar_personas(self):
        for persona in self._personas.values():
            self.delete(persona["tag"])
        self._personas.clear()
        for estado in (self._mundo, self._rutas, self._meta, self._d_fila, self._d_fila_meta, self._asiento_sala):
            estado.clear()

    # ======================================================================= #
    #  Geometría
    # ======================================================================= #
    def iso(self, x, y, z=0.0):
        """Mundo (baldosas) -> pantalla (píxeles). Proyección isométrica 2:1."""
        return (self.ox + (x - y) * self.tw / 2, self.oy + (x + y) * self.th / 2 - z * self.zh)

    def _al_redimensionar(self, evento):
        if (evento.width, evento.height) == self._tamano_dibujado:
            return                                              # ya está dibujado con este tamaño
        # Si el cambio viene de ocultar/mostrar el dashboard, se redibuja ya (la escena suele estar en caché);
        # si el usuario arrastra el borde de la ventana, se espera a que suelte.
        reciente = time.perf_counter() - self._panel_cambiado_en < 0.6
        self._pedir_redibujo(0 if reciente else 120)

    def _pedir_redibujo(self, demora):
        if self._trabajo_redimensionar:
            self.after_cancel(self._trabajo_redimensionar)
        self._trabajo_redimensionar = self.after(demora, self._redibujo_pedido) if demora else \
            self.after_idle(self._redibujo_pedido)

    def _redibujo_pedido(self):
        self._trabajo_redimensionar = None
        self._redibujar()

    def _calcular_posiciones(self, ancho, alto):
        panel = (16, 16, 296, alto - 16) if self.con_panel else None
        izquierda = panel[2] + 16 if panel else 16
        centro = (izquierda + ancho - 16) / 2
        barra = (centro - 340, alto - 16 - 60, centro + 340, alto - 16)
        escena = (izquierda, 78 if panel else 100, ancho - 16, barra[1] - 8)
        aw, ah = escena[2] - escena[0], escena[3] - escena[1]
        # Tamaño de baldosa para que todo el piso + paredes quepa en la escena.
        p = self.resultado.params
        self._calcular_planta(p)
        W = self.W
        self.tw = min(aw * 2 / (W + D), ah / ((W + D) / 4 + ALTO_PARED * 0.575))
        self.th = self.tw / 2
        self.zh = self.th * 1.15
        alto_total = (W + D) * self.th / 2 + ALTO_PARED * self.zh
        self.ox = escena[0] + (aw - (W + D) * self.tw / 2) / 2 + D * self.tw / 2
        self.oy = escena[1] + (ah - alto_total) / 2 + ALTO_PARED * self.zh
        self.L = {"panel": panel, "barra": barra, "escena": escena}


    def _calcular_planta(self, p):
        """La clínica CRECE con los recursos: cada ventanilla y cada consultorio tienen un ancho mínimo.

        Con 2 médicos y 1 ventanilla queda igual que siempre (28 baldosas de ancho). Si se agregan,
        el mostrador se alarga, los consultorios se corren a la derecha y el piso se agranda
        (la vista se reescala sola para que todo quepa, sin que los muebles se amontonen).
        """
        self.fin_mostrador = 1.5 + max(4.5, ANCHO_VENTANILLA * p.n_ventanillas)
        self.x0 = max(9.0, self.fin_mostrador + 3.0)            # donde empieza el consultorio 1
        # Sala de espera: dx = cuánto más ancha (o angosta) es que la sala base de 7 sillas por fila
        cols = self.sillas_por_fila
        self.dx_sala = (cols - SILLAS_POR_FILA) * SEPARACION_SILLAS
        ancho_minimo = W_BASE + max(0.0, self.dx_sala)          # si la sala crece, el piso también
        self.ancho_consultorio = max(ANCHO_MIN_CONSULTORIO, (ancho_minimo - self.x0) / p.n_medicos,
                                     (W_BASE - 9.0) / p.n_medicos)
        self.W = self.x0 + p.n_medicos * self.ancho_consultorio
        # La sala de espera se corre al centro del espacio que quede libre
        self.s = (self.W - W_BASE - self.dx_sala + (self.x0 - 9.0)) / 2
        self.asientos = [(14.3 + self.s + col * SEPARACION_SILLAS, 9.0 + fila * 1.6)   # sillas de la sala
                         for fila in range(FILAS_SILLAS) for col in range(cols)]
        self.x_pasillo = 13.4 + self.s                          # pasillo de entrada a la sala (junto al muro)
        self.x_muro_tv = 12.75 + self.s                          # muro corto con la TV de turnos
        self.x_ventanilla = [1.5 + (k + 0.5) * (self.fin_mostrador - 1.5) / p.n_ventanillas
                             for k in range(p.n_ventanillas)]
        # Dentro de cada consultorio: el puesto de trabajo (escritorio, médico, silla del paciente y
        # puerta) a la izquierda y la camilla a la derecha, para que nada se cruce ni toque las paredes.
        ancho = self.ancho_consultorio
        # El tabique de la derecha (alto) tapa lo que esté a menos de ~2,8 baldosas de él, así que el
        # escritorio se arrima a la izquierda y, si el consultorio es angosto, se achica.
        self.media_escritorio = max(0.6, min(1.15, (ancho - DISTANCIA_TABIQUE - 0.35) / 2))
        self.x_consultorio = []
        for k in range(p.n_medicos):
            xi = self.x0 + k * ancho
            cx = min(xi + ancho / 2, xi + ancho - DISTANCIA_TABIQUE - self.media_escritorio)
            self.x_consultorio.append(max(cx, xi + 0.35 + self.media_escritorio))

    # ======================================================================= #
    #  Escena fija "horneada" en UNA imagen (Pillow, a doble resolución)
    #  Motivo: Tkinter repinta todo lo que toca la zona que cambió. Con cientos de
    #  polígonos cada cuadro tardaba ~48 ms; como imagen, el repintado es mucho más barato.
    # ======================================================================= #
    def _px(self, x, y, z=0.0):
        sx, sy = self.iso(x, y, z)
        return (sx * ESCALA_PIL, sy * ESCALA_PIL)

    def _poligono(self, puntos3d, relleno, borde=""):
        self._pil.polygon([self._px(*p) for p in puntos3d], fill=_rgb(relleno),
                          outline=_rgb(borde) if borde else None, width=ESCALA_PIL)

    def _linea(self, puntos3d, color, grosor):
        self._pil.line([self._px(*p) for p in puntos3d], fill=_rgb(color), width=max(1, int(grosor * ESCALA_PIL)))

    def _ovalo(self, cx, cy, rx, ry, relleno, borde=None):
        s = ESCALA_PIL
        self._pil.ellipse(((cx - rx) * s, (cy - ry) * s, (cx + rx) * s, (cy + ry) * s), fill=_rgb(relleno),
                          outline=_rgb(borde) if borde else None, width=s)

    def _caja(self, x0, y0, x1, y1, alto, arriba, frente, lado, z0=0.0, sombra=0, borde=None):
        """Bloque 3D: se ven la cara de arriba, la de enfrente (y = y1) y la derecha (x = x1).

        sombra: intensidad (0-255) de la sombra suave que deja en el piso.
        borde: color de un filo fino que hace que el bloque se lea mejor.
        """
        if sombra and z0 < 0.05:
            self._sombra(x0, y0, x1, y1, sombra)
        z1 = z0 + alto
        self._poligono([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], frente, borde)
        self._poligono([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], lado, borde)
        self._poligono([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], arriba, borde)

    def _sombra(self, x0, y0, x1, y1, fuerza=90, margen=0.12):
        """Huella oscura en la capa de sombras (luego se desenfoca: sombra suave)."""
        puntos = [(x0 - margen, y0 - margen), (x1 + margen, y0 - margen),
                  (x1 + margen, y1 + margen * 2), (x0 - margen, y1 + margen * 2)]
        self._sombras.polygon([self._px(x, y) for x, y in puntos], fill=fuerza)

    def _cara_y(self, y, x0, x1, z0, z1, relleno, borde=None):
        """Rectángulo pintado sobre una pared que mira hacia +y (ventanas, zócalos, cuadros)."""
        self._poligono([(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)], relleno, borde)

    def _cara_x(self, x, y0, y1, z0, z1, relleno, borde=None):
        """Rectángulo pintado sobre una pared que mira hacia +x."""
        self._poligono([(x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1)], relleno, borde)

    def _ventana(self, x0, x1, z0=1.0, z1=2.35):
        """Ventana en la pared del fondo (y = 0): marco, vidrio, reflejo y parteluz."""
        self._cara_y(0.0, x0, x1, z0, z1, "#FFFFFF", "#D8DEE6")
        m = 0.09
        self._cara_y(0.0, x0 + m, x1 - m, z0 + m, z1 - m, "#CFE4F4")
        ancho = x1 - x0
        self._poligono([(x0 + ancho * 0.15, 0, z0 + m), (x0 + ancho * 0.32, 0, z0 + m),
                        (x0 + ancho * 0.55, 0, z1 - m), (x0 + ancho * 0.38, 0, z1 - m)], "#E3EFF9")
        medio = (x0 + x1) / 2
        self._cara_y(0.0, medio - 0.035, medio + 0.035, z0 + m, z1 - m, "#FFFFFF")

    def _maceta(self, x, y, radio, alto, color_maceta="#EFEAE2", color_borde="#D9D1C4"):
        """Maceta redonda (cilindro visto en isométrico). Devuelve el centro de su boca en pantalla."""
        s = ESCALA_PIL
        rx = radio * self.tw * 0.707 * s
        ry = rx / 2
        bx, by = self._px(x, y, 0)
        tx, ty = self._px(x, y, alto)
        self._sombras.ellipse((bx - rx * 1.3, by - ry * 1.3 + ry * 0.4, bx + rx * 1.3, by + ry * 1.3 + ry * 0.4), fill=110)
        self._pil.polygon([(bx - rx * 0.82, by), (bx + rx * 0.82, by), (tx + rx, ty), (tx - rx, ty)], fill=_rgb(color_maceta))
        self._pil.ellipse((bx - rx * 0.82, by - ry * 0.82, bx + rx * 0.82, by + ry * 0.82), fill=_rgb(color_maceta))
        self._pil.ellipse((tx - rx, ty - ry, tx + rx, ty + ry), fill=_rgb(color_borde))
        self._pil.ellipse((tx - rx * 0.8, ty - ry * 0.8, tx + rx * 0.8, ty + ry * 0.8), fill=_rgb("#6B5442"))
        return tx, ty

    def _planta(self, x, y, tam=1.0, semilla=0, alta=False):
        """Planta de interior: maceta + follaje en capas (oscuro atrás, claro adelante)."""
        import random
        azar = random.Random(semilla)
        s = ESCALA_PIL
        tx, ty = self._maceta(x, y, 0.3 * tam, 0.5 * tam)
        u = self.th * s * tam
        if alta:                                                 # tronco fino (ficus)
            self._pil.line([(tx, ty), (tx + u * 0.08, ty - u * 1.6)], fill=_rgb("#7A5A40"), width=max(2, int(u * 0.09)))
            cy, extension, n_hojas = ty - u * 2.1, 0.95, 16
        else:
            cy, extension, n_hojas = ty - u * 0.75, 0.85, 13
        verdes = ("#2F7A47", "#3E8E57", "#4FA368", "#63B87A", "#7FCB8F")
        hojas = []
        for _ in range(n_hojas):
            angulo = azar.uniform(0, 2 * math.pi)
            distancia = azar.uniform(0, extension) * u
            hx = tx + math.cos(angulo) * distancia
            hy = cy + math.sin(angulo) * distancia * 0.75
            r = azar.uniform(0.32, 0.5) * u
            hojas.append((hy, hx, r))
        hojas.sort()                                             # las de arriba (atrás) primero
        for i, (hy, hx, r) in enumerate(hojas):
            tono = verdes[min(len(verdes) - 1, int(i / len(hojas) * len(verdes)))]
            self._pil.ellipse((hx - r, hy - r * 0.85, hx + r, hy + r * 0.85), fill=_rgb(tono))
        for hy, hx, r in hojas[-4:]:                             # brillos
            self._pil.ellipse((hx - r * 0.35, hy - r * 0.55, hx + r * 0.05, hy - r * 0.2), fill=_rgb("#9ED9A9"))

    def _silla(self, x, y, mira="+y", tapiz=("#6E9CC6", "#4F7FA8", "#45729A"), metal="#9AA2AE"):
        """Silla con patas metálicas, asiento acolchado y respaldo. (x, y) = centro del asiento.

        mira: hacia dónde mira la persona sentada ("+y", "-y" o "-x"). El respaldo va del lado
        contrario; si queda más cerca de la cámara se pinta después del asiento.
        """
        a, z = 0.3, 0.42
        x0, x1, y0, y1 = x - a, x + a, y - 0.3, y + 0.25
        if mira == "+y":
            respaldo, antes = (x0, y0 - 0.1, x1, y0), True
        elif mira == "-y":
            respaldo, antes = (x0, y1, x1, y1 + 0.1), False
        else:                                                          # "-x": respaldo a la derecha
            respaldo, antes = (x1, y0, x1 + 0.1, y1), False
        grosor = max(1.2, self.th * 0.07)
        self._sombra(x0, y0, x1, y1, 85)

        def pintar_respaldo():
            rx0, ry0, rx1, ry1 = respaldo
            cx, cy = (rx0 + rx1) / 2, (ry0 + ry1) / 2
            for px, py in ((rx0 + 0.06, cy), (rx1 - 0.06, cy)) if mira != "-x" else ((cx, ry0 + 0.06), (cx, ry1 - 0.06)):
                self._linea([(px, py, z), (px, py, z + 0.42)], metal, grosor)
            self._caja(rx0, ry0, rx1, ry1, 0.48, tapiz[0], tapiz[1], tapiz[2], z0=z + 0.38)

        if antes:
            pintar_respaldo()
        for px, py in ((x0 + 0.05, y0 + 0.05), (x1 - 0.05, y0 + 0.05), (x0 + 0.05, y1 - 0.05), (x1 - 0.05, y1 - 0.05)):
            self._linea([(px, py, 0), (px, py, z)], metal, grosor)
        self._caja(x0, y0, x1, y1, 0.11, tapiz[0], tapiz[1], tapiz[2], z0=z)
        if not antes:
            pintar_respaldo()

    def _fila_con_postes(self):
        """Postes con cinta que arman la fila en zigzag (los huecos son las vueltas)."""
        tramos = (((1.0, 4.45), (5.4, 4.45)), ((1.8, 5.35), (6.2, 5.35)), ((1.0, 6.25), (5.4, 6.25)),
                  ((1.8, 7.15), (6.2, 7.15)), ((1.0, 4.45), (1.0, 7.15)), ((6.2, 4.45), (6.2, 7.15)))
        postes = set()
        for (x0, y0), (x1, y1) in tramos:
            n = max(1, round(math.hypot(x1 - x0, y1 - y0) / 1.1))
            puntos = [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]
            self._linea([(x, y, 0.88) for x, y in puntos], "#3478F6", max(1.5, self.th * 0.11))
            postes.update((round(x, 2), round(y, 2)) for x, y in puntos)
        grosor = max(2.0, self.th * 0.12)
        for x, y in sorted(postes, key=lambda p: p[0] + p[1]):
            self._sombra(x - 0.13, y - 0.13, x + 0.13, y + 0.13, 100)
            bx, by = self.iso(x, y, 0)
            self._ovalo(bx, by, self.th * 0.22, self.th * 0.11, "#8E96A3")
            self._linea([(x, y, 0), (x, y, 0.95)], "#B4BCC7", grosor)
            tx, ty = self.iso(x, y, 0.95)
            self._ovalo(tx, ty, grosor * 0.9, grosor * 0.9, "#8E96A3")

    def _silla_oficina(self, x, y, tapiz=("#5B6270", "#4A505C", "#3E434D")):
        """Silla giratoria: base de estrella, columna, asiento y respaldo alto detrás (mira hacia +y)."""
        grosor = max(1.5, self.th * 0.08)
        self._sombra(x - 0.3, y - 0.3, x + 0.3, y + 0.3, 90)
        for ang in range(0, 360, 72):
            dx, dy = math.cos(math.radians(ang)) * 0.32, math.sin(math.radians(ang)) * 0.32
            self._linea([(x, y, 0.06), (x + dx, y + dy, 0.03)], "#2C3039", grosor)
        self._linea([(x, y, 0.06), (x, y, 0.4)], "#8E96A3", grosor)
        self._caja(x - 0.28, y - 0.42, x + 0.28, y - 0.32, 0.62, tapiz[0], tapiz[1], tapiz[2], z0=0.55)
        self._caja(x - 0.28, y - 0.28, x + 0.28, y + 0.26, 0.1, tapiz[0], tapiz[1], tapiz[2], z0=0.4)

    def _texto_mundo(self, x, y, z, texto, tamano, color, peso="bold"):
        sx, sy = self.iso(x, y, z)
        return self.create_text(sx, sy, text=texto, font=_f(tamano, peso), fill=color)

    def _redibujar(self):
        ancho, alto = self.winfo_width(), self.winfo_height()
        if ancho < 400 or alto < 400 or self.resultado is None:
            return
        self._tamano_dibujado = (ancho, alto)
        self.delete("all")
        self._imagenes.clear()
        self._personas.clear()        # sus figuras se borraron; la posición (_mundo) se conserva: nadie salta
        self._calcular_posiciones(ancho, alto)
        p = self.resultado.params
        clave = (ancho, alto, self.con_panel, p.n_medicos, p.n_ventanillas, self.sillas_por_fila)
        if clave in self._cache_escena:                         # ya se pintó con este tamaño: se reutiliza
            self.imagen_vidrio = self._cache_escena[clave]
        else:
            self.imagen_vidrio = self._hornear(ancho, alto)
            self._guardar_en_cache(clave, self.imagen_vidrio)
        foto = ImageTk.PhotoImage(self.imagen_vidrio)
        self._imagenes.append(foto)
        self.create_image(0, 0, image=foto, anchor="nw")

        self._dibujar_detalles()                                # textos, luces y personal (vectores)
        self._dibujar_titulo()
        if self.con_panel:
            self._dibujar_panel()
        else:
            self._dibujar_leyenda()
        self._panel_dibujado = self.con_panel             # el panel ya tiene reloj y textos que actualizar
        self._dibujar_controles()
        self._actualizar()

    def _guardar_en_cache(self, clave, imagen):
        self._cache_escena[clave] = imagen
        while len(self._cache_escena) > 4:                      # pocas: cada una pesa varios MB
            self._cache_escena.pop(next(iter(self._cache_escena)))

    def precalentar(self, ancho, alto, con_panel):
        """Pinta por adelantado la escena para otro tamaño (p. ej. con el dashboard oculto).

        Así, al ocultar o mostrar el dashboard en vivo, el cambio es inmediato.
        """
        if self.resultado is None or ancho < 400 or alto < 400:
            return
        p = self.resultado.params
        clave = (ancho, alto, con_panel, p.n_medicos, p.n_ventanillas, self.sillas_por_fila)
        if clave in self._cache_escena:
            return
        guardado = (self.con_panel, self.tw, self.th, self.zh, self.ox, self.oy, self.L)
        self.con_panel = con_panel
        self._calcular_posiciones(ancho, alto)
        self._guardar_en_cache(clave, self._hornear(ancho, alto))
        self.con_panel, self.tw, self.th, self.zh, self.ox, self.oy, self.L = guardado
        self._calcular_posiciones(self.winfo_width(), self.winfo_height())

    def _hornear(self, ancho, alto):
        """Pinta la escena fija (piso, paredes, muebles) en una imagen de Pillow."""
        # Tres capas: piso, sombras (se desenfocan) y objetos; luego se juntan en una sola imagen.
        s = ESCALA_PIL
        piso = Image.new("RGBA", (ancho * s, alto * s), _rgb(C["fondo"]) + (255,))
        self._pil = ImageDraw.Draw(piso)
        self._pil.rounded_rectangle((0, 0, ancho * s - 1, alto * s - 1), 18 * s, fill=_rgb("#E8E9EE"))
        for x in range(12, ancho, 22):                          # cuadrícula de puntos de fondo
            for y in range(12, alto, 22):
                self._pil.ellipse(((x - 1) * s, (y - 1) * s, (x + 1) * s, (y + 1) * s), fill=_rgb("#D5D7DD"))
        capa_sombras = Image.new("L", piso.size, 0)
        self._sombras = ImageDraw.Draw(capa_sombras)
        objetos = Image.new("RGBA", piso.size, (0, 0, 0, 0))
        self._capa_objetos = ImageDraw.Draw(objetos)

        self._pintar_escena()

        sombra = Image.new("RGBA", piso.size, _rgb("#4A3F30") + (0,))
        sombra.putalpha(capa_sombras.filter(ImageFilter.GaussianBlur(4 * s)).point(lambda v: v * 0.55))
        piso.alpha_composite(sombra)
        piso.alpha_composite(objetos)
        return piso.convert("RGB").resize((ancho, alto), Image.LANCZOS)   # reducir = bordes suaves

    def _pintar_escena(self):
        """Todo lo que no se mueve, pintado en imágenes (piso, paredes, muebles, plantas)."""
        p = self.resultado.params
        h = ALTO_PARED
        ancho = self.ancho_consultorio
        W, x0, s, fm = self.W, self.x0, self.s, self.fin_mostrador

        # --- 1) Pisos por zona (capa del piso) --------------------------------- #
        self._poligono([(0, 0), (W, 0), (W, D), (0, D)], "#F5F2ED", "#DCD6CC")
        for i in range(2, int(W) + 1, 2):                        # porcelanato de 2 x 2
            self._linea([(i, 5.6), (i, D)], "#EBE6DE", 1)
        for j in range(6, D, 2):
            self._linea([(0, j), (W, j)], "#EBE6DE", 1)
        for i in range(2, int(x0) + 1, 2):
            self._linea([(i, 0), (i, 5.6)], "#EBE6DE", 1)
        self._linea([(0, 2), (x0, 2)], "#EBE6DE", 1)
        self._linea([(0, 4), (x0, 4)], "#EBE6DE", 1)

        self._poligono([(x0, 0), (W, 0), (W, 5.6), (x0, 5.6)], "#E8D5BA")   # consultorios: parquet
        fila = 0
        y = 0.0
        while y < 5.6:
            self._linea([(x0, y), (W, y)], "#DCC5A5", 1)
            inicio = x0 + (fila * 1.15) % 2.3
            x = inicio
            while x < W:
                self._linea([(x, y), (x, min(5.6, y + 0.45))], "#DCC5A5", 1)
                x += 2.3
            y += 0.45
            fila += 1

        d = self.dx_sala                                        # la alfombra crece con la sala
        self._poligono([(13.5 + s, 8.1), (22.4 + s + d, 8.1), (22.4 + s + d, 15.3), (13.5 + s, 15.3)], "#E9D6B9")
        self._poligono([(13.8 + s, 8.4), (22.1 + s + d, 8.4), (22.1 + s + d, 15.0), (13.8 + s, 15.0)], "#F5E8D3")
        self._poligono([(0.6, 0.4), (fm + 2.2, 0.4), (fm + 2.2, 5.4), (0.6, 5.4)], "#E8F0FA")   # zona de admisión
        self._poligono([(0, 11.9), (1.8, 11.9), (1.8, 14.1), (0, 14.1)], "#8E9AA8")         # felpudo
        for k in range(1, 6):
            yy = 11.9 + k * 2.2 / 6
            self._linea([(0.1, yy), (1.7, yy)], "#7C8896", 1)
        self._poligono([(W - 2.6, 10.8), (W, 10.8), (W, 14.0), (W - 2.6, 14.0)], "#DDF2E3")     # salida

        # Sombra suave al pie de las paredes del fondo
        self._sombra(0, 0, W, 0.35, 70, 0)
        self._sombra(0, 0, 0.35, D, 70, 0)

        # --- 2) Paredes (capa de objetos) ------------------------------------- #
        self._pil = self._capa_objetos
        tope, cara_y, cara_x, filo = "#D6CFC4", "#F7F5F1", "#ECE7E0", "#E2DCD3"
        g = 0.28                                                  # grosor de pared
        self._caja(-g, -g, W, 0, h, tope, cara_y, filo)                       # fondo (y = 0)
        self._caja(-g, 0, 0, 11.9, h, tope, filo, cara_x)                     # izquierda (x = 0)
        self._caja(-g, 14.1, 0, D, h, tope, filo, cara_x)
        self._caja(-g, 11.9, 0, 14.1, h - 2.45, tope, filo, cara_x, z0=2.45)  # dintel de la entrada
        self._cara_y(0.0, 0, W, 0, 0.16, "#DCD4C8")                           # zócalos
        self._cara_x(0.0, 0, 11.9, 0, 0.16, "#D2CABD")
        self._cara_x(0.0, 14.1, D, 0, 0.16, "#D2CABD")
        # Puerta de vidrio de la entrada (dos hojas)
        for y0, y1 in ((11.95, 13.0), (13.0, 14.05)):
            self._cara_x(-0.14, y0, y1, 0, 2.42, "#D3E8F6", "#9DB8CE")
        self._cara_x(-0.14, 12.2, 12.45, 0.3, 2.1, "#E6F2FB")
        # Ventanas del hall
        self._ventana(0.9, 3.6)
        self._ventana(4.4, 7.1)

        # --- 3) Admisión en la esquina del fondo: mostrador, recepción y sillas de espera --- #
        for x in self.x_ventanilla:
            self._silla_oficina(x, 1.7)
        self._caja(1.5, 2.4, fm, 3.2, 1.0, "#FFFFFF", "#F7F9FC", "#E3E9F2", sombra=130, borde="#D5DDE8")
        self._cara_y(3.2, 1.5, fm, 0.72, 0.84, C["acento"])
        self._caja(1.4, 2.35, fm + 0.1, 3.28, 0.06, "#FFFFFF", "#E9EEF5", "#DCE3EC", z0=1.0, borde="#D5DDE8")
        for x in self.x_ventanilla:
            self._caja(x - 0.2, 2.55, x + 0.2, 2.73, 0.35, "#3A3F4B", "#2C3039", "#22252C", z0=1.06)
        self._fila_con_postes()
        # Kiosko de turnos junto a la pared, cerca de la entrada de la fila
        self._caja(0.12, 8.55, 0.62, 9.15, 1.25, "#E9EEF5", "#FFFFFF", "#DCE3EC", sombra=110, borde="#C9D3DF")
        self._poligono([(0.62, 8.65, 0.85), (0.62, 9.05, 0.85), (0.62, 9.05, 1.15), (0.62, 8.65, 1.15)], "#2C3E57")
        self._poligono([(0.62, 8.75, 0.55), (0.62, 8.95, 0.55), (0.62, 8.95, 0.62), (0.62, 8.75, 0.62)], "#8E96A3")

        # --- 4) Consultorios: de atrás hacia adelante para que se tapen bien --- #
        f = min(1.0, ancho / 4.75)                                # muebles más chicos si hay muchos médicos
        for k in range(p.n_medicos):
            xi = x0 + k * ancho
            xd = xi + ancho
            cx = self.x_consultorio[k]
            self._caja(xi - 0.09, 0, xi + 0.09, 5.6, 2.4, tope, filo, cara_x, sombra=60)   # tabique izquierdo
            self._ventana(xi + ancho / 2 - min(1.1, ancho * 0.24), xi + ancho / 2 + min(1.1, ancho * 0.24), 1.0, 1.95)
            # Vitrina / estante al fondo a la izquierda
            self._caja(xi + 0.25, 0.05, xi + 0.25 + 0.95 * f, 0.6, 1.75, "#F4F6F8", "#FFFFFF", "#DDE3EA",
                       sombra=110, borde="#D3D9E1")
            for zz in (0.6, 1.15):
                self._cara_y(0.6, xi + 0.3, xi + 0.2 + 0.95 * f, zz, zz + 0.03, "#C9D1DB")
            # Silla del médico
            self._silla_oficina(cx, 0.75)
            # Escritorio de madera con tablero claro y monitor
            media = self.media_escritorio
            self._caja(cx - media, 1.3, cx + media, 2.05, 0.75, "#FAF7F2", "#C49A72", "#AD855F",
                       sombra=120, borde="#B08A66")
            self._caja(cx - 0.32, 1.45, cx + 0.12, 1.6, 0.36, "#3A3F4B", "#2C3039", "#22252C", z0=0.75)
            self._caja(cx - 0.12, 1.5, cx - 0.06, 1.62, 0.1, "#3A3F4B", "#2C3039", "#22252C", z0=0.75)
            self._caja(cx + 0.35, 1.5, cx + 0.75, 1.8, 0.02, "#FFFFFF", "#E5E5EA", "#D8D8DE", z0=0.75)  # hojas
            # Silla del paciente
            self._silla(cx, 3.3, mira="-y")
            # Camilla (si hay espacio)
            if ancho >= 4.0:
                b1 = xd - 0.4
                b0 = b1 - 0.85
                self._caja(b0, 0.55, b1, 2.75, 0.5, "#C2CBD5", "#AEB8C3", "#9AA5B1", sombra=110)
                self._caja(b0 + 0.02, 0.57, b1 - 0.02, 2.73, 0.16, "#BFE6E1", "#9FD3CC", "#8CC4BD", z0=0.5)
                self._caja(b0 + 0.12, 0.65, b1 - 0.12, 1.05, 0.1, "#FFFFFF", "#ECEFF2", "#E0E4E9", z0=0.66)
            elif ancho >= 2.6:
                self._planta(xd - 0.8, 0.7, tam=0.55, semilla=k)
        # Último tabique (borde derecho) y pared baja del frente, con su puerta
        self._caja(W - 0.09, 0, W + 0.09, 5.6, 2.4, tope, filo, cara_x, sombra=60)
        for k, cx in enumerate(self.x_consultorio):
            xi, xd = x0 + k * ancho, x0 + (k + 1) * ancho
            for a, b in ((xi + 0.09, cx - 0.92), (cx + 0.92, xd - 0.09)):
                if b > a:
                    self._caja(a, 5.5, b, 5.68, 0.42, tope, filo, cara_x)
            self._poligono([(cx - 0.8, 5.5), (cx + 0.8, 5.5), (cx + 0.8, 5.68), (cx - 0.8, 5.68)], "#D9C3A3")
            # (el marco de la puerta con su pantalla es vectorial: ver _dibujar_pantallas)

        # --- 5) Sala de espera: sillas, mesita y dispensador de agua ----------- #
        for x, y in self.asientos:
            self._silla(x, y, mira="-y", tapiz=("#F0B36B", "#D99A4E", "#C78A42"))
        s += self.dx_sala                                       # mesita y dispensador: tras la última silla
        self._caja(21.75 + s, 10.3, 22.45 + s, 11.3, 0.5, "#D9B48E", "#C49A72", "#AD855F", sombra=100)  # mesita
        self._caja(21.85 + s, 10.45, 22.25 + s, 10.75, 0.04, "#5AC8FA", "#43AEDD", "#3A9BC6", z0=0.5)
        self._caja(21.9 + s, 10.8, 22.3 + s, 11.1, 0.04, "#FF9F0A", "#E08A00", "#C77A00", z0=0.5)
        self._caja(23.0 + s, 8.7, 23.55 + s, 9.25, 1.0, "#F4F6F8", "#E4E8ED", "#D2D8DF", sombra=110)  # dispensador
        tx, ty = self.iso(23.27 + s, 8.97, 1.0)
        s -= self.dx_sala
        r = self.th * 0.32
        self._ovalo(tx, ty - r * 0.9, r, r * 1.1, "#9FD0F0", "#7FB8DE")

        # --- 6) Plantas -------------------------------------------------------- #
        for x, y, tam, alta in ((0.75, 0.75, 1.1, True), (0.7, 15.3, 0.9, False), (6.6, 15.0, 1.0, False),
                                (12.9 + s, 15.2, 1.0, True), (W - 3.3, 8.9, 1.0, False), (W - 3.2, 15.2, 1.1, True)):
            self._planta(x, y, tam=tam, semilla=int(x * 7 + y), alta=alta)

    def _caja_vector(self, x0, y0, x1, y1, alto, arriba, frente, lado, z0=0.0, tags=()):
        """Igual que _caja pero en el Canvas (para tapar a una persona que está detrás)."""
        z1 = z0 + alto
        for puntos, color in ((((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)), frente),
                              (((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)), lado),
                              (((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)), arriba)):
            pantalla = [c for q in puntos for c in self.iso(*q)]
            self.create_polygon(pantalla, fill=color, outline="", tags=tags)

    def _plano_y(self, x0, x1, y, z0, z1, color, tags=()):
        """Rectángulo vertical en el plano y = cte (la cara de una pantalla)."""
        puntos = [c for q in ((x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)) for c in self.iso(*q)]
        return self.create_polygon(puntos, fill=color, outline="", tags=tags)

    def _plano_x(self, x, y0, y1, z0, z1, color, tags=()):
        """Rectángulo vertical en el plano x = cte (la cara de la TV del muro de la sala)."""
        puntos = [c for q in ((x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1)) for c in self.iso(*q)]
        return self.create_polygon(puntos, fill=color, outline="", tags=tags)

    # ----------------------------------------------------------- pantallas
    # El texto de una pantalla se dibuja primero "de frente" en una imagen plana (Pillow) y luego
    # se deforma (transformación afín) para que calce exacto en la cara inclinada de la pantalla.
    # Así nunca se sale del borde y se lee como en un monitor real.
    def _imagen_en_cara(self, plana, p0, p1, p2):
        """Deforma 'plana' para que su esquina sup-izq caiga en p0, la sup-der en p1 y la inf-izq en p2."""
        s = 3                                                       # supermuestreo (bordes suaves)
        p3 = (p1[0] + p2[0] - p0[0], p1[1] + p2[1] - p0[1])
        xs, ys = (p0[0], p1[0], p2[0], p3[0]), (p0[1], p1[1], p2[1], p3[1])
        x_min, y_min = math.floor(min(xs)), math.floor(min(ys))
        ancho, alto = math.ceil(max(xs)) - x_min, math.ceil(max(ys)) - y_min
        w, h = plana.size
        e1 = ((p1[0] - p0[0]) / w, (p1[1] - p0[1]) / w)            # un píxel de la imagen plana, en pantalla
        e2 = ((p2[0] - p0[0]) / h, (p2[1] - p0[1]) / h)
        det = e1[0] * e2[1] - e1[1] * e2[0]
        m = (e2[1] / det, -e2[0] / det, -e1[1] / det, e1[0] / det)  # inversa de [e1 e2]
        dx, dy = x_min - p0[0], y_min - p0[1]
        datos = (m[0] / s, m[1] / s, m[0] * dx + m[1] * dy, m[2] / s, m[3] / s, m[2] * dx + m[3] * dy)
        grande = plana.transform((ancho * s, alto * s), Image.AFFINE, datos, resample=Image.BICUBIC,
                                 fillcolor=(0, 0, 0, 0))
        return grande.resize((ancho, alto), Image.LANCZOS), (x_min, y_min)

    def _poner_imagen(self, item, plana, esquinas, tag):
        imagen, (x, y) = self._imagen_en_cara(plana, *esquinas)
        foto = ImageTk.PhotoImage(imagen)
        self._fotos_pantalla[(tag, item)] = foto                    # Tk necesita guardar la referencia
        if item is None:
            return self.create_image(x, y, image=foto, anchor="nw", tags=tag)
        self.itemconfigure(item, image=foto)
        self.coords(item, x, y)
        return item

    def _textura_puerta(self, k, pid):
        """Pantalla sobre la puerta: 'C1' en un recuadro y el número del paciente, grande."""
        w, h = 380, 100
        img = Image.new("RGBA", (w, h), "#0D1726")
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((10, 14, 120, h - 14), radius=12, fill=C["acento"])
        d.text((65, h / 2), f"C{k + 1}", font=_fuente_pil(48), fill="white", anchor="mm")
        d.text((250, h / 2 + 2), "—" if pid is None else f"{pid:02d}", font=_fuente_pil(70),
               fill=COLOR_TURNO if pid is not None else "#5C6B80", anchor="mm")
        return img

    def _textura_tv(self, turnos, encendidos):
        """TV de la sala: cabecera 'TURNOS' y una fila por consultorio (en 2 columnas si son muchos)."""
        n = len(turnos)
        w, h = 760, 420
        img = Image.new("RGBA", (w, h), "#0D1726")
        d = ImageDraw.Draw(img)
        cab = 86
        d.rectangle((0, 0, w, cab), fill=C["acento"])
        d.text((24, cab / 2), "TURNOS", font=_fuente_pil(50), fill="white", anchor="lm")
        d.text((w - 24, cab / 2), "Consultorio  ·  Paciente", font=_fuente_pil(26, False), fill="#D6E8FF",
               anchor="rm")
        columnas = 1 if n <= 5 else 2
        filas = math.ceil(n / columnas)
        alto_fila = (h - cab - 16) / filas
        ancho_col = (w - 16) / columnas
        letra = int(min(64, alto_fila * 0.62, ancho_col * 0.12))
        for k, pid in enumerate(turnos):
            c, f = divmod(k, filas)
            x0, y0 = 8 + c * ancho_col, cab + 8 + f * alto_fila
            caja = (x0 + 6, y0 + 4, x0 + ancho_col - 6, y0 + alto_fila - 4)
            d.rounded_rectangle(caja, radius=10, fill="#2E7D46" if encendidos[k] else "#16243A")
            yc = (caja[1] + caja[3]) / 2
            etiqueta = f"Consultorio {k + 1}" if columnas == 1 else f"C{k + 1}"
            d.text((caja[0] + 18, yc), etiqueta, font=_fuente_pil(letra, False), fill="#C7D2E0", anchor="lm")
            d.text((caja[2] - 18, yc), "—" if pid is None else f"{pid:02d}", font=_fuente_pil(int(letra * 1.2)),
                   fill=COLOR_TURNO if pid is not None else "#5C6B80", anchor="rm")
        return img

    def _letrero_clinica(self):
        """Letrero luminoso con el nombre de la clínica en la pared izquierda del hall (x = 0)."""
        y0, y1, z0, z1 = 2.4, 9.6, 1.6, 2.6
        self._caja_vector(0.0, y0, 0.07, y1, z1 - z0, "#0A6ED1", "#085BB0", "#0A84FF", z0=z0, tags="letrero")
        w, h = 1400, 200
        img = Image.new("RGBA", (w, h), C["acento"])
        d = ImageDraw.Draw(img)
        for i in range(h):                                     # degradé suave (acrílico iluminado)
            d.line((0, i, w, i), fill=(10, 132 - int(i * 0.12), 255 - int(i * 0.15)))
        d.ellipse((40, 30, 180, 170), fill="white")            # logo: cruz médica
        d.rectangle((96, 52, 124, 148), fill=C["acento"])
        d.rectangle((62, 86, 158, 114), fill=C["acento"])
        d.text((220, 82), "CLÍNICA SALUD INTEGRAL", font=_fuente_pil(92), fill="white", anchor="lm")
        d.text((224, 156), "S.A.C.  ·  Atención médica integral", font=_fuente_pil(40, False), fill="#D6E8FF",
               anchor="lm")
        x = 0.075                                              # vista desde el hall, la izquierda es y mayor
        esquinas = (self.iso(x, y1 - 0.05, z1 - 0.05), self.iso(x, y0 + 0.05, z1 - 0.05), self.iso(x, y1 - 0.05, z0 + 0.05))
        self._poner_imagen(None, img, esquinas, "letrero")

    def _dibujar_pantallas(self):
        """Pantallas de turnos con el número del paciente que está en cada consultorio.

        * Cada consultorio tiene un marco de puerta de altura completa con una pantalla encima.
        * En la sala hay un muro corto con una TV grande que lista todos los consultorios.
        Van en el Canvas (no horneadas) para intercalarlas con las personas: quien está detrás queda tapado.
        """
        n = len(self.x_consultorio)
        tope, cara, lado = "#D6CFC4", "#F7F5F1", "#ECE7E0"
        self._oclusores = []                                    # (tag, está_delante(x, y))
        self.turno_puerta = []
        for k, cx in enumerate(self.x_consultorio):
            tag = f"puerta{k}"
            for a in (cx - 0.92, cx + 0.8):                     # jambas
                self._caja_vector(a, 5.48, a + 0.12, 5.7, 2.0, tope, cara, lado, tags=tag)
            self._caja_vector(cx - 0.92, 5.48, cx + 0.92, 5.7, 0.62, tope, cara, lado, z0=2.0, tags=tag)  # dintel
            self._plano_y(cx - 0.8, cx + 0.8, 5.71, 2.06, 2.56, "#1C2028", tag)                         # marco
            y, za, zb = 5.715, 2.53, 2.09
            esquinas = (self.iso(cx - 0.74, y, za), self.iso(cx + 0.74, y, za), self.iso(cx - 0.74, y, zb))
            item = self._poner_imagen(None, self._textura_puerta(k, None), esquinas, tag)
            self.turno_puerta.append((item, esquinas))
            self._oclusores.append((tag, lambda x, y: y > 5.62))

        # Muro corto a la izquierda de la sala, con la TV mirando hacia las sillas
        xw, tag = self.x_muro_tv, "muro_tv"
        y0, y1 = 9.0, 12.6
        self._caja_vector(xw - 0.1, y0, xw + 0.1, y1, 2.7, tope, "#E2DCD3", cara, tags=tag)
        self._caja_vector(xw + 0.1, y0, xw + 0.14, y1, 0.14, "#D2CABD", "#D2CABD", "#DCD4C8", tags=tag)  # zócalo
        a, b, z0, z1 = y0 + 0.3, y1 - 0.3, 0.95, 2.5            # TV (a lo largo de y)
        self._caja_vector(xw + 0.1, a, xw + 0.17, b, z1 - z0, "#2A2F38", "#1C2028", "#15181E", z0=z0, tags=tag)
        xt = xw + 0.175
        # Vista desde la sala, la izquierda de la TV es el lado de y mayor
        self._esquinas_tv = (self.iso(xt, b - 0.07, z1 - 0.07), self.iso(xt, a + 0.07, z1 - 0.07),
                             self.iso(xt, b - 0.07, z0 + 0.07))
        self.turno_sala = self._poner_imagen(None, self._textura_tv([None] * n, [False] * n), self._esquinas_tv, tag)
        self._oclusores.append((tag, lambda x, y: x > xw))
        self._caja_oclusor = {t: self.bbox(t) for t, _ in self._oclusores}
        self._turno_actual = [None] * n
        self._destello = [-10.0] * n
        self._estado_tv = None

    def _actualizar_pantallas(self, en_consultorio):
        """Pone en las pantallas el número de quien está en cada consultorio; parpadea cuando cambia."""
        ahora = time.perf_counter()
        for k, (item, esquinas) in enumerate(self.turno_puerta):
            pid = en_consultorio.get(k)
            if pid != self._turno_actual[k]:
                self._turno_actual[k] = pid
                self._poner_imagen(item, self._textura_puerta(k, pid), esquinas, f"puerta{k}")
                if pid is not None:
                    self._destello[k] = ahora
        encendidos = []
        for k in range(len(self.turno_puerta)):
            pasado = ahora - self._destello[k]
            encendidos.append(pasado < 1.6 and int(pasado * 5) % 2 == 0)   # parpadea al llamar a un paciente
        estado = (tuple(self._turno_actual), tuple(encendidos))
        if estado != self._estado_tv:                               # solo se redibuja si algo cambió
            self._estado_tv = estado
            self._poner_imagen(self.turno_sala, self._textura_tv(self._turno_actual, encendidos), self._esquinas_tv,
                               "muro_tv")

    def _dibujar_detalles(self):
        """Lo que va encima de la imagen como vectores: textos nítidos, luces que cambian y el personal."""
        p = self.resultado.params
        th = self.th
        self._fotos_pantalla = {}
        self._letrero_clinica()
        self._texto_mundo(0, 13.0, 2.65, "ENTRADA", th * 0.48, C["celeste"])
        self.luces_consultorio = []
        self.gesto_medicos, self.gesto_recepcion = [], []
        ancho = self.ancho_consultorio
        f = min(1.0, ancho / 4.75)
        for k, cx in enumerate(self.x_consultorio):
            xi, xd = self.x0 + k * ancho, self.x0 + (k + 1) * ancho
            self.gesto_medicos.append(self._persona_fija(cx, 0.75, "#FFFFFF", PIELES[k % 4], PELOS[(k + 2) % 5],
                                                         sentado=True, bata=True, estilo=k))
            # El escritorio está delante del médico: se vuelve a pintar encima (como vector)
            media = self.media_escritorio
            self._caja_vector(cx - media, 1.3, cx + media, 2.05, 0.75, "#FAF7F2", "#C49A72", "#AD855F")
            self._caja_vector(cx - 0.32, 1.45, cx + 0.12, 1.6, 0.36, "#3A3F4B", "#2C3039", "#22252C", z0=0.75)
            papel = min(0.75, media - 0.08)
            self._caja_vector(papel - 0.4 + cx, 1.5, papel + cx, 1.8, 0.02, "#FFFFFF", "#E5E5EA", "#D8D8DE", z0=0.75)
            # ...y el tabique de la derecha va encima del escritorio (la pared está delante de él).
            self._caja_vector(xd - 0.09, 0, xd + 0.09, 5.6, 2.4, "#D6CFC4", "#E2DCD3", "#ECE7E0")
            if k + 1 < len(self.x_consultorio):                 # la vitrina del vecino está delante del tabique
                self._caja_vector(xd + 0.25, 0.05, xd + 0.25 + 0.95 * f, 0.6, 1.75, "#F4F6F8", "#FFFFFF",
                                  "#DDE3EA")
            self._texto_mundo(xi + ancho / 2, 0, 2.62, f"Consultorio {k + 1}", th * 0.5, C["texto2"])
            sx, sy = self.iso(cx, 0, 2.22)
            r = max(3, th * 0.18)
            self.luces_consultorio.append(self.create_oval(sx - r, sy - r, sx + r, sy + r, fill=C["verde"], outline=""))
        self.luces_ventanilla = []
        for k, x in enumerate(self.x_ventanilla):
            self.gesto_recepcion.append(self._persona_fija(x, 1.7, "#AF52DE", PIELES[(k + 1) % 4], PELOS[k % 5],
                                                           sentado=True, estilo=k + 1))
            sx, sy = self.iso(x, 3.2, 0.55)
            r = max(3, th * 0.16)
            self.luces_ventanilla.append(self.create_oval(sx - r, sy - r, sx + r, sy + r, fill=C["verde"], outline=""))
        # El mostrador tapa las piernas de las recepcionistas: se vuelve a pintar su frente encima.
        def plano(puntos, relleno):
            pantalla = [self.iso(*q) for q in puntos]
            self.create_polygon([c for xy in pantalla for c in xy], fill=relleno, outline="")
        fm = self.fin_mostrador
        plano(((1.5, 3.2, 0), (fm, 3.2, 0), (fm, 3.2, 1.0), (1.5, 3.2, 1.0)), "#F7F9FC")
        plano(((1.5, 3.2, 0.72), (fm, 3.2, 0.72), (fm, 3.2, 0.84), (1.5, 3.2, 0.84)), C["acento"])
        plano(((fm, 2.4, 0), (fm, 3.2, 0), (fm, 3.2, 1.0), (fm, 2.4, 1.0)), "#E3E9F2")
        plano(((1.4, 3.28, 1.0), (fm + 0.1, 3.28, 1.0), (fm + 0.1, 3.28, 1.06), (1.4, 3.28, 1.06)), "#E9EEF5")
        plano(((1.4, 2.35, 1.06), (fm + 0.1, 2.35, 1.06), (fm + 0.1, 3.28, 1.06), (1.4, 3.28, 1.06)), "#FFFFFF")
        for x in self.x_ventanilla:
            self._caja_vector(x - 0.2, 2.55, x + 0.2, 2.73, 0.35, "#3A3F4B", "#2C3039", "#22252C", z0=1.06)
        for luz in self.luces_ventanilla:
            self.tag_raise(luz)
        self._texto_mundo((1.5 + fm) / 2, 0, 2.66, "ADMISIÓN", th * 0.58, C["acento"])     # en la pared del fondo
        self._texto_mundo(17.9 + self.s + self.dx_sala / 2, 15.6, 0.02, "SALA DE ESPERA", th * 0.55, C["naranja"])
        self._texto_mundo(self.W - 1.3, 12.4, 0.05, "SALIDA  →", th * 0.6, C["verde"])
        self._dibujar_pantallas()

    # ======================================================================= #
    #  Personas
    #  Cada persona es un grupo de figuras con la misma etiqueta (tag). Las piernas y los
    #  brazos se guardan aparte para poder moverlos al caminar (coords en cada cuadro).
    # ======================================================================= #
    def _coords_pierna(self, sx, sy, k, lado, fase):
        """Pierna de pie: de la cadera al pie. 'fase' (-1..1) adelanta un pie y atrasa el otro."""
        xc = sx + lado * 0.1 * k
        dx = fase * 0.13 * k * (1 if lado < 0 else -1)
        cadera = sy - 0.9 * k
        pierna = (xc - 0.08 * k, cadera, xc + 0.08 * k, cadera,
                  xc + 0.065 * k + dx, sy - 0.07 * k, xc - 0.065 * k + dx, sy - 0.07 * k)
        zapato = (xc + dx - 0.095 * k, sy - 0.12 * k, xc + dx + 0.095 * k, sy + 0.01 * k)
        return pierna, zapato

    def _coords_brazo(self, sx, sy, k, lado, fase, hombro_y, mano_y, mano_x=0.3):
        """Brazo como una franja del hombro a la mano (se balancea al revés que la pierna del mismo lado)."""
        dx = -fase * 0.11 * k * (1 if lado < 0 else -1)
        hx, mx = sx + lado * 0.235 * k, sx + lado * mano_x * k + dx
        g = 0.055 * k
        brazo = (hx - g, hombro_y, hx + g, hombro_y, mx + g, mano_y, mx - g, mano_y)
        mano = (mx - 0.06 * k, mano_y - 0.04 * k, mx + 0.06 * k, mano_y + 0.08 * k)
        return brazo, mano

    def _figura(self, sx, sy, camisa, piel, pelo, sentado, tag, bata=False, numero=None, estilo=0,
                espaldas=False, espera=None, gestos=False):
        """Dibuja una persona con los pies en (sx, sy). Devuelve sus partes móviles.

        espaldas: se ve desde atrás (mira hacia el fondo: al médico, al mostrador...).
        espera: minutos que lleva esperando; si se indica, se muestra un relojito sobre la cabeza.
        """
        k = self.th * ESCALA_PERSONA
        partes = {"k": k, "piernas": [], "brazos": [], "sentado": sentado}
        pantalon = "#3A4150" if not bata else "#56657A"
        manga = _oscurecer(camisa, 0.86)
        self.create_oval(sx - 0.36 * k, sy - 0.12 * k, sx + 0.36 * k, sy + 0.12 * k, fill="#D9D3C9", outline="",
                         tags=tag)
        if sentado:
            cadera = sy - 0.5 * k
            for lado in (-1, 1) if not espaldas else ():          # piernas dobladas hacia el frente
                xc = sx + lado * 0.1 * k
                self.create_polygon(xc - 0.085 * k, cadera - 0.06 * k, xc + 0.085 * k, cadera - 0.06 * k,
                                    xc + 0.07 * k - 0.1 * k, sy - 0.06 * k, xc - 0.07 * k - 0.1 * k, sy - 0.06 * k,
                                    fill=pantalon, outline="", tags=tag)
                self.create_oval(xc - 0.2 * k, sy - 0.11 * k, xc - 0.01 * k, sy + 0.01 * k, fill="#2A2E36",
                                 outline="", tags=tag)
            arriba = cadera - 0.78 * k
            abajo = cadera + 0.04 * k
        else:
            for lado in (-1, 1):
                pierna, zapato = self._coords_pierna(sx, sy, k, lado, 0)
                partes["piernas"].append((self.create_polygon(pierna, fill=pantalon, outline="", tags=tag),
                                          self.create_oval(zapato, fill="#2A2E36", outline="", tags=tag)))
            cadera = sy - 0.9 * k
            arriba = cadera - 0.82 * k
            abajo = cadera + (0.32 * k if bata else 0.05 * k)      # la bata es más larga
        partes["hombro"], partes["mano"] = arriba + 0.1 * k, (cadera - 0.02 * k if sentado else cadera + 0.04 * k)

        # Brazos de atrás (se dibujan antes del torso para que queden "detrás")
        mano_x = 0.17 if sentado else 0.3
        for lado in (-1, 1):
            brazo, mano = self._coords_brazo(sx, sy, k, lado, 0, partes["hombro"] - sy + sy, partes["mano"], mano_x)
            partes["brazos"].append((self.create_polygon(brazo, fill=manga, outline="", tags=tag),
                                     self.create_oval(mano, fill=piel, outline="", tags=tag)))
        partes["mano_x"] = mano_x
        # Torso con hombros redondeados
        self.create_polygon(sx - 0.27 * k, arriba + 0.12 * k, sx - 0.2 * k, arriba, sx + 0.2 * k, arriba,
                            sx + 0.27 * k, arriba + 0.12 * k, sx + 0.24 * k, abajo, sx - 0.24 * k, abajo,
                            smooth=True, fill=camisa, outline="#C9CED6" if bata else "", tags=tag)
        sombra = "#E3E7ED" if bata else manga                      # lado derecho en sombra (luz desde la izquierda)
        self.create_polygon(sx + 0.09 * k, arriba + 0.02 * k, sx + 0.2 * k, arriba, sx + 0.27 * k, arriba + 0.12 * k,
                            sx + 0.24 * k, abajo, sx + 0.11 * k, abajo, smooth=True, fill=sombra, outline="", tags=tag)
        if bata and not espaldas:                                  # solapas de la bata
            self.create_line(sx, arriba + 0.05 * k, sx, abajo, fill="#D5DAE1", tags=tag)
            self.create_polygon(sx - 0.07 * k, arriba, sx + 0.07 * k, arriba, sx, arriba + 0.2 * k,
                                fill="#7FB2E5", outline="", tags=tag)
        # Cuello, cabeza y cabello (3 estilos)
        r = 0.2 * k
        hc = arriba - 0.24 * k
        self.create_rectangle(sx - 0.055 * k, arriba - 0.08 * k, sx + 0.055 * k, arriba + 0.03 * k, fill=piel,
                              outline="", tags=tag)
        tipo = estilo % 3
        if espaldas:                                               # de espaldas: solo se ve el cabello
            if tipo == 1:
                self.create_polygon(sx - r * 1.05, hc, sx + r * 1.05, hc, sx + r * 0.95, arriba + 0.2 * k,
                                    sx - r * 0.95, arriba + 0.2 * k, smooth=True, fill=pelo, outline="", tags=tag)
            self.create_oval(sx - r * 1.04, hc - r * 1.04, sx + r * 1.04, hc + r * 1.04, fill=pelo, outline="",
                             tags=tag)
            if tipo == 2:
                self.create_oval(sx - r * 0.42, hc - r * 1.5, sx + r * 0.42, hc - r * 0.7, fill=pelo, outline="",
                                 tags=tag)
        elif tipo == 1:                                            # melena a los costados (no bajo el mentón)
            for lado in (-1, 1):
                self.create_polygon(sx + lado * r * 0.6, hc - r * 0.6, sx + lado * r * 1.12, hc - r * 0.2,
                                    sx + lado * r * 1.12, arriba + 0.12 * k, sx + lado * r * 0.62, arriba + 0.1 * k,
                                    smooth=True, fill=pelo, outline="", tags=tag)
        if not espaldas:
            self.create_oval(sx - r, hc - r, sx + r, hc + r, fill=piel, outline="", tags=tag)
            self.create_arc(sx - r * 1.06, hc - r * 1.1, sx + r * 1.06, hc + r * 0.9, start=0, extent=180,
                            style="chord", fill=pelo, outline="", tags=tag)
            ojo = max(0.9, r * 0.13)
            for lado in (-1, 1):
                ox, oy = sx + lado * r * 0.38, hc + r * 0.2
                self.create_oval(ox - ojo, oy - ojo, ox + ojo, oy + ojo, fill="#2A2420", outline="", tags=tag)
            self.create_oval(sx - r * 0.9, hc + r * 0.35, sx - r * 0.55, hc + r * 0.6, fill=_oscurecer(piel, 0.93),
                             outline="", tags=tag)                  # mejilla en sombra suave
        if tipo == 2 and not espaldas:                             # moño
            self.create_oval(sx - r * 0.42, hc - r * 1.55, sx + r * 0.42, hc - r * 0.75, fill=pelo, outline="",
                             tags=tag)
        if gestos:                                                 # antebrazos al frente: escribir / teclear
            partes["gesto"] = []
            for lado in (-1, 1):
                partes["gesto"].append((self.create_polygon(0, 0, 0, 0, 0, 0, fill=manga, outline="", tags=tag,
                                                            state="hidden"),
                                        self.create_oval(0, 0, 0, 0, fill=piel, outline="", tags=tag,
                                                         state="hidden")))
            partes["pecho"] = (arriba, cadera)
        if espera is not None:                                     # relojito: minutos esperando
            cy = hc - r - 0.3 * k
            partes["globo"] = self.create_oval(sx - 0.27 * k, cy - 0.2 * k, sx + 0.27 * k, cy + 0.2 * k,
                                               fill=camisa, outline="white", width=1.5, tags=tag)
            partes["reloj"] = self.create_text(sx, cy, text=f"{espera:.0f}'", font=_f(0.2 * k + 3, "bold"),
                                               fill="white", tags=tag)
            partes["minuto"] = int(espera)
        if numero is not None:                                     # info al pasar el mouse
            self.tag_bind(tag, "<Enter>", lambda _e, n=numero: self._mostrar_info(n))
            self.tag_bind(tag, "<Leave>", lambda _e: self.delete("info"))
        partes["base"] = (sx, sy)
        return partes

    def _animar(self, persona, fase):
        """Mueve piernas y brazos según la fase del paso (0 = quieto)."""
        partes = persona["partes"]
        if partes["sentado"]:
            return
        sx, sy = persona["pantalla"]
        k = partes["k"]
        dy = sy - partes["base"][1]
        for lado, (pierna, zapato) in zip((-1, 1), partes["piernas"]):
            c_pierna, c_zapato = self._coords_pierna(sx, sy, k, lado, fase)
            self.coords(pierna, *c_pierna)
            self.coords(zapato, *c_zapato)
        for lado, (brazo, mano) in zip((-1, 1), partes["brazos"]):
            c_brazo, c_mano = self._coords_brazo(sx, sy, k, lado, fase, partes["hombro"] + dy, partes["mano"] + dy,
                                                 partes["mano_x"])
            self.coords(brazo, *c_brazo)
            self.coords(mano, *c_mano)

    def _mostrar_info(self, numero):
        """Globo con los datos del paciente bajo el mouse (reemplaza a los números flotantes)."""
        self.delete("info")
        x = next((p for p in self.resultado.pacientes if p.id == numero), None)
        persona = self._personas.get(numero)
        if x is None or persona is None:
            return
        textos = {"cola_adm": "En fila de admisión", "registro": "Registrándose", "sala": "Esperando médico",
                  "sala_larga": "Espera más que el umbral", "consulta": "En consulta", "salida": "Saliendo"}
        estado = persona["pose"][0]
        llegada = HORA_APERTURA + x.llegada
        lineas = [f"Paciente {numero}", textos[estado], f"Llegó {int(llegada // 60):02d}:{int(llegada % 60):02d}"]
        if self.t >= x.inicio_consulta:
            lineas.append(f"Esperó al médico {x.espera_consulta:.1f} min")
        sx, sy = persona["pantalla"]
        arriba = sy - persona["partes"]["k"] * 2.5
        texto = self.create_text(sx, arriba, text="\n".join(lineas), font=_f(12), fill=C["texto"], anchor="s",
                                 justify="center", tags="info", state="disabled")
        x0, y0, x1, y1 = self.bbox(texto)
        # "disabled": el globo no atrapa el mouse. Si lo atrapara y quedara encima del cursor, Tk diría
        # que el mouse salió del paciente, se borraría el globo, volvería a "entrar"... sin fin (CPU 100 %).
        fondo = rect_redondeado(self, x0 - 10, y0 - 7, x1 + 10, y1 + 7, 10, fill="white", outline=C["borde"],
                                tags="info", state="disabled")
        self.tag_lower(fondo, texto)
        self.tag_raise("info")

    def _persona_fija(self, x, y, camisa, piel, pelo, sentado, bata=False, estilo=0):
        """Personal (médicos y recepcionistas): no camina, pero mueve las manos cuando atiende."""
        sx, sy = self.iso(x, y)
        return self._figura(sx, sy, camisa, piel, pelo, sentado, "personal", bata=bata, estilo=estilo, gestos=True)

    def _gesticular(self, partes, ocupado, tipo, semilla):
        """Médico: escribe con la mano derecha. Recepcionista: teclea con las dos manos."""
        estado = "normal" if ocupado else "hidden"
        if partes.get("_ocupado") != ocupado:
            partes["_ocupado"] = ocupado
            for brazo, mano in partes["gesto"]:
                self.itemconfigure(brazo, state=estado)
                self.itemconfigure(mano, state=estado)
        if not ocupado:
            return
        sx, sy = partes["base"]
        k = partes["k"]
        arriba, cadera = partes["pecho"]
        reloj = time.perf_counter() * (7 if tipo == "recepcion" else 4) + semilla
        for lado, (brazo, mano) in zip((-1, 1), partes["gesto"]):
            if tipo == "recepcion":                                 # teclea: manos que suben y bajan alternadas
                dx, dy = 0.0, 0.05 * k * math.sin(reloj + (0 if lado < 0 else math.pi))
            elif lado > 0:                                          # escribe: pequeños círculos
                dx, dy = 0.05 * k * math.cos(reloj), 0.03 * k * math.sin(reloj * 2)
            else:
                dx, dy = 0.0, 0.0
            hx, hy = sx + lado * 0.24 * k, arriba + 0.16 * k
            mx, my = sx + lado * 0.13 * k + dx, cadera - 0.2 * k + dy
            g = 0.055 * k
            self.coords(brazo, hx - g, hy, hx + g, hy, mx + g, my, mx - g, my)
            self.coords(mano, mx - 0.065 * k, my - 0.05 * k, mx + 0.065 * k, my + 0.07 * k)

    def _asignar_asientos(self, asignados, grupo):
        """Cada paciente se queda en la misma silla mientras espera (la primera libre al llegar)."""
        ids = {x.id for x in grupo}
        for pid in [pid for pid in asignados if pid not in ids]:
            del asignados[pid]
        usados = set(asignados.values())
        libre = 0
        for x in grupo:
            if x.id not in asignados:
                while libre in usados:
                    libre += 1
                asignados[x.id] = libre
                usados.add(libre)

    def _destino(self, x, t):
        """(estado, destino, sentado, de_espaldas) del paciente x en el minuto t."""
        p = self.resultado.params
        if t < x.inicio_registro:                              # en la fila en zigzag, de pie
            d = self._d_fila[x.id]
            adelante = self._punto_fila(max(0.0, d - 0.3))
            punto = self._punto_fila(d)
            mira_al_fondo = (adelante[0] - punto[0]) + (adelante[1] - punto[1]) < 0
            return "cola_adm", punto, False, mira_al_fondo or d == 0
        if t < x.fin_registro:
            return "registro", (self.x_ventanilla[self.ventanilla_de[x.id]], 3.95), False, True
        if t < x.inicio_consulta:                              # espera al médico
            estado = "sala_larga" if t - x.fin_registro > p.umbral_espera else "sala"
            i = self._asiento_sala[x.id]
            if i < len(self.asientos):
                return estado, self.asientos[i], True, True
            extra = i - len(self.asientos)                      # sala llena: de pie, al borde de la alfombra
            por_fila = self.sillas_por_fila + 1
            return estado, (14.0 + self.s + (extra % por_fila) * 0.95 + (extra // por_fila % 2) * 0.45,
                            15.55 + (extra // por_fila % 2) * 0.35), False, False
        if t < x.fin_consulta:
            return "consulta", (self.x_consultorio[self.medico_de[x.id]], 3.3), True, True
        return "salida", (self.W + 1.5, 12.4 + (x.id % 3 - 1) * 0.6), False, False

    def _punto_fila(self, d):
        """Punto a la distancia d de la cabeza de la fila (si la fila desborda, sigue hacia la entrada)."""
        for (x0, y0), (x1, y1) in zip(FILA_ZIGZAG, FILA_ZIGZAG[1:]):
            largo = math.hypot(x1 - x0, y1 - y0)
            if d <= largo:
                return (x0 + (x1 - x0) * d / largo, y0 + (y1 - y0) * d / largo)
            d -= largo
        x, y = FILA_ZIGZAG[-1]
        return (x, y + d)

    def _largo_fila(self):
        return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(FILA_ZIGZAG, FILA_ZIGZAG[1:]))

    def _tramo_fila(self, d0, d1):
        """Puntos para avanzar por la fila de la distancia d0 a d1 (doblando en cada vuelta)."""
        acumulado, vertices = 0.0, [0.0]
        for a, b in zip(FILA_ZIGZAG, FILA_ZIGZAG[1:]):
            acumulado += math.hypot(b[0] - a[0], b[1] - a[1])
            vertices.append(acumulado)
        bajando = d1 < d0
        medios = [v for v in vertices if min(d0, d1) < v < max(d0, d1)]
        medios.sort(reverse=bajando)
        return [FILA_ZIGZAG[vertices.index(v)] for v in medios] + [self._punto_fila(d1)]

    def _ruta_desde(self, etapa, punto):
        """Puntos para SALIR del lugar donde estaba (de la silla al pasillo, del consultorio por su puerta)."""
        x, y = punto
        if etapa == "cola_adm":
            return [SALIDA_FILA]                                # sale por la vuelta de arriba a la derecha
        if etapa == "registro":
            return [(max(6.6, x), 4.0), (self.x0 - 0.7, 6.6)]   # rodea la fila y va al pasillo
        if etapa == "sala":
            if punto in self.asientos:
                return [(x, y - 0.75), (self.x_pasillo, y - 0.75), (self.x_pasillo, 7.4)]
            return [(self.x_pasillo, y), (self.x_pasillo, 7.4)]
        if etapa == "consulta":
            return [(x, 4.9), (x, 6.2), (x, 7.0)]
        return []

    def _ruta_hacia(self, etapa, destino, desde):
        """Puntos para LLEGAR al destino sin atravesar paredes ni muebles (el último es el destino)."""
        x, y = destino
        if etapa == "cola_adm":                                 # entra por la cola de la fila
            d = self._d_fila_destino
            largo = self._largo_fila()
            return [ENTRADA_FILA] + self._tramo_fila(max(largo, d), d) if d <= largo else [ENTRADA_FILA, destino]
        if etapa == "registro":
            if desde[1] > 4.5:                                  # fila vacía: igual recorre el zigzag
                return [ENTRADA_FILA] + self._tramo_fila(self._largo_fila(), 0) + [SALIDA_FILA, destino]
            return [destino]
        if etapa == "sala":
            if destino in self.asientos:                        # por el pasillo de su fila
                return [(self.x_pasillo, 7.4), (self.x_pasillo, y - 0.75), (x, y - 0.75), destino]
            return [(self.x_pasillo, 7.4), (self.x_pasillo, y), destino]
        if etapa == "consulta":                                 # por la puerta del consultorio
            return [(x, 7.0), (x, 6.2), (x, 4.9), destino]
        if etapa == "salida":
            return [(self.W - 0.8, 7.0), (self.W - 0.6, 12.4), destino]
        return [destino]

    # ======================================================================= #
    #  Título, panel y controles
    # ======================================================================= #
    def _dibujar_titulo(self):
        x0, _, x1, _ = self.L["escena"]
        p = self.resultado.params
        x = x1                                               # botones primero: definen el espacio libre
        for texto, comando, tipo, ancho in (("Ver dashboard  ›", self.al_ver_dashboard, "principal", 160),
                                            ("⚙  Parámetros…", self.al_parametros, "secundario", 140),
                                            ("Otra jornada", self.al_otra_jornada, "secundario", 120)):
            if comando:
                BotonCanvas(self, (x - ancho, 24, x, 58), texto, comando, tipo=tipo, tamano=13)
                x -= ancho + 8
        libre = x - 8                                        # hasta aquí pueden llegar los textos

        titulo = self.create_text(x0 + 4, 32, anchor="w", text="Clínica Salud Integral", font=_f(22, "bold"),
                                  fill=C["texto"])
        x_sub = x0 + 4
        if self.escenario:                                   # píldora azul: este día va con un escenario
            texto = self.create_text(self.bbox(titulo)[2] + 24, 33, anchor="w", tags="pildora_esc",
                                     text=f"Escenario: {self.escenario}   ✕", font=_f(12, "bold"), fill=C["acento"])
            if self.bbox(texto)[2] + 10 > libre:             # no cabe junto al título: va en la 2.ª línea
                self.coords(texto, x0 + 14, 62)
                x_sub = self.bbox(texto)[2] + 22
            bx0, by0, bx1, by1 = self.bbox(texto)
            fondo = rect_redondeado(self, bx0 - 10, by0 - 4, bx1 + 10, by1 + 4, 10, fill=C["acento_suave"],
                                    outline="", tags="pildora_esc")
            self.tag_lower(fondo, texto)
            if self.al_quitar_escenario:                     # clic en la píldora = volver a los parámetros
                self.tag_bind("pildora_esc", "<Button-1>", lambda ev: self.al_quitar_escenario())
                self.tag_bind("pildora_esc", "<Enter>", lambda ev: self.configure(cursor="hand2"))
                self.tag_bind("pildora_esc", "<Leave>", lambda ev: self.configure(cursor=""))

        # Subtítulo: se acorta si no cabe antes de los botones (ventanas angostas)
        medicos = f"{p.n_medicos} médico" + ("s" if p.n_medicos != 1 else "")
        ventanillas = f"{p.n_ventanillas} ventanilla" + ("s" if p.n_ventanillas != 1 else "")
        consulta = [f"consulta al {p.factor_consulta:.0%}"] if p.factor_consulta != 1 else []
        por_hora = f"{60 / p.media_entre_llegadas:.1f} pacientes por hora"
        variantes = ([medicos, ventanillas] + consulta + [por_hora, f"jornada de {p.duracion:g} min"],
                     [medicos, ventanillas] + consulta + [por_hora],
                     [medicos, ventanillas] + consulta, [medicos] + consulta)
        y_sub = 62 if x_sub > x0 + 4 else 58
        sub = self.create_text(x_sub, y_sub, anchor="w", font=_f(12), fill=C["texto2"])
        for partes in variantes:
            self.itemconfigure(sub, text="  ·  ".join(partes))
            if self.bbox(sub)[2] <= libre:
                break

    def _vidrio(self, caja, radio=18):
        """Panel de vidrio esmerilado: escena recortada + desenfoque + blanco 75 % + sombra suave."""
        x0, y0, x1, y1 = [int(v) for v in caja]
        margen = 26
        ancho, alto = x1 - x0 + 2 * margen, y1 - y0 + 2 * margen
        recorte = self.imagen_vidrio.crop((x0 - margen, y0 - margen, x1 + margen, y1 + margen))
        borroso = recorte.filter(ImageFilter.GaussianBlur(14))
        vidrio = Image.blend(borroso, Image.new("RGB", (ancho, alto), (255, 255, 255)), 0.75).convert("RGBA")

        resultado = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
        mascara = Image.new("L", (ancho, alto), 0)
        ImageDraw.Draw(mascara).rounded_rectangle((margen, margen + 6, ancho - margen, alto - margen + 6), radio, fill=55)
        sombra = Image.new("RGBA", (ancho, alto), (20, 20, 40, 0))
        sombra.putalpha(mascara.filter(ImageFilter.GaussianBlur(12)))
        resultado = Image.alpha_composite(resultado, sombra)
        mascara = Image.new("L", (ancho, alto), 0)
        ImageDraw.Draw(mascara).rounded_rectangle((margen, margen, ancho - margen, alto - margen), radio, fill=255)
        vidrio.putalpha(mascara)
        resultado = Image.alpha_composite(resultado, vidrio)
        ImageDraw.Draw(resultado).rounded_rectangle((margen, margen, ancho - margen - 1, alto - margen - 1), radio,
                                                    outline=(255, 255, 255, 230), width=1)
        foto = ImageTk.PhotoImage(resultado)
        self._imagenes.append(foto)
        self.create_image(x0 - margen, y0 - margen, image=foto, anchor="nw")

    def mostrar_panel(self, visible):
        """Muestra u oculta el panel de vidrio de la izquierda (la escena gana el espacio)."""
        if visible != self.con_panel:
            self.con_panel = visible
            self._panel_cambiado_en = time.perf_counter()
            # Lo normal es que el cambio de tamaño (Configure) llegue antes y redibuje al instante;
            # esto es solo por si el tamaño no cambiara.
            self._pedir_redibujo(150)

    def _dibujar_leyenda(self):
        """Leyenda de colores en una sola fila, bajo el título (cuando no hay panel izquierdo)."""
        x = self.L["escena"][0] + 4
        y = 84
        self.create_text(x, y, anchor="w", text="COLOR DE LA ROPA", font=_f(10, "bold"), fill=C["texto3"])
        x += 128
        for estado, texto in (("cola_adm", "En fila"), ("registro", "Registrándose"), ("sala", "Esperando médico"),
                              ("sala_larga", "Espera > umbral"), ("consulta", "En consulta"), ("salida", "Saliendo")):
            self.create_oval(x, y - 5, x + 10, y + 5, fill=COLOR_ESTADO[estado], outline="")
            item = self.create_text(x + 15, y, anchor="w", text=texto, font=_f(11), fill=C["texto2"])
            x = self.bbox(item)[2] + 16
        self.create_text(x + 4, y, anchor="w", text="·  número = minutos esperando", font=_f(11), fill=C["texto3"])

    def _dibujar_panel(self):
        x0, y0, x1, y1 = self.L["panel"]
        self._vidrio(self.L["panel"])
        izq, der = x0 + 20, x1 - 20
        y = y0 + 26
        rect_redondeado(self, izq, y - 10, izq + 64, y + 10, 10, fill=C["rojo_suave"], outline="")
        self.create_oval(izq + 9, y - 3, izq + 15, y + 3, fill=C["rojo"], outline="")
        self.create_text(izq + 22, y, anchor="w", text="EN VIVO", font=_f(10, "bold"), fill=C["rojo"])
        self.create_text(der, y, anchor="e", font=_f(11), fill=C["texto2"], text=f"Semilla {self.resultado.semilla}")
        y += 46
        self.panel_reloj = self.create_text(izq, y, anchor="w", text="08:00", font=_f(40, "bold"), fill=C["texto"])
        y += 36
        self.panel_minuto = self.create_text(izq, y, anchor="w", text="", font=_f(12), fill=C["texto2"])
        y += 18
        self.create_line(izq, y, der, y, fill=C["control"], width=5, capstyle="round")
        self.panel_avance = self.create_line(izq, y, izq, y, fill=C["acento"], width=5, capstyle="round")
        self.panel_avance_x = (izq, der, y)
        y += 20
        self.panel_estado = self.create_text(izq, y, anchor="w", text="", font=_f(12, "bold"), fill=C["verde"])
        y += 22

        def fila(etiqueta, y):
            self.create_text(izq, y, anchor="w", text=etiqueta, font=_f(13), fill=C["texto2"])
            return self.create_text(der, y, anchor="e", text="0", font=_f(14, "bold"), fill=C["texto"])

        def linea(y):
            self.create_line(izq, y, der, y, fill="#E2E3E8")

        linea(y)
        y += 22
        self.panel_valores = {}
        for clave, texto in (("llegados", "Llegados"), ("cola_adm", "En fila de admisión"),
                             ("sala", "En sala de espera"), ("consulta", "En consulta"),
                             ("atendidos", "Atendidos"), ("pendientes", "Pendientes al cierre")):
            self.panel_valores[clave] = fila(texto, y)
            y += 28
        linea(y - 6)
        y += 16
        for clave, texto in (("espera", "Espera prom. consulta"), ("utilizacion", "Utilización médicos"),
                             ("cola_max", "Cola máx. sala de espera")):
            self.panel_valores[clave] = fila(texto, y)
            y += 28

        y = max(y + 10, y1 - 132)
        linea(y)
        y += 20
        self.create_text(izq, y, anchor="w", text="COLOR DE LA ROPA", font=_f(10, "bold"), fill=C["texto3"])
        leyenda = (("cola_adm", "En fila"), ("registro", "Registrándose"), ("sala", "Esperando médico"),
                   ("sala_larga", "Espera > umbral"), ("consulta", "En consulta"), ("salida", "Saliendo"))
        for i, (estado, texto) in enumerate(leyenda):
            cx = izq + (i % 2) * 130
            cy = y + 22 + (i // 2) * 22
            self.create_oval(cx, cy - 5, cx + 10, cy + 5, fill=COLOR_ESTADO[estado], outline="")
            self.create_text(cx + 16, cy, anchor="w", text=texto, font=_f(11), fill=C["texto2"])

    def _dibujar_controles(self):
        x0, y0, x1, y1 = self.L["barra"]
        self._vidrio(self.L["barra"], radio=20)
        cy = (y0 + y1) / 2
        x = x0 + 16
        BotonCanvas(self, (x, cy - 18, x + 36, cy + 18), "↺", self.reiniciar, radio=18, tamano=16)
        x += 46
        self.boton_play = BotonCanvas(self, (x, cy - 21, x + 42, cy + 21), "▶", self.alternar, tipo="principal",
                                      radio=21, tamano=16)
        x += 56
        self.botones_velocidad = []
        for etiqueta, valor in VELOCIDADES:
            boton = BotonCanvas(self, (x, cy - 15, x + 42, cy + 15), etiqueta,
                                lambda v=valor: self.poner_velocidad(v), radio=8, tamano=12)
            self.botones_velocidad.append(boton)
            x += 46
        self.poner_velocidad(self.velocidad)
        self._actualizar_boton_play()

        p = self.resultado.params
        x += 14
        self.create_line(x, cy - 16, x, cy + 16, fill="#D5D7DD")
        x += 16
        for clave, etiqueta, valor in (("n_medicos", "Médicos", p.n_medicos), ("n_ventanillas", "Ventanillas", p.n_ventanillas)):
            self.create_text(x, cy, anchor="w", text=etiqueta, font=_f(12), fill=C["texto2"])
            x += 8 + (62 if clave == "n_medicos" else 80)
            if self.al_cambiar_recurso:
                BotonCanvas(self, (x, cy - 15, x + 30, cy + 15), "−",
                            lambda c=clave: self.al_cambiar_recurso(c, -1), radio=8, tamano=15)
                self.create_text(x + 44, cy, text=str(valor), font=_f(15, "bold"), fill=C["texto"])
                BotonCanvas(self, (x + 58, cy - 15, x + 88, cy + 15), "+",
                            lambda c=clave: self.al_cambiar_recurso(c, +1), radio=8, tamano=15)
            x += 104

    def _actualizar_boton_play(self):
        if hasattr(self, "boton_play"):
            self.boton_play.cambiar(texto="❚❚" if self.reproduciendo else "▶")

    # ======================================================================= #
    #  Animación
    # ======================================================================= #
    def _cuadro(self):
        ahora = time.perf_counter()
        dt = min(ahora - self._ultimo_cuadro, 0.1)
        self._ultimo_cuadro = ahora
        try:
            if self.resultado is not None and self.L is not None and self.winfo_ismapped():
                if self.reproduciendo:
                    self.t = min(self.t + dt * self.velocidad, self.fin_total)
                    self._dt = dt
                    if self.t >= self.fin_total:
                        self.reproduciendo = False
                        self._actualizar_boton_play()
                self._actualizar()
        finally:
            # finally: aunque un cuadro falle, el siguiente se programa igual (si no, la animación
            # se detendría para siempre). Si el cuadro tardó, se espera igual un mínimo: la ventana
            # siempre queda libre para atender clics.
            gastado = (time.perf_counter() - ahora) * 1000
            self.after(max(12, int(CUADROS_MS - gastado)), self._cuadro)

    def _actualizar(self):
        t = self.t
        res = self.resultado
        pacientes = res.pacientes
        cola_adm = sorted((x for x in pacientes if x.llegada <= t < x.inicio_registro), key=lambda x: x.llegada)
        sala = sorted((x for x in pacientes if x.fin_registro <= t < x.inicio_consulta), key=lambda x: x.fin_registro)
        self._d_fila_ahora = {x.id: i * ESPACIO_FILA for i, x in enumerate(cola_adm)}
        self._asignar_asientos(self._asiento_sala, sala)
        ocupadas = {"admision": set(), "consulta": set()}
        en_consultorio = {}
        reloj = time.perf_counter()
        dt, self._dt = self._dt, 0.0
        # Velocidad al caminar (baldosas por segundo real): sube con la velocidad de reproducción
        # para que el recorrido no se "coma" los minutos de espera.
        paso = (6.0 + 2.5 * self.velocidad) * dt

        visibles = []
        for x in pacientes:
            if t < x.llegada:
                continue
            if t >= x.fin_consulta:                             # ya atendido: visible hasta salir por la puerta
                if x.id not in self._mundo or (not self._rutas.get(x.id) and self._meta[x.id][0] == "salida"):
                    continue
            if x.id in self._d_fila_ahora:
                self._d_fila[x.id] = self._d_fila_ahora[x.id]
            estado, destino, sentado, espaldas = self._destino(x, t)
            etapa = "sala" if estado == "sala_larga" else estado
            if estado == "registro":
                ocupadas["admision"].add(self.ventanilla_de[x.id])
            elif estado == "consulta":
                ocupadas["consulta"].add(self.medico_de[x.id])
                en_consultorio[self.medico_de[x.id]] = x.id
            visibles.append(x.id)

            # --- Ruta: si cambió de destino, se arma el camino por puertas y pasillos
            mundo = self._mundo.get(x.id)
            if mundo is None:
                if t - x.llegada < 0.6:                         # recién llegado: entra por la puerta
                    self._d_fila_destino = self._d_fila.get(x.id, 0.0)
                    mundo = list(PUERTA_FUERA)
                    ruta = [PUERTA_DENTRO] + self._ruta_hacia(etapa, destino, PUERTA_DENTRO)
                else:                                           # (al saltar en el tiempo) aparece en su lugar
                    mundo, ruta = list(destino), []
                self._mundo[x.id], self._rutas[x.id] = mundo, ruta
            elif self._meta[x.id] != (etapa, destino):
                anterior, punto = self._meta[x.id]
                # Si aún no llegaba, termina el tramo que estaba haciendo (así nunca corta por una pared)
                pendiente = self._rutas[x.id]
                if anterior == etapa == "cola_adm":             # avanza en la fila, siguiendo el zigzag
                    d_antes = self._d_fila_meta.get(x.id, self._d_fila[x.id])
                    self._rutas[x.id] = pendiente + self._tramo_fila(d_antes, self._d_fila[x.id])
                else:
                    base = pendiente + self._ruta_desde(anterior, punto)
                    desde = base[-1] if base else mundo
                    self._d_fila_destino = self._d_fila.get(x.id, 0.0)
                    self._rutas[x.id] = base + self._ruta_hacia(etapa, destino, desde)
            self._meta[x.id] = (etapa, destino)
            if etapa == "cola_adm":
                self._d_fila_meta[x.id] = self._d_fila[x.id]

            # --- Avanzar por la ruta a velocidad constante
            ruta = self._rutas[x.id]
            avance = paso
            while avance > 0 and ruta:
                ox, oy = ruta[0]
                dx, dy = ox - mundo[0], oy - mundo[1]
                d = math.hypot(dx, dy)
                if d <= avance:
                    mundo[0], mundo[1] = ox, oy
                    ruta.pop(0)
                    avance -= d
                else:
                    mundo[0] += dx / d * avance
                    mundo[1] += dy / d * avance
                    avance = 0
            caminando = bool(ruta)
            if caminando:                                       # de espaldas si camina hacia el fondo
                espaldas = (ruta[0][0] - mundo[0]) + (ruta[0][1] - mundo[1]) < 0

            sx, sy = self.iso(*mundo)
            fase = math.sin(reloj * 10 + x.id) if caminando else 0.0
            if caminando:                                       # pequeño rebote al dar cada paso
                sy -= abs(fase) * self.th * 0.08

            esperando = estado in ("cola_adm", "sala", "sala_larga") and not caminando
            espera = (t - (x.llegada if estado == "cola_adm" else x.fin_registro)) if esperando else None
            persona = self._personas.get(x.id)
            pose = (estado, sentado and not caminando, espaldas, esperando)
            if persona is None or persona["pose"] != pose:      # cambió de estado o postura: se redibuja
                if persona is not None:
                    self.delete(persona["tag"])
                tag = f"p{x.id}"
                partes = self._figura(sx, sy, COLOR_ESTADO[estado], PIELES[x.id % 4], PELOS[x.id % 5],
                                      sentado=pose[1], tag=tag, numero=x.id, estilo=x.id, espaldas=espaldas,
                                      espera=espera)
                persona = {"tag": tag, "pose": pose, "pantalla": (sx, sy), "profundidad": 0, "partes": partes,
                           "fase": 0.0}
                self._personas[x.id] = persona
            else:                                               # mismo estado: solo se desplaza
                px, py = persona["pantalla"]
                self.move(persona["tag"], sx - px, sy - py)
                persona["pantalla"] = (sx, sy)
            if fase or persona["fase"]:                         # piernas y brazos al caminar
                self._animar(persona, fase)
                persona["fase"] = fase
            partes = persona["partes"]
            if espera is not None and "reloj" in partes and int(espera) != partes["minuto"]:
                partes["minuto"] = int(espera)
                self.itemconfigure(partes["reloj"], text=f"{int(espera)}'")
            persona["profundidad"] = mundo[0] + mundo[1]

        visibles_set = set(visibles)
        for pid in [pid for pid in self._personas if pid not in visibles_set]:
            self.delete(self._personas.pop(pid)["tag"])
            for estado in (self._mundo, self._rutas, self._meta, self._d_fila, self._d_fila_meta):
                estado.pop(pid, None)
        # Orden del pintor: los más cercanos encima. Luego, cada pantalla o muro (vectorial) se pone
        # encima de todos y se vuelve a subir a quien está DELANTE de él y lo toca en la pantalla.
        orden = sorted(visibles, key=lambda i: self._personas[i]["profundidad"])
        for pid in orden:
            self.tag_raise(self._personas[pid]["tag"])
        for tag, delante in self._oclusores:
            x0, y0, x1, y1 = self._caja_oclusor[tag]
            self.tag_raise(tag)
            for pid in orden:
                persona = self._personas[pid]
                sx, sy = persona["pantalla"]
                k = persona["partes"]["k"]
                if sx + 0.4 * k > x0 and sx - 0.4 * k < x1 and sy > y0 and sy - 2.7 * k < y1 \
                        and delante(*self._mundo[pid]):
                    self.tag_raise(persona["tag"])
        self.tag_raise("info")
        self._actualizar_pantallas(en_consultorio)

        for luces, ocupados in ((self.luces_ventanilla, ocupadas["admision"]), (self.luces_consultorio, ocupadas["consulta"])):
            for k, luz in enumerate(luces):
                self.itemconfigure(luz, fill=C["rojo"] if k in ocupados else C["verde"])
        for tipo, lista, ocupados in (("medico", self.gesto_medicos, ocupadas["consulta"]),
                                      ("recepcion", self.gesto_recepcion, ocupadas["admision"])):
            for k, partes in enumerate(lista):
                self._gesticular(partes, k in ocupados, tipo, k * 1.7)

        hasta = bisect_right(self._minutos_serie, t)
        self.cola_max = self._cola_max_hasta[hasta - 1] if hasta else 0
        self._actualizar_panel(t, res.params, pacientes, len(cola_adm), len(sala), len(ocupadas["consulta"]))

    def _actualizar_panel(self, t, p, pacientes, en_cola_adm, en_sala, en_consulta):
        # Al pedir el panel, con_panel cambia al instante pero el panel se dibuja un poco después
        # (al redimensionar): hasta entonces no hay reloj ni textos que actualizar.
        if not self.con_panel or not getattr(self, "_panel_dibujado", False):
            return
        duracion = p.duracion
        reloj = HORA_APERTURA + t
        self.itemconfigure(self.panel_reloj, text=f"{int(reloj // 60) % 24:02d}:{int(reloj % 60):02d}")
        self.itemconfigure(self.panel_minuto, text=f"Minuto {t:.0f} de {duracion:g}")
        izq, der, y = self.panel_avance_x
        fraccion = min(t / duracion, 1.0)
        self.coords(self.panel_avance, izq, y, izq + (der - izq) * fraccion, y)
        if t < duracion:
            self.itemconfigure(self.panel_estado, text="●  Abierto · llegan pacientes", fill=C["verde"])
            self.itemconfigure(self.panel_avance, fill=C["acento"])
        elif t < self.resultado.fin_simulacion:
            self.itemconfigure(self.panel_estado, text="●  Cerrado · terminando consultas", fill=C["naranja"])
            self.itemconfigure(self.panel_avance, fill=C["naranja"])
        else:
            self.itemconfigure(self.panel_estado, text="✓  Jornada terminada", fill=C["texto2"])

        dentro = min(t, duracion)
        empezaron = [x.espera_consulta for x in pacientes if x.inicio_consulta <= t]
        espera = sum(empezaron) / len(empezaron) if empezaron else 0.0
        trabajo = sum(max(0.0, min(x.fin_consulta, dentro) - min(x.inicio_consulta, dentro)) for x in pacientes)
        utilizacion = trabajo / (p.n_medicos * dentro) if dentro > 0 else 0.0
        valores = {
            "llegados": (str(sum(1 for x in pacientes if x.llegada <= t)), C["texto"]),
            "cola_adm": (str(en_cola_adm), C["texto"]),
            "sala": (str(en_sala), C["naranja"] if en_sala >= 3 else C["texto"]),
            "consulta": (f"{en_consulta} de {p.n_medicos}", C["texto"]),
            "atendidos": (str(sum(1 for x in pacientes if x.fin_consulta <= min(t, duracion))), C["verde"]),
            "pendientes": ((str(sum(1 for x in pacientes if x.fin_consulta > duracion)) if t >= duracion else "—"),
                           C["naranja"] if t >= duracion else C["texto3"]),
            "espera": (f"{espera:.1f} min", C["rojo"] if espera > p.umbral_espera else
                       (C["naranja"] if espera > p.umbral_espera / 2 else C["texto"])),
            "utilizacion": (f"{utilizacion:.0%}", C["texto"]),
            "cola_max": (str(self.cola_max), C["texto"]),
        }
        for clave, (texto, color) in valores.items():
            self.itemconfigure(self.panel_valores[clave], text=texto, fill=color)
