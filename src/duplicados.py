"""Detecta guiones de Shorts que repiten el tema de otro ya publicado o en cola.

Los titulos esconden el tema ("El animal que golpea como una bala"), asi que se compara el
TEXTO COMPLETO del guion con similitud de coseno TF-IDF (sin dependencias externas).
Con los guiones del canal, >= 0.30 casi siempre es el mismo animal/historia contado otra vez
(ej. Inky el pulpo, Paul el pulpo, Hachiko, el gato de los tres naufragios).

Uso:
  python src/duplicados.py                 # revisa los pendientes contra toda la cola
  python src/duplicados.py --todos         # lista todos los pares repetidos (historico)
"""
import json
import math
import re
import sys
import unicodedata
from collections import Counter

UMBRAL = 0.30

_STOP = set("""el la los las un una unos unas de del al a y o que en por para con sin se su sus es son lo le
les como mas muy pero si no ni este esta estos estas ese esa eso hay fue ser era tiene tienen puede pueden cuando
donde porque solo tambien otro otra otros otras todo toda todos todas cada entre sobre hasta desde anos ano veces
vez nada algo asi animal animales dato datos tu te ti mi yo el ella ellos nos mismo misma hace hacer esta estan
estaba durante despues antes ya aunque mientras incluso cual dicen dice llamaba pensar ahora sigueme comentarios
cuentamelo sorprendio funciono""".split())


def _palabras(texto: str) -> list[str]:
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return [w for w in re.findall(r"[a-z0-9]+", t) if w not in _STOP and len(w) > 2]


def _texto(g: dict) -> str:
    return f"{g.get('titulo', '')} {g.get('guion', '')}"


class Indice:
    """Vectores TF-IDF de un conjunto de guiones, para comparar guiones nuevos contra ellos."""

    def __init__(self, guiones: list[dict]):
        self.guiones = [g for g in guiones if g.get("estado") != "descartado"]
        docs = [_palabras(_texto(g)) for g in self.guiones]
        self.df = Counter(w for d in docs for w in set(d))
        self.n = max(len(docs), 1)
        self.vecs = [self._vec(d) for d in docs]

    def _vec(self, palabras: list[str]) -> dict:
        c = Counter(palabras)
        v = {w: (1 + math.log(k)) * math.log((self.n + 1) / (self.df.get(w, 0) + 1)) for w, k in c.items()}
        norma = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {w: x / norma for w, x in v.items()}

    def parecidos(self, g: dict, umbral: float = UMBRAL, excluir_id: str | None = None) -> list[tuple[float, dict]]:
        v = self._vec(_palabras(_texto(g)))
        out = []
        for otro, vo in zip(self.guiones, self.vecs):
            if excluir_id is not None and otro.get("id") == excluir_id:
                continue
            sim = sum(x * vo.get(w, 0.0) for w, x in v.items())
            if sim >= umbral:
                out.append((sim, otro))
        return sorted(out, key=lambda p: -p[0])


def pendientes_repetidos(cola: list[dict], umbral: float = UMBRAL) -> list[tuple[dict, float, dict]]:
    """(pendiente, similitud, guion con el que choca) para cada pendiente que repite otro."""
    idx = Indice(cola)
    malos = []
    for g in cola:
        if g.get("estado") != "pendiente":
            continue
        p = idx.parecidos(g, umbral, excluir_id=g.get("id"))
        if p:
            malos.append((g, p[0][0], p[0][1]))
    return malos


def main():
    cola = json.load(open("data/queue.json", encoding="utf-8"))
    if "--todos" in sys.argv:
        idx = Indice(cola)
        for i, g in enumerate(idx.guiones):
            for sim, otro in idx.parecidos(g, excluir_id=g.get("id")):
                if otro["id"] > g["id"]:
                    print(f"{sim:.2f}  {g['id']} {g['titulo']}  <->  {otro['id']} {otro['titulo']}")
        return
    malos = pendientes_repetidos(cola)
    if not malos:
        print("[duplicados] Ningun guion pendiente repite a otro.")
        return
    for g, sim, otro in malos:
        print(f"[duplicados] {g['id']} '{g['titulo']}' repite a {otro['id']} '{otro['titulo']}' "
              f"({otro.get('estado')}, similitud {sim:.2f})")
    sys.exit(1)


if __name__ == "__main__":
    main()
