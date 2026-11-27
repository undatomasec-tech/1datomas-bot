"""Sube el video a la BANDEJA DE BORRADORES de TikTok (Content Posting API, modo Upload).

Por que borrador y no publicacion directa: sin pasar la auditoria de TikTok,
"Direct Post" solo deja publicar en PRIVADO y ese video no se puede volver
publico despues. En modo Upload el video llega como notificacion a la app de
TikTok; abres la app, pegas el texto (el bot de Telegram lo manda listo para
copiar) y tocas Publicar (~15 s).

Setup (una sola vez):
1. developers.tiktok.com -> crea una app tipo "Other" (NO "Mini game", no se
   puede cambiar despues) -> agrega los productos "Login Kit" (Redirect URI =
   un enlace https cualquiera, p.ej. tu politica de privacidad publicada en
   Google Docs) y "Content Posting API" (deja "Direct Post" apagado).
2. Arriba, cambia a modo Sandbox -> Create Sandbox -> Sandbox settings ->
   Target Users -> Add account -> entra con la cuenta de TikTok de 1DatoMas.
   Puede tardar hasta 1h en activarse.
3. Copia las credenciales del SANDBOX (no las de Production) a .env:
   TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REDIRECT_URI
4. python src/upload_tiktok.py --autorizar
   Se abre el navegador, entras con la cuenta de TikTok de 1DatoMas, aceptas,
   y pegas aqui la URL completa a la que te redirige (trae "code=" y
   "state="). El token queda en data/tokens/tiktok.json (no se versiona) y
   se renueva solo (dura 365 dias).
"""
import os
import json
import time
import secrets
import webbrowser
from urllib.parse import urlencode, urlparse, parse_qs

import requests

API = "https://open.tiktokapis.com"
AUTORIZAR_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_PATH = "data/tokens/tiktok.json"
SCOPE = "user.info.basic,video.upload"
CHUNK_MAX = 64 * 1024 * 1024
CHUNK = 10 * 1024 * 1024
MARGEN_S = 300  # renovar el access token si vence en menos de 5 min


def _env(nombre: str) -> str:
    return os.environ.get(nombre, "").strip()


def _leer_token() -> dict:
    if not os.path.exists(TOKEN_PATH):
        raise RuntimeError(
            "TikTok sin autorizar: corre 'python src/upload_tiktok.py --autorizar'")
    return json.load(open(TOKEN_PATH, encoding="utf-8"))


def _guardar_token(d: dict) -> dict:
    d = {**d, "vence": time.time() + int(d.get("expires_in", 86400))}
    os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
    json.dump(d, open(TOKEN_PATH, "w", encoding="utf-8"))
    return d


def _pedir_token(datos: dict) -> dict:
    r = requests.post(f"{API}/v2/oauth/token/", data={
        "client_key": _env("TIKTOK_CLIENT_KEY"),
        "client_secret": _env("TIKTOK_CLIENT_SECRET"),
        **datos,
    }, headers={"Content-Type": "application/x-www-form-urlencoded"})
    d = r.json() if r.content else {}
    if r.status_code >= 400 or "access_token" not in d:
        raise RuntimeError(
            "TikTok rechazo el token: "
            f"{d.get('error_description') or d.get('error') or r.status_code} "
            "-- vuelve a correr 'python src/upload_tiktok.py --autorizar'")
    return _guardar_token(d)


def _access_token() -> str:
    d = _leer_token()
    if d.get("vence", 0) - time.time() < MARGEN_S:
        d = _pedir_token({"grant_type": "refresh_token", "refresh_token": d["refresh_token"]})
    return d["access_token"]


def _con_reintentos(fn, intentos: int = 4, espera: int = 5):
    """El internet de la PC del bot se corta a ratos (ConnectionReset, DNS): reintenta
    solo los errores de RED, no las respuestas de error de TikTok."""
    for i in range(intentos):
        try:
            return fn()
        except (requests.ConnectionError, requests.Timeout) as e:
            if i == intentos - 1:
                raise
            print(f"[tiktok] se corto la conexion ({type(e).__name__}), reintento {i + 2}/{intentos} en {espera * (i + 1)} s")
            time.sleep(espera * (i + 1))


def _api(ruta: str, cuerpo: dict, paso: str) -> dict:
    r = _con_reintentos(lambda: requests.post(f"{API}{ruta}", json=cuerpo, timeout=60, headers={
        "Authorization": f"Bearer {_access_token()}",
        "Content-Type": "application/json; charset=UTF-8",
    }))
    d = r.json() if r.content else {}
    err = d.get("error") or {}
    if r.status_code >= 400 or err.get("code") not in (None, "ok"):
        raise RuntimeError(f"TikTok ({paso}): {r.status_code} {err.get('code')} {err.get('message', '')}")
    return d.get("data") or {}


