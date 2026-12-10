"""Imágenes de gráficos para enviar por WhatsApp (solo cifras, sin nombres ni casas). Usa Pillow.

La fuente que trae Pillow no tiene vocales con tilde: los textos DENTRO de la imagen van sin tildes (la leyenda con tildes va en el pie del mensaje)."""
import io
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

VERDE = (34, 197, 94)
ROJO = (239, 68, 68)
TEXTO = (15, 23, 42)
GRIS = (100, 116, 139)
ESC = 3   # se dibuja 3 veces más grande y se reduce: bordes suaves en el pastel

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _fuente(tam: int):
    return ImageFont.load_default(size=tam * ESC)


def pastel_pagos(al_dia: int, impago: int, ahora: datetime = None) -> bytes:
    """PNG con el pastel de casas al día vs casas en impago."""
    ahora = ahora or datetime.now()
    total = al_dia + impago
    if total <= 0:
        raise ValueError("No hay casas para graficar")
    W, H = 640, 400
    img = Image.new("RGB", (W * ESC, H * ESC), "white")
    d = ImageDraw.Draw(img)

    def t(xy, txt, tam, color=TEXTO):
        d.text((xy[0] * ESC, xy[1] * ESC), txt, font=_fuente(tam), fill=color)

    t((32, 24), "Estado de pagos de las casas", 26)
    t((32, 62), f"Datos al {ahora.day} {MESES[ahora.month - 1]} {ahora.year}, {ahora:%H:%M}", 16, GRIS)

    caja = [x * ESC for x in (40, 110, 300, 370)]
    if impago == 0:
        d.ellipse(caja, fill=VERDE)
    elif al_dia == 0:
        d.ellipse(caja, fill=ROJO)
    else:
        corte = -90 + 360 * al_dia / total
        d.pieslice(caja, -90, corte, fill=VERDE, outline="white", width=2 * ESC)
        d.pieslice(caja, corte, 270, fill=ROJO, outline="white", width=2 * ESC)

    def leyenda(y, color, titulo, n):
        d.rounded_rectangle([x * ESC for x in (340, y, 364, y + 24)], radius=4 * ESC, fill=color)
        t((378, y - 4), titulo, 22)
        t((378, y + 26), f"{n} casas · {n * 100 / total:.1f} %", 18, GRIS)

    leyenda(150, VERDE, "Pagadas", al_dia)
    leyenda(240, ROJO, "Impagas", impago)
    t((340, 330), f"Total: {total} casas", 18)

    img = img.resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
