"""Ensambla un video LARGO 16:9 (1920x1080) con clips de Pexels + voz + subtitulos.

A diferencia de los shorts (una sola pasada de ffmpeg), aqui se renderiza cada corte
por separado y luego se concatenan: un video de 5 minutos tiene decenas de clips y abrirlos
todos a la vez en un mismo filter_complex agotaria la memoria del runner de GitHub.
"""
import os
import subprocess

from build_video import (
    _buscar_clips_pexels, _duracion, _duraciones_por_segmento, _parse_srt, _ts, _verificar_video,
)

W, H = 1920, 1080
CORTE = 5.0      # segundos por clip (ritmo de video largo, mas calmado que un short)
MAX_CORTES = 4   # maximo de clips por tramo narrado


def _normalizar(entrada: str, inicio: float, dur: float, salida: str):
    """Recorta un clip a [inicio, inicio+dur] y lo deja en 1920x1080 a 30 fps, sin audio."""
    vf = (f"trim=start={inicio:.2f}:duration={dur:.2f},setpts=PTS-STARTPTS,"
          f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,format=yuv420p")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-t", f"{inicio + dur + 0.3:.2f}",
         "-i", entrada, "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", salida],
        check=True)


def crear_miniatura(clip: str, texto: str, destino: str, workdir: str):
    """Miniatura 1280x720: un fotograma con el texto grande. Usa el filtro `subtitles`
    (igual que los subtitulos) para no depender de rutas de fuentes distintas por sistema."""
    srt = os.path.join(workdir, "miniatura.srt")
    with open(srt, "w", encoding="utf-8") as f:
        f.write(f"1\n{_ts(0)} --> {_ts(1)}\n{texto}\n")
    srt_ff = srt.replace("\\", "/").replace(":", "\\:")
    vf = (f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,eq=brightness=-0.12,"
          f"subtitles='{srt_ff}':force_style='FontName=Poppins,FontSize=40,Bold=1,"
          f"PrimaryColour=&H0000DCFF,OutlineColour=&H00000000,Outline=5,Alignment=5'")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", clip, "-frames:v", "1",
         "-vf", vf, "-q:v", "2", destino], check=True)
    return destino


def construir_video_largo(guion: dict, mp3: str, srt: str, salida: str, workdir: str = "tmp_long"):
    os.makedirs(workdir, exist_ok=True)
    dur_audio = _duracion(mp3)
    cues = _parse_srt(srt)
    duraciones = _duraciones_por_segmento(guion["segmentos"], cues, dur_audio)

    # 1. Por cada tramo narrado: varios clips distintos, cada uno normalizado a un archivo.
    partes = []
    primera_parte = []   # indice de la primera parte de cada tramo (para elegir el fotograma de la miniatura)
    usados = set()
    for i, (seg, dur) in enumerate(zip(guion["segmentos"], duraciones)):
        primera_parte.append(len(partes))
        n_cortes = min(MAX_CORTES, max(1, round(dur / CORTE)))
        try:
            rutas = _buscar_clips_pexels(seg["keyword_pexels"], os.path.join(workdir, f"src{i:02d}"),
                                         n_cortes, usados, orientacion="landscape", alto=H)
        except Exception as e:
            print(f"[largo] fallo clip '{seg['keyword_pexels']}': {e}")
            rutas = []
        dur_corte = dur / n_cortes
        for k in range(n_cortes):
            if rutas:
                ruta, inicio = rutas[k % len(rutas)], (k // len(rutas)) * dur_corte
            elif partes:
                ruta, inicio = None, 0.0   # sin clip: se repite la ultima parte para no perder sincronia
            else:
                continue
            destino = os.path.join(workdir, f"parte{len(partes):03d}.mp4")
            if ruta:
                _normalizar(ruta, inicio, dur_corte, destino)
            else:
                _normalizar(partes[-1], 0.0, dur_corte, destino)
            partes.append(destino)
        print(f"[largo] tramo {i + 1}/{len(guion['segmentos'])} listo ({len(partes)} cortes)")
    if not partes:
        raise RuntimeError("No se pudo descargar ningun clip de Pexels")

    # 2. Lista de concatenacion + render final (subtitulos, marca de agua y audio).
    lista = os.path.join(workdir, "lista.txt")
    with open(lista, "w", encoding="utf-8") as f:
        for p in partes:
            f.write(f"file '{os.path.abspath(p).replace(chr(92), '/')}'\n")
    srt_ff = srt.replace("\\", "/").replace(":", "\\:")
    filtro = (
        # tpad: si por redondeo el video queda unos frames corto, se rellena; -t lo corta exacto
        f"[0:v]tpad=stop_mode=clone:stop_duration=2,subtitles='{srt_ff}':force_style="
        f"'FontName=Poppins,FontSize=13,Bold=1,PrimaryColour=&H00F4F8FA,OutlineColour=&H00171411,"
        f"Outline=2,Alignment=2,MarginV=20'[vs];"
        f"[1:v]scale=110:-1[wm];[vs][wm]overlay=W-w-30:30[vfinal]")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lista,
         "-i", "assets/watermark.png", "-i", mp3,
         "-filter_complex", filtro, "-map", "[vfinal]", "-map", "2:a",
         "-t", str(dur_audio + 0.1),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", "6000k", "-bufsize", "12000k",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", salida],
        check=True)
    _verificar_video(salida, srt, cues, dur_audio)

    # 3. Miniatura a partir de un corte sin subtitulos. `miniatura_segmento` es el indice del
    # tramo cuyo primer clip se usa (elegir uno vistoso y del tema, no el de la intro).
    miniatura = None
    if guion.get("miniatura_texto"):
        tramo = min(guion.get("miniatura_segmento", 2), len(primera_parte) - 1)
        miniatura = crear_miniatura(partes[min(primera_parte[tramo], len(partes) - 1)], guion["miniatura_texto"],
                                    os.path.splitext(salida)[0] + "_thumb.jpg", workdir)
    print(f"[largo] listo y verificado -> {salida} ({dur_audio / 60:.1f} min)")
    return salida, miniatura
