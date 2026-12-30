"""Acceso uniforme a las páginas de un cómic, venga de donde venga.

Cada página es un ``Path`` (carpeta o caché de extracción), un ``ArchivePage`` (miembro de un ZIP, leído sin
extraer) o un ``PdfPage`` (página de un PDF, dibujada al pedirla). Las tres ofrecen ``name``, ``stem``,
``suffix``, ``exists()`` y ``read_bytes()``.
"""
from __future__ import annotations

import io
import os
import threading
import time
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Union

from app.formats.archives import ArchiveError, extract, open_zip, sniff
from app.utils.files import is_image_name, list_images
from app.utils.text import natural_key

PDF_LONG_SIDE = 2200          # píxeles del lado largo al dibujar una página de PDF
_LOCK = threading.Lock()
_OPEN: "OrderedDict[tuple[str, int], zipfile.ZipFile]" = OrderedDict()
_MAX_OPEN = 8
_IDLE = 3.0                   # segundos sin leer tras los que se sueltan los archivos (Windows impide mover un archivo abierto)
_last_use = 0.0
_timer: threading.Timer | None = None


def _watch() -> None:
    """Programa el cierre por inactividad. Se llama con el cerrojo tomado."""
    global _timer
    _timer = threading.Timer(_IDLE, _close_idle)
    _timer.daemon = True
    _timer.start()


def _close_idle() -> None:
    global _timer
    with _LOCK:
        _timer = None
        if time.monotonic() - _last_use < _IDLE:
            _watch()
            return
        while _OPEN:
            _OPEN.popitem()[1].close()


def _zip(path: str) -> zipfile.ZipFile:
    global _last_use
    key = (path, os.stat(path).st_mtime_ns)
    with _LOCK:
        _last_use = time.monotonic()
        if _timer is None:
            _watch()
        zf = _OPEN.get(key)
        if zf is None:
            zf = _OPEN[key] = open_zip(path)
            while len(_OPEN) > _MAX_OPEN:
                _OPEN.popitem(last=False)[1].close()
        _OPEN.move_to_end(key)
        return zf


def close_archives(path: str | Path | None = None) -> None:
    """Cierra los ZIP abiertos (todos, o sólo ``path``: Windows no deja sustituir un archivo abierto)."""
    with _LOCK:
        for k in [k for k in _OPEN if path is None or k[0] == str(path)]:
            _OPEN.pop(k).close()


class ArchivePage:
    __slots__ = ("archive", "member", "size")

    def __init__(self, archive: str, member: str, size: int = 0):
        self.archive, self.member, self.size = str(archive), member, size

    @property
    def name(self) -> str:
        return os.path.basename(self.member)

    @property
    def stem(self) -> str:
        return os.path.splitext(self.name)[0]

    @property
    def suffix(self) -> str:
        return os.path.splitext(self.member)[1]

    def exists(self) -> bool:
        return os.path.isfile(self.archive)

    def read_bytes(self) -> bytes:
        for attempt in (0, 1):
            try:
                return _zip(self.archive).read(self.member)
            except zipfile.BadZipFile as exc:
                raise ArchiveError(f"La página «{self.name}» está dañada: {exc}") from exc
            except ValueError:               # otro hilo cerró el ZIP por falta de hueco: se reabre una vez
                if attempt:
                    raise
        raise AssertionError

    def __str__(self) -> str:
        return f"{self.archive}::{self.member}"

    def __eq__(self, o) -> bool:
        return isinstance(o, ArchivePage) and (self.archive, self.member) == (o.archive, o.member)

    def __hash__(self) -> int:
        return hash((self.archive, self.member))


_PDF_LOCK = threading.Lock()          # PDFium no admite uso simultáneo desde varios hilos


def _load_pdf(path: str | Path):
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    err = doc.load(str(path))
    if err != QPdfDocument.Error.None_:
        doc.close()
        if err == QPdfDocument.Error.IncorrectPassword:
            raise ArchiveError("El PDF está protegido con contraseña.")
        if err == QPdfDocument.Error.UnsupportedSecurityScheme:
            raise ArchiveError("El PDF usa una protección (DRM) que no se puede abrir.")
        raise ArchiveError("El PDF está dañado o no se puede abrir.")
    return doc


def pdf_page_count(path: str | Path) -> int:
    with _PDF_LOCK:
        doc = _load_pdf(path)
        try:
            return doc.pageCount()
        finally:
            doc.close()


