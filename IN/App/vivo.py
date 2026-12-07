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

from PIL import Image, ImageDraw, ImageFilter, ImageTk

from estilo import C, fuente

HORA_APERTURA = 8 * 60          # la jornada empieza a las 08:00
VELOCIDADES = (("x1", 1), ("x5", 5), ("x10", 10), ("x30", 30))     # minutos simulados por segundo
CUADROS_MS = 33                 # ~30 cuadros por segundo
ESCALA_PIL = 2                  # la escena se pinta al doble y se reduce (bordes suaves)

# Mundo (en baldosas). x crece hacia abajo-derecha, y hacia abajo-izquierda, z hacia arriba.
W, D, ALTO_PARED = 28, 16, 3.0
ENTRADA = (0.4, 13.0)
SILLAS_POR_FILA, FILAS_SILLAS = 7, 4

COLOR_ESTADO = {"cola_adm": C["celeste"], "registro": C["acento"], "sala": C["naranja"],
                "sala_larga": C["rojo"], "consulta": C["verde"], "salida": "#8E8E93"}
PIELES = ("#F2C9A8", "#DDA67E", "#B67E58", "#8C5B3D")
PELOS = ("#2B2B2B", "#5A3825", "#9C5B2E", "#1C1C1C", "#C9A26B")


