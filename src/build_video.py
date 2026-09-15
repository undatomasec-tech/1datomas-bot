"""Ensambla el short: clips verticales de Pexels + voz + subtitulos + marca de agua. Requiere FFmpeg.

Cada guion viene dividido en "segmentos" (texto + keyword_pexels). Se usa el timing
por palabra del SRT para saber en que segundo exacto empieza cada segmento narrado,
y el clip de ese segmento se recorta a esa duracion real (no partes iguales).
"""
import os
import json
import re
import subprocess
import urllib.request

PEXELS_KEY = os.environ["PEXELS_API_KEY"]
UA = "Mozilla/5.0"
W, H = 1080, 1920


def _duracion(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True)
    return float(json.loads(out.stdout)["format"]["duration"])


def _buscar_clip_pexels(keyword: str, destino: str) -> bool:
    req = urllib.request.Request(
        f"https://api.pexels.com/videos/search?query={urllib.parse.quote(keyword)}&orientation=portrait&per_page=3",
        headers={"Authorization": PEXELS_KEY, "User-Agent": UA})
    data = json.loads(urllib.request.urlopen(req).read())
    for video in data.get("videos", []):
        files = sorted(video["video_files"], key=lambda f: abs((f.get("height") or 0) - H))
        if files:
            clip_req = urllib.request.Request(files[0]["link"], headers={"User-Agent": UA})
            with urllib.request.urlopen(clip_req) as resp, open(destino, "wb") as f:
                f.write(resp.read())
            return True
    return False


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

    # 1. Descargar un clip por segmento, emparejado con su duracion real
    clips = []
    for i, (seg, dur) in enumerate(zip(guion["segmentos"], duraciones)):
        destino = os.path.join(workdir, f"clip{i}.mp4")
        try:
            if _buscar_clip_pexels(seg["keyword_pexels"], destino):
                clips.append((destino, dur))
        except Exception as e:
            print(f"[video] fallo clip '{seg['keyword_pexels']}': {e}")
    if not clips:
        raise RuntimeError("No se pudo descargar ningun clip de Pexels")

    # 2. filter_complex: normalizar cada clip a 1080x1920, recortar a su duracion real, concatenar
    # -stream_loop -1 repite el clip si es mas corto que el tramo de audio que le toca cubrir
    inputs, filtros, refs = [], [], []
    for i, (c, dur) in enumerate(clips):
        inputs += ["-stream_loop", "-1", "-i", c]
        filtros.append(
            f"[{i}:v]trim=0:{dur:.2f},setpts=PTS-STARTPTS,scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},fps=30,format=yuv420p[v{i}]")
        refs.append(f"[v{i}]")
    n = len(clips)
    srt_ff = srt.replace("\\", "/").replace(":", "\\:")
    filtros.append(f"{''.join(refs)}concat=n={n}:v=1:a=0[vc]")
    filtros.append(
        f"[vc]subtitles='{srt_ff}':force_style="
        f"'FontName=Poppins,FontSize=15,Bold=1,PrimaryColour=&H00F4F8FA,OutlineColour=&H00171411,"
        f"Outline=2,Alignment=2,MarginV=60'[vs]")
    filtros.append(f"[{n}:v]scale=140:-1[wm]")
    filtros.append(f"[vs][wm]overlay=W-w-40:60[vfinal]")

    cmd = ["ffmpeg", "-y", *inputs,
           "-i", "assets/watermark.png",
           "-i", mp3,
           "-filter_complex", ";".join(filtros),
           "-map", "[vfinal]", "-map", f"{n + 1}:a",
           "-t", str(dur_audio + 0.3),
           "-c:v", "libx264", "-preset", "medium", "-crf", "26",
           "-maxrate", "3000k", "-bufsize", "6000k",
           "-c:a", "aac", "-b:a", "128k",
           salida]
    subprocess.run(cmd, check=True)
    _verificar_video(salida, srt, cues, dur_audio)
    print(f"[video] listo y verificado -> {salida}")
    return salida
