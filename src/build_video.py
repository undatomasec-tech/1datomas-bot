"""Ensambla el short: clips de Pexels e imagenes reales (NASA/Wikimedia) + voz + subtitulos animados +
efectos (ver fx.py). Requiere FFmpeg.

Cada guion viene dividido en "segmentos" (texto + keyword_pexels). Se usa el timing
por palabra del SRT para saber en que segundo exacto empieza cada segmento narrado,
y el clip de ese segmento se recorta a esa duracion real (no partes iguales).
"""
import os
import json
import re
import subprocess
import urllib.parse
import urllib.request

from fx import (GRADE, FONTS_DIR, cadena_video, correr_ffmpeg, elegir_musica, escribir_ass, mezcla_audio,
                normalizar_parte, palabras_srt)
from media import buscar_imagenes

CLIPS_VETADOS = ("bikini", "swimsuit", "swimwear", "lingerie", "underwear", "nude", "naked", "sexy", "topless",
                 "cleavage", "erotic", "sensual", "seductive", "thong", "bra-", "-bra", "tattooed-woman")

PEXELS_KEY = os.environ["PEXELS_API_KEY"]
UA = "Mozilla/5.0"
W, H = 1080, 1920
CORTE = 2.2         # segundos por clip: un cambio visual cada ~2 s retiene mas en Shorts
MAX_CORTES = 5      # maximo de clips por tramo narrado
HOOK_SEGUNDOS = 3.0 # cuanto dura el texto-gancho en pantalla al inicio
HOOK_CORTES_MIN = 3 # el gancho fuerza al menos 3 cortes rapidos (ver canal "Planeta Sin Explicar": 3
                    # cortes en los primeros 3 s retienen mas que un solo plano fijo)
ZOOM = 0.10          # cuanto se acerca/aleja la camara en cada corte (10%)
MAX_UNA_PASADA = 14  # con mas cortes que esto se renderiza cada uno por separado (evita quedarse sin memoria)
CTA_SEGUNDOS = 2.0  # cuanto dura el "sigueme" escrito al final
CTA_TEXTO = "SÍGUEME · UN DATO MÁS CADA DÍA"


