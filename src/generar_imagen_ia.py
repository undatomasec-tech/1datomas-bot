# -*- coding: utf-8 -*-
"""Genera UNA imagen con Flux schnell via ComfyUI, corriendo LOCAL en la laptop
(reusa el grafo de "AI Shorts Factory", sin pasar por su sistema de jobs/base
de datos). Pide directamente 1080x1920 (vertical, formato Short) para no tener
que recortar nada despues.

No se usa en GitHub Actions (no hay GPU ahi): es una herramienta manual para
generar imagenes de gancho o de sujeto especifico ANTES de cargar un lote de
guiones, cuando ComfyUI este corriendo localmente (ver "AI Shorts Factory",
scripts/start_comfyui.ps1) y la GPU este libre.

Flujo: generar la imagen -> guardarla en assets/ia/<id>_<algo>.png -> en el
guion, poner ese path en el segmento: "archivo_local": "assets/ia/242_gancho.png"
(lo resuelve media.material_local igual que un archivo editorial cualquiera).

Uso: python src/generar_imagen_ia.py "<prompt en ingles>" <salida.png> [seed]
"""
import json
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "http://127.0.0.1:8188"
UNET = "flux1-schnell-Q4_K_S.gguf"
CLIP_L = "clip_l.safetensors"
T5 = "t5-v1_1-xxl-encoder-Q4_K_M.gguf"
VAE = "ae.safetensors"
STEPS, CFG, SAMPLER, SCHEDULER = 4, 1.0, "euler", "simple"
W, H = 1080, 1920
TIMEOUT_S = 180

ESTILO = ("cinematic photo, photorealistic, natural lighting, vertical composition, "
          "high detail, shot on a modern camera")


def flux_graph(prompt: str, negative: str, seed: int, ancho: int = W, alto: int = H) -> dict:
    return {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": UNET}},
        "9": {"class_type": "DualCLIPLoaderGGUF", "inputs": {"clip_name1": CLIP_L, "clip_name2": T5, "type": "flux"}},
        "10": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["9", 0]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["9", 0]}},
        "4": {"class_type": "EmptySD3LatentImage", "inputs": {"width": ancho, "height": alto, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
            "seed": seed, "steps": STEPS, "cfg": CFG, "sampler_name": SAMPLER, "scheduler": SCHEDULER,
            "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["10", 0]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "1datomas_test"}},
    }


def _req(method: str, path: str, body=None, timeout=30):
    r = urllib.request.Request(
        BASE_URL + path, data=None if body is None else json.dumps(body).encode("utf-8"),
        method=method, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(r, timeout=timeout)
    except urllib.error.HTTPError as e:
        sys.exit(f"ComfyUI respondio {e.code}: {e.read().decode('utf-8', errors='replace')[-1500:]}")
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"ComfyUI no responde en {BASE_URL}: {e}. Iniciarlo desde AI Shorts Factory "
                  "(scripts/start_comfyui.ps1) antes de correr esto.")


def generar(prompt: str, salida: str, seed: int = 42, ancho: int = W, alto: int = H, estilo: str = ESTILO):
    """Evitar palabras como 'pitch dark'/'dim' en el prompt: Flux las interpreta muy literal
    y puede devolver un frame casi negro, inutilizable para el video. Mejor pedir
    'dramatic but clearly visible lighting' cuando se quiera un tono oscuro/misterioso."""
    negative = "blurry, low quality, text, watermark, deformed, extra limbs, bad anatomy"
    graph = flux_graph(f"{prompt}, {estilo}", negative, seed, ancho, alto)
    t0 = time.time()
    with _req("POST", "/prompt", {"prompt": graph}) as r:
        prompt_id = json.load(r)["prompt_id"]
    deadline = time.time() + TIMEOUT_S
    entry = None
    while time.time() < deadline:
        with _req("GET", f"/history/{prompt_id}") as r:
            h = json.load(r).get(prompt_id)
        if h:
            status = h.get("status", {})
            if status.get("status_str") == "error":
                sys.exit(f"Flux fallo: {json.dumps(status.get('messages', []), ensure_ascii=False)[-1500:]}")
            if status.get("completed", True):
                entry = h
                break
        time.sleep(1)
    if not entry:
        sys.exit(f"ComfyUI no termino en {TIMEOUT_S}s")
    imagen = None
    for out in entry.get("outputs", {}).values():
        for img in out.get("images", []):
            if img.get("type") == "output":
                imagen = img
                break
    if not imagen:
        sys.exit("ComfyUI termino sin devolver una imagen")
    qs = urllib.parse.urlencode({k: imagen.get(k, "") for k in ("filename", "subfolder", "type")})
    with _req("GET", f"/view?{qs}", timeout=60) as r:
        datos = r.read()
    if datos[:8] != b"\x89PNG\r\n\x1a\n":
        sys.exit("ComfyUI no devolvio un PNG valido")
    ancho, alto = struct.unpack(">II", datos[16:24])
    open(salida, "wb").write(datos)
    print(f"[flux] {salida} ({ancho}x{alto}) en {time.time() - t0:.0f}s")
    # libera la VRAM para no bloquear otros procesos (Chatterbox, etc.)
    try:
        _req("POST", "/free", {"unload_models": True, "free_memory": True}).close()
    except SystemExit:
        pass


if __name__ == "__main__":
    generar(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 42)
