"""Ensambla un video LARGO 16:9 (1920x1080) con clips de Pexels + imagenes reales (NASA/Wikimedia) + voz
+ subtitulos karaoke + zoom por corte + gradacion de color (ver fx.py).

A diferencia de los shorts (una sola pasada de ffmpeg), aqui se renderiza cada corte
por separado y luego se concatenan: un video de 5 minutos tiene decenas de clips y abrirlos
todos a la vez en un mismo filter_complex agotaria la memoria del runner de GitHub.
"""
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

from build_video import (
    _buscar_clips_pexels, _duracion, _duraciones_por_segmento, _parse_srt, _verificar_video,
)
from fx import FONTS_DIR, GRADE, cadena_video, elegir_musica, escribir_ass, mezcla_audio, palabras_srt
from media import buscar_imagenes, material_local

W, H = 1920, 1080
CORTE = 8.0      # segundos por clip (antes 5.0: a esta escala -de hasta 1h- cada clip de mas cuesta
                 # ~20s de busqueda+descarga+normalizado, asi que menos cortes importa mucho mas que
                 # el ritmo visual; 8s sigue siendo un video "calmado" tipo compilacion de datos)
MAX_CORTES = 4   # maximo de clips por tramo narrado
ZOOM = 0.06      # zoom lento y sutil en cada corte
HILOS_RED = 6    # para buscar/descargar clips e imagenes (espera de red, no de CPU)
HILOS_FFMPEG = 4 # para normalizar cortes (CPU; los runners de GitHub Actions tienen pocos nucleos)


def _normalizar(tipo: str, entrada: str, inicio: float, dur: float, modo: str, salida: str):
    """Deja un corte en 1920x1080 a 30 fps, con zoom continuo y sin audio. Si el ffmpeg no soporta
    el zoom, reintenta sin el."""
    if tipo == "video":
        args = ["-stream_loop", "-1", "-t", f"{inicio + dur + 0.3:.2f}", "-i", entrada]
    else:
        args = ["-loop", "1", "-framerate", "30", "-t", f"{dur + 0.3:.2f}", "-i", entrada]

    def _run(zoom):
        fc = cadena_video(0, tipo, inicio, dur, modo, W, H, zoom)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", *args, "-filter_complex", fc, "-map", "[v0]",
             "-t", f"{dur:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", salida],
            check=True)
    try:
        _run(ZOOM)
    except subprocess.CalledProcessError:
        _run(0.0)


def crear_miniatura(clip: str, texto: str, destino: str, workdir: str):
    """Miniatura 1280x720: un fotograma con el texto grande (Poppins Bold via ASS, igual que los subtitulos)."""
    ass = os.path.join(workdir, "miniatura.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write("\n".join([
            "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1280", "PlayResY: 720", "ScaledBorderAndShadow: yes", "",
            "[V4+ Styles]",
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
            "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,"
            "MarginV,Encoding",
            "Style: T,Poppins,120,&H0000DCFF,&H0000DCFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,9,3,5,60,60,0,1",
            "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
            f"Dialogue: 0,0:00:00.00,0:00:02.00,T,,0,0,0,,{texto}"]) + "\n")
    ass_ff = ass.replace("\\", "/")
    vf = (f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,eq=brightness=-0.12,"
          f"subtitles=filename={ass_ff}:fontsdir={FONTS_DIR}")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", clip, "-frames:v", "1",
         "-vf", vf, "-q:v", "2", destino], check=True)
    return destino


