"""Revisa si el usuario presiono el boton "Subir a Facebook" en Telegram y,
si es asi, descarga el video (Telegram ya lo tiene guardado) y lo publica
como reel en la pagina de Facebook.

Pensado para correr cada pocos minutos via un cronjob externo (cron-job.org)
que dispare este workflow con workflow_dispatch.
"""
import os
import json
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
OFFSET_FILE = "data/telegram_offset.json"
PENDING_FILE = "data/telegram_pending.json"


def _descargar_video(file_id: str, destino: str):
    r = requests.get(f"{API}/getFile", params={"file_id": file_id})
    r.raise_for_status()
    file_path = r.json()["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{TELEGRAM_TOKEN}/{file_path}"
    with requests.get(url, stream=True) as resp, open(destino, "wb") as f:
        for chunk in resp.iter_content(8192):
            f.write(chunk)


def _responder(callback_id: str, texto: str):
    requests.post(f"{API}/answerCallbackQuery",
                  data={"callback_query_id": callback_id, "text": texto})


def _marcar_hecho(chat_id: int, message_id: int, texto_boton: str):
    requests.post(f"{API}/editMessageReplyMarkup", data={
        "chat_id": chat_id,
        "message_id": message_id,
        "reply_markup": json.dumps({"inline_keyboard": [[{"text": texto_boton, "callback_data": "noop"}]]}),
    })


def procesar():
    offset = json.load(open(OFFSET_FILE))["offset"] if os.path.exists(OFFSET_FILE) else 0
    pendientes = json.load(open(PENDING_FILE, encoding="utf-8")) if os.path.exists(PENDING_FILE) else {}

    r = requests.get(f"{API}/getUpdates", params={"offset": offset, "timeout": 0})
    r.raise_for_status()
    updates = r.json()["result"]

    for u in updates:
        offset = u["update_id"] + 1
        cq = u.get("callback_query")
        if not cq or not cq.get("data", "").startswith("fb_"):
            continue

        guion_id = cq["data"].split("_", 1)[1]
        chat_id = cq["message"]["chat"]["id"]
        message_id = cq["message"]["message_id"]
        info = pendientes.get(guion_id)

        if not info:
            _responder(cq["id"], "Ya no encuentro ese video (¿ya se subio o expiro?).")
            continue

        try:
            destino = f"tmp_fb_{guion_id}.mp4"
            _descargar_video(info["file_id"], destino)
            from upload_facebook import subir_facebook_reel
            subir_facebook_reel(destino, info["caption"])
            _responder(cq["id"], "Publicado en Facebook")
            _marcar_hecho(chat_id, message_id, "✅ Subido a Facebook")
            del pendientes[guion_id]
            print(f"[telegram] guion {guion_id} publicado en Facebook por boton")
        except Exception as e:
            _responder(cq["id"], f"Error: {e}"[:200])
            print(f"[telegram] fallo publicando guion {guion_id}: {e}")

    json.dump({"offset": offset}, open(OFFSET_FILE, "w", encoding="utf-8"))
    json.dump(pendientes, open(PENDING_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    procesar()
