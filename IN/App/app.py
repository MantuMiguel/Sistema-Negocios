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
from tkinter import filedialog, ttk

import customtkinter as ctk

from parametros import Parametros, ConfigMonteCarlo, MIN_REPLICAS_TRABAJO, escenarios_predefinidos
from modelo import ejecutar_simulacion, calcular_indicadores, ETIQUETAS, INDICADORES_BINARIOS
import montecarlo
import validacion
import analisis
from vivo import VistaEnVivo
from panel_vivo import PanelEnVivo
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
        self.ultimo_mc = None              # (params, config, replicas, resumen) de la última corrida
        self.mc_corriendo = False
        self.ultimos_escenarios = None     # (params, config, resultados de comparar_escenarios)
        self.ultima_validacion = None      # (datos del Excel, prueba 1, prueba 2)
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

        self._crear_pagina_inicio()
        self._crear_pagina_vivo()
        self._crear_pagina_jornada()
        self._crear_pagina_montecarlo()
        self._crear_pagina_escenarios()
        self._crear_pagina_validacion()

        self._trabajo_jornada = None
        self.desfase_jornada = 0           # "Otra jornada" en vivo: semilla base + desfase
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
        # En vivo = pantalla completa: la página se pone encima de toda la ventana (place),
        # sin desmontar la barra lateral ni la superior (eso era lo que hacía lento el cambio).
        if clave == "vivo":
            self.pagina_vivo.place(x=0, y=0, relwidth=1, relheight=1)
            self.pagina_vivo.lift()
        else:
            self.pagina_vivo.place_forget()
            # Solo la página visible queda montada: las ocultas no se redimensionan ni redibujan.
            for otra, pagina in self.paginas.items():
                if otra != clave:
                    pagina.grid_remove()
            self.paginas[clave].grid()
            self.paginas[clave].tkraise()
        if clave == "validacion" and self.ultima_validacion is None and not self.mc_corriendo:
            self._correr_validacion()
        if clave == "escenarios" and self.ultimos_escenarios is None and not self.mc_corriendo:
            self._correr_escenarios()
        if clave == "montecarlo" and self.ultimo_mc is None and not self.mc_corriendo:
            self._correr_montecarlo()                     # la primera vez se corre solo (tarda < 1 s)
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
        """Pantalla principal: el plano ocupa toda la ventana (sin encabezado).

        Es hija de la ventana (no del contenedor) y se pone ENCIMA de todo con place():
        así, al entrar o salir, la barra lateral y la superior no se desmontan ni se
        reacomodan, y el cambio de vista es inmediato.
        """
        pagina = ctk.CTkFrame(self.root, fg_color=C["fondo"], corner_radius=0)
        self.pagina_vivo = pagina
        pagina.grid_rowconfigure(0, weight=1)
        pagina.grid_columnconfigure(0, weight=1)
        self.vista_vivo = VistaEnVivo(pagina, al_ver_dashboard=lambda: self.ir_a("jornada"),
                                      al_otra_jornada=self._otra_jornada, al_parametros=self.abrir_parametros,
                                      al_cambiar_recurso=self._cambiar_recurso)
        self.vista_vivo.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=10)
        # Dashboard en vivo a la derecha (como en FlexSim): se puede ocultar para ver solo la clínica
        self.panel_vivo = PanelEnVivo(pagina, obtener_minuto=lambda: self.vista_vivo.t,
                                      estilo_tabla=self.estilo_tabla, al_ocultar=lambda: self._mostrar_panel_vivo(False))
        self.panel_vivo.grid(row=0, column=1, sticky="ns", padx=(0, 10), pady=10)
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
        """Otro día con otros pacientes (semilla base + 1, + 2...).

        No toca la semilla base de los parámetros: Monte Carlo debe seguir empezando en 456.
        """
        self.desfase_jornada += 1
        self._programar_jornada()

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
        resultado = ejecutar_simulacion(params, config.semilla_base + self.desfase_jornada)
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
        pagina.grid_rowconfigure(2, weight=1)

        # Selector de vista: análisis (gráficos) o tabla de eventos de los pacientes
        barra = ctk.CTkFrame(pagina, fg_color="transparent")
        barra.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.selector_jornada = ctk.CTkSegmentedButton(
            barra, values=["Análisis", "Tabla de pacientes"], font=fuente(12), height=28,
            selected_color=C["acento"], selected_hover_color=C["acento"], unselected_color=C["control"],
            unselected_hover_color=C["control_hover"], text_color=C["texto"], command=self._cambiar_vista_jornada)
        self.selector_jornada.set("Análisis")
        self.selector_jornada.pack(side="left")
        self.boton_csv_jornada = boton_secundario(barra, "⤓  Exportar CSV…", self._exportar_jornada)
        self.boton_csv_jornada.pack(side="right")

        self.vistas_jornada = {"Análisis": self._crear_vista_analisis(pagina),
                               "Tabla de pacientes": self._crear_vista_pacientes(pagina)}
        self._cambiar_vista_jornada("Análisis")

    def _cambiar_vista_jornada(self, nombre):
        for clave, vista in self.vistas_jornada.items():
            if clave == nombre:
                vista.grid(row=2, column=0, sticky="nsew")
            else:
                vista.grid_remove()

    def _crear_vista_analisis(self, pagina):
        vista = ctk.CTkFrame(pagina, fg_color="transparent")
        vista.grid_columnconfigure(0, weight=1)
        vista.grid_rowconfigure(2, weight=1, minsize=280)

        # Indicadores de la jornada (una fila de 8 tarjetas compactas)
        indicadores = ctk.CTkFrame(vista, fg_color="transparent")
        indicadores.grid(row=0, column=0, sticky="ew")
        definicion = (("recibidos", "Recibidos"), ("atendidos", "Atendidos"), ("pendientes", "Pendientes"),
                      ("sin_iniciar_al_cierre", "Sin iniciar"), ("espera_admision", "Espera admisión"),
                      ("espera_consulta", "Espera consulta"), ("tiempo_sistema", "Tiempo total"),
                      ("utilizacion_medicos", "Uso médicos"))
        self.tarjetas = {}
        for i, (clave, titulo) in enumerate(definicion):
            tarjeta = TarjetaIndicador(indicadores, titulo, compacta=True)
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            self.tarjetas[clave] = tarjeta
        for col in range(8):
            indicadores.grid_columnconfigure(col, weight=1, uniform="indicadores")

        # Lectura de la jornada: 4 ideas clave en lenguaje simple
        lectura = Tarjeta(vista)
        lectura.grid(row=1, column=0, sticky="ew", pady=(6, 12))
        cabecera = ctk.CTkFrame(lectura, fg_color="transparent")
        cabecera.grid(row=0, column=0, columnspan=4, sticky="ew", padx=16, pady=(12, 2))
        ctk.CTkLabel(cabecera, text="Lectura de la jornada", font=fuente(13, "bold"),
                     text_color=C["texto"]).pack(side="left")
        ctk.CTkLabel(cabecera, text="Es UNA jornada (un día posible). Para decidir, mira Monte Carlo y Escenarios.",
                     font=fuente(11), text_color=C["texto3"]).pack(side="right")
        self.ideas_jornada = []
        for i in range(4):
            lectura.grid_columnconfigure(i, weight=1, uniform="ideas")
            celda = ctk.CTkFrame(lectura, fg_color="transparent")
            celda.grid(row=1, column=i, sticky="new", padx=(16 if i == 0 else 8, 16 if i == 3 else 8), pady=(4, 14))
            celda.grid_columnconfigure(1, weight=1)
            punto = ctk.CTkFrame(celda, width=8, height=8, corner_radius=4, fg_color=C["texto3"])
            punto.grid(row=0, column=0, sticky="w", padx=(0, 6))
            titulo = ctk.CTkLabel(celda, text="—", font=fuente(12, "bold"), text_color=C["texto"], anchor="w",
                                  height=18)
            titulo.grid(row=0, column=1, sticky="ew")
            texto = ctk.CTkLabel(celda, text=" ", font=fuente(11), text_color=C["texto2"], anchor="nw",
                                 justify="left")
            texto.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 0))
            celda.bind("<Configure>", lambda e, l=texto: l.configure(wraplength=max(120, e.width - 4)))
            self.ideas_jornada.append((punto, titulo, texto))

        # Los 3 gráficos obligatorios de la jornada, cada uno con su pregunta y su conclusión
        fila_graficos = ctk.CTkFrame(vista, fg_color="transparent")
        fila_graficos.grid(row=2, column=0, sticky="nsew")
        fila_graficos.grid_rowconfigure(0, weight=1)
        self.figuras = {}          # clave -> (Figure, LienzoSuave)
        self.conclusiones_graficos = {}
        graficos.preparar_estilo()
        definicion = (
            ("colas", "Gráfico 1 · ¿Cuándo se forman las colas?",
             "Pacientes esperando en cada minuto del día. La zona gris es después del cierre."),
            ("esperas", "Gráfico 2 · ¿En qué etapa se espera más?",
             "Cada punto es un paciente; la raya gruesa es el promedio. Línea roja = umbral."),
            ("utilizacion", "Gráfico 3 · ¿Qué tan ocupados están?",
             "% del horario que cada recurso pasó atendiendo. Sobre 85 % = sobrecarga."))
        for i, (clave, titulo, ayuda) in enumerate(definicion):
            tarjeta = Tarjeta(fila_graficos)
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            fila_graficos.grid_columnconfigure(i, weight=3 if i == 0 else 2, uniform="graficos")
            ctk.CTkLabel(tarjeta, text=titulo, font=fuente(13, "bold"), text_color=C["texto"],
                         anchor="w").pack(fill="x", padx=16, pady=(12, 0))
            etiqueta_ayuda = ctk.CTkLabel(tarjeta, text=ayuda, font=fuente(11), text_color=C["texto3"],
                                          anchor="w", justify="left")
            etiqueta_ayuda.pack(fill="x", padx=16)
            conclusion = ctk.CTkLabel(tarjeta, text=" ", font=fuente(11, "bold"), text_color=C["texto2"],
                                      anchor="w", justify="left", fg_color=C["fondo"], corner_radius=8)
            conclusion.pack(side="bottom", fill="x", padx=12, pady=(0, 12), ipady=5, ipadx=4)
            tarjeta.bind("<Configure>", lambda e, ls=(etiqueta_ayuda, conclusion): [
                l.configure(wraplength=max(140, e.width - 44)) for l in ls])
            figura = graficos.nueva_figura()
            lienzo = graficos.LienzoSuave(figura, master=tarjeta)
            lienzo.get_tk_widget().configure(background=C["tarjeta"], highlightthickness=0, width=200, height=160)
            lienzo.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=(2, 4))
            self.figuras[clave] = (figura, lienzo)
            self.conclusiones_graficos[clave] = conclusion
        return vista

    def _crear_vista_pacientes(self, pagina):
        tabla = Tarjeta(pagina)
        tabla.grid_columnconfigure(0, weight=1)
        tabla.grid_rowconfigure(1, weight=1)
        cabecera = ctk.CTkFrame(tabla, fg_color="transparent")
        cabecera.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 4))
        ctk.CTkLabel(cabecera, text="Tabla de eventos · un paciente por fila (minutos desde la apertura)",
                     font=fuente(13, "bold"), text_color=C["texto"]).pack(side="left")
        for texto, color in (("Sin iniciar", "rojo"), ("Pendiente", "naranja"), ("Atendido", "verde")):
            Chip(cabecera, texto, color).pack(side="right", padx=(6, 0))

        columnas = (("id", "N°", 50), ("llegada", "Llegada", 80), ("ini_reg", "Inicio registro", 110),
                    ("fin_reg", "Fin registro", 100), ("esp_adm", "Espera admisión", 120),
                    ("ini_con", "Inicio consulta", 115), ("fin_con", "Fin consulta", 105),
                    ("esp_con", "Espera consulta", 120), ("t_sis", "Tiempo en sistema", 130), ("estado", "Estado", 100))
        self.tabla_pacientes = ttk.Treeview(tabla, columns=[c[0] for c in columnas], show="headings",
                                            style=self.estilo_tabla, height=12)
        for clave, titulo, ancho in columnas:
            self.tabla_pacientes.heading(clave, text=titulo, anchor="e" if clave not in ("estado",) else "center")
            self.tabla_pacientes.column(clave, width=ancho, minwidth=50, anchor="e" if clave != "estado" else "center")
        self.tabla_pacientes.tag_configure("pendiente", background=C["naranja_suave"])
        self.tabla_pacientes.tag_configure("sin_iniciar", background=C["rojo_suave"])
        self.tabla_pacientes.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(0, 12))
        barra = ctk.CTkScrollbar(tabla, command=self.tabla_pacientes.yview)
        barra.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=(0, 12))
        self.tabla_pacientes.configure(yscrollcommand=barra.set)
        return tabla

    def _mostrar_jornada(self, resultado, ind, segundos):
        p = resultado.params
        self.ultima_jornada = (resultado, ind)
        self.subtitulo_jornada.configure(
            text=f"Semilla {resultado.semilla} · {p.n_medicos} médicos · {p.n_ventanillas} ventanilla(s) · "
                 f"el último paciente sale en el minuto {resultado.fin_simulacion:.0f} (cierre: {p.duracion:g})")
        umbral = p.umbral_espera
        u = ind["utilizacion_medicos"]
        t = self.tarjetas
        t["recibidos"].mostrar(str(ind["recibidos"]), "celeste", f"{ind['recibidos'] / (p.duracion / 60):.1f} / hora")
        t["atendidos"].mostrar(str(ind["atendidos"]), "verde",
                               f"{ind['atendidos'] / ind['recibidos']:.0%} del total" if ind["recibidos"] else "")
        t["pendientes"].mostrar(str(ind["pendientes"]), "naranja" if ind["pendientes"] else "verde",
                                "al cerrar")
        t["sin_iniciar_al_cierre"].mostrar(str(ind["sin_iniciar_al_cierre"]),
                                           "rojo" if ind["sin_iniciar_al_cierre"] else "verde", "en cola al cerrar")
        t["espera_admision"].mostrar(minutos(ind["espera_admision"]),
                                     color_por_nivel(ind["espera_admision"], umbral / 2, umbral),
                                     f"cola máx. {ind['cola_max_admision']}")
        t["espera_consulta"].mostrar(minutos(ind["espera_consulta"]),
                                     color_por_nivel(ind["espera_consulta"], umbral / 2, umbral),
                                     f"cola máx. {ind['cola_max_consulta']}")
        t["tiempo_sistema"].mostrar(minutos(ind["tiempo_sistema"]), "acento", "llegada → salida")
        t["utilizacion_medicos"].mostrar(porcentaje(u), "rojo" if u >= analisis.SATURACION else
                                         ("naranja" if u < analisis.OCIOSO else "verde"),
                                         f"admisión: {porcentaje(ind['utilizacion_admision'])}")

        for (punto, titulo, texto), (color, encabezado, frase) in zip(self.ideas_jornada,
                                                                       analisis.lectura_jornada(resultado, ind)):
            punto.configure(fg_color=C[color])
            titulo.configure(text=encabezado)
            texto.configure(text=frase)

        self._dibujar_graficos(resultado, ind)
        self.conclusiones_graficos["colas"].configure(text="→ " + analisis.conclusion_colas(resultado))
        self.conclusiones_graficos["esperas"].configure(text="→ " + analisis.conclusion_esperas(resultado, ind))
        self.conclusiones_graficos["utilizacion"].configure(text="→ " + analisis.conclusion_utilizacion(ind))

        self.tabla_pacientes.delete(*self.tabla_pacientes.get_children())
        for x in resultado.pacientes:
            estado, etiqueta = analisis.estado_paciente(x, p.duracion)
            numeros = (x.llegada, x.inicio_registro, x.fin_registro, x.espera_admision,
                       x.inicio_consulta, x.fin_consulta, x.espera_consulta, x.tiempo_sistema)
            self.tabla_pacientes.insert("", "end", values=[x.id] + [f"{v:.2f}" for v in numeros] + [estado],
                                        tags=(etiqueta,))
        self.mostrar_estado(f"Jornada simulada en {segundos:.2f} s · {ind['recibidos']} pacientes.")

    def _exportar_jornada(self):
        """Dos CSV: la tabla de eventos (un paciente por fila) y los indicadores de la jornada."""
        if getattr(self, "ultima_jornada", None) is None:
            self.mostrar_estado("Todavía no hay una jornada simulada.")
            return
        resultado, ind = self.ultima_jornada
        ruta = filedialog.asksaveasfilename(
            title="Exportar jornada", defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=f"jornada_semilla_{resultado.semilla}.csv")
        if not ruta:
            return
        base = ruta[:-4] if ruta.lower().endswith(".csv") else ruta
        montecarlo.guardar_jornada_csv(resultado, base + "_pacientes.csv")
        montecarlo.guardar_indicadores_csv(ind, base + "_indicadores.csv")
        self.mostrar_estado(f"Guardado: {base}_pacientes.csv y {base}_indicadores.csv")

    def _dibujar_graficos(self, resultado, ind):
        """Los 3 gráficos obligatorios de la jornada (la lógica de dibujo está en graficos.py)."""
        graficos.dibujar_colas(self.figuras["colas"][0], resultado)
        graficos.dibujar_esperas(self.figuras["esperas"][0], resultado, ind)
        graficos.dibujar_utilizacion(self.figuras["utilizacion"][0], resultado, ind)
        for _figura, lienzo in self.figuras.values():
            lienzo.draw_idle()

    # ======================================================================= #
    #  Monte Carlo (gráfico 4 + tabla de estadísticas)
    # ======================================================================= #
    MC_INDICADORES = (("espera_consulta", "Espera consulta"), ("tiempo_sistema", "Tiempo en sistema"),
                      ("utilizacion_medicos", "Utilización"), ("pendientes", "Pendientes"),
                      ("atendidos", "Atendidos"))

    def _crear_pagina_montecarlo(self):
        pagina, self.subtitulo_mc = self._nueva_pagina(
            "montecarlo", "Monte Carlo", "¿Qué tan seguido la espera supera el umbral? (N jornadas, una semilla distinta cada una)",
            accion=("▶  Correr Monte Carlo", self._correr_montecarlo))
        pagina.grid_rowconfigure(2, weight=3, minsize=280)
        pagina.grid_rowconfigure(3, weight=2, minsize=220)

        fila = ctk.CTkFrame(pagina, fg_color="transparent")
        fila.grid(row=1, column=0, sticky="ew")
        self.tarjetas_mc = {}
        for i, (clave, titulo) in enumerate((("jornadas", "Jornadas simuladas"), ("espera", "Espera consulta (media)"),
                                             ("p_umbral", "P(espera > umbral)"), ("p_pendientes", "P(quedan pendientes)"))):
            tarjeta = TarjetaIndicador(fila, titulo)
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0), pady=(0, 6))
            fila.grid_columnconfigure(i, weight=1, uniform="mc")
            self.tarjetas_mc[clave] = tarjeta

        # Gráfico 4 con selector de indicador
        tarjeta = Tarjeta(pagina)
        tarjeta.grid(row=2, column=0, sticky="nsew", pady=(6, 12))
        cabecera = ctk.CTkFrame(tarjeta, fg_color="transparent")
        cabecera.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(cabecera, text="Gráfico 4 · Histograma de Monte Carlo", font=fuente(13, "bold"),
                     text_color=C["texto"]).pack(side="left")
        nombres = [n for _, n in self.MC_INDICADORES]
        self.selector_mc = ctk.CTkSegmentedButton(cabecera, values=nombres, font=fuente(12), height=28,
                                                  selected_color=C["acento"], selected_hover_color=C["acento"],
                                                  unselected_color=C["control"], unselected_hover_color=C["control_hover"],
                                                  text_color=C["texto"], command=lambda _v: self._dibujar_histograma())
        self.selector_mc.set(nombres[0])
        self.selector_mc.pack(side="right")
        self.figura_mc = graficos.nueva_figura()
        self.lienzo_mc = graficos.LienzoSuave(self.figura_mc, master=tarjeta)
        self.lienzo_mc.get_tk_widget().configure(background=C["tarjeta"], highlightthickness=0, width=300, height=200)
        self.lienzo_mc.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=(4, 10))

        # Tabla de estadísticas por indicador
        tabla = Tarjeta(pagina)
        tabla.grid(row=3, column=0, sticky="nsew")
        tabla.grid_columnconfigure(0, weight=1)
        tabla.grid_rowconfigure(1, weight=1)
        cabecera = ctk.CTkFrame(tabla, fg_color="transparent")
        cabecera.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 4))
        ctk.CTkLabel(cabecera, text="Estadísticas por indicador", font=fuente(13, "bold"),
                     text_color=C["texto"]).pack(side="left")
        self.boton_csv_mc = boton_secundario(cabecera, "⤓  Exportar CSV…", self._exportar_montecarlo)
        self.boton_csv_mc.pack(side="right")
        columnas = (("indicador", "Indicador", 280), ("media", "Media", 90), ("mediana", "Mediana", 90),
                    ("desv", "Desv. est.", 90), ("min", "Mínimo", 80), ("max", "Máximo", 80),
                    ("p5", "P5", 80), ("p95", "P95", 80))
        self.tabla_mc = ttk.Treeview(tabla, columns=[c[0] for c in columnas], show="headings",
                                     style=self.estilo_tabla, height=5)
        for clave, titulo, ancho in columnas:
            self.tabla_mc.heading(clave, text=titulo, anchor="w" if clave == "indicador" else "e")
            self.tabla_mc.column(clave, width=ancho, minwidth=60, anchor="w" if clave == "indicador" else "e",
                                 stretch=clave == "indicador")
        self.tabla_mc.tag_configure("probabilidad", background=C["acento_suave"])
        self.tabla_mc.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(0, 12))
        barra = ctk.CTkScrollbar(tabla, command=self.tabla_mc.yview)
        barra.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=(0, 12))
        self.tabla_mc.configure(yscrollcommand=barra.set)

    def _correr_montecarlo(self):
        datos = self._datos_validos()
        if datos is None or self.mc_corriendo:
            return
        params, config, _ = datos
        self.mc_corriendo = True
        for boton in self.botones_accion + [self.boton_csv_mc]:
            boton.configure(state="disabled")
        self.progreso.set(0)
        self.mostrar_estado(f"Simulando {config.n_replicas} jornadas…")
        inicio = time.time()

        def al_avanzar(hechas, total):
            self.progreso.set(hechas / total)
            self.mostrar_estado(f"Simulando jornadas… {hechas} de {total}")

        def al_terminar(replicas):
            self._fin_montecarlo()
            resumen = montecarlo.resumen_estadistico(replicas)
            self.ultimo_mc = (params, config, replicas, resumen)
            self._mostrar_montecarlo(time.time() - inicio)

        def al_fallar(error):
            self._fin_montecarlo()
            self.mostrar_estado(f"Error en Monte Carlo: {error}")

        TareaEnSegundoPlano(self.root, al_avanzar, al_terminar, al_fallar).iniciar(
            lambda progreso: montecarlo.ejecutar_montecarlo(params, config, progreso))

    def _fin_montecarlo(self):
        self.mc_corriendo = False
        self.progreso.set(1)
        for boton in self.botones_accion + [self.boton_csv_mc]:
            boton.configure(state="normal")

    def _mostrar_montecarlo(self, segundos):
        params, config, replicas, resumen = self.ultimo_mc
        n = len(replicas)
        umbral = params.umbral_espera
        self.subtitulo_mc.configure(
            text=f"{n} jornadas · semillas {config.semilla_base} a {config.semilla_base + n - 1} · "
                 f"{params.n_medicos} médicos · {params.n_ventanillas} ventanilla(s)", text_color=C["texto2"])
        espera = resumen["espera_consulta"]
        p_umbral = resumen["espera_mayor_umbral"]["media"]
        p_pend = resumen["hay_pendientes"]["media"]
        t = self.tarjetas_mc
        t["jornadas"].mostrar(str(n), "acento" if n >= MIN_REPLICAS_TRABAJO else "naranja",
                              f"mínimo pedido: {MIN_REPLICAS_TRABAJO} · {segundos:.1f} s")
        t["espera"].mostrar(minutos(espera["media"]), color_por_nivel(espera["media"], umbral / 2, umbral),
                            f"IC 95 %: {espera['ic95_inf']:.1f} – {espera['ic95_sup']:.1f} min")
        t["p_umbral"].mostrar(porcentaje(p_umbral), color_por_nivel(p_umbral, 0.05, 0.15),
                              f"jornadas con espera prom. > {umbral:g} min")
        t["p_pendientes"].mostrar(porcentaje(p_pend), color_por_nivel(p_pend, 0.5, 0.8),
                                  f"mediana sin iniciar al cierre: {resumen['sin_iniciar_al_cierre']['mediana']:g}")
        self._dibujar_histograma()
        self.tabla_mc.delete(*self.tabla_mc.get_children())
        for clave in montecarlo.CLAVES_RESUMEN:
            s = resumen[clave]
            es_pct = clave.startswith("utilizacion") or clave in INDICADORES_BINARIOS
            formato = (lambda v: f"{v * 100:.1f} %") if es_pct else (lambda v: f"{v:.2f}")
            nombre = ETIQUETAS[clave]
            if clave in INDICADORES_BINARIOS:                   # su media es una probabilidad
                nombre = {"espera_mayor_umbral": f"P(espera prom. consulta > {umbral:g} min)",
                          "hay_pendientes": "P(quedan pendientes al cierre)"}.get(clave, nombre)
            valores = [formato(s[k]) for k in ("media", "mediana", "desviacion", "minimo", "maximo", "p5", "p95")]
            self.tabla_mc.insert("", "end", values=[nombre] + valores,
                                 tags=("probabilidad",) if clave in INDICADORES_BINARIOS else ())
        self.mostrar_estado(f"Monte Carlo listo: {n} jornadas en {segundos:.1f} s.")

    def _dibujar_histograma(self):
        if self.ultimo_mc is None:
            return
        params, _, replicas, resumen = self.ultimo_mc
        clave = dict((n, c) for c, n in self.MC_INDICADORES)[self.selector_mc.get()]
        graficos.dibujar_histograma(self.figura_mc, replicas, clave, params, resumen)
        self.lienzo_mc.draw_idle()

    def _exportar_montecarlo(self):
        """Guarda dos CSV (con ; y coma decimal, para Excel en español): réplicas y resumen."""
        if self.ultimo_mc is None:
            self.mostrar_estado("Primero corre Monte Carlo.")
            return
        _, config, replicas, resumen = self.ultimo_mc
        ruta = filedialog.asksaveasfilename(
            title="Exportar Monte Carlo", defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=f"montecarlo_{len(replicas)}_jornadas.csv")
        if not ruta:
            return
        base = ruta[:-4] if ruta.lower().endswith(".csv") else ruta
        montecarlo.guardar_replicas_csv(replicas, base + "_replicas.csv")
        montecarlo.guardar_resumen_csv(resumen, base + "_resumen.csv")
        self.mostrar_estado(f"Guardado: {base}_replicas.csv y {base}_resumen.csv")

    # ======================================================================= #
    #  Escenarios (gráfico 5 + comparación con las mismas semillas)
    # ======================================================================= #
    def _crear_pagina_escenarios(self):
        pagina, self.subtitulo_esc = self._nueva_pagina(
            "escenarios", "Escenarios",
            "¿Conviene contratar otro médico o acortar la consulta? (las mismas jornadas en los 3)",
            accion=("▶  Comparar escenarios", self._correr_escenarios))
        pagina.grid_rowconfigure(3, weight=3, minsize=260)
        pagina.grid_rowconfigure(4, weight=2, minsize=200)

        # Tres tarjetas, una por escenario (el color coincide con el del gráfico 5)
        fila = ctk.CTkFrame(pagina, fg_color="transparent")
        fila.grid(row=1, column=0, sticky="ew")
        self.tarjetas_esc = []
        for i in range(3):
            fila.grid_columnconfigure(i, weight=1, uniform="esc")
            tarjeta = Tarjeta(fila)
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            tarjeta.grid_columnconfigure(0, weight=1)
            cabecera = ctk.CTkFrame(tarjeta, fg_color="transparent")
            cabecera.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
            ctk.CTkFrame(cabecera, width=10, height=10, corner_radius=5,
                         fg_color=graficos.COLORES_ESCENARIO[i]).pack(side="left", padx=(0, 8))
            nombre = ctk.CTkLabel(cabecera, text="—", font=fuente(13, "bold"), text_color=C["texto"], height=18)
            nombre.pack(side="left")
            valor = ctk.CTkLabel(tarjeta, text="—", font=fuente(22, "bold"), text_color=C["texto"], height=30,
                                 anchor="w")
            valor.grid(row=1, column=0, sticky="ew", padx=16, pady=(4, 0))
            detalle = ctk.CTkLabel(tarjeta, text=" ", font=fuente(11), text_color=C["texto2"], anchor="w",
                                   justify="left")
            detalle.grid(row=2, column=0, sticky="ew", padx=16)
            diferencia = ctk.CTkLabel(tarjeta, text=" ", font=fuente(11, "bold"), text_color=C["texto3"],
                                      anchor="w", justify="left")
            diferencia.grid(row=3, column=0, sticky="ew", padx=16, pady=(2, 12))
            self.tarjetas_esc.append((nombre, valor, detalle, diferencia))
            tarjeta.bind("<Configure>", lambda e, labs=(detalle, diferencia): [
                l.configure(wraplength=max(120, e.width - 36)) for l in labs])

        self.lectura_esc = ctk.CTkLabel(pagina, text=" ", font=fuente(12), text_color=C["texto2"], anchor="w",
                                        justify="left")
        self.lectura_esc.grid(row=2, column=0, sticky="ew", pady=(10, 2))
        pagina.bind("<Configure>", lambda e: self.lectura_esc.configure(wraplength=max(300, e.width - 60)), add="+")

        # Gráfico 5
        tarjeta = Tarjeta(pagina)
        tarjeta.grid(row=3, column=0, sticky="nsew", pady=(6, 12))
        ctk.CTkLabel(tarjeta, text="Gráfico 5 · Comparación de escenarios (media de las jornadas)",
                     font=fuente(13, "bold"), text_color=C["texto"]).pack(anchor="w", padx=16, pady=(12, 0))
        self.figura_esc = graficos.nueva_figura()
        self.lienzo_esc = graficos.LienzoSuave(self.figura_esc, master=tarjeta)
        self.lienzo_esc.get_tk_widget().configure(background=C["tarjeta"], highlightthickness=0,
                                                  width=300, height=180)
        self.lienzo_esc.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=(4, 10))

        # Tabla comparativa
        tabla = Tarjeta(pagina)
        tabla.grid(row=4, column=0, sticky="nsew")
        tabla.grid_columnconfigure(0, weight=1)
        tabla.grid_rowconfigure(1, weight=1)
        cabecera = ctk.CTkFrame(tabla, fg_color="transparent")
        cabecera.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 4))
        ctk.CTkLabel(cabecera, text="Comparación · Δ = diferencia contra la situación actual (pp = puntos porcentuales · * = significativa, IC 95 %)",
                     font=fuente(13, "bold"), text_color=C["texto"]).pack(side="left")
        self.boton_csv_esc = boton_secundario(cabecera, "⤓  Exportar CSV…", self._exportar_escenarios)
        self.boton_csv_esc.pack(side="right")
        self.tabla_esc = ttk.Treeview(tabla, show="headings", style=self.estilo_tabla, height=6)
        self.tabla_esc.tag_configure("probabilidad", background=C["acento_suave"])
        self.tabla_esc.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(0, 12))
        barra = ctk.CTkScrollbar(tabla, command=self.tabla_esc.yview)
        barra.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=(0, 12))
        self.tabla_esc.configure(yscrollcommand=barra.set)

    def _correr_escenarios(self):
        datos = self._datos_validos()
        if datos is None or self.mc_corriendo:
            return
        params, config, reduccion = datos
        try:
            escenarios = escenarios_predefinidos(params, reduccion)
        except ValueError as error:
            self.mostrar_estado(f"Dato no válido: {error}")
            return
        self.mc_corriendo = True
        botones = self.botones_accion + [self.boton_csv_mc, self.boton_csv_esc]
        for boton in botones:
            boton.configure(state="disabled")
        self.progreso.set(0)
        self.mostrar_estado(f"Comparando 3 escenarios × {config.n_replicas} jornadas…")
        inicio = time.time()

        def terminar():
            self.mc_corriendo = False
            self.progreso.set(1)
            for boton in botones:
                boton.configure(state="normal")

        def al_avanzar(hechas, total):
            self.progreso.set(hechas / total)
            self.mostrar_estado(f"Comparando escenarios… {hechas} de {total} jornadas")

        def al_terminar(resultados):
            terminar()
            self.ultimos_escenarios = (params, config, resultados)
            self._mostrar_escenarios(time.time() - inicio)

        def al_fallar(error):
            terminar()
            self.mostrar_estado(f"Error al comparar escenarios: {error}")

        TareaEnSegundoPlano(self.root, al_avanzar, al_terminar, al_fallar).iniciar(
            lambda progreso: montecarlo.comparar_escenarios(escenarios, config, progreso))

    def _mostrar_escenarios(self, segundos):
        params, config, resultados = self.ultimos_escenarios
        nombres = list(resultados)
        base = resultados[nombres[0]]
        n = config.n_replicas
        umbral = params.umbral_espera
        self.subtitulo_esc.configure(
            text=f"{n} jornadas por escenario · las mismas semillas en los 3 ({config.semilla_base} a "
                 f"{config.semilla_base + n - 1}) · así la diferencia se debe al cambio, no al azar",
            text_color=C["texto2"])

        def dif(nombre, clave):
            return montecarlo.diferencia_pareada(resultados[nombre]["replicas"], base["replicas"], clave)

        for i, (nombre, (lab_nombre, lab_valor, lab_detalle, lab_dif)) in enumerate(zip(nombres, self.tarjetas_esc)):
            r = resultados[nombre]["resumen"]
            espera = r["espera_consulta"]["media"]
            lab_nombre.configure(text=nombre)
            lab_valor.configure(text=f"{espera:.1f} min de espera",
                                text_color=C[color_por_nivel(espera, umbral / 2, umbral)])
            lab_detalle.configure(
                text=f"Médicos ocupados {porcentaje(r['utilizacion_medicos']['media'])} · "
                     f"P(espera > {umbral:g} min) {porcentaje(r['espera_mayor_umbral']['media'])}\n"
                     f"Atendidos {r['atendidos']['media']:.1f} · pendientes al cierre {r['pendientes']['media']:.1f}")
            if i == 0:
                lab_dif.configure(text="Base de comparación", text_color=C["texto3"])
            else:
                d = dif(nombre, "espera_consulta")
                texto = (f"{d['media']:+.1f} min vs actual (IC 95 %: {d['ic95_inf']:+.1f} a {d['ic95_sup']:+.1f})"
                         f" · {'significativa' if d['significativa'] else 'no significativa'}")
                lab_dif.configure(text=texto, text_color="#248A3D" if d["significativa"] and d["media"] < 0
                                  else C["texto2"])

        # Lectura automática de los números (la recomendación final la redacta el equipo)
        partes = []
        for nombre in nombres[1:]:
            r = resultados[nombre]["resumen"]
            partes.append(f"«{nombre}» baja la espera de {base['resumen']['espera_consulta']['media']:.1f} a "
                          f"{r['espera_consulta']['media']:.1f} min y deja a los médicos ocupados el "
                          f"{porcentaje(r['utilizacion_medicos']['media'])} del tiempo")
        self.lectura_esc.configure(text="Lectura: " + "; ".join(partes) + ".")

        graficos.dibujar_escenarios(self.figura_esc, resultados, umbral)
        self.lienzo_esc.draw_idle()

        # Tabla: media por escenario + diferencia pareada contra el actual
        cortos = [nombre.split(" (")[0] for nombre in nombres]
        columnas = ["indicador"] + [f"e{i}" for i in range(len(nombres))] + [f"d{i}" for i in range(1, len(nombres))]
        self.tabla_esc.configure(columns=columnas)
        self.tabla_esc.heading("indicador", text="Indicador", anchor="w")
        self.tabla_esc.column("indicador", width=250, minwidth=180, anchor="w", stretch=True)
        for i, corto in enumerate(cortos):
            self.tabla_esc.heading(f"e{i}", text=corto, anchor="e")
            self.tabla_esc.column(f"e{i}", width=105, minwidth=80, anchor="e", stretch=True)
        for i in range(1, len(nombres)):
            self.tabla_esc.heading(f"d{i}", text=f"Δ {cortos[i]}", anchor="e")
            self.tabla_esc.column(f"d{i}", width=125, minwidth=90, anchor="e", stretch=True)
        self.tabla_esc.delete(*self.tabla_esc.get_children())
        for clave in montecarlo.CLAVES_COMPARACION:
            es_pct = clave.startswith("utilizacion") or clave in INDICADORES_BINARIOS
            formato = (lambda v: f"{v * 100:.1f} %") if es_pct else (lambda v: f"{v:.2f}")
            nombre_fila = {"espera_mayor_umbral": f"P(espera prom. consulta > {umbral:g} min)",
                           "hay_pendientes": "P(quedan pendientes al cierre)"}.get(clave, ETIQUETAS.get(clave, clave))
            medias = [formato(resultados[nm]["resumen"][clave]["media"]) for nm in nombres]
            difs = []
            for nombre in nombres[1:]:
                d = dif(nombre, clave)
                signo = "+" if d["media"] > 0 else ""
                valor = f"{d['media'] * 100:.1f} pp" if es_pct else f"{d['media']:.2f}"
                difs.append(f"{signo}{valor}{' *' if d['significativa'] else ''}")
            self.tabla_esc.insert("", "end", values=[nombre_fila] + medias + difs,
                                  tags=("probabilidad",) if clave in INDICADORES_BINARIOS else ())
        self.mostrar_estado(f"Escenarios listos: 3 × {n} jornadas en {segundos:.1f} s")

    def _exportar_escenarios(self):
        if self.ultimos_escenarios is None:
            self.mostrar_estado("Primero compara los escenarios.")
            return
        _, config, resultados = self.ultimos_escenarios
        ruta = filedialog.asksaveasfilename(
            title="Exportar comparación de escenarios", defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=f"escenarios_{config.n_replicas}_jornadas.csv")
        if not ruta:
            return
        montecarlo.guardar_comparacion_csv(resultados, ruta)
        self.mostrar_estado(f"Guardado: {ruta}")

    # ======================================================================= #
    #  Validación (Prueba 1 exacta + Prueba 2 estadística contra YASAI)
    # ======================================================================= #
    def _crear_pagina_validacion(self):
        pagina, self.subtitulo_val = self._nueva_pagina(
            "validacion", "Validación",
            "¿El modelo Python es el mismo que el del Excel con YASAI? (usa los parámetros del Excel)",
            accion=("▶  Validar contra el Excel", self._correr_validacion))
        pagina.grid_columnconfigure(0, weight=1)
        pagina.grid_rowconfigure(2, weight=3, minsize=260)
        pagina.grid_rowconfigure(3, weight=2, minsize=220)

        # Dos tarjetas de veredicto
        fila = ctk.CTkFrame(pagina, fg_color="transparent")
        fila.grid(row=1, column=0, sticky="ew")
        self.veredictos_val = []
        for i, (titulo, explicacion) in enumerate((
                ("Prueba 1 · Misma jornada, mismos tiempos",
                 "Python recibe los tiempos de la hoja «Jornada Ejemplo» y debe dar las mismas horas e indicadores."),
                ("Prueba 2 · Muchas jornadas, Python vs YASAI",
                 "Generadores distintos: se compara la media de cada indicador con una prueba z al 95 %."))):
            fila.grid_columnconfigure(i, weight=1, uniform="val")
            tarjeta = Tarjeta(fila)
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            tarjeta.grid_columnconfigure(1, weight=1)
            icono = ctk.CTkLabel(tarjeta, text="…", width=44, height=44, corner_radius=22, fg_color=C["control"],
                                 font=fuente(20, "bold"), text_color=C["texto3"])
            icono.grid(row=0, column=0, rowspan=3, padx=(16, 12), pady=14)
            ctk.CTkLabel(tarjeta, text=titulo, font=fuente(12, "bold"), text_color=C["texto2"], anchor="w",
                         height=16).grid(row=0, column=1, sticky="ew", padx=(0, 16), pady=(14, 0))
            valor = ctk.CTkLabel(tarjeta, text="—", font=fuente(20, "bold"), text_color=C["texto"], anchor="w",
                                 height=28)
            valor.grid(row=1, column=1, sticky="ew", padx=(0, 16))
            detalle = ctk.CTkLabel(tarjeta, text=explicacion, font=fuente(11), text_color=C["texto2"], anchor="w",
                                   justify="left")
            detalle.grid(row=2, column=1, sticky="ew", padx=(0, 16), pady=(0, 14))
            tarjeta.bind("<Configure>", lambda e, l=detalle: l.configure(wraplength=max(150, e.width - 100)))
            self.veredictos_val.append((icono, valor, detalle))

        # Fila central: tabla de la Prueba 1 | gráfico de la Prueba 2
        centro = ctk.CTkFrame(pagina, fg_color="transparent")
        centro.grid(row=2, column=0, sticky="nsew", pady=(12, 12))
        centro.grid_columnconfigure(0, weight=2, uniform="centro")
        centro.grid_columnconfigure(1, weight=3, uniform="centro")
        centro.grid_rowconfigure(0, weight=1)

        tarjeta = Tarjeta(centro)
        tarjeta.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tarjeta.grid_columnconfigure(0, weight=1)
        tarjeta.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(tarjeta, text="Prueba 1 · Indicadores de la jornada de ejemplo", font=fuente(13, "bold"),
                     text_color=C["texto"]).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 4))
        self.tabla_val1 = ttk.Treeview(tarjeta, show="headings", style=self.estilo_tabla,
                                       columns=("indicador", "excel", "python", "ok"), height=8)
        for col, texto, ancho, ancla in (("indicador", "Indicador", 200, "w"), ("excel", "Excel", 70, "e"),
                                         ("python", "Python", 70, "e"), ("ok", "", 34, "center")):
            self.tabla_val1.heading(col, text=texto, anchor=ancla)
            self.tabla_val1.column(col, width=ancho, minwidth=30, anchor=ancla, stretch=col != "ok")
        self.tabla_val1.tag_configure("dif", background=C["rojo_suave"])
        self.tabla_val1.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))

        tarjeta = Tarjeta(centro)
        tarjeta.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        ctk.CTkLabel(tarjeta, text="Prueba 2 · ¿Cuánto se separa Python de YASAI? (z por indicador)",
                     font=fuente(13, "bold"), text_color=C["texto"]).pack(anchor="w", padx=16, pady=(12, 0))
        self.figura_val = graficos.nueva_figura()
        self.lienzo_val = graficos.LienzoSuave(self.figura_val, master=tarjeta)
        self.lienzo_val.get_tk_widget().configure(background=C["tarjeta"], highlightthickness=0,
                                                  width=300, height=180)
        self.lienzo_val.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=(4, 10))

        # Tabla completa de la Prueba 2
        tabla = Tarjeta(pagina)
        tabla.grid(row=3, column=0, sticky="nsew")
        tabla.grid_columnconfigure(0, weight=1)
        tabla.grid_rowconfigure(1, weight=1)
        cabecera = ctk.CTkFrame(tabla, fg_color="transparent")
        cabecera.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 4))
        ctk.CTkLabel(cabecera, text="Prueba 2 · Media, P5 y P95: Excel (YASAI) vs Python (SimPy)",
                     font=fuente(13, "bold"), text_color=C["texto"]).pack(side="left")
        self.boton_csv_val = boton_secundario(cabecera, "⤓  Exportar CSV…", self._exportar_validacion)
        self.boton_csv_val.pack(side="right")
        columnas = (("indicador", "Indicador", 230, "w"), ("m_excel", "Media Excel", 90, "e"),
                    ("m_python", "Media Python", 95, "e"), ("dif", "Dif. %", 70, "e"), ("z", "z", 60, "e"),
                    ("p5", "P5 Excel / Python", 130, "e"), ("p95", "P95 Excel / Python", 130, "e"),
                    ("veredicto", "Veredicto", 100, "center"))
        self.tabla_val2 = ttk.Treeview(tabla, show="headings", style=self.estilo_tabla,
                                       columns=[c for c, *_ in columnas], height=6)
        for col, texto, ancho, ancla in columnas:
            self.tabla_val2.heading(col, text=texto, anchor=ancla)
            self.tabla_val2.column(col, width=ancho, minwidth=50, anchor=ancla, stretch=True)
        self.tabla_val2.tag_configure("Aceptable", background=C["naranja_suave"])
        self.tabla_val2.tag_configure("Diferente", background=C["rojo_suave"])
        self.tabla_val2.grid(row=1, column=0, sticky="nsew", padx=(12, 0), pady=(0, 12))
        barra = ctk.CTkScrollbar(tabla, command=self.tabla_val2.yview)
        barra.grid(row=1, column=1, sticky="ns", padx=(0, 6), pady=(0, 12))
        self.tabla_val2.configure(yscrollcommand=barra.set)

    def _correr_validacion(self):
        if self.mc_corriendo:
            return
        try:
            datos = validacion.cargar_datos_excel()
        except (OSError, ValueError, KeyError) as error:
            self.mostrar_estado(f"No se pudo leer «{validacion.NOMBRE_DATOS}»: {error}")
            return
        self.mc_corriendo = True
        botones = self.botones_accion + [self.boton_csv_mc, self.boton_csv_esc, self.boton_csv_val]
        for boton in botones:
            boton.configure(state="disabled")
        self.progreso.set(0)
        self.mostrar_estado("Validando contra el Excel…")
        inicio = time.time()

        def terminar():
            self.mc_corriendo = False
            self.progreso.set(1)
            for boton in botones:
                boton.configure(state="normal")

        def trabajo(progreso):
            exacta = validacion.validar_jornada_exacta(datos)
            estadistica = validacion.validar_estadistica(datos, progreso=progreso)
            return exacta, estadistica

        def al_avanzar(hechas, total):
            self.progreso.set(hechas / total)
            self.mostrar_estado(f"Prueba 2: simulando jornadas… {hechas} de {total}")

        def al_terminar(resultado):
            terminar()
            self.ultima_validacion = (datos,) + tuple(resultado)
            self._mostrar_validacion(time.time() - inicio)

        def al_fallar(error):
            terminar()
            self.mostrar_estado(f"Error en la validación: {error}")

        TareaEnSegundoPlano(self.root, al_avanzar, al_terminar, al_fallar).iniciar(trabajo)

    def _poner_veredicto(self, indice, ok, valor, detalle):
        icono, lab_valor, lab_detalle = self.veredictos_val[indice]
        color = "verde" if ok else "rojo"
        icono.configure(text="✓" if ok else "!", fg_color=C[color + "_suave"], text_color=C[color])
        lab_valor.configure(text=valor, text_color=C["texto"])
        lab_detalle.configure(text=detalle)

    def _mostrar_validacion(self, segundos):
        datos, exacta, estadistica = self.ultima_validacion
        yasai = datos["yasai"]
        self.subtitulo_val.configure(
            text=f"Datos: {datos.get('origen', validacion.NOMBRE_DATOS)} · YASAI {yasai['muestra']} jornadas "
                 f"(semilla {yasai['semilla']}) · Python {estadistica['n_python']} jornadas", text_color=C["texto2"])

        # Prueba 1
        iguales = sum(1 for f in exacta["indicadores"] if f["ok"])
        total = len(exacta["indicadores"])
        self._poner_veredicto(
            0, exacta["ok"],
            "Coinciden al 100 %" if exacta["ok"] else f"{iguales} de {total} indicadores iguales",
            f"{exacta['pacientes_python']} de {exacta['pacientes_excel']} pacientes con las mismas horas " +
            ("(sin ninguna diferencia)" if exacta["max_diferencia_tiempos"] < 1e-9 else
             f"(diferencia máx. {exacta['max_diferencia_tiempos']:.1e} min)") +
            f" · {iguales} de {total} indicadores iguales")

        def fmt(clave, v, decimales=3):
            if clave.startswith("utilizacion") or clave in INDICADORES_BINARIOS:
                return f"{v * 100:.1f} %"
            return f"{v:.{decimales}f}"

        def nombre(f):
            return {"espera_mayor_umbral": "P(espera prom. consulta > umbral)",
                    "hay_pendientes": "P(quedan pendientes)"}.get(f["clave"], f["etiqueta"])

        self.tabla_val1.delete(*self.tabla_val1.get_children())
        for f in exacta["indicadores"]:
            self.tabla_val1.insert("", "end", values=(f["etiqueta"], fmt(f["clave"], f["excel"]),
                                                      fmt(f["clave"], f["python"]),
                                                      "✓" if f["ok"] else "✗"),
                                   tags=() if f["ok"] else ("dif",))

        # Prueba 2
        filas = estadistica["filas"]
        comparables = sum(1 for f in filas if f["veredicto"] == "Comparable")
        aceptables = sum(1 for f in filas if f["veredicto"] == "Aceptable")
        self._poner_veredicto(
            1, estadistica["ok"],
            f"{comparables} de {len(filas)} comparables" + (f" · {aceptables} aceptables" if aceptables else ""),
            "Ningún indicador es estadísticamente diferente: los dos modelos equivalen."
            if estadistica["ok"] else "Hay indicadores diferentes (|z| > 3): revisar el modelo.")
        graficos.dibujar_validacion(self.figura_val, filas)
        self.lienzo_val.draw_idle()
        self.tabla_val2.delete(*self.tabla_val2.get_children())
        for f in filas:
            self.tabla_val2.insert("", "end", tags=(f["veredicto"],), values=(
                nombre(f), fmt(f["clave"], f["media_excel"]), fmt(f["clave"], f["media_python"]),
                f"{f['diferencia_pct']:+.1f} %", f"{f['z']:+.2f}",
                "—" if f["clave"] in INDICADORES_BINARIOS else
                f"{fmt(f['clave'], f['p5_excel'], 2)} / {fmt(f['clave'], f['p5_python'], 2)}",
                "—" if f["clave"] in INDICADORES_BINARIOS else
                f"{fmt(f['clave'], f['p95_excel'], 2)} / {fmt(f['clave'], f['p95_python'], 2)}",
                f["veredicto"]))
        self.mostrar_estado(f"Validación lista en {segundos:.1f} s · Comparable: |z| ≤ 1,96 · "
                            "Aceptable: |z| ≤ 3 · por azar 1 de cada 20 puede salir del rango")

    def _exportar_validacion(self):
        if self.ultima_validacion is None:
            self.mostrar_estado("Primero corre la validación.")
            return
        ruta = filedialog.asksaveasfilename(
            title="Exportar validación", defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile="validacion_excel_vs_python.csv")
        if not ruta:
            return
        validacion.guardar_validacion_csv(self.ultima_validacion[2], ruta)
        self.mostrar_estado(f"Guardado: {ruta}")

    # ======================================================================= #
    #  Reacción a cambios de parámetros
    # ======================================================================= #
    def _valores_actuales(self):
        return {clave: var.get() for clave, var in self.valores.items()}

    def _al_cambiar_parametros(self):
        """Refresca los chips de la barra superior, la carga teórica y el recorrido del Inicio."""
        self.desfase_jornada = 0                          # con otros parámetros se vuelve a la semilla base
        if getattr(self, "ultimos_escenarios", None) is not None:
            self.subtitulo_esc.configure(text="Cambiaste parámetros: vuelve a comparar para actualizar.",
                                         text_color=C["naranja"])
        if getattr(self, "ultimo_mc", None) is not None:
            self.subtitulo_mc.configure(text="Cambiaste parámetros: vuelve a correr Monte Carlo para actualizar.",
                                        text_color=C["naranja"])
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
