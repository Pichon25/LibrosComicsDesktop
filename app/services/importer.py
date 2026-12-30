"""Importación de archivos y carpetas a la biblioteca.

Por defecto los archivos se **enlazan** en su sitio; opcionalmente se copian a la carpeta de la biblioteca. En
ningún caso se mueven, modifican ni borran los originales. Los metadatos salen de ComicInfo.xml o del EPUB y, si
faltan, del nombre del archivo y de su carpeta.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.core.jobs import NULL_CONTEXT, Cancelled, JobContext
from app.database.models import BOOK, COMIC, FORMS, fmt_num
from app.database.repositories import GroupRepo, WorkRepo
from app.formats import comicinfo, epubmeta
from app.formats.archives import ArchiveError, sniff
from app.readers.epub import BookError, inspect_epub, read_cover, verify_book
from app.services import covers
from app.utils.files import dir_size, is_image_name, is_within, list_images
from app.utils.naming import guess
from app.utils.pages import PdfPage, close_archives, open_pages, pdf_page_count, sidecar
from app.utils.text import natural_key, normalize_name, safe_filename

log = logging.getLogger(__name__)
COMIC_EXTS = {".cbz": "cbz", ".zip": "zip", ".cbr": "cbr", ".rar": "rar", ".cb7": "cb7", ".7z": "7z"}
BOOK_EXTS = {".epub": "epub", ".txt": "txt"}
EXTS = {**COMIC_EXTS, **BOOK_EXTS, ".pdf": "pdf"}
GENERIC = {"descargas", "downloads", "escritorio", "desktop", "documentos", "documents", "comics", "comic", "libros",
           "books", "ebooks", "biblioteca", "library", "nueva carpeta", "new folder", "cbz", "cbr", "epub", "pdf", "tmp"}


def format_of(path: Path) -> str | None:
    if path.is_dir():
        return "folder" if list_images(path) else None
    return "kepub" if path.name.lower().endswith(".kepub.epub") else EXTS.get(path.suffix.lower())


@dataclass
class Candidate:
    path: Path
    format: str
    media: str
    size: int = 0
    error: str | None = None
    exists_as: str | None = None        # título de la obra si ya está en la biblioteca


@dataclass
class ImportReport:
    added: list[int] = field(default_factory=list)
    duplicates: list[tuple[str, str]] = field(default_factory=list)     # (archivo, obra que ya lo tiene)
    errors: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        s = f"{len(self.added)} obra(s) añadida(s)"
        if self.duplicates:
            s += f", {len(self.duplicates)} ya estaba(n) en la biblioteca"
        if self.errors:
            s += f", {len(self.errors)} con errores"
        return s


def sha256(path: Path, ctx: JobContext = NULL_CONTEXT) -> str:
    """Huella del contenido. En carpetas de imágenes, la de sus páginas en orden."""
    h = hashlib.sha256()
    for f in (list_images(path) if path.is_dir() else [path]):
        with open(f, "rb") as fh:
            while chunk := fh.read(1 << 20):
                ctx.check()
                h.update(chunk)
    return h.hexdigest()


def pdf_looks_like_comic(path: Path) -> bool:
    """Un PDF sin apenas texto en sus primeras páginas es un cómic (o un facsímil): se lee mejor en el visor."""
    from app.utils.pages import _PDF_LOCK, _load_pdf
    with _PDF_LOCK:
        doc = _load_pdf(path)
        try:
            n = min(8, doc.pageCount())
            chars = sum(len(doc.getAllText(i).text().strip()) for i in range(n))
            return doc.pageCount() >= 2 and chars < 60 * n
        finally:
            doc.close()


class Importer:
    def __init__(self, works: WorkRepo, groups: GroupRepo, library_dir: Path):
        self.works, self.groups, self.library_dir = works, groups, Path(library_dir)

    # ------------------------------------------------------------------ exploración
    def scan(self, inputs: list[str | Path], ctx: JobContext = NULL_CONTEXT) -> list[Candidate]:
        """Libros y cómics en los archivos y carpetas indicados (recorre subcarpetas sin seguir enlaces)."""
        found: list[Path] = []
        for item in inputs:
            p = Path(item)
            if p.is_file():
                found.append(p)
                continue
            for root, dirs, files in os.walk(p):
                ctx.check()
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__MACOSX"
                           and not Path(root, d).is_junction()]
                r = Path(root)
                if any(is_image_name(f) for f in files) and sum(is_image_name(f) for f in files) >= 2:
                    found.append(r)
                found += [r / f for f in files if Path(f).suffix.lower() in EXTS and not f.startswith("._")]
                ctx.progress(0, 0, f"{len(found)} elementos encontrados")
        found = sorted(set(found), key=lambda f: natural_key(str(f)))
        out = []
        for i, p in enumerate(found, 1):
            ctx.check()
            fmt = format_of(p)
            if fmt is None:
                out.append(Candidate(p, "", COMIC, error="Formato no compatible."))
                continue
            media = BOOK if fmt in ("epub", "kepub", "txt") else COMIC
            c = Candidate(p, fmt, media, dir_size(p))
            if fmt in ("cbz", "zip", "epub", "kepub") and not zipfile.is_zipfile(p):
                c.error = "El archivo está dañado o incompleto."
            elif fmt == "pdf":
                try:
                    c.media = COMIC if pdf_looks_like_comic(p) else BOOK
                except ArchiveError as exc:
                    c.error = str(exc)
            known = self.works.file_by_path(p.resolve())
            if known:
                w = self.works.get(known.work_id)
                c.exists_as = w.title if w else None
            out.append(c)
            ctx.progress(i, len(found), p.name)
        return out

    # ------------------------------------------------------------------ importación
    def import_all(self, items: list[Candidate], copy: bool = False, collection: str | None = None,
                   ctx: JobContext = NULL_CONTEXT) -> ImportReport:
        rep = ImportReport()
        for i, c in enumerate(items):
            ctx.check()
            ctx.progress(i, len(items), c.path.name)
            try:
                wid, dup = self.import_one(c, copy=copy, ctx=ctx)
            except Cancelled:
                raise
            except (ArchiveError, BookError, OSError, ValueError) as exc:
                log.warning("No se pudo importar %s: %s", c.path, exc)
                rep.errors.append((str(c.path), str(exc)))
                continue
            if dup:
                rep.duplicates.append((str(c.path), dup))
            else:
                rep.added.append(wid)
            if collection:
                self.groups.add(self.groups.ensure("collection", collection), [wid])
        ctx.progress(len(items), len(items))
        return rep

    def import_one(self, c: Candidate, copy: bool = False, meta: dict | None = None,
                   ctx: JobContext = NULL_CONTEXT, managed: bool = False) -> tuple[int, str | None]:
        """Añade un archivo. Devuelve (id de la obra, título de la obra existente si es un duplicado exacto)."""
        path = c.path.resolve()
        known = self.works.file_by_path(path)
        if known:
            return known.work_id, self.works.get(known.work_id).title
        try:
            return self._import_new(c, path, copy, meta, ctx, managed)
        finally:
            close_archives(path)                         # el usuario puede mover o renombrar su archivo enseguida

    def _import_new(self, c: Candidate, path: Path, copy, meta, ctx, managed) -> tuple[int, str | None]:
        found, pages, cover = self.read_metadata(path, c.format, c.media)      # valida el archivo antes de nada
        sha = sha256(path, ctx)
        same = self.works.files_by_hash(sha)
        if same:
            return same[0].work_id, self.works.get(same[0].work_id).title
        found.update({k: v for k, v in (meta or {}).items() if v not in (None, "", [])})
        if copy and not is_within(path, self.library_dir):
            path = self._copy(path, c.media, found)
            managed = True
        fields = {k: found[k] for k in ("subtitle", "description", "language", "publisher", "pub_date", "isbn",
                                        "volume", "number", "direction", "people", "tags", "source_id", "source_key",
                                        "source_url", "extra") if found.get(k) not in (None, "", [])}
        form = found.get("form")
        if form not in FORMS or FORMS[form][0] != c.media:
            form = "book" if c.media == BOOK else "oneshot"
        title = found.get("title") or path.stem
        with self.works.db.tx():
            wid = self.works.create(c.media, form, title, **fields)
            self.works.add_file(wid, str(path), c.format, size=dir_size(path), mtime=path.stat().st_mtime, sha256=sha,
                                pages=pages, managed=managed)
            for kind in ("series", "saga", "arc"):
                if found.get(kind):
                    self.groups.set_for_work(wid, kind, [found[kind]])
        self.set_auto_cover(wid, cover)
        return wid, None

    def set_auto_cover(self, work_id: int, source) -> None:
        if source is None:
            return
        try:
            self.works.update(work_id, cover=covers.save(f"obra_{work_id}", source, front_half=True))
        except Exception as exc:  # noqa: BLE001 — una portada ilegible no impide añadir la obra
            log.warning("Sin portada para la obra %s: %s", work_id, exc)

    def _copy(self, path: Path, media: str, meta: dict) -> Path:
        folder = self.library_dir / ("Libros" if media == BOOK else "Cómics")
        if meta.get("series"):
            folder /= safe_filename(meta["series"], 80)
        folder.mkdir(parents=True, exist_ok=True)
        stem, ext = (path.name, "") if path.is_dir() else (path.stem, path.suffix)
        dest, n = folder / path.name, 2
        while dest.exists():
            dest = folder / f"{stem} ({n}){ext}"
            n += 1
        if path.is_dir():
            shutil.copytree(path, dest, ignore=lambda d, names: [x for x in names if not (
                is_image_name(x) or x.lower() == "comicinfo.xml")])
        else:
            shutil.copy2(path, dest)
        return dest

    # ------------------------------------------------------------------ metadatos
    def read_metadata(self, path: Path, fmt: str, media: str) -> tuple[dict, int, object]:
        """(metadatos, número de páginas, origen de la portada). Lanza un error claro si el archivo no es válido."""
        meta = guess(path, media == COMIC)
        if media == COMIC and "series" not in meta and meta["form"] != "oneshot":
            parent = path.parent.name
            if normalize_name(parent) not in GENERIC and parent and not re.match(r"^[A-Za-z]:", parent):
                meta["series"] = parent
                if re.match(r"(?i)^(vol|tomo|n[uú]mero|integral|#)", meta["title"]) or meta["title"] == path.stem:
                    meta["title"] = f"{parent} - {meta['title']}"
        if fmt in ("epub", "kepub"):
            verify_book(path)
            if epubmeta.has_drm(path):
                raise BookError("El libro está protegido con DRM: sólo se puede leer en la aplicación de la tienda "
                                "donde se compró.")
            real = epubmeta.read(path)
            if "series" in meta and "series" not in real:
                real.setdefault("volume", meta.get("volume"))
            meta = {**meta, **real}
            return meta, len(inspect_epub(path).spine), read_cover(path)
        if fmt == "txt":
            verify_book(path)
            return meta, 0, None
        if fmt == "pdf":
            if sniff(path) != "pdf":
                raise BookError("El archivo no es un PDF válido.")
            n = pdf_page_count(path)
            if n < 1:
                raise BookError("El PDF no tiene páginas.")
            return meta, n, PdfPage(str(path), 0)
        pages = open_pages(path)
        cover = pages[0]
        xml = sidecar(path)
        if xml:
            try:
                info = comicinfo.parse(xml)
                idx = info.pop("cover_index", 0)
                cover = pages[idx] if idx < len(pages) else cover
                info.pop("count", None)
                had = {k: meta.get(k) for k in ("form", "volume", "number")}
                # Number repite el tomo cuando el archivo es un tomo o un integral
                if info.get("number") is not None and "volume" not in info and (
                        info.get("form") or had["form"]) in ("volume", "integral"):
                    info["volume"] = info.pop("number")
                elif info.get("number") is not None and info.get("number") == info.get("volume") and (
                        info.get("form") or had["form"]) in ("volume", "integral"):
                    info.pop("number")
                if "form" not in info and info.get("number") is not None and had["form"] == "oneshot":
                    info["form"] = "issue"
                if "title" not in info and info.get("series"):
                    n = info.get("volume", info.get("number"))
                    info["title"] = info["series"] + (f" - {fmt_num(n)}" if n is not None else "")
                meta.update(info)
            except ArchiveError as exc:
                log.warning("%s: %s", path.name, exc)
        return meta, len(pages), cover
