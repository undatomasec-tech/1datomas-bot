"""Efectos visuales compartidos por los Shorts y los videos largos.

- Subtitulos animados estilo karaoke (ASS): grupos de 2-3 palabras, la palabra que se dice se
  resalta en amarillo y "salta" (pop). Reemplaza al SRT palabra por palabra.
- Texto-gancho animado arriba (pop-in) y CTA al final, en el mismo archivo ASS.
- Zoom continuo en cada corte (Ken Burns), alternando acercar/alejar.
- Imagenes fijas (NASA, Wikimedia) sobre fondo difuminado del mismo cuadro, con zoom lento.
- Gradacion de color + vineta suave.

La fuente Poppins va dentro del repo (assets/fonts) y se pasa con `fontsdir`, asi el resultado
es igual en Windows y en el runner de GitHub sin instalar nada.
"""
import re
import subprocess

AMARILLO = "&H0000DCFF"   # ASS usa BGR: #FFDC00
BLANCO = "&H00FFFFFF"
CONTORNO = "&H00101010"
FONTS_DIR = "assets/fonts"

# Palabras capitalizadas comunes (inicio de frase) que NO se destacan como si fueran nombres
# propios o lugares, para que "El elefante..." no se resalte entero por error.
_MAYUS_COMUNES = {
    "EL", "LA", "LOS", "LAS", "UN", "UNA", "UNOS", "UNAS", "Y", "O", "PERO", "ASÍ", "HOY",
    "HAY", "EN", "CON", "POR", "SEGÚN", "ESA", "ESE", "ESTO", "ESTA", "ESTOS", "ESTAS",
    "SU", "SUS", "CADA", "MÁS", "MUY", "NO", "SE", "LE", "LES", "QUE", "CUANDO", "DONDE",
    "COMO", "SI", "TODO", "TODA", "TODOS", "TODAS", "OTRO", "OTRA", "CASI", "AUN", "AÚN",
    "DESPUÉS", "ANTES", "ENTONCES", "DESDE", "HASTA", "PARA", "SIN",
}


def _es_destacable(palabra: str) -> bool:
    """Nombres propios / lugares (capitalizados en el guion original, fuera de la lista de
    arranques de frase comunes): se resaltan en amarillo aunque no sea la palabra activa."""
    limpio = palabra.strip(".,;:!?¿¡\"'()")
    return bool(limpio) and limpio[0].isupper() and len(limpio) > 2 and limpio.upper() not in _MAYUS_COMUNES

GRADE = "eq=contrast=1.06:saturation=1.12:gamma=0.98,vignette=angle=PI/6"


MUSICA_DIR = "assets/music"


def elegir_musica(clave: str):
    """Pista de fondo de assets/music (mp3/wav/m4a), elegida de forma estable segun `clave`.
    Devuelve None si no hay pistas. Usar SOLO musica libre de derechos (p. ej. la Biblioteca de audio
    de YouTube Studio) para no arriesgar reclamos de copyright."""
    import glob
    import hashlib
    import os
    archivos = sorted(f for ext in ("mp3", "wav", "m4a") for f in glob.glob(os.path.join(MUSICA_DIR, f"*.{ext}")))
    if not archivos:
        return None
    return archivos[int(hashlib.md5(clave.encode()).hexdigest(), 16) % len(archivos)]


def mezcla_audio(i_voz: int, i_musica: int, volumen: float = 0.22) -> str:
    """Mezcla voz + musica: la musica se comprime (ducking) cuando hay voz. Salida: [aout]."""
    return (f"[{i_voz}:a]asplit=2[voz1][voz2];[{i_musica}:a]volume={volumen}[mv];"
            f"[mv][voz1]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=250[md];"
            f"[voz2][md]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]")