def _trozos(tam: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count). TikTok exige cada trozo entre 5 y 64 MB
    (el ultimo puede absorber el resto): si el resto de dividir por CHUNK queda
    muy chico, se funde con el trozo anterior en vez de mandarlo de menos de 5MB."""
    if tam <= CHUNK_MAX:
        return tam, 1
    total = tam // CHUNK
    if tam - total * CHUNK < 5 * 1024 * 1024:
        total -= 1
    return CHUNK, total


def subir_tiktok_borrador(video_path: str, texto: str = "") -> str:
    """Sube el video a la bandeja de borradores. Devuelve el publish_id.
    TikTok no acepta un caption en modo Upload: el texto se manda por
    separado via Telegram para pegarlo a mano al publicar."""
    tam = os.path.getsize(video_path)
    chunk, total = _trozos(tam)

    d = _api("/v2/post/publish/inbox/video/init/", {"source_info": {
        "source": "FILE_UPLOAD", "video_size": tam, "chunk_size": chunk, "total_chunk_count": total,
    }}, "iniciar")
    publish_id, upload_url = d["publish_id"], d["upload_url"]

    with open(video_path, "rb") as f:
        for i in range(total):
            inicio = i * chunk
            fin = tam - 1 if i == total - 1 else inicio + chunk - 1
            f.seek(inicio)
            trozo = f.read(fin - inicio + 1)
            r = _con_reintentos(lambda: requests.put(upload_url, data=trozo, timeout=300, headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {inicio}-{fin}/{tam}",
            }))
            if r.status_code not in (200, 201, 206):
                raise RuntimeError(f"TikTok (subir trozo {i + 1}/{total}): {r.status_code}")

    espera = 0
    while True:
        st = _api("/v2/post/publish/status/fetch/", {"publish_id": publish_id}, "estado")
        estado = st.get("status")
        if estado in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
            break
        if estado == "FAILED":
            raise RuntimeError(f"TikTok no acepto el video: {st.get('fail_reason', 'sin motivo')}")
        if espera >= 300:
            raise RuntimeError("TikTok tardo mas de 5 min en procesar el video")
        time.sleep(10)
        espera += 10

    print(f"[tiktok] enviado a borradores, publish_id={publish_id}")
    _registrar_envio(publish_id, video_path, texto, st)
    return publish_id


ENVIOS_PATH = "data/tiktok_envios.jsonl"  # historial local (no se versiona) para consultar con --estado


def _registrar_envio(publish_id: str, video_path: str, texto: str, st: dict):
    try:
        with open(ENVIOS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"fecha": time.strftime("%Y-%m-%d %H:%M"), "publish_id": publish_id,
                                "video": os.path.basename(video_path), "titulo": texto.split("\n")[0],
                                "estado": st}, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"[tiktok] no pude guardar el historial: {e}")


def estado_envios(n: int = 10):
    """Consulta a TikTok el estado actual de los ultimos n envios guardados."""
    if not os.path.exists(ENVIOS_PATH):
        print("Todavia no hay envios registrados (se guardan desde el 27-nov-2026).")
        return
    lineas = [json.loads(l) for l in open(ENVIOS_PATH, encoding="utf-8") if l.strip()][-n:]
    for e in lineas:
        try:
            st = _api("/v2/post/publish/status/fetch/", {"publish_id": e["publish_id"]}, "estado")
        except RuntimeError as err:
            st = {"error": str(err)}
        print(f"{e['fecha']}  {e['titulo'][:50]:50s}  {json.dumps(st, ensure_ascii=False)}")


# ---------------------------------------------------------------- autorizacion (una vez)
def _url_autorizacion(estado: str) -> str:
    return AUTORIZAR_URL + "?" + urlencode({
        "client_key": _env("TIKTOK_CLIENT_KEY"),
        "scope": SCOPE,
        "response_type": "code",
        "redirect_uri": _env("TIKTOK_REDIRECT_URI"),
        "state": estado,
    })


def _codigo_de(url_vuelta: str, estado: str) -> str:
    q = parse_qs(urlparse(url_vuelta.strip()).query)
    if q.get("state", [""])[0] != estado:
        raise SystemExit("El 'state' no coincide: copia la URL completa de ESTA autorizacion")
    if "code" not in q:
        raise SystemExit(f"TikTok no devolvio codigo: {q.get('error_description', q.get('error', ['?']))[0]}")
    return q["code"][0]


def autorizar():
    faltan = [n for n in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI") if not _env(n)]
    if faltan:
        raise SystemExit(f"Faltan en .env: {', '.join(faltan)}")
    estado = secrets.token_urlsafe(16)
    url = _url_autorizacion(estado)
    print("Abre este enlace, entra con la cuenta de TikTok de 1DatoMas y acepta:\n" + url)
    webbrowser.open(url)
    vuelta = input("\nPega aqui la URL completa a la que te mando TikTok: ")
    _pedir_token({
        "code": _codigo_de(vuelta, estado),
        "grant_type": "authorization_code",
        "redirect_uri": _env("TIKTOK_REDIRECT_URI"),
    })
    print(f"Listo: token guardado en {TOKEN_PATH}")


if __name__ == "__main__":
    import sys
    from dotenv import load_dotenv
    load_dotenv()
    if "--autorizar" in sys.argv:
        autorizar()
    elif "--estado" in sys.argv:
        estado_envios()
    else:
        print("Uso: python src/upload_tiktok.py --autorizar | --estado")