class PdfPage:
    __slots__ = ("path", "index")
    suffix = ".jpg"

    def __init__(self, path: str, index: int):
        self.path, self.index = str(path), index

    @property
    def stem(self) -> str:
        return f"{self.index + 1:04d}"

    @property
    def name(self) -> str:
        return self.stem + self.suffix

    @property
    def size(self) -> int:
        return 0                      # no se conoce sin dibujarla

    def exists(self) -> bool:
        return os.path.isfile(self.path)

    def render(self, long_side: int = PDF_LONG_SIDE):
        """QImage de la página sobre fondo blanco."""
        from PySide6.QtCore import QSize, Qt
        from PySide6.QtGui import QImage, QPainter
        with _PDF_LOCK:
            doc = _load_pdf(self.path)
            try:
                pt = doc.pagePointSize(self.index)
                if pt.isEmpty():
                    raise ArchiveError(f"La página {self.index + 1} del PDF no se puede leer.")
                k = long_side / max(pt.width(), pt.height())
                size = QSize(max(1, round(pt.width() * k)), max(1, round(pt.height() * k)))
                img = doc.render(self.index, size)
            finally:
                doc.close()
        out = QImage(size, QImage.Format_RGB32)
        out.fill(Qt.white)
        p = QPainter(out)
        p.drawImage(0, 0, img)
        p.end()
        return out

    def read_bytes(self) -> bytes:
        from PIL import Image
        from PySide6.QtGui import QImage
        im = self.render().convertToFormat(QImage.Format_RGB888)
        out = io.BytesIO()
        Image.frombuffer("RGB", (im.width(), im.height()), bytes(im.constBits()), "raw", "RGB", im.bytesPerLine(), 1).save(
            out, "JPEG", quality=93)
        return out.getvalue()

    def __str__(self) -> str:
        return f"{self.path}#page={self.index}"

    def __eq__(self, o) -> bool:
        return isinstance(o, PdfPage) and (self.path, self.index) == (o.path, o.index)

    def __hash__(self) -> int:
        return hash((self.path, self.index))


Page = Union[Path, ArchivePage, PdfPage]


def open_pages(location: str | Path) -> list[Page]:
    """Páginas en orden natural de una carpeta, ZIP/CBZ, RAR/CBR, 7Z/CB7 o PDF. Lanza ArchiveError con un
    mensaje claro si no se puede abrir o no contiene imágenes."""
    p = Path(location)
    if not p.exists():
        raise ArchiveError(f"No se encuentra el archivo: {p}")
    if p.is_dir():
        pages: list[Page] = list_images(p)
    else:
        kind = sniff(p)
        if kind == "zip":
            infos = [i for i in _zip(str(p)).infolist() if not i.is_dir() and is_image_name(i.filename)]
            infos.sort(key=lambda i: natural_key(i.filename))
            pages = [ArchivePage(str(p), i.filename, i.file_size) for i in infos]
        elif kind in ("rar", "7z"):
            root = extract(p, kind)
            files = [f for f in root.rglob("*") if f.is_file() and is_image_name(str(f.relative_to(root)))]
            pages = sorted(files, key=lambda f: natural_key(f.relative_to(root).as_posix()))
        elif kind == "pdf":
            pages = [PdfPage(str(p), i) for i in range(pdf_page_count(p))]
        else:
            raise ArchiveError("El formato del archivo no se reconoce o el archivo está dañado.")
    if not pages:
        raise ArchiveError("El archivo no contiene imágenes.")
    return pages


def apply_order(pages: list[Page], order: list[int] | None) -> list[Page]:
    """Orden personalizado: lista de índices sobre el orden natural. Si ya no encaja con el archivo se ignora."""
    if order and sorted(order) == list(range(len(pages))):
        return [pages[i] for i in order]
    return pages


def page_size(page: Page) -> int:
    if isinstance(page, Path):
        try:
            return page.stat().st_size
        except OSError:
            return 0
    return page.size


def open_image(page: Page):
    """Imagen de Pillow a partir de una página de cualquier tipo."""
    from PIL import Image
    return Image.open(page) if isinstance(page, Path) else Image.open(io.BytesIO(page.read_bytes()))


def sidecar(location: str | Path, name: str = "ComicInfo.xml") -> bytes | None:
    """Contenido de un archivo de metadatos junto a las páginas (raíz o primer nivel), o None."""
    p = Path(location)
    if p.is_dir():
        f = p / name
        return f.read_bytes() if f.is_file() and f.stat().st_size < 5_000_000 else None
    kind = sniff(p)
    if kind == "zip":
        zf = _zip(str(p))
        m = min((i for i in zf.infolist() if os.path.basename(i.filename).lower() == name.lower()),
                key=lambda i: i.filename.count("/"), default=None)
        return zf.read(m) if m and m.file_size < 5_000_000 else None
    if kind in ("rar", "7z"):
        f = min((f for f in extract(p, kind).rglob("*") if f.name.lower() == name.lower()),
                key=lambda f: len(f.parts), default=None)
        return f.read_bytes() if f and f.stat().st_size < 5_000_000 else None
    return None
