"""Piezas comunes del sistema de auto-recuperacion de la PC del bot.

- log():     imprime Y guarda en data/telegram_bot.log (rota a .1 al pasar 2 MB). Asi Claude (o
             cualquiera) puede diagnosticar leyendo el archivo, sin capturas de la ventana.
- latido():  data/bot_salud.json con la hora de la ultima vuelta del bot; el vigilante lo usa
             para saber si el bot esta vivo o colgado.
- avisar():  manda un Telegram SOLO para cosas que necesitan a una persona, sin repetir el mismo
             aviso mas de una vez cada `cada_h` horas.
- es_error_de_red(): distingue cortes de internet (se reintenta solo) de errores reales.
"""
import json
import os
import time

LOG_PATH = "data/telegram_bot.log"
SALUD_PATH = "data/bot_salud.json"
AVISOS_PATH = "data/avisos_locales.json"
LOG_MAX = 2 * 1024 * 1024


def log(msg: str):
    linea = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        print(linea, flush=True)
    except (OSError, ValueError):
        pass  # pythonw no tiene consola
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except OSError:
        pass


def leer_json(ruta: str, defecto):
    try:
        return json.load(open(ruta, encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def guardar_json(ruta: str, datos):
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ruta)  # atomico: un apagon a mitad no deja el archivo corrupto


def latido(**campos):
    s = leer_json(SALUD_PATH, {})
    s.update(campos, vivo=time.time(), pid=os.getpid())
    try:
        guardar_json(SALUD_PATH, s)
    except OSError:
        pass


_MARCAS_RED = ("could not resolve host", "unable to access", "connection aborted", "connectionreset",
               "connection reset", "remotedisconnected", "max retries exceeded", "timed out",
               "temporary failure in name resolution", "name or service not known", "getaddrinfo failed",
               "failed to establish a new connection", "network is unreachable", "10054", "10060", "11001")


def es_error_de_red(e) -> bool:
    try:
        import requests
        if isinstance(e, (requests.ConnectionError, requests.Timeout)):
            return True
    except ImportError:
        pass
    t = str(e).lower()
    return any(m in t for m in _MARCAS_RED)


def avisar(clave: str, texto: str, cada_h: float = 6) -> bool:
    """Telegram al usuario, como mucho una vez cada `cada_h` horas por `clave`."""
    registro = leer_json(AVISOS_PATH, {})
    if time.time() - registro.get(clave, 0) < cada_h * 3600:
        return False
    try:
        import requests
        r = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage",
                          data={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": texto}, timeout=30)
        r.raise_for_status()
    except Exception as e:
        log(f"[salud] no pude mandar el aviso '{clave}': {type(e).__name__}")
        return False
    registro[clave] = time.time()
    guardar_json(AVISOS_PATH, registro)
    log(f"[salud] aviso enviado: {clave}")
    return True
