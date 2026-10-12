"""Convierte el guion en voz (MP3) + subtitulos sincronizados (SRT).

Motor principal: edge-tts (gratis, voz de Microsoft Edge). Si falla (ej. el
error 403 que Microsoft empezo a devolver en oct-2026, ver
github.com/rany2/edge-tts/issues/490), cae a Piper (gratis, corre local,
sin depender de ningun servicio externo) como respaldo automatico.
"""
import asyncio
import os
import subprocess
import wave
import edge_tts

VOZ = "es-MX-JorgeNeural"  # alternativas: es-US-AlonsoNeural, es-CO-GonzaloNeural, es-MX-DaliaNeural (mujer)
VELOCIDAD = "+8%"          # un poco mas rapido retiene mejor en shorts

PIPER_MODEL = os.environ.get("PIPER_MODEL_PATH", ".tools/piper/es_MX-claude-high.onnx")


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


def _generar_piper(texto: str, mp3_path: str, srt_path: str):
    """Sintetiza palabra por palabra (mide la duracion real de cada una, en vez
    de estimarla) y arma un SRT palabra-por-palabra igual al de edge-tts, para
    que el resto del pipeline (subtitulos karaoke, etc.) no note la diferencia."""
    from piper.voice import PiperVoice

    voice = PiperVoice.load(PIPER_MODEL)
    palabras = texto.split()

    wav_path = mp3_path.rsplit(".", 1)[0] + "_piper.wav"
    bloques, t = [], 0.0
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        primero = True
        for i, palabra in enumerate(palabras, start=1):
            chunks = list(voice.synthesize(palabra))
            if primero and chunks:
                wf.setframerate(chunks[0].sample_rate)
                primero = False
            dur = 0.0
            for c in chunks:
                wf.writeframes(c.audio_int16_bytes)
                dur += len(c.audio_float_array) / c.sample_rate
            inicio, fin = t, t + dur
            bloques.append(f"{i}\n{_srt_tiempo(inicio)} --> {_srt_tiempo(fin)}\n{palabra}\n")
            t = fin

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
        print(f"[tts] edge-tts fallo ({e}); usando Piper de respaldo")
        _generar_piper(texto, mp3_path, srt_path)
        print(f"[tts] (piper) audio -> {mp3_path} | subtitulos -> {srt_path}")


if __name__ == "__main__":
    texto_a_voz("Aquí va un dato de prueba. ¿Quieres un dato más? Sígueme.", "test.mp3", "test.srt")
