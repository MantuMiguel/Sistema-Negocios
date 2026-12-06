"""
Unidad de tiempo: todos los tiempos están en MINUTOS.
"""

from dataclasses import dataclass, fields, replace, asdict


#  Parámetros del sistema
@dataclass(frozen=True)
class Parametros:

    # --- Jornada minutos (8 horas) ---------------------------------------- #
    duracion: float = 480.0             

    # --- Llegadas: distribución exponencial ------------------------------- #
    # 5 pacientes x hora = 1 paciente cada 12 minutos en promedio.
    media_entre_llegadas: float = 12.0

    # --- Registro (ventanilla de admisión): distribución uniforme ---------- #
    registro_min: float = 3.0
    registro_max: float = 7.0

    # --- Consulta médica: distribución triangular -------------------------- #
    consulta_min: float = 12.0
    consulta_moda: float = 18.0
    consulta_max: float = 25.0

    # --- Recursos ---------------------------------------------------------- #
    n_ventanillas: int = 1
    n_medicos: int = 2

    # --- Mejora operativa (escenario 3) ------------------------------------ #
    # 1.0 = sin cambio. 0.8 = la consulta dura 20 % menos.
    factor_consulta: float = 1.0

    # --- Indicador de riesgo ------------------------------------------------ #
    umbral_espera: float = 20.0


    #  Validación: se ejecuta automáticamente al crear el objeto
    def __post_init__(self):
        if self.duracion <= 0:
            raise ValueError("La duración de la jornada debe ser mayor que 0.")
        if self.media_entre_llegadas <= 0:
            raise ValueError("El tiempo medio entre llegadas debe ser mayor que 0.")
        if self.registro_min < 0 or self.registro_min > self.registro_max:
            raise ValueError("Registro: el mínimo debe ser >= 0 y no puede superar al máximo.")
        if not (0 <= self.consulta_min <= self.consulta_moda <= self.consulta_max):
            raise ValueError("Consulta: debe cumplirse mínimo <= moda <= máximo.")
        if self.consulta_min == self.consulta_max:
            raise ValueError("Consulta: el mínimo y el máximo no pueden ser iguales.")
        for nombre in ("n_ventanillas", "n_medicos"):
            valor = getattr(self, nombre)
            if not isinstance(valor, int) or valor < 1:
                raise ValueError(f"{nombre} debe ser un número entero mayor o igual que 1.")
        if self.factor_consulta <= 0:
            raise ValueError("El factor de consulta debe ser mayor que 0 (1.0 = sin cambio).")
        if self.umbral_espera < 0:
            raise ValueError("El umbral de espera no puede ser negativo.")


    #  Valores derivados (los usan el modelo y la interfaz)
    @property
    def consulta_triangular(self):
        f = self.factor_consulta
        return (self.consulta_min * f, self.consulta_moda * f, self.consulta_max * f)

    @property
    def media_registro(self):
        """Promedio de una uniforme(a, b): (a + b) / 2."""
        return (self.registro_min + self.registro_max) / 2

    @property
    def media_consulta(self):
        """Promedio de una triangular(a, c, b): (a + c + b) / 3."""
        minimo, moda, maximo = self.consulta_triangular
        return (minimo + moda + maximo) / 3

    def carga_teorica(self):
        """
        rho = tiempo de servicio promedio / (tiempo entre llegadas x servidores)

        Si rho >= 1. el sistema se satura y las colas crecen sin control."""
        return {
            "admision": self.media_registro / (self.media_entre_llegadas * self.n_ventanillas),
            "medicos": self.media_consulta / (self.media_entre_llegadas * self.n_medicos),
        }


    #  Utilidades para crear variantes y para la interfaz
    def con(self, **cambios):
        return replace(self, **cambios)

    def a_dict(self):
        return asdict(self)

    @classmethod
    def desde_dict(cls, datos):
        convertidos = {}
        for campo in fields(cls):
            if campo.name not in datos:
                continue                      # se usa el valor por defecto
            bruto = datos[campo.name]
            try:
                numero = float(str(bruto).strip().replace(",", "."))
            except ValueError:
                raise ValueError(f"'{bruto}' no es un número válido en «{campo.name}».") from None
            if campo.type is int:
                if numero != int(numero):
                    raise ValueError(f"«{campo.name}» debe ser un número entero.")
                numero = int(numero)
            convertidos[campo.name] = numero
        return cls(**convertidos)



