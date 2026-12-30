"""Google Books mediante su API oficial (https://developers.google.com/books/docs/v1/using).

Sin clave, Google reparte una cuota diaria entre todos los que no la usan y suele estar agotada (429). Por eso hace falta
una clave propia, que es gratuita. La clave se guarda cifrada y viaja en una cabecera, no en la dirección.
"""
from __future__ import annotations

from app.sources.base import (ACCESS_EXTERNAL, ACCESS_NONE, ACCESS_RESTRICTED, ACCESS_STORE, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_CONFIG,
                              CAP_EXTERNAL, CT_BOOK, CT_COMIC, KIND_STORE, ConfigField, SearchPage, Source, SourceWork)
from app.sources.opds import strip_html

API = "https://www.googleapis.com/books/v1/volumes"
SIZE = 30


class GoogleBooks(Source):
    id, name, kind = "googlebooks", "Google Books y Google Play", KIND_STORE
    homepage = "https://books.google.es"
    languages = ("es", "en", "fr", "de", "it", "pt", "ja", "ca")
    content_types = (CT_BOOK, CT_COMIC)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_EXTERNAL, CAP_CONFIG)
    search_fields = ("title", "author", "isbn", "publisher", "genre")
    probe = "quijote"
    auth = "Clave de API gratuita de Google"
    description = "El mayor catálogo comercial de libros: ediciones, ISBN, editoriales, portadas y muestras."
    access_method = "Google Books API v1 (oficial)"
    limitations = ("Necesita una clave propia de Google.", "Las muestras y las compras se abren en la web de Google.")
    terms_note = "API oficial, con la cuota de tu propia clave."
    config_fields = (ConfigField("key", "Clave de la API", "secret", "", required=True,
                                 help="Es gratuita: en console.cloud.google.com crea un proyecto, activa «Books API» y crea una clave de API."),)

    def _work(self, d: dict) -> SourceWork:
        v, sale, acc = d.get("volumeInfo") or {}, d.get("saleInfo") or {}, d.get("accessInfo") or {}
        ids = {i.get("type"): i.get("identifier") for i in v.get("industryIdentifiers") or []}
        view = acc.get("viewability")
        access = (ACCESS_EXTERNAL if acc.get("publicDomain") or view == "ALL_PAGES" else ACCESS_STORE if sale.get("saleability") in
                  ("FOR_SALE", "FOR_RENTAL", "FOR_PREORDER") else ACCESS_RESTRICTED if view == "PARTIAL" else ACCESS_NONE)
        cats = v.get("categories") or []
        price = (sale.get("retailPrice") or {})
        img = (v.get("imageLinks") or {}).get("thumbnail", "").replace("http://", "https://")
        return SourceWork(self.id, d["id"], v.get("title") or "Sin título", strip_html(v.get("description")), ", ".join(v.get("authors") or []) or None,
                          genres=cats[:8], language=(v.get("language") or "")[:2] or None, cover=img or None, alt_title=v.get("subtitle"),
                          url=(v.get("infoLink") or v.get("canonicalVolumeLink") or "").replace("http://", "https://") or None,
                          extra={"access": access, "year": (v.get("publishedDate") or "")[:4] or None, "publisher": v.get("publisher"),
                                 "isbn": ids.get("ISBN_13") or ids.get("ISBN_10"), "content_type": CT_COMIC if "comics" in " ".join(cats).lower() else CT_BOOK,
                                 "price": f"{price['amount']} {price.get('currencyCode', '')}" if price.get("amount") else None})

    def _get(self, url: str, params: dict) -> dict:
        return self.http.get_json(url, params, cache_ttl=3600, headers={"X-Goog-Api-Key": self.config["key"]})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        filters = filters or {}
        f = dict(filters.get("fields") or {})
        if filters.get("field") == "author" and query:
            f, query = {"author": query}, ""
        ops = {"title": "intitle", "author": "inauthor", "isbn": "isbn", "publisher": "inpublisher", "genre": "subject"}
        q = " ".join([query] + [f'{ops[k]}:"{v}"' if " " in v else f"{ops[k]}:{v}" for k, v in f.items() if k in ops]).strip()
        if not q:
            return SearchPage([], page)
        p = {"q": q, "startIndex": (page - 1) * SIZE, "maxResults": SIZE, "country": "ES"}
        if len(filters.get("languages") or []) == 1:
            p["langRestrict"] = filters["languages"][0]
        d = self._get(API, p)
        items, total = [self._work(x) for x in d.get("items") or []], int(d.get("totalItems") or 0)
        return SearchPage(items, page, len(items) == SIZE and page * SIZE < total, total)

    def get_work(self, key: str) -> SourceWork:
        return self._work(self._get(f"{API}/{key}", {"country": "ES"}))


SOURCE = GoogleBooks()
