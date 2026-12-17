"""Envia el video generado a Telegram con botones para publicar en Facebook
y/o TikTok. Guarda la descripcion en data/telegram_pending.json (keyed por id
de guion) para que telegram_bot_poll.py sepa que texto usar cuando se
presione un boton."""
import os
import json
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
PENDING = "data/telegram_pending.json"


def enviar_video_telegram(video_path: str, caption: str, guion_id: str, ya_publicado: dict | None = None):
    ya_publicado = ya_publicado or {}
    if ya_publicado.get("facebook"):
        # Facebook ya se publico solo desde GitHub Actions: solo queda el boton de TikTok
        keyboard = {"inline_keyboard": [[{"text": "🎵 TikTok", "callback_data": f"pub|t|{guion_id}"}]]}
        caption = "✅ Ya publicado en Facebook automaticamente.\n\n" + caption
    else:
        keyboard = {"inline_keyboard": [
            [{"text": "📘 Facebook", "callback_data": f"pub|f|{guion_id}"},
             {"text": "🎵 TikTok", "callback_data": f"pub|t|{guion_id}"}],
            [{"text": "✅ Publicar en las dos", "callback_data": f"pub|a|{guion_id}"}],
        ]}
    with open(video_path, "rb") as f:
        r = requests.post(f"{API}/sendVideo", data={
            "chat_id": TELEGRAM_CHAT_ID,
            "caption": caption[:1024],
            "reply_markup": json.dumps(keyboard),
        }, files={"video": f})
    r.raise_for_status()

    pendientes = json.load(open(PENDING, encoding="utf-8")) if os.path.exists(PENDING) else {}
    pendientes[guion_id] = {"caption": caption, "publicado": dict(ya_publicado)}
    json.dump(pendientes, open(PENDING, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[telegram] video enviado con botones de Facebook/TikTok")


def enviar_mensaje_telegram(texto: str):
    """Manda un aviso de texto simple (sin video) al chat de Telegram configurado."""
    r = requests.post(f"{API}/sendMessage", data={"chat_id": TELEGRAM_CHAT_ID, "text": texto})
    r.raise_for_status()
