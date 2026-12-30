"""Operaciones de la biblioteca: portadas, metadatos en los archivos, páginas y estado de los archivos."""
from __future__ import annotations

import logging
import shutil
import time
from collections import defaultdict
from pathlib import Path

from app.core import paths
from app.database.models import COMIC_FORMATS, GROUP_PLURALS, STATUS_NAMES, Group, Work, WorkFile
from app.database.repositories import GroupRepo, WorkRepo
from app.formats import comicinfo, epubmeta
from app.formats.archives import ArchiveError, sniff
from app.readers.epub import BookError, read_cover
from app.services import covers
from app.utils.files import is_within, safe_rmtree
from app.utils.pages import PdfPage, apply_order, close_archives, open_pages, sidecar
from app.utils.text import sort_title

log = logging.getLogger(__name__)

# Formas de organizar la biblioteca: clave -> nombre
ORGANIZE = {"series": "Serie", "author": "Autor", "collection": "Colección", "publisher": "Editorial", "saga": "Saga",
            "arc": "Arco argumental", "year": "Año", "status": "Estado", "form": "Tipo", "language": "Idioma"}
SORTS = {"title": "Título", "added": "Añadidos recientemente", "opened": "Leídos recientemente", "author": "Autor",
         "number": "Serie y número", "date": "Fecha de publicación"}


def facet(w: Work, by: str) -> list[str]:
    if by in GROUP_PLURALS:
        return [n for _i, k, n in w.groups if k == by]
    if by == "author":
        return w.by_role("author", "writer") or w.by_role("artist")
    v = {"publisher": w.publisher, "year": w.year, "status": STATUS_NAMES[w.status], "form": w.form_name,
         "language": w.language}[by]
    return [v] if v else []


def organize(works: list[Work], by: str) -> dict[str, list[Work]]:
    """Obras agrupadas por ``by``; las que no tienen ese dato van a la clave vacía."""
    out: dict[str, list[Work]] = defaultdict(list)
    for w in works:
        for k in facet(w, by) or [""]:
            out[k].append(w)
    return dict(sorted(out.items(), key=lambda kv: (kv[0] == "", sort_title(kv[0]))))


def sort_works(works: list[Work], key: str) -> list[Work]:
    fn = {"title": lambda w: w.sort_title,
          "added": lambda w: -w.added_at,
          "opened": lambda w: -(w.opened_at or 0),
          "author": lambda w: (not w.authors, sort_title(w.authors), w.sort_title),
          "number": lambda w: (sort_title(w.group("series") or w.group("saga") or w.title), w.order_key),
          "date": lambda w: (w.pub_date is None, w.pub_date or "", w.sort_title)}[key]
    return sorted(works, key=fn)


