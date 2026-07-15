"""Convierte el guion en voz (MP3) + subtitulos sincronizados (SRT) usando edge-tts (gratis)."""
import asyncio
import edge_tts

VOZ = "es-MX-JorgeNeural"  # alternativas: es-US-AlonsoNeural, es-CO-GonzaloNeural, es-MX-DaliaNeural (mujer)
VELOCIDAD = "+8%"          # un poco mas rapido retiene mejor en shorts


async def _generar(texto: str, mp3_path: str, srt_path: str):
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


def texto_a_voz(texto: str, mp3_path: str, srt_path: str):
    asyncio.run(_generar(texto, mp3_path, srt_path))
    print(f"[tts] audio -> {mp3_path} | subtitulos -> {srt_path}")


if __name__ == "__main__":
    texto_a_voz("Aquí va un dato de prueba. ¿Quieres un dato más? Sígueme.", "test.mp3", "test.srt")
