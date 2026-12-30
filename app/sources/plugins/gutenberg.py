"""Conector de Project Gutenberg (https://www.gutenberg.org) mediante sus recursos oficiales.

* Búsqueda: catálogo oficial completo ``pg_catalog.csv.gz`` (cache/epub/feeds), pensado precisamente
  para acceso automatizado. Se descarga una vez y se renueva cada 7 días; la búsqueda (título, autor,
  idioma, materias) se hace localmente. Así se respeta su robots.txt, que excluye ``/ebooks/search``.
* Ficha: metadatos RDF oficiales de cada libro (``cache/epub/<n>/pg<n>.rdf``): autor, idiomas, materias,
  resumen, fecha y la lista real de archivos con su formato y tamaño.
* Descarga: sólo los archivos que el RDF declara (EPUB 3, EPUB antiguo, AZW3, texto UTF-8). Una
  descarga por petición del usuario; nada de descargas masivas.

Los libros de Project Gutenberg son de dominio público en EE. UU.; la licencia de Project Gutenberg se
incluye dentro de cada archivo.
"""
from __future__ import annotations

import csv
import gzip
import io
import logging
import threading
import time
import unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET

from app.core import paths
from app.sources.base import (CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_CATALOG, CT_BOOK, ACCESS_PUBLIC, BookFormat, Source, ConfigField, SearchPage, SourceEmpty,
                              SourceError, SourceWork)

log = logging.getLogger(__name__)

BASE = "https://www.gutenberg.org"
CATALOG_URL = f"{BASE}/cache/epub/feeds/pg_catalog.csv.gz"
CATALOG_MAX_AGE = 7 * 24 * 3600
PAGE_SIZE = 24

LANG_CHOICES = [("es", "Español"), ("en", "Inglés"), ("fr", "Francés"), ("de", "Alemán"), ("it", "Italiano"),
                ("pt", "Portugués"), ("ca", "Catalán"), ("la", "Latín")]
RDF = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dcterms": "http://purl.org/dc/terms/",
    "pgterms": "http://www.gutenberg.org/2009/pgterms/",
    "dcam": "http://purl.org/dc/dcam/",
}
# Formatos ofrecidos oficialmente, en orden de preferencia: (sufijo de URL, etiqueta, extensión, recomendado)
FORMATS = [
    (".epub3.images", "EPUB 3 con imágenes", ".epub", True),
    (".epub.images", "EPUB (lectores antiguos) con imágenes", ".epub", False),
    (".epub.noimages", "EPUB sin imágenes", ".epub", False),
    (".txt.utf-8", "Texto plano UTF-8", ".txt", False),
]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in s).split())


def _authors(raw: str) -> str:
    """«Cervantes Saavedra, Miguel de, 1547-1616; Ormsby, John [Translator]» -> «Miguel de Cervantes Saavedra»."""
    out = []
    for a in (raw or "").split(";"):
        a = a.strip()
        if not a or "[" in a and "Author" not in a and "Editor" not in a:
            continue
        a = a.split("[")[0].strip()
        parts = [p.strip() for p in a.split(",")]
        parts = [p for p in parts if p and not any(ch.isdigit() for ch in p)]
        if len(parts) >= 2:
            out.append(f"{' '.join(parts[1:])} {parts[0]}".strip())
        elif parts:
            out.append(parts[0])
    return ", ".join(dict.fromkeys(out))


