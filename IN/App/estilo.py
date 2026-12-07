"""
estilo.py
=========
Colores, fuentes y componentes visuales reutilizables de la app (estilo macOS).

Aquí NO hay lógica de simulación: solo "piezas de interfaz" que usa app.py.
Es como tener los componentes de UI en un paquete aparte en un proyecto Java.
"""

import tkinter as tk
from tkinter import ttk

import customtkinter as ctk


# --------------------------------------------------------------------------- #
#  Paleta (colores del sistema de Apple, modo claro)
# --------------------------------------------------------------------------- #
C = {
    "fondo": "#F5F5F7",          # fondo de la ventana
    "lateral": "#EEEEF1",        # barra lateral
    "tarjeta": "#FFFFFF",
    "borde": "#E3E3E8",
    "separador": "#EDEDF0",
    "texto": "#1D1D1F",          # texto principal
    "texto2": "#6E6E73",         # texto secundario
    "texto3": "#A1A1A6",         # texto terciario / pistas
    "acento": "#007AFF",
    "acento_hover": "#0066D6",
    "acento_suave": "#E6F0FF",
    "control": "#E8E8ED",        # fondo de botones secundarios
    "control_hover": "#DCDCE1",
    "verde": "#34C759", "verde_suave": "#E9F9EE",
    "naranja": "#FF9500", "naranja_suave": "#FFF4E3",
    "rojo": "#FF3B30", "rojo_suave": "#FFECEB",
    "celeste": "#32ADE6", "morado": "#AF52DE",
}

# Color de texto que contrasta sobre cada "suave"
SUAVE = {"verde": "verde_suave", "naranja": "naranja_suave", "rojo": "rojo_suave", "acento": "acento_suave"}


_FUENTES = {}


def fuente(tamano=13, peso="normal"):
    """Fuente del sistema (SF en Mac) con otro tamaño. Debe llamarse con la ventana ya creada.

    Se reutiliza la misma fuente para el mismo tamaño y peso: crear una CTkFont nueva cuesta
    ~10 ms, y la barra lateral cambia la de 6 botones en cada clic.
    """
    clave = (tamano, peso)
    if clave not in _FUENTES:
        _FUENTES[clave] = ctk.CTkFont(size=tamano, weight=peso)
    return _FUENTES[clave]


def color_por_nivel(valor, amarillo, rojo):
    """'verde', 'naranja' o 'rojo' según dos umbrales (mayor = peor)."""
    if valor >= rojo:
        return "rojo"
    return "naranja" if valor >= amarillo else "verde"


# --------------------------------------------------------------------------- #
#  Componentes
# --------------------------------------------------------------------------- #
class Tarjeta(ctk.CTkFrame):
    """Recuadro blanco con esquinas redondeadas y borde suave."""

    def __init__(self, master, **kwargs):
        opciones = dict(fg_color=C["tarjeta"], corner_radius=12, border_width=1, border_color=C["borde"])
        opciones.update(kwargs)
        super().__init__(master, **opciones)


class TarjetaIndicador(Tarjeta):
    """Indicador: punto de color + título, valor grande y una línea de detalle."""

    def __init__(self, master, titulo, compacta=False):
        super().__init__(master)
        self.columnconfigure(0, weight=1)
        margen, arriba, abajo = (12, 10, 10) if compacta else (16, 14, 14)
        fila = ctk.CTkFrame(self, fg_color="transparent")
        fila.grid(row=0, column=0, sticky="ew", padx=margen, pady=(arriba, 0))
        self.punto = ctk.CTkFrame(fila, width=8, height=8, corner_radius=4, fg_color=C["texto3"])
        self.punto.pack(side="left", padx=(0, 6 if compacta else 8))
        ctk.CTkLabel(fila, text=titulo, font=fuente(11 if compacta else 12), text_color=C["texto2"],
                     height=16 if compacta else 18).pack(side="left")
        self.valor = ctk.CTkLabel(self, text="—", font=fuente(20 if compacta else 26, "bold"), text_color=C["texto"],
                                  height=28 if compacta else 36)
        self.valor.grid(row=1, column=0, sticky="w", padx=margen)
        self.detalle = ctk.CTkLabel(self, text=" ", font=fuente(10 if compacta else 11), text_color=C["texto3"],
                                    height=14 if compacta else 16)
        self.detalle.grid(row=2, column=0, sticky="w", padx=margen, pady=(0, abajo))

    def mostrar(self, valor, color=None, detalle=""):
        """color: 'verde', 'naranja', 'rojo', 'acento', 'celeste' o None. Naranja y rojo tiñen el valor."""
        self.valor.configure(text=valor, text_color=C[color] if color in ("naranja", "rojo") else C["texto"])
        self.punto.configure(fg_color=C[color] if color else C["texto3"])
        self.detalle.configure(text=detalle or " ")


