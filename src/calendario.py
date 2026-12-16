"""Calendario de publicacion (data/calendario.json): en que turnos de cron-job.org se publica de verdad.

cron-job.org sigue disparando los 5 turnos de Shorts y el largo diario; aqui se decide cuales publican.
Asi el ritmo se cambia editando un JSON, sin tocar cron-job.org. Solo aplica a corridas en GitHub Actions:
en local siempre se publica.
"""
import json
import os
from datetime import datetime, timedelta, timezone

RUTA = "data/calendario.json"
DIAS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"]
ECUADOR = timezone(timedelta(hours=-5))


def _cal() -> dict:
    try:
        return json.load(open(RUTA, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _en_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("FORZAR") != "1"


def turno_short(ahora: datetime | None = None) -> tuple[bool, str]:
    """True si este disparo cae en un turno activo (hora de Ecuador dentro de [h, h+tolerancia])."""
    cal = _cal()
    horas = cal.get("shorts_horas_ecuador")
    if not _en_actions() or not horas:
        return True, "sin calendario"
    h = (ahora or datetime.now(timezone.utc)).astimezone(ECUADOR).hour
    tol = int(cal.get("tolerancia_horas", 2))
    ok = any(x <= h <= x + tol for x in horas)
    return ok, f"hora Ecuador {h}, turnos {horas}"


def dia_largo(ahora: datetime | None = None) -> tuple[bool, str]:
    cal = _cal()
    dias = cal.get("largos_dias")
    if not _en_actions() or not dias:
        return True, "sin calendario"
    d = DIAS[(ahora or datetime.now(timezone.utc)).astimezone(ECUADOR).weekday()]
    return d in dias, f"hoy {d} (Ecuador), dias de largo {dias}"


def por_semana(tipo: str, defecto: int) -> int:
    cal = _cal()
    if tipo == "shorts" and cal.get("shorts_horas_ecuador"):
        return 7 * len(cal["shorts_horas_ecuador"])
    if tipo == "largos" and cal.get("largos_dias"):
        return len(cal["largos_dias"])
    return defecto
