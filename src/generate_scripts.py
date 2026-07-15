"""Rellena la cola con guiones nuevos usando la API de Claude. Correr 1 vez por semana.

Con 3 publicaciones al dia hacen falta ~21 guiones por semana (no 7).

Requiere ANTHROPIC_API_KEY en el entorno (console.anthropic.com -> API Keys).
Costo aproximado: menos de $0.15 por semana.
"""
import os
import json
import anthropic

QUEUE = "data/queue.json"
HISTORIAL = "data/temas_usados.json"

PROMPT = """Eres el guionista del canal de curiosidades "1Dato+".
Genera {n} datos curiosos VERIFICABLES y sorprendentes. Temas: historia, ciencia,
cuerpo humano, naturaleza, tecnologia, arqueologia y civilizaciones antiguas
(piramides, tumbas, ruinas), y espacio (exploracion espacial, exoplanetas,
busqueda de vida extraterrestre con ciencia real: SETI, telescopios, astrobiologia).
Prohibido inventar datos o usar mitos desmentidos. En temas de piramides y espacio,
extremo cuidado: SOLO hechos arqueologicos/cientificos reales y verificables. Prohibido
teorias de "antiguos astronautas", pseudoarqueologia o afirmar contacto extraterrestre
como hecho.
NO repitas estos temas ya usados: {usados}

Formato de cada guion (45-55 segundos hablado, ~110-130 palabras):
- Empieza EXACTAMENTE con: "Aquí va un dato..."
- Gancho impactante en la primera frase.
- Desarrollo claro con 1-2 detalles concretos (cifras, comparaciones).
- Termina EXACTAMENTE con: "¿Quieres un dato más? Sígueme."

Ademas, divide el "guion" en 3 a 5 "segmentos" narrativos consecutivos (por idea o
frase), cubriendo el guion completo sin saltarse ni repetir texto. Cada segmento debe
tener su propia keyword de busqueda EN INGLES para un clip de video que ilustre
justo lo que se narra en ese tramo (mientras mas especifica la keyword, mejor
coincide el clip con la idea, ej. "honey jar pouring" en vez de solo "honey").

Responde SOLO con un array JSON valido (sin markdown, sin texto extra), cada item con:
"titulo" (max 8 palabras), "guion" (el texto completo),
"segmentos" (lista de {{"texto": tramo exacto del guion, "keyword_pexels": keyword en ingles}},
  donde unir todos los "texto" con un espacio reproduce el "guion" completo),
"hashtags" (5 hashtags en espanol incluyendo #curiosidades y #shorts)."""


def generar(n: int = 21):
    usados = []
    if os.path.exists(HISTORIAL):
        usados = json.load(open(HISTORIAL, encoding="utf-8"))

    client = anthropic.Anthropic()  # usa ANTHROPIC_API_KEY del entorno
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=12000,
        messages=[{"role": "user", "content": PROMPT.format(n=n, usados=", ".join(usados[-60:]) or "ninguno")}],
    )
    nuevos = json.loads(msg.content[0].text)

    cola = json.load(open(QUEUE, encoding="utf-8")) if os.path.exists(QUEUE) else []
    ultimo_id = max((int(i["id"]) for i in cola), default=0)
    for i, g in enumerate(nuevos, start=1):
        g["id"] = f"{ultimo_id + i:03d}"
        g["estado"] = "pendiente"
        cola.append(g)
        usados.append(g["titulo"])

    json.dump(cola, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(usados, open(HISTORIAL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[guiones] {len(nuevos)} guiones nuevos agregados. Cola total: {len(cola)}")


if __name__ == "__main__":
    generar()
