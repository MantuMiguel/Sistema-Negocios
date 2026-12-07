# Contexto del proyecto: Simulador Clínica Salud Integral (Trabajo Final BI, Grupo 7)

> Este archivo es el contexto para Claude Code. Está en la carpeta raíz del proyecto.
> Responde siempre en **español**. Guía de forma **práctica y por pasos**: un cambio a la vez, que el usuario pruebe y luego el siguiente.
> El usuario viene de **Java / Spring Boot**. Las comparaciones con Java ayudan cuando se explica algo de Python.

## 1. De qué trata

Es el trabajo final del curso **Inteligencia de Negocios**, Proyecto 7: **Clínica Salud Integral S.A.C.**
Se simula la atención de pacientes de una clínica (admisión + consulta médica) con **simulación de eventos discretos** para responder la **pregunta gerencial: ¿cuántos médicos necesita la clínica?**

El trabajo tiene tres partes que deben coincidir:
1. **Excel con YASAI**: la simulación en hoja de cálculo. **Ya está terminado.**
2. **Python + SimPy + Monte Carlo**: el mismo modelo en código. **Ya está hecho y validado.**
3. **App de escritorio en Tkinter**: la interfaz para el gerente. **Está incompleta. Es lo que falta.**

El enunciado oficial del profesor está en el Word que acompaña este proyecto. **Ante cualquier duda, manda el Word del profesor.**

## 2. El modelo (parámetros base)

| Elemento | Valor |
|---|---|
| Jornada | 480 min (8 h). Las llegadas se cortan en el min 480; los que ya entraron terminan su atención |
| Entre llegadas | **Exponencial**, media **5 min** (12 pacientes/h, autorizado por el profe; el Word decía 12 min = 5/h). En Python: `expovariate(1/5)` (recibe la **tasa**) |
| Registro en admisión | **Uniforme** 3–7 min |
| Consulta | **Triangular** mín 12 / moda 18 / máx 25. En Python: `triangular(12, 25, 18)` (orden **mín, máx, moda**) |
| Admisión | 1 ventanilla (recurso capacidad 1), cola FIFO |
| Médicos | 2 (recurso capacidad 2), cola FIFO |
| Umbral de espera | 20 min |

**Indicadores:** recibidos, atendidos, espera promedio en admisión, espera promedio para consulta, tiempo promedio en el sistema, cola máxima (admisión y consulta), utilización de los médicos, pendientes al cierre. También hay un indicador extra: **sin iniciar consulta al cierre**.

**3 escenarios a comparar (con las mismas semillas):**
- Situación actual: 2 médicos.
- Un médico más: N + 1 (3 médicos).
- Consulta más corta: se reduce el tiempo de consulta con mejoras operativas.

## 3. Rúbrica (20 puntos), lo relevante

- **Monte Carlo (4 pts):** ≥ 500 jornadas, un `env` de SimPy **nuevo** por réplica y una semilla distinta en cada una. Para cada indicador: media, mediana, desviación estándar, mín, máx, P5 y P95. Además, P(espera consulta > 20 min) y P(quedan pendientes al cierre).
- **App Tkinter (3 pts):** debe permitir cambiar los **recursos** (médicos, ventanillas), los **parámetros** y la **duración de la jornada**, y **exportar a CSV**. Tiene **5 gráficos obligatorios**:
  1. Evolución de las colas en el tiempo.
  2. Espera por etapa (admisión vs consulta).
  3. Utilización de recursos.
  4. Histograma de Monte Carlo.
  5. Comparación de escenarios.
- El profe advierte que el producto **"no debe ser un programa que solamente muestre resultados en consola"**.
- Distribuciones bien usadas (2), explicación del código (2) e interpretación de resultados (2).
- **Entregables:** Excel, informe del Excel, código Python, app Tkinter, resultados de Monte Carlo e informe técnico (comparación Excel/Python + recomendaciones).
- **Exposición de 20 min:** 3 problema, 4 Excel, 5 SimPy, 4 Monte Carlo, 2 escenarios, 2 conclusiones.

## 4. Excel (`SimulacionYASAI.xlsx`), terminado

- Hojas: Parámetros, Simulación (tabla de eventos A–U, 100 pacientes, la columna U es "Sin iniciar consulta al cierre"), Resultados, **Simulation Output 2**, Chart Data 1, Chart Data 2 y **Jornada Ejemplo**.
- **Corrida oficial:** Windows, YASAI 3.0, **1000 jornadas, semilla 456**, "Simulate all sheets", guardada en **Simulation Output 2**.
- **Jornada Ejemplo:** tabla congelada en valores (A1:U101) con sus indicadores calculados por fórmula en B103:C114 (38 recibidos). Tiene el formato que espera `validacion.py`.
- **Resultados oficiales (2 médicos, 1000 jornadas):**

| Indicador | Valor |
|---|---|
| Recibidos (media) | 40,1 |
| Atendidos (media) | 36,9 |
| Espera admisión | 1,7 min |
| Espera consulta | media 8,9 / mediana 6,8 / P95 22,9 min |
| Tiempo en sistema | 33,9 min |
| Utilización médicos | 72,0 % |
| P(espera consulta > 20 min) | 6,9 % |
| P(pendientes al cierre) | 92,8 % |
| Mediana de "sin iniciar al cierre" | 1 |

