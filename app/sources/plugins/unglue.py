"""Unglue.it: libros electrónicos gratuitos con licencia abierta o de dominio público, por OPDS."""
from __future__ import annotations

import re

from app.sources.base import ACCESS_PENDING, ACCESS_PUBLIC, CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL, CT_BOOK, KIND_REPOSITORY
from app.sources.opds import FeedSource


class Unglue(FeedSource):
    id, name, kind = "unglue", "Unglue.it", KIND_REPOSITORY
    homepage = "https://unglue.it"
    url = "https://unglue.it/api/opds/"
    start = "https://unglue.it/api/opds/all/?order_by=popular"
    search_template = "https://unglue.it/api/opds/search/?q={searchTerms}"
    languages = ("en", "es", "fr", "de", "it", "pt")
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL)
    min_interval = 1.5
    probe = "history"
    description = "Reúne libros con licencia Creative Commons, muchos académicos del directorio DOAB."
    download_terms = "La licencia que indica cada libro."
    limitations = ("La mayoría está en inglés.", "Algunos archivos están en la web de su editor y pueden dejar de responder.")
    terms_note = "Catálogo OPDS que publica la propia Free Ebook Foundation."

    def _finish(self, w, links):
        w = super()._finish(w, links)
        m = re.search(r"/work/(\d+)", w.key)
        w.url = w.url or (f"https://unglue.it/work/{m.group(1)}/" if m else None)
        lic = str(w.extra.get("license") or "").strip()
        if lic.lower() in ("", "none"):                 # sin licencia declarada no hay autorización que mostrar
            w.extra.update(license=None, access=ACCESS_PENDING, formats=[])
        elif re.match(r"(?i)pd|public domain", lic) and w.extra["formats"]:
            w.extra["access"] = ACCESS_PUBLIC
        return w


SOURCE = Unglue()