def construir_video_largo(guion: dict, mp3: str, srt: str, salida: str, workdir: str = "tmp_long"):
    os.makedirs(workdir, exist_ok=True)
    dur_audio = _duracion(mp3)
    cues = _parse_srt(srt)
    duraciones = _duraciones_por_segmento(guion["segmentos"], cues, dur_audio)

    # 1. Por cada tramo narrado: imagenes reales (si el guion las pide) o clips de Pexels.
    # Fase A (paralela, espera de red): buscar y descargar el material de cada tramo.
    # Fase B (paralela, CPU): normalizar cada corte a un archivo. Separado en dos fases porque
    # un video largo (~1h) puede tener cientos de cortes, y hacerlo en serie (como el short, que
    # tiene decenas) tardaria horas: ver pruebas de la Fase 1 del plan de escalamiento.
    # usados/usados_img se comparten entre hilos sin lock a proposito: lo unico que protegerian es
    # que dos tramos no usen por casualidad el mismo clip (un detalle cosmetico, no de correctitud), y
    # un lock que envuelva la descarga entera serializaria todo el paralelismo (ver prueba anterior:
    # se colgo 9 min por una sola conexion lenta bloqueando a los demas hilos detras del lock).
    usados, usados_img = set(), set()

    def _buscar_tramo(i, seg, dur):
        n_cortes = min(MAX_CORTES, max(1, round(dur / CORTE)))
        imgs, rutas = [], []
        local = material_local(seg)
        if local:
            if local[0] == "imagen":
                imgs = [local[1]]
            else:
                rutas = [local[1]]
        elif seg.get("imagen"):
            imgs = buscar_imagenes(seg["imagen"], n_cortes, os.path.join(workdir, f"img{i:02d}"), usados_img)
        if not imgs and not rutas:
            try:
                rutas = _buscar_clips_pexels(seg["keyword_pexels"], os.path.join(workdir, f"src{i:02d}"),
                                             n_cortes, usados, orientacion="landscape", alto=H)
            except Exception as e:
                print(f"[largo] fallo clip '{seg['keyword_pexels']}': {e}")
        if imgs:
            # una imagen fija aguanta menos cortes que un video: el tramo se reparte entre las que haya
            dur_corte = dur / len(imgs)
            tipo = "grafico" if local and seg.get("lienzo_completo") else "imagen"
            return i, [(tipo, r, 0.0, dur_corte) for r in imgs]
        if rutas:
            dur_corte = dur / n_cortes
            return i, [("video", rutas[k % len(rutas)], (k // len(rutas)) * dur_corte, dur_corte) for k in range(n_cortes)]
        return i, None   # sin material: se resuelve despues repitiendo el ultimo corte disponible

    with ThreadPoolExecutor(max_workers=HILOS_RED) as ex:
        resultados = list(ex.map(lambda args: _buscar_tramo(*args),
                                  [(i, seg, dur) for i, (seg, dur) in enumerate(zip(guion["segmentos"], duraciones))]))
    resultados.sort(key=lambda r: r[0])

    # Con los planes ya resueltos en orden, se arma la lista final de cortes (con nombre de archivo
    # ya fijo) y se resuelven los tramos sin material repitiendo el corte anterior.
    planes = []   # (destino, tipo, ruta, inicio, dur_corte, modo)
    primera_parte = []
    for i, plan in resultados:
        primera_parte.append(len(planes))
        if plan is None:
            if not planes:
                continue
            plan = [(planes[-1][1], planes[-1][2], 0.0, duraciones[i])]
        for tipo, ruta, inicio, dur_corte in plan:
            destino = os.path.join(workdir, f"parte{len(planes):03d}.mp4")
            modo = "in" if len(planes) % 2 == 0 else "out"
            planes.append((destino, tipo, ruta, inicio, dur_corte, modo))
    if not planes:
        raise RuntimeError("No se pudo conseguir ningun clip ni imagen")

    with ThreadPoolExecutor(max_workers=HILOS_FFMPEG) as ex:
        list(ex.map(lambda p: _normalizar(p[1], p[2], p[3], p[4], p[5], p[0]), planes))
    partes = [p[0] for p in planes]
    print(f"[largo] {len(guion['segmentos'])} tramos listos ({len(partes)} cortes)")

    # 2. Lista de concatenacion + render final (gradacion, subtitulos karaoke, marca de agua y audio).
    lista = os.path.join(workdir, "lista.txt")
    with open(lista, "w", encoding="utf-8") as f:
        for p in partes:
            f.write("file '" + os.path.abspath(p).replace(chr(92), "/") + "'\n")
    ass = os.path.join(workdir, "subs.ass")
    escribir_ass(ass, palabras_srt(srt), W, H, dur_audio, cap_size=guion.get("subtitulos_tamano", 94), cap_marginv=100, mayus=False,
                 max_palabras=5, max_chars=32)
    ass_ff = ass.replace("\\", "/")
    filtro = (
        # tpad: si por redondeo el video queda unos frames corto, se rellena; -t lo corta exacto
        f"[0:v]tpad=stop_mode=clone:stop_duration=2,{GRADE},format=yuv420p,"
        f"subtitles=filename={ass_ff}:fontsdir={FONTS_DIR}[vs];"
        f"[1:v]scale=110:-1[wm];[vs][wm]overlay=W-w-30:30[vfinal]")
    musica = elegir_musica(guion["id"])   # opcional: assets/music, baja sola cuando habla la voz
    if musica:
        filtro += ";" + mezcla_audio(2, 3)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lista,
         "-i", "assets/watermark.png", "-i", mp3,
         *(["-stream_loop", "-1", "-i", musica] if musica else []),
         "-filter_complex", filtro, "-map", "[vfinal]", "-map", "[aout]" if musica else "2:a",
         "-t", str(dur_audio + 0.1),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", "6000k", "-bufsize", "12000k",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", salida],
        check=True)
    _verificar_video(salida, srt, cues, dur_audio)

    # 3. Miniatura a partir de un corte sin subtitulos. `miniatura_segmento` es el indice del
    # tramo cuyo primer corte se usa (elegir uno vistoso y del tema, no el de la intro).
    miniatura = None
    if guion.get("miniatura_archivo"):
        local = material_local({"archivo_local": guion["miniatura_archivo"]})
        if local[0] != "imagen":
            raise ValueError("La miniatura debe ser una imagen")
        miniatura = local[1]
    elif guion.get("miniatura_texto"):
        tramo = min(guion.get("miniatura_segmento", 2), len(primera_parte) - 1)
        miniatura = crear_miniatura(partes[min(primera_parte[tramo], len(partes) - 1)], guion["miniatura_texto"],
                                    os.path.splitext(salida)[0] + "_thumb.jpg", workdir)
    print(f"[largo] listo y verificado -> {salida} ({dur_audio / 60:.1f} min)")
    return salida, miniatura
