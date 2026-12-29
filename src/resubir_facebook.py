"""Vuelve a subir a Facebook los reels que quedaron invisibles (23-nov a 29-dic-2026).

En esas fechas FB_PAGE_TOKEN salia de la app 1DatoMas, que estaba "En desarrollo": los reels
se publicaban, pero nadie mas que los admins podia verlos. Desde el 29-dic el token sale de
una app publicada y se ven bien.

data/fb_resubir.json es la lista, en orden (largos primero, despues Shorts de mas a menos
vistas en YouTube). Cada corrida toma los primeros N "pendiente":
  1. baja el video original del reel viejo (campo `source` de la Graph API)
  2. lo vuelve a subir con la misma descripcion (Shorts como reel, largos como video)
  3. marca "hecho" + fb_nuevo y actualiza facebook_id en queue.json / long_queue.json
El reel viejo NO se borra.

Uso: python src/resubir_facebook.py [--n 1]
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime

import requests

sys.path.insert(0, os.path.dirname(__file__))
from upload_facebook import API, facebook_activo, subir_facebook_reel, subir_facebook_video  # noqa: E402

LISTA = "data/fb_resubir.json"
MAX_INTENTOS = 3


def _guardar(ruta, datos, indent=2):
    json.dump(datos, open(ruta, "w", encoding="utf-8"), ensure_ascii=False, indent=indent)


def _actualizar_cola(ruta, id_guion, fb_nuevo):
    cola = json.load(open(ruta, encoding="utf-8"))
    for g in cola:
        if str(g.get("id")) == str(id_guion):
            g["facebook_id"] = fb_nuevo
            _guardar(ruta, cola)
            return


def resubir(item, token):
    r = requests.get(f"{API}/{item['fb_viejo']}", params={
        "fields": "source,description,title", "access_token": token}, timeout=60)
    r.raise_for_status()
    viejo = r.json()
    if not viejo.get("source"):
        raise RuntimeError(f"el reel viejo no tiene source: {viejo}")
    descripcion = viejo.get("description") or item["titulo"]

    tmp = os.path.join(tempfile.gettempdir(), f"fb_resubir_{item['id']}.mp4")
    with requests.get(viejo["source"], stream=True, timeout=300) as d:
        d.raise_for_status()
        with open(tmp, "wb") as f:
            for trozo in d.iter_content(1 << 20):
                f.write(trozo)
    try:
        if item["tipo"] == "largo":
            return subir_facebook_video(tmp, viejo.get("title") or item["titulo"], descripcion)
        return subir_facebook_reel(tmp, descripcion)
    finally:
        os.remove(tmp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1, help="cuantos subir en esta corrida")
    args = ap.parse_args()

    if not facebook_activo():
        print("[resubir] Facebook desactivado (facebook_auto o credenciales): no hago nada")
        return
    token = os.environ["FB_PAGE_TOKEN"]
    lista = json.load(open(LISTA, encoding="utf-8"))
    pendientes = [x for x in lista if x["estado"] == "pendiente"][: args.n]
    if not pendientes:
        print("[resubir] no quedan pendientes")
        return

    for item in pendientes:
        try:
            nuevo = resubir(item, token)
            item.update(estado="hecho", fb_nuevo=nuevo,
                        fecha=datetime.now().isoformat(timespec="minutes"))
            cola = "data/long_queue.json" if item["tipo"] == "largo" else "data/queue.json"
            _actualizar_cola(cola, item["id"], nuevo)
            print(f"[resubir] {item['id']} -> {nuevo}")
        except Exception as e:  # que un video roto no tape la lista: 3 intentos y se salta
            item["intentos"] = item.get("intentos", 0) + 1
            item["ultimo_error"] = str(e)[:300]
            if item["intentos"] >= MAX_INTENTOS:
                item["estado"] = "error"
            print(f"[resubir] {item['id']} fallo (intento {item['intentos']}): {e}")
        _guardar(LISTA, lista, indent=1)

    quedan = sum(x["estado"] == "pendiente" for x in lista)
    print(f"[resubir] quedan {quedan} pendientes")


if __name__ == "__main__":
    main()
