"""
app.py
======
Aplicación de escritorio del simulador de la Clínica Salud Integral S.A.C.
Tkinter + CustomTkinter, con estilo macOS. Pregunta gerencial: ¿cuántos médicos necesita la clínica?

Cómo está organizada la ventana:
  * Barra lateral: navegación entre secciones.
  * Barra superior: resumen del escenario, médicos / ventanillas (− +) y botón "Parámetros…".
  * Ventana modal "Parámetros": todos los parámetros agrupados (distribuciones, jornada, experimento).
  * Secciones: Inicio · Simulación en vivo · Una jornada · Monte Carlo · Escenarios · Validación.

Esta ventana solo DIBUJA y llama a las funciones que ya existen:
  parametros.py (datos) · modelo.py (SimPy) · montecarlo.py (repeticiones) · validacion.py (Excel)
Los colores y componentes visuales están en estilo.py.

Ejecutar:  python app.py      (versión anterior, solo texto:  python app_simple.py)
"""

import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

from parametros import Parametros, ConfigMonteCarlo, MIN_REPLICAS_TRABAJO
from modelo import ejecutar_simulacion, calcular_indicadores
from vivo import VistaEnVivo
from panel_vivo import PanelEnVivo
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import graficos
from estilo import (C, fuente, color_por_nivel, Tarjeta, TarjetaIndicador, Chip, Stepper, FilaNavegable,
                    separador, boton_principal, boton_secundario, titulo_seccion, estilo_tabla)


# --------------------------------------------------------------------------- #
#  Parámetros que se pueden cambiar
#  (sección, subtítulo, [(clave, texto, unidad, valor inicial = Excel, ayuda)])
# --------------------------------------------------------------------------- #
GRUPOS = (
    ("Jornada", "", (
        ("duracion", "Duración de la jornada", "min", "480",
         "Las llegadas se cortan aquí; los que ya entraron terminan."),
    )),
    ("Recursos", "Recursos SimPy con capacidad N", (
        ("n_ventanillas", "Ventanillas de admisión", "", "1", "Personas atendiendo el registro."),
        ("n_medicos", "Médicos", "", "2", "La decisión gerencial que se evalúa."),
    )),
    ("Llegadas", "Distribución exponencial", (
        ("media_entre_llegadas", "Media entre llegadas", "min", "12", "12 min = 5 pacientes por hora."),
    )),
    ("Registro en admisión", "Distribución uniforme", (
        ("registro_min", "Mínimo", "min", "3", "Registro más corto posible."),
        ("registro_max", "Máximo", "min", "7", "Registro más largo posible."),
    )),
    ("Consulta médica", "Distribución triangular", (
        ("consulta_min", "Mínimo", "min", "12", "Consulta más corta posible."),
        ("consulta_moda", "Moda", "min", "18", "Duración más frecuente."),
        ("consulta_max", "Máximo", "min", "25", "Consulta más larga posible."),
    )),
    ("Experimento", "Monte Carlo y escenarios", (
        ("umbral_espera", "Umbral de espera", "min", "20", "Se mide la probabilidad de superarlo."),
        ("n_replicas", "Jornadas Monte Carlo", "", "1000", f"El trabajo pide mínimo {MIN_REPLICAS_TRABAJO}."),
        ("semilla_base", "Semilla base", "", "456", "La jornada i usa la semilla base + i."),
        ("reduccion", "Escenario 3: consulta más corta", "%", "20", "Cuánto se acorta la consulta."),
    )),
)
CLAVES_EXPERIMENTO = ("n_replicas", "semilla_base", "reduccion")      # no forman parte de Parametros
VALORES_EXCEL = {clave: inicial for _, _, campos in GRUPOS for clave, _, _, inicial, _ in campos}

SECCIONES = (                  # (clave, nombre, ícono)
    ("vivo", "Simulación en vivo", "▶"),
    ("jornada", "Dashboard", "◷"),
    ("montecarlo", "Monte Carlo", "▦"),
    ("escenarios", "Escenarios", "⇄"),
    ("validacion", "Validación", "✓"),
    ("inicio", "Acerca del modelo", "ⓘ"),
)
PAGINA_INICIAL = "vivo"


# --------------------------------------------------------------------------- #
#  Lectura y validación de los valores (sin interfaz)
# --------------------------------------------------------------------------- #
def leer_parametros(valores):
    """valores: dict clave -> texto. Devuelve Parametros o lanza ValueError con un mensaje claro."""
    return Parametros.desde_dict({k: v for k, v in valores.items() if k not in CLAVES_EXPERIMENTO})


def leer_experimento(valores):
    """Devuelve (ConfigMonteCarlo, reduccion entre 0 y 1) o lanza ValueError."""
    try:
        n = int(float(valores["n_replicas"].replace(",", ".")))
        semilla = int(float(valores["semilla_base"].replace(",", ".")))
        reduccion = float(valores["reduccion"].replace(",", ".")) / 100
    except ValueError:
        raise ValueError("Jornadas, semilla y reducción deben ser números.") from None
    if not 0 < reduccion < 1:
        raise ValueError("La reducción de la consulta debe estar entre 1 y 99 %.")
    return ConfigMonteCarlo(n_replicas=n, semilla_base=semilla), reduccion


def minutos(valor):
    return f"{valor:.1f} min"


def porcentaje(valor):
    return f"{valor * 100:.1f} %"