class LibraryService:
    def __init__(self, works: WorkRepo, groups: GroupRepo, library_dir: Path):
        self.works, self.groups, self.library_dir = works, groups, Path(library_dir)

    # ------------------------------------------------------------------ páginas
    def pages(self, f: WorkFile) -> list:
        """Páginas del archivo en el orden elegido por el usuario (o el natural)."""
        pages = open_pages(f.path)
        if len(pages) != f.pages:
            self.works.update_file(f.id, pages=len(pages))
        return apply_order(pages, f.page_order)

    # ------------------------------------------------------------------ portadas
    def set_cover(self, work_id: int, source, crop=None) -> None:
        self.works.update(work_id, cover=covers.save(f"obra_{work_id}", source, crop), cover_custom=True)

    def extract_cover(self, w: Work) -> object:
        """Origen de la portada del propio archivo (bytes o página)."""
        for f in w.files:
            if not f.exists:
                continue
            if f.format in ("epub", "kepub"):
                data = read_cover(f.path)
                if data:
                    return data
            elif f.format == "pdf":
                return PdfPage(f.path, 0)
            elif f.format in COMIC_FORMATS:
                return self.pages(f)[0]
        raise ArchiveError("Ningún archivo de esta obra contiene una portada.")

    def reset_cover(self, w: Work) -> None:
        self.works.update(w.id, cover=covers.save(f"obra_{w.id}", self.extract_cover(w), front_half=True),
                          cover_custom=False)

    def set_group_cover(self, group_id: int, source, crop=None) -> None:
        self.groups.update(group_id, cover=covers.save(f"grupo_{group_id}", source, crop), cover_custom=True)

    def reset_group_cover(self, group_id: int) -> None:
        covers.remove(f"grupo_{group_id}")
        self.groups.update(group_id, cover=None, cover_custom=False)

    def group_cover(self, g: Group) -> str | None:
        """Portada propia de la agrupación o, si no tiene, la de su primera obra."""
        if g.cover and Path(g.cover).exists():
            return g.cover
        return next((w.cover for w in self.works.in_group(g.id) if w.cover), None)

    # ------------------------------------------------------------------ metadatos dentro del archivo
    @staticmethod
    def can_embed(f: WorkFile) -> bool:
        return f.exists and f.format in ("cbz", "zip", "epub") and sniff(f.path) == "zip"

    def embed_metadata(self, w: Work, f: WorkFile, backup: bool = True) -> Path | None:
        """Escribe los metadatos de la ficha en el archivo (ComicInfo.xml u OPF). Sólo a petición del usuario.
        Devuelve la copia de seguridad del original, si se pidió."""
        if not self.can_embed(f):
            raise ArchiveError("Este formato no admite guardar metadatos dentro del archivo. Conviértelo antes a CBZ.")
        path, copy = Path(f.path), None
        if backup:
            copy = paths.HOME / "originales" / f"{int(time.time())}_{path.name}"
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
        if f.format == "epub":
            close_archives(path)
            tmp = path.with_name(path.name + ".nuevo")
            cover = Path(w.cover).read_bytes() if w.cover_custom and w.cover and Path(w.cover).exists() else None
            try:
                epubmeta.write(path, tmp, book_changes(w), cover)
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
        else:
            comicinfo.write_into_cbz(path, comicinfo.fields_from_work(w, f.pages))
        self.rescan_file(f)
        return copy

    def reload_metadata(self, w: Work) -> dict:
        """Metadatos que contiene ahora el archivo (para mostrarlos o recuperarlos)."""
        f = w.main_file
        if not f or not f.exists:
            raise ArchiveError("No se encuentra el archivo.")
        if f.format in ("epub", "kepub"):
            return epubmeta.read(f.path)
        if f.format in COMIC_FORMATS:
            xml = sidecar(f.path)
            if xml:
                return comicinfo.parse(xml)
        raise ArchiveError("El archivo no contiene metadatos.")

    def rescan_file(self, f: WorkFile) -> None:
        from app.services.importer import sha256
        p = Path(f.path)
        st = p.stat()
        self.works.update_file(f.id, size=st.st_size, mtime=st.st_mtime, sha256=sha256(p))

    # ------------------------------------------------------------------ archivos
    def missing(self) -> list[tuple[Work, WorkFile]]:
        return [(w, f) for w in self.works.all() for f in w.files if not f.exists]

    def relocate(self, f: WorkFile, new_path: str | Path) -> None:
        """Vuelve a enlazar un archivo que el usuario movió de sitio."""
        p = Path(new_path).resolve()
        other = self.works.file_by_path(p)
        if other and other.id != f.id:
            raise ValueError("Ese archivo ya pertenece a otra obra de la biblioteca.")
        self.works.update_file(f.id, path=str(p))
        self.rescan_file(self.works.file(f.id))

    def remove(self, work_ids: list[int], delete_managed: bool = False) -> int:
        """Quita obras de la biblioteca. Los archivos enlazados nunca se borran; las copias gestionadas por la
        aplicación sólo si se pide expresamente. Devuelve cuántos archivos se borraron."""
        n = 0
        for w in self.works.many(work_ids):
            self.works.delete(w.id)
            covers.remove(f"obra_{w.id}")
            for f in w.files:
                p = Path(f.path)
                if delete_managed and f.managed and p.exists() and is_within(p, self.library_dir):
                    close_archives(p)
                    if p.is_dir():
                        safe_rmtree(p, self.library_dir)
                    else:
                        p.unlink()
                    n += 1
        return n


def book_changes(w: Work) -> dict:
    return {"title": w.title, "description": w.description, "language": w.language, "publisher": w.publisher,
            "pub_date": w.pub_date, "isbn": w.isbn, "people": w.people, "tags": w.tags,
            "series": w.group("series") or w.group("saga"), "volume": w.volume}


__all__ = ["LibraryService", "ORGANIZE", "SORTS", "organize", "sort_works", "facet", "book_changes", "BookError"]