def _ass_t(seg: float) -> str:
    """Segundos -> H:MM:SS.cc (centesimas), formato de tiempo de ASS."""
    cs = int(round(max(seg, 0) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _srt_seg(t: str) -> float:
    h, m, resto = t.split(":")
    s, ms = resto.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def palabras_srt(path: str) -> list[tuple[float, float, str]]:
    """Lee el SRT palabra por palabra de edge-tts -> [(inicio, fin, palabra)], sin cues vacios."""
    contenido = open(path, encoding="utf-8").read().strip()
    out = []
    for bloque in contenido.split("\n\n"):
        lineas = bloque.strip().splitlines()
        if len(lineas) < 3:
            continue
        m = re.match(r"(\d\d:\d\d:\d\d,\d\d\d) --> (\d\d:\d\d:\d\d,\d\d\d)", lineas[1])
        texto = " ".join(lineas[2:]).strip()
        if m and texto:
            out.append((_srt_seg(m.group(1)), _srt_seg(m.group(2)), texto))
    return out


def agrupar(palabras, max_palabras=3, max_chars=15, pausa=0.30):
    """Agrupa palabras en lineas cortas: corta por cantidad, ancho o pausa de voz."""
    grupos, actual = [], []
    for i, p in enumerate(palabras):
        largo = sum(len(w[2]) for w in actual) + len(actual) + len(p[2])
        pausa_previa = actual and (p[0] - actual[-1][1]) >= pausa
        if actual and (len(actual) >= max_palabras or largo > max_chars or pausa_previa):
            grupos.append(actual)
            actual = []
        actual.append(p)
    if actual:
        grupos.append(actual)
    return grupos


def escribir_ass(ruta, palabras, W, H, dur, *, cap_size, cap_marginv, mayus=True,
                 hook_texto=None, hook_fin=3.0, hook_size=None, hook_marginv=None,
                 cta_texto=None, cta_ini=None, cta_size=None, cta_marginv=None,
                 flash_ini=None, flash_dur=0.12,
                 max_palabras=3, max_chars=15):
    hook_size = hook_size or int(cap_size * 1.45)
    hook_marginv = hook_marginv or int(H * 0.17)
    cta_size = cta_size or int(cap_size * 0.62)
    cta_marginv = cta_marginv or int(cap_marginv * 0.62)
    ol = max(int(cap_size * 0.085), 3)
    L = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
        "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,"
        "MarginV,Encoding",
        f"Style: Cap,Poppins,{cap_size},{BLANCO},{BLANCO},{CONTORNO},&H80000000,-1,0,0,0,100,100,0,0,1,{ol},2,2,"
        f"{int(W * 0.05)},{int(W * 0.05)},{cap_marginv},1",
        f"Style: Hook,Poppins,{hook_size},{AMARILLO},{AMARILLO},{CONTORNO},&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(int(hook_size * 0.08), 4)},3,8,{int(W * 0.06)},{int(W * 0.06)},{hook_marginv},1",
        f"Style: Cta,Poppins,{cta_size},{AMARILLO},{AMARILLO},{CONTORNO},&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{max(int(cta_size * 0.1), 3)},2,2,{int(W * 0.06)},{int(W * 0.06)},{cta_marginv},1",
        "", "[Events]",
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    grupos = agrupar(palabras, max_palabras, max_chars)
    for gi, g in enumerate(grupos):
        fin_grupo = (grupos[gi + 1][0][0] if gi + 1 < len(grupos) else g[-1][1] + 0.15)
        fin_grupo = min(fin_grupo, g[-1][1] + 0.45)   # no dejar texto colgado durante pausas largas
        for i, (ini, fin, _) in enumerate(g):
            fin_ev = g[i + 1][0] if i + 1 < len(g) else fin_grupo
            partes = []
            for j, (_, _, w_orig) in enumerate(g):
                w = w_orig.upper() if mayus else w_orig
                if j == i:
                    partes.append(f"{{\\1c{AMARILLO}&\\fscx100\\fscy100\\t(0,90,\\fscx112\\fscy112)}}{w}{{\\r}}")
                elif _es_destacable(w_orig):
                    # nombre propio / lugar: amarillo fijo aunque no sea la palabra activa
                    partes.append(f"{{\\1c{AMARILLO}&}}{w}{{\\r}}")
                else:
                    partes.append(w)
            L.append(f"Dialogue: 0,{_ass_t(ini)},{_ass_t(fin_ev)},Cap,,0,0,0,,{' '.join(partes)}")
    if hook_texto:
        L.append(f"Dialogue: 1,{_ass_t(0)},{_ass_t(min(hook_fin, dur))},Hook,,0,0,0,,"
                 f"{{\\fad(90,260)\\fscx135\\fscy135\\t(0,220,\\fscx100\\fscy100)}}{hook_texto.replace(chr(10), '\\N')}")
    if cta_texto and cta_ini is not None:
        L.append(f"Dialogue: 1,{_ass_t(cta_ini)},{_ass_t(dur + 0.1)},Cta,,0,0,0,,"
                 f"{{\\fad(220,0)}}{cta_texto.replace(chr(10), '\\N')}")
    if flash_ini is not None:
        # destello blanco en el corte del gancho a la revelacion (como en "Planeta Sin Explicar"):
        # un rectangulo dibujado a pantalla completa que arranca opaco y se desvanece rapido
        ms = max(int(flash_dur * 1000), 1)
        L.append(
            f"Dialogue: 5,{_ass_t(flash_ini)},{_ass_t(flash_ini + flash_dur)},Cap,,0,0,0,,"
            f"{{\\an7\\pos(0,0)\\bord0\\shad0\\1c&HFFFFFF&\\alpha&H00&\\t(0,{ms},\\alpha&HFF&)\\p1}}"
            f"m 0 0 l {W} 0 l {W} {H} l 0 {H}")
    open(ruta, "w", encoding="utf-8").write("\n".join(L) + "\n")


def _zoom(modo: str, a: float, d: float) -> str:
    """Factor de zoom en funcion de t (segundos desde el inicio del corte)."""
    return f"1+{a}*t/{d:.3f}" if modo == "in" else f"1+{a}-{a}*t/{d:.3f}"


def cadena_video(idx: int, tipo: str, inicio: float, dur: float, modo: str, W: int, H: int,
                 zoom: float = 0.10) -> str:
    """Filtro que deja la entrada `idx` como [v{idx}] de W x H, 30 fps, con zoom continuo.
    tipo 'video': recorta [inicio, inicio+dur] y llena el cuadro. tipo 'imagen': cuadro completo
    sobre su propio fondo difuminado. zoom=0 -> version sin movimiento (respaldo si el ffmpeg
    del equipo no soporta las expresiones con `t`)."""
    if tipo == "grafico":
        # Lienzo editorial ya compuesto a la relacion de aspecto final: no
        # necesita fondo difuminado ni recorte que mueva sus rotulos.
        return (f"[{idx}:v]trim=duration={dur:.3f},setpts=PTS-STARTPTS,"
                f"scale={W}:{H},fps=30,setsar=1,format=yuv420p[v{idx}]")
    if tipo == "video":
        base = (f"[{idx}:v]trim=start={inicio:.2f}:duration={dur:.2f},setpts=PTS-STARTPTS,"
                f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30")
        if zoom > 0:
            z = _zoom(modo, zoom, dur)
            base += f",scale=w='trunc({W}*({z})/2)*2':h='trunc({H}*({z})/2)*2':eval=frame,crop={W}:{H}"
        return base + f",setsar=1,format=yuv420p[v{idx}]"
    fondo = (f"[{idx}:v]fps=30,split[b{idx}][f{idx}];"
             f"[b{idx}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=40:6,"
             f"eq=brightness=-0.18:saturation=0.85[bb{idx}];")
    if zoom > 0:
        zi = _zoom(modo, zoom * 0.8, dur)
        frente = f"[f{idx}]scale=w='trunc({W}*({zi})/2)*2':h=-2:eval=frame[ff{idx}];"
    else:
        frente = f"[f{idx}]scale={W}:-2[ff{idx}];"
    return (fondo + frente +
            f"[bb{idx}][ff{idx}]overlay=x='(W-w)/2':y='(H-h)/2':shortest=1,setsar=1,format=yuv420p[v{idx}]")


def correr_ffmpeg(cmd: list) -> None:
    """Ejecuta ffmpeg mostrando el error real (las ultimas lineas de stderr) si falla; asi los logs
    de GitHub Actions dicen por que fallo un render en vez de un simple codigo de salida."""
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        cola = (r.stderr or "").strip().splitlines()[-6:]
        print("[ffmpeg] fallo (codigo %s): %s" % (r.returncode, " | ".join(cola)[:700]))
        raise subprocess.CalledProcessError(r.returncode, cmd)


def normalizar_parte(tipo: str, entrada: str, inicio: float, dur: float, modo: str, salida: str,
                     W: int, H: int, zoom: float) -> None:
    """Renderiza UN corte (video o imagen) ya en W x H, 30 fps, con su zoom, sin audio. Sirve para no abrir
    decenas de entradas a la vez en un solo ffmpeg (memoria). Si el zoom falla, reintenta sin el."""
    if tipo == "video":
        args = ["-stream_loop", "-1", "-t", f"{inicio + dur + 0.3:.2f}", "-i", entrada]
    else:
        args = ["-loop", "1", "-framerate", "30", "-t", f"{dur + 0.3:.2f}", "-i", entrada]

    def _run(z):
        correr_ffmpeg(["ffmpeg", "-y", "-loglevel", "error", *args,
                       "-filter_complex", cadena_video(0, tipo, inicio, dur, modo, W, H, z),
                       "-map", "[v0]", "-t", f"{dur:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast",
                       "-crf", "18", salida])
    try:
        _run(zoom)
    except subprocess.CalledProcessError:
        _run(0.0)