class TareaEnSegundoPlano:
    """Corre una función pesada en otro hilo para que la ventana no se congele.

    Tkinter no es "thread-safe": el hilo de trabajo NUNCA toca la ventana. Deja sus
    avances y su resultado en una cola, y la ventana revisa esa cola cada 100 ms con
    after(). Es la misma idea que SwingWorker en Java.
    """

    def __init__(self, root, al_avanzar, al_terminar, al_fallar):
        self.root = root
        self.al_avanzar, self.al_terminar, self.al_fallar = al_avanzar, al_terminar, al_fallar
        self.cola = queue.Queue()

    def iniciar(self, funcion):
        """funcion(progreso) -> resultado. progreso(hechas, total) se puede llamar desde el hilo."""
        def trabajo():
            try:
                resultado = funcion(lambda hechas, total: self.cola.put(("avance", hechas, total)))
                self.cola.put(("fin", resultado))
            except Exception as error:                    # el error se muestra en la ventana
                self.cola.put(("error", error))

        threading.Thread(target=trabajo, daemon=True).start()
        self.root.after(100, self._revisar)

    def _revisar(self):
        ultimo_avance = None
        try:
            while True:
                mensaje = self.cola.get_nowait()
                if mensaje[0] == "avance":
                    ultimo_avance = mensaje
                elif mensaje[0] == "fin":
                    self.al_terminar(mensaje[1])
                    return
                else:
                    self.al_fallar(mensaje[1])
                    return
        except queue.Empty:
            pass
        if ultimo_avance is not None:
            self.al_avanzar(ultimo_avance[1], ultimo_avance[2])
        self.root.after(100, self._revisar)


