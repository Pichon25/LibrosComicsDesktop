"""Cómics de dominio público de Internet Archive (https://archive.org), mediante sus API oficiales.

* Búsqueda: ``/advancedsearch.php`` limitada a elementos de texto con materia «comics», marcados con la
  licencia de dominio público (``licenseurl``) **y** publicados antes de 1931.

  La marca de dominio público la pone quien sube el archivo y no es fiable por sí sola (en la investigación
  aparecieron obras de 1962-2013 marcadas así). Por eso Libros & Cómics Desktop exige además la fecha de publicación: lo
  publicado antes de 1931 es dominio público en EE. UU. en 2026. En otros países la protección depende de la
  fecha de muerte del autor (en la UE, 70 años): la ficha lo advierte.
* Ficha y archivos: ``/metadata/<identificador>``. Se ofrecen sólo los archivos originales en CBZ, CBR o PDF.
  Los elementos con acceso restringido (``access-restricted-item``) o retirados (``is_dark``) se descartan.
* Portadas: ``/services/img/<identificador>``.
"""
from __future__ import annotations

import logging
import re
import urllib.parse

from app.sources.base import (ACCESS_NONE, ACCESS_PUBLIC, CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_VIEW_ONLINE, CAP_CATALOG,
                              CT_COMIC, BookFormat, Source, ConfigField, SearchPage, SourceEmpty, SourceWork)

log = logging.getLogger(__name__)

SEARCH = "https://archive.org/advancedsearch.php"
META = "https://archive.org/metadata"
DL = "https://archive.org/download"
IMG = "https://archive.org/services/img"
PAGE_SIZE = 24
PD_FILTER = "licenseurl:(*publicdomain*)"
PD_YEAR_MAX = 1930          # publicado antes de 1931: dominio público en EE. UU. (año 2026)
BASE_QUERY = (f'mediatype:texts AND subject:(comics OR "comic books" OR "golden age comics") AND {PD_FILTER} '
              f'AND year:[1000 TO {PD_YEAR_MAX}]')
LANG_QUERY = {"es": "(spa OR Spanish OR español)", "en": "(eng OR English)", "fr": "(fre OR French)",
              "it": "(ita OR Italian)", "pt": "(por OR Portuguese)", "de": "(ger OR German)"}
LANG_NAMES = {"spa": "es", "spanish": "es", "español": "es", "eng": "en", "english": "en", "fre": "fr",
              "french": "fr", "ita": "it", "italian": "it", "por": "pt", "portuguese": "pt", "ger": "de"}
FORMATS = {"Comic Book ZIP": (".cbz", "CBZ (cómic)", "application/vnd.comicbook+zip"),
           "Comic Book RAR": (".cbr", "CBR (cómic)", "application/vnd.comicbook-rar"),
           "Text PDF": (".pdf", "PDF", "application/pdf"),
           "Image Container PDF": (".pdf", "PDF (imágenes)", "application/pdf")}
FORMAT_ORDER = [".cbz", ".cbr", ".pdf"]
SORTS = {"relevance": None, "downloads": "downloads desc", "title": "titleSorter asc", "year": "date asc"}


LATER_YEAR = re.compile(r"(?<!\d)(19[3-9]\d|20\d\d)(?!\d)")


def _title_has_later_year(title: str) -> bool:
    """Un título que menciona un año posterior a 1930 contradice la fecha declarada (datos mal etiquetados)."""
    return bool(LATER_YEAR.search(title or ""))


def _first(v):
    if isinstance(v, list):
        return v[0] if v else None
    return v


def _lang(v) -> str | None:
    v = _first(v)
    if not v:
        return None
    return LANG_NAMES.get(str(v).strip().lower(), str(v)[:2].lower())


