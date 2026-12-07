"""
Íconos y logo dibujados con Pillow (se ven iguales en macOS y Windows).

Los símbolos Unicode (▶ ▦ ⇄) cambian de tamaño y grosor según la fuente de cada sistema;
dibujarlos asegura que la barra lateral quede alineada en cualquier PC.
"""

import customtkinter as ctk
from PIL import Image, ImageDraw

ESCALA = 4          # se dibuja 4 veces más grande y se reduce: bordes suaves


def _lienzo(tam):
    t = tam * ESCALA
    return Image.new("RGBA", (t, t), (0, 0, 0, 0)), t


def _reducir(imagen, tam):
    return imagen.resize((tam * 2, tam * 2), Image.LANCZOS)        # 2x para pantallas Retina


def _dibujar(nombre, color, tam):
    imagen, t = _lienzo(tam)
    d = ImageDraw.Draw(imagen)
    g = max(2, round(t * 0.09))                    # grosor de línea
    m = t * 0.14                                   # margen

    if nombre == "vivo":                           # triángulo de reproducir
        d.polygon([(t * 0.30, t * 0.18), (t * 0.30, t * 0.82), (t * 0.84, t * 0.50)], fill=color)
    elif nombre == "jornada":                      # tablero: 4 cuadros
        c = (t - 2 * m - g) / 2
        for i in range(2):
            for j in range(2):
                x, y = m + i * (c + g), m + j * (c + g)
                d.rounded_rectangle([x, y, x + c, y + c], radius=t * 0.06, outline=color, width=g)
    elif nombre == "montecarlo":                   # histograma: barras de distinta altura
        ancho = (t - 2 * m) / 4.2
        for i, alto in enumerate((0.35, 0.72, 0.52, 0.25)):
            x = m + i * ancho * 1.07
            d.rounded_rectangle([x, t - m - (t - 2 * m) * alto, x + ancho * 0.8, t - m], radius=t * 0.04, fill=color)
    elif nombre == "escenarios":                   # dos flechas opuestas
        y1, y2 = t * 0.35, t * 0.65
        d.line([(m, y1), (t - m, y1)], fill=color, width=g)
        d.polygon([(t - m, y1), (t - m - t * 0.2, y1 - t * 0.14), (t - m - t * 0.2, y1 + t * 0.14)], fill=color)
        d.line([(m, y2), (t - m, y2)], fill=color, width=g)
        d.polygon([(m, y2), (m + t * 0.2, y2 - t * 0.14), (m + t * 0.2, y2 + t * 0.14)], fill=color)
    elif nombre == "validacion":                   # círculo con check
        d.ellipse([m, m, t - m, t - m], outline=color, width=g)
        d.line([(t * 0.32, t * 0.52), (t * 0.45, t * 0.65), (t * 0.69, t * 0.38)], fill=color, width=g,
               joint="curve")
    elif nombre == "inicio":                       # círculo con "i"
        d.ellipse([m, m, t - m, t - m], outline=color, width=g)
        d.ellipse([t * 0.46, t * 0.29, t * 0.54, t * 0.37], fill=color)
        d.line([(t * 0.5, t * 0.45), (t * 0.5, t * 0.71)], fill=color, width=g)
    return _reducir(imagen, tam)


def icono(nombre, color, tam=18):
    """CTkImage del ícono de una sección (color: '#RRGGBB')."""
    imagen = _dibujar(nombre, color, tam)
    return ctk.CTkImage(light_image=imagen, dark_image=imagen, size=(tam, tam))


def logo(tam=36, color="#0A84FF"):
    """Cuadro redondeado con un pulso cardíaco (electrocardiograma) en blanco."""
    imagen, t = _lienzo(tam)
    d = ImageDraw.Draw(imagen)
    d.rounded_rectangle([0, 0, t - 1, t - 1], radius=t * 0.26, fill=color)
    puntos = [(0.16, 0.54), (0.34, 0.54), (0.42, 0.34), (0.52, 0.72), (0.60, 0.44), (0.66, 0.54), (0.84, 0.54)]
    d.line([(x * t, y * t) for x, y in puntos], fill="white", width=round(t * 0.075), joint="curve")
    for x, y in (puntos[0], puntos[-1]):            # extremos redondeados
        r = t * 0.037
        d.ellipse([x * t - r, y * t - r, x * t + r, y * t + r], fill="white")
    imagen = _reducir(imagen, tam)
    return ctk.CTkImage(light_image=imagen, dark_image=imagen, size=(tam, tam))
