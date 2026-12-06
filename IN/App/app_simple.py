"""
app_simple.py
=============
Ventana SIMPLE (versión provisional) para comprobar que todo el programa está en orden.

Todavía no tiene gráficos: la app completa con ttkbootstrap los agregará.
Solo necesita simpy: usa únicamente Tkinter, que viene con Python.

Qué hace cada botón:
  1. Una jornada     simula un día y muestra sus indicadores y la tabla de pacientes
  2. Monte Carlo     repite la jornada n veces y muestra las estadísticas
  3. Escenarios      compara: situación actual, +1 médico y consulta más corta
  4. Validar vs Excel  repite las dos pruebas de validacion.py (usa los datos del Excel)

Cómo usarla: ejecuta este archivo (F5 en Thonny).
Sin ventana (por ejemplo si Tkinter no está disponible):  python app_simple.py --texto

La lógica vive en las funciones accion_*() (devuelven texto y no tocan la ventana);
la clase AppSimple solo dibuja la ventana y llama a esas funciones.
"""

import io
import os
import sys
import time
from contextlib import redirect_stdout

try:
    import tkinter as tk
    from tkinter import ttk, messagebox
    TK_DISPONIBLE = True
except ImportError:                      # Python sin Tkinter: queda el modo texto
    TK_DISPONIBLE = False

from parametros import Parametros, ConfigMonteCarlo, escenarios_predefinidos, MIN_REPLICAS_TRABAJO
from modelo import ejecutar_simulacion, calcular_indicadores, ETIQUETAS, ResultadoJornada, INDICADORES_BINARIOS
from montecarlo import (ejecutar_montecarlo, resumen_estadistico, tabla_resumen, CLAVES_RESUMEN,
                        comparar_escenarios, tabla_comparativa, diferencia_pareada)
import validacion


# --------------------------------------------------------------------------- #
#  Formato de números
# --------------------------------------------------------------------------- #
CLAVES_PORCENTAJE = ("utilizacion_medicos", "utilizacion_admision") + tuple(INDICADORES_BINARIOS)


def _fmt(clave, valor):
    """Cómo se escribe un valor según el indicador: porcentaje, entero o 2 decimales."""
    if clave in CLAVES_PORCENTAJE:
        return f"{valor * 100:.1f}%"
    if isinstance(valor, int):
        return str(valor)
    return f"{valor:.2f}"


def _linea(titulo, simbolo="="):
    return f"{titulo}\n{simbolo * len(titulo)}\n"


# --------------------------------------------------------------------------- #
#  Acciones: cada una devuelve el TEXTO que se muestra
# --------------------------------------------------------------------------- #
def accion_jornada(params, semilla):
    resultado = ejecutar_simulacion(params, semilla)
    ind = calcular_indicadores(resultado)
    carga = params.carga_teorica()

    texto = _linea(f"UNA JORNADA (semilla {semilla})")
    texto += (f"Carga teórica esperada: admisión {carga['admision']:.1%} | médicos {carga['medicos']:.1%}\n"
              f"El último paciente sale en el minuto {resultado.fin_simulacion:.1f} "
              f"(la jornada cierra en el {params.duracion:g}).\n\n")
    for clave, valor in ind.items():
        if clave in INDICADORES_BINARIOS:
            mostrado = "Sí" if valor else "No"
        else:
            mostrado = _fmt(clave, valor)
        texto += f"  {ETIQUETAS[clave]:<48}{mostrado:>10}\n"

    cortos = ("Paciente", "Llegada", "Ini reg", "Fin reg", "Esp adm", "Ini cons", "Fin cons", "Esp cons", "T sist")
    texto += "\n" + "".join(f"{h:>10}" for h in cortos) + "\n"
    for fila in resultado.a_filas():
        texto += "".join(f"{v:>10}" for v in fila) + "\n"
    return texto


