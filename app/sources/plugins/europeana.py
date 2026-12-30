"""Europeana (https://pro.europeana.eu/page/apis): fondos digitalizados de bibliotecas, archivos y museos europeos.

Incluye los de España (Hispana, Biblioteca Digital Hispánica, bibliotecas autonómicas…). Da fichas con su declaración de
derechos; la obra se lee en la web de la institución que la conserva.
"""
from __future__ import annotations

import urllib.parse

from app.sources.base import (ACCESS_EXTERNAL, ACCESS_RESTRICTED, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_CONFIG, CAP_EXTERNAL, CT_BOOK, CT_COMIC,
                              KIND_LIBRARY, ConfigField, SearchPage, Source, SourceEmpty, SourceWork)

API = "https://api.europeana.eu/record/v2"
SIZE = 24
RIGHTS = [("publicdomain/mark", "Dominio público"), ("publicdomain/zero", "Dominio público (CC0)"), ("/licenses/", "Creative Commons"),
          ("NoC-", "Dominio público con condiciones de uso"), ("InC", "Con derechos de autor"), ("CNE", "Derechos sin determinar")]


def _one(v):
    if isinstance(v, dict):
        v = v.get("es") or v.get("def") or next(iter(v.values()), None)
    return (v[0] if v else None) if isinstance(v, list) else v


class Europeana(Source):
    id, name, kind = "europeana", "Europeana", KIND_LIBRARY
    homepage = "https://www.europeana.eu/es"
    languages = ("es", "en", "fr", "de", "it", "pt", "ca", "gl", "eu", "la")
    content_types = (CT_BOOK, CT_COMIC)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_EXTERNAL, CAP_CONFIG)
    search_fields = ("title", "author", "year")
    probe = "quijote"
    auth = "Clave de API gratuita de Europeana"
    description = "Libros y publicaciones digitalizados de miles de bibliotecas europeas, con muchas españolas y autonómicas."
    access_method = "Europeana Search API (oficial)"
    limitations = ("Necesita una clave propia, que es gratuita.", "Se lee en la web de cada biblioteca.",
                   "Mezcla libros con prensa, carteles y manuscritos.")
    terms_note = "API oficial, con tu propia clave. Cada ficha conserva su declaración de derechos."
    config_fields = (ConfigField("key", "Clave de la API", "secret", "", required=True,
                                 help="Se pide gratis en pro.europeana.eu/page/get-api."),)

    def _work(self, d: dict) -> SourceWork:
        uri = _one(d.get("rights")) or ""
        rights = next((n for k, n in RIGHTS if k in uri), None)
        author = _one(d.get("dcCreatorLangAware")) or _one(d.get("dcCreator"))
        lang = _one(d.get("language"))
        return SourceWork(self.id, d["id"], _one(d.get("dcTitleLangAware")) or _one(d.get("title")) or "Sin título", _one(d.get("dcDescriptionLangAware")),
                          None if not author or author.startswith("http") else author, language=lang if lang and len(lang) == 2 else None,
                          cover=_one(d.get("edmPreview")), url=(d.get("guid") or "").split("?")[0] or None,
                          extra={"access": ACCESS_RESTRICTED if "InC" in uri else ACCESS_EXTERNAL, "license": rights, "year": _one(d.get("year")),
                                 "publisher": _one(d.get("dataProvider")), "content_type": CT_BOOK})

    def _get(self, url: str, params) -> dict:
        return self.http.get_json(url, params, cache_ttl=3600, headers={"X-Api-Key": self.config["key"]})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        filters = filters or {}
        f = dict(filters.get("fields") or {})
        if filters.get("field") == "author" and query:
            f, query = {"author": query}, ""
        clean = lambda s: s.replace('"', " ").strip()                                   # noqa: E731
        q = [clean(query)] if query.strip() else []
        q += [f'{k}:"{clean(f[n])}"' for n, k in (("title", "title"), ("author", "who")) if f.get(n)]
        p = [("query", " AND ".join(q) or "*:*"), ("rows", SIZE), ("start", (page - 1) * SIZE + 1), ("profile", "standard"), ("qf", "TYPE:TEXT")]
        p += [("qf", f"YEAR:{f['year']}")] if f.get("year") else []
        langs = filters.get("languages") or []
        p += [("qf", "LANGUAGE:(" + " OR ".join(langs) + ")")] if langs else []
        d = self._get(f"{API}/search.json", p)
        total = int(d.get("totalResults") or 0)
        return SearchPage([self._work(x) for x in d.get("items") or []], page, page * SIZE < min(total, 1000), total)

    def get_work(self, key: str) -> SourceWork:
        d = self._get(f"{API}/search.json", [("query", f'europeana_id:"{key}"'), ("rows", 1), ("profile", "standard")])
        if not d.get("items"):
            raise SourceEmpty("Europeana ya no tiene esta ficha.")
        w = self._work(d["items"][0])
        w.url = w.url or f"https://www.europeana.eu/es/item{urllib.parse.quote(key)}"
        return w


SOURCE = Europeana()