- Opcional pendiente en Excel: escenario "consulta más corta".

## 5. Código Python actual (carpeta `IN/App`)

| Archivo | Qué hace | Estado |
|---|---|---|
| `parametros.py` | Clase `Parametros` y `escenarios_predefinidos()` | OK |
| `modelo.py` | Modelo SimPy con las **8 funciones que pide el profe, con sus mismos nombres**: `generar_entidades`, `generar_llegadas`, `procesar_entidad`, `generar_tiempo_servicio`, `registrar_resultados`, `ejecutar_simulacion`, `calcular_indicadores`, `ejecutar_montecarlo`. Genera `serie_colas` (colas en el tiempo) | Sólido, **no cambiar nombres** |
| `montecarlo.py` | `ejecutar_montecarlo`, `ConfigMonteCarlo(replicas, semilla)`, `resumen_estadistico`, `CLAVES_RESUMEN`, comparación de escenarios y **exportación a CSV** (`;` y coma decimal, para Excel en español) | Completo |
| `validacion.py` | `extraer_datos_excel()` (Excel → JSON) y `validar_todo()`. **Prueba 1:** misma jornada con los tiempos del Excel, debe coincidir al 100 %. **Prueba 2:** 1000 jornadas de Python vs 1000 de YASAI, comparación estadística | Funciona, con bug de ruta |
| `app.py` | Clase `AppSimple` (Tkinter). Tiene campos de parámetros, 4 botones (`_hacer_jornada`, `_hacer_montecarlo`, `_hacer_escenarios`, `_hacer_validar`) y un cuadro de texto | **Incompleta** |
| `Datos Excel.json` | Datos extraídos del Excel que usa la validación | **Desactualizado** (viene del Excel viejo) |

**Semillas:** una jornada usa la semilla de la ventana (456). Monte Carlo usa 456, 457, 458… Los escenarios usan las mismas semillas para los 3. El JSON **solo** se usa en "Validar vs Excel". Python y Excel tienen generadores distintos: la misma semilla **no** da los mismos números. Por eso existe la Prueba 1, que copia los tiempos.

## 6. Pendientes, en orden

1. **Ruta fija en `validacion.py`**. Hoy dice:
   ```python
   RUTA_DATOS = RUTA_DATOS = r"C:\Users\LAB-USR-LSUR\Desktop\IN\App\Datos Excel.json"
   ```
   Hay que cambiarla a una ruta relativa al archivo:
   ```python
   RUTA_DATOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Datos Excel.json")
   ```
   También hay que corregir el mensaje de error, que busca `'datos_excel.json'` cuando el archivo se llama `Datos Excel.json`.
2. **Regenerar `Datos Excel.json`** con `extraer_datos_excel()` sobre el `SimulacionYASAI.xlsx` final (hoja **Simulation Output 2** + **Jornada Ejemplo**).
3. **Volver a correr `validar_todo()`.** La Prueba 1 debe dar 100 % contra Jornada Ejemplo (38 recibidos) y la Prueba 2 debe dar indicadores comparables.
4. **Agregar `sin_iniciar_al_cierre` a `CLAVES_RESUMEN`** para que aparezca en las tablas de Monte Carlo.
5. **App de escritorio completa:**
   - Los 5 gráficos obligatorios (matplotlib embebido en Tkinter con `FigureCanvasTkAgg`, por ejemplo en pestañas `ttk.Notebook`).
   - Botón **Exportar CSV** conectado a las funciones de `montecarlo.py` (réplicas, resumen y escenarios) con `filedialog`.
   - Campo para la duración de la jornada si no existe.
   - Que no se congele durante Monte Carlo (hilo o `after`) y, si se puede, una barra de progreso.
6. **Detalles menores:** el docstring de `app.py` dice `app_simple.py`, y en `_correr` el parámetro `necesita_datos` no funciona por la precedencia de la tupla (siempre es `True`).

## 7. Decisión abierta: herramientas para la app de escritorio

El profe pide **Tkinter** (está en la rúbrica), así que la base debe seguir siendo Tkinter. Opciones para evaluar con el usuario:
- **Tkinter + ttk + matplotlib**: lo mínimo y seguro, cumple la rúbrica.
- **CustomTkinter** o **ttkbootstrap**: se montan sobre Tkinter y dan un aspecto más moderno. Hay que confirmar que el profe lo acepte como "Tkinter".
- **Empaquetado**: **PyInstaller** para generar un `.exe` en Windows, para la exposición o para la PC del profe.
- Descartadas porque no son Tkinter: PyQt/PySide, Flet, Electron y web.

Antes de reescribir la app, presenta las opciones con pros y contras y **deja que el usuario elija**.

## 8. Reglas de trabajo

- **No cambiar la lógica del modelo** (`modelo.py`) ni los nombres de las 8 funciones: ya están validados contra Excel.
- Después de tocar algo del modelo o de la validación, volver a correr `validar_todo()`.
- La app solo "envuelve" las funciones que ya existen. Separar la interfaz de la lógica.
- Sin rutas absolutas. Todo debe ser relativo a la carpeta del programa (va a correr en otra PC).
- Dependencias: `simpy`, `matplotlib`, `openpyxl` (para extraer el Excel). Mantener un `requirements.txt`.
- Hacer cambios pequeños y explicar qué se cambió y por qué.
