"""Punto de unión: abre la base de datos y crea repositorios, servicios y fuentes."""
from __future__ import annotations

import logging
import shutil
import sqlite3
import time
from pathlib import Path

from app.core import paths
from app.core.tasks import TaskManager
from app.database.db import Database
from app.database.repositories import (DownloadRepo, GroupRepo, OutputRepo, ProfileRepo, ReadingRepo, SettingsRepo,
                                       SourceStateRepo, TaskRepo, WorkRepo)
from app.formats.archives import trim_cache
from app.services.downloads import DownloadManager
from app.services.exporter import ExportService
from app.services.importer import Importer
from app.services.library import LibraryService
from app.services.discovery import Discovery
from app.services.links import LinkChecker
from app.sources.local import LocalLibrary
from app.sources.registry import SourceRegistry
from app.utils.pages import close_archives

log = logging.getLogger(__name__)
DEFAULTS = {
    "theme": "dark", "library_view": "grid", "library_sort": "title", "library_by": "series", "import_copy": False,
    "library_dir": "", "export_dir": "", "max_workers": 2, "max_downloads": 2, "image_workers": 3,
    "net_timeout": 25, "net_retries": 2, "max_download_mb": 2048, "explore_view": "list", "cache_mb": 4096, "trusted_plugins": [],
    # Lector de cómics
    "comic_mode": "single", "comic_fit": "screen", "comic_cover_alone": True, "comic_thumbs": False,
    # Lector de libros
    "book_font": "Georgia", "book_size": 13, "book_line": 150, "book_margin": 48, "book_width": 760, "book_theme": "auto",
}


class AppContext:
    def __init__(self, db_path: Path | None = None):
        paths.ensure_dirs()
        self.db = Database(db_path or paths.DB_PATH)
        self.settings = SettingsRepo(self.db, DEFAULTS)
        self.works, self.groups = WorkRepo(self.db), GroupRepo(self.db)
        self.reading, self.outputs = ReadingRepo(self.db), OutputRepo(self.db)
        self.source_state, self.profiles = SourceStateRepo(self.db), ProfileRepo(self.db)
        self.downloads_repo, self.task_repo = DownloadRepo(self.db), TaskRepo(self.db)
        self.library_dir = Path(self.settings.get("library_dir") or paths.LIBRARY_DIR)
        self.tasks = TaskManager(self.task_repo, self.settings.get("max_workers"), self.settings.get("max_downloads"))
        self.library = LibraryService(self.works, self.groups, self.library_dir)
        self.importer = Importer(self.works, self.groups, self.library_dir)
        self.exporter = ExportService(self.library, self.outputs, self.profiles,
                                      lambda: int(self.settings.get("image_workers")))
        self.registry = SourceRegistry(self.source_state, self.settings)
        self.registry.load_builtin()
        self.registry.register(LocalLibrary(self.works))
        self.registry.load_plugins(paths.USER_PLUGINS_DIR)
        self.registry.load_user_sources()
        self.apply_network()
        self.downloads = DownloadManager(self.downloads_repo, self.registry, self.importer, self.tasks)
        self.links = LinkChecker()
        self.discovery = Discovery(self.db, self.registry, self.source_state)

    def apply_network(self) -> None:
        self.registry.set_network(self.settings.get("net_timeout"), self.settings.get("net_retries"), self.settings.get("max_download_mb"))

    def set_library_dir(self, folder: str | Path) -> None:
        """Cambia dónde se guardan los archivos nuevos. Los que ya existen se quedan donde están."""
        p = Path(folder)
        p.mkdir(parents=True, exist_ok=True)
        self.settings.set("library_dir", str(p))
        self.library_dir = self.library.library_dir = self.importer.library_dir = p

    def clean_temp(self) -> None:
        """Restos de ejecuciones anteriores: exportaciones a medias y extracciones antiguas de la caché."""
        try:
            for d in paths.TEMP_DIR.glob("exportar_*"):
                shutil.rmtree(d, ignore_errors=True)
            for d in paths.EXTRACT_DIR.glob(".tmp_*"):
                shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink(missing_ok=True)
            parts = paths.TEMP_DIR / "descargas"
            for f in parts.glob("*.part") if parts.is_dir() else ():
                if time.time() - f.stat().st_mtime > 14 * 86400:
                    f.unlink(missing_ok=True)
            trim_cache(int(self.settings.get("cache_mb")) * 1024**2)
        except sqlite3.Error:
            log.debug("La aplicación se cerró antes de terminar la limpieza")
        except OSError:
            log.exception("No se pudo limpiar la carpeta temporal")

    def close(self) -> None:
        self.tasks.cancel_all()
        self.tasks.pool.waitForDone(5000)
        self.tasks.download_pool.waitForDone(5000)
        for s in self.registry.all():
            s.close()
        self.discovery.close()
        close_archives()
        self.db.close()
