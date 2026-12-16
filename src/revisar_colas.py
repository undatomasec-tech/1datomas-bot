"""Vigila que las colas de guiones no se queden sin material y avisa por Telegram CON ANTELACION.

Los guiones se escriben y verifican en el chat con Claude (costo cero), asi que hace falta margen de dias.
Corre a diario desde .github/workflows/monitor.yml.

Uso:  python src/revisar_colas.py [--dry]     (--dry solo imprime, no manda nada)
"""
import os
import sys
import json
from datetime import date, timedelta
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(__file__))

# (archivo, nombre, publicaciones por semana, avisar cuando queden <= AVISO, urgente cuando queden <= URGENTE)
COLAS = [
    ("data/queue.json", "Shorts", 35, 20, 10),       # 5 al dia (cron-job.org) -> 20 = 4 dias de margen
    ("data/long_queue.json", "videos LARGOS", 2, 2, 1),   # 2 por semana -> 2 = 1 semana de margen
]


def revisar(hoy: date) -> list[str]:
    avisos = []
    from calendario import por_semana as _ritmo
    for ruta, nombre, por_semana, umbral, urgente in COLAS:
        por_semana = _ritmo("shorts" if "Shorts" in nombre else "largos", por_semana)
        cola = json.load(open(ruta, encoding="utf-8"))
        n = sum(1 for g in cola if g["estado"] == "pendiente")
        if n > umbral:
            continue
        dias = int(n / por_semana * 7)
        fin = hoy + timedelta(days=dias)
        nivel = "🚨 URGENTE" if n <= urgente else "⚠️"
        avisos.append(
            f"{nivel} 1Dato+: quedan {n} guiones de {nombre} y alcanzan hasta ~{fin:%d/%m}. "
            f"Abre Claude Code y escribe: \"escribe guiones nuevos de {nombre}\" (los redacto y verifico).")
    from duplicados import pendientes_repetidos
    for g, sim, otro in pendientes_repetidos(json.load(open("data/queue.json", encoding="utf-8"))):
        avisos.append(
            f"🔁 1Dato+: el Short pendiente {g['id']} '{g['titulo']}' repite a {otro['id']} "
            f"'{otro['titulo']}' (similitud {sim:.2f}). Márcalo como descartado o reescríbelo.")
    return avisos


def main():
    avisos = revisar(date.today())
    if not avisos:
        print("[colas] Todo en orden: hay guiones de sobra.")
        return
    texto = chr(10).join(avisos)
    print(texto)
    if "--dry" in sys.argv:
        return
    from send_telegram import enviar_mensaje_telegram
    enviar_mensaje_telegram(texto)
    print("[colas] aviso enviado por Telegram")


if __name__ == "__main__":
    main()
