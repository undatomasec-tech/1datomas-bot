"""Sube el video como Reel a la pagina de Facebook con la Graph API oficial.

Setup (una sola vez, cuando la pagina exista):
1. developers.facebook.com -> Crear app (tipo Business).
2. Agregar producto 'Facebook Login' no hace falta; usa el Graph API Explorer:
   developers.facebook.com/tools/explorer
3. Genera un Page Access Token con permisos: pages_show_list, pages_manage_posts,
   pages_read_engagement.
4. Convierte el token en uno de larga duracion (60 dias) con el endpoint oauth/access_token
   (grant_type=fb_exchange_token) y guardalo en .env como FB_PAGE_TOKEN.
5. El FB_PAGE_ID lo ves en la seccion 'Informacion' de tu pagina.
"""
import os
import requests

FB_PAGE_ID = os.environ.get("FB_PAGE_ID", "")
FB_TOKEN = os.environ.get("FB_PAGE_TOKEN", "")
API = "https://graph.facebook.com/v21.0"


def subir_facebook_reel(video_path: str, descripcion: str, video_state: str = "PUBLISHED"):
    # Fase 1: iniciar sesion de subida
    r = requests.post(f"{API}/{FB_PAGE_ID}/video_reels",
                      data={"upload_phase": "start", "access_token": FB_TOKEN})
    r.raise_for_status()
    video_id = r.json()["video_id"]
    upload_url = r.json()["upload_url"]

    # Fase 2: subir el binario
    size = os.path.getsize(video_path)
    with open(video_path, "rb") as f:
        r = requests.post(upload_url, data=f, headers={
            "Authorization": f"OAuth {FB_TOKEN}",
            "offset": "0",
            "file_size": str(size),
        })
    r.raise_for_status()

    # Fase 3: publicar
    r = requests.post(f"{API}/{FB_PAGE_ID}/video_reels", data={
        "access_token": FB_TOKEN,
        "video_id": video_id,
        "upload_phase": "finish",
        "video_state": video_state,
        "description": descripcion,
    })
    r.raise_for_status()
    print(f"[facebook] reel publicado, video_id={video_id}")
    return video_id


def subir_facebook_video(video_path: str, titulo: str, descripcion: str, publicado: bool = True,
                         miniatura: str | None = None) -> str:
    """Sube un video LARGO (no Reel) a la pagina, en trozos (subida reanudable de la Graph API)."""
    api_video = "https://graph-video.facebook.com/v21.0"
    size = os.path.getsize(video_path)
    r = requests.post(f"{api_video}/{FB_PAGE_ID}/videos", data={
        "access_token": FB_TOKEN, "upload_phase": "start", "file_size": str(size)}, timeout=60)
    r.raise_for_status()
    sesion = r.json()["upload_session_id"]
    video_id = r.json().get("video_id", sesion)
    inicio, fin = int(r.json()["start_offset"]), int(r.json()["end_offset"])
    with open(video_path, "rb") as f:
        while inicio < fin:
            f.seek(inicio)
            trozo = f.read(fin - inicio)
            for intento in range(3):
                try:
                    r = requests.post(f"{api_video}/{FB_PAGE_ID}/videos", data={
                        "access_token": FB_TOKEN, "upload_phase": "transfer",
                        "upload_session_id": sesion, "start_offset": str(inicio)},
                        files={"video_file_chunk": ("chunk", trozo)}, timeout=300)
                    r.raise_for_status()
                    break
                except requests.RequestException:
                    if intento == 2:
                        raise
            inicio, fin = int(r.json()["start_offset"]), int(r.json()["end_offset"])
    datos = {"access_token": FB_TOKEN, "upload_phase": "finish", "upload_session_id": sesion,
             "title": titulo[:255], "description": descripcion,
             "published": "true" if publicado else "false"}
    archivos = {}
    if miniatura and os.path.exists(miniatura):
        archivos["thumb"] = open(miniatura, "rb")
    r = requests.post(f"{api_video}/{FB_PAGE_ID}/videos", data=datos, files=archivos or None, timeout=120)
    r.raise_for_status()
    print(f"[facebook] video largo subido, video_id={video_id} (publicado={publicado})")
    return video_id


def facebook_activo() -> bool:
    """Publicacion automatica en Facebook: data/calendario.json -> facebook_auto, y credenciales presentes."""
    import json
    try:
        cal = json.load(open("data/calendario.json", encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(cal.get("facebook_auto")) and bool(os.environ.get("FB_PAGE_ID")) and bool(os.environ.get("FB_PAGE_TOKEN"))
