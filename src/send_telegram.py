"""Envia el video generado a Telegram con un boton "Subir a Facebook".
Guarda la descripcion en data/telegram_pending.json (keyed por id de guion)
para que telegram_bot_poll.py sepa que caption usar cuando se presione el boton."""
import os
import json
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
PENDING = "data/telegram_pending.json"


def enviar_video_telegram(video_path: str, caption: str, guion_id: str):
    keyboard = {"inline_keyboard": [[
        {"text": "📘 Subir a Facebook", "callback_data": f"fb_{guion_id}"}
    ]]}
    with open(video_path, "rb") as f:
        r = requests.post(f"{API}/sendVideo", data={
            "chat_id": TELEGRAM_CHAT_ID,
            "caption": caption[:1024],
            "reply_markup": json.dumps(keyboard),
        }, files={"video": f})
    r.raise_for_status()

    pendientes = json.load(open(PENDING, encoding="utf-8")) if os.path.exists(PENDING) else {}
    pendientes[guion_id] = {"caption": caption}
    json.dump(pendientes, open(PENDING, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[telegram] video enviado con boton de Facebook")


def enviar_mensaje_telegram(texto: str):
    """Manda un aviso de texto simple (sin video) al chat de Telegram configurado."""
    r = requests.post(f"{API}/sendMessage", data={"chat_id": TELEGRAM_CHAT_ID, "text": texto})
    r.raise_for_status()