class FranjaIndicadores(Tarjeta):
    """Una sola tarjeta baja con varios indicadores en columnas separadas por una línea fina.

    columnas = [(clave, titulo), ...]; luego franja.mostrar(clave, valor, detalle, color).
    Ocupa menos alto que una fila de tarjetas sueltas (deja espacio a los gráficos).
    """

    def __init__(self, master, columnas):
        super().__init__(master)
        self.celdas = {}
        for i, (clave, titulo) in enumerate(columnas):
            self.grid_columnconfigure(2 * i, weight=1, uniform="celda")
            if i:
                ctk.CTkFrame(self, width=1, height=1, fg_color=C["borde"], corner_radius=0).grid(
                    row=0, column=2 * i - 1, sticky="ns", pady=12)
            celda = ctk.CTkFrame(self, fg_color="transparent", width=1, height=1)
            celda.grid(row=0, column=2 * i, sticky="nsew", padx=14, pady=(8, 9))
            ctk.CTkLabel(celda, text=titulo, font=fuente(11), text_color=C["texto2"], height=15,
                         anchor="w").pack(fill="x")
            valor = ctk.CTkLabel(celda, text="—", font=fuente(17, "bold"), text_color=C["texto"], height=24,
                                 anchor="w")
            valor.pack(fill="x")
            detalle = ctk.CTkLabel(celda, text=" ", font=fuente(10), text_color=C["texto3"], height=13, anchor="w")
            detalle.pack(fill="x")
            self.celdas[clave] = (celda, valor, detalle)

    def mostrar(self, clave, valor, detalle="", color=None):
        _celda, etiqueta, linea = self.celdas[clave]
        etiqueta.configure(text=valor, text_color=C[color] if color in ("naranja", "rojo") else C["texto"])
        linea.configure(text=detalle or " ")


class BotonAyuda(ctk.CTkButton):
    """Botón ⓘ que muestra u oculta una explicación corta (la ayuda no ocupa espacio hasta que se pide)."""

    def __init__(self, master, al_cambiar):
        super().__init__(master, text="ⓘ", width=22, height=22, corner_radius=11, font=fuente(13),
                         fg_color="transparent", hover_color=C["control"], text_color=C["texto3"],
                         command=self._alternar)
        self.abierta = False
        self.al_cambiar = al_cambiar

    def _alternar(self):
        self.abierta = not self.abierta
        self.configure(text_color=C["acento"] if self.abierta else C["texto3"])
        self.al_cambiar(self.abierta)


class TarjetaKPI(Tarjeta):
    """Indicador grande con su explicación escondida detrás de un ⓘ."""

    def __init__(self, master, titulo, ayuda):
        super().__init__(master)
        self.columnconfigure(0, weight=1)
        fila = ctk.CTkFrame(self, fg_color="transparent")
        fila.grid(row=0, column=0, sticky="ew", padx=(16, 8), pady=(9, 0))
        self.titulo = ctk.CTkLabel(fila, text=titulo, font=fuente(12), text_color=C["texto2"], height=20)
        self.titulo.pack(side="left")
        BotonAyuda(fila, self._mostrar_ayuda).pack(side="right")
        self.valor = ctk.CTkLabel(self, text="—", font=fuente(26, "bold"), text_color=C["texto"], height=34)
        self.valor.grid(row=1, column=0, sticky="w", padx=16)
        self.detalle = ctk.CTkLabel(self, text=" ", font=fuente(11), text_color=C["texto3"], height=16)
        self.detalle.grid(row=2, column=0, sticky="w", padx=16, pady=(0, 10))
        self.ayuda = ctk.CTkLabel(self, text=ayuda, font=fuente(11), text_color=C["texto2"], anchor="w",
                                  justify="left", fg_color=C["fondo"], corner_radius=8)
        self.bind("<Configure>", lambda ev: self.ayuda.configure(wraplength=max(120, ev.width - 44)))

    def _mostrar_ayuda(self, abierta):
        if abierta:
            self.ayuda.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 12), ipadx=4, ipady=4)
        else:
            self.ayuda.grid_remove()

    def mostrar(self, valor, color_valor=None, detalle="", color_detalle=None):
        self.valor.configure(text=valor, text_color=C[color_valor] if color_valor else C["texto"])
        self.detalle.configure(text=detalle or " ", text_color=C[color_detalle] if color_detalle else C["texto3"])


