"""Monitor del experimento de temas: vistas por tema/gancho + veredicto (escalar / seguir / descartar).

Uso (a diario):  python src/monitor.py [--telegram]   (GitHub lo corre solo: .github/workflows/monitor.yml)
Salida: tabla en pantalla + data/reporte.md

Necesita en .env (no requiere OAuth; usa solo datos publicos del canal):
  YT_API_KEY      clave de API de YouTube Data v3 (console.cloud.google.com -> Credenciales -> Crear clave de API,
                  restringida a "YouTube Data API v3")
  YT_CHANNEL_ID   id del canal: en YouTube Studio, la parte de la URL que empieza con "UC..."

Limite: la API publica da vistas, likes y comentarios. La retencion (tiempo promedio de vista) y los
suscriptores por video solo estan en YouTube Studio / Analytics API; ver README ("Monitoreo").
"""
import os
import re
import sys
import json
import statistics
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(__file__))

QUEUE = "data/queue.json"
REPORTE = "data/reporte.md"
EDAD_MIN_HORAS = 24      # un video con menos de 24 h todavia no se compara
ESCALAR, DESCARTAR = 1.5, 0.6   # veredicto: >=1.5x el promedio del canal -> escalar; <=0.6x -> descartar
MIN_VIDEOS = 3           # con menos videos maduros no se emite veredicto

# El veredicto compara "vistas por dia" (no vistas totales) contra el promedio
# general del canal, no contra un tema fijo. Un tema nuevo acumula menos vistas
# totales solo por tener menos dias publicado, no porque rinda peor: comparar
# vistas totales contra un tema viejo (ej. "animales") penalizaba injustamente
# a los temas nuevos mientras el canal esta en plena curva de crecimiento.

# Umbrales oficiales del Programa de Socios de YouTube (2026).
DURACION_SHORT_MAX_S = 180   # YouTube considera "Short" un video de <=3 minutos
VENTANA_90D_H = 90 * 24
METAS = {
    "Nivel 1 (funciones basicas)": {"subs": 500, "vistas_shorts_90d": 3_000_000},
    "Nivel 2 (monetizacion completa)": {"subs": 1000, "vistas_shorts_90d": 10_000_000},
}


def _api(ruta: str, **params) -> dict:
    params["key"] = os.environ["YT_API_KEY"]
    url = f"https://www.googleapis.com/youtube/v3/{ruta}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read())


def _subidas(channel_id: str) -> list[dict]:
    """Todos los videos del canal (lista de reproduccion 'uploads' = UU + id sin 'UC')."""
    playlist = "UU" + channel_id[2:]
    videos, token = [], None
    while True:
        p = {"part": "snippet", "playlistId": playlist, "maxResults": 50}
        if token:
            p["pageToken"] = token
        data = _api("playlistItems", **p)
        for it in data.get("items", []):
            sn = it["snippet"]
            videos.append({"id": sn["resourceId"]["videoId"], "titulo": sn["title"],
                           "publicado": sn["publishedAt"]})
        token = data.get("nextPageToken")
        if not token:
            return videos


def _duracion_s(iso: str) -> int:
    """Convierte una duracion ISO 8601 (ej. 'PT3M47S') a segundos."""
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    h, mi, s = (int(g) if g else 0 for g in m.groups()) if m else (0, 0, 0)
    return h * 3600 + mi * 60 + s


