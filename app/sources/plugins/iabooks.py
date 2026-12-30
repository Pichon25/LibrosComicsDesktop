"""Libros de Internet Archive (https://archive.org) mediante sus API oficiales.

Aquí cualquiera puede subir archivos y ponerles la licencia que quiera, así que la etiqueta no basta. La descarga sólo
se activa si se cumple una de estas condiciones:

* lo digitalizó una biblioteca del programa de digitalización de Internet Archive y se publicó antes de 1931;
* lleva la marca de dominio público, se publicó antes de 1931 y no es una subida de un usuario.

Los libros de préstamo se señalan como tales y se abren en su web. El resto queda «pendiente de verificar».
"""
from __future__ import annotations

import re
import urllib.parse

from app.sources.base import (ACCESS_BORROW, ACCESS_BROKEN, ACCESS_PENDING, ACCESS_PUBLIC, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL,
                              CAP_LOAN, CAP_PUBLIC_DOMAIN, CT_BOOK, KIND_REPOSITORY, BookFormat, SearchPage, Source, SourceEmpty, SourceWork)
from app.sources.opds import strip_html
from app.sources.plugins.iacomics import DL, IMG, LANG_QUERY, META, PD_YEAR_MAX, SEARCH, _first, _lang, _title_has_later_year

SIZE = 30
# Colecciones que sólo reciben digitalizaciones hechas por bibliotecas
SCANS = {"americana", "toronto", "europeanlibraries", "cdl", "library_of_congress", "gutenberg", "medicalheritagelibrary", "getty",
         "prelinger_library", "biodiversity", "unclibraries", "princeton", "bplscas", "wellcomelibrary", "uk-medical-heritage-library"}
LOAN = {"inlibrary", "printdisabled", "lendinglibrary", "internetarchivebooks"}
FORMATS = [("EPUB", ".epub", "EPUB (generado del escaneo)", "application/epub+zip"), ("Text PDF", ".pdf", "PDF (facsímil)", "application/pdf"),
           ("DjVuTXT", ".txt", "Texto reconocido (OCR)", "text/plain")]


def _set(v) -> set[str]:
    return {str(x) for x in (v if isinstance(v, list) else [v] if v else [])}


def access_of(md: dict) -> str:
    cols = _set(md.get("collection"))
    if str(_first(md.get("access-restricted-item")) or "").lower() == "true" or cols & {"inlibrary", "printdisabled"}:
        return ACCESS_BORROW
    m = re.match(r"\d{4}", str(_first(md.get("year")) or _first(md.get("date")) or ""))
    old = bool(m) and int(m.group()) <= PD_YEAR_MAX and not _title_has_later_year(str(_first(md.get("title")) or ""))
    marked = "publicdomain" in str(_first(md.get("licenseurl")) or "")
    upload = any(c.startswith(("opensource", "folkscanomy", "community")) for c in cols)      # subido por un usuario cualquiera
    return ACCESS_PUBLIC if old and (cols & SCANS or marked and not upload) else ACCESS_PENDING


