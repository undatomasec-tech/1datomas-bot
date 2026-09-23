"""Sube el short a YouTube con la API oficial (YouTube Data API v3).

Setup (una sola vez):
1. console.cloud.google.com -> nuevo proyecto -> habilitar 'YouTube Data API v3'.
2. Pantalla de consentimiento OAuth (tipo Externo, agregar tu Gmail como test user).
3. Credenciales -> ID de cliente OAuth (app de escritorio) -> descargar client_secrets.json a la raiz.
4. Primera ejecucion local: abre el navegador, autorizas con la cuenta del canal y se guarda token.json.
   Ese token.json es el que subes como secreto a GitHub Actions.
"""
import os
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _credenciales():
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("client_secrets.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open("token.json", "w") as f:
            f.write(creds.to_json())
    return creds


def subir_youtube(video_path: str, titulo: str, descripcion: str, tags: list[str],
                  privacidad: str = "public", short: bool = True, miniatura: str | None = None):
    yt = build("youtube", "v3", credentials=_credenciales())
    body = {
        "snippet": {
            "title": f"{titulo} #Shorts" if short else titulo,
            "description": descripcion,
            "tags": tags,
            "categoryId": "27",  # Educacion
            "defaultLanguage": "es",
            "defaultAudioLanguage": "es",
        },
        "status": {"privacyStatus": privacidad, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    if short:
        print(f"[youtube] publicado: https://youtube.com/shorts/{resp['id']}")
    else:
        print(f"[youtube] publicado: https://youtu.be/{resp['id']}")
        if miniatura:
            # Miniatura personalizada: requiere canal verificado; si falla, el video ya esta publicado.
            try:
                yt.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(miniatura)).execute()
                print("[youtube] miniatura subida")
            except Exception as e:
                print(f"[youtube] no se pudo subir la miniatura (video publicado igual): {e}")
    return resp["id"]
