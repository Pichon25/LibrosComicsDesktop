"""Apple Books mediante la iTunes Search API, la API pública de Apple para buscar en su tienda.

Sólo da fichas: comprar o leer una muestra se hace en Apple Books. Un precio de cero se indica, pero no se ofrece como
descarga porque el archivo sólo se obtiene dentro de su aplicación. Apple pide no pasar de unas 20 consultas por minuto.
"""
from __future__ import annotations

from app.sources.base import (ACCESS_STORE, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_EXTERNAL, CT_BOOK, CT_COMIC, KIND_STORE, ConfigField,
                              SearchPage, Source, SourceEmpty, SourceWork)
from app.sources.opds import strip_html

API = "https://itunes.apple.com"
COUNTRIES = [("es", "España"), ("mx", "México"), ("ar", "Argentina"), ("cl", "Chile"), ("co", "Colombia"), ("us", "Estados Unidos"),
             ("gb", "Reino Unido"), ("fr", "Francia"), ("jp", "Japón")]
COMIC = ("cómic", "comic", "manga", "novelas gráficas", "graphic novel")


class AppleBooks(Source):
    id, name, kind = "applebooks", "Apple Books", KIND_STORE
    homepage = "https://www.apple.com/es/apple-books/"
    languages = ("es", "en", "fr", "ja", "de", "it", "pt")
    content_types = (CT_BOOK, CT_COMIC)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_EXTERNAL)
    search_fields = ("title", "author", "isbn")
    min_interval = 3.0
    probe = "quijote"
    description = "Tienda de libros y cómics digitales de Apple: títulos, autores, portadas, sinopsis y precios."
    access_method = "iTunes Search API (API pública de Apple, sin clave)"
    limitations = ("Es una tienda: no se descarga nada desde aquí.", "Los resultados son los de la tienda del país elegido y no indican el idioma.")
    terms_note = "Uso para enlazar con la tienda de Apple, unas 20 consultas por minuto como máximo."
    config_fields = (ConfigField("country", "País de la tienda (código de dos letras)", "text", "es",
                                 help="Por ejemplo: " + ", ".join(f"{k} ({n})" for k, n in COUNTRIES) + "."),)

    def _work(self, d: dict) -> SourceWork:
        genres = [g for g in d.get("genres") or [] if g not in ("Libros", "Books")]
        comic = any(c in " ".join(genres).lower() for c in COMIC)
        cover = (d.get("artworkUrl100") or "").replace("100x100bb", "400x400bb")
        return SourceWork(self.id, str(d["trackId"]), d.get("trackName") or "Sin título", strip_html(d.get("description")), d.get("artistName"),
                          genres=genres[:8], cover=cover or None, url=d.get("trackViewUrl"),
                          extra={"access": ACCESS_STORE, "year": (d.get("releaseDate") or "")[:4] or None, "price": d.get("formattedPrice"),
                                 "content_type": CT_COMIC if comic else CT_BOOK})

    def _country(self) -> str:
        c = str(self.config.get("country") or "es").strip().lower()
        return c if len(c) == 2 and c.isalpha() else "es"

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        f = (filters or {}).get("fields") or {}
        if f.get("isbn"):
            data = self.http.get_json(f"{API}/lookup", {"isbn": f["isbn"], "country": self._country()}, cache_ttl=3600)
        else:
            p = {"media": "ebook", "country": self._country(), "limit": 50}
            if (filters or {}).get("field") == "author" or (f.get("author") and not query and not f.get("title")):
                p |= {"term": f.get("author") or query, "attribute": "authorTerm"}
            else:
                p["term"] = " ".join(x for x in (f.get("title"), query, f.get("author")) if x)
            if not p["term"].strip() or page > 1:
                return SearchPage([], page)
            data = self.http.get_json(f"{API}/search", p, cache_ttl=3600)
        items = [self._work(d) for d in data.get("results") or [] if d.get("kind") == "ebook" and d.get("trackId")]
        return SearchPage(items, page, False, len(items))

    def get_work(self, key: str) -> SourceWork:
        data = self.http.get_json(f"{API}/lookup", {"id": key, "country": self._country()}, cache_ttl=3600)
        if not data.get("results"):
            raise SourceEmpty("El libro ya no está en esta tienda de Apple.")
        return self._work(data["results"][0])


SOURCE = AppleBooks()