def estilo_segmentado():
    """Selector tipo píldora (estilo macOS): pista gris y la opción activa en blanco."""
    return dict(fg_color=C["control"], selected_color=C["tarjeta"], selected_hover_color=C["tarjeta"],
                unselected_color=C["control"], unselected_hover_color=C["control_hover"],
                text_color=C["texto"], corner_radius=8, border_width=3)


class Globo(ctk.CTkFrame):
    """Globo de información claro y compacto que flota sobre la ventana (hover de gráficos y chips).

    contenido = {"encabezado": "MÉDICO 1 · PACIENTE 27", "valor": "12:40 – 13:01",
                 "filas": [("Duración", "20 min"), ...], "nota": "texto al pie", "color": "#FF9500",
                 "color_nota": "naranja" | "rojo" | "verde"}
    Es hijo de la ventana principal y se ubica con place(): no lo recorta ninguna tarjeta.
    """

    NOTAS = {"naranja": ("naranja_suave", "#C93400"), "rojo": ("rojo_suave", "#D70015"),
             "verde": ("verde_suave", "#248A3D"), "acento": ("acento_suave", C["acento"])}

    def __init__(self, root):
        super().__init__(root, fg_color=C["tarjeta"], corner_radius=10, border_width=1,
                         border_color="#D1D1D6", bg_color=C["tarjeta"], width=1, height=1)
        self.root = root
        cuerpo = ctk.CTkFrame(self, fg_color="transparent", width=1, height=1)
        cuerpo.pack(fill="both", expand=True, padx=12, pady=(8, 9))
        arriba = ctk.CTkFrame(cuerpo, fg_color="transparent", width=1, height=1)
        arriba.pack(fill="x")
        self.punto = ctk.CTkLabel(arriba, text="●", font=fuente(9), width=10, height=14, text_color=C["acento"])
        self.punto.pack(side="left", padx=(0, 4))
        self.encabezado = ctk.CTkLabel(arriba, text="", font=fuente(10, "bold"), text_color=C["texto2"],
                                       height=14, anchor="w")
        self.encabezado.pack(side="left")
        self.valor = ctk.CTkLabel(cuerpo, text="", font=fuente(15, "bold"), text_color=C["texto"], height=22,
                                  anchor="w")
        self.valor.pack(fill="x")
        self.zona_filas = ctk.CTkFrame(cuerpo, fg_color="transparent", width=1, height=1)
        self.zona_filas.pack(fill="x")
        self.zona_filas.grid_columnconfigure(1, weight=1)
        self.nota = ctk.CTkLabel(cuerpo, text="", font=fuente(11, "bold"), height=22, corner_radius=6,
                                 anchor="w", justify="left", wraplength=210)
        self._ultimo = None
        self._dueno = None             # widget sobre el que debe estar el mouse (gráfico o chip)
        self._vigilando = False

    def mostrar(self, contenido, x_root, y_root, fondo=None, dueno=None):
        self._dueno = dueno
        clave = repr(sorted(contenido.items()))
        if clave != self._ultimo:
            self._ultimo = clave
            self.configure(bg_color=fondo or C["tarjeta"])
            self.punto.configure(text_color=contenido.get("color", C["acento"]))
            self.encabezado.configure(text=contenido.get("encabezado", ""))
            self.valor.configure(text=contenido.get("valor", ""))
            if contenido.get("valor"):
                self.valor.pack(fill="x", before=self.zona_filas)
            else:
                self.valor.pack_forget()
            for hijo in self.zona_filas.winfo_children():
                hijo.destroy()
            for i, (etiqueta, dato) in enumerate(contenido.get("filas", ())):
                ctk.CTkLabel(self.zona_filas, text=etiqueta, font=fuente(11), text_color=C["texto2"], height=16,
                             anchor="w").grid(row=i, column=0, sticky="w")
                ctk.CTkLabel(self.zona_filas, text=dato, font=fuente(11, "bold"), text_color=C["texto"], height=16,
                             anchor="e").grid(row=i, column=1, sticky="e", padx=(14, 0))
            if contenido.get("nota"):
                suave, letra = self.NOTAS.get(contenido.get("color_nota", "naranja"), self.NOTAS["naranja"])
                self.nota.configure(text=contenido["nota"], fg_color=C[suave], text_color=letra)
                self.nota.pack(fill="x", pady=(6, 0), ipadx=6)
            else:
                self.nota.pack_forget()
            self.update_idletasks()
        # Se abre hacia el lado donde hay espacio, siempre separado del cursor
        ancho, alto = self.winfo_reqwidth(), self.winfo_reqheight()
        x = x_root - self.root.winfo_rootx()
        y = y_root - self.root.winfo_rooty()
        x = x + 16 if x + 16 + ancho < self.root.winfo_width() - 8 else x - 16 - ancho
        y = y + 16 if y + 16 + alto < self.root.winfo_height() - 8 else y - 16 - alto
        self.place(x=max(4, x), y=max(4, y))
        self.lift()
        if not self._vigilando:
            self._vigilando = True
            self.after(120, self._vigilar)

    def _vigilar(self):
        """Si el mouse ya no está sobre el dueño, se oculta (un <Leave> perdido no lo deja pegado)."""
        if not self.winfo_ismapped():
            self._vigilando = False
            return
        dueno = self._dueno
        if dueno is not None:
            try:
                px, py = self.winfo_pointerxy()
                x0, y0 = dueno.winfo_rootx(), dueno.winfo_rooty()
                dentro = dueno.winfo_ismapped() and x0 <= px < x0 + dueno.winfo_width() and \
                    y0 <= py < y0 + dueno.winfo_height()
            except Exception:
                dentro = False
            if not dentro:
                self._vigilando = False
                self.ocultar()
                return
        self.after(120, self._vigilar)

    def ocultar(self):
        if self.winfo_ismapped():
            self.place_forget()


