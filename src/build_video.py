"""Ensambla el short: clips verticales de Pexels + voz + subtitulos + marca de agua. Requiere FFmpeg.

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

PEXELS_KEY = os.environ["PEXELS_API_KEY"]
UA = "Mozilla/5.0"
W, H = 1080, 1920
CORTE = 2.2         # segundos por clip: un cambio visual cada ~2 s retiene mas en Shorts
MAX_CORTES = 5      # maximo de clips por tramo narrado
HOOK_SEGUNDOS = 3.0 # cuanto dura el texto-gancho en pantalla al inicio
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


def _buscar_clips_pexels(keyword: str, destino_base: str, cantidad: int, usados: set,
                         orientacion: str = "portrait", alto: int = H) -> list[str]:
    """Descarga hasta `cantidad` clips DISTINTOS para la keyword (los ids en `usados`
    se saltan para no repetir el mismo clip en varios tramos del video)."""
    req = urllib.request.Request(
        f"https://api.pexels.com/videos/search?query={urllib.parse.quote(keyword)}"
        f"&orientation={orientacion}&per_page=15",
        headers={"Authorization": PEXELS_KEY, "User-Agent": UA})
    data = json.loads(urllib.request.urlopen(req).read())
    rutas = []
    for video in data.get("videos", []):
        if video["id"] in usados:
            continue
        files = sorted(video["video_files"], key=lambda f: abs((f.get("height") or 0) - alto))
        if not files:
            continue
        destino = f"{destino_base}_{len(rutas)}.mp4"
        try:
            clip_req = urllib.request.Request(files[0]["link"], headers={"User-Agent": UA})
            with urllib.request.urlopen(clip_req) as resp, open(destino, "wb") as f:
                f.write(resp.read())
        except Exception as e:
            print(f"[video] fallo descarga de clip para '{keyword}': {e}")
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
    valor = out.stdout.strip()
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

    # 1. Por cada tramo narrado, varios clips distintos de ~CORTE segundos (cortes rapidos).
    # partes = (ruta, inicio, duracion)
    partes = []
    usados = set()
    for i, (seg, dur) in enumerate(zip(guion["segmentos"], duraciones)):
        n_cortes = min(MAX_CORTES, max(1, round(dur / CORTE)))
        try:
            rutas = _buscar_clips_pexels(
                seg["keyword_pexels"], os.path.join(workdir, f"clip{i}"), n_cortes, usados)
        except Exception as e:
            print(f"[video] fallo clip '{seg['keyword_pexels']}': {e}")
            rutas = []
        if not rutas:
            if not partes:
                continue
            # sin clip para este tramo: se sigue con el ultimo clip para no perder sincronia
            partes.append((partes[-1][0], partes[-1][1] + partes[-1][2], dur))
            continue
        dur_corte = dur / n_cortes
        for k in range(n_cortes):
            # si hay menos clips que cortes, se reutiliza uno desde otro punto
            partes.append((rutas[k % len(rutas)], (k // len(rutas)) * dur_corte, dur_corte))
    if not partes:
        raise RuntimeError("No se pudo descargar ningun clip de Pexels")

    # 2. filter_complex: normalizar cada clip a 1080x1920, recortar a su duracion real, concatenar
    # -stream_loop -1 repite el clip si es mas corto que el tramo que le toca cubrir;
    # -t acota la lectura de cada entrada para que ffmpeg no decodifique de mas
    inputs, filtros, refs = [], [], []
    for i, (c, inicio, dur) in enumerate(partes):
        inputs += ["-stream_loop", "-1", "-t", f"{inicio + dur + 0.3:.2f}", "-i", c]
        filtros.append(
            f"[{i}:v]trim=start={inicio:.2f}:duration={dur:.2f},setpts=PTS-STARTPTS,"
            f"scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},fps=30,format=yuv420p[v{i}]")
        refs.append(f"[v{i}]")
    n = len(partes)
    srt_ff = srt.replace("\\", "/").replace(":", "\\:")
    filtros.append(f"{''.join(refs)}concat=n={n}:v=1:a=0[vc]")
    filtros.append(
        f"[vc]subtitles='{srt_ff}':force_style="
        f"'FontName=Poppins,FontSize=15,Bold=1,PrimaryColour=&H00F4F8FA,OutlineColour=&H00171411,"
        f"Outline=2,Alignment=2,MarginV=60'[vs]")

    # Texto-gancho grande arriba durante los primeros segundos (gancho visual + auditivo).
    # Se pinta con el mismo filtro `subtitles` (un SRT de una sola linea) para no depender
    # de rutas de fuentes distintas entre Windows y el runner de GitHub.
    hook_texto = (guion.get("hook_texto") or "").strip()
    if hook_texto:
        hook_srt = os.path.join(workdir, "hook.srt")
        fin_hook = min(HOOK_SEGUNDOS, dur_audio)
        with open(hook_srt, "w", encoding="utf-8") as f:
            f.write(f"1\n{_ts(0)} --> {_ts(fin_hook)}\n{hook_texto}\n")
        hook_ff = hook_srt.replace("\\", "/").replace(":", "\\:")
        filtros.append(
            f"[vs]subtitles='{hook_ff}':force_style="
            f"'FontName=Poppins,FontSize=17,Bold=1,PrimaryColour=&H0000DCFF,OutlineColour=&H00171411,"
            f"Outline=3,Alignment=8,MarginV=260'[vh]")
        ultimo = "vh"
    else:
        ultimo = "vs"

    # CTA solo en texto en los ultimos segundos: no toca el audio, asi el loop no se rompe.
    ini_cta = max(dur_audio - CTA_SEGUNDOS, 0)
    cta_srt = os.path.join(workdir, "cta.srt")
    with open(cta_srt, "w", encoding="utf-8") as f:
        # cta_texto por guion: una promesa concreta ("un animal increible cada dia") convierte mas
        # que un "sigueme" generico
        f.write(f"1\n{_ts(ini_cta)} --> {_ts(dur_audio + 0.1)}\n{guion.get('cta_texto') or CTA_TEXTO}\n")
    cta_ff = cta_srt.replace("\\", "/").replace(":", "\\:")
    filtros.append(
        f"[{ultimo}]subtitles='{cta_ff}':force_style="
        f"'FontName=Poppins,FontSize=11,Bold=1,PrimaryColour=&H0000DCFF,OutlineColour=&H00171411,"
        f"Outline=2,Alignment=2,MarginV=12'[vc2]")
    ultimo = "vc2"
    filtros.append(f"[{n}:v]scale=140:-1[wm]")
    filtros.append(f"[{ultimo}][wm]overlay=W-w-40:60[vfinal]")

    cmd = ["ffmpeg", "-y", *inputs,
           "-i", "assets/watermark.png",
           "-i", mp3,
           "-filter_complex", ";".join(filtros),
           "-map", "[vfinal]", "-map", f"{n + 1}:a",
           "-t", str(dur_audio + 0.1),
           "-c:v", "libx264", "-preset", "medium", "-crf", "26",
           "-maxrate", "3000k", "-bufsize", "6000k",
           "-c:a", "aac", "-b:a", "128k",
           salida]
    subprocess.run(cmd, check=True)
    _verificar_video(salida, srt, cues, dur_audio)
    print(f"[video] listo y verificado -> {salida}")
    return salida