class GutenbergSource(Source):
    id = "gutenberg"
    name = "Project Gutenberg"
    languages = ("es", "en", "fr", "de", "it", "pt", "ca", "la")
    description = ("Más de 75 000 libros de dominio público (catálogo oficial de gutenberg.org). Búsqueda por "
                   "título, autor o materia; descarga en EPUB o texto.")
    homepage = BASE
    version = "1.1"
    min_interval = 0.5
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN)
    access_method = "Catálogo oficial pg_catalog.csv.gz + RDF por libro (sin usar su buscador web)"
    limitations = ("La búsqueda se hace sobre una copia local del catálogo que se renueva cada 7 días.",
                   "La primera búsqueda descarga el catálogo (unos 15 MB).")
    terms_note = ("Se usa el catálogo oficial para búsquedas y los metadatos RDF de cada libro. Sólo se descargan "
                  "los archivos que Project Gutenberg ofrece, uno a uno y a petición del usuario.")
    config_fields = (
        ConfigField("languages", "Idiomas preferidos", "multi", ["es"], LANG_CHOICES,
                    "Los libros en estos idiomas aparecen primero. Se puede filtrar por idioma al buscar."),
    )

    def __init__(self, transport=None, catalog_path: Path | None = None):
        super().__init__(transport)
        self.catalog_path = catalog_path or (paths.CACHE_DIR / "gutenberg" / "pg_catalog.csv.gz")
        self._rows: list[tuple] | None = None
        self._by_id: dict[str, tuple] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ catálogo
    def _catalog(self, cancel_check=None) -> list[tuple]:
        with self._lock:
            if self._rows is not None:
                return self._rows
            p = self.catalog_path
            fresh = p.exists() and time.time() - p.stat().st_mtime < CATALOG_MAX_AGE
            if not fresh:
                try:
                    self.http.download(CATALOG_URL, p, cancel_check=cancel_check)
                except SourceError:
                    if not p.exists():
                        raise
                    log.warning("No se pudo renovar el catálogo de Gutenberg; se usa la copia anterior")
            try:
                text = gzip.decompress(p.read_bytes()).decode("utf-8", "replace")
            except (OSError, EOFError) as exc:
                p.unlink(missing_ok=True)
                raise SourceEmpty(f"El catálogo de Project Gutenberg está dañado ({exc}); vuelve a intentarlo.") \
                    from exc
            rows = []
            for r in csv.DictReader(io.StringIO(text)):
                if r.get("Type") != "Text":
                    continue
                authors = _authors(r.get("Authors", ""))
                row = (r["Text#"], r.get("Title", "").replace("\r", " ").replace("\n", " ").strip(),
                       (r.get("Language") or "").split(";")[0].strip(), authors, r.get("Subjects", ""),
                       r.get("Bookshelves", ""), r.get("Issued", ""),
                       norm(r.get("Title", "") + " " + authors + " " + r.get("Authors", "")),
                       norm(r.get("Subjects", "") + " " + r.get("Bookshelves", "")))
                rows.append(row)
            if not rows:
                raise SourceEmpty("El catálogo de Project Gutenberg está vacío.")
            self._rows = rows
            self._by_id = {r[0]: r for r in rows}
            log.info("Catálogo de Gutenberg cargado: %d libros", len(rows))
            return rows

    def _to_work(self, r: tuple) -> SourceWork:
        bid, title, lang, authors, subjects, shelves, issued = r[:7]
        main, _, sub = title.partition(":")
        genres = [s.replace("Category:", "").strip() for s in shelves.split(";") if s.strip()][:6]
        return SourceWork(
            source_id=self.id, key=bid, title=main.strip() or title, author=authors or None, language=lang or None,
            cover=f"{BASE}/cache/epub/{bid}/pg{bid}.cover.medium.jpg", genres=genres,
            alt_title=sub.strip() or None, url=f"{BASE}/ebooks/{bid}",
            extra={"access": ACCESS_PUBLIC, "issued": issued, "languages": [lang] if lang else [],
                   "subjects": [s.strip() for s in subjects.split(";") if s.strip()]})

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        filters = filters or {}
        rows = self._catalog()
        langs = filters.get("languages")
        field = filters.get("field", "all")          # all | title | author | subject
        terms = norm(query).split()
        prefs = list(self.config.get("languages") or ["es"])
        out = []
        for r in rows:
            if langs and r[2] not in langs:
                continue
            if terms:
                hay = {"title": norm(r[1]), "author": norm(r[3]), "subject": r[8]}.get(field, r[7] + " " + r[8])
                if not all(t in hay for t in terms):
                    continue
            out.append(r)

        def score(r):
            title_n = norm(r[1])
            s = 0
            if terms:
                q = " ".join(terms)
                if title_n == q:
                    s -= 30
                elif title_n.startswith(q):
                    s -= 20
                elif all(t in title_n for t in terms):
                    s -= 10
            if r[2] in prefs:
                s -= 5 * (len(prefs) - prefs.index(r[2]))
            return (s, -int(r[0]) if not terms else int(r[0]))

        out.sort(key=score)
        start = (max(1, page) - 1) * PAGE_SIZE
        items = [self._to_work(r) for r in out[start:start + PAGE_SIZE]]
        return SearchPage(items, page, start + PAGE_SIZE < len(out), len(out))

    # ------------------------------------------------------------------ ficha
    def _rdf(self, key: str) -> ET.Element:
        if not str(key).isdigit():
            raise SourceError("Identificador de Project Gutenberg no válido.")
        text = self.http.get_text(f"{BASE}/cache/epub/{key}/pg{key}.rdf", cache_ttl=3600)
        try:
            return ET.fromstring(text.encode("utf-8"))
        except ET.ParseError as exc:
            raise SourceEmpty(f"Los metadatos del libro no son válidos: {exc}") from exc

    def get_work(self, key: str) -> SourceWork:
        root = self._rdf(key)
        ebook = root.find("pgterms:ebook", RDF)
        if ebook is None:
            raise SourceEmpty("El libro no tiene metadatos en Project Gutenberg.")
        try:
            base_row = self._catalog()
        except SourceError:
            base_row = []
        row = self._by_id.get(str(key)) if base_row else None
        m = self._to_work(row) if row else SourceWork(self.id, str(key), f"Libro {key}",
                                                        url=f"{BASE}/ebooks/{key}",
                                                        cover=f"{BASE}/cache/epub/{key}/pg{key}.cover.medium.jpg",
                                                        extra={"access": ACCESS_PUBLIC})
        title = ebook.findtext("dcterms:title", None, RDF)
        if title:
            main, _, sub = title.replace("\r", "").partition("\n")
            m.title = main.strip()
            m.alt_title = sub.strip() or m.alt_title
        names = []
        for ag in ebook.findall("dcterms:creator/pgterms:agent", RDF):
            n = ag.findtext("pgterms:name", "", RDF)
            if n:
                names.append(_authors(n))
        if names:
            m.author = ", ".join(n for n in names if n)
        langs = [v.text for v in ebook.findall("dcterms:language/rdf:Description/rdf:value", RDF) if v.text]
        if langs:
            m.language = langs[0]
            m.extra["languages"] = langs
        subjects = [v.text for v in ebook.findall("dcterms:subject/rdf:Description/rdf:value", RDF) if v.text]
        if subjects:
            m.extra["subjects"] = subjects
        summary = ebook.findtext("pgterms:marc520", None, RDF) or ebook.findtext("dcterms:description", None, RDF)
        m.description = (summary or "").strip() or None
        m.extra["year"] = (ebook.findtext("dcterms:issued", "", RDF) or "")[:4] or None
        m.extra["rights"] = ebook.findtext("dcterms:rights", None, RDF)
        m.extra["downloads"] = ebook.findtext("pgterms:downloads", None, RDF)
        m.extra["formats"] = self._formats_from(ebook, key)
        m.extra["publisher"] = "Project Gutenberg"
        m.status = "completed"
        return m

    def _formats_from(self, ebook: ET.Element, key: str) -> list[BookFormat]:
        files: dict[str, tuple[int | None, str]] = {}
        for f in ebook.findall("dcterms:hasFormat/pgterms:file", RDF):
            url = f.get(f"{{{RDF['rdf']}}}about", "")
            ext = f.findtext("dcterms:extent", None, RDF)
            mime = f.findtext("dcterms:format/rdf:Description/rdf:value", "", RDF)
            files[url] = (int(ext) if ext and ext.isdigit() else None, mime)
        out = []
        for suffix, label, ext, rec in FORMATS:
            url = f"{BASE}/ebooks/{key}{suffix}"
            alt = url.replace("https://", "http://")
            if url in files or alt in files:
                size, mime = files.get(url) or files.get(alt)
                out.append(BookFormat(suffix.strip("."), label, url, ext, mime.split(";")[0], size, rec))
        return out

    def get_formats(self, key: str) -> list[BookFormat]:
        return self._formats_from(self._rdf(key).find("pgterms:ebook", RDF), key)


SOURCE = GutenbergSource()
