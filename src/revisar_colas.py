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
    ("data/queue.json", "Shorts", 21, 12, 6),        # 3 al dia -> 12 = 4 dias de margen
    ("data/long_queue.json", "videos LARGOS", 2, 2, 1),   # 2 por semana -> 2 = 1 semana de margen
]


def revisar(hoy: date) -> list[str]:
    avisos = []
    for ruta, nombre, por_semana, umbral, urgente in COLAS:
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