# --------------------------------------------------------------------------- #
#  Ventana modal de parámetros
# --------------------------------------------------------------------------- #
class VentanaParametros(ctk.CTkToplevel):
    """Modal con todos los parámetros. Se edita una copia; solo 'Aplicar' cambia los valores reales."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Parámetros de la simulación")
        self.geometry("560x720")
        self.minsize(520, 560)
        self.configure(fg_color=C["fondo"])
        self.transient(app.root)
        self.copia = {k: tk.StringVar(value=v.get()) for k, v in app.valores.items()}

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(cabecera, text="Parámetros", font=fuente(20, "bold"), text_color=C["texto"]).pack(anchor="w")
        ctk.CTkLabel(cabecera, text="Los valores iniciales son los del Excel con YASAI.", font=fuente(12),
                     text_color=C["texto2"]).pack(anchor="w")

        lista = ctk.CTkScrollableFrame(self, fg_color="transparent")
        lista.pack(fill="both", expand=True, padx=12)
        for titulo, subtitulo, campos in GRUPOS:
            encabezado = ctk.CTkFrame(lista, fg_color="transparent")
            encabezado.pack(fill="x", padx=12, pady=(14, 6))
            titulo_seccion(encabezado, titulo).pack(side="left")
            if subtitulo:
                ctk.CTkLabel(encabezado, text=f"  ·  {subtitulo}", font=fuente(11), text_color=C["texto3"]).pack(side="left")
            tarjeta = Tarjeta(lista)
            tarjeta.pack(fill="x", padx=12)
            tarjeta.columnconfigure(0, weight=1)
            for i, (clave, texto, unidad, _, ayuda) in enumerate(campos):
                if i:
                    separador(tarjeta, row=2 * i - 1, column=0, columnspan=3, padx=(16, 0))
                fila = 2 * i
                textos = ctk.CTkFrame(tarjeta, fg_color="transparent")
                textos.grid(row=fila, column=0, sticky="w", padx=16, pady=8)
                ctk.CTkLabel(textos, text=texto, font=fuente(13), text_color=C["texto"], height=18).pack(anchor="w")
                ctk.CTkLabel(textos, text=ayuda, font=fuente(11), text_color=C["texto3"], height=14).pack(anchor="w")
                entrada = ctk.CTkEntry(tarjeta, textvariable=self.copia[clave], width=84, height=28, justify="right",
                                       corner_radius=7, border_width=1, border_color=C["borde"],
                                       fg_color=C["fondo"], text_color=C["texto"], font=fuente(13))
                entrada.grid(row=fila, column=1, padx=(0, 6))
                ctk.CTkLabel(tarjeta, text=unidad, width=30, font=fuente(12), text_color=C["texto2"],
                             anchor="w").grid(row=fila, column=2, padx=(0, 12))

        self.error = ctk.CTkLabel(self, text="", font=fuente(12), text_color=C["rojo"], wraplength=500)
        self.error.pack(fill="x", padx=24, pady=(8, 0))
        pie = ctk.CTkFrame(self, fg_color="transparent")
        pie.pack(fill="x", padx=24, pady=(6, 18))
        ctk.CTkButton(pie, text="Restaurar valores del Excel", command=self._restaurar, fg_color="transparent",
                      hover_color=C["control"], text_color=C["acento"], font=fuente(13), width=10).pack(side="left")
        boton_principal(pie, "Aplicar", self._aplicar).pack(side="right")
        boton_secundario(pie, "Cancelar", self.destroy).pack(side="right", padx=8)

        self.bind("<Return>", lambda _e: self._aplicar())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(150, self._hacer_modal)

    def _hacer_modal(self):
        try:
            self.grab_set()             # bloquea la ventana principal mientras el modal está abierto
            self.focus_force()
        except tk.TclError:
            pass

    def _restaurar(self):
        for clave, valor in VALORES_EXCEL.items():
            self.copia[clave].set(valor)
        self.error.configure(text="")

    def _aplicar(self):
        valores = {k: v.get() for k, v in self.copia.items()}
        try:
            leer_parametros(valores)
            leer_experimento(valores)
        except ValueError as error:
            self.error.configure(text=str(error))
            return
        for clave, valor in valores.items():
            self.app.valores[clave].set(valor)
        self.app.mostrar_estado("Parámetros aplicados.")
        self.destroy()


# --------------------------------------------------------------------------- #
#  Ventana principal
# --------------------------------------------------------------------------- #
class AppClinica:

    def __init__(self, root):
        self.root = root
        self.valores = {clave: tk.StringVar(value=v) for clave, v in VALORES_EXCEL.items()}
        self.paginas = {}
        self.botones_nav = {}
        self.botones_accion = []           # se desactivan mientras algo se está simulando
        self.ultima_jornada = None         # (ResultadoJornada, indicadores) para los gráficos
        self.modal_parametros = None       # el modal abierto (para no abrir dos)
        self.estilo_tabla = estilo_tabla(root)

        root.configure(fg_color=C["fondo"])
        root.grid_columnconfigure(2, weight=1)
        root.grid_rowconfigure(0, weight=1)
        self._crear_barra_lateral()
        linea_lateral = ctk.CTkFrame(root, width=1, fg_color=C["borde"], corner_radius=0)
        linea_lateral.grid(row=0, column=1, sticky="ns")

        principal = ctk.CTkFrame(root, fg_color=C["fondo"], corner_radius=0)
        principal.grid(row=0, column=2, sticky="nsew")
        principal.grid_columnconfigure(0, weight=1)
        principal.grid_rowconfigure(2, weight=1)
        self._crear_barra_superior(principal)
        linea_superior = separador(principal, row=1, column=0)
        self.contenedor = ctk.CTkFrame(principal, fg_color="transparent")
        self.contenedor.grid(row=2, column=0, sticky="nsew", padx=28, pady=(20, 8))
        self.contenedor.grid_columnconfigure(0, weight=1)
        self.contenedor.grid_rowconfigure(0, weight=1)
        self._crear_pie(principal)
        # Lo que se oculta en la simulación en vivo (pantalla completa).
        self.marco_app = (self.lateral, linea_lateral, self.barra_superior, linea_superior, self.pie)

        self._crear_pagina_inicio()
        self._crear_pagina_vivo()
        self._crear_pagina_jornada()
        self._crear_pagina_en_construccion(
            "montecarlo", "Monte Carlo", "¿Qué tan seguido la espera supera el umbral?",
            ["Tabla: media, mediana, desviación, mínimo, máximo, P5 y P95 de cada indicador",
             "Gráfico 4: histograma de la espera para consulta con la línea del umbral",
             "Probabilidad de espera > 20 min y de quedar pacientes pendientes",
             "Exportar réplicas y resumen a CSV"])
        self._crear_pagina_en_construccion(
            "escenarios", "Escenarios", "¿Conviene contratar otro médico o acortar la consulta?",
            ["Situación actual · +1 médico · consulta más corta, con las MISMAS jornadas",
             "Gráfico 5: comparación de escenarios (espera, utilización, pendientes)",
             "Diferencia frente a la situación actual con intervalo de confianza al 95 %",
             "Exportar la comparación a CSV"])
        self._crear_pagina_en_construccion(
            "validacion", "Validación", "¿El modelo Python es el mismo que el del Excel con YASAI?",
            ["Prueba 1: la jornada de ejemplo con los tiempos del Excel (debe coincidir al 100 %)",
             "Prueba 2: 1000 jornadas Python vs 1000 de YASAI, con veredicto por indicador",
             "Exportar la comparación a CSV"])

        self._trabajo_jornada = None
        for var in self.valores.values():
            var.trace_add("write", lambda *_: self._al_cambiar_parametros())
        self._al_cambiar_parametros()
        self.ir_a(PAGINA_INICIAL)

    # ======================================================================= #
    #  Estructura general
    # ======================================================================= #
    def _crear_barra_lateral(self):
        lateral = self.lateral = ctk.CTkFrame(self.root, width=232, corner_radius=0, fg_color=C["lateral"])
        lateral.grid(row=0, column=0, sticky="ns")
        lateral.grid_propagate(False)
        lateral.grid_columnconfigure(0, weight=1)

        marca = ctk.CTkFrame(lateral, fg_color="transparent")
        marca.grid(row=0, column=0, sticky="ew", padx=16, pady=(22, 18))
        ctk.CTkLabel(marca, text="+", width=34, height=34, corner_radius=9, fg_color=C["acento"],
                     text_color="white", font=fuente(22, "bold")).pack(side="left")
        textos = ctk.CTkFrame(marca, fg_color="transparent")
        textos.pack(side="left", padx=10)
        ctk.CTkLabel(textos, text="Salud Integral", font=fuente(14, "bold"), text_color=C["texto"], height=18).pack(anchor="w")
        ctk.CTkLabel(textos, text="Simulador clínico", font=fuente(11), text_color=C["texto2"], height=14).pack(anchor="w")

        for fila, (clave, nombre, icono) in enumerate(SECCIONES, start=1):
            boton = ctk.CTkButton(lateral, text=f"  {icono}     {nombre}", anchor="w", height=34, corner_radius=8,
                                  fg_color="transparent", hover_color=C["control_hover"], text_color=C["texto"],
                                  font=fuente(13), command=lambda c=clave: self.ir_a(c))
            boton.grid(row=fila, column=0, sticky="ew", padx=10, pady=1)
            self.botones_nav[clave] = boton

        lateral.grid_rowconfigure(len(SECCIONES) + 1, weight=1)
        ctk.CTkLabel(lateral, text="Grupo 7 · Inteligencia de Negocios", font=fuente(11),
                     text_color=C["texto3"]).grid(row=len(SECCIONES) + 2, column=0, sticky="w", padx=18, pady=16)

    def _crear_barra_superior(self, padre):
        barra = self.barra_superior = ctk.CTkFrame(padre, fg_color="transparent", height=60)
        barra.grid(row=0, column=0, sticky="ew", padx=28, pady=12)
        self.chips = {clave: Chip(barra) for clave in ("jornada", "llegadas", "registro", "consulta", "carga")}
        for chip in self.chips.values():
            chip.pack(side="left", padx=(0, 6))
        boton_secundario(barra, "⚙  Parámetros…", self.abrir_parametros).pack(side="right")
        Stepper(barra, "Ventanillas", self.valores["n_ventanillas"], 1, 5).pack(side="right", padx=(0, 18))
        Stepper(barra, "Médicos", self.valores["n_medicos"], 1, 10).pack(side="right", padx=(0, 18))

    def _crear_pie(self, padre):
        pie = self.pie = ctk.CTkFrame(padre, fg_color="transparent")
        pie.grid(row=3, column=0, sticky="ew", padx=28, pady=(0, 12))
        self.estado = ctk.CTkLabel(pie, text="Listo.", font=fuente(11), text_color=C["texto3"])
        self.estado.pack(side="left")
        self.progreso = ctk.CTkProgressBar(pie, width=180, height=6, progress_color=C["acento"], fg_color=C["control"])
        self.progreso.set(0)
        self.progreso.pack(side="right")

    def _nueva_pagina(self, clave, titulo, subtitulo, accion=None):
        """Crea una página con su encabezado. Devuelve (página, etiqueta del subtítulo)."""
        pagina = ctk.CTkFrame(self.contenedor, fg_color="transparent")
        pagina.grid(row=0, column=0, sticky="nsew")
        pagina.grid_columnconfigure(0, weight=1)
        cabecera = ctk.CTkFrame(pagina, fg_color="transparent")
        cabecera.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        textos = ctk.CTkFrame(cabecera, fg_color="transparent")
        textos.pack(side="left")
        ctk.CTkLabel(textos, text=titulo, font=fuente(26, "bold"), text_color=C["texto"], height=32).pack(anchor="w")
        etiqueta = ctk.CTkLabel(textos, text=subtitulo, font=fuente(13), text_color=C["texto2"], height=18)
        etiqueta.pack(anchor="w")
        if accion:
            texto, comando = accion
            boton = boton_principal(cabecera, texto, comando)
            boton.pack(side="right")
            self.botones_accion.append(boton)
        self.paginas[clave] = pagina
        return pagina, etiqueta

    def ir_a(self, clave):
        # En vivo = pantalla completa: se ocultan la barra lateral, la superior y el pie.
        # grid_remove() recuerda la posición, así que grid() los vuelve a poner igual.
        completa = clave == "vivo"
        for widget in self.marco_app:
            if completa:
                widget.grid_remove()
            else:
                widget.grid()
        self.contenedor.grid_configure(padx=10 if completa else 28, pady=10 if completa else (20, 8))
        self.paginas[clave].tkraise()
        for c, boton in self.botones_nav.items():
            activo = c == clave
            boton.configure(fg_color=C["acento_suave"] if activo else "transparent",
                            text_color=C["acento"] if activo else C["texto"],
                            font=fuente(13, "bold" if activo else "normal"))

    def mostrar_estado(self, texto):
        self.estado.configure(text=texto)

    def abrir_parametros(self):
        """Abre el modal; si ya está abierto, solo lo trae al frente (nunca dos a la vez)."""
        if self.modal_parametros is not None and self.modal_parametros.winfo_exists():
            self.modal_parametros.lift()
            self.modal_parametros.focus_force()
            return
        self.modal_parametros = VentanaParametros(self)

    # ======================================================================= #
    #  Inicio
    # ======================================================================= #
    def _crear_pagina_inicio(self):
        pagina, _ = self._nueva_pagina(
            "inicio", "¿Cuántos médicos necesita la clínica?",
            "Simulación de eventos discretos (SimPy) + Monte Carlo para decidir con datos.")

        titulo_seccion(pagina, "Recorrido del paciente").grid(row=1, column=0, sticky="w", pady=(0, 8))
        flujo = ctk.CTkFrame(pagina, fg_color="transparent")
        flujo.grid(row=2, column=0, sticky="ew")
        self.etapas = {}
        etapas = (("llegada", "1", "Llegada", "celeste"), ("admision", "2", "Admisión", "acento"),
                  ("consulta", "3", "Consulta", "naranja"), ("salida", "4", "Salida", "verde"))
        for i, (clave, numero, nombre, color) in enumerate(etapas):
            if i:
                ctk.CTkLabel(flujo, text="›", font=fuente(26), text_color=C["texto3"], width=24).grid(row=0, column=2 * i - 1)
            tarjeta = Tarjeta(flujo)
            tarjeta.grid(row=0, column=2 * i, sticky="nsew")
            flujo.grid_columnconfigure(2 * i, weight=1, uniform="etapas")
            ctk.CTkLabel(tarjeta, text=numero, width=28, height=28, corner_radius=14, fg_color=C[color],
                         text_color="white", font=fuente(13, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
            ctk.CTkLabel(tarjeta, text=nombre, font=fuente(15, "bold"), text_color=C["texto"], height=20).pack(anchor="w", padx=16)
            dist = ctk.CTkLabel(tarjeta, text="", font=fuente(12), text_color=C[color], height=16)
            dist.pack(anchor="w", padx=16)
            detalle = ctk.CTkLabel(tarjeta, text="", font=fuente(12), text_color=C["texto2"], height=16)
            detalle.pack(anchor="w", padx=16, pady=(2, 16))
            self.etapas[clave] = (dist, detalle)

        abajo = ctk.CTkFrame(pagina, fg_color="transparent")
        abajo.grid(row=3, column=0, sticky="nsew", pady=(24, 0))
        abajo.grid_columnconfigure(0, weight=3, uniform="abajo")
        abajo.grid_columnconfigure(1, weight=2, uniform="abajo")

        guia = ctk.CTkFrame(abajo, fg_color="transparent")
        guia.grid(row=0, column=0, sticky="new", padx=(0, 16))
        titulo_seccion(guia, "Cómo usarlo").pack(anchor="w", pady=(0, 8))
        tarjeta = Tarjeta(guia)
        tarjeta.pack(fill="x")
        pasos = (
            ("1", "Ajusta el escenario", "Médicos y ventanillas arriba; el resto en Parámetros…", None),
            ("2", "Mira la jornada en vivo", "Los pacientes llegan, hacen fila y pasan con el médico.", "vivo"),
            ("3", "Revisa el dashboard", "La misma jornada con indicadores, gráficos y tabla.", "jornada"),
            ("4", "Corre Monte Carlo", "Cientos de jornadas: promedio, variabilidad y riesgo.", "montecarlo"),
            ("5", "Compara escenarios", "2 médicos vs 3 médicos vs consulta más corta.", "escenarios"),
            ("6", "Valida contra el Excel", "El modelo Python equivale al de Excel con YASAI.", "validacion"),
        )
        for i, (numero, titulo, texto, destino) in enumerate(pasos):
            if i:
                ctk.CTkFrame(tarjeta, height=1, fg_color=C["separador"], corner_radius=0).pack(fill="x", padx=(48, 0))
            comando = (lambda d=destino: self.ir_a(d)) if destino else self.abrir_parametros
            FilaNavegable(tarjeta, numero, titulo, texto, comando).pack(fill="x", padx=4, pady=2)

        carga = ctk.CTkFrame(abajo, fg_color="transparent")
        carga.grid(row=0, column=1, sticky="new")
        titulo_seccion(carga, "Carga teórica").pack(anchor="w", pady=(0, 8))
        tarjeta = Tarjeta(carga)
        tarjeta.pack(fill="x")
        tarjeta.grid_columnconfigure(0, weight=1)
        self.barras_carga = {}
        for fila, (clave, nombre) in enumerate((("medicos", "Médicos"), ("admision", "Admisión"))):
            ctk.CTkLabel(tarjeta, text=nombre, font=fuente(13), text_color=C["texto"]).grid(
                row=2 * fila, column=0, sticky="w", padx=16, pady=(14 if fila == 0 else 6, 0))
            valor = ctk.CTkLabel(tarjeta, text="", font=fuente(13, "bold"))
            valor.grid(row=2 * fila, column=1, sticky="e", padx=16, pady=(14 if fila == 0 else 6, 0))
            barra = ctk.CTkProgressBar(tarjeta, height=8, fg_color=C["control"])
            barra.grid(row=2 * fila + 1, column=0, columnspan=2, sticky="ew", padx=16, pady=(4, 4))
            self.barras_carga[clave] = (barra, valor)
        ctk.CTkLabel(tarjeta, justify="left", anchor="w", font=fuente(11), text_color=C["texto2"], wraplength=330,
                     text="Carga = tiempo de servicio promedio ÷ (tiempo entre llegadas × servidores).\n"
                          "Menos de 80 %: holgado · 80–100 %: congestión · 100 % o más: las colas crecen sin control."
                     ).grid(row=4, column=0, columnspan=2, sticky="w", padx=16, pady=(8, 16))

    # ======================================================================= #
    #  Simulación en vivo (Fase C)
    # ======================================================================= #
    def _crear_pagina_vivo(self):
        """Pantalla principal: el plano ocupa toda la página (sin encabezado)."""
        pagina = ctk.CTkFrame(self.contenedor, fg_color="transparent")
        pagina.grid(row=0, column=0, sticky="nsew")
        self.paginas["vivo"] = pagina
        pagina.grid_rowconfigure(0, weight=1)
        pagina.grid_columnconfigure(0, weight=1)
        self.vista_vivo = VistaEnVivo(pagina, al_ver_dashboard=lambda: self.ir_a("jornada"),
                                      al_otra_jornada=self._otra_jornada, al_parametros=self.abrir_parametros,
                                      al_cambiar_recurso=self._cambiar_recurso)
        self.vista_vivo.grid(row=0, column=0, sticky="nsew")
        # Dashboard en vivo a la derecha (como en FlexSim): se puede ocultar para ver solo la clínica
        self.panel_vivo = PanelEnVivo(pagina, obtener_minuto=lambda: self.vista_vivo.t,
                                      estilo_tabla=self.estilo_tabla, al_ocultar=lambda: self._mostrar_panel_vivo(False))
        self.panel_vivo.grid(row=0, column=1, sticky="ns")
        self.boton_panel_vivo = ctk.CTkButton(pagina, text="‹  Dashboard en vivo", width=150, height=30,
                                              corner_radius=15, font=fuente(12, "bold"), fg_color=C["acento"],
                                              command=lambda: self._mostrar_panel_vivo(True))

        self.vista_vivo.con_panel = False      # el dashboard en vivo ya muestra reloj y datos
        pagina.bind("<Configure>", lambda e: self.panel_vivo.ajustar_ancho(e.width), add="+")

    def _mostrar_panel_vivo(self, visible):
        """Dashboard en vivo a la derecha  <->  panel de vidrio a la izquierda (no los dos a la vez)."""
        if visible:
            self.boton_panel_vivo.place_forget()
            self.panel_vivo.grid()
        else:
            self.panel_vivo.grid_remove()
            self.boton_panel_vivo.place(relx=1.0, rely=0.5, x=-14, anchor="e")
        self.vista_vivo.mostrar_panel(not visible)
        self.root.after(800, self._precalentar_vivo)            # y deja lista la vuelta

    def _precalentar_vivo(self):
        """Deja pintada la clínica para el otro caso (dashboard visible u oculto): el cambio es inmediato."""
        vista = self.vista_vivo
        ancho, alto = vista.winfo_width(), vista.winfo_height()
        panel = int(self.panel_vivo.cget("width"))
        if self.panel_vivo.winfo_ismapped():
            vista.precalentar(ancho + panel, alto, con_panel=True)
        else:
            vista.precalentar(ancho - panel, alto, con_panel=False)

    def _cambiar_recurso(self, clave, delta):
        """Botones − / + de la simulación en vivo (médicos o ventanillas)."""
        maximo = {"n_medicos": 10, "n_ventanillas": 5}[clave]
        try:
            valor = int(float(self.valores[clave].get()))
        except ValueError:
            valor = int(VALORES_EXCEL[clave])
        self.valores[clave].set(str(max(1, min(maximo, valor + delta))))

    def _otra_jornada(self):
        """Siguiente semilla = otro día con otros pacientes (mismos parámetros)."""
        try:
            semilla = int(float(self.valores["semilla_base"].get().replace(",", ".")))
        except ValueError:
            semilla = int(VALORES_EXCEL["semilla_base"])
        self.valores["semilla_base"].set(str(semilla + 1))

    # ======================================================================= #
    #  Jornada compartida (la misma en la simulación en vivo y en el dashboard)
    # ======================================================================= #
    def _programar_jornada(self):
        """Recalcula la jornada 300 ms después del último cambio (no en cada tecla)."""
        if self._trabajo_jornada:
            self.root.after_cancel(self._trabajo_jornada)
        self._trabajo_jornada = self.root.after(300, self._calcular_jornada)

    def _calcular_jornada(self):
        """Una jornada con SimPy (tarda milisegundos): se muestra en vivo y en el dashboard."""
        self._trabajo_jornada = None
        datos = self._datos_validos()
        if datos is None:
            return
        params, config, _ = datos
        inicio = time.time()
        resultado = ejecutar_simulacion(params, config.semilla_base)
        indicadores = calcular_indicadores(resultado)
        self.vista_vivo.cargar(resultado)
        self.root.after(1500, self._precalentar_vivo)
        self.panel_vivo.cargar(resultado)
        self._mostrar_jornada(resultado, indicadores, time.time() - inicio)

    # ======================================================================= #
    #  Una jornada
    # ======================================================================= #
    def _crear_pagina_jornada(self):
        pagina, self.subtitulo_jornada = self._nueva_pagina(
            "jornada", "Dashboard de la jornada", "La misma jornada de la simulación en vivo, con más detalle.",
            accion=("▶  Ver en vivo", lambda: self.ir_a("vivo")))
        pagina.grid_rowconfigure(2, weight=3, minsize=270)
        pagina.grid_rowconfigure(3, weight=1, minsize=170)

        indicadores = ctk.CTkFrame(pagina, fg_color="transparent")
        indicadores.grid(row=1, column=0, sticky="ew")
        definicion = (("recibidos", "Recibidos"), ("atendidos", "Atendidos"), ("pendientes", "Pendientes al cierre"),
                      ("sin_iniciar_al_cierre", "Sin iniciar consulta"), ("espera_admision", "Espera admisión"),
                      ("espera_consulta", "Espera consulta"), ("tiempo_sistema", "Tiempo en sistema"),
                      ("utilizacion_medicos", "Utilización médicos"))
        self.tarjetas = {}
        for i, (clave, titulo) in enumerate(definicion):
            tarjeta = TarjetaIndicador(indicadores, titulo)
            tarjeta.grid(row=i // 4, column=i % 4, sticky="nsew", padx=(0 if i % 4 == 0 else 6, 0), pady=(0, 6))
            self.tarjetas[clave] = tarjeta
        for col in range(4):
            indicadores.grid_columnconfigure(col, weight=1, uniform="indicadores")

        fila_graficos = ctk.CTkFrame(pagina, fg_color="transparent")
        fila_graficos.grid(row=2, column=0, sticky="nsew", pady=(6, 12))
        fila_graficos.grid_rowconfigure(0, weight=1)
        self.zonas_grafico = {}
        self.figuras = {}          # clave -> (Figure, FigureCanvasTkAgg)
        graficos.preparar_estilo()
        for i, (clave, titulo) in enumerate((("colas", "Colas en el tiempo"), ("esperas", "Espera por etapa"),
                                             ("utilizacion", "Utilización de recursos"))):
            tarjeta = Tarjeta(fila_graficos)
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            fila_graficos.grid_columnconfigure(i, weight=3 if i == 0 else 2, uniform="graficos")
            ctk.CTkLabel(tarjeta, text=titulo, font=fuente(13, "bold"), text_color=C["texto"]).pack(anchor="w", padx=16, pady=(12, 0))
            figura = graficos.nueva_figura()
            lienzo = FigureCanvasTkAgg(figura, master=tarjeta)
            lienzo.get_tk_widget().configure(background=C["tarjeta"], highlightthickness=0, width=200, height=160)
            lienzo.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=(2, 10))
            self.figuras[clave] = (figura, lienzo)
            self.zonas_grafico[clave] = tarjeta

        tabla = Tarjeta(pagina)
        tabla.grid(row=3, column=0, sticky="nsew")
        tabla.grid_columnconfigure(0, weight=1)
        tabla.grid_rowconfigure(1, weight=1)
        cabecera = ctk.CTkFrame(tabla, fg_color="transparent")
        cabecera.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 4))
        ctk.CTkLabel(cabecera, text="Pacientes", font=fuente(13, "bold"), text_color=C["texto"]).pack(side="left")
        for texto, color in (("Sin iniciar", "rojo"), ("Pendiente", "naranja"), ("Atendido", "verde")):
            Chip(cabecera, texto, color).pack(side="right", padx=(6, 0))

        columnas = (("id", "N°", 50), ("llegada", "Llegada", 80), ("ini_reg", "Inicio registro", 110),
                    ("fin_reg", "Fin registro", 100), ("esp_adm", "Espera admisión", 120),
                    ("ini_con", "Inicio consulta", 115), ("fin_con", "Fin consulta", 105),
                    ("esp_con", "Espera consulta", 120), ("t_sis", "Tiempo en sistema", 130), ("estado", "Estado", 100))
        self.tabla_pacientes = ttk.Treeview(tabla, columns=[c[0] for c in columnas], show="headings",
                                            style=self.estilo_tabla, height=4)
        for clave, titulo, ancho in columnas:
            self.tabla_pacientes.heading(clave, text=titulo, anchor="e" if clave not in ("estado",) else "center")
            self.tabla_pacientes.column(clave, width=ancho, minwidth=50, anchor="e" if clave != "estado" else "center")
        self.tabla_pacientes.tag_configure("pendiente", background=C["naranja_suave"])
        self.tabla_pacientes.tag_configure("sin_iniciar", background=C["rojo_suave"])
        self.tabla_pacientes.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(0, 12))
        barra = ctk.CTkScrollbar(tabla, command=self.tabla_pacientes.yview)
        barra.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=(0, 12))
        self.tabla_pacientes.configure(yscrollcommand=barra.set)

    def _mostrar_jornada(self, resultado, ind, segundos):
        p = resultado.params
        self.ultima_jornada = (resultado, ind)
        self.subtitulo_jornada.configure(
            text=f"Semilla {resultado.semilla} · {p.n_medicos} médicos · {p.n_ventanillas} ventanilla(s) · "
                 f"el último paciente sale en el minuto {resultado.fin_simulacion:.0f} (cierre: {p.duracion:g})")
        umbral = p.umbral_espera
        u = ind["utilizacion_medicos"]
        t = self.tarjetas
        t["recibidos"].mostrar(str(ind["recibidos"]), "celeste", f"{ind['recibidos'] / (p.duracion / 60):.1f} por hora")
        t["atendidos"].mostrar(str(ind["atendidos"]), "verde",
                               f"{ind['atendidos'] / ind['recibidos']:.0%} de los recibidos" if ind["recibidos"] else "")
        t["pendientes"].mostrar(str(ind["pendientes"]), "naranja" if ind["pendientes"] else "verde",
                                "terminan después del cierre")
        t["sin_iniciar_al_cierre"].mostrar(str(ind["sin_iniciar_al_cierre"]),
                                           "rojo" if ind["sin_iniciar_al_cierre"] else "verde", "aún en cola al cerrar")
        t["espera_admision"].mostrar(minutos(ind["espera_admision"]),
                                     color_por_nivel(ind["espera_admision"], umbral / 2, umbral),
                                     f"cola máxima: {ind['cola_max_admision']}")
        t["espera_consulta"].mostrar(minutos(ind["espera_consulta"]),
                                     color_por_nivel(ind["espera_consulta"], umbral / 2, umbral),
                                     f"cola máxima: {ind['cola_max_consulta']} · umbral {umbral:g} min")
        t["tiempo_sistema"].mostrar(minutos(ind["tiempo_sistema"]), "acento", "de la llegada a la salida")
        t["utilizacion_medicos"].mostrar(porcentaje(u), "rojo" if u > 0.85 else ("naranja" if u < 0.5 else "verde"),
                                         f"admisión: {porcentaje(ind['utilizacion_admision'])}")

        self._dibujar_graficos(resultado, ind)

        self.tabla_pacientes.delete(*self.tabla_pacientes.get_children())
        for x in resultado.pacientes:
            if x.inicio_consulta > p.duracion:
                estado, etiqueta = "Sin iniciar", "sin_iniciar"
            elif x.fin_consulta > p.duracion:
                estado, etiqueta = "Pendiente", "pendiente"
            else:
                estado, etiqueta = "Atendido", ""
            numeros = (x.llegada, x.inicio_registro, x.fin_registro, x.espera_admision,
                       x.inicio_consulta, x.fin_consulta, x.espera_consulta, x.tiempo_sistema)
            self.tabla_pacientes.insert("", "end", values=[x.id] + [f"{v:.2f}" for v in numeros] + [estado],
                                        tags=(etiqueta,))
        self.mostrar_estado(f"Jornada simulada en {segundos:.2f} s · {ind['recibidos']} pacientes.")

    def _dibujar_graficos(self, resultado, ind):
        """Los 3 gráficos obligatorios de la jornada (la lógica de dibujo está en graficos.py)."""
        graficos.dibujar_colas(self.figuras["colas"][0], resultado)
        graficos.dibujar_esperas(self.figuras["esperas"][0], resultado, ind)
        graficos.dibujar_utilizacion(self.figuras["utilizacion"][0], resultado, ind)
        for _figura, lienzo in self.figuras.values():
            lienzo.draw_idle()

    # ======================================================================= #
    #  Páginas que se completan en los siguientes pasos
    # ======================================================================= #
    def _crear_pagina_en_construccion(self, clave, titulo, pregunta, contenido):
        pagina, _ = self._nueva_pagina(clave, titulo, pregunta)
        titulo_seccion(pagina, "Qué tendrá esta sección").grid(row=1, column=0, sticky="w", pady=(0, 8))
        tarjeta = Tarjeta(pagina)
        tarjeta.grid(row=2, column=0, sticky="ew")
        for linea in contenido:
            fila = ctk.CTkFrame(tarjeta, fg_color="transparent")
            fila.pack(fill="x", padx=16, pady=6)
            ctk.CTkFrame(fila, width=6, height=6, corner_radius=3, fg_color=C["acento"]).pack(side="left", padx=(0, 12))
            ctk.CTkLabel(fila, text=linea, font=fuente(13), text_color=C["texto"]).pack(side="left")
        ctk.CTkLabel(pagina, text="EN CONSTRUCCIÓN", font=fuente(11, "bold"), corner_radius=6, height=24,
                     fg_color=C["naranja_suave"], text_color=C["naranja"]).grid(row=3, column=0, sticky="w", pady=12, ipadx=8)

    # ======================================================================= #
    #  Reacción a cambios de parámetros
    # ======================================================================= #
    def _valores_actuales(self):
        return {clave: var.get() for clave, var in self.valores.items()}

    def _al_cambiar_parametros(self):
        """Refresca los chips de la barra superior, la carga teórica y el recorrido del Inicio."""
        try:
            p = leer_parametros(self._valores_actuales())
        except (ValueError, TypeError):
            self.chips["carga"].configure(text="Revisa los parámetros")
            self.chips["carga"].colorear("rojo")
            return
        c_min, c_moda, c_max = p.consulta_triangular
        self.chips["jornada"].configure(text=f"Jornada {p.duracion:g} min")
        self.chips["llegadas"].configure(text=f"{60 / p.media_entre_llegadas:.1f} pac/h")
        self.chips["registro"].configure(text=f"Registro {p.registro_min:g}–{p.registro_max:g} min")
        self.chips["consulta"].configure(text=f"Consulta {c_min:g}/{c_moda:g}/{c_max:g} min")
        carga = p.carga_teorica()
        self.chips["carga"].configure(text=f"Carga médicos {carga['medicos']:.0%}")
        self.chips["carga"].colorear(color_por_nivel(carga["medicos"], 0.8, 1.0))

        for clave, (barra, valor) in self.barras_carga.items():
            color = C[color_por_nivel(carga[clave], 0.8, 1.0)]
            barra.configure(progress_color=color)
            barra.set(min(carga[clave], 1.0))
            valor.configure(text=f"{carga[clave]:.0%}", text_color=color)

        textos = {
            "llegada": ("Exponencial", f"media {p.media_entre_llegadas:g} min · {60 / p.media_entre_llegadas:.1f} pac/h"),
            "admision": ("Uniforme", f"{p.registro_min:g}–{p.registro_max:g} min · {p.n_ventanillas} ventanilla(s)"),
            "consulta": ("Triangular", f"{c_min:g}/{c_moda:g}/{c_max:g} min · {p.n_medicos} médico(s)"),
            "salida": ("Fin de la atención", f"llegadas hasta el min {p.duracion:g}"),
        }
        for clave, (dist, detalle) in textos.items():
            self.etapas[clave][0].configure(text=dist)
            self.etapas[clave][1].configure(text=detalle)
        self._programar_jornada()

    # ======================================================================= #
    #  Ejecución en segundo plano
    # ======================================================================= #
    def _ejecutar(self, descripcion, trabajo, al_terminar):
        """Bloquea los botones, corre trabajo(progreso) en otro hilo y llama a al_terminar(resultado, segundos)."""
        for boton in self.botones_accion:
            boton.configure(state="disabled")
        self.progreso.set(0)
        self.mostrar_estado(f"{descripcion}…")
        inicio = time.time()

        def avanzar(hechas, total):
            self.progreso.set(hechas / total)
            self.mostrar_estado(f"{descripcion}… {hechas} de {total}")

        def terminar(resultado):
            self._desbloquear()
            self.progreso.set(1)
            al_terminar(resultado, time.time() - inicio)

        def fallar(error):
            self._desbloquear()
            self.mostrar_estado(f"Error: {type(error).__name__}: {error}")

        TareaEnSegundoPlano(self.root, avanzar, terminar, fallar).iniciar(trabajo)

    def _desbloquear(self):
        for boton in self.botones_accion:
            boton.configure(state="normal")

    def _datos_validos(self):
        """(Parametros, ConfigMonteCarlo, reduccion) o None si algo está mal (se avisa en el pie)."""
        valores = self._valores_actuales()
        try:
            params = leer_parametros(valores)
            config, reduccion = leer_experimento(valores)
        except ValueError as error:
            self.mostrar_estado(f"Dato no válido: {error}  →  abre Parámetros…")
            return None
        return params, config, reduccion



def main():
    ctk.set_appearance_mode("light")
    root = ctk.CTk()
    root.title("Clínica Salud Integral · Simulador")
    root.geometry("1440x900")
    root.minsize(1240, 800)
    AppClinica(root)
    root.mainloop()


if __name__ == "__main__":
    main()
