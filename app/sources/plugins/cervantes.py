"""Biblioteca Virtual Miguel de Cervantes, mediante su servicio público de datos enlazados (SPARQL).

https://data.cervantesvirtual.com ofrece las fichas de más de 380 000 obras. El texto se lee gratis en su web, que no
admite programas, así que aquí se enlaza y no se descarga.
"""
from __future__ import annotations

import re

from app.sources.base import (ACCESS_EXTERNAL, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_EXTERNAL, CAP_VIEW_ONLINE, CT_BOOK, KIND_LIBRARY, SearchPage, Source,
                              SourceEmpty, SourceWork)
from app.sources.query import STOP
from app.utils.naming import person_name

API = "https://data.cervantesvirtual.com/bvmc-lod/repositories/data"
SIZE = 30
SPARQL = """PREFIX rdam: <http://rdaregistry.info/Elements/m/>
SELECT ?m (SAMPLE(?l) AS ?label) (SAMPLE(STR(?c)) AS ?cite) (SAMPLE(?g) AS ?lang) (SAMPLE(?i) AS ?img) (MIN(STR(?d)) AS ?date) WHERE {
  ?m a <http://rdaregistry.info/Elements/c/Manifestation> ; <http://www.w3.org/2000/01/rdf-schema#label> ?l .
  %s
  OPTIONAL { ?m <http://purl.org/dc/terms/bibliographicCitation> ?c FILTER(isLiteral(?c)) }
  OPTIONAL { ?m <http://purl.org/dc/elements/1.1/language> ?g }
  OPTIONAL { ?m <http://xmlns.com/foaf/0.1/depiction> ?i }
  OPTIONAL { ?m rdam:dateOfPublication ?d }
} GROUP BY ?m ORDER BY STRLEN(STR(SAMPLE(?l))) LIMIT %d OFFSET %d"""


def accents(word: str) -> list[str]:
    """La palabra y sus variantes con una tilde o con eñe."""
    out = [word]
    for i, ch in enumerate(word):
        if ch in "aeioun":
            out.append(word[:i] + dict(zip("aeioun", "áéíóúñ"))[ch] + word[i + 1:])
    return out


class Cervantes(Source):
    id, name, kind = "cervantes", "Biblioteca Virtual Miguel de Cervantes", KIND_LIBRARY
    homepage = "https://www.cervantesvirtual.com"
    languages = ("es", "ca", "gl", "pt")
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_VIEW_ONLINE, CAP_EXTERNAL)
    probe = "quijote"
    description = "La gran biblioteca digital de literatura hispánica, de la Universidad de Alicante. Se lee gratis en su web."
    access_method = "Punto de acceso SPARQL público de la propia biblioteca"
    limitations = ("No se descarga desde aquí: su web no admite programas.", "Incluye artículos y estudios, además de libros.")
    terms_note = "Servicio de datos abiertos publicado para que lo usen programas."

    def _work(self, b: dict) -> SourceWork:
        v = {k: x["value"] for k, x in b.items()}
        cite = v.get("cite", "")
        pick = lambda k: (re.search(rf"\b{k} = \{{(.*?)\}}(?:,|\s*\}})", cite, re.S) or [None, None])[1]            # noqa: E731
        title, _, resp = v.get("label", "Sin título").partition(" / ")
        author, key = pick("author"), v["m"].rsplit("/", 1)[-1]
        author = re.sub(r"\s*\([^)]*\)", "", author) if author else None
        year = re.search(r"\b1[4-9]\d\d\b|\b20\d\d\b", v.get("date", "")) or re.search(r"\b1[4-9]\d\d\b|\b20\d\d\b", pick("publisher") or "")
        pub = pick("publisher")
        lang = v.get("lang", "").rsplit("/", 1)[-1][:2]
        return SourceWork(self.id, key, (pick("title") or title).strip(), None,
                          ", ".join(person_name(a.strip()) for a in author.split(" and ")) if author else resp.strip() or None, language=lang or None,
                          cover=v.get("img"), url=pick("url") or v["m"],
                          extra={"access": ACCESS_EXTERNAL, "year": year.group() if year else None, "content_type": CT_BOOK,
                                 "publisher": pub.split(",")[0].split(":")[-1].strip() if pub else None})

    def _query(self, where: str, limit: int, offset: int = 0) -> list[dict]:
        d = self.http.get_json(API, {"query": SPARQL % (where, limit, offset), "format": "application/sparql-results+json"}, cache_ttl=3600)
        return d.get("results", {}).get("bindings") or []

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        # El índice de texto de Virtuoso trabaja con palabras; se quitan las vacías y cualquier signo
        ws = [w for w in re.findall(r"[\wáéíóúüñç]+", query.lower()) if len(w) > 1 and w not in STOP][:6] or ["quijote"]
        cond = " AND ".join(f"'{w}'" for w in ws)
        if not re.search("[áéíóúüñç]", cond):   # su índice distingue tildes: «becquer» también busca «bécquer»
            cond = " AND ".join("(" + " OR ".join(f"'{v}'" for v in accents(w)) + ")" for w in ws)
        rows = self._query(f'?l bif:contains "{cond}" .', SIZE + 1, (page - 1) * SIZE)
        return SearchPage([self._work(r) for r in rows[:SIZE]], page, len(rows) > SIZE)

    def get_work(self, key: str) -> SourceWork:
        if not key.isdigit():
            raise SourceEmpty("Identificador no válido.")
        rows = self._query(f"FILTER(?m = <https://data.cervantesvirtual.com/manifestation/{key}>)", 1)
        if not rows:
            raise SourceEmpty("La biblioteca ya no tiene esta ficha.")
        return self._work(rows[0])


SOURCE = Cervantes()
