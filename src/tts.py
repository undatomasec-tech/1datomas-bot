"""Convierte el guion en voz (MP3) + subtitulos sincronizados (SRT).

Motor principal: edge-tts (gratis, voz de Microsoft Edge). Si falla (ej. el
error 403 que Microsoft empezo a devolver en oct-2026, ver
github.com/rany2/edge-tts/issues/490), cae a Kokoro (gratis, corre local sin
depender de ningun servicio externo; misma voz "Alex" que ya se usa en el
otro proyecto de video) como respaldo automatico. Es mas lento que edge-tts
en CPU (~2x el tiempo del audio resultante), pero solo se usa en los dias
que el servicio principal este caido.
"""
import asyncio
import os
import re
import subprocess
import wave
import edge_tts
import numpy as np

VOZ = "es-MX-JorgeNeural"  # alternativas: es-US-AlonsoNeural, es-CO-GonzaloNeural, es-MX-DaliaNeural (mujer)
VELOCIDAD = "+8%"          # un poco mas rapido retiene mejor en shorts

KOKORO_VOICE = os.environ.get("KOKORO_VOICE", "em_alex")
KOKORO_SR = 24000


async def _generar_edge(texto: str, mp3_path: str, srt_path: str):
    tts = edge_tts.Communicate(texto, VOZ, rate=VELOCIDAD, boundary="WordBoundary")
    submaker = edge_tts.SubMaker()
    with open(mp3_path, "wb") as f:
        async for chunk in tts.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                submaker.feed(chunk)
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(submaker.get_srt())


def _srt_tiempo(seg: float) -> str:
    ms = int(round(max(seg, 0) * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _duracion_sin_silencio_final(audio: np.ndarray, sr: int, umbral: float = 0.02, colchon: float = 0.08) -> float:
    """Duracion hasta el final del sonido audible (ignora la pausa muda que
    Kokoro deja al final de cada oracion), mas un pequeño colchon. Evita que
    esa pausa se le sume por error a la ultima palabra al repartir tiempos."""
    sobre_umbral = np.flatnonzero(np.abs(audio) > umbral)
    if len(sobre_umbral) == 0:
        return len(audio) / sr
    fin = (sobre_umbral[-1] + 1) / sr + colchon
    return min(fin, len(audio) / sr)


def _generar_kokoro(texto: str, mp3_path: str, srt_path: str):
    """Sintetiza el texto oracion por oracion (voz natural, con entonacion real
    entre palabras) y reparte el tiempo de cada palabra de forma proporcional
    a su largo dentro de la duracion real medida de su oracion. Kokoro no da
    tiempos por palabra en español (esa funcion solo esta implementada para
    ingles), asi que esto es una aproximacion, igual que con Piper."""
    from kokoro import KPipeline

    pipeline = KPipeline(lang_code="e")
    oraciones = re.split(r"(?<=[.!?])\s+", texto.strip())

    wav_path = mp3_path.rsplit(".", 1)[0] + "_kokoro.wav"
    bloques, t, n = [], 0.0, 0
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(KOKORO_SR)
        for oracion in oraciones:
            resultado = list(pipeline(oracion, voice=KOKORO_VOICE))[0]
            audio = resultado.audio.numpy()
            audio_int16 = np.clip(audio * 32767, -32768, 32767).astype(np.int16)
            wf.writeframes(audio_int16.tobytes())
            # Duracion real del audio escrito (con su pausa natural al final)...
            dur_audio_real = len(audio) / KOKORO_SR
            # ...pero solo repartimos las palabras hasta donde se deja de oir voz,
            # para que la ultima palabra no se "coma" la pausa muda de despues.
            dur_oracion = _duracion_sin_silencio_final(audio, KOKORO_SR)

            palabras = oracion.split()
            pesos = [len(p) + 1 for p in palabras]
            total_peso = sum(pesos) or 1
            t_local = 0.0
            for palabra, peso in zip(palabras, pesos):
                dur_palabra = dur_oracion * peso / total_peso
                inicio, fin = t + t_local, t + t_local + dur_palabra
                n += 1
                bloques.append(f"{n}\n{_srt_tiempo(inicio)} --> {_srt_tiempo(fin)}\n{palabra}\n")
                t_local += dur_palabra
            t += dur_audio_real

    subprocess.run(["ffmpeg", "-y", "-i", wav_path, mp3_path], check=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.remove(wav_path)
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(bloques))


def texto_a_voz(texto: str, mp3_path: str, srt_path: str):
    try:
        asyncio.run(_generar_edge(texto, mp3_path, srt_path))
        print(f"[tts] (edge-tts) audio -> {mp3_path} | subtitulos -> {srt_path}")
    except Exception as e:
        print(f"[tts] edge-tts fallo ({e}); usando Kokoro de respaldo")
        _generar_kokoro(texto, mp3_path, srt_path)
        print(f"[tts] (kokoro) audio -> {mp3_path} | subtitulos -> {srt_path}")


if __name__ == "__main__":
    texto_a_voz("Aquí va un dato de prueba. ¿Quieres un dato más? Sígueme.", "test.mp3", "test.srt")
