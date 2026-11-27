"""Revisa los botones de Telegram y publica el video en Facebook y/o TikTok.

Dos modos:
  python src/telegram_bot_poll.py          -> revisa una vez y termina
  python src/telegram_bot_poll.py --loop    -> corre indefinidamente en esta
                                                PC, revisando cada pocos
                                                segundos (Ctrl+C para salir)

Pensado para correr LOCAL en la PC (antes corria via un cronjob externo
disparando un workflow de GitHub Actions; eso se retiro, ver telegram_bot.yml.git
en el historial si hace falta volver atras).

El video sale primero de output/<id>.mp4 si ya esta en esta PC (p. ej. un
video largo renderizado localmente); si no esta, se descarga del artifact de
GitHub Actions del dia (los shorts se renderizan en la nube via daily.yml).
Ese artifact dura 1 dia -- hay que tocar el boton dentro de ese dia o el
video fuente se pierde y hay que re-renderizar.

Requiere en .env: TELEGRAM_BOT_TOKEN. Para el fallback de artifacts tambien
GITHUB_TOKEN (personal access token con permiso "Actions: Read-only") y
GITHUB_REPOSITORY (p.ej. "undatomasec-tech/1datomas-bot").
"""
import os
import io
import json
import time
import zipfile
import subprocess
import requests
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
OFFSET_FILE = "data/telegram_offset.json"
PENDING_FILE = "data/telegram_pending.json"


def _ocultar_token(texto: str) -> str:
    return texto.replace(TELEGRAM_TOKEN, "***")

REDES = {"f": ["facebook"], "t": ["tiktok"], "a": ["facebook", "tiktok"]}
NOMBRES = {"facebook": "Facebook", "tiktok": "TikTok"}


# ------------------------------------------------------------------ video fuente
def _github_headers():
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repo:
        raise RuntimeError(
            "Falta GITHUB_TOKEN/GITHUB_REPOSITORY en .env para descargar el video "
            "(solo hace falta si el video no esta ya en output/)")
    return repo, {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}


def _descargar_video_artifact(guion_id: str, destino: str):
    repo, headers = _github_headers()
    gh_api = f"https://api.github.com/repos/{repo}"
    r = requests.get(f"{gh_api}/actions/artifacts", headers=headers,
                      params={"name": f"video-{guion_id}"})
    r.raise_for_status()
    artifacts = r.json()["artifacts"]
    if not artifacts:
        raise RuntimeError(f"No se encontro el artifact video-{guion_id} (¿ya expiro? dura 1 dia)")
    zip_resp = requests.get(artifacts[0]["archive_download_url"], headers=headers)
    zip_resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as z:
        with z.open(z.namelist()[0]) as f_in, open(destino, "wb") as f_out:
            f_out.write(f_in.read())


def _video_de(guion_id: str) -> tuple[str, bool]:
    """Devuelve (ruta, es_temporal). es_temporal=True si se descargo de un
    artifact y conviene borrarla despues de usarla."""
    local = os.path.join("output", f"{guion_id}.mp4")
    if os.path.exists(local):
        return local, False
    destino = f"tmp_pub_{guion_id}.mp4"
    _descargar_video_artifact(guion_id, destino)
    return destino, True


# ------------------------------------------------------------------ Telegram helpers
def _responder(callback_id: str, texto: str):
    requests.post(f"{API}/answerCallbackQuery",
                  data={"callback_query_id": callback_id, "text": texto[:200]})


def _mandar_texto(chat_id: int, texto: str):
    requests.post(f"{API}/sendMessage", data={"chat_id": chat_id, "text": texto})


