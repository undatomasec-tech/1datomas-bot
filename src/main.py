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
AVISOS = "data/avisos.json"
OUT = "output"


def _avisar_telegram(texto: str):
    try:
        from send_telegram import enviar_mensaje_telegram
        enviar_mensaje_telegram(texto)
    except Exception as e:
        print(f"[main] Aviso telegram fallo: {e}")


def _avisar_una_vez_por_dia(avisos: dict, clave: str, texto: str):
    """Manda el aviso por Telegram solo si no se mando ya hoy (para no repetirlo
    en las 3 corridas diarias)."""
    hoy = datetime.now().date().isoformat()
    if avisos.get(clave) != hoy:
        _avisar_telegram(texto)
        avisos[clave] = hoy


def descripcion_facebook(guion: dict) -> str:
    """Texto del reel en Facebook: sin #shorts ni el @ de YouTube (alla no sirven), con una
    invitacion a comentar y a seguir la pagina (Facebook premia comentarios y seguidores)."""
    tags = " ".join(h for h in guion.get("hashtags", "").split() if h.lower() != "#shorts")
    return (f"{guion['titulo']}\n\n"
            "¿Qué te pareció esta historia? Cuéntamelo en los comentarios 👇\n\n"
            "👉 Sigue la página para una historia real cada día.\n\n"
            f"{tags}").strip()


def main(publicar: bool = True):
    if publicar:
        from calendario import turno_short
        ok, motivo = turno_short()
        if not ok:
            print(f"[main] Turno inactivo segun data/calendario.json ({motivo}): no se publica.")
            return
    cola = json.load(open(QUEUE, encoding="utf-8"))
    avisos = json.load(open(AVISOS, encoding="utf-8")) if os.path.exists(AVISOS) else {}

    # Aviso preventivo: el token de YouTube (app en modo Prueba) caduca solo
    # a los 7 dias sin renovar.
    # Desde el 2026-11-30 la app de Google esta "En produccion" (yt_app_produccion): el token ya no caduca.
    regenerado = avisos.get("yt_token_regenerado")
    if regenerado and not avisos.get("yt_app_produccion"):
        dias = (datetime.now().date() - datetime.fromisoformat(regenerado).date()).days
        if dias >= 5:
            _avisar_una_vez_por_dia(
                avisos, "ultimo_aviso_token",
                f"⚠️ 1Dato+: el token de YouTube tiene {dias} dias. Google lo vence a los 7 "
                "dias sin renovar (app en modo Prueba) y el bot deja de publicar. Hay que regenerarlo.")

    guion = next((g for g in cola if g["estado"] == "pendiente"), None)
    if not guion:
        _avisar_una_vez_por_dia(
            avisos, "ultimo_aviso_cola_vacia",
            "🚨 1Dato+: la cola de guiones esta vacia. Agrega guiones nuevos para que sigan las publicaciones.")
        json.dump(avisos, open(AVISOS, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("[main] La cola esta vacia. Corre: python src/generate_scripts.py")
        sys.exit(1)

    print(f"[main] Produciendo #{guion['id']}: {guion['titulo']}")
    os.makedirs(OUT, exist_ok=True)
    base = os.path.join(OUT, guion["id"])
    mp3, srt, mp4 = f"{base}.mp3", f"{base}.srt", f"{base}.mp4"

    # 1. Voz + subtitulos
    texto_a_voz(guion["guion"], mp3, srt)

    # 2. Video
    try:
        construir_video(guion, mp3, srt, mp4)
    except Exception as e:
        # sin esto el fallo solo se veria entrando a GitHub Actions
        _avisar_telegram(f"🚨 1Dato+: fallo el render del video #{guion['id']} ({guion['titulo']}): {str(e)[:300]}")
        raise
    with open(os.path.join(OUT, "current_id.txt"), "w") as f:
        f.write(guion["id"])

    # 3. Publicar
    if publicar:
        descripcion = f"{guion['titulo']}\n\n👉 Suscríbete y sigue @soy1datomas: un dato más cada día.\n\n{guion['hashtags']}"
        tags = [h.strip("#") for h in guion["hashtags"].split()]

        youtube_ok = False
        try:
            from upload_youtube import subir_youtube
            guion["youtube_id"] = subir_youtube(mp4, guion["titulo"], descripcion, tags)
            youtube_ok = True
        except Exception as e:
            print(f"[main] YouTube fallo: {e}")

        # Facebook: automatico si data/calendario.json tiene "facebook_auto": true (desde 2026-12-17).
        # Solo si YouTube salio bien, para no publicar en Facebook un guion que se va a reintentar.
        ya = {}
        try:
            from upload_facebook import facebook_activo, subir_facebook_reel
            if youtube_ok and facebook_activo() and not guion.get("facebook_id"):
                guion["facebook_id"] = subir_facebook_reel(mp4, descripcion_facebook(guion))
                ya["facebook"] = True
        except Exception as e:
            print(f"[main] Facebook fallo: {e}")
            _avisar_una_vez_por_dia(avisos, "ultimo_aviso_facebook",
                                    f"⚠️ 1Dato+: no se pudo publicar en Facebook automaticamente ({str(e)[:200]}). "
                                    "El video llega igual por Telegram con el boton de Facebook.")
        # El video va a Telegram: botones para lo que falte (TikTok, y Facebook si no salio solo).
        try:
            from send_telegram import enviar_video_telegram
            enviar_video_telegram(mp4, descripcion, guion["id"], ya)
        except Exception as e:
            print(f"[main] Telegram fallo: {e}")

    # 4. Marcar como publicado (solo si de verdad se publico en YouTube;
    # si no, el guion se queda "pendiente" para reintentar en la siguiente
    # corrida, en vez de perderse silenciosamente de la cola).
    if publicar:
        if not youtube_ok:
            json.dump(avisos, open(AVISOS, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            print("[main] No se publico en YouTube, el guion se queda pendiente para reintentar.")
            sys.exit(1)

        guion["estado"] = "publicado"
        guion["fecha"] = datetime.now().isoformat(timespec="minutes")
        json.dump(cola, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

        pendientes = sum(1 for g in cola if g["estado"] == "pendiente")
        print(f"[main] Listo. Quedan {pendientes} guiones en cola.")
        if pendientes <= 2:
            _avisar_una_vez_por_dia(
                avisos, "ultimo_aviso_guiones",
                f"⚠️ 1Dato+: quedan solo {pendientes} guiones pendientes en la cola. Hay que agregar mas pronto.")
            print("[main] AVISO: quedan pocos guiones, corre generate_scripts.py")
    else:
        print(f"[main] Video de prueba listo en {mp4}. La cola no se modifico (--solo-video).")

    json.dump(avisos, open(AVISOS, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main(publicar="--solo-video" not in sys.argv)
