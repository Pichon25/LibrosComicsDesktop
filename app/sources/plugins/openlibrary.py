"""Conector de Open Library mediante sus API oficiales (https://openlibrary.org/developers/api).

* Búsqueda: ``/search.json`` (por título, autor o general), con filtro de idioma y paginación.
* Ficha: ``/works/<id>.json`` (descripción, materias, portadas), ``/authors/<id>.json`` y
  ``/works/<id>/editions.json`` (ediciones con idioma, editorial, fecha e identificador de Internet Archive).
* Portadas: ``covers.openlibrary.org``.

Disponibilidad (campo ``ebook_access`` de Open Library), que Libros & Cómics Desktop respeta sin excepciones:
* ``public``: libro de dominio público digitalizado. Se ofrecen los archivos EPUB/PDF/texto que la API de
  metadatos de Internet Archive (``archive.org/metadata/<id>``) declara públicos. Si el ejemplar resulta
  estar restringido, no se ofrece.
* ``borrowable``: sólo préstamo con cuenta en openlibrary.org. Libros & Cómics Desktop no descarga: muestra el enlace.
* ``printdisabled``: reservado a personas con discapacidad visual acreditada. No se descarga.
* ``no_ebook``: sólo ficha bibliográfica.
"""
from __future__ import annotations

import logging
import threading

from app.sources.base import (CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_CATALOG, CT_BOOK, CAP_EXTERNAL, CAP_LOAN, ACCESS_BORROW, ACCESS_NONE, ACCESS_PUBLIC, ACCESS_RESTRICTED, BookFormat, Source,
                              ConfigField, SearchPage, SourceEmpty, SourceError, SourceHttpError, SourceWork)

log = logging.getLogger(__name__)

API = "https://openlibrary.org"
COVERS = "https://covers.openlibrary.org/b/id"
IA_META = "https://archive.org/metadata"
IA_DL = "https://archive.org/download"
PAGE_SIZE = 24

ISO3 = {"es": "spa", "en": "eng", "fr": "fre", "de": "ger", "it": "ita", "pt": "por", "ca": "cat", "la": "lat",
        "ja": "jpn", "gl": "glg", "eu": "baq"}
ISO1 = {v: k for k, v in ISO3.items()} | {"fra": "fr", "deu": "de"}
LANG_CHOICES = [("es", "Español"), ("en", "Inglés"), ("fr", "Francés"), ("de", "Alemán"), ("it", "Italiano"),
                ("pt", "Portugués"), ("ca", "Catalán")]
ACCESS_MAP = {"public": ACCESS_PUBLIC, "borrowable": ACCESS_BORROW, "printdisabled": ACCESS_RESTRICTED,
              "no_ebook": ACCESS_NONE}
SEARCH_FIELDS = ("key,title,subtitle,author_name,first_publish_year,language,cover_i,ebook_access,ia,"
                 "edition_count,subject,publisher")


def _desc(v) -> str | None:
    if isinstance(v, dict):
        v = v.get("value")
    return (v or "").strip() or None