class InternetArchiveBooks(Source):
    id, name, kind = "ia_books", "Internet Archive · Libros", KIND_REPOSITORY
    homepage = "https://archive.org/details/texts"
    languages = ("es", "en", "fr", "it", "pt", "de")
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_LOAN, CAP_EXTERNAL)
    search_fields = ("title", "author", "isbn", "publisher", "genre", "year")
    description = "Millones de libros digitalizados. Se descargan los de dominio público comprobable; los de préstamo se abren en su web."
    access_method = "API oficial de Internet Archive (advancedsearch + metadata)"
    download_terms = "Sólo obras publicadas antes de 1931 y digitalizadas por bibliotecas o marcadas como dominio público."
    limitations = ("Lo que suben los usuarios queda «pendiente de verificar» y no se descarga desde aquí.",
                   "Dominio público en EE. UU.; en otros países depende de la fecha de muerte del autor.",
                   "Los EPUB salen de un reconocimiento de texto automático y pueden tener erratas.")
    terms_note = "API oficial. No se descargan préstamos ni elementos restringidos."

    def _work(self, d: dict) -> SourceWork:
        ident, desc = d["identifier"], d.get("description")
        creator = d.get("creator")
        subjects = d.get("subject") or []
        subjects = re.split(r"\s*;\s*", subjects) if isinstance(subjects, str) else subjects
        lang = _lang(d.get("language"))
        return SourceWork(self.id, ident, str(_first(d.get("title")) or ident), strip_html(" ".join(desc) if isinstance(desc, list) else desc),
                          ", ".join(creator[:3]) if isinstance(creator, list) else creator, genres=[str(s) for s in subjects][:8], language=lang,
                          cover=f"{IMG}/{ident}", url=f"https://archive.org/details/{ident}",
                          extra={"access": access_of(d), "year": str(d.get("year") or _first(d.get("date")) or "")[:4] or None,
                                 "publisher": _first(d.get("publisher")), "content_type": CT_BOOK, "languages": [lang] if lang else [],
                                 "license": _first(d.get("licenseurl"))})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        filters = filters or {}
        f = dict(filters.get("fields") or {})
        if filters.get("field") == "author" and query:
            f, query = {"author": query}, ""

        def terms(s: str) -> str:                                   # sin operadores de Lucene
            return " ".join(re.findall(r"[\w'’]+", s))
        q = ["mediatype:texts"]
        if query.strip():
            q.append(f"(title:({terms(query)}) OR creator:({terms(query)}) OR (title:({terms(query)}) AND creator:({terms(query)})))"
                     if len(query.split()) == 1 else f"({terms(query)})")
        for k, col in (("title", "title"), ("author", "creator"), ("publisher", "publisher"), ("genre", "subject")):
            if f.get(k):
                q.append(f"{col}:({terms(f[k])})")
        if f.get("year"):
            q.append(f"year:{f['year']}")
        if f.get("isbn"):
            q.append(f"isbn:{f['isbn']}")
        langs = [LANG_QUERY[l] for l in filters.get("languages") or [] if l in LANG_QUERY]
        if langs:
            q.append("language:(" + " OR ".join(langs) + ")")
        if len(q) == 1:                                             # portada: clásicos en español que sí se pueden descargar
            q += ["collection:(americana OR europeanlibraries)", f"year:[1800 TO {PD_YEAR_MAX}]", f"language:{LANG_QUERY['es']}"]
        p = [("q", " AND ".join(q)), ("rows", SIZE), ("page", max(1, page)), ("output", "json"), ("sort[]", "downloads desc")]
        p += [("fl[]", x) for x in ("identifier", "title", "creator", "date", "year", "language", "description", "subject", "publisher", "collection",
                                    "licenseurl", "access-restricted-item")]
        r = self.http.get_json(SEARCH, p, cache_ttl=600).get("response") or {}
        total = int(r.get("numFound") or 0)
        return SearchPage([self._work(d) for d in r.get("docs") or []], page, page * SIZE < total, total)

    def _meta(self, key: str) -> dict:
        try:
            d = self.http.get_json(f"{META}/{urllib.parse.quote(key)}", cache_ttl=3600)
        except SourceEmpty:
            d = {}
        if not d.get("metadata") and not d.get("is_dark"):
            raise SourceEmpty("Internet Archive ya no tiene este elemento.")
        return d

    def get_work(self, key: str) -> SourceWork:
        d = self._meta(key)
        w = self._work({**(d.get("metadata") or {}), "identifier": key})
        if d.get("is_dark"):
            w.extra["access"] = ACCESS_BROKEN
        return w

    def get_formats(self, key: str) -> list[BookFormat]:
        d = self._meta(key)
        if d.get("is_dark") or access_of(d.get("metadata") or {}) != ACCESS_PUBLIC:
            return []
        out = []
        for name, ext, text, mime in FORMATS:
            for x in d.get("files") or []:
                if x.get("format") in (name, "Additional Text PDF" if name == "Text PDF" else name) and x["name"].endswith(ext) \
                        and str(x.get("private")).lower() != "true":
                    out.append(BookFormat(f"{ext[1:]}:{x['name']}", text, f"{DL}/{urllib.parse.quote(key)}/{urllib.parse.quote(x['name'])}", ext, mime,
                                          int(x["size"]) if str(x.get("size") or "").isdigit() else None, note=x["name"]))
                    break
        pdf = next((f for f in out if f.ext == ".pdf"), out[0] if out else None)     # el facsímil es fiel; el EPUB tiene erratas
        if pdf:
            pdf.recommended = True
        return out


SOURCE = InternetArchiveBooks()
