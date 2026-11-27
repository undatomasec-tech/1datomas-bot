"""Revisa los botones de Telegram y publica el video en Facebook y/o TikTok.

Dos modos:
  python src/telegram_bot_poll.py          -> revisa una vez y termina
  python src/telegram_bot_poll.py --loop    -> corre indefinidamente en esta
                                                PC, revisando cada pocos
                                                segundos (Ctrl+C para salir)

Pensado para correr LOCAL en la PC (antes corria via un cronjob externo
disparando un workflow de GitHub Actions; eso se retiro, ver telegram_bot.yml.git
en el historial si hace falta volver atras).

De donde sale el video (en orden): output/<id>.mp4 si ya esta en esta PC ->
artifact de GitHub Actions (dura 2 dias) -> el propio Short ya publicado en
YouTube (yt-dlp, H.264), asi un boton viejo nunca se queda sin video.

AUTO-RECUPERACION (ver tambien src/salud.py y src/vigilante.py):
- si publicar falla por un corte de internet u otro error pasajero, se anota en
  data/reintentos.json y se reintenta solo (2, 5, 15, 30, 60, 120 min); solo se
  avisa al usuario si se agotan los intentos o si el error necesita a una persona
  (token vencido, permiso revocado).
- los cortes de internet no llenan la ventana de errores: se anota el inicio y el
  fin del corte en data/telegram_bot.log.
- cada vuelta deja un latido en data/bot_salud.json; el vigilante reinicia el bot
  si ese latido se detiene.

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

from salud import log, latido, avisar, es_error_de_red, leer_json, guardar_json

load_dotenv()

TELEGRAM_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
OFFSET_FILE = "data/telegram_offset.json"
PENDING_FILE = "data/telegram_pending.json"
QUEUE_FILE = "data/queue.json"
REINTENTOS_FILE = "data/reintentos.json"   # local, no se versiona
ESPERAS_MIN = [2, 5, 15, 30, 60, 120]       # tras el ultimo, se avisa al usuario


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
                     params={"name": f"video-{guion_id}"}, timeout=60)
    r.raise_for_status()
    artifacts = [a for a in r.json()["artifacts"] if not a.get("expired")]
    if not artifacts:
        raise FileNotFoundError(f"No se encontro el artifact video-{guion_id} (expiro)")
    zip_resp = requests.get(artifacts[0]["archive_download_url"], headers=headers, timeout=300)
    zip_resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as z:
        with z.open(z.namelist()[0]) as f_in, open(destino, "wb") as f_out:
            f_out.write(f_in.read())


def _youtube_id(guion_id: str) -> str | None:
    for g in leer_json(QUEUE_FILE, []):
        if g.get("id") == guion_id:
            return g.get("youtube_id")
    return None


def _descargar_de_youtube(guion_id: str, destino: str):
    """Plan B cuando el artifact ya expiro: baja el propio Short publicado en H.264
    (AV1, que YouTube da por defecto, lo rechazan a veces Facebook/TikTok)."""
    yt = _youtube_id(guion_id)
    if not yt:
        raise RuntimeError(f"el video {guion_id} ya no esta en GitHub y no tiene youtube_id en la cola")
    r = subprocess.run(["yt-dlp", "-q", "--no-warnings", "-f", "bv*[vcodec^=avc1]+ba[ext=m4a]/b[vcodec^=avc1]",
                        "--merge-output-format", "mp4", "-o", destino, f"https://www.youtube.com/shorts/{yt}"],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not os.path.exists(destino):
        raise RuntimeError(f"yt-dlp no pudo bajar {yt}: {r.stderr.strip()[:200]}")
    log(f"[telegram] video {guion_id} recuperado de YouTube ({yt}) porque el artifact expiro")


def _video_de(guion_id: str) -> tuple[str, bool]:
    """Devuelve (ruta, es_temporal). es_temporal=True si se descargo y conviene
    borrarla despues de usarla."""
    local = os.path.join("output", f"{guion_id}.mp4")
    if os.path.exists(local):
        return local, False
    destino = f"tmp_pub_{guion_id}.mp4"
    try:
        _descargar_video_artifact(guion_id, destino)
    except FileNotFoundError:
        _descargar_de_youtube(guion_id, destino)
    return destino, True


# ------------------------------------------------------------------ Telegram helpers
def _post_seguro(metodo: str, datos: dict, intentos: int = 3) -> bool:
    """Mensajes de Telegram que NUNCA deben romper el flujo: si fallaran a mitad de procesar(),
    el estado (que ya se publico) no se guardaria y el video se subiria duplicado."""
    for i in range(intentos):
        try:
            r = requests.post(f"{API}/{metodo}", data=datos, timeout=30)
            if r.status_code < 500:
                return r.ok
        except Exception:
            pass
        time.sleep(3 * (i + 1))
    log(f"[telegram] no pude hacer {metodo} tras {intentos} intentos")
    return False


def _responder(callback_id: str, texto: str):
    _post_seguro("answerCallbackQuery", {"callback_query_id": callback_id, "text": texto[:200]}, intentos=1)


def _mandar_texto(chat_id: int, texto: str):
    _post_seguro("sendMessage", {"chat_id": chat_id, "text": texto}, intentos=5)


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
    _post_seguro("editMessageReplyMarkup", {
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


def _error_de_cuenta(red: str, e: Exception) -> str | None:
    """Errores que NO se arreglan reintentando: hay que renovar un permiso a mano.
    Devuelve la instruccion para el usuario, o None si vale la pena reintentar."""
    t = str(e)
    if red == "tiktok" and ("--autorizar" in t or "access_token_invalid" in t or "scope_not_authorized" in t):
        return ("TikTok pide volver a dar permiso a la app. Abre Claude Code y escribe: "
                "\"renueva el permiso de TikTok\".")
    resp = getattr(e, "response", None)
    if red == "facebook" and resp is not None:
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        if err.get("code") in (190, 102, 10, 200) or err.get("type") == "OAuthException":
            return ("El token de Facebook vencio o perdio permisos. Abre Claude Code y escribe: "
                    "\"renueva el token de Facebook\".")
    return None


def _boton_reenviar(chat_id: int, texto: str, guion_id: str):
    """TikTok a veces responde 'enviado a tu bandeja' y el borrador nunca aparece en la app (paso 3 veces
    el 27-nov; el reenvio siempre llego). No hay forma de detectarlo desde la API, asi que el usuario
    tiene un boton para reenviar con un toque."""
    _post_seguro("sendMessage", {"chat_id": chat_id, "text": texto, "reply_markup": json.dumps(
        {"inline_keyboard": [[{"text": "🔁 No me llegó: reenviar a TikTok", "callback_data": f"pub|r|{guion_id}"}]]})},
        intentos=5)


def _caption_desde_cola(guion_id: str) -> str | None:
    for g in leer_json(QUEUE_FILE, []):
        if g.get("id") == guion_id:
            return f"{g['titulo']}\n\n{g.get('hashtags', '')}"
    return None


def _publicar_en(red: str, guion_id: str, info: dict, chat_id: int, video_path: str):
    confirmacion = PUBLICAR[red](video_path, info["caption"])
    info["publicado"][red] = True
    log(f"[telegram] guion {guion_id} publicado en {red}")
    # A partir de aqui YA esta publicado: si el aviso por Telegram falla (corte de internet) NO debe
    # contar como fallo de publicacion, o el reintento lo subiria duplicado.
    if red == "tiktok":
        _mandar_texto(chat_id, confirmacion)
        _mandar_texto(chat_id, _texto_tiktok(info["caption"]))
        _boton_reenviar(chat_id, "📥 Pega el texto de arriba en el borrador y publica. Si en unos minutos el "
                                 "borrador no aparece en TikTok, toca este botón:", guion_id)
    else:
        _mandar_texto(chat_id, confirmacion)  # nunca lanza excepcion (ver _post_seguro)


def _reenviar_tiktok(cq: dict, guion_id: str, pendientes: dict):
    chat_id = cq["message"]["chat"]["id"]
    info = pendientes.get(guion_id)
    caption = (info or {}).get("caption") or _caption_desde_cola(guion_id)
    if not caption:
        _responder(cq["id"], "No encuentro ese video en la cola.")
        return
    _responder(cq["id"], "Reenviando a TikTok…")
    try:
        video_path, temporal = _video_de(guion_id)
        try:
            _publicar_en("tiktok", guion_id, {"caption": caption, "publicado": {}}, chat_id, video_path)
        finally:
            if temporal and os.path.exists(video_path):
                os.remove(video_path)
        log(f"[telegram] {guion_id} reenviado a TikTok a pedido del usuario")
    except Exception as e:
        log(f"[telegram] fallo el reenvio de {guion_id} a TikTok: {e}")
        _mandar_texto(chat_id, f"❌ No pude reenviar {guion_id} a TikTok ({str(e)[:150]}). "
                               "Vuelve a tocar el botón en unos minutos.")


# ------------------------------------------------------------------ cola de reintentos
def _encolar(guion_id: str, red: str, chat_id: int, message_id: int, error: Exception):
    rein = leer_json(REINTENTOS_FILE, [])
    if any(x["guion_id"] == guion_id and x["red"] == red for x in rein):
        return
    rein.append({"guion_id": guion_id, "red": red, "chat_id": chat_id, "message_id": message_id,
                 "intento": 0, "proximo": time.time() + ESPERAS_MIN[0] * 60,
                 "ultimo_error": str(error)[:300]})
    guardar_json(REINTENTOS_FILE, rein)
    motivo = "se cortó el internet" if es_error_de_red(error) else "dio un error"
    _mandar_texto(chat_id, f"⏳ {NOMBRES[red]} ({guion_id}): {motivo}. Lo reintento solo, "
                           f"no hace falta que hagas nada; te aviso cuando quede.")
    log(f"[telegram] {guion_id}/{red} a la cola de reintentos: {str(error)[:200]}")


def _fallo(guion_id: str, red: str, chat_id: int, message_id: int, error: Exception):
    """Decide que hacer con un fallo: aviso inmediato si es de cuenta, si no, reintento."""
    instruccion = _error_de_cuenta(red, error)
    if instruccion:
        log(f"[telegram] {guion_id}/{red} necesita al usuario: {str(error)[:200]}")
        avisar(f"cuenta_{red}", f"🔑 1Dato+: {instruccion}", cada_h=12)
        _mandar_texto(chat_id, f"❌ {NOMBRES[red]} ({guion_id}): {instruccion}")
        return
    _encolar(guion_id, red, chat_id, message_id, error)


def procesar_reintentos() -> bool:
    """Reintenta lo que toque. Devuelve True si cambio telegram_pending.json."""
    rein = leer_json(REINTENTOS_FILE, [])
    if not rein:
        return False
    pendientes = leer_json(PENDING_FILE, {})
    ahora, quedan, cambio = time.time(), [], False
    for x in rein:
        info = pendientes.get(x["guion_id"])
        if not info or (info.get("publicado") or {}).get(x["red"]):
            continue  # ya se publico (p. ej. el usuario toco el boton de nuevo)
        if x["proximo"] > ahora:
            quedan.append(x)
            continue
        info.setdefault("publicado", {})
        try:
            video_path, temporal = _video_de(x["guion_id"])
            try:
                _publicar_en(x["red"], x["guion_id"], info, x["chat_id"], video_path)
            finally:
                if temporal and os.path.exists(video_path):
                    os.remove(video_path)
            _actualizar_botones(x["chat_id"], x["message_id"], x["guion_id"], info["publicado"])
            if all(info["publicado"].get(r) for r in REDES["a"]):
                del pendientes[x["guion_id"]]
            cambio = True
            log(f"[telegram] reintento OK: {x['guion_id']}/{x['red']} (intento {x['intento'] + 1})")
        except Exception as e:
            x["intento"] += 1
            x["ultimo_error"] = str(e)[:300]
            instruccion = _error_de_cuenta(x["red"], e)
            if instruccion or x["intento"] >= len(ESPERAS_MIN):
                log(f"[telegram] reintentos agotados {x['guion_id']}/{x['red']}: {str(e)[:200]}")
                _mandar_texto(x["chat_id"],
                              f"❌ No pude subir {x['guion_id']} a {NOMBRES[x['red']]} tras {x['intento']} intentos. "
                              + (instruccion or "Abre Claude Code y escribe: \"revisa el bot\" (el detalle "
                                                "queda en data/telegram_bot.log)."))
                continue
            x["proximo"] = ahora + ESPERAS_MIN[x["intento"]] * 60
            log(f"[telegram] reintento {x['intento']} fallo {x['guion_id']}/{x['red']}, "
                f"siguiente en {ESPERAS_MIN[x['intento']]} min: {str(e)[:150]}")
            quedan.append(x)
    guardar_json(REINTENTOS_FILE, quedan)
    if cambio:
        guardar_json(PENDING_FILE, pendientes)
    return cambio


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

    r = requests.get(f"{API}/getUpdates", params={"offset": offset, "timeout": 25}, timeout=40)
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

        if codigo == "r":
            _reenviar_tiktok(cq, guion_id, pendientes)
            continue

        chat_id = cq["message"]["chat"]["id"]
        message_id = cq["message"]["message_id"]
        info = pendientes.get(guion_id)

        if not info:
            _responder(cq["id"], "Ya no encuentro ese video (¿ya se proceso?).")
            continue

        info.setdefault("publicado", {})
        redes = [red for red in REDES.get(codigo, []) if not info["publicado"].get(red)]
        if not redes:
            _responder(cq["id"], "Ya estaba publicado ahi")
            continue

        _responder(cq["id"], "Publicando…")
        try:
            video_path, es_temporal = _video_de(guion_id)
        except Exception as e:
            log(f"[telegram] fallo consiguiendo el video de {guion_id}: {e}")
            for red in redes:
                _fallo(guion_id, red, chat_id, message_id, e)
            continue

        hechos = []
        try:
            for red in redes:
                try:
                    _publicar_en(red, guion_id, info, chat_id, video_path)
                    hechos.append(red)
                    guardar_json(PENDING_FILE, pendientes)  # ya: si se apaga la PC aqui, no se duplica
                except Exception as e:
                    _fallo(guion_id, red, chat_id, message_id, e)
        finally:
            if es_temporal and os.path.exists(video_path):
                try:
                    os.remove(video_path)
                except OSError:
                    pass

        if hechos:
            _actualizar_botones(chat_id, message_id, guion_id, info["publicado"])
            if all(info["publicado"].get(red) for red in REDES["a"]):
                del pendientes[guion_id]

    json.dump({"offset": offset}, open(OFFSET_FILE, "w", encoding="utf-8"))
    guardar_json(PENDING_FILE, pendientes)
    return True


# ------------------------------------------------------------------ loop local
def _git(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, timeout=120)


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
    log(f"[telegram] conflicto de autostash en {', '.join(sin_resolver)}; me quedo con la version de origin")
    for ruta in sin_resolver:
        _git("checkout", "HEAD", "--", ruta)
        _git("add", ruta)
    _git("stash", "drop")


class _Estado:
    sin_red_desde: float | None = None
    errores_seguidos = 0


def _corte(e) -> bool:
    """Registra un corte de internet una sola vez (no una linea por vuelta)."""
    if not es_error_de_red(e):
        return False
    if _Estado.sin_red_desde is None:
        _Estado.sin_red_desde = time.time()
        log("[telegram] sin internet; espero a que vuelva (no hace falta hacer nada)")
    return True


def _vuelta():
    pull = _git("pull", "--rebase", "--autostash", "-q")
    if pull.returncode != 0:
        if _corte(pull.stderr):
            return
        raise RuntimeError(f"git pull fallo: {pull.stderr.strip()[:300]}")
    if _Estado.sin_red_desde is not None:
        mins = (time.time() - _Estado.sin_red_desde) / 60
        log(f"[telegram] internet de vuelta tras {mins:.0f} min")
        _Estado.sin_red_desde = None
    cambio = procesar()
    cambio = procesar_reintentos() or cambio
    if cambio:
        _git("add", PENDING_FILE, OFFSET_FILE)
        if _git("commit", "-m", "telegram: procesar botones (local)").returncode == 0:
            push = _git("push", "-q")
            if push.returncode != 0 and not _corte(push.stderr):
                log(f"[telegram] git push fallo: {push.stderr.strip()[:300]}")


def loop(intervalo: int = 3):
    log("[telegram] bot local corriendo (Ctrl+C para salir)")
    while True:
        try:
            _vuelta()
            _Estado.errores_seguidos = 0
            latido(ultimo_ok=time.time(), sin_red_desde=_Estado.sin_red_desde, ultimo_error=None)
        except Exception as e:
            if _corte(e):
                latido(sin_red_desde=_Estado.sin_red_desde)
            else:
                _Estado.errores_seguidos += 1
                msg = _ocultar_token(str(e))[:300]
                log(f"[telegram] error en el loop ({_Estado.errores_seguidos} seguidos): {msg}")
                if "rebase" in msg.lower() or "unmerged" in msg.lower():
                    _git("rebase", "--abort")
                    _resolver_conflicto_de_autostash()
                latido(ultimo_error=msg, errores_seguidos=_Estado.errores_seguidos)
                if _Estado.errores_seguidos == 100:  # ~5-10 min fallando sin ser un corte de internet
                    avisar("bot_atascado", "⚠️ 1Dato+: el bot de Facebook/TikTok lleva varios minutos con "
                                           "el mismo error y no se recupera solo. Abre Claude Code y escribe: "
                                           "\"revisa el bot\".", cada_h=6)
        time.sleep(intervalo if _Estado.sin_red_desde is None else 15)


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
