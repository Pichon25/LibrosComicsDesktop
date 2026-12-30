"""OpenStax (Universidad Rice): libros de texto con licencia Creative Commons, en PDF, algunos en español."""
from __future__ import annotations

from app.sources.base import (ACCESS_EXTERNAL, ACCESS_OPEN, CAP_CATALOG, CAP_DOWNLOAD, CAP_VIEW_ONLINE, CT_BOOK, KIND_REPOSITORY, BookFormat, SearchPage,
                              Source, SourceEmpty, SourceWork)
from app.sources.opds import strip_html
from app.sources.query import words

API = "https://openstax.org/apps/cms/api/v2/pages/"
FIELDS = "title,cover_url,high_resolution_pdf_url,license_name,publish_date,book_state,description"


class OpenStax(Source):
    id, name, kind = "openstax", "OpenStax", KIND_REPOSITORY
    homepage = "https://openstax.org/subjects"
    languages = ("en", "es")
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD, CAP_VIEW_ONLINE)
    has_covers = False
    description = "Libros de texto universitarios gratuitos de la Universidad Rice, en inglés y español."
    access_method = "API pública de su catálogo"
    download_terms = "La licencia Creative Commons de cada libro (algunas no permiten uso comercial)."
    limitations = ("Son PDF grandes, de decenas o cientos de MB.", "Sus portadas están en SVG y no se muestran.")
    terms_note = "Libros con licencia Creative Commons publicados por la propia OpenStax."

    def _all(self) -> list[SourceWork]:
        d = self.http.get_json(API, {"type": "books.Book", "fields": FIELDS, "limit": 250}, cache_ttl=6 * 3600)
        return [self._work(x) for x in d.get("items") or [] if x.get("book_state") == "live"]

    def _work(self, d: dict) -> SourceWork:
        pdf, lic, m = d.get("high_resolution_pdf_url"), d.get("license_name") or "", d["meta"]
        ok = bool(pdf) and "creative commons" in lic.lower()
        return SourceWork(self.id, m["slug"], d["title"], strip_html(d.get("description")), "OpenStax", language=m.get("locale") or "en", url=m.get("html_url"),
                          extra={"access": ACCESS_OPEN if ok else ACCESS_EXTERNAL, "license": lic or None, "year": (d.get("publish_date") or "")[:4] or None,
                                 "publisher": "OpenStax", "content_type": CT_BOOK,
                                 "formats": [BookFormat("pdf", "PDF", pdf, ".pdf", "application/pdf", recommended=True)] if ok else []})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        langs, want = (filters or {}).get("languages") or [], set(words(query)) if query.strip() else set()
        got = [w for w in self._all() if (not langs or w.language in langs) and want <= set(words(f"{w.title} {w.description or ''} {w.author}"))]
        got.sort(key=lambda w: (not want <= set(words(w.title)), w.language != "es", w.title))
        return SearchPage(got[(page - 1) * 30:page * 30], page, page * 30 < len(got), len(got))

    def get_work(self, key: str) -> SourceWork:
        w = next((w for w in self._all() if w.key == key), None)
        if w is None:
            raise SourceEmpty("OpenStax ya no publica este libro.")
        return w


SOURCE = OpenStax()
