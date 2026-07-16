"""Envia el video generado a Telegram, para subirlo manualmente a Facebook
mientras la app sigue en revision de Meta (permisos avanzados pendientes)."""
import os
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"


def enviar_video_telegram(video_path: str, caption: str):
    with open(video_path, "rb") as f:
        r = requests.post(f"{API}/sendVideo", data={
            "chat_id": TELEGRAM_CHAT_ID,
            "caption": caption[:1024],
        }, files={"video": f})
    r.raise_for_status()
    print("[telegram] video enviado")