def _actualizar_botones(chat_id: int, message_id: int, guion_id: str, publicado: dict):
    fila = []
    if not publicado.get("facebook"):
        fila.append({"text": "📘 Facebook", "callback_data": f"pub|f|{guion_id}"})
    if not publicado.get("tiktok"):
        fila.append({"text": "🎵 TikTok", "callback_data": f"pub|t|{guion_id}"})
    botones = [fila] if fila else []
    if len(fila) == 2:
        botones.append([{"text": "✅ Publicar en las dos", "callback_data": f"pub|a|{guion_id}"}])
    if not botones:
        botones = [[{"text": "✅ Publicado en Facebook y TikTok", "callback_data": "noop"}]]
    requests.post(f"{API}/editMessageReplyMarkup", data={
        "chat_id": chat_id, "message_id": message_id,
        "reply_markup": json.dumps({"inline_keyboard": botones}),
    })


def _texto_tiktok(caption: str) -> str:
    partes = caption.split("\n\n")
    titulo, hashtags = partes[0], partes[-1]
    return f"{titulo}\n{hashtags}"


# ------------------------------------------------------------------ publicadores
def _publicar_facebook(video_path: str, caption: str) -> str:
    from upload_facebook import subir_facebook_reel
    video_id = subir_facebook_reel(video_path, caption)
    return f"✅ Publicado en Facebook: https://www.facebook.com/reel/{video_id}"


def _publicar_tiktok(video_path: str, caption: str) -> str:
    from upload_tiktok import subir_tiktok_borrador
    publish_id = subir_tiktok_borrador(video_path, caption)
    return ("✅ Subido a TikTok (como borrador, falta abrir la app y darle publicar)\n"
            f"Código de envío: {publish_id}")


PUBLICAR = {"facebook": _publicar_facebook, "tiktok": _publicar_tiktok}


# ------------------------------------------------------------------ procesamiento
def _codigo_y_id(data: str):
    """Acepta el esquema nuevo 'pub|f|<id>' y, por compatibilidad con
    mensajes viejos sin tocar, el esquema antiguo 'fb_<id>' (solo Facebook)."""
    if data.startswith("pub|"):
        _, codigo, guion_id = data.split("|", 2)
        return codigo, guion_id
    if data.startswith("fb_"):
        return "f", data.split("_", 1)[1]
    return None, None


