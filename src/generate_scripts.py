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
Prioridad de temas (segun lo que mejor rinde en este canal): al menos el 40% deben ser
animales y vida marina (pulpos, tiburones, pinguinos, medusas...), y el resto se reparte
entre espacio, cuerpo humano, historia y ciencia. Dentro de animales, prefiere lo que la
gente comparte: longevidad o "inmortalidad", superpoderes reales, criaturas de las profundidades,
inteligencia (pulpos, cuervos, delfines) y comportamientos que parecen humanos. Si el guion es
de animales, agrega "cta_texto": "SÍGUEME: UN ANIMAL INCREÍBLE CADA DÍA".
NO repitas estos temas ya usados: {usados}. Tampoco repitas el mismo dato con otro titulo.

Formato de cada guion. Se optimiza para retencion: la gente decide en los primeros 3
segundos si se queda, y lo que mas pesa en YouTube es que lo vean completo y lo repitan.
- Longitud: 55-75 palabras en total (20-28 segundos hablado). Nada de relleno.
- La PRIMERA FRASE es el gancho (max 12 palabras). PROHIBIDO abrir con "Aquí va un dato",
  "Sabías que", saludos o contexto. Debe ser el dato mas raro dicho de frente: una cifra
  imposible, una contradiccion ("X no es lo que crees") o una pregunta cuya respuesta
  sorprende. Rota el tipo de gancho entre guiones: contradiccion, cifra + objeto
  cotidiano, mito derribado, comparacion de escala, pregunta.
- Segunda frase: el giro o la respuesta (pago rapido, no hagas esperar). Despues 2-3
  detalles concretos con cifras o comparaciones. Frases cortas y ritmo rapido.
- SIN "Sígueme" ni preguntas al publico al final. El ULTIMO enunciado es corto (max 10
  palabras) y termina en dos puntos apuntando al gancho, para que al repetirse el video
  en bucle la primera frase lo complete. Ej: "Así que, la próxima vez que comas fresas,
  recuerda esto:" o "Y ahora que lo sabes, responde esto:".
- Los numeros se escriben con letras ("mil ochocientos noventa y seis") para que la voz
  sintetica los lea bien.

Ademas, divide el "guion" en 3 a 5 "segmentos" narrativos consecutivos (por idea o
frase), cubriendo el guion completo sin saltarse ni repetir texto. Cada segmento debe
tener su propia keyword de busqueda EN INGLES para un clip de video que ilustre
justo lo que se narra en ese tramo (mientras mas especifica la keyword, mejor
coincide el clip con la idea, ej. "honey jar pouring" en vez de solo "honey").

Responde SOLO con un array JSON valido (sin markdown, sin texto extra), cada item con:
"titulo" (max 8 palabras; que despierte curiosidad sin revelar todo el dato),
"hook_tipo" (contradiccion | cifra | mito | escala | pregunta),
"hook_texto" (el gancho resumido en MAYUSCULAS, max 5 palabras, para mostrarlo en pantalla
  en los primeros 3 segundos),
"guion" (el texto completo),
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
        max_tokens=16000,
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
