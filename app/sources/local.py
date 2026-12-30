"""La biblioteca del usuario como una fuente más, para que el buscador diga también lo que ya se tiene."""
from __future__ import annotations

from app.sources.base import (ACCESS_LOCAL, CAP_AUTHOR_SEARCH, CAP_CATALOG, CT_BOOK, CT_COLLECTION, CT_COMIC, CT_GRAPHIC_NOVEL, CT_INTEGRAL, KIND_LOCAL,
                              SearchPage, Source, SourceEmpty, SourceWork)
from app.sources.query import isbn13, words


class LocalLibrary(Source):
    id, name, kind = "local", "Mi biblioteca", KIND_LOCAL
    languages = ("es", "en", "fr", "de", "it", "pt", "ja", "ca", "gl", "eu")
    content_types = (CT_BOOK, CT_COMIC, CT_GRAPHIC_NOVEL, CT_INTEGRAL, CT_COLLECTION)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH)
    search_fields = ("title", "author", "isbn", "publisher", "genre", "year", "series", "number")
    description = "Lo que ya tienes en esta aplicación. Sirve para no buscar fuera algo que ya está en casa."
    limitations = ("No busca en internet: sólo en lo que has añadido.",)
    access_method = "Base de datos local, sin internet"

    def __init__(self, works=None, transport=None):
        super().__init__(transport)
        self.works = works

    def _work(self, w) -> SourceWork:
        return SourceWork(self.id, str(w.id), w.title, w.description, w.authors or None, genres=w.tags, language=w.language, cover=w.cover, alt_title=w.subtitle,
                          extra={"access": ACCESS_LOCAL, "year": w.year, "publisher": w.publisher, "isbn": w.isbn, "volume": w.volume, "number": w.number,
                                 "series": w.group("series") or w.group("saga"), "content_type": CT_COMIC if w.is_comic else CT_BOOK, "local_id": w.id})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        filters = filters or {}
        f = {k: words(v) for k, v in (filters.get("fields") or {}).items() if k != "isbn"}
        isbn = isbn13((filters.get("fields") or {}).get("isbn"))
        want = set(words(query)) if query.strip() else set()
        if filters.get("field") == "author":
            f, want = {"author": list(want)}, set()
        if page > 1 or not (want or f or isbn) or self.works is None:
            return SearchPage([], page)

        def ok(w) -> bool:
            names = f"{w.title} {w.subtitle or ''} {' '.join(n for _i, _k, n in w.groups)}"
            people = " ".join(n for _r, n in w.people)
            hay = {"title": names, "author": people, "publisher": w.publisher or "", "genre": " ".join(w.tags), "year": w.year or "", "series": names,
                   "number": f"{w.number if w.number is not None else w.volume if w.volume is not None else ''}".removesuffix(".0")}
            return (not isbn or isbn13(w.isbn) == isbn) and want <= set(words(f"{names} {people} {w.isbn or ''}")) and \
                all(set(v) <= set(words(hay[k])) for k, v in f.items())
        got = [self._work(w) for w in self.works.all() if ok(w)]
        return SearchPage(got[:60], 1, False, len(got))

    def get_work(self, key: str) -> SourceWork:
        w = self.works.get(int(key))
        if w is None:
            raise SourceEmpty("Esta obra ya no está en tu biblioteca.")
        return self._work(w)