def procesar() -> bool:
    """Revisa updates nuevos de Telegram y publica lo que corresponda.
    Devuelve True si hubo cambios que conviene guardar/subir a git."""
    offset = json.load(open(OFFSET_FILE))["offset"] if os.path.exists(OFFSET_FILE) else 0
    pendientes = json.load(open(PENDING_FILE, encoding="utf-8")) if os.path.exists(PENDING_FILE) else {}

    r = requests.get(f"{API}/getUpdates", params={"offset": offset, "timeout": 25})
    r.raise_for_status()
    updates = r.json()["result"]
    if not updates:
        return False

    for u in updates:
        offset = u["update_id"] + 1
        cq = u.get("callback_query")
        if not cq:
            continue
        codigo, guion_id = _codigo_y_id(cq.get("data", ""))
        if codigo is None:
            continue

        chat_id = cq["message"]["chat"]["id"]
        message_id = cq["message"]["message_id"]
        info = pendientes.get(guion_id)

        if not info:
            _responder(cq["id"], "Ya no encuentro ese video (¿expiro o ya se proceso?).")
            continue

        info.setdefault("publicado", {})
        redes = [red for red in REDES.get(codigo, []) if not info["publicado"].get(red)]
        if not redes:
            _responder(cq["id"], "Ya estaba publicado ahi")
            continue

        try:
            video_path, es_temporal = _video_de(guion_id)
        except Exception as e:
            _responder(cq["id"], f"Error: {e}")
            print(f"[telegram] fallo descargando video de {guion_id}: {e}")
            continue

        hechos = []
        try:
            for red in redes:
                try:
                    confirmacion = PUBLICAR[red](video_path, info["caption"])
                    info["publicado"][red] = True
                    hechos.append(red)
                    _mandar_texto(chat_id, confirmacion)
                    if red == "tiktok":
                        _mandar_texto(chat_id, "📥 Pega este texto en el borrador y publica:")
                        _mandar_texto(chat_id, _texto_tiktok(info["caption"]))
                    print(f"[telegram] guion {guion_id} publicado en {red} por boton")
                except Exception as e:
                    _responder(cq["id"], f"{NOMBRES[red]}: {e}")
                    print(f"[telegram] fallo publicando {guion_id} en {red}: {e}")
        finally:
            if es_temporal and os.path.exists(video_path):
                try:
                    os.remove(video_path)
                except OSError:
                    pass

        if hechos:
            _responder(cq["id"], f"Publicado en {', '.join(NOMBRES[r] for r in hechos)}")
            _actualizar_botones(chat_id, message_id, guion_id, info["publicado"])
            if all(info["publicado"].get(red) for red in REDES["a"]):
                del pendientes[guion_id]

    json.dump({"offset": offset}, open(OFFSET_FILE, "w", encoding="utf-8"))
    json.dump(pendientes, open(PENDING_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return True


# ------------------------------------------------------------------ loop local
def _git(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _resolver_conflicto_de_autostash():
    """git pull --rebase --autostash puede dejar 'unmerged files' si el
    stash-pop automatico al final choca con un archivo que tambien cambio en
    origin (ej. data/reporte.md, que se regenera tanto a mano como por el
    workflow de GitHub) -- NO es un rebase en curso, asi que 'git rebase
    --abort' no lo arregla y el loop se queda repitiendo el mismo error para
    siempre sin llegar nunca a revisar los botones de Telegram.
    Se resuelve quedandose con la version de HEAD (origin) en los archivos en
    conflicto: son datos regenerables, nunca el estado propio del bot
    (PENDING_FILE/OFFSET_FILE ya quedan commiteados al final de cada vuelta
    exitosa, antes de que el autostash pueda agarrarlos)."""
    sin_resolver = _git("diff", "--name-only", "--diff-filter=U").stdout.split()
    if not sin_resolver:
        return
    print(f"[telegram] conflicto de autostash en {', '.join(sin_resolver)}; me quedo con la version de origin")
    for ruta in sin_resolver:
        _git("checkout", "HEAD", "--", ruta)
        _git("add", ruta)
    _git("stash", "drop")


def loop(intervalo: int = 3):
    print("[telegram] bot local corriendo (Ctrl+C para salir)")
    while True:
        try:
            pull = _git("pull", "--rebase", "--autostash", "-q")
            if pull.returncode != 0:
                print(f"[telegram] git pull fallo, reintento: {pull.stderr.strip()[:300]}")
                _git("rebase", "--abort")
                _resolver_conflicto_de_autostash()
            else:
                cambio = procesar()
                if cambio:
                    _git("add", PENDING_FILE, OFFSET_FILE)
                    commit = _git("commit", "-m", "telegram: procesar botones (local)")
                    if commit.returncode == 0:
                        push = _git("push", "-q")
                        if push.returncode != 0:
                            print(f"[telegram] git push fallo: {push.stderr.strip()[:300]}")
        except Exception as e:
            print(f"[telegram] error en el loop: {_ocultar_token(str(e))}")
        time.sleep(intervalo)


if __name__ == "__main__":
    import sys
    if "--loop" in sys.argv:
        # Una sola instancia: Telegram responde 409 Conflict si dos procesos piden getUpdates a la vez
        # (paso el 26-nov: el acceso directo de Inicio y un arranque manual quedaron corriendo juntos).
        # El puerto local queda tomado mientras el proceso viva y se libera solo si muere.
        import socket
        _candado = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            _candado.bind(("127.0.0.1", 47653))
        except OSError:
            print("[telegram] ya hay otro bot corriendo; esta copia se cierra.")
            sys.exit(3)  # iniciar_telegram_bot.bat no reintenta con este codigo
        loop()
    else:
        procesar()
