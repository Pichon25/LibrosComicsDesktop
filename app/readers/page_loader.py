"""Carga de páginas en segundo plano con caché acotada, para cualquier tipo de página (archivo, ZIP o PDF)."""
from __future__ import annotations

import logging
from collections import OrderedDict

from PIL import ImageOps
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage

from app.utils.pages import PdfPage, open_image

log = logging.getLogger(__name__)
MAX_DIM = 4096            # las páginas gigantes se reducen al decodificar


def read_image(page, max_dim: int = MAX_DIM) -> QImage:
    """Imagen de la página, o una imagen nula si está dañada.

    Se decodifica con Pillow y no con ``QImageReader`` + ``QBuffer``: Qt lee ese búfer a través de Python mientras
    retiene el cerrojo de sus formatos de imagen, y si la interfaz carga una portada a la vez se bloquean los dos hilos.
    """
    try:
        if isinstance(page, PdfPage):
            return page.render(min(max_dim, 2200))
        with open_image(page) as im:
            if max(im.size) > max_dim:
                im.draft("RGB", (max_dim, max_dim))      # en JPEG reduce ya al decodificar
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if "transparency" in im.info or im.mode in ("LA", "PA") else "RGB")
            im.thumbnail((max_dim, max_dim))
            fmt, n = {"RGB": (QImage.Format_RGB888, 3), "RGBA": (QImage.Format_RGBA8888, 4), "L": (QImage.Format_Grayscale8, 1)}[im.mode]
            return QImage(im.tobytes(), im.width, im.height, im.width * n, fmt).copy()
    except Exception as exc:  # noqa: BLE001 — una página dañada no impide leer las demás
        log.warning("Página ilegible %s: %s", page, exc)
        return QImage()


def page_dimensions(pages: list) -> list[tuple[int, int]]:
    """(ancho, alto) de cada página; (0, 0) si no se puede saber."""
    if pages and isinstance(pages[0], PdfPage):
        from app.utils.pages import _PDF_LOCK, _load_pdf
        with _PDF_LOCK:
            doc = _load_pdf(pages[0].path)
            try:
                return [(round(s.width()), round(s.height())) for p in pages for s in [doc.pagePointSize(p.index)]]
            finally:
                doc.close()
    out = []
    for p in pages:
        try:
            with open_image(p) as im:
                turned = im.getexif().get(274, 1) in (5, 6, 7, 8)
                out.append((im.height, im.width) if turned else im.size)
        except Exception:  # noqa: BLE001
            out.append((0, 0))
    return out


class _Signals(QObject):
    done = Signal(int, int, QImage)


class _Job(QRunnable):
    def __init__(self, gen, index, page, max_dim, signals):
        super().__init__()
        self.args, self.signals = (gen, index, page, max_dim), signals

    def run(self):
        gen, index, page, max_dim = self.args
        img = read_image(page, max_dim)
        try:
            self.signals.done.emit(gen, index, img)
        except RuntimeError:                              # el lector se cerró mientras cargaba
            pass


class PageLoader(QObject):
    loaded = Signal(int, QImage)

    def __init__(self, cache_size: int = 10, threads: int = 2, max_dim: int = MAX_DIM):
        super().__init__()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(threads)
        self.cache: OrderedDict[int, QImage] = OrderedDict()
        self.cache_size, self.max_dim = cache_size, max_dim
        self.pending: set[int] = set()
        self.pages: list = []
        self.gen = 0
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)

    def set_pages(self, pages: list) -> None:
        self.gen += 1
        self.pages = list(pages)
        self.cache.clear()
        self.pending.clear()
        self.pool.clear()

    def get(self, i: int) -> QImage | None:
        img = self.cache.get(i)
        if img is not None:
            self.cache.move_to_end(i)
        return img

    def request(self, i: int) -> None:
        if 0 <= i < len(self.pages) and i not in self.cache and i not in self.pending:
            self.pending.add(i)
            self.pool.start(_Job(self.gen, i, self.pages[i], self.max_dim, self._signals))

    def _on_done(self, gen: int, i: int, img: QImage):
        if gen != self.gen:
            return
        self.pending.discard(i)
        self.cache[i] = img
        while len(self.cache) > self.cache_size:
            self.cache.popitem(last=False)
        self.loaded.emit(i, img)

    def close(self) -> None:
        self.set_pages([])
        self.pool.waitForDone(3000)
