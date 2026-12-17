"""Pipeline del video LARGO semanal de 1Dato+ (compilacion de 8 datos, ~5 min).

Los Shorts atraen y el video largo convierte: es lo que suma las 4.000 horas de
reproduccion que exige la monetizacion (las horas de Shorts no cuentan).

Uso:
  python src/main_long.py                 -> produce y publica el siguiente video largo
  python src/main_long.py --solo-video    -> lo produce sin publicar (para probar)
"""
import os
import sys
import json
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

sys.path.insert(0, os.path.dirname(__file__))
from tts import texto_a_voz
from build_long import construir_video_largo

QUEUE = "data/long_queue.json"
OUT = "output"


def _avisar_telegram(texto: str):
    try:
        from send_telegram import enviar_mensaje_telegram
        enviar_mensaje_telegram(texto)
    except Exception as e:
        print(f"[largo] Aviso telegram fallo: {e}")


def main(publicar: bool = True):
    cola = json.load(open(QUEUE, encoding="utf-8"))
    # Turno automatico diario: si ya salio un largo hace menos de 20 h (ej. uno lanzado a mano), se salta
    # el dia para no publicar dos seguidos. Turno = schedule de GitHub o cron-job.org (PROGRAMADO=1).
    # Las corridas a mano no se saltan.
    if publicar and (os.environ.get("GITHUB_EVENT_NAME") == "schedule" or os.environ.get("PROGRAMADO") == "1"):
        from calendario import dia_largo
        ok, motivo = dia_largo()
        if not ok:
            print(f"[largo] Hoy no toca largo segun data/calendario.json ({motivo}).")
            return
        fechas = [datetime.fromisoformat(g["fecha"]) for g in cola if g.get("estado") == "publicado" and g.get("fecha")]
        if fechas and (datetime.now() - max(fechas)).total_seconds() < 20 * 3600:
            print(f"[largo] Ya se publico un largo el {max(fechas)} (hace menos de 20 h): hoy no se publica otro.")
            return
    guion = next((g for g in cola if g["estado"] == "pendiente"), None)
    if not guion:
        _avisar_telegram("🚨 1Dato+: no quedan guiones de VIDEO LARGO en data/long_queue.json.")
        print("[largo] La cola de videos largos esta vacia.")
        sys.exit(1)

    print(f"[largo] Produciendo #{guion['id']}: {guion['titulo']}")
    os.makedirs(OUT, exist_ok=True)
    base = os.path.join(OUT, guion["id"])
    mp3, srt, mp4 = f"{base}.mp3", f"{base}.srt", f"{base}.mp4"

    texto = " ".join(s["texto"] for s in guion["segmentos"])
    texto_a_voz(texto, mp3, srt)
    _, miniatura = construir_video_largo(guion, mp3, srt, mp4)

    if not publicar:
        print(f"[largo] Video de prueba listo en {mp4}. La cola no se modifico (--solo-video).")
        return

    from upload_youtube import subir_youtube
    tags = [h.strip("#") for h in guion["hashtags"].split()]
    try:
        # Por seguridad el valor por defecto es 'unlisted': se revisa el video y se pasa a publico desde Studio
        # (o se dispara el workflow con privacidad=public).
        video_id = subir_youtube(mp4, guion["titulo"], guion["descripcion"], tags, short=False,
                                 miniatura=miniatura, privacidad=os.environ.get("PRIVACIDAD") or "unlisted")
    except Exception as e:
        print(f"[largo] YouTube fallo: {e}")
        sys.exit(1)

    guion["estado"] = "publicado"
    guion["fecha"] = datetime.now().isoformat(timespec="minutes")
    guion["youtube_id"] = video_id
    json.dump(cola, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # Facebook: el mismo largo como video de la pagina (solo si en YouTube salio publico: las pruebas
    # no listadas no se suben). Si falla, YouTube ya quedo publicado y solo se avisa.
    fb = ""
    try:
        from upload_facebook import facebook_activo, subir_facebook_video
        if facebook_activo() and (os.environ.get("PRIVACIDAD") or "unlisted") == "public":
            desc_fb = guion["descripcion"] + f"\n\nTambién en YouTube: https://youtu.be/{video_id}"
            guion["facebook_id"] = subir_facebook_video(mp4, guion["titulo"], desc_fb, miniatura=miniatura)
            json.dump(cola, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            fb = "\n📘 Tambien publicado en Facebook."
    except Exception as e:
        print(f"[largo] Facebook fallo: {e}")
        fb = f"\n⚠️ No se pudo subir a Facebook: {str(e)[:200]}"
    _avisar_telegram(
        f"🎬 1Dato+: video largo publicado -> https://youtu.be/{video_id}\n"
        "Pendiente a mano: en YouTube Studio, abre 3 a 5 Shorts del mismo tema -> 'Video relacionado' "
        "-> elige este video (no hay API para eso)." + fb)
    pendientes = sum(1 for g in cola if g["estado"] == "pendiente")
    print(f"[largo] Listo. Quedan {pendientes} guiones largos en cola.")


if __name__ == "__main__":
    main(publicar="--solo-video" not in sys.argv)