class OpenLibrarySource(Source):
    id = "openlibrary"
    name = "Open Library"
    languages = ("es", "en", "fr", "de", "it", "pt", "ca")
    description = ("Catálogo bibliográfico de Internet Archive: millones de fichas. Sólo los libros de dominio "
                   "público digitalizados se pueden descargar; los de préstamo se abren en la web.")
    homepage = API
    version = "1.1"
    content_types = (CT_BOOK,)
    search_fields = ("title", "author", "isbn", "publisher", "genre", "year")
    probe = "quijote"
    download_terms = "Sólo libros de dominio público digitalizados."
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_LOAN, CAP_EXTERNAL)
    access_method = "API oficial de Open Library + metadatos de Internet Archive"
    limitations = ("Sólo se descargan los libros de dominio público digitalizados.",
                   "Los libros de préstamo y de acceso restringido sólo se consultan en la web.")
    terms_note = ("API oficial de Open Library e Internet Archive. No se eluden préstamos, cuentas ni "
                  "restricciones: sólo se descargan archivos públicos.")
    config_fields = (
        ConfigField("languages", "Idiomas preferidos", "multi", ["es"], LANG_CHOICES,
                    "Se usan como filtro por defecto y para elegir la edición que se descarga."),
    )

    def __init__(self, transport=None):
        super().__init__(transport)
        self._docs: dict[str, dict] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ búsqueda
    def _to_work(self, d: dict) -> SourceWork:
        langs = [ISO1.get(x, x) for x in d.get("language") or []]
        prefs = list(self.config.get("languages") or ["es"])
        lang = next((l for l in prefs if l in langs), langs[0] if langs else None)
        access = ACCESS_MAP.get(d.get("ebook_access") or "no_ebook", ACCESS_NONE)
        key = d["key"]
        return SourceWork(
            source_id=self.id, key=key, title=d.get("title") or "Sin título", alt_title=d.get("subtitle"),
            author=", ".join(d.get("author_name") or []) or None, language=lang,
            cover=f"{COVERS}/{d['cover_i']}-M.jpg" if d.get("cover_i") else None,
            genres=[s for s in (d.get("subject") or [])[:6]], url=f"{API}{key}",
            extra={"access": access, "year": d.get("first_publish_year"), "languages": langs,
                   "ia": list(d.get("ia") or [])[:40], "editions": d.get("edition_count"),
                   "publisher": ", ".join((d.get("publisher") or [])[:2]) or None})

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        filters = filters or {}
        q = query.strip()
        field = filters.get("field", "all")
        langs = filters.get("languages")
        named = filters.get("fields") or {}
        if named and not q:                         # búsqueda por campos: se usan los parámetros propios de la API
            q = " ".join(named.values())
            field = "fields"
        params = {"limit": PAGE_SIZE, "page": max(1, page), "fields": SEARCH_FIELDS}
        if not q:
            # Sin texto: libros descargables en el idioma elegido, por popularidad
            params["q"] = "ebook_access:public"
            params["sort"] = "readinglog"
        elif field == "fields" or named:
            params |= {{"genre": "subject", "year": "first_publish_year"}.get(k, k): v for k, v in named.items() if k != "year"}
            if named.get("year"):
                params["q"] = f"first_publish_year:{named['year']}"
            if field != "fields":
                params["q"] = f"{q} {params.get('q', '')}".strip()
        elif field == "title":
            params["title"] = q
        elif field == "author":
            params["author"] = q
        else:
            params["q"] = q
        if filters.get("downloadable"):
            params["q"] = (params.get("q", "") + " ebook_access:public").strip()
        if langs:
            params["language"] = ",".join(ISO3.get(l, l) for l in langs)
        data = self.http.get_json(f"{API}/search.json", params=params, cache_ttl=600)
        docs = data.get("docs") or []
        items = []
        with self._lock:
            for d in docs:
                if not d.get("key"):
                    continue
                self._docs[d["key"]] = d
                items.append(self._to_work(d))
        total = int(data.get("numFound") or data.get("num_found") or 0)
        return SearchPage(items, page, page * PAGE_SIZE < total, total)

    # ------------------------------------------------------------------ ficha
    def get_work(self, key: str) -> SourceWork:
        if not key.startswith("/works/"):
            raise SourceEmpty("Identificador de Open Library no válido.")
        work = self.http.get_json(f"{API}{key}.json", cache_ttl=3600)
        doc = self._docs.get(key)
        if doc is None:
            try:
                res = self.http.get_json(f"{API}/search.json", params={"q": f"key:{key}", "fields": SEARCH_FIELDS},
                                         cache_ttl=3600)
                doc = (res.get("docs") or [{}])[0] or {}
            except SourceError:
                doc = {}
            doc.setdefault("key", key)
            doc.setdefault("title", work.get("title"))
            self._docs[key] = doc
        m = self._to_work(doc)
        m.title = work.get("title") or m.title
        m.description = _desc(work.get("description"))
        subjects = work.get("subjects") or []
        if subjects:
            m.genres = subjects[:8]
        if work.get("covers") and not m.cover:
            cid = next((c for c in work["covers"] if c and c > 0), None)
            if cid:
                m.cover = f"{COVERS}/{cid}-M.jpg"
        if not m.author:
            names = []
            for a in (work.get("authors") or [])[:4]:
                ak = (a.get("author") or {}).get("key")
                if ak:
                    try:
                        names.append(self.http.get_json(f"{API}{ak}.json", cache_ttl=86400).get("name"))
                    except SourceError:
                        pass
            m.author = ", ".join(n for n in names if n) or None
        try:
            m.extra["edition_list"] = self.get_editions(key)
        except SourceError as exc:
            log.warning("Ediciones de %s: %s", key, exc)
            m.extra["edition_list"] = []
        m.extra["formats"] = self.get_formats(key) if m.extra["access"] == ACCESS_PUBLIC else []
        return m

    def get_editions(self, key: str, limit: int = 50) -> list[dict]:
        data = self.http.get_json(f"{API}{key}/editions.json", params={"limit": limit}, cache_ttl=3600)
        out = []
        for e in data.get("entries") or []:
            langs = [ISO1.get(x.get("key", "").rsplit("/", 1)[-1], x.get("key", "").rsplit("/", 1)[-1])
                     for x in e.get("languages") or []]
            out.append({"key": e.get("key"), "title": e.get("title"), "date": e.get("publish_date"),
                        "publisher": ", ".join(e.get("publishers") or []) or None, "languages": langs,
                        "ia": e.get("ocaid"), "pages": e.get("number_of_pages"),
                        "isbn": (e.get("isbn_13") or e.get("isbn_10") or [None])[0]})
        return out

    # ------------------------------------------------------------------ formatos
    def _ia_candidates(self, key: str) -> list[tuple[str, str | None]]:
        """Identificadores de Internet Archive, con su idioma, priorizando los idiomas preferidos."""
        prefs = list(self.config.get("languages") or ["es"])
        cands: dict[str, str | None] = {}
        try:
            for e in self.get_editions(key):
                if e.get("ia"):
                    cands.setdefault(e["ia"], (e.get("languages") or [None])[0])
        except SourceError:
            pass
        for ia in (self._docs.get(key) or {}).get("ia") or []:
            cands.setdefault(ia, None)
        return sorted(cands.items(), key=lambda kv: prefs.index(kv[1]) if kv[1] in prefs else len(prefs))

    def get_formats(self, key: str) -> list[BookFormat]:
        out: list[BookFormat] = []
        checked = 0
        for ia, lang in self._ia_candidates(key):
            if checked >= 4 or len(out) >= 6:
                break
            checked += 1
            try:
                meta = self.http.get_json(f"{IA_META}/{ia}", cache_ttl=3600)
            except SourceHttpError:
                continue
            md = meta.get("metadata") or {}
            if str(md.get("access-restricted-item", "")).lower() == "true" or meta.get("is_dark"):
                continue   # ejemplar de préstamo o retirado: no se descarga
            lang = lang or ISO1.get(str(md.get("language") or "")[:3], None)
            tag = f" · {lang.upper()}" if lang else ""
            for f in meta.get("files") or []:
                name, fmt = f.get("name", ""), f.get("format", "")
                if f.get("private") in (True, "true"):
                    continue
                size = int(f["size"]) if str(f.get("size", "")).isdigit() else None
                url = f"{IA_DL}/{ia}/{name}"
                if name.endswith(".epub"):
                    out.append(BookFormat(f"{ia}:epub", f"EPUB{tag} ({ia})", url, ".epub", "application/epub+zip",
                                          size, not out, "Generado automáticamente a partir del escaneo"))
                elif fmt == "Text PDF" or (name.endswith(".pdf") and fmt in ("PDF", "Additional Text PDF")):
                    out.append(BookFormat(f"{ia}:pdf", f"PDF{tag} ({ia})", url, ".pdf", "application/pdf", size,
                                          False, "Facsímil del libro escaneado"))
                elif name.endswith("_djvu.txt"):
                    out.append(BookFormat(f"{ia}:txt", f"Texto{tag} ({ia})", url, ".txt", "text/plain", size,
                                          False, "Texto reconocido por OCR"))
        # Un archivo de cada tipo por ejemplar
        seen, uniq = set(), []
        for f in out:
            if f.key not in seen:
                seen.add(f.key)
                uniq.append(f)
        return uniq


SOURCE = OpenLibrarySource()