def accion_montecarlo(params, config, progreso=None):
    inicio = time.time()
    replicas = ejecutar_montecarlo(params, config, progreso)
    resumen = resumen_estadistico(replicas)
    segundos = time.time() - inicio

    texto = _linea(f"MONTE CARLO: {config.n_replicas} jornadas (semilla base {config.semilla_base}, {segundos:.1f} s)")
    if not config.cumple_requisito:
        texto += f"AVISO: el trabajo pide como mínimo {MIN_REPLICAS_TRABAJO} jornadas.\n\n"
    encabezados, _ = tabla_resumen(resumen)
    texto += f"{'Indicador':<40}" + "".join(f"{h:>10}" for h in encabezados[1:]) + "\n"
    for clave in CLAVES_RESUMEN:
        s = resumen[clave]
        if clave in INDICADORES_BINARIOS:                 # su media es la probabilidad del evento
            texto += f"{ETIQUETAS[clave]:<40}{_fmt(clave, s['media']):>10}" + f"{'-':>10}" * 6 + "\n"
        else:
            valores = (s["media"], s["mediana"], s["desviacion"], s["minimo"], s["maximo"], s["p5"], s["p95"])
            texto += f"{ETIQUETAS[clave]:<40}" + "".join(f"{_fmt(clave, v):>10}" for v in valores) + "\n"

    p20 = resumen["espera_mayor_umbral"]["media"]
    pend = resumen["hay_pendientes"]["media"]
    texto += (f"\nLectura rápida:\n"
              f"  - En el {p20:.1%} de las jornadas la espera promedio para consulta supera {params.umbral_espera:g} min.\n"
              f"  - En el {pend:.1%} de las jornadas queda al menos un paciente pendiente al cierre.\n"
              f"  - Utilización de médicos: {resumen['utilizacion_medicos']['media']:.1%} "
              f"(admisión: {resumen['utilizacion_admision']['media']:.1%}) -> el cuello de botella es "
              f"{'la consulta médica' if resumen['utilizacion_medicos']['media'] > resumen['utilizacion_admision']['media'] else 'la admisión'}.\n")
    return texto


def accion_escenarios(params, config, reduccion, progreso=None):
    escenarios = escenarios_predefinidos(params, reduccion)
    resultados = comparar_escenarios(escenarios, config, progreso)
    nombres = list(resultados.keys())

    texto = _linea(f"ESCENARIOS: {config.n_replicas} jornadas cada uno, mismas semillas")
    encabezados, filas = tabla_comparativa(resultados)
    texto += f"{'Indicador':<40}" + "".join(f"{n:>24}" for n in nombres) + "\n"
    claves = [c for c in CLAVES_RESUMEN if c in {  # mismo orden que las tablas, solo los comparados
        "atendidos", "pendientes", "espera_admision", "espera_consulta", "tiempo_sistema",
        "cola_max_consulta", "utilizacion_medicos", "espera_mayor_umbral", "hay_pendientes"}]
    for clave in claves:
        texto += f"{ETIQUETAS[clave]:<40}" + "".join(
            f"{_fmt(clave, resultados[n]['resumen'][clave]['media']):>24}" for n in nombres) + "\n"

    texto += "\nCambio frente a la situación actual (jornada contra jornada, IC 95 %):\n"
    base = resultados[nombres[0]]["replicas"]
    for nombre in nombres[1:]:
        d = diferencia_pareada(resultados[nombre]["replicas"], base, "espera_consulta")
        texto += (f"  {nombre}: espera para consulta {d['media']:+.2f} min "
                  f"(de {d['ic95_inf']:+.2f} a {d['ic95_sup']:+.2f})"
                  f"{' -> diferencia real' if d['significativa'] else ' -> no concluyente'}\n")
    return texto


def accion_validar(progreso=None):
    if not os.path.exists(validacion.RUTA_DATOS):
        return f"No encuentro '{validacion.NOMBRE_DATOS}' en la carpeta del programa.\n"
    datos = validacion.cargar_datos_excel()
    salida = io.StringIO()
    with redirect_stdout(salida):                       # las funciones imprimir_* escriben con print()
        exacta = validacion.validar_jornada_exacta(datos)
        validacion.imprimir_validacion_exacta(exacta)
        print()
        estadistica = validacion.validar_estadistica(datos, progreso=progreso)
        validacion.imprimir_validacion_estadistica(estadistica)
    texto = _linea("VALIDACIÓN CONTRA EXCEL (usa los parámetros del Excel, no los de la ventana)")
    return texto + salida.getvalue()


# --------------------------------------------------------------------------- #
#  Ventana
# --------------------------------------------------------------------------- #
CAMPOS = (                       # (clave en Parametros, texto, valor inicial)
    ("duracion", "Duración de la jornada (min)", "480"),
    ("media_entre_llegadas", "Media entre llegadas (min)", "12"),
    ("registro_min", "Registro: mínimo (min)", "3"),
    ("registro_max", "Registro: máximo (min)", "7"),
    ("consulta_min", "Consulta: mínimo (min)", "12"),
    ("consulta_moda", "Consulta: moda (min)", "18"),
    ("consulta_max", "Consulta: máximo (min)", "25"),
    ("n_ventanillas", "Ventanillas de admisión", "1"),
    ("n_medicos", "Médicos", "2"),
    ("umbral_espera", "Umbral de espera (min)", "20"),
)