#  Configuración del experimento Monte Carlo
MIN_REPLICAS_TRABAJO = 500     # pide 500 jornadas como mínimo


@dataclass(frozen=True)
class ConfigMonteCarlo:

    n_replicas: int = 1000          # jornadas simuladas
    semilla_base: int = 456         # la réplica i usa la semilla (semilla_base + i)

    def __post_init__(self):
        if not isinstance(self.n_replicas, int) or self.n_replicas < 1:
            raise ValueError("El número de réplicas debe ser un entero mayor o igual que 1.")
        if not isinstance(self.semilla_base, int):
            raise ValueError("La semilla debe ser un número entero.")

    @property
    def cumple_requisito(self):
        return self.n_replicas >= MIN_REPLICAS_TRABAJO



#  Escenarios que pide el trabajo
def escenarios_predefinidos(base, reduccion_consulta=0.20):
    if not 0 < reduccion_consulta < 1:
        raise ValueError("La reducción de la consulta debe estar entre 0 y 1 (por ejemplo 0.20).")
    porcentaje = round(reduccion_consulta * 100)
    return {
        f"Actual ({base.n_medicos} médicos)": base,
        f"+1 médico ({base.n_medicos + 1})": base.con(n_medicos=base.n_medicos + 1),
        f"Consulta -{porcentaje} %": base.con(
            factor_consulta=base.factor_consulta * (1 - reduccion_consulta)
        ),
    }


# --------------------------------------------------------------------------- #
#  Prueba rápida: ejecuta este archivo directamente (F5 en Thonny)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    base = Parametros()
    print("Parámetros por defecto (iguales a los del Excel):")
    for nombre, valor in base.a_dict().items():
        print(f"  {nombre:<22} {valor}")

    carga = base.carga_teorica()
    print(f"\nCarga teórica admisión: {carga['admision']:.1%}   médicos: {carga['medicos']:.1%}")
    print(f"Media de consulta: {base.media_consulta:.2f} min | Media de registro: {base.media_registro:.2f} min")

    print("\nEscenarios:")
    for nombre, p in escenarios_predefinidos(base).items():
        print(f"  {nombre:<22} médicos={p.n_medicos}  consulta={tuple(round(x, 2) for x in p.consulta_triangular)}"
              f"  carga médicos={p.carga_teorica()['medicos']:.1%}")

    print("\nDesde textos de la interfaz (acepta coma decimal):")
    print(" ", Parametros.desde_dict({"media_entre_llegadas": "10,5", "n_medicos": "3"}).media_entre_llegadas)

    print("\nValidaciones (deben mostrar un error cada una):")
    pruebas = [
        lambda: base.con(consulta_moda=30),                       # moda fuera del rango
        lambda: base.con(n_medicos=0),                            # sin médicos
        lambda: Parametros.desde_dict({"n_medicos": "2,5"}),      # no es entero
        lambda: Parametros.desde_dict({"duracion": "abc"}),       # no es número
        lambda: ConfigMonteCarlo(n_replicas=0),                   # réplicas inválidas
    ]
    for prueba in pruebas:
        try:
            prueba()
            print("  ERROR: no se detectó el problema")
        except ValueError as error:
            print("  OK ->", error)

    print("\n¿1000 réplicas cumplen el mínimo del trabajo?", ConfigMonteCarlo().cumple_requisito)