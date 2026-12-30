"""HathiTrust, mediante su Bibliographic API. Sólo permite consultar por identificador, así que aquí se busca por ISBN."""
from __future__ import annotations

from app.sources.base import (ACCESS_EXTERNAL, ACCESS_NONE, CAP_CATALOG, CAP_EXTERNAL, CAP_VIEW_ONLINE, CT_BOOK, KIND_LIBRARY, SearchPage, Source, SourceEmpty,
                              SourceWork)

API = "https://catalog.hathitrust.org/api/volumes/brief"


class HathiTrust(Source):
    id, name, kind = "hathitrust", "HathiTrust", KIND_LIBRARY
    homepage = "https://www.hathitrust.org"
    languages = ("en", "es", "fr", "de")
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_VIEW_ONLINE, CAP_EXTERNAL)
    search_fields = ("isbn",)
    free_text = False
    has_covers = False
    probe = "isbn:0030110408"
    description = "Fondos digitalizados de bibliotecas universitarias. Indica si un libro se puede leer completo en su web."
    access_method = "HathiTrust Bibliographic API (oficial)"
    limitations = ("Sólo se puede buscar por ISBN: su buscador no admite programas.", "Se lee en su web; algunas obras sólo desde EE. UU.")
    terms_note = "API oficial para consultas sueltas, sin descargar volúmenes."

    def _works(self, data: dict) -> list[SourceWork]:
        out = []
        for rid, r in (data.get("records") or {}).items():
            items = [i for i in data.get("items") or [] if i.get("fromRecord") == rid]
            full = any("full view" in (i.get("usRightsString") or "").lower() for i in items)
            out.append(SourceWork(self.id, rid, (r.get("titles") or ["Sin título"])[0].rstrip(" /"),
                                  "Se puede leer completo en su web." if full else "Sólo se puede buscar dentro del texto, no leerlo.", url=r.get("recordURL"),
                                  extra={"access": ACCESS_EXTERNAL if full else ACCESS_NONE, "year": (r.get("publishDates") or [None])[0],
                                         "isbn": (r.get("isbns") or [None])[0], "content_type": CT_BOOK}))
        return out

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        isbn = ((filters or {}).get("fields") or {}).get("isbn") or (query[5:] if query.startswith("isbn:") else "")
        if not isbn or page > 1:
            return SearchPage([], page)
        items = self._works(self.http.get_json(f"{API}/isbn/{isbn}.json", cache_ttl=3600))
        return SearchPage(items, 1, False, len(items))

    def get_work(self, key: str) -> SourceWork:
        got = self._works(self.http.get_json(f"{API}/recordnumber/{key}.json", cache_ttl=3600))
        if not got:
            raise SourceEmpty("HathiTrust ya no tiene esta ficha.")
        return got[0]


SOURCE = HathiTrust()