def _rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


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
                 al_cambiar_recurso=None):
        super().__init__(master, highlightthickness=0, bd=0, bg=C["fondo"])
        self.al_ver_dashboard = al_ver_dashboard
        self.al_otra_jornada = al_otra_jornada
        self.al_parametros = al_parametros
        self.al_cambiar_recurso = al_cambiar_recurso
        self.con_panel = True            # panel de vidrio a la izquierda (se oculta si hay dashboard en vivo)
        self.resultado = None
        self.t = 0.0
        self.reproduciendo = False
        self.velocidad = 10
        self.cola_max = 0
        self._imagenes = []              # Tkinter borra las imágenes si nadie guarda una referencia
        self._personas = {}              # id paciente -> {"tag", "estado", "pantalla"}
        self._mundo = {}                 # id paciente -> [x, y] actual en baldosas
        self._ultimo_cuadro = time.perf_counter()
        self._trabajo_redimensionar = None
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
        self.t = 0.0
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
        self._mundo.clear()

    # ======================================================================= #
    #  Geometría
    # ======================================================================= #
    def iso(self, x, y, z=0.0):
        """Mundo (baldosas) -> pantalla (píxeles). Proyección isométrica 2:1."""
        return (self.ox + (x - y) * self.tw / 2, self.oy + (x + y) * self.th / 2 - z * self.zh)

    def _al_redimensionar(self, _evento):
        if self._trabajo_redimensionar:
            self.after_cancel(self._trabajo_redimensionar)
        self._trabajo_redimensionar = self.after(120, self._redibujar)

    def _calcular_posiciones(self, ancho, alto):
        panel = (16, 16, 296, alto - 16) if self.con_panel else None
        izquierda = panel[2] + 16 if panel else 16
        centro = (izquierda + ancho - 16) / 2
        barra = (centro - 340, alto - 16 - 60, centro + 340, alto - 16)
        escena = (izquierda, 78 if panel else 100, ancho - 16, barra[1] - 8)
        aw, ah = escena[2] - escena[0], escena[3] - escena[1]
        # Tamaño de baldosa para que todo el piso + paredes quepa en la escena.
        self.tw = min(aw * 2 / (W + D), ah / ((W + D) / 4 + ALTO_PARED * 0.575))
        self.th = self.tw / 2
        self.zh = self.th * 1.15
        alto_total = (W + D) * self.th / 2 + ALTO_PARED * self.zh
        self.ox = escena[0] + (aw - (W + D) * self.tw / 2) / 2 + D * self.tw / 2
        self.oy = escena[1] + (ah - alto_total) / 2 + ALTO_PARED * self.zh
        self.L = {"panel": panel, "barra": barra, "escena": escena}

        p = self.resultado.params
        # Ventanillas sobre el mostrador (x de 7.5 a 12.5) y consultorios (x de 9 a W, al fondo).
        self.x_ventanilla = [7.5 + (k + 0.5) * 5.0 / p.n_ventanillas for k in range(p.n_ventanillas)]
        ancho_sala = (W - 9.0) / p.n_medicos
        self.x_consultorio = [9.0 + (k + 0.5) * ancho_sala for k in range(p.n_medicos)]
        self.ancho_consultorio = ancho_sala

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

    def _texto_mundo(self, x, y, z, texto, tamano, color, peso="bold"):
        sx, sy = self.iso(x, y, z)
        return self.create_text(sx, sy, text=texto, font=_f(tamano, peso), fill=color)

    def _redibujar(self):
        ancho, alto = self.winfo_width(), self.winfo_height()
        if ancho < 400 or alto < 400 or self.resultado is None:
            return
        self.delete("all")
        self._imagenes.clear()
        self._personas.clear()
        self._mundo.clear()
        self._calcular_posiciones(ancho, alto)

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
        self.imagen_vidrio = piso.convert("RGB").resize((ancho, alto), Image.LANCZOS)   # reducir = bordes suaves
        foto = ImageTk.PhotoImage(self.imagen_vidrio)
        self._imagenes.append(foto)
        self.create_image(0, 0, image=foto, anchor="nw")

        self._dibujar_detalles()                                # textos, luces y personal (vectores)
        self._dibujar_titulo()
        if self.con_panel:
            self._dibujar_panel()
        else:
            self._dibujar_leyenda()
        self._dibujar_controles()
        self._actualizar()

    def _pintar_escena(self):
        """Todo lo que no se mueve, pintado en imágenes (piso, paredes, muebles, plantas)."""
        p = self.resultado.params
        h = ALTO_PARED
        ancho = self.ancho_consultorio

        # --- 1) Pisos por zona (capa del piso) --------------------------------- #
        self._poligono([(0, 0), (W, 0), (W, D), (0, D)], "#F5F2ED", "#DCD6CC")
        for i in range(2, W, 2):                                 # porcelanato de 2 x 2
            self._linea([(i, 5.6), (i, D)], "#EBE6DE", 1)
        for j in range(6, D, 2):
            self._linea([(0, j), (W, j)], "#EBE6DE", 1)
        for i in range(2, 9, 2):
            self._linea([(i, 0), (i, 5.6)], "#EBE6DE", 1)
        self._linea([(0, 2), (9, 2)], "#EBE6DE", 1)
        self._linea([(0, 4), (9, 4)], "#EBE6DE", 1)

        self._poligono([(9, 0), (W, 0), (W, 5.6), (9, 5.6)], "#E8D5BA")   # consultorios: parquet
        fila = 0
        y = 0.0
        while y < 5.6:
            self._linea([(9, y), (W, y)], "#DCC5A5", 1)
            inicio = 9 + (fila * 1.15) % 2.3
            x = inicio
            while x < W:
                self._linea([(x, y), (x, min(5.6, y + 0.45))], "#DCC5A5", 1)
                x += 2.3
            y += 0.45
            fila += 1

        self._poligono([(13.5, 8.1), (22.4, 8.1), (22.4, 15.3), (13.5, 15.3)], "#E9D6B9")   # alfombra sala
        self._poligono([(13.8, 8.4), (22.1, 8.4), (22.1, 15.0), (13.8, 15.0)], "#F5E8D3")
        self._poligono([(1.0, 12.3), (7.8, 12.3), (7.8, 15.4), (1.0, 15.4)], "#E4EEFA")     # fila
        self._poligono([(0, 11.9), (1.8, 11.9), (1.8, 14.1), (0, 14.1)], "#8E9AA8")         # felpudo
        for k in range(1, 6):
            yy = 11.9 + k * 2.2 / 6
            self._linea([(0.1, yy), (1.7, yy)], "#7C8896", 1)
        self._poligono([(25.4, 10.8), (W, 10.8), (W, 14.0), (25.4, 14.0)], "#DDF2E3")     # salida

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

        # --- 3) Consultorios: de atrás hacia adelante para que se tapen bien --- #
        f = min(1.0, ancho / 4.75)                                # muebles más chicos si hay muchos médicos
        for k in range(p.n_medicos):
            xi = 9.0 + k * ancho
            xd = xi + ancho
            cx = self.x_consultorio[k]
            self._caja(xi - 0.09, 0, xi + 0.09, 5.6, 2.4, tope, filo, cara_x, sombra=60)   # tabique izquierdo
            self._ventana(cx - min(1.1, ancho * 0.24), cx + min(1.1, ancho * 0.24), 1.0, 1.95)
            # Vitrina / estante al fondo a la izquierda
            self._caja(xi + 0.25, 0.05, xi + 0.25 + 0.95 * f, 0.6, 1.75, "#F4F6F8", "#FFFFFF", "#DDE3EA",
                       sombra=110, borde="#D3D9E1")
            for zz in (0.6, 1.15):
                self._cara_y(0.6, xi + 0.3, xi + 0.2 + 0.95 * f, zz, zz + 0.03, "#C9D1DB")
            # Silla del médico
            self._caja(cx - 0.3, 0.42, cx + 0.3, 0.98, 0.45, "#5B6270", "#4A505C", "#3E434D", sombra=90)
            # Escritorio de madera con tablero claro y monitor
            media = min(1.15, ancho * 0.3)
            self._caja(cx - media, 1.3, cx + media, 2.05, 0.75, "#FAF7F2", "#C49A72", "#AD855F",
                       sombra=120, borde="#B08A66")
            self._caja(cx - 0.32, 1.45, cx + 0.12, 1.6, 0.36, "#3A3F4B", "#2C3039", "#22252C", z0=0.75)
            self._caja(cx - 0.12, 1.5, cx - 0.06, 1.62, 0.1, "#3A3F4B", "#2C3039", "#22252C", z0=0.75)
            self._caja(cx + 0.35, 1.5, cx + 0.75, 1.8, 0.02, "#FFFFFF", "#E5E5EA", "#D8D8DE", z0=0.75)  # hojas
            # Silla del paciente
            self._caja(cx - 0.33, 3.0, cx + 0.33, 3.62, 0.45, "#7FA7D9", "#5E87BC", "#4F76A8", sombra=90)
            # Camilla (si hay espacio)
            if ancho >= 4.0:
                b1 = xd - 0.4
                b0 = b1 - 0.85
                self._caja(b0, 0.55, b1, 2.75, 0.5, "#C2CBD5", "#AEB8C3", "#9AA5B1", sombra=110)
                self._caja(b0 + 0.02, 0.57, b1 - 0.02, 2.73, 0.16, "#BFE6E1", "#9FD3CC", "#8CC4BD", z0=0.5)
                self._caja(b0 + 0.12, 0.65, b1 - 0.12, 1.05, 0.1, "#FFFFFF", "#ECEFF2", "#E0E4E9", z0=0.66)
            elif ancho >= 2.6:
                self._planta(xd - 0.5, 0.6, tam=0.6, semilla=k)
        # Último tabique (borde derecho) y pared baja del frente, con su puerta
        self._caja(W - 0.09, 0, W + 0.09, 5.6, 2.4, tope, filo, cara_x, sombra=60)
        for k, cx in enumerate(self.x_consultorio):
            xi, xd = 9.0 + k * ancho, 9.0 + (k + 1) * ancho
            for a, b in ((xi + 0.09, cx - 0.8), (cx + 0.8, xd - 0.09)):
                if b > a:
                    self._caja(a, 5.5, b, 5.68, 0.42, tope, filo, cara_x)
            self._poligono([(cx - 0.8, 5.5), (cx + 0.8, 5.5), (cx + 0.8, 5.68), (cx - 0.8, 5.68)], "#D9C3A3")

        # --- 4) Admisión: mostrador con franja de color y silla de recepción --- #
        for x in self.x_ventanilla:
            self._caja(x - 0.28, 7.95, x + 0.28, 8.5, 0.45, "#5B6270", "#4A505C", "#3E434D", sombra=90)
        self._caja(7.3, 8.9, 12.7, 9.9, 1.0, "#FFFFFF", "#F7F9FC", "#E3E9F2", sombra=130, borde="#D5DDE8")
        self._cara_y(9.9, 7.3, 12.7, 0.72, 0.84, C["acento"])
        self._caja(7.2, 8.85, 12.8, 9.98, 0.06, "#FFFFFF", "#E9EEF5", "#DCE3EC", z0=1.0, borde="#D5DDE8")
        for x in self.x_ventanilla:
            self._caja(x - 0.2, 9.1, x + 0.2, 9.28, 0.35, "#3A3F4B", "#2C3039", "#22252C", z0=1.06)

        # --- 5) Fila con postes y cinta ---------------------------------------- #
        for y in (12.35, 15.35):
            self._linea([(x, y, 0.9) for x in (1.2, 3.4, 5.6, 7.8)], "#5B8DEF", max(1.0, self.th * 0.1))
            for x in (1.2, 3.4, 5.6, 7.8):
                self._sombra(x - 0.12, y - 0.12, x + 0.12, y + 0.12, 90)
                self._linea([(x, y, 0), (x, y, 1.0)], "#8E96A3", max(2.0, self.th * 0.12))
                tx, ty = self.iso(x, y, 1.0)
                self._ovalo(tx, ty, 2.5, 2.5, "#8E96A3")

        # --- 6) Sala de espera: sillas, mesita y dispensador de agua ----------- #
        self.asientos = []
        for fila in range(FILAS_SILLAS):
            for col in range(SILLAS_POR_FILA):
                x, y = 14.3 + col * 1.1, 9.0 + fila * 1.6
                self._caja(x - 0.35, y - 0.55, x + 0.35, y - 0.4, 0.95, "#E8A75A", "#D18E40", "#C07F35", sombra=70)
                self._caja(x - 0.35, y - 0.4, x + 0.35, y + 0.25, 0.45, "#F2B46A", "#D99A4E", "#C78A42", sombra=70)
                self.asientos.append((x, y))
        self._caja(21.75, 10.3, 22.45, 11.3, 0.5, "#D9B48E", "#C49A72", "#AD855F", sombra=100)      # mesita
        self._caja(21.85, 10.45, 22.25, 10.75, 0.04, "#5AC8FA", "#43AEDD", "#3A9BC6", z0=0.5)
        self._caja(21.9, 10.8, 22.3, 11.1, 0.04, "#FF9F0A", "#E08A00", "#C77A00", z0=0.5)
        self._caja(23.0, 8.7, 23.55, 9.25, 1.0, "#F4F6F8", "#E4E8ED", "#D2D8DF", sombra=110)        # dispensador
        tx, ty = self.iso(23.27, 8.97, 1.0)
        r = self.th * 0.32
        self._ovalo(tx, ty - r * 0.9, r, r * 1.1, "#9FD0F0", "#7FB8DE")

        # --- 7) Plantas -------------------------------------------------------- #
        for x, y, tam, alta in ((0.75, 0.75, 1.1, True), (8.35, 0.75, 1.0, False), (0.75, 10.9, 0.9, False),
                                (12.9, 15.2, 1.0, True), (23.4, 7.9, 1.0, False), (24.8, 15.2, 1.1, True)):
            self._planta(x, y, tam=tam, semilla=int(x * 7 + y), alta=alta)

    def _dibujar_detalles(self):
        """Lo que va encima de la imagen como vectores: textos nítidos, luces que cambian y el personal."""
        p = self.resultado.params
        th = self.th
        self._texto_mundo(4.0, 0, 2.68, "CLÍNICA SALUD INTEGRAL", th * 0.5, C["acento"])
        self._texto_mundo(0, 13.0, 2.65, "ENTRADA", th * 0.48, C["celeste"])
        self.luces_consultorio = []
        for k, cx in enumerate(self.x_consultorio):
            self._persona_fija(cx, 0.75, "#FFFFFF", PIELES[k % 4], PELOS[(k + 2) % 5], sentado=True, bata=True)
            self._texto_mundo(cx, 0, 2.62, f"Consultorio {k + 1}", th * 0.5, C["texto2"])
            sx, sy = self.iso(cx, 0, 2.22)
            r = max(3, th * 0.18)
            self.luces_consultorio.append(self.create_oval(sx - r, sy - r, sx + r, sy + r, fill=C["verde"], outline=""))
        self.luces_ventanilla = []
        for k, x in enumerate(self.x_ventanilla):
            self._persona_fija(x, 8.3, "#5B8DEF", PIELES[(k + 1) % 4], PELOS[k % 5], sentado=False)
            sx, sy = self.iso(x, 9.9, 0.55)
            r = max(3, th * 0.16)
            self.luces_ventanilla.append(self.create_oval(sx - r, sy - r, sx + r, sy + r, fill=C["verde"], outline=""))
        # El mostrador tapa las piernas de las recepcionistas: se vuelve a pintar su frente encima.
        def plano(puntos, relleno):
            pantalla = [self.iso(*q) for q in puntos]
            self.create_polygon([c for xy in pantalla for c in xy], fill=relleno, outline="")
        plano(((7.3, 9.9, 0), (12.7, 9.9, 0), (12.7, 9.9, 1.0), (7.3, 9.9, 1.0)), "#F7F9FC")
        plano(((7.3, 9.9, 0.72), (12.7, 9.9, 0.72), (12.7, 9.9, 0.84), (7.3, 9.9, 0.84)), C["acento"])
        plano(((7.2, 9.98, 1.0), (12.8, 9.98, 1.0), (12.8, 9.98, 1.06), (7.2, 9.98, 1.06)), "#E9EEF5")
        plano(((7.2, 8.85, 1.06), (12.8, 8.85, 1.06), (12.8, 9.98, 1.06), (7.2, 9.98, 1.06)), "#FFFFFF")
        for luz in self.luces_ventanilla:
            self.tag_raise(luz)
        self._texto_mundo(10.0, 9.4, 2.55, "ADMISIÓN", th * 0.58, C["acento"])
        self._texto_mundo(17.9, 8.1, 2.9, "SALA DE ESPERA", th * 0.55, C["naranja"])
        self._texto_mundo(26.7, 12.4, 0.05, "SALIDA  →", th * 0.6, C["verde"])

    # ======================================================================= #
    #  Personas
    # ======================================================================= #
    def _figura(self, sx, sy, camisa, piel, pelo, sentado, tag, bata=False, numero=None):
        """Dibuja una persona con la base (los pies) en (sx, sy). Todas las piezas llevan 'tag'."""
        u = self.th
        self.create_oval(sx - 0.42 * u, sy - 0.16 * u, sx + 0.42 * u, sy + 0.16 * u, fill="#D6D1C8", outline="", tags=tag)
        if sentado:
            cuerpo_arriba, cuerpo_abajo, cabeza = sy - 1.35 * u, sy - 0.45 * u, sy - 1.62 * u
        else:
            self.create_rectangle(sx - 0.2 * u, sy - 0.85 * u, sx - 0.02 * u, sy, fill="#3A3F4B", outline="", tags=tag)
            self.create_rectangle(sx + 0.02 * u, sy - 0.85 * u, sx + 0.2 * u, sy, fill="#3A3F4B", outline="", tags=tag)
            cuerpo_arriba, cuerpo_abajo, cabeza = sy - 1.75 * u, sy - 0.7 * u, sy - 2.02 * u
        self.create_oval(sx - 0.36 * u, cuerpo_arriba, sx + 0.36 * u, cuerpo_abajo, fill=camisa,
                         outline="#C9CED6" if bata else "", tags=tag)
        r = 0.3 * u
        self.create_oval(sx - r, cabeza - r, sx + r, cabeza + r, fill=piel, outline="", tags=tag)
        self.create_arc(sx - r, cabeza - r, sx + r, cabeza + r, start=0, extent=180, style="chord",
                        fill=pelo, outline="", tags=tag)
        if numero is not None:
            ancho = max(14, 0.5 * u * len(str(numero)) + 8)
            arriba = cabeza - r - 0.75 * u
            rect_redondeado(self, sx - ancho / 2, arriba, sx + ancho / 2, arriba + 0.62 * u + 4, 6,
                            fill="white", outline="", tags=tag)
            self.create_text(sx, arriba + 0.31 * u + 2, text=str(numero), font=_f(0.48 * u + 2, "bold"),
                             fill=camisa if camisa != "#FFFFFF" else C["texto"], tags=tag)

    def _persona_fija(self, x, y, camisa, piel, pelo, sentado, bata=False):
        sx, sy = self.iso(x, y)
        self._figura(sx, sy, camisa, piel, pelo, sentado, "personal", bata=bata)

    def _destino(self, x, t, puesto_adm, puesto_sala):
        """(estado, (x, y) destino en el mundo, sentado) del paciente x en el minuto t."""
        p = self.resultado.params
        if t < x.inicio_registro:
            i = puesto_adm[x.id]
            fila, col = divmod(i, 7)
            return "cola_adm", (7.1 - col * 0.9, 13.2 + fila * 1.0), False
        if t < x.fin_registro:
            return "registro", (self.x_ventanilla[self.ventanilla_de[x.id]], 10.6), False
        if t < x.inicio_consulta:
            estado = "sala_larga" if t - x.fin_registro > p.umbral_espera else "sala"
            i = puesto_sala[x.id]
            if i < len(self.asientos):
                return estado, self.asientos[i], True
            extra = i - len(self.asientos)
            return estado, (14.0 + (extra % 8) * 0.9, 15.6 + (extra // 8) * 0.8), False
        if t < x.fin_consulta:
            return "consulta", (self.x_consultorio[self.medico_de[x.id]], 3.3), True
        return "salida", (W + 1.5, 12.4 + (x.id % 3 - 1) * 0.6), False

    # ======================================================================= #
    #  Título, panel y controles
    # ======================================================================= #
    def _dibujar_titulo(self):
        x0, _, x1, _ = self.L["escena"]
        p = self.resultado.params
        self.create_text(x0 + 4, 32, anchor="w", text="Clínica Salud Integral", font=_f(22, "bold"), fill=C["texto"])
        self.create_text(x0 + 4, 58, anchor="w", font=_f(12), fill=C["texto2"],
                         text=f"{p.n_medicos} médicos  ·  {p.n_ventanillas} ventanilla(s)  ·  "
                              f"{60 / p.media_entre_llegadas:.1f} pacientes por hora  ·  jornada de {p.duracion:g} min")
        x = x1
        for texto, comando, tipo, ancho in (("Ver dashboard  ›", self.al_ver_dashboard, "principal", 160),
                                            ("⚙  Parámetros…", self.al_parametros, "secundario", 140),
                                            ("Otra jornada", self.al_otra_jornada, "secundario", 120)):
            if comando:
                BotonCanvas(self, (x - ancho, 24, x, 58), texto, comando, tipo=tipo, tamano=13)
                x -= ancho + 8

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
            self._redibujar()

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
        if self.resultado is not None and self.L is not None and self.winfo_ismapped():
            if self.reproduciendo:
                self.t = min(self.t + dt * self.velocidad, self.fin_total)
                if self.t >= self.fin_total:
                    self.reproduciendo = False
                    self._actualizar_boton_play()
            self._actualizar()
        # Si el cuadro tardó, se espera igual un mínimo: la ventana siempre queda libre para
        # atender clics (si no, un equipo lento se quedaría "pegado" dibujando).
        gastado = (time.perf_counter() - ahora) * 1000
        self.after(max(12, int(CUADROS_MS - gastado)), self._cuadro)

    def _actualizar(self):
        t = self.t
        res = self.resultado
        pacientes = res.pacientes
        cola_adm = sorted((x for x in pacientes if x.llegada <= t < x.inicio_registro), key=lambda x: x.llegada)
        sala = sorted((x for x in pacientes if x.fin_registro <= t < x.inicio_consulta), key=lambda x: x.fin_registro)
        puesto_adm = {x.id: i for i, x in enumerate(cola_adm)}
        puesto_sala = {x.id: i for i, x in enumerate(sala)}
        ocupadas = {"admision": set(), "consulta": set()}
        reloj = time.perf_counter()

        visibles = []
        for x in pacientes:
            if t < x.llegada or t >= x.fin_consulta + 6:
                continue
            estado, destino, sentado = self._destino(x, t, puesto_adm, puesto_sala)
            if estado == "registro":
                ocupadas["admision"].add(self.ventanilla_de[x.id])
            elif estado == "consulta":
                ocupadas["consulta"].add(self.medico_de[x.id])
            visibles.append(x.id)

            mundo = self._mundo.setdefault(x.id, list(ENTRADA))
            mundo[0] += (destino[0] - mundo[0]) * 0.16          # se acerca suavemente a su destino
            mundo[1] += (destino[1] - mundo[1]) * 0.16
            caminando = abs(destino[0] - mundo[0]) + abs(destino[1] - mundo[1]) > 0.08
            sx, sy = self.iso(*mundo)
            if caminando:                                       # pequeño rebote al caminar
                sy -= abs(math.sin(reloj * 12 + x.id)) * self.th * 0.18

            persona = self._personas.get(x.id)
            pose = (estado, sentado and not caminando)
            if persona is None or persona["pose"] != pose:      # cambió de estado: se redibuja
                if persona is not None:
                    self.delete(persona["tag"])
                tag = f"p{x.id}"
                self._figura(sx, sy, COLOR_ESTADO[estado], PIELES[x.id % 4], PELOS[x.id % 5],
                             sentado=pose[1], tag=tag, numero=x.id)
                self._personas[x.id] = {"tag": tag, "pose": pose, "pantalla": (sx, sy), "profundidad": 0}
            else:                                               # mismo estado: solo se desplaza
                px, py = persona["pantalla"]
                self.move(persona["tag"], sx - px, sy - py)
                persona["pantalla"] = (sx, sy)
            self._personas[x.id]["profundidad"] = mundo[0] + mundo[1]

        visibles_set = set(visibles)
        for pid in [pid for pid in self._personas if pid not in visibles_set]:
            self.delete(self._personas.pop(pid)["tag"])
            self._mundo.pop(pid, None)
        for pid in sorted(visibles, key=lambda i: self._personas[i]["profundidad"]):
            self.tag_raise(self._personas[pid]["tag"])          # los más cercanos, encima

        for luces, ocupados in ((self.luces_ventanilla, ocupadas["admision"]), (self.luces_consultorio, ocupadas["consulta"])):
            for k, luz in enumerate(luces):
                self.itemconfigure(luz, fill=C["rojo"] if k in ocupados else C["verde"])

        hasta = bisect_right(self._minutos_serie, t)
        self.cola_max = self._cola_max_hasta[hasta - 1] if hasta else 0
        self._actualizar_panel(t, res.params, pacientes, len(cola_adm), len(sala), len(ocupadas["consulta"]))

    def _actualizar_panel(self, t, p, pacientes, en_cola_adm, en_sala, en_consulta):
        if not self.con_panel:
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