def _ts(seg: float) -> str:
    """Segundos -> marca de tiempo SRT (HH:MM:SS,mmm)."""
    ms = int(round(seg * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _duracion(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True)
    return float(json.loads(out.stdout)["format"]["duration"])


DURACION_FUENTE_MAX_S = 40   # saltar clips fuente mas largos que esto (ej. timelapses/dron de varios
                             # minutos): solo usamos 2-5 s pero Pexels siempre manda el archivo completo,
                             # y uno de estos puede tardar varios minutos en descargarse por nada
DESCARGA_MAX_BYTES = 60 * 1024 * 1024   # respaldo si "duration" viene mal o la pista no coincide: aborta
                                        # la descarga si un solo clip pasa de 60 MB


def _buscar_clips_pexels(keyword: str, destino_base: str, cantidad: int, usados: set,
                         orientacion: str = "portrait", alto: int = H) -> list[str]:
    """Descarga hasta `cantidad` clips DISTINTOS para la keyword (los ids en `usados`
    se saltan para no repetir el mismo clip en varios tramos del video)."""
    req = urllib.request.Request(
        f"https://api.pexels.com/videos/search?query={urllib.parse.quote(keyword)}"
        f"&orientation={orientacion}&per_page=15",
        headers={"Authorization": PEXELS_KEY, "User-Agent": UA})
    data = json.loads(urllib.request.urlopen(req, timeout=15).read())
    rutas = []
    for video in data.get("videos", []):
        if video["id"] in usados:
            continue
        if (video.get("duration") or 0) > DURACION_FUENTE_MAX_S:
            continue
        # Seguridad de marca: Pexels no filtra contenido; se descartan clips cuyo titulo (slug de la url)
        # sugiere ropa de bano, desnudez o contenido sugerente.
        if any(p in video.get("url", "").lower() for p in CLIPS_VETADOS):
            continue
        files = sorted(video["video_files"], key=lambda f: abs((f.get("height") or 0) - alto))
        if not files:
            continue
        destino = f"{destino_base}_{len(rutas)}.mp4"
        try:
            clip_req = urllib.request.Request(files[0]["link"], headers={"User-Agent": UA})
            with urllib.request.urlopen(clip_req, timeout=30) as resp, open(destino, "wb") as f:
                esperado = resp.headers.get("Content-Length")
                esperado = int(esperado) if esperado else None
                descargado = 0
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    descargado += len(chunk)
                    if descargado > DESCARGA_MAX_BYTES:
                        raise ValueError(f"clip demasiado pesado (>{DESCARGA_MAX_BYTES // (1024*1024)} MB), se descarta")
                    f.write(chunk)
                # una conexion que se corta a medias (ej. problema de red momentaneo) puede devolver
                # menos bytes de los anunciados sin lanzar una excepcion; sin esto, ese archivo truncado
                # pasaba como valido y rompia ffmpeg mas adelante (NAL unit invalido) al leerlo
                if esperado is not None and descargado < esperado:
                    raise ValueError(f"descarga incompleta ({descargado}/{esperado} bytes)")
        except Exception as e:
            print(f"[video] fallo descarga de clip para '{keyword}': {e}")
            if os.path.exists(destino):
                os.remove(destino)
            continue
        usados.add(video["id"])
        rutas.append(destino)
        if len(rutas) >= cantidad:
            break
    return rutas


def _srt_a_segundos(t: str) -> float:
    h, m, resto = t.split(":")
    s, ms = resto.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _parse_srt(path: str) -> list[tuple[float, float]]:
    """Devuelve el rango (inicio, fin) en segundos de cada palabra, en orden."""
    contenido = open(path, encoding="utf-8").read().strip()
    cues = []
    for bloque in contenido.split("\n\n"):
        lineas = bloque.strip().splitlines()
        if len(lineas) < 2:
            continue
        m = re.match(r"(\d\d:\d\d:\d\d,\d\d\d) --> (\d\d:\d\d:\d\d,\d\d\d)", lineas[1])
        if m:
            cues.append((_srt_a_segundos(m.group(1)), _srt_a_segundos(m.group(2))))
    return cues


def _duraciones_por_segmento(segmentos: list, cues: list, dur_audio: float) -> list[float]:
    """Reparte dur_audio entre los segmentos proporcionalmente a su cantidad de
    palabras, usando el tiempo real de fin de la ultima palabra de cada tramo."""
    palabras = [max(len(s["texto"].split()), 1) for s in segmentos]
    total_palabras = sum(palabras)
    duraciones = []
    inicio = 0.0
    acumulado = 0
    for i, n in enumerate(palabras):
        acumulado += n
        es_ultimo = i == len(segmentos) - 1
        if es_ultimo or not cues:
            fin = dur_audio
        else:
            idx = min(round(acumulado / total_palabras * len(cues)), len(cues)) - 1
            fin = cues[idx][1] if idx >= 0 else inicio
        duraciones.append(max(fin - inicio, 0.5))
        inicio = fin
    return duraciones


def _duracion_stream(path: str, stream: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "stream=duration",
         "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True)
    # ffprobe puede devolver "28.466667," (coma final por metadatos extra de algun clip): se toma el primer campo
    valor = out.stdout.strip().split(",")[0].strip()
    return float(valor) if valor else 0.0


def _verificar_video(salida: str, srt: str, cues: list, dur_audio: float):
    """Controles minimos antes de dejar publicar: archivo no corrupto, subtitulos
    no vacios, y que la duracion del video/audio del mp4 coincida con el audio original."""
    if not os.path.exists(salida) or os.path.getsize(salida) < 50_000:
        raise RuntimeError(f"Video de salida invalido o demasiado pequeno: {salida}")
    if not cues:
        raise RuntimeError(f"'{srt}' no tiene subtitulos (posible fallo de sincronizacion de voz)")

    tolerancia = 1.0
    dur_video_mp4 = _duracion_stream(salida, "v:0")
    dur_audio_mp4 = _duracion_stream(salida, "a:0")
    if abs(dur_video_mp4 - dur_audio) > tolerancia:
        raise RuntimeError(
            f"Video desincronizado: video={dur_video_mp4:.2f}s vs audio original={dur_audio:.2f}s")
    if abs(dur_audio_mp4 - dur_audio) > tolerancia:
        raise RuntimeError(
            f"Audio del mp4 desincronizado: mp4={dur_audio_mp4:.2f}s vs audio original={dur_audio:.2f}s")


def construir_video(guion: dict, mp3: str, srt: str, salida: str, workdir: str = "tmp"):
    os.makedirs(workdir, exist_ok=True)
    dur_audio = _duracion(mp3)
    cues = _parse_srt(srt)
    duraciones = _duraciones_por_segmento(guion["segmentos"], cues, dur_audio)

    # 1. Por cada tramo narrado: imagenes reales (si el guion las pide con "imagen") o varios clips
    # distintos de Pexels de ~CORTE segundos. partes = (tipo, ruta, inicio, duracion)
    partes = []
    usados, usados_img = set(), set()
    n_segmentos = len(guion["segmentos"])
    for i, (seg, dur) in enumerate(zip(guion["segmentos"], duraciones)):
        es_ultimo = i == n_segmentos - 1
        if es_ultimo and n_segmentos > 1 and partes:
            # bucle visual: el cierre repite el primer plano del gancho, para que el video se
            # sienta continuo si alguien lo vuelve a ver desde el inicio (loop del feed de Shorts)
            tipo0, ruta0, _, _ = partes[0]
            partes.append((tipo0, ruta0, 0.0, dur))
            continue
        if seg.get("archivo_local"):
            # material editorial elegido expresamente (ej. gancho generado con IA), dentro de assets/
            raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            ruta_local = os.path.abspath(os.path.join(raiz, seg["archivo_local"]))
            if not ruta_local.startswith(os.path.join(raiz, "assets")):
                raise ValueError("archivo_local debe estar dentro de assets/")
            if not os.path.isfile(ruta_local):
                raise FileNotFoundError(f"Falta el material editorial: {seg['archivo_local']}")
            partes.append(("imagen", ruta_local, 0.0, dur))
            continue
        piso_cortes = HOOK_CORTES_MIN if i == 0 else 1
        n_cortes = min(MAX_CORTES, max(piso_cortes, round(dur / CORTE)))
        imgs = []
        if seg.get("imagen"):
            imgs = buscar_imagenes(seg["imagen"], n_cortes, os.path.join(workdir, f"img{i}"), usados_img)
        if imgs:
            # una imagen fija aguanta menos cortes que un video: se reparte el tramo entre las que haya
            dur_img = dur / len(imgs)
            partes += [("imagen", r, 0.0, dur_img) for r in imgs]
            continue
        try:
            rutas = _buscar_clips_pexels(
                seg["keyword_pexels"], os.path.join(workdir, f"clip{i}"), n_cortes, usados)
        except Exception as e:
            print(f"[video] fallo clip '{seg['keyword_pexels']}': {e}")
            rutas = []
        if not rutas:
            if not partes:
                continue
            # sin material para este tramo: se sigue con la ultima parte para no perder sincronia
            t, r, ini, d = partes[-1]
            partes.append((t, r, ini + d if t == "video" else 0.0, dur))
            continue
        dur_corte = dur / n_cortes
        for k in range(n_cortes):
            # si hay menos clips que cortes, se reutiliza uno desde otro punto
            partes.append(("video", rutas[k % len(rutas)], (k // len(rutas)) * dur_corte, dur_corte))
    if not partes:
        raise RuntimeError("No se pudo conseguir ningun clip ni imagen")

    # 2. filter_complex: cada parte a 1080x1920 con zoom continuo (alternando acercar/alejar), concatenar,
    # gradacion de color, subtitulos animados, barra de progreso y marca de agua.
    # -stream_loop -1 repite el clip si es mas corto que el tramo; -t acota la lectura de cada entrada.
    zoom_final = ZOOM
    if len(partes) > MAX_UNA_PASADA:
        # Muchos cortes (relatos largos): un solo ffmpeg con decenas de entradas agota la memoria.
        # Cada corte se renderiza aparte (con su zoom) y despues se unen ya normalizados.
        pre = []
        for i, (tipo, ruta, inicio, dur) in enumerate(partes):
            destino = os.path.join(workdir, f"parte{i:03d}.mp4")
            normalizar_parte(tipo, ruta, inicio, dur, "in" if i % 2 == 0 else "out", destino, W, H, ZOOM)
            pre.append(("video", destino, 0.0, dur))
        partes, zoom_final = pre, 0.0
        print(f"[video] {len(partes)} cortes: renderizados por separado")
    inputs = []
    for tipo, ruta, inicio, dur in partes:
        if tipo == "video":
            inputs += ["-stream_loop", "-1", "-t", f"{inicio + dur + 0.3:.2f}", "-i", ruta]
        else:
            inputs += ["-loop", "1", "-framerate", "30", "-t", f"{dur + 0.3:.2f}", "-i", ruta]
    n = len(partes)

    # Subtitulos karaoke + texto-gancho animado (primeros segundos) + CTA escrito (ultimos segundos).
    # El CTA va sin audio para no romper el loop, y arriba de la zona que tapa la interfaz de Shorts.
    ass = os.path.join(workdir, "subs.ass")
    escribir_ass(
        ass, palabras_srt(srt), W, H, dur_audio, cap_size=132, cap_marginv=470, hook_size=190, cta_size=86,
        hook_texto=(guion.get("hook_texto") or "").strip().upper() or None, hook_fin=HOOK_SEGUNDOS,
        cta_texto=guion.get("cta_texto") or CTA_TEXTO, cta_ini=max(dur_audio - CTA_SEGUNDOS, 0),
        cta_marginv=290, flash_ini=duraciones[0] if len(duraciones) > 1 else None)
    ass_ff = ass.replace("\\", "/")

    def _filtros(zoom: float) -> str:
        f = [cadena_video(i, tipo, inicio, dur, "in" if i % 2 == 0 else "out", W, H, zoom)
             for i, (tipo, ruta, inicio, dur) in enumerate(partes)]
        f.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]")
        f.append(f"[vc]{GRADE},format=yuv420p[vg]")
        f.append(f"[vg]subtitles=filename={ass_ff}:fontsdir={FONTS_DIR}[vs]")
        f.append(f"[{n}:v]scale=130:-1[wm]")
        f.append(f"[{n + 2}:v]format=yuva420p[bar]")
        f.append(f"[vs][bar]overlay=x='-w+w*t/{dur_audio:.2f}':y=8:shortest=0[vb]")
        f.append("[vb][wm]overlay=W-w-40:70[vfinal]")
        if musica:
            f.append(mezcla_audio(n + 1, n + 3))
        return ";".join(f)

    # Musica de fondo opcional (assets/music): baja sola cuando habla la voz. Sin pistas, no hace nada.
    musica = elegir_musica(guion["id"])
    extra_audio = ["-stream_loop", "-1", "-i", musica] if musica else []

    def _render(zoom: float):
        correr_ffmpeg(
            ["ffmpeg", "-y", "-loglevel", "error", *inputs,
             "-i", "assets/watermark.png", "-i", mp3,
             "-f", "lavfi", "-i", f"color=c=0xFFDC00:s={W}x10:r=30:d={dur_audio + 1:.2f}",
             *extra_audio,
             "-filter_complex", _filtros(zoom),
             "-map", "[vfinal]", "-map", "[aout]" if musica else f"{n + 1}:a", "-t", str(dur_audio + 0.1),
             "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-maxrate", "5000k", "-bufsize", "10000k",
             "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", salida])

    # 2. Render: zoom continuo en cada corte; si el ffmpeg del equipo no lo soporta, reintenta sin zoom.
    try:
        _render(zoom_final)
    except subprocess.CalledProcessError:
        if zoom_final == 0:
            raise
        print("[video] el render con zoom fallo; reintentando sin movimiento de camara")
        _render(0.0)
    _verificar_video(salida, srt, cues, dur_audio)
    print(f"[video] listo y verificado -> {salida}")
    return salida