def con_globo(widget, globo, obtener_contenido, fondo=None):
    """Muestra el globo al pasar el mouse sobre un widget (p. ej. un chip de la barra superior)."""
    def entrar(_e):
        contenido = obtener_contenido()
        if contenido:
            # debajo del chip (no encima): si tapara el chip, "robaría" el mouse y quedaría pegado
            globo.mostrar(contenido, widget.winfo_rootx() - 16, widget.winfo_rooty() + widget.winfo_height() - 10,
                          fondo, dueno=widget)

    def salir(_e):
        # Pasar del fondo de la tarjeta a un texto suyo también genera <Leave>: solo se oculta
        # si el mouse de verdad salió del widget.
        px, py = widget.winfo_pointerxy()
        x0, y0 = widget.winfo_rootx(), widget.winfo_rooty()
        if not (x0 <= px < x0 + widget.winfo_width() and y0 <= py < y0 + widget.winfo_height()):
            globo.ocultar()

    def enlazar(w):                     # el widget y todo lo que tiene dentro (textos incluidos)
        w.bind("<Enter>", entrar, add="+")
        w.bind("<Leave>", salir, add="+")
        for hijo in w.winfo_children():
            if not isinstance(hijo, ctk.CTkCanvas):
                enlazar(hijo)

    enlazar(widget)


class Chip(ctk.CTkLabel):
    """Etiqueta pequeña con fondo redondeado (resumen del escenario)."""

    def __init__(self, master, texto="", color=None):
        super().__init__(master, text=texto, font=fuente(12), corner_radius=8, height=26,
                         fg_color=C["control"], text_color=C["texto2"])
        if color:
            self.colorear(color)

    def colorear(self, color):
        if color is None:
            self.configure(fg_color=C["control"], text_color=C["texto2"])
        else:
            self.configure(fg_color=C[SUAVE.get(color, "control")], text_color=C[color])


class Stepper(ctk.CTkFrame):
    """Control  Etiqueta  [ − ] valor [ + ]  para números enteros (médicos, ventanillas)."""

    def __init__(self, master, etiqueta, variable, minimo, maximo):
        super().__init__(master, fg_color="transparent")
        self.variable, self.minimo, self.maximo = variable, minimo, maximo
        ctk.CTkLabel(self, text=etiqueta, font=fuente(12), text_color=C["texto2"]).pack(side="left", padx=(0, 8))
        caja = ctk.CTkFrame(self, fg_color=C["control"], corner_radius=8)
        caja.pack(side="left")
        opciones = dict(width=28, height=28, corner_radius=7, fg_color="transparent",
                        hover_color=C["control_hover"], text_color=C["texto"], font=fuente(16))
        ctk.CTkButton(caja, text="−", command=lambda: self._sumar(-1), **opciones).pack(side="left", padx=2, pady=2)
        ctk.CTkLabel(caja, textvariable=variable, width=26, font=fuente(13, "bold"),
                     text_color=C["texto"]).pack(side="left")
        ctk.CTkButton(caja, text="+", command=lambda: self._sumar(1), **opciones).pack(side="left", padx=2, pady=2)

    def _sumar(self, delta):
        try:
            valor = int(float(self.variable.get()))
        except ValueError:
            valor = self.minimo
        self.variable.set(str(max(self.minimo, min(self.maximo, valor + delta))))


