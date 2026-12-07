"""Dashboard EN VIVO: panel lateral que acompaña a la simulación (estilo "centro de control").

Mientras la jornada se reproduce en vivo.py, este panel pregunta cada cierto tiempo
"¿en qué minuto vamos?" y actualiza sus gráficos y la tabla solo hasta ese minuto.

Rendimiento: dibujar un gráfico de matplotlib cuesta ~30-60 ms. Para que la animación
no se trabe, en cada "tic" se redibuja UN solo gráfico (por turnos) y solo si el minuto cambió.
"""

import tkinter as tk
from tkinter import ttk

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

import graficos
from estilo import C, fuente, Tarjeta
from vivo import asignar_servidores

TIC_MS = 250                 # cada cuánto se revisa el minuto de la reproducción
ANCHO_PANEL = 400


class PanelEnVivo(ctk.CTkFrame):

    def __init__(self, master, obtener_minuto, estilo_tabla, al_ocultar=None):
        super().__init__(master, fg_color=C["fondo"], width=ANCHO_PANEL, corner_radius=0)
        self.grid_propagate(False)
        self.obtener_minuto = obtener_minuto
        self.resultado = None
        self.medico_de = {}
        self._turno = 0
        self._minuto_dibujado = {}
        self.grid_columnconfigure(0, weight=1)
        graficos.preparar_estilo()

        cabecera = ctk.CTkFrame(self, fg_color="transparent")
        cabecera.grid(row=0, column=0, sticky="ew", padx=14, pady=(18, 6))
        ctk.CTkLabel(cabecera, text="Dashboard en vivo", font=fuente(17, "bold"),
                     text_color=C["texto"]).pack(side="left")
        if al_ocultar:
            ctk.CTkButton(cabecera, text="Ocultar ›", width=70, height=26, corner_radius=8, font=fuente(12),
                          fg_color=C["control"], hover_color=C["borde"], text_color=C["texto"],
                          command=al_ocultar).pack(side="right")
        self.etiqueta_minuto = ctk.CTkLabel(self, text="", font=fuente(12), text_color=C["texto2"], anchor="w")
        self.etiqueta_minuto.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))

        # Indicadores rápidos (lo que antes mostraba el panel de vidrio)
        fila_kpi = ctk.CTkFrame(self, fg_color="transparent")
        fila_kpi.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.kpis = {}
        for i, (clave, titulo) in enumerate((("sala", "En sala"), ("espera", "Espera prom."),
                                             ("cola_max", "Cola máx."), ("pendientes", "Pendientes"))):
            tarjeta = Tarjeta(fila_kpi, corner_radius=10)
            tarjeta.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            fila_kpi.grid_columnconfigure(i, weight=1, uniform="kpi")
            ctk.CTkLabel(tarjeta, text=titulo, font=fuente(11), text_color=C["texto2"]).pack(anchor="w", padx=10, pady=(6, 0))
            valor = ctk.CTkLabel(tarjeta, text="—", font=fuente(18, "bold"), text_color=C["texto"])
            valor.pack(anchor="w", padx=10, pady=(0, 6))
            self.kpis[clave] = valor

        self.figuras = {}
        for fila, (clave, titulo, alto, peso) in enumerate((("flujo", "Pacientes: llegaron y atendidos", 140, 3),
                                                             ("donas", "Ocupación de los médicos", 160, 4),
                                                             ("colas", "Colas en el tiempo", 120, 3)), start=3):
            tarjeta = Tarjeta(self)
            tarjeta.grid(row=fila, column=0, sticky="nsew", padx=12, pady=(0, 8))
            self.grid_rowconfigure(fila, weight=peso)
            ctk.CTkLabel(tarjeta, text=titulo, font=fuente(12, "bold"), text_color=C["texto"]).pack(
                anchor="w", padx=12, pady=(8, 0))
            figura = Figure(figsize=(3.6, 1.6), dpi=100, facecolor=C["tarjeta"], layout="constrained")
            lienzo = FigureCanvasTkAgg(figura, master=tarjeta)
            lienzo.get_tk_widget().configure(background=C["tarjeta"], highlightthickness=0, width=200, height=alto)
            lienzo.get_tk_widget().pack(fill="both", expand=True, padx=6, pady=(0, 8))
            self.figuras[clave] = (figura, lienzo)

        tarjeta = Tarjeta(self)
        tarjeta.grid(row=6, column=0, sticky="nsew", padx=12, pady=(0, 14))
        self.grid_rowconfigure(6, weight=2)
        ctk.CTkLabel(tarjeta, text="Rendimiento por médico", font=fuente(12, "bold"),
                     text_color=C["texto"]).pack(anchor="w", padx=12, pady=(8, 2))
        columnas = (("medico", "Médico", 90), ("estado", "Estado", 100), ("atendidos", "Atendidos", 80),
                    ("ocupacion", "Ocupación", 80))
        self.tabla = ttk.Treeview(tarjeta, columns=[c[0] for c in columnas], show="headings", style=estilo_tabla,
                                  height=3)
        for clave, titulo, ancho in columnas:
            self.tabla.heading(clave, text=titulo, anchor="w" if clave in ("medico", "estado") else "e")
            self.tabla.column(clave, width=ancho, minwidth=50, anchor="w" if clave in ("medico", "estado") else "e")
        self.tabla.tag_configure("ocupado", foreground="#248A3D")
        self.tabla.pack(fill="both", expand=True, padx=8, pady=(0, 10))

        self.after(TIC_MS, self._tic)

    # ------------------------------------------------------------------ datos
    def cargar(self, resultado):
        """Nueva jornada (otra semilla o más médicos): se reinicia el panel."""
        self.resultado = resultado
        p = resultado.params
        self.medico_de = asignar_servidores(resultado.pacientes, "inicio_consulta", "fin_consulta", p.n_medicos)
        self._minuto_dibujado.clear()
        t = self.obtener_minuto()
        for clave in self.figuras:
            self._dibujar(clave, t)
        self._actualizar_tabla(t)

    # ------------------------------------------------------- bucle de refresco
    def _tic(self):
        try:
            if self.resultado is not None and self.winfo_ismapped():
                t = round(self.obtener_minuto(), 1)
                claves = list(self.figuras)
                clave = claves[self._turno % len(claves)]
                self._turno += 1
                if self._minuto_dibujado.get(clave) != t:
                    self._dibujar(clave, t)
                self._actualizar_tabla(t)
        finally:
            self.after(TIC_MS, self._tic)

    def _dibujar(self, clave, t):
        res = self.resultado
        figura, lienzo = self.figuras[clave]
        if clave == "flujo":
            graficos.dibujar_flujo_vivo(figura, res, t)
        elif clave == "donas":
            graficos.dibujar_donas_vivo(figura, res, t, graficos.estado_medicos(res, t, self.medico_de))
        else:
            graficos.dibujar_colas_vivo(figura, res, t)
        lienzo.draw_idle()
        self._minuto_dibujado[clave] = t

    def _actualizar_tabla(self, t):
        res = self.resultado
        hora = 8 * 60 + t
        estado = ("Abierto" if t < res.params.duracion else
                  "Cerrado, terminando consultas" if t < res.fin_simulacion else "Jornada terminada")
        self.etiqueta_minuto.configure(text=f"{int(hora // 60) % 24:02d}:{int(hora % 60):02d}  ·  "
                                            f"minuto {t:.0f}  ·  {estado}")
        self._actualizar_kpis(t)
        filas = graficos.estado_medicos(res, t, self.medico_de)
        hijos = self.tabla.get_children()
        if len(hijos) != len(filas):
            self.tabla.delete(*hijos)
            hijos = [self.tabla.insert("", "end", values=("", "", "", "")) for _ in filas]
        for k, (iid, (ocupado, atendidos, fraccion)) in enumerate(zip(hijos, filas)):
            self.tabla.item(iid, values=(f"Médico {k + 1}", "● Atendiendo" if ocupado else "○ Libre",
                                         atendidos, f"{fraccion:.0%}"),
                            tags=("ocupado",) if ocupado else ())

    def _actualizar_kpis(self, t):
        res, p = self.resultado, self.resultado.params
        pac = res.pacientes
        en_sala = sum(1 for x in pac if x.fin_registro <= t < x.inicio_consulta)
        empezaron = [x.espera_consulta for x in pac if x.inicio_consulta <= t]
        espera = sum(empezaron) / len(empezaron) if empezaron else 0.0
        cola_max = max((fila[4] for fila in res.serie_colas if fila[0] <= t), default=0)
        pendientes = sum(1 for x in pac if x.fin_consulta > p.duracion) if t >= p.duracion else None
        color_espera = C["rojo"] if espera > p.umbral_espera else (C["naranja"] if espera > p.umbral_espera / 2
                                                                   else C["texto"])
        self.kpis["sala"].configure(text=str(en_sala), text_color=C["naranja"] if en_sala >= 3 else C["texto"])
        self.kpis["espera"].configure(text=f"{espera:.1f} min", text_color=color_espera)
        self.kpis["cola_max"].configure(text=str(cola_max))
        self.kpis["pendientes"].configure(text="—" if pendientes is None else str(pendientes),
                                          text_color=C["naranja"] if pendientes else C["texto"])