class AppSimple:
    def __init__(self, root):
        self.root = root
        root.title("Clínica Salud Integral - Simulador (versión simple)")
        root.geometry("1180x720")

        # ---------------- Panel izquierdo: parámetros ---------------- #
        izquierda = ttk.Frame(root, padding=10)
        izquierda.pack(side="left", fill="y")

        marco = ttk.LabelFrame(izquierda, text="Parámetros del sistema", padding=8)
        marco.pack(fill="x")
        self.entradas = {}
        for fila, (clave, texto, inicial) in enumerate(CAMPOS):
            ttk.Label(marco, text=texto).grid(row=fila, column=0, sticky="w", pady=2)
            entrada = ttk.Entry(marco, width=9, justify="right")
            entrada.insert(0, inicial)
            entrada.grid(row=fila, column=1, padx=(8, 0), pady=2)
            self.entradas[clave] = entrada

        marco2 = ttk.LabelFrame(izquierda, text="Experimento", padding=8)
        marco2.pack(fill="x", pady=(10, 0))
        self.entradas_extra = {}
        extras = (("n_replicas", "Jornadas (Monte Carlo)", "1000"),
                  ("semilla_base", "Semilla base", "456"),
                  ("reduccion", "Escenario 3: consulta -% ", "20"))
        for fila, (clave, texto, inicial) in enumerate(extras):
            ttk.Label(marco2, text=texto).grid(row=fila, column=0, sticky="w", pady=2)
            entrada = ttk.Entry(marco2, width=9, justify="right")
            entrada.insert(0, inicial)
            entrada.grid(row=fila, column=1, padx=(8, 0), pady=2)
            self.entradas_extra[clave] = entrada

        self.botones = []
        for texto, comando in (("1. Una jornada", self._hacer_jornada),
                               ("2. Monte Carlo", self._hacer_montecarlo),
                               ("3. Escenarios", self._hacer_escenarios),
                               ("4. Validar vs Excel", self._hacer_validar)):
            boton = ttk.Button(izquierda, text=texto, command=comando)
            boton.pack(fill="x", pady=(8, 0))
            self.botones.append(boton)
        self.boton_restaurar = ttk.Button(izquierda, text="Restaurar valores del Excel", command=self._restaurar)
        self.boton_restaurar.pack(fill="x", pady=(14, 0))

        self.barra = ttk.Progressbar(izquierda, orient="horizontal", mode="determinate", maximum=100)
        self.barra.pack(fill="x", pady=(14, 0))
        self.estado = ttk.Label(izquierda, text="Listo.", wraplength=280)
        self.estado.pack(fill="x", pady=(4, 0))

        # ---------------- Panel derecho: resultados ---------------- #
        derecha = ttk.Frame(root, padding=(0, 10, 10, 10))
        derecha.pack(side="left", fill="both", expand=True)
        self.salida = tk.Text(derecha, wrap="none", font=("Courier New", 9), state="disabled")
        barra_y = ttk.Scrollbar(derecha, orient="vertical", command=self.salida.yview)
        barra_x = ttk.Scrollbar(derecha, orient="horizontal", command=self.salida.xview)
        self.salida.configure(yscrollcommand=barra_y.set, xscrollcommand=barra_x.set)
        barra_y.pack(side="right", fill="y")
        barra_x.pack(side="bottom", fill="x")
        self.salida.pack(side="left", fill="both", expand=True)

        self._mostrar("Elige un botón de la izquierda.\n\n"
                      "  1. Una jornada      -> un día simulado, con sus indicadores y pacientes\n"
                      "  2. Monte Carlo      -> estadísticas de muchas jornadas\n"
                      "  3. Escenarios       -> compara 2 médicos, 3 médicos y consulta más corta\n"
                      "  4. Validar vs Excel -> comprueba que Python equivale al Excel con YASAI\n")

    # ---------------- Lectura de datos de la ventana ---------------- #
    def _leer_parametros(self):
        return Parametros.desde_dict({clave: e.get() for clave, e in self.entradas.items()})

    def _leer_config(self):
        try:
            n = int(float(self.entradas_extra["n_replicas"].get().replace(",", ".")))
            semilla = int(float(self.entradas_extra["semilla_base"].get().replace(",", ".")))
        except ValueError:
            raise ValueError("Las jornadas y la semilla deben ser números enteros.") from None
        return ConfigMonteCarlo(n_replicas=n, semilla_base=semilla)

    def _leer_reduccion(self):
        try:
            porcentaje = float(self.entradas_extra["reduccion"].get().replace(",", "."))
        except ValueError:
            raise ValueError("La reducción de la consulta debe ser un número (por ejemplo 20).") from None
        return porcentaje / 100.0

    # ---------------- Utilidades de la ventana ---------------- #
    def _mostrar(self, texto):
        self.salida.configure(state="normal")
        self.salida.delete("1.0", "end")
        self.salida.insert("1.0", texto)
        self.salida.configure(state="disabled")

    def _bloquear(self, bloqueado):
        estado = "disabled" if bloqueado else "normal"
        for boton in self.botones + [self.boton_restaurar]:
            boton.configure(state=estado)

    def _progreso(self, hechas, total):
        if hechas % 10 == 0 or hechas == total:           # no refrescar en cada jornada: sería más lento
            self.barra["value"] = 100.0 * hechas / total
            self.estado.configure(text=f"Simulando... {hechas} de {total}")
            self.root.update()

    def _restaurar(self):
        for clave, _, inicial in CAMPOS:
            self.entradas[clave].delete(0, "end")
            self.entradas[clave].insert(0, inicial)
        for clave, valor in (("n_replicas", "1000"), ("semilla_base", "456"), ("reduccion", "20")):
            self.entradas_extra[clave].delete(0, "end")
            self.entradas_extra[clave].insert(0, valor)
        self.estado.configure(text="Valores del Excel restaurados.")

    def _correr(self, funcion, necesita_datos=True):
        """Lee la ventana, ejecuta la acción, muestra el resultado y atrapa los errores.

        necesita_datos=False: la acción no usa los campos de la ventana (por ejemplo la
        validación, que toma los parámetros del Excel), así que no se leen ni se validan.
        """
        try:
            # Ojo con la precedencia: antes el 'if' solo afectaba al último elemento de la tupla.
            if necesita_datos:
                datos = (self._leer_parametros(), self._leer_config(), self._leer_reduccion())
            else:
                datos = (None, None, None)
        except ValueError as error:
            messagebox.showerror("Dato no válido", str(error))
            return
        self._bloquear(True)
        self.barra["value"] = 0
        try:
            inicio = time.time()
            texto = funcion(*datos)
            self._mostrar(texto)
            self.estado.configure(text=f"Terminado en {time.time() - inicio:.1f} s.")
        except tk.TclError:
            return                                         # se cerró la ventana mientras corría
        except Exception as error:                         # cualquier otro problema se muestra, no se pierde
            messagebox.showerror("Error al simular", f"{type(error).__name__}: {error}")
            self.estado.configure(text="Hubo un error.")
        finally:
            try:
                self._bloquear(False)
                self.barra["value"] = 0
            except tk.TclError:
                pass

    # ---------------- Botones ---------------- #
    def _hacer_jornada(self):
        self._correr(lambda params, config, red: accion_jornada(params, config.semilla_base))

    def _hacer_montecarlo(self):
        self._correr(lambda params, config, red: accion_montecarlo(params, config, self._progreso))

    def _hacer_escenarios(self):
        self._correr(lambda params, config, red: accion_escenarios(params, config, red, self._progreso))

    def _hacer_validar(self):
        self._correr(lambda params, config, red: accion_validar(self._progreso), necesita_datos=False)


# --------------------------------------------------------------------------- #
#  Modo texto y arranque
# --------------------------------------------------------------------------- #
def modo_texto():
    """Ejecuta las cuatro acciones con los valores del Excel y las imprime (sin ventana)."""
    params = Parametros()
    config = ConfigMonteCarlo(n_replicas=500, semilla_base=456)
    print(accion_jornada(params, config.semilla_base))
    print(accion_montecarlo(params, config))
    print(accion_escenarios(params, config, 0.20))
    print(accion_validar())


def main():
    if "--texto" in sys.argv or not TK_DISPONIBLE:
        if not TK_DISPONIBLE:
            print("Tkinter no está disponible en este Python: se ejecuta el modo texto.\n")
        modo_texto()
        return
    raiz = tk.Tk()
    AppSimple(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()