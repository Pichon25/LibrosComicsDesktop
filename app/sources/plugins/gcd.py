"""Grand Comics Database (https://www.comics.org): el mayor catálogo colaborativo de cómics del mundo, por su API pública.

Sólo da fichas. Sus datos se publican con licencia CC BY-SA 4.0.
"""
from __future__ import annotations

import re
import urllib.parse

from app.sources.base import (ACCESS_NONE, CAP_CATALOG, CAP_EXTERNAL, CT_COMIC, KIND_CATALOG, SearchPage, Source, SourceError, SourceWork)

API = "https://www.comics.org/api"


class GrandComics(Source):
    id, name, kind = "gcd", "Grand Comics Database", KIND_CATALOG
    homepage = "https://www.comics.org"
    languages = ("en", "es", "fr", "de", "it", "pt", "ja")
    content_types = (CT_COMIC,)
    capabilities = (CAP_CATALOG, CAP_EXTERNAL)
    search_fields = ("title", "series", "number", "year")
    min_interval = 1.0
    has_covers = False
    probe = "asterix"
    description = "Catálogo de series y números de cómic de todo el mundo: editoriales, fechas, país e idioma."
    access_method = "API pública de la propia base de datos"
    limitations = ("Sólo fichas: no ofrece cómics ni portadas.", "Busca por el nombre de la serie, no por autor.")
    terms_note = "Datos de la Grand Comics Database con licencia CC BY-SA 4.0."

    def _series(self, d: dict) -> SourceWork:
        key = re.search(r"/series/(\d+)", d["api_url"]).group(1)
        n, a, b = len(d.get("active_issues") or []), d.get("year_began"), d.get("year_ended")
        facts = [f"{n} número{'s' if n != 1 else ''} catalogado{'s' if n != 1 else ''}", f"Publicada entre {a} y {b}" if a and b and a != b else f"Desde {a}" if a else "",
                 f"Formato: {d['publishing_format']}" if d.get("publishing_format") else "", d.get("notes") or ""]
        return SourceWork(self.id, f"series/{key}", d["name"], ". ".join(x for x in facts if x) or None, language=(d.get("language") or "")[:2] or None,
                          url=f"https://www.comics.org/series/{key}/",
                          extra={"access": ACCESS_NONE, "year": a, "content_type": CT_COMIC, "series": d["name"], "publisher_api": d.get("publisher")})

    def _issue(self, d: dict) -> SourceWork:
        key, series = re.search(r"/issue/(\d+)", d["api_url"]).group(1), d["series_name"]
        desc = d.get("descriptor") or d.get("number") or ""
        num = re.match(r"#?(\d+(?:\.\d+)?)", desc)
        year = re.search(r"\b1[89]\d\d\b|\b20\d\d\b", d.get("publication_date") or "") or re.search(r"\((\d{4}) series\)", series)
        name = re.sub(r"\s*\(\d{4} series\)", "", series)
        return SourceWork(self.id, f"issue/{key}", f"{name} {desc}".strip(), None, url=f"https://www.comics.org/issue/{key}/",
                          extra={"access": ACCESS_NONE, "year": year.group(year.lastindex or 0) if year else None, "content_type": CT_COMIC, "series": name,
                                 "number": float(num.group(1)) if num else None})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        f = (filters or {}).get("fields") or {}
        name = " ".join((f.get("series") or f.get("title") or query).split())
        if not name:
            return SearchPage([], page)
        path = f"series/name/{urllib.parse.quote(name, safe='')}/"
        issue = f.get("number")
        path += f"issue/{urllib.parse.quote(issue)}/" if issue else ""
        path += f"year/{f['year']}/" if f.get("year") else ""
        d = self.http.get_json(f"{API}/{path}", {"format": "json", "page": page}, cache_ttl=3600)
        return SearchPage([(self._issue if issue else self._series)(x) for x in d.get("results") or []], page, bool(d.get("next")), d.get("count"))

    def get_work(self, key: str) -> SourceWork:
        d = self.http.get_json(f"{API}/{key}/", {"format": "json"}, cache_ttl=3600)
        if key.startswith("issue/"):
            return self._issue(d)
        w = self._series(d)
        try:
            w.extra["publisher"] = self.http.get_json(d["publisher"], cache_ttl=86400).get("name") if d.get("publisher") else None
        except SourceError:
            pass
        return w


SOURCE = GrandComics()