def _estadisticas(ids: list[str]) -> dict:
    out = {}
    for i in range(0, len(ids), 50):
        data = _api("videos", part="statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for it in data.get("items", []):
            s = it["statistics"]
            out[it["id"]] = {"vistas": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                             "comentarios": int(s.get("commentCount", 0)),
                             "duracion_s": _duracion_s(it["contentDetails"]["duration"])}
    return out


def _canal(channel_id: str) -> dict:
    data = _api("channels", part="statistics", id=channel_id)
    s = data["items"][0]["statistics"]
    return {"subs": int(s.get("subscriberCount", 0)), "vistas_totales": int(s.get("viewCount", 0))}


def _norm(t: str) -> str:
    return t.replace("#Shorts", "").strip().lower()


def combinar(videos: list[dict], stats: dict, cola: list[dict], ahora: datetime) -> list[dict]:
    """Une cada video de YouTube con su guion (por youtube_id o, en los antiguos, por titulo)."""
    por_yt = {g["youtube_id"]: g for g in cola if g.get("youtube_id")}
    por_titulo = {_norm(g["titulo"]): g for g in cola if g["estado"] == "publicado"}
    filas = []
    for v in videos:
        g = por_yt.get(v["id"]) or por_titulo.get(_norm(v["titulo"]))
        pub = datetime.fromisoformat(v["publicado"].replace("Z", "+00:00"))
        s = stats.get(v["id"], {"vistas": 0, "likes": 0, "comentarios": 0, "duracion_s": 0})
        edad_h = (ahora - pub).total_seconds() / 3600
        filas.append({
            "id": v["id"], "titulo": v["titulo"], "edad_h": edad_h,
            "vpd": s.get("vistas", 0) / max(edad_h / 24, 1 / 24),
            "tema": (g or {}).get("tema", "sin_etiqueta"), "hook_tipo": (g or {}).get("hook_tipo", "-"),
            "guion_id": (g or {}).get("id", "?"),
            "es_short": s.get("duracion_s", 0) <= DURACION_SHORT_MAX_S, **s})
    return filas


def por_grupo(filas: list[dict], clave: str) -> dict:
    grupos = {}
    for f in filas:
        if f["edad_h"] >= EDAD_MIN_HORAS:
            grupos.setdefault(f[clave], []).append(f)
    return grupos


def resumen(grupos: dict) -> list[dict]:
    res = []
    for nombre, fs in grupos.items():
        vistas = [f["vistas"] for f in fs]
        vpds = [f["vpd"] for f in fs]
        res.append({"grupo": nombre, "n": len(fs), "media": statistics.mean(vistas),
                    "mediana": statistics.median(vistas), "max": max(vistas),
                    "vpd_media": statistics.mean(vpds),
                    "likes_pct": 100 * sum(f["likes"] for f in fs) / max(sum(vistas), 1)})
    return sorted(res, key=lambda r: -r["vpd_media"])


def veredicto(res: list[dict], baseline_vpd: float) -> dict:
    """Compara vistas/dia de cada grupo contra el promedio general del canal
    (no contra un tema fijo), para no penalizar a los temas nuevos solo por
    tener menos dias acumulados mientras el canal crece."""
    out = {}
    for r in res:
        if r["n"] < MIN_VIDEOS or baseline_vpd == 0:
            out[r["grupo"]] = f"faltan datos (n={r['n']}, minimo {MIN_VIDEOS})"
        else:
            ratio = r["vpd_media"] / baseline_vpd
            etiqueta = "ESCALAR" if ratio >= ESCALAR else "DESCARTAR" if ratio <= DESCARTAR else "seguir probando"
            out[r["grupo"]] = f"{etiqueta} ({ratio:.1f}x el promedio del canal)"
    return out


def vistas_shorts_90d(filas: list[dict]) -> int:
    return sum(f["vistas"] for f in filas if f["es_short"] and f["edad_h"] <= VENTANA_90D_H)


def progreso_monetizacion(filas: list[dict], subs: int) -> list[str]:
    v90 = vistas_shorts_90d(filas)
    L = [f"Suscriptores: {subs} | Vistas de Shorts en los ultimos 90 dias: {v90:,}".replace(",", ".")]
    for nombre, meta in METAS.items():
        pct_subs = 100 * subs / meta["subs"]
        pct_vistas = 100 * v90 / meta["vistas_shorts_90d"]
        L.append(f"- {nombre}: subs {subs}/{meta['subs']} ({pct_subs:.0f}%) · "
                 f"vistas Shorts 90d {v90:,}/{meta['vistas_shorts_90d']:,} ({pct_vistas:.1f}%)".replace(",", "."))
    L.append("(El camino por horas de reproduccion no se puede calcular con datos publicos; "
             "ver YouTube Studio > Analytics.)")
    return L


def formato(filas: list[dict], ahora: datetime, subs: int) -> str:
    maduros = [f for f in filas if f["edad_h"] >= EDAD_MIN_HORAS]
    L = [f"# Reporte {ahora:%Y-%m-%d %H:%M} UTC", "",
         f"Videos del canal: {len(filas)} | con >= {EDAD_MIN_HORAS} h (comparables): {len(maduros)}", ""]
    baseline_vpd = statistics.mean(f["vpd"] for f in maduros) if maduros else 0
    if maduros:
        L.append(f"Mediana del canal: {statistics.median(f['vistas'] for f in maduros):.0f} vistas por video")
        L.append(f"Promedio general: {baseline_vpd:.0f} vistas/dia (baseline para los veredictos)")
        L.append("")
    L += ["## Progreso hacia monetizacion", ""] + progreso_monetizacion(filas, subs) + [""]
    for clave, titulo in (("tema", "Por tema"), ("hook_tipo", "Por tipo de gancho")):
        res = resumen(por_grupo(filas, clave))
        v = veredicto(res, baseline_vpd) if clave == "tema" else {}
        L += [f"## {titulo}", "", "| grupo | n | vistas/dia | media | mediana | max | likes/vista | veredicto |", "|---|---|---|---|---|---|---|---|"]
        for r in res:
            L.append(f"| {r['grupo']} | {r['n']} | {r['vpd_media']:.0f} | {r['media']:.0f} | {r['mediana']:.0f} | {r['max']} | "
                     f"{r['likes_pct']:.1f}% | {v.get(r['grupo'], '')} |")
        L.append("")
    L += ["## Top 10 videos", "", "| vistas | edad | tema | titulo |", "|---|---|---|---|"]
    for f in sorted(filas, key=lambda f: -f["vistas"])[:10]:
        L.append(f"| {f['vistas']} | {f['edad_h']:.0f} h | {f['tema']} | {f['titulo']} |")
    L += ["", "## Ultimos 12 publicados (aun madurando)", "", "| vistas | edad | tema | titulo |", "|---|---|---|---|"]
    for f in sorted(filas, key=lambda f: f["edad_h"])[:12]:
        L.append(f"| {f['vistas']} | {f['edad_h']:.0f} h | {f['tema']} | {f['titulo']} |")
    return "\n".join(L) + "\n"


def resumen_telegram(filas: list[dict], ahora: datetime, subs: int) -> str:
    """Version corta del reporte para mandar por Telegram (limite ~4000 caracteres)."""
    maduros = [f for f in filas if f["edad_h"] >= EDAD_MIN_HORAS]
    L = [f"📊 1Dato+ · reporte {ahora:%d/%m %H:%M} UTC",
         f"Videos: {len(filas)} · comparables (≥{EDAD_MIN_HORAS} h): {len(maduros)}"]
    if maduros:
        L.append(f"Mediana del canal: {statistics.median(f['vistas'] for f in maduros):.0f} vistas por video")
    v90 = vistas_shorts_90d(filas)
    L += ["", "💰 Monetizacion:"]
    for nombre, meta in METAS.items():
        L.append(f"• {nombre}: subs {subs}/{meta['subs']} ({100*subs/meta['subs']:.0f}%) · "
                 f"vistas Shorts 90d {v90/1e6:.2f}M/{meta['vistas_shorts_90d']/1e6:.0f}M "
                 f"({100*v90/meta['vistas_shorts_90d']:.1f}%)")
    baseline_vpd = statistics.mean(f["vpd"] for f in maduros) if maduros else 0
    res = resumen(por_grupo(filas, "tema"))
    v = veredicto(res, baseline_vpd)
    L += ["", "Por formato (vistas/dia, controlado por antiguedad):"]
    for r in res:
        L.append(f"• {r['grupo']}: n={r['n']} · {r['vpd_media']:.0f}/dia · {v.get(r['grupo'], '')}")
    L += ["", "Top 3:"]
    for f in sorted(filas, key=lambda f: -f["vistas"])[:3]:
        L.append(f"• {f['vistas']} · {f['tema']} · {f['titulo'][:50]}")
    L += ["", "Ultimos 5 (aun madurando):"]
    for f in sorted(filas, key=lambda f: f["edad_h"])[:5]:
        L.append(f"• {f['vistas']} · {f['edad_h']:.0f} h · {f['tema']} · {f['titulo'][:40]}")
    return chr(10).join(L)[:3900]


def main():
    faltan = [k for k in ("YT_API_KEY", "YT_CHANNEL_ID") if not os.environ.get(k)]
    if faltan:
        print(f"Faltan {', '.join(faltan)} en .env. Ver la cabecera de src/monitor.py (2 minutos de setup).")
        sys.exit(1)
    cola = json.load(open(QUEUE, encoding="utf-8"))
    canal_id = os.environ["YT_CHANNEL_ID"]
    videos = _subidas(canal_id)
    stats = _estadisticas([v["id"] for v in videos])
    subs = _canal(canal_id)["subs"]
    ahora = datetime.now(timezone.utc)
    filas = combinar(videos, stats, cola, ahora)
    texto = formato(filas, ahora, subs)
    open(REPORTE, "w", encoding="utf-8").write(texto)
    print(texto)
    if "--telegram" in sys.argv:
        try:
            from send_telegram import enviar_mensaje_telegram
            enviar_mensaje_telegram(resumen_telegram(filas, ahora, subs))
            print("[monitor] resumen enviado por Telegram")
        except Exception as e:
            print(f"[monitor] no se pudo enviar por Telegram: {e}")


if __name__ == "__main__":
    main()
