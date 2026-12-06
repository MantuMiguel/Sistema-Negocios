# Simulador Clínica Salud Integral S.A.C. — Grupo 7

Trabajo final de **Inteligencia de Negocios**: simulación de eventos discretos (SimPy) + Monte Carlo
para responder **¿cuántos médicos necesita la clínica?**

| Parte | Archivo(s) |
|---|---|
| Modelo en Excel con YASAI | `SimulacionYASAI2.0.xlsx` |
| Modelo en Python (SimPy) | `IN/App/modelo.py`, `IN/App/parametros.py` |
| Monte Carlo y CSV | `IN/App/montecarlo.py` |
| Validación Excel vs Python | `IN/App/validacion.py` + `IN/App/Datos Excel.json` |
| App de escritorio (CustomTkinter) | `IN/App/app.py`, `IN/App/estilo.py`, `IN/App/vivo.py` |
| Versión de solo texto | `IN/App/app_simple.py` |

## Cómo ejecutar

```bash
cd IN/App
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Pruebas rápidas:

```bash
python modelo.py        # autoprueba del modelo SimPy
python montecarlo.py    # autoprueba de Monte Carlo
python validacion.py    # Prueba 1 (jornada exacta) y Prueba 2 (1000 jornadas vs YASAI)
```

En **Thonny**: Herramientas → Gestionar paquetes → instalar `simpy`, `matplotlib`, `customtkinter`, `openpyxl`.

## Estado

Ver [PENDIENTES.md](PENDIENTES.md).
