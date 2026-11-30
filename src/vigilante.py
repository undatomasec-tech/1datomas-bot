"""Vigilante de la PC del bot: lo corre el Programador de tareas de Windows cada 10 minutos
(y al iniciar sesion) con pythonw, sin ventana. Instalarlo/actualizarlo:

    python src/vigilante.py --instalar

Cada pasada:
1. Bot de Telegram: si no esta corriendo, lo arranca (minimizado). Si esta corriendo pero su latido
   (data/bot_salud.json) lleva >10 min quieto, esta colgado: lo mata y lo vuelve a arrancar.
2. Token de YouTube: la app esta en modo Prueba y Google vence el permiso a los 7 dias. A partir del
   dia 5 lo renueva solo (con el consentimiento ya dado, Google lo reemite sin pedir clic), lo sube
   como secreto YT_TOKEN a GitHub y anota la fecha. Si Google SI pide iniciar sesion, avisa por Telegram.

Solo manda Telegram cuando hace falta una persona. Todo queda en data/telegram_bot.log.

    python src/vigilante.py            # una pasada (lo que hace la tarea programada)
    python src/vigilante.py --estado   # resumen legible del estado de todo (para diagnosticar)
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import date

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()
from salud import log, avisar, leer_json, guardar_json, SALUD_PATH  # noqa: E402

BAT = os.path.join(RAIZ, "iniciar_telegram_bot.bat")
PUERTO = 47653
COLGADO_S = 25 * 60  # una subida a TikTok/Facebook o bajar de YouTube puede tardar varios minutos sin latido
ESTADO_PATH = "data/vigilante_estado.json"
AVISOS_NUBE = "data/avisos.json"
YT_RENOVAR_DIAS = 5
TAREA = "1DatoMas Vigilante"
NO_VENTANA = 0x08000000  # CREATE_NO_WINDOW


def _gh() -> str:
    return shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"


def _correr(cmd: list[str], timeout: int = 120, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_VENTANA, **kw)


# ------------------------------------------------------------------ 1. bot de Telegram
def _bot_corriendo() -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", PUERTO))
        return False  # pude tomar el puerto: no hay bot
    except OSError:
        return True
    finally:
        s.close()


def _arrancar_bot():
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 7  # SW_SHOWMINNOACTIVE: minimizado y sin robar el foco
    subprocess.Popen(["cmd", "/c", BAT], cwd=RAIZ, startupinfo=si,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


def _matar_bot():
    """Cierra SOLO el proceso del bot (el pid que el propio bot anota en su latido) y la ventana cmd
    del .bat que lo lanzo. OJO: antes se buscaba 'telegram_bot_poll' en la linea de comandos de
    todos los procesos, y eso tambien cazaba a cualquier consola cuyo comando mencionara ese texto
    (incluida la del propio vigilante y la sesion de Claude Code, que se cerro el 27-nov)."""
    pid = leer_json(SALUD_PATH, {}).get("pid")
    if not pid or pid == os.getpid():
        log("[vigilante] no se el pid del bot: no cierro nada a ciegas")
        return
    ps = (f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}'; "
          "if ($p -and $p.Name -like 'python*' -and $p.CommandLine -like '*telegram_bot_poll.py*--loop*') { "
          "  $padre = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $p.ParentProcessId); "
          "  Stop-Process -Id $p.ProcessId -Force; "
          "  if ($padre -and $padre.Name -eq 'cmd.exe' -and $padre.CommandLine -like '*iniciar_telegram_bot.bat*') "
          "  { Stop-Process -Id $padre.ProcessId -Force }; 'cerrado' } else { 'no-es-el-bot' }")
    r = _correr(["powershell", "-NoProfile", "-Command", ps], timeout=60)
    log(f"[vigilante] cerrar bot pid {pid}: {r.stdout.strip() or r.stderr.strip()[:200]}")


def revisar_bot(estado: dict):
    if not _bot_corriendo():
        log("[vigilante] el bot no estaba corriendo: lo arranco")
        _arrancar_bot()
        return
    vivo = leer_json(SALUD_PATH, {}).get("vivo", 0)
    if vivo and time.time() - vivo > COLGADO_S:
        log(f"[vigilante] el bot esta colgado (sin latido hace {(time.time() - vivo) / 60:.0f} min): lo reinicio")
        _matar_bot()
        time.sleep(3)
        _arrancar_bot()
        hoy = date.today().isoformat()
        reinicios = [d for d in estado.get("reinicios_colgado", []) if d == hoy] + [hoy]
        estado["reinicios_colgado"] = reinicios
        if len(reinicios) >= 4:
            avisar("bot_colgado", "⚠️ 1Dato+: el bot de Facebook/TikTok se colgo 4 veces hoy (lo reinicie cada vez). "
                                  "Abre Claude Code y escribe: \"revisa el bot\".", cada_h=24)


# ------------------------------------------------------------------ 2. token de YouTube
def _app_yt_en_produccion() -> bool:
    # La app OAuth paso a "En produccion" el 2026-11-30: su token ya no caduca a los 7 dias,
    # asi que no hay que renovarlo (solo a mano con --renovar-youtube si Google lo revoca).
    return bool(leer_json(AVISOS_NUBE, {}).get("yt_app_produccion"))


def _dias_token_yt() -> int | None:
    f = leer_json(AVISOS_NUBE, {}).get("yt_token_regenerado")
    return (date.today() - date.fromisoformat(f)).days if f else None


def renovar_token_youtube(forzar: bool = False) -> bool:
    dias = _dias_token_yt()
    if not forzar and (dias is None or dias < YT_RENOVAR_DIAS):
        return False
    log(f"[vigilante] token de YouTube con {dias} dias: lo renuevo")
    respaldo = "token.json.respaldo"
    if os.path.exists("token.json"):
        shutil.copy("token.json", respaldo)
        os.remove("token.json")
    try:
        # Abre el navegador; con el permiso ya dado Google redirige solo. Si pide iniciar sesion o
        # un clic, se corta a los 3 min y se avisa al usuario.
        r = _correr([sys.executable.replace("pythonw", "python"), "-c",
                     "import sys; sys.path.insert(0,'src'); from upload_youtube import _credenciales; _credenciales()"],
                    timeout=180)
        if r.returncode != 0 or not os.path.exists("token.json"):
            raise RuntimeError((r.stderr or "sin token")[-300:])
        with open("token.json", encoding="utf-8") as f:
            sec = _correr([_gh(), "secret", "set", "YT_TOKEN"], input=f.read(), timeout=60)
        if sec.returncode != 0:
            raise RuntimeError(f"gh secret set fallo: {sec.stderr[-200:]}")
    except Exception as e:
        if os.path.exists(respaldo):
            shutil.copy(respaldo, "token.json")
        log(f"[vigilante] no pude renovar el token de YouTube: {str(e)[:300]}")
        avisar("yt_token", "🔑 1Dato+: no pude renovar solo el permiso de YouTube (Google pidio iniciar sesion). "
                           "Abre Claude Code y escribe: \"renueva el token de YouTube\". Si no se renueva, "
                           f"los Shorts dejan de subirse en ~{max(0, 7 - (dias or 7))} dias.", cada_h=12)
        return False
    _correr(["git", "pull", "-q", "--rebase", "--autostash"])
    avisos = leer_json(AVISOS_NUBE, {})
    avisos["yt_token_regenerado"] = date.today().isoformat()
    guardar_json(AVISOS_NUBE, avisos)
    _correr(["git", "add", AVISOS_NUBE])
    _correr(["git", "commit", "-q", "-m", "youtube: token renovado solo por el vigilante"])
    push = _correr(["git", "push", "-q"])
    log(f"[vigilante] token de YouTube renovado y subido a GitHub (push {'ok' if push.returncode == 0 else 'pendiente'})")
    return True


# ------------------------------------------------------------------ estado legible
def resumen() -> str:
    s = leer_json(SALUD_PATH, {})
    out = []
    corriendo = _bot_corriendo()
    vivo = s.get("vivo")
    out.append(f"Bot Telegram: {'corriendo' if corriendo else 'NO corriendo'}"
               + (f", ultimo latido hace {(time.time() - vivo) / 60:.1f} min" if vivo else ""))
    if s.get("sin_red_desde"):
        out.append(f"  sin internet desde hace {(time.time() - s['sin_red_desde']) / 60:.0f} min")
    if s.get("ultimo_error"):
        out.append(f"  ultimo error: {s['ultimo_error'][:200]}")
    rein = leer_json("data/reintentos.json", [])
    out.append(f"Reintentos pendientes: {len(rein)}"
               + "".join(f"\n  {x['guion_id']}/{x['red']} intento {x['intento']}: {x['ultimo_error'][:120]}" for x in rein))
    if _app_yt_en_produccion():
        out.append(f"Token YouTube: {_dias_token_yt()} dias (app en produccion: no caduca)")
    else:
        out.append(f"Token YouTube: {_dias_token_yt()} dias (se renueva solo al dia {YT_RENOVAR_DIAS}, vence al 7)")
    for ruta, nombre in (("data/queue.json", "Shorts"), ("data/long_queue.json", "Largos")):
        n = sum(1 for g in leer_json(ruta, []) if g.get("estado") == "pendiente")
        out.append(f"Cola {nombre}: {n} pendientes")
    r = _correr([_gh(), "run", "list", "-L", "8", "--json", "workflowName,conclusion,createdAt"], timeout=60)
    if r.returncode == 0:
        for x in json.loads(r.stdout):
            out.append(f"  {x['createdAt'][:16]} {x['workflowName'][:22]:22s} {x['conclusion'] or 'en curso'}")
    try:
        log_lineas = open("data/telegram_bot.log", encoding="utf-8").read().splitlines()
        malos = [l for l in log_lineas[-400:] if any(k in l for k in ("error", "fallo", "agotados", "colgado", "no pude"))]
        out.append(f"Ultimos problemas en el log ({len(malos)} en las ultimas 400 lineas):")
        out += ["  " + l[:180] for l in malos[-8:]]
    except OSError:
        out.append("Log: todavia vacio")
    return "\n".join(out)


# ------------------------------------------------------------------ instalacion
def instalar():
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    accion = f'"{pythonw}" "{os.path.join(RAIZ, "src", "vigilante.py")}"'
    # cada 10 minutos, indefinidamente; tambien corre al iniciar sesion (el /sc minute arranca ya)
    r = _correr(["schtasks", "/Create", "/F", "/TN", TAREA, "/SC", "MINUTE", "/MO", "10", "/TR", accion])
    print(r.stdout or r.stderr)
    r2 = _correr(["schtasks", "/Create", "/F", "/TN", TAREA + " (inicio)", "/SC", "ONLOGON", "/DELAY", "0001:00",
                  "/TR", accion])
    print(r2.stdout or r2.stderr)


def main():
    if "--instalar" in sys.argv:
        instalar()
        return
    if "--estado" in sys.argv:
        print(resumen())
        return
    if "--renovar-youtube" in sys.argv:
        print("OK" if renovar_token_youtube(forzar=True) else "fallo (ver data/telegram_bot.log)")
        return
    estado = leer_json(ESTADO_PATH, {})
    try:
        revisar_bot(estado)
    except Exception as e:
        log(f"[vigilante] error revisando el bot: {e}")
    # como mucho un intento cada 6 h: si Google pide login, no abrir el navegador cada 10 minutos
    if (not _app_yt_en_produccion() and time.time() - estado.get("yt_ultimo_intento", 0) > 6 * 3600
            and (_dias_token_yt() or 0) >= YT_RENOVAR_DIAS):
        estado["yt_ultimo_intento"] = time.time()
        guardar_json(ESTADO_PATH, estado)
        try:
            renovar_token_youtube()
        except Exception as e:
            log(f"[vigilante] error con el token de YouTube: {e}")
    estado["ultima_pasada"] = time.time()
    guardar_json(ESTADO_PATH, estado)


if __name__ == "__main__":
    main()
