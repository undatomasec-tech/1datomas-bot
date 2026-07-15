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

FB_PAGE_ID = os.environ["FB_PAGE_ID"]
FB_TOKEN = os.environ["FB_PAGE_TOKEN"]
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