class InternetArchiveComics(Source):
    id = "ia_comics"
    name = "Internet Archive · Cómics"
    version = "1.0"
    languages = ("en", "es", "fr", "it", "pt", "de")
    content_types = (CT_COMIC,)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_VIEW_ONLINE)
    description = ("Cómics e historietas clásicas publicadas antes de 1931 y marcadas como dominio público en "
                   "Internet Archive. Se descargan en CBZ, CBR o PDF y se añaden a la biblioteca.")
    homepage = "https://archive.org/details/comics"
    access_method = "API oficial de Internet Archive (advancedsearch + metadata)"
    terms_note = ("Sólo elementos con la marca de dominio público. No se descargan elementos con acceso "
                  "restringido ni préstamos.")
    limitations = ("Catálogo pequeño: sólo obras publicadas antes de 1931, porque la marca de dominio público de "
                   "Internet Archive la pone quien sube el archivo y no siempre es correcta.",
                   "Dominio público en EE. UU.; en otros países depende de la fecha de muerte del autor.",
                   "La mayor parte del catálogo está en inglés o francés; hay pocos cómics en español.",
                   "Los metadatos dependen de quien subió el cómic y a veces son escasos.")
    config_fields = (
        ConfigField("languages", "Idiomas", "multi", [], [(k, k.upper()) for k in LANG_QUERY],
                    "Vacío = todos los idiomas."),
    )

    def __init__(self, transport=None):
        super().__init__(transport)

    # ------------------------------------------------------------------ búsqueda
    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        filters = filters or {}
        q = BASE_QUERY
        text = query.strip().replace('"', " ")
        author = filters.get("author") or (text if filters.get("field") == "author" else None)
        if filters.get("field") == "author":
            text = ""
        if author:
            q += f' AND creator:("{author.replace(chr(34), " ")}")'
        if text:
            q += f' AND (title:({text}) OR subject:({text}) OR creator:({text}))'
        langs = [l.split("-")[0] for l in (filters.get("languages") or self.config.get("languages") or [])]
        langs = [l for l in langs if l in LANG_QUERY]
        if langs:
            q += " AND language:(" + " OR ".join(LANG_QUERY[l] for l in langs) + ")"
        params = [("q", q), ("rows", PAGE_SIZE), ("page", max(1, page)), ("output", "json")]
        for f in ("identifier", "title", "creator", "date", "year", "language", "description", "subject",
                  "publisher", "downloads"):
            params.append(("fl[]", f))
        sort = SORTS.get(filters.get("sort") or ("relevance" if text else "downloads"))
        if sort:
            params.append(("sort[]", sort))
        data = self.http.get_json(SEARCH, params=params, cache_ttl=600)
        resp = data.get("response") or {}
        total = int(resp.get("numFound") or 0)
        docs = [d for d in resp.get("docs") or [] if not _title_has_later_year(str(_first(d.get("title")) or ""))]
        items = [self._to_work(d) for d in docs]
        return SearchPage(items, page, page * PAGE_SIZE < total, total)

    def _to_work(self, d: dict) -> SourceWork:
        ident = d["identifier"]
        desc = _first(d.get("description"))
        subjects = d.get("subject") or []
        if isinstance(subjects, str):
            subjects = [subjects]
        creator = d.get("creator")
        if isinstance(creator, list):
            creator = ", ".join(creator[:3])
        return SourceWork(
            source_id=self.id, key=ident, title=_first(d.get("title")) or ident,
            description=(str(desc).strip() or None) if desc else None, author=creator or None,
            genres=[s for s in subjects if s.lower() not in ("comics", "comic books")][:8],
            language=_lang(d.get("language")), cover=f"{IMG}/{ident}", url=f"https://archive.org/details/{ident}",
            extra={"access": ACCESS_PUBLIC, "year": str(d.get("year") or _first(d.get("date")) or "")[:4] or None,
                   "publisher": _first(d.get("publisher")), "content_type": CT_COMIC,
                   "languages": [x for x in [_lang(d.get("language"))] if x], "downloads": d.get("downloads")})

    # ------------------------------------------------------------------ ficha y archivos
    def _meta(self, key: str) -> dict:
        data = self.http.get_json(f"{META}/{urllib.parse.quote(key)}", cache_ttl=3600)
        if not data or not data.get("metadata"):
            raise SourceEmpty("Internet Archive no devolvió metadatos para este cómic.")
        return data

    def get_work(self, key: str) -> SourceWork:
        data = self._meta(key)
        md = data["metadata"]
        m = self._to_work({**md, "identifier": key})
        lic = str(md.get("licenseurl") or "")
        restricted = str(md.get("access-restricted-item", "")).lower() == "true" or data.get("is_dark")
        if restricted or not self._public_domain(md):
            m.extra["access"] = ACCESS_NONE
        m.extra["license"] = lic
        return m

    def _formats_from(self, data: dict) -> list[BookFormat]:
        key = data["metadata"]["identifier"]
        out = []
        for f in data.get("files") or []:
            if f.get("source") != "original" or f.get("format") not in FORMATS:
                continue
            ext, label, mime = FORMATS[f["format"]]
            name = f["name"]
            out.append(BookFormat(key=f"{ext[1:]}:{name}", label=label, ext=ext, mime=mime,
                                  url=f"{DL}/{urllib.parse.quote(key)}/{urllib.parse.quote(name)}",
                                  size=int(f["size"]) if f.get("size") else None, recommended=ext == ".cbz",
                                  note=name))
        return sorted(out, key=lambda b: (FORMAT_ORDER.index(b.ext), b.size or 0))

    @staticmethod
    def _public_domain(md: dict) -> bool:
        if "publicdomain" not in str(md.get("licenseurl") or ""):
            return False
        if _title_has_later_year(str(_first(md.get("title")) or "")):
            return False
        try:
            year = int(str(md.get("year") or md.get("date") or "")[:4])
        except ValueError:
            return False
        return year <= PD_YEAR_MAX

    def get_formats(self, key: str) -> list[BookFormat]:
        data = self._meta(key)
        md = data["metadata"]
        if str(md.get("access-restricted-item", "")).lower() == "true" or data.get("is_dark"):
            return []
        if not self._public_domain(md):
            return []
        return self._formats_from(data)


SOURCE = InternetArchiveComics()