class FilaNavegable(ctk.CTkFrame):
    """Fila clicable estilo Configuración del Sistema: número, título, descripción y chevron."""

    def __init__(self, master, numero, titulo, descripcion, comando=None):
        super().__init__(master, fg_color="transparent", corner_radius=8)
        self.columnconfigure(1, weight=1)
        ctk.CTkLabel(self, text=numero, width=26, height=26, corner_radius=13, fg_color=C["acento_suave"],
                     text_color=C["acento"], font=fuente(12, "bold")).grid(row=0, column=0, rowspan=2, padx=(10, 12), pady=8)
        ctk.CTkLabel(self, text=titulo, font=fuente(13, "bold"), text_color=C["texto"], height=18,
                     anchor="w").grid(row=0, column=1, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(self, text=descripcion, font=fuente(12), text_color=C["texto2"], height=16,
                     anchor="w").grid(row=1, column=1, sticky="ew", pady=(0, 8))
        if comando:
            ctk.CTkLabel(self, text="›", font=fuente(20), text_color=C["texto3"]).grid(row=0, column=2, rowspan=2, padx=12)
            self._enlazar(self, comando)

    def _enlazar(self, widget, comando):
        # Se usa tk.Misc.bind (el bind "crudo" de Tkinter) en cada widget interno UNA sola vez.
        # El .bind() de CustomTkinter ya enlaza también sus piezas internas; combinarlo con el
        # recorrido de hijos registraba el clic dos veces (y abría dos ventanas).
        tk.Misc.bind(widget, "<Button-1>", lambda _e: comando(), add="+")
        tk.Misc.bind(widget, "<Enter>", lambda _e: self.configure(fg_color=C["fondo"]), add="+")
        tk.Misc.bind(widget, "<Leave>", lambda _e: self.configure(fg_color="transparent"), add="+")
        for hijo in widget.winfo_children():
            self._enlazar(hijo, comando)


def separador(master, **grid):
    linea = ctk.CTkFrame(master, height=1, fg_color=C["separador"], corner_radius=0)
    linea.grid(sticky="ew", **grid)
    return linea


def boton_principal(master, texto, comando):
    return ctk.CTkButton(master, text=texto, command=comando, height=34, corner_radius=8,
                         fg_color=C["acento"], hover_color=C["acento_hover"], font=fuente(13, "bold"))


def boton_secundario(master, texto, comando, **kwargs):
    return ctk.CTkButton(master, text=texto, command=comando, height=32, corner_radius=8,
                         fg_color=C["control"], hover_color=C["control_hover"], text_color=C["texto"],
                         font=fuente(13), **kwargs)


def titulo_seccion(master, texto):
    """Título pequeño y gris en mayúsculas, como los de macOS."""
    return ctk.CTkLabel(master, text=texto.upper(), font=fuente(11, "bold"), text_color=C["texto2"], anchor="w")


def estilo_tabla(root):
    """Estilo plano para ttk.Treeview (CustomTkinter no trae tablas)."""
    familia = fuente().cget("family")
    s = ttk.Style(root)
    s.theme_use("clam")
    s.layout("Clinica.Treeview", [("Clinica.Treeview.treearea", {"sticky": "nswe"})])
    s.configure("Clinica.Treeview", background=C["tarjeta"], fieldbackground=C["tarjeta"],
                foreground=C["texto"], rowheight=32, borderwidth=0, relief="flat", font=(familia, 12))
    s.map("Clinica.Treeview", background=[("selected", C["acento_suave"])], foreground=[("selected", C["texto"])])
    s.configure("Clinica.Treeview.Heading", background=C["fondo"], foreground=C["texto2"], relief="flat",
                borderwidth=0, font=(familia, 11, "bold"), padding=(8, 9))
    s.map("Clinica.Treeview.Heading", background=[("active", C["control"])])
    return "Clinica.Treeview"
