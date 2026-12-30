"""Open Textbook Library, de la Universidad de Minnesota: manuales universitarios con licencia abierta.

Cada ficha indica su licencia Creative Commons. Se descarga sólo cuando la biblioteca enlaza directamente un PDF o un
EPUB; si enlaza la página del editor, se abre en el navegador.
"""
from __future__ import annotations

import re

from app.sources.base import (ACCESS_EXTERNAL, ACCESS_OPEN, CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL, CT_BOOK, KIND_REPOSITORY, BookFormat, SearchPage,
                              Source, SourceEmpty, SourceWork)
from app.sources.opds import strip_html

API = "https://open.umn.edu/opentextbooks/textbooks"
LANGS = {"eng": "en", "spa": "es", "fre": "fr", "fra": "fr", "ger": "de", "por": "pt", "ita": "it"}


class OpenTextbooks(Source):
    id, name, kind = "opentextbooks", "Open Textbook Library", KIND_REPOSITORY
    homepage = "https://open.umn.edu/opentextbooks"
    languages = ("en", "es", "fr")
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL)
    min_interval = 2.0
    has_covers = False
    probe = "history"
    description = "Repositorio universitario de libros de texto revisados, con licencias Creative Commons."
    access_method = "Listado JSON público de la propia biblioteca"
    download_terms = "La licencia Creative Commons de cada libro."
    limitations = ("Casi todo está en inglés.", "No tiene portadas.", "Muchos libros se descargan en la web de su editor.")
    terms_note = "Catálogo público de la Universidad de Minnesota. Una consulta por búsqueda."

    def _work(self, d: dict) -> SourceWork:
        lic = str(d.get("license") or "")
        cc = lic.lower().startswith("attribution") or "public domain" in lic.lower() or "no rights" in lic.lower()
        formats = []
        for f in d.get("formats") or []:
            m = re.search(r"\.(pdf|epub)(?:$|[?#])", f.get("url") or "", re.I)
            if cc and m and f["url"].startswith("http") and not (f.get("price") or {}).get("cents"):
                ext = "." + m.group(1).lower()
                formats.append(BookFormat(f"{ext}:{f['id']}", ext[1:].upper(), f["url"], ext, recommended=not formats))
        people = [" ".join(x for x in (c.get("first_name"), c.get("middle_name"), c.get("last_name")) if x) or c.get("title") or ""
                  for c in d.get("contributors") or [] if c.get("contribution") in ("Author", "Editor")]
        lang = LANGS.get(d.get("language") or "", None)
        return SourceWork(self.id, str(d["id"]), d["title"], strip_html(d.get("description")), ", ".join(p for p in people[:4] if p) or None,
                          genres=[s["name"] for s in d.get("subjects") or []][:6], language=lang, url=d.get("url"),
                          extra={"access": ACCESS_OPEN if formats else ACCESS_EXTERNAL, "formats": formats, "year": d.get("copyright_year"),
                                 "publisher": next((p["name"] for p in d.get("publishers") or []), None), "isbn": d.get("isbn13") or d.get("isbn10"),
                                 "license": f"Creative Commons {lic}" if lic.lower().startswith("attribution") else lic or None, "content_type": CT_BOOK})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        d = self.http.get_json(f"{API}.json", {"q": query, "page": page}, cache_ttl=3600)
        links = d.get("links") or {}
        return SearchPage([self._work(x) for x in d.get("data") or []], page, page < int(links.get("total_pages") or 0), links.get("total_count"))

    def get_work(self, key: str) -> SourceWork:
        d = self.http.get_json(f"{API}/{key}.json", cache_ttl=3600)
        d = d.get("data") or d
        if not d.get("title"):
            raise SourceEmpty("El libro ya no está en la biblioteca.")
        return self._work(d)


SOURCE = OpenTextbooks()
