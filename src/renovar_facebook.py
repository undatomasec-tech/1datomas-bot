"""Renueva FB_PAGE_TOKEN (vence cada ~60 dias) sin tener que buscar el Page
Token a mano en el Graph API Explorer.

Pasos:
1. developers.facebook.com/tools/explorer -> selecciona la app 1DatoMas ->
   "Obtener token de acceso de usuario" -> agrega los permisos
   pages_show_list, pages_read_engagement, pages_manage_posts,
   business_management -> Generate Access Token -> en las ventanas de
   Facebook activa solo la pagina 1Dato+ y el negocio 1DatoMas.
2. developers.facebook.com/tools/debug/accesstoken/ -> pega ese token ->
   Depurar -> abajo, "Ampliar token de acceso" -> copia el token NUEVO.
3. python src/renovar_facebook.py "<token ampliado>"
   (o correlo sin argumento y pegalo cuando lo pida)
   Busca el Page Token de FB_PAGE_ID entre las paginas de ese token y lo
   guarda en .env, reemplazando FB_PAGE_TOKEN.
"""
import os
import sys
import requests

ENV_PATH = ".env"
API = "https://graph.facebook.com/v21.0"


def _leer_env(clave: str) -> str:
    for linea in open(ENV_PATH, encoding="utf-8"):
        if linea.startswith(f"{clave}="):
            return linea.strip().split("=", 1)[1]
    raise SystemExit(f"Falta {clave} en .env")


def _guardar_en_env(clave: str, valor: str):
    lineas = open(ENV_PATH, encoding="utf-8").readlines()
    for i, linea in enumerate(lineas):
        if linea.startswith(f"{clave}="):
            lineas[i] = f"{clave}={valor}\n"
            open(ENV_PATH, "w", encoding="utf-8").writelines(lineas)
            return
    lineas.append(f"{clave}={valor}\n")
    open(ENV_PATH, "w", encoding="utf-8").writelines(lineas)


def main():
    page_id = _leer_env("FB_PAGE_ID")
    token_ampliado = sys.argv[1] if len(sys.argv) > 1 else input("Pega el token AMPLIADO: ").strip()

    r = requests.get(f"{API}/me/accounts", params={"access_token": token_ampliado})
    r.raise_for_status()
    paginas = r.json()["data"]
    pagina = next((p for p in paginas if p["id"] == page_id), None)
    if not pagina:
        raise SystemExit(f"No encontre la pagina {page_id} entre: {[p['id'] for p in paginas]}")

    _guardar_en_env("FB_PAGE_TOKEN", pagina["access_token"])

    chk = requests.get(f"{API}/debug_token", params={
        "input_token": pagina["access_token"], "access_token": pagina["access_token"]})
    exp = chk.json().get("data", {}).get("expires_at", 0)
    estado = "NO VENCE" if exp == 0 else f"vence en timestamp {exp} (~60 dias)"
    print(f"Listo: FB_PAGE_TOKEN actualizado en .env. {estado}")


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    main()
