"""Pipeline diario de 1Dato+: toma el siguiente guion pendiente, genera voz,
ensambla el video, lo publica en YouTube y lo manda a Telegram (Facebook
queda manual por ahora, mientras la app espera la revision de Meta -- ver README).

Uso:
  python src/main.py                 -> produce y publica el video del dia
  python src/main.py --solo-video    -> produce el video sin publicarlo (para probar)
"""
import os
import sys
import json
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))
from tts import texto_a_voz
from build_video import construir_video

QUEUE = "data/queue.json"
OUT = "output"


def main(publicar: bool = True):
    cola = json.load(open(QUEUE, encoding="utf-8"))
    guion = next((g for g in cola if g["estado"] == "pendiente"), None)
    if not guion:
        print("[main] La cola esta vacia. Corre: python src/generate_scripts.py")
        sys.exit(1)

    print(f"[main] Produciendo #{guion['id']}: {guion['titulo']}")
    os.makedirs(OUT, exist_ok=True)
    base = os.path.join(OUT, guion["id"])
    mp3, srt, mp4 = f"{base}.mp3", f"{base}.srt", f"{base}.mp4"

    # 1. Voz + subtitulos
    texto_a_voz(guion["guion"], mp3, srt)

    # 2. Video
    construir_video(guion, mp3, srt, mp4)
    with open(os.path.join(OUT, "current_id.txt"), "w") as f:
        f.write(guion["id"])

    # 3. Publicar
    if publicar:
        descripcion = f"{guion['titulo']}\n\nSiempre hay un dato más. Sígueme: @soy1datomas\n\n{guion['hashtags']}"
        tags = [h.strip("#") for h in guion["hashtags"].split()]

        youtube_ok = False
        try:
            from upload_youtube import subir_youtube
            subir_youtube(mp4, guion["titulo"], descripcion, tags)
            youtube_ok = True
        except Exception as e:
            print(f"[main] YouTube fallo: {e}")

        # Facebook queda manual mientras la app espera la revision de Meta:
        # el alcance de los reels publicados por API queda restringido hasta
        # que la app pase a modo "Live". Mandamos el video a Telegram para
        # que se suba a mano desde el celular/PC.
        try:
            from send_telegram import enviar_video_telegram
            enviar_video_telegram(mp4, descripcion, guion["id"])
        except Exception as e:
            print(f"[main] Telegram fallo: {e}")

    # 4. Marcar como publicado (solo si de verdad se publico en YouTube;
    # si no, el guion se queda "pendiente" para reintentar en la siguiente
    # corrida, en vez de perderse silenciosamente de la cola).
    if publicar:
        if not youtube_ok:
            print("[main] No se publico en YouTube, el guion se queda pendiente para reintentar.")
            sys.exit(1)

        guion["estado"] = "publicado"
        guion["fecha"] = datetime.now().isoformat(timespec="minutes")
        json.dump(cola, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

        pendientes = sum(1 for g in cola if g["estado"] == "pendiente")
        print(f"[main] Listo. Quedan {pendientes} guiones en cola.")
        if pendientes <= 2:
            print("[main] AVISO: quedan pocos guiones, corre generate_scripts.py")
    else:
        print(f"[main] Video de prueba listo en {mp4}. La cola no se modifico (--solo-video).")


if __name__ == "__main__":
    main(publicar="--solo-video" not in sys.argv)
