"""Imagenes reales del tema para el video: NASA y Wikimedia Commons (sin clave de API).

Solo se usan imagenes libres de derechos: en Wikimedia unicamente las marcadas como dominio
publico / CC0 (nada CC-BY, que exigiria atribucion en pantalla). En NASA se usa su biblioteca
de imagenes, cuyo contenido es en general de dominio publico; ojo: NASA avisa que algunas fotos
de terceros pueden tener restricciones, asi que conviene ver el video antes de publicarlo.

Un segmento del guion pide imagenes con:  "imagen": "wiki:Voynich manuscript"  o  "nasa:black hole".
"""
import hashlib
import json
import os
import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "1DatoMasBot/1.0 (canal educativo de curiosidades; https://www.youtube.com/@soy1datomas)"
CACHE = "data/cache_media"      # imagenes ya descargadas (ignorado por git)
PAUSA = 1.2                     # segundos entre descargas: Wikimedia limita las rafagas (HTTP 429)
_bloqueado: set[str] = set()    # fuentes que devolvieron 429 en esta corrida: no se insiste
MIN_ANCHO = 800
LICENCIAS_OK = ("public domain", "cc0", "pd-", "pd ", "pdm")
_STOP = {"the", "of", "de", "la", "el", "and", "from", "in", "for", "with", "view", "century", "los", "las"}


def material_local(segmento: dict):
    """Material editorial elegido expresamente, dentro de assets/ del proyecto.

    Un archivo solicitado que falta causa error: nunca sustituir un diagrama
    cientifico o una imagen concreta por stock ajeno al tema sin avisar.
    """
    spec = segmento.get("archivo_local")
    if not spec:
        return None
    raiz = Path(__file__).resolve().parent.parent
    ruta = (raiz / spec).resolve()
    if not ruta.is_relative_to((raiz / "assets").resolve()):
        raise ValueError("archivo_local debe estar dentro de assets/")
    if not ruta.is_file():
        raise FileNotFoundError(f"Falta el material editorial: {spec}")
    if ruta.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        return "imagen", str(ruta)
    if ruta.suffix.lower() in {".mp4", ".mov", ".webm"}:
        return "video", str(ruta)
    raise ValueError(f"Formato de material local no admitido: {ruta.suffix}")


def _norm(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def relevante(consulta: str, *textos: str, minimo: float = 1.0) -> bool:
    """La imagen solo sirve si su titulo/descripcion contiene los terminos buscados (sin acentos).
    minimo=1.0 exige todos (Wikimedia, donde una imagen equivocada seria un error factual)."""
    tokens = [t for t in re.findall(r"[a-z0-9]+", _norm(consulta)) if len(t) >= 3 and t not in _STOP]
    if not tokens:
        return False
    texto = _norm(" ".join(textos))
    return sum(t in texto for t in tokens) >= max(1, round(len(tokens) * minimo))


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


class LimiteExcedido(Exception):
    """El servidor respondio 429 (demasiadas peticiones)."""


def _descargar(url: str, destino: str) -> bool:
    """Descarga con cache local y una pausa entre descargas. Lanza LimiteExcedido si hay 429."""
    os.makedirs(CACHE, exist_ok=True)
    cache = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".jpg")
    if os.path.exists(cache) and os.path.getsize(cache) > 20_000:
        shutil.copyfile(cache, destino)
        return True
    time.sleep(PAUSA)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(cache, "wb") as f:
            f.write(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise LimiteExcedido(url) from e
        print(f"[media] fallo descarga {url[:80]}: {e}")
        return False
    except Exception as e:
        print(f"[media] fallo descarga {url[:80]}: {e}")
        return False
    if os.path.getsize(cache) <= 20_000:
        return False
    shutil.copyfile(cache, destino)
    return True


def _wikimedia(query: str, cantidad: int, destino_base: str, usados: set) -> list[str]:
    params = {"action": "query", "generator": "search", "gsrsearch": f"{query} filetype:bitmap",
              "gsrnamespace": 6, "gsrlimit": 25, "prop": "imageinfo", "iiprop": "url|size|extmetadata",
              "iiurlwidth": 1600, "format": "json"}
    data = _get_json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params))
    paginas = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    rutas, intentos = [], 0
    for p in paginas:
        ii = (p.get("imageinfo") or [{}])[0]
        lic = ii.get("extmetadata", {}).get("LicenseShortName", {}).get("value", "").lower()
        if not lic.startswith(LICENCIAS_OK) or (ii.get("width") or 0) < MIN_ANCHO:
            continue
        clave = "wiki:" + p["title"]
        if clave in usados or not ii.get("thumburl"):
            continue
        meta = ii.get("extmetadata", {})
        if not relevante(query, p["title"], meta.get("ImageDescription", {}).get("value", "")):
            continue
        intentos += 1
        if intentos > cantidad + 3:
            break
        destino = f"{destino_base}_{len(rutas)}.jpg"
        if _descargar(ii["thumburl"], destino):
            usados.add(clave)
            rutas.append(destino)
            if len(rutas) >= cantidad:
                break
    return rutas


def _nasa(query: str, cantidad: int, destino_base: str, usados: set) -> list[str]:
    data = _get_json("https://images-api.nasa.gov/search?" + urllib.parse.urlencode(
        {"q": query, "media_type": "image", "page_size": 25}))
    rutas, intentos = [], 0
    for it in data.get("collection", {}).get("items", []):
        d = it["data"][0]
        clave = "nasa:" + d["nasa_id"]
        if clave in usados or not relevante(query, d.get("title", ""), d.get("description", ""), minimo=0.5):
            continue
        try:
            assets = _get_json("https://images-api.nasa.gov/asset/" + urllib.parse.quote(d["nasa_id"]))
            urls = [a["href"] for a in assets["collection"]["items"]]
        except Exception:
            continue
        url = next((u for u in urls if "~large.jpg" in u), None) or next((u for u in urls if "~medium.jpg" in u), None)
        if not url:
            continue
        intentos += 1
        if intentos > cantidad + 3:
            break
        destino = f"{destino_base}_{len(rutas)}.jpg"
        # La API de la NASA a veces devuelve URLs con espacios sin codificar
        # (ej. nasa_id con espacios como "Moon to Mars..."); sin esto, la
        # descarga falla con "URL can't contain control characters".
        url_codificada = urllib.parse.quote(url.replace("http://", "https://"), safe=":/")
        if _descargar(url_codificada, destino):
            usados.add(clave)
            rutas.append(destino)
            if len(rutas) >= cantidad:
                break
    return rutas


def buscar_imagenes(spec: str, cantidad: int, destino_base: str, usados: set) -> list[str]:
    """spec = 'wiki:consulta' | 'nasa:consulta'. Devuelve rutas de imagenes descargadas (puede ser [])."""
    fuente, _, consulta = spec.partition(":")
    if fuente in _bloqueado:
        return []
    try:
        if fuente == "wiki":
            return _wikimedia(consulta, cantidad, destino_base, usados)
        if fuente == "nasa":
            return _nasa(consulta, cantidad, destino_base, usados)
    except LimiteExcedido:
        _bloqueado.add(fuente)
        print(f"[media] {fuente}: 429, se deja de pedir imagenes en esta corrida (se usa Pexels)")
    except urllib.error.HTTPError as e:
        if e.code == 429:
            _bloqueado.add(fuente)
        print(f"[media] fallo busqueda '{spec}': {e}")
    except Exception as e:
        print(f"[media] fallo busqueda '{spec}': {e}")
    return []
