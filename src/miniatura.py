"""Miniaturas de los videos largos (plantilla fija de la serie "¿Qué pasaría si...?").

Plantilla (basada en lo que usan los canales del formato con 1M+ vistas):
  - "tú": el mismo personaje en todas, de espaldas o de tres cuartos, con sudadera ROJA
    (personaje de la serie; ver PERSONAJE), ubicado en el tercio derecho.
  - 2-3 palabras ENORMES a la izquierda, amarillo con borde negro (mas de 4 palabras baja el CTR).
  - Una escena concreta del tema, con mucho contraste.

Flujo (local, necesita ComfyUI corriendo; GitHub Actions no tiene GPU):
  python src/miniatura.py fondo "<escena en ingles>" assets/miniaturas/L024_fondo_a.png [seed]
  python src/miniatura.py texto assets/miniaturas/L024_fondo_a.png "SIN|LUNA" assets/miniaturas/L024_a.jpg
y en el guion largo: "miniatura_archivo": "assets/miniaturas/L024_a.jpg" (build_long la usa en vez de
crear una a partir de un fotograma). Subir las otras variantes en YouTube Studio > Probar y comparar.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1280, 720
FUENTE = os.path.join("assets", "fonts", "Poppins-ExtraBold.ttf")
AMARILLO, NEGRO, BLANCO = (255, 214, 0), (0, 0, 0), (255, 255, 255)

PERSONAJE = ("a young man in a bright red hoodie and dark jeans, short dark hair, seen from behind "
             "or three-quarter back view, standing on the right third of the frame")
ESTILO = ("cinematic wide shot, photorealistic, vivid saturated colors, high contrast, dramatic but clearly "
          "visible lighting, empty space on the left side of the frame, 16:9 composition, high detail")


def fondo(escena: str, salida: str, seed: int = 7):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from generar_imagen_ia import generar
    os.makedirs(os.path.dirname(salida) or ".", exist_ok=True)
    generar(f"{PERSONAJE}, {escena}", salida, seed, ancho=1344, alto=768, estilo=ESTILO)


def _ajustar(draw, lineas, ancho_max, alto_max):
    """Tamaño de letra mas grande con el que todas las lineas caben en la columna izquierda."""
    for tam in range(220, 40, -4):
        f = ImageFont.truetype(FUENTE, tam)
        anchos = [draw.textbbox((0, 0), l, font=f, stroke_width=tam // 14)[2] for l in lineas]
        alto = len(lineas) * tam * 1.02
        if max(anchos) <= ancho_max and alto <= alto_max:
            return f, tam
    return ImageFont.truetype(FUENTE, 40), 40


def texto(fondo_png: str, texto: str, salida: str, color_ultima=None):
    """texto: lineas separadas por '|'. La ultima linea puede ir en otro color (color_ultima='blanco')."""
    im = Image.open(fondo_png).convert("RGB")
    esc = max(W / im.width, H / im.height)
    im = im.resize((round(im.width * esc), round(im.height * esc)), Image.LANCZOS)
    x0, y0 = (im.width - W) // 2, (im.height - H) // 2
    im = im.crop((x0, y0, x0 + W, y0 + H))
    # degradado oscuro a la izquierda para que el texto se lea en el celular
    sombra = Image.new("L", (W, H), 0)
    ds = ImageDraw.Draw(sombra)
    for x in range(W):
        ds.line([(x, 0), (x, H)], fill=int(max(0, 170 * (1 - x / (W * 0.62)))))
    im = Image.composite(Image.new("RGB", (W, H), NEGRO), im, sombra.filter(ImageFilter.GaussianBlur(8)))
    d = ImageDraw.Draw(im)
    lineas = [l.strip().upper() for l in texto.split("|") if l.strip()]
    f, tam = _ajustar(d, lineas, int(W * 0.56), int(H * 0.80))
    y = (H - len(lineas) * tam * 1.02) / 2 - tam * 0.12
    for i, l in enumerate(lineas):
        color = BLANCO if (color_ultima == "blanco" and i == len(lineas) - 1 and len(lineas) > 1) else AMARILLO
        d.text((48, y), l, font=f, fill=color, stroke_width=tam // 14, stroke_fill=NEGRO)
        y += tam * 1.02
    os.makedirs(os.path.dirname(salida) or ".", exist_ok=True)
    im.save(salida, quality=92)
    print("[miniatura]", salida)


if __name__ == "__main__":
    if sys.argv[1] == "fondo":
        fondo(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 7)
    elif sys.argv[1] == "texto":
        texto(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] if len(sys.argv) > 5 else None)
