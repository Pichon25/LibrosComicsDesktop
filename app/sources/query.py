"""Consulta estructurada (título, autor, ISBN, editorial, serie, tomo…) y cómo la entiende cada fuente.

Ninguna fuente admite todos los campos. ``plan`` entrega a cada una los que sabe buscar por sí misma y ``matches``
comprueba el resto en los resultados. Un dato que la fuente no da no descarta el resultado: sólo lo hace un dato que
contradice lo que se pide.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from app.sources.base import CAP_AUTHOR_SEARCH, KIND_COMMUNITY, KIND_TELEGRAM, Source, SourceWork
from app.utils.naming import parse_comic
from app.utils.text import normalize_name

FIELDS = {"text": "Texto", "title": "Título", "author": "Autor", "isbn": "ISBN", "publisher": "Editorial", "series": "Serie o saga",
          "volume": "Tomo", "number": "Número", "genre": "Género", "year": "Año", "collection": "Colección"}
STOP = {"a", "al", "an", "and", "con", "de", "del", "el", "en", "la", "las", "le", "les", "los", "of", "por", "the", "un", "una", "y"}


def valid_isbn(text: str) -> str | None:
    """ISBN-10 o ISBN-13 sin guiones si el dígito de control es correcto."""
    s = re.sub(r"(?i)^isbn(?:-1[03])?:?|[\s\-–]", "", (text or "").strip()).upper()
    if re.fullmatch(r"97[89]\d{10}", s):
        return s if sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s)) % 10 == 0 else None
    if re.fullmatch(r"\d{9}[\dX]", s):
        return s if sum((10 if c == "X" else int(c)) * (10 - i) for i, c in enumerate(s)) % 11 == 0 else None
    return None


def isbn13(s: str | None) -> str | None:
    s = valid_isbn(s or "")
    if s and len(s) == 10:
        body = "978" + s[:9]
        return body + str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(body)) % 10)
    return s


def words(text: str | None) -> list[str]:
    all_ = normalize_name(text or "").replace(".", " ").split()
    return [w for w in all_ if w not in STOP] or all_


def same_person(a: str, b: str) -> bool:
    """Algún nombre en común, admitiendo variantes entre idiomas (Homero/Homer). Sin datos comparables, sí."""
    x, y = [w for w in words(a) if len(w) > 2], [w for w in words(b) if len(w) > 2]
    return not x or not y or any(p == q or (min(len(p), len(q)) >= 4 and (p.startswith(q) or q.startswith(p))) for p in x for q in y)


def _has(needle: str, hay: str) -> bool:
    got = set(words(hay))
    return all(w in got for w in words(needle))


@dataclass(frozen=True)
class SearchQuery:
    text: str = ""
    title: str = ""
    author: str = ""
    isbn: str = ""
    publisher: str = ""
    series: str = ""
    volume: str = ""
    number: str = ""
    genre: str = ""
    year: str = ""
    collection: str = ""

    @classmethod
    def make(cls, **kw) -> "SearchQuery":
        """Limpia los campos. Un texto libre que es un ISBN válido se busca como ISBN."""
        v = {k: " ".join(str(kw.get(k) or "").split()) for k in FIELDS}
        if v["isbn"]:
            isbn = valid_isbn(v["isbn"])
            if not isbn:
                raise ValueError("El ISBN no es válido: revisa las cifras.")
            v["isbn"] = isbn
        elif valid_isbn(v["text"]):
            v["isbn"], v["text"] = valid_isbn(v["text"]), ""
        if v["year"] and not re.fullmatch(r"\d{4}", v["year"]):
            raise ValueError("El año debe tener cuatro cifras.")
        for k in ("volume", "number"):
            if v[k] and not re.fullmatch(r"\d+(?:[.,]\d+)?", v[k]):
                raise ValueError(f"«{FIELDS[k]}» debe ser un número.")
            v[k] = v[k].replace(",", ".")
        return cls(**v)

    @property
    def empty(self) -> bool:
        return not any(asdict(self).values())

    @property
    def main(self) -> str:
        """Lo que se busca, en una línea (para las webs externas y los mensajes)."""
        return self.isbn or " ".join(dict.fromkeys(x for x in (self.text, self.title, self.series, self.collection, self.author) if x)) \
            or self.publisher or self.genre

    def plan(self, src: Source) -> tuple[str, dict, str | None]:
        """(texto, filtros, motivo por el que no se le pregunta) para una fuente concreta."""
        if self.empty:
            return "", {}, None
        native = set(src.search_fields)
        v = asdict(self)
        if self.isbn:
            return ("", {"fields": {"isbn": self.isbn}}, None) if "isbn" in native else ("", {}, "no permite buscar por ISBN")
        fields = {k: v[k] for k in ("title", "author", "publisher", "genre", "year", "series", "number") if v[k] and k in native}
        loose = [v[k] for k in ("text", "title", "series", "collection") if v[k] and k not in fields]
        text = " ".join(dict.fromkeys(loose))
        if text and not src.free_text:
            return "", {}, "sólo busca por " + ", ".join(FIELDS[k] if k == "isbn" else FIELDS[k].lower() for k in src.search_fields)
        if text or {"title", "series", "author", "publisher", "genre"} & set(fields):
            return text, {"fields": fields} if fields else {}, None
        if self.author:
            if src.has(CAP_AUTHOR_SEARCH):
                return self.author, {"field": "author"}, None
            return "", {}, "no permite buscar por autor"
        asked = ", ".join(FIELDS[k].lower() for k, x in v.items() if x)
        return "", {}, f"no permite buscar sólo por {asked}"

    # ------------------------------------------------------------------ resultados
    def matches(self, w: SourceWork, kind: str = "") -> bool:
        """Falso sólo si un dato del resultado contradice la búsqueda."""
        e = w.extra
        names = " ".join(str(x) for x in (w.title, w.alt_title, e.get("series")) if x)
        if kind in (KIND_COMMUNITY, KIND_TELEGRAM):          # una publicación habla de la obra: se mira todo su texto
            hay = f"{names} {w.description or ''} {w.author or ''}"
            return all(_has(x, hay) for x in (self.title, self.series, self.author) if x)
        if self.title and not _has(self.title, names):
            return False
        if self.series and not _has(self.series, f"{names} {' '.join(w.genres)}"):
            return False
        if self.author and w.author and not same_person(self.author, w.author):
            return False
        if self.publisher and e.get("publisher") and not _has(self.publisher, str(e["publisher"])):
            return False
        if self.year and e.get("year") and str(e["year"])[:4] != self.year:
            return False
        if self.isbn and e.get("isbn") and isbn13(e["isbn"]) not in (None, isbn13(self.isbn)):
            return False
        if self.volume or self.number:
            got = self._numbers(w)
            for k in ("volume", "number"):
                want = getattr(self, k)
                # «Serie 5» no dice si es tomo o número: vale para los dos
                seen = got[k] if got[k] is not None else got["number" if k == "volume" else "volume"]
                if want and seen is not None and float(seen) != float(want):
                    return False
        return True

    @staticmethod
    def _numbers(w: SourceWork) -> dict:
        got = {k: w.extra.get(k) for k in ("volume", "number")}
        if got["volume"] is None and got["number"] is None:
            got |= {k: x for k, x in parse_comic(w.title).items() if k in got}
        return got

    def score(self, w: SourceWork) -> int:
        """Cuanto menor, mejor: título exacto, título que empieza igual, todas las palabras, resto."""
        unsure = (self.volume or self.number) and not any(x is not None for x in self._numbers(w).values())
        return self._title_score(w) + (3 if unsure else 0)          # se pidió un tomo y éste no dice cuál es

    def _title_score(self, w: SourceWork) -> int:
        want = self.title or self.series or self.text or self.collection
        if not want:
            return 0
        a, b = words(want), words(w.title)
        if a == b:
            return 0
        both = set(words(f"{w.title} {w.author or ''} {w.extra.get('series') or ''}"))
        if b[:len(a)] == a:
            return 1
        if set(a) <= set(b):
            return 2
        if set(a) <= both:
            return 1 if set(b) <= set(a) else 2             # «odisea homero» frente a «Odisea», de Homero
        return 4 if set(a) & both else 5
