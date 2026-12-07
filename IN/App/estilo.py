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


def fuente(tamano=13, peso="normal"):
    """Fuente del sistema (SF en Mac) con otro tamaño. Debe llamarse con la ventana ya creada."""
    return ctk.CTkFont(size=tamano, weight=peso)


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
                foreground=C["texto"], rowheight=30, borderwidth=0, relief="flat", font=(familia, 12))
    s.map("Clinica.Treeview", background=[("selected", C["acento_suave"])], foreground=[("selected", C["texto"])])
    s.configure("Clinica.Treeview.Heading", background=C["tarjeta"], foreground=C["texto2"], relief="flat",
                borderwidth=0, font=(familia, 11, "bold"), padding=(6, 8))
    s.map("Clinica.Treeview.Heading", background=[("active", C["fondo"])])
    return "Clinica.Treeview"
