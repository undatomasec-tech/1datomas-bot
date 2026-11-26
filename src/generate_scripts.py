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
Lo que rinde en YouTube Shorts en espanol: datos propios del canal via YouTube Analytics (nov-2026, 199
videos) muestran que "historias" y "narradas" son el formato que mas horas de reproduccion y suscriptores
por 1.000 vistas genera (lo que ahora importa: el canal necesita horas de reproduccion para monetizar);
"trucos" y "datos" sueltos dan vistas rapidas pero casi no generan suscriptores ni retienen tanto tiempo.
Por eso reparte los {n} guiones en estos FORMATOS (campo "formato"), mezclados:
- "datos" (10%): un dato asombroso, 55-75 palabras (control del experimento, mantener bajo volumen).
- "listas" (25%): comparacion con numeros de 5-6 animales o cosas ("¿Cuanto duermen estos animales?"): gancho =
  la pregunta; una frase corta por elemento con su cifra real; 55-100 palabras; TERMINA con
  "¿Cuál te sorprendió más? Cuéntamelo en los comentarios." (sin "sigueme").
- "trucos" (10%): algo que el espectador puede PROBAR sin riesgo con su cuerpo o su celular (ilusiones opticas, efecto
  Kohnstamm, punto ciego...), en segunda persona y con pasos claros; 60-110 palabras; termina con
  "¿Te funcionó? Cuéntamelo en los comentarios."
- "historias" (35%, formato prioritario): historia REAL y verificable de un animal con suspense (quien, conflicto,
  giro, final); 70-95 palabras; nombra fechas/lugares reales; nada inventado.
- "narradas" (20%, se sube el volumen para confirmar la señal con mas muestra): relato con humor y
  personificacion sobre un animal raro, en 3a persona, 170-230 palabras (60-80 s); gancho = pregunta
  atrevida ("¿Por qué dicen que X es un error de la evolución?").
Prioriza animales (mascotas, marinos, raros) y cuerpo humano; el resto: espacio, historia, ciencia.
Para "listas", "trucos", "historias" y "narradas" agrega "cta_texto" propio, corto y con promesa concreta
(ej. "SÍGUEME: UN ANIMAL INCREÍBLE CADA DÍA").
NO repitas estos temas ya usados: {usados}. Tampoco repitas el mismo dato con otro titulo. No copies textos de
otros canales: usa tus propias palabras y datos verificables.

Reglas comunes de guion (se optimiza para retencion: la gente decide en los primeros 3 segundos):
- La PRIMERA FRASE es el gancho (max 15 palabras). PROHIBIDO abrir con "Aquí va un dato", "Sabías que", saludos o
  contexto. Debe ser lo mas raro dicho de frente: cifra imposible, contradiccion, pregunta cuya respuesta sorprende
  o el arranque de la historia.
- Frases cortas, ritmo rapido, cifras y detalles concretos. Prohibido inventar datos o usar mitos desmentidos;
  si un dato tiene matices, dilo con "se cree que" o "segun".
- Cierre en bucle SOLO en "datos", "historias" y "narradas": ultimo enunciado corto (max 10 palabras) que termina en
  dos puntos apuntando al gancho ("Y ahora que lo sabes, responde esto:"). Sin "Sígueme" hablado.
- En "historias" y "narradas", construye el suspense en capas (no reveles el giro antes de tiempo) para sostener la
  atencion el mayor tiempo posible: la duracion promedio de vista importa tanto como el numero de vistas.
- Los numeros se escriben con letras ("mil ochocientos noventa y seis") para que la voz sintetica los lea bien.

Ademas, divide el "guion" en segmentos narrativos consecutivos (uno por idea o elemento de la lista; 3 a 5 en los
cortos, hasta 9 en los relatos), cubriendo el guion completo sin saltarse ni repetir texto. Cada segmento lleva una
keyword de busqueda EN INGLES para un clip que muestre EXACTAMENTE lo que se narra (mientras mas especifica, mejor:
"honey jar pouring", no "honey"). Evita keywords que puedan traer personas en ropa de bano o contenido sugerente.
Si el segmento trata de algo concreto que el stock no tiene (animal raro, personaje o hecho historico), agrega
"imagen": "wiki:<nombre en ingles>" para usar fotos/ilustraciones de dominio publico de Wikimedia (o
"nasa:<tema>" para espacio).

Responde SOLO con un array JSON valido (sin markdown, sin texto extra), cada item con:
"formato" (datos | listas | trucos | historias | narradas),
"titulo" (max 9 palabras; especifico y que despierte curiosidad sin revelar todo),
"hook_tipo" (contradiccion | cifra | mito | escala | pregunta | historia),
"hook_texto" (el gancho resumido en MAYUSCULAS, max 5 palabras, para mostrarlo en pantalla los primeros 3 s),
"guion" (el texto completo),
"segmentos" (lista de {{"texto": tramo exacto del guion, "keyword_pexels": keyword en ingles, "imagen": opcional}},
  donde unir todos los "texto" con un espacio reproduce el "guion" completo),
"cta_texto" (opcional, ver arriba),
"hashtags" (5 hashtags en espanol incluyendo #curiosidades y #shorts)."""


def _temas_usados(cola: list[dict]) -> list[str]:
    """Titulo + primera frase de TODOS los guiones: los titulos solos esconden el tema
    ("El animal que golpea como una bala"), y antes solo se pasaban los ultimos 60, asi que se repetian
    historias enteras (Inky, Paul el pulpo, Hachiko...)."""
    out = []
    for g in cola:
        if g.get("estado") == "descartado":
            continue
        primera = g.get("guion", "").split(".")[0][:90]
        out.append(f"{g['titulo']} ({primera})")
    return out


def generar(n: int = 21):
    from duplicados import Indice

    usados = []
    if os.path.exists(HISTORIAL):
        usados = json.load(open(HISTORIAL, encoding="utf-8"))
    cola = json.load(open(QUEUE, encoding="utf-8")) if os.path.exists(QUEUE) else []

    client = anthropic.Anthropic()  # usa ANTHROPIC_API_KEY del entorno
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=16000,
        messages=[{"role": "user", "content": PROMPT.format(n=n, usados="; ".join(_temas_usados(cola)) or "ninguno")}],
    )
    generados = json.loads(msg.content[0].text)

    # filtro duro: descarta lo que repita un guion existente o de esta misma tanda
    idx, nuevos = Indice(cola), []
    for g in generados:
        rep = idx.parecidos(g) + (Indice(nuevos).parecidos(g) if nuevos else [])
        if rep:
            print(f"[guiones] descartado por repetido: '{g['titulo']}' ~ '{rep[0][1]['titulo']}' ({rep[0][0]:.2f})")
            continue
        nuevos.append(g)

    ultimo_id = max((int(i["id"]) for i in cola), default=0)
    for i, g in enumerate(nuevos, start=1):
        g["id"] = f"{ultimo_id + i:03d}"
        g["estado"] = "pendiente"
        g["tema"] = g.get("formato", "datos")   # el monitor compara por `tema`
        cola.append(g)
        usados.append(g["titulo"])

    json.dump(cola, open(QUEUE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(usados, open(HISTORIAL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[guiones] {len(nuevos)} guiones nuevos agregados. Cola total: {len(cola)}")


if __name__ == "__main__":
    generar()
