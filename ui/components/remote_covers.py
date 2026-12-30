"""Caché en disco de portadas remotas (resultados de fuentes online)."""
from __future__ import annotations

import hashlib
import io
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, Signal

from app.core import paths

log = logging.getLogger(__name__)


def cover_cache_dir() -> Path:
    d = Path(paths.CACHE_DIR) / "portadas_online"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cached_path(source_id: str, key: str) -> Path:
    h = hashlib.sha1(f"{source_id}:{key}".encode()).hexdigest()[:20]
    return cover_cache_dir() / f"{h}.jpg"


class RemoteCovers(QObject):
    """Descarga portadas en segundo plano (máx. 4 a la vez) y avisa con `ready(objeto, ruta)`."""
    ready = Signal(object, str)

    def __init__(self, registry):
        super().__init__()
        self.registry = registry
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="portadas")
        self._pending: set[str] = set()
        self._lock = threading.Lock()

    def request(self, smanga, token=None) -> str | None:
        """Devuelve la ruta si ya está en caché; si no, la pide y emitirá `ready(token, ruta)`."""
        dest = cached_path(smanga.source_id, smanga.key)
        if dest.exists():
            return str(dest)
        if not smanga.cover:
            return None
        if Path(str(smanga.cover)).exists():
            return str(smanga.cover)
        with self._lock:
            if str(dest) in self._pending:
                return None
            self._pending.add(str(dest))
        self.pool.submit(self._fetch, smanga, dest, token)
        return None

    def _fetch(self, smanga, dest: Path, token):
        try:
            src = self.registry.get(smanga.source_id)
            if src is None:
                return
            data = src.fetch_cover(smanga)
            if not data:
                return
            im = Image.open(io.BytesIO(data))
            im.draft("RGB", (640, 920))
            im = ImageOps.exif_transpose(im).convert("RGB")
            ImageOps.fit(im, (336, 480), Image.Resampling.LANCZOS, centering=(0.5, 0.35)).save(
                dest.with_suffix(".tmp"), "JPEG", quality=85)
            dest.with_suffix(".tmp").replace(dest)
            self.ready.emit(token if token is not None else smanga, str(dest))
        except Exception as exc:  # noqa: BLE001 — una portada que falla no es un error grave
            log.debug("Portada no disponible (%s): %s", smanga.title, exc)
        finally:
            with self._lock:
                self._pending.discard(str(dest))

    def shutdown(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
