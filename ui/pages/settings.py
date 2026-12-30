"""Configuración: aspecto, biblioteca, rendimiento, red, compatibilidad y datos."""
from __future__ import annotations

import html
import shutil
import sys
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget

from app.core import paths
from app.formats.archives import support_status
from app.sources.base import KINDS
from app.sources.registry import STATUS_NAMES
from app.utils.files import dir_size, human_size
from ui.components.bg import run_bg
from ui.components.widgets import Card, PageHeader, button, clear_layout, confirm, error, info, label, open_folder
from ui.styles.manager import apply_theme, current_theme
from ui.styles.theme import PAGE_MARGINS


class SettingsPage(QScrollArea):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        self.setWidgetResizable(True)
        w = QWidget()
        self.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(*PAGE_MARGINS)
        lay.setSpacing(14)
        lay.addWidget(PageHeader("Configuración"))

        f = self._card(lay, "Aspecto")
        self.theme = QComboBox()
        self.theme.addItem("Oscuro", "dark")
        self.theme.addItem("Claro", "light")
        self.theme.activated.connect(lambda _i: (ui.set("theme", self.theme.currentData()), apply_theme(self.theme.currentData())))
        f.addRow("Tema", self.theme)

        f = self._card(lay, "Biblioteca", "Aquí se guardan las descargas y las copias que pidas al importar. Cambiarla no mueve lo que ya tienes.")
        self.library = QLineEdit(str(self.ctx.library_dir))
        self.library.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(self.library, 1)
        row.addWidget(button("Cambiar…", "folder", None, self._library))
        row.addWidget(button("Abrir", "external", "Ghost", self._open_library))
        f.addRow("Carpeta", row)
        self.missing = label("", "Muted", wrap=True)
        row = QHBoxLayout()
        row.addWidget(self.missing, 1)
        row.addWidget(button("Buscar archivos perdidos en una carpeta…", "search", None, self._relink))
        f.addRow("Enlaces", row)

        f = self._card(lay, "Rendimiento y red")
        self._spin(f, "Tareas simultáneas", "max_workers", 1, 6, "", lambda v: ui.tasks.set_max_workers(v))
        self._spin(f, "Descargas simultáneas", "max_downloads", 1, 4, "", lambda v: ui.tasks.set_max_downloads(v))
        self._spin(f, "Hilos para imágenes", "image_workers", 1, 12)
        self._spin(f, "Tiempo de espera", "net_timeout", 5, 120, " s", lambda _v: self.ctx.apply_network())
        self._spin(f, "Reintentos", "net_retries", 0, 5, "", lambda _v: self.ctx.apply_network())
        self._spin(f, "Caché de extracción", "cache_mb", 256, 50000, " MB")

        self._spin(f, "Tamaño máximo por descarga", "max_download_mb", 0, 20000, " MB", lambda _v: self.ctx.apply_network(), "Sin límite")

        self.src_card = Card()
        self.src_card.lay.addWidget(label("Fuentes de búsqueda", "H2"))
        self.src_card.lay.addWidget(label("Las que consulta el Buscador global. En Fuentes tienes el detalle de cada una y las que se han descubierto.", "Muted", wrap=True))
        self.src_grid = QGridLayout()
        self.src_grid.setHorizontalSpacing(16)
        self.src_card.lay.addLayout(self.src_grid)
        row = QHBoxLayout()
        row.addWidget(button("Ver todas las fuentes", "globe", None, lambda: ui.navigate.emit("sources:installed")))
        row.addStretch()
        self.src_card.lay.addLayout(row)
        lay.addWidget(self.src_card)
        ui.sourcesChanged.connect(lambda: self._sources() if self.isVisible() else None)

        f = self._card(lay, "Compatibilidad")
        tools = support_status()
        f.addRow("CBZ, ZIP, EPUB, PDF, TXT", label("Incluidos"))
        for k, n in (("rar", "CBR y RAR"), ("7z", "CB7 y 7Z")):
            f.addRow(n, label(f"Se abren con {html.escape(Path(tools[k]).name if tools[k] else '')}" if tools[k] else
                              "Falta una herramienta. Instala 7-Zip (gratuito, 7-zip.org) y reinicia la aplicación.",
                              None if tools[k] else "WarnText", wrap=True))
        f.addRow(label("Los archivos con DRM no se pueden abrir.", "Faint"))

        f = self._card(lay, "Datos", "Todo se guarda en tu equipo. La aplicación no envía estadísticas ni necesita cuenta.")
        self.where = QLineEdit(str(paths.HOME))
        self.where.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(self.where, 1)
        row.addWidget(button("Abrir", "external", "Ghost", lambda: open_folder(paths.HOME)))
        f.addRow("Carpeta de datos", row)
        self.cache = label("Calculando…", "Muted")
        row = QHBoxLayout()
        row.addWidget(self.cache, 1)
        row.addWidget(button("Vaciar la caché", "trash", None, self._clear_cache))
        f.addRow("Caché", row)
        row = QHBoxLayout()
        row.addWidget(button("Guardar copia de la base de datos…", "backup", None, self._backup))
        row.addWidget(button("Ver registros", "file", "Ghost", lambda: open_folder(paths.LOGS_DIR)))
        row.addStretch()
        f.addRow("Mantenimiento", row)

        f = self._card(lay, "Acerca de")
        import PySide6
        f.addRow("Versión", label(f"{paths.DISPLAY_NAME} {paths.APP_VERSION}"))
        f.addRow("Entorno", label(f"Python {sys.version.split()[0]} · PySide6 {PySide6.__version__} · base de datos v"
                                  f"{self.ctx.db.scalar('PRAGMA user_version')}", "Muted"))
        f.addRow("Componentes", label("Qt/PySide6 (LGPL), Pillow (MIT-CMU), OpenCV (Apache 2.0), NumPy (BSD), httpx (BSD) y PyYAML (MIT)", "Muted", wrap=True))
        lay.addStretch()

    @staticmethod
    def _card(lay, title: str, text: str = "") -> QFormLayout:
        c = Card()
        c.lay.addWidget(label(title, "H2"))
        if text:
            c.lay.addWidget(label(text, "Muted", wrap=True))
        f = QFormLayout()
        f.setVerticalSpacing(10)
        f.setHorizontalSpacing(20)
        c.lay.addLayout(f)
        lay.addWidget(c)
        return f

    def _sources(self):
        """Interruptor, estado y configuración de cada fuente."""
        clear_layout(self.src_grid)
        reg = self.ctx.registry
        for i, s in enumerate(sorted(reg.all(), key=lambda s: (list(KINDS).index(reg.kind_of(s.id)), s.name.casefold()))):
            on = QCheckBox(s.name.replace("&", "&&"))
            on.setChecked(reg.is_enabled(s.id))
            on.clicked.connect(lambda v, sid=s.id: (reg.set_enabled(sid, v), self.ui.sourcesChanged.emit()))
            st = reg.status(s.id)
            self.src_grid.addWidget(on, i, 0)
            self.src_grid.addWidget(label(KINDS[reg.kind_of(s.id)], "Faint"), i, 1)
            self.src_grid.addWidget(label(STATUS_NAMES[st], "WarnText" if st in ("needs_config", "error", "connection", "blocked", "rate_limited") else "Muted"), i, 2)
            if s.config_fields:
                self.src_grid.addWidget(button("Configurar…", "settings", "Ghost", lambda _c=False, s=s: self._configure(s)), i, 3)
        self.src_grid.setColumnStretch(2, 1)

    def _configure(self, s):
        from ui.dialogs.source_dialogs import ConfigDialog
        if ConfigDialog(self.ui, s, self).exec():
            self.ui.sourcesChanged.emit()

    def _spin(self, f, name, key, lo, hi, suffix="", apply=None, zero=""):
        s = QSpinBox()
        s.setSpecialValueText(zero)
        s.setRange(lo, hi)
        s.setSuffix(suffix)
        s.setValue(int(self.ui.get(key)))
        s.setMaximumWidth(140)
        s.setKeyboardTracking(False)
        s.valueChanged.connect(lambda v: (self.ui.set(key, v), apply(v) if apply else None))
        f.addRow(name, s)

    def on_show(self):
        self._sources()
        self.theme.setCurrentIndex(self.theme.findData(current_theme()))
        n = len(self.ctx.library.missing())
        self.missing.setText(f"{n} archivo(s) no se encuentran donde estaban." if n else "Todos los archivos están en su sitio.")
        run_bg(lambda: dir_size(paths.CACHE_DIR), lambda v: self.cache.setText(human_size(v)), self.cache.setText)

    # ------------------------------------------------------------------ acciones
    def _library(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de la biblioteca", self.library.text())
        if d:
            try:
                self.ctx.set_library_dir(d)
            except OSError as exc:
                error(self, "No se puede usar esa carpeta", str(exc))
                return
            self.library.setText(str(self.ctx.library_dir))

    def _open_library(self):
        self.ctx.library_dir.mkdir(parents=True, exist_ok=True)
        open_folder(self.ctx.library_dir)

    def _relink(self):
        d = QFileDialog.getExistingDirectory(self, "¿En qué carpeta están ahora?")
        if d:
            n, left = self.relink(Path(d))
            self.ui.libraryChanged.emit()
            self.on_show()
            info(self, "Búsqueda terminada", f"{n} archivo(s) recuperado(s). {left} sin encontrar.")

    def relink(self, folder: Path) -> tuple[int, int]:
        """Enlaza de nuevo los archivos perdidos que aparezcan en ``folder`` con el mismo nombre y tamaño."""
        lost = [(w, f) for w, f in self.ctx.library.missing() if f.format != "folder"]
        names = {f.name.casefold() for _w, f in lost}
        found: dict[tuple[str, int], Path] = {}
        for p in folder.rglob("*"):
            if p.name.casefold() in names and p.is_file():
                found[(p.name.casefold(), p.stat().st_size)] = p
        n = 0
        for _w, f in lost:
            p = found.get((f.name.casefold(), f.size))
            if p:
                try:
                    self.ctx.library.relocate(f, p)
                    n += 1
                except ValueError:
                    pass
        return n, len(lost) - n

    def _clear_cache(self):
        if self.ui.tasks.active() or self.ui.window.readers:
            info(self, "Ahora no", "Espera a que terminen las tareas y cierra los lectores antes de vaciar la caché.")
            return
        if confirm(self, "Vaciar la caché", "Se borran miniaturas, portadas de internet y páginas extraídas. Se vuelven a crear cuando hacen "
                   "falta. Tus libros, portadas y progreso no se tocan.", "Vaciar"):
            from app.utils.pages import close_archives
            close_archives()
            for p in paths.CACHE_DIR.iterdir():
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            paths.ensure_dirs()
            self.ui.libraryChanged.emit()
            self.on_show()

    def _backup(self):
        import time
        p, _f = QFileDialog.getSaveFileName(self, "Guardar copia", f"biblioteca-{time.strftime('%Y-%m-%d')}.db", "Base de datos (*.db)")
        if p:
            try:
                self.backup(Path(p))
            except Exception as exc:  # noqa: BLE001
                error(self, "No se pudo guardar", str(exc))
                return
            info(self, "Copia guardada", f"{p}\n\nContiene fichas, agrupaciones, progreso y marcadores; no los archivos de los libros.")

    def backup(self, dest: Path) -> None:
        if dest.resolve() == Path(self.ctx.db.path).resolve():
            raise ValueError("Elige un archivo distinto de la base de datos en uso.")
        dest.unlink(missing_ok=True)
        self.ctx.db.conn.execute("VACUUM INTO ?", (str(dest),))      # no puede ir dentro de una transacción
