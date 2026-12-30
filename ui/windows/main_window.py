"""Ventana principal: barra lateral de secciones, barra superior (búsqueda e importación) y panel de ficha."""
from __future__ import annotations

import logging

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QMainWindow, QMenu, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from app.core.paths import DISPLAY_NAME
from ui.app_icon import app_icon, draw_icon
from ui.components.icons import icon
from ui.components.widgets import SearchEdit, button, error, label, tool
from ui.components.work_panel import WorkPanel
from ui.styles.manager import apply_theme, current_theme, theme_signals

log = logging.getLogger(__name__)
SECTIONS = [("home", "Inicio", "home"), ("library", "Mi biblioteca", "library"), ("explore", "Buscador global", "explore"),
            ("sources", "Fuentes", "globe"), ("collections", "Colecciones", "collections"), ("downloads", "Descargas", "download"),
            ("readers", "Lectores", "reader"), ("optimizer", "Optimizador", "optimize"), ("exports", "Exportaciones", "export"),
            ("settings", "Configuración", "settings")]
WITH_PANEL = ("home", "library", "collections")


def _page(key: str, ui) -> QWidget:
    from ui.pages.collections import CollectionsPage
    from ui.pages.downloads import DownloadsPage
    from ui.pages.explore import ExplorePage
    from ui.pages.exports import ExportsPage
    from ui.pages.home import HomePage
    from ui.pages.library import LibraryPage
    from ui.pages.optimizer import OptimizerPage
    from ui.pages.readers import ReadersPage
    from ui.pages.settings import SettingsPage
    from ui.pages.sources import SourcesPage
    return {"home": HomePage, "library": LibraryPage, "explore": ExplorePage, "sources": SourcesPage,
            "collections": CollectionsPage, "downloads": DownloadsPage, "readers": ReadersPage, "optimizer": OptimizerPage,
            "exports": ExportsPage, "settings": SettingsPage}[key](ui)


class MainWindow(QMainWindow):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        ui.window = self
        self.setWindowTitle(DISPLAY_NAME)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1040, 660)
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, screen.width() - 60), min(900, screen.height() - 60))
        self.setAcceptDrops(True)
        self.readers: list[QWidget] = []

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._rail())
        mid = QVBoxLayout()
        mid.setSpacing(0)
        mid.addWidget(self._topbar())
        self.stack = QStackedWidget()
        self.stack.setObjectName("Page")
        mid.addWidget(self.stack, 1)
        root.addLayout(mid, 1)
        self.panel = WorkPanel(ui)
        root.addWidget(self.panel)
        self.pages = {k: _page(k, ui) for k, _n, _i in SECTIONS}
        for p in self.pages.values():
            self.stack.addWidget(p)

        self.toast = QLabel(central)
        self.toast.setObjectName("Toast")
        self.toast.setWordWrap(True)
        self.toast.hide()
        self._toast_timer = QTimer(self, singleShot=True, interval=4200)
        self._toast_timer.timeout.connect(self.toast.hide)

        ui.toast.connect(self.show_toast)
        ui.navigate.connect(self.show_page)
        ui.showWork.connect(self.show_work)
        ui.readWork.connect(self.read_work)
        ui.searchLibrary.connect(lambda _t: self.show_page("library"))
        ui.showGroup.connect(lambda g: (self.show_page("collections"), self.pages["collections"].open_group(g)))
        ui.exportWorks.connect(lambda ids: (self.show_page("exports"), self.pages["exports"].set_works(ids)))
        ui.optimizeWorks.connect(lambda ids: (self.show_page("optimizer"), self.pages["optimizer"].set_works(ids)))
        ui.tasks.taskAdded.connect(lambda _t: self._badges())
        ui.tasks.taskFinished.connect(lambda _t: self._badges())
        theme_signals.changed.connect(lambda _n: self._retheme())
        for i, (key, _n, _i) in enumerate(SECTIONS):
            QShortcut(QKeySequence(f"Ctrl+{(i + 1) % 10}"), self, lambda k=key: self.show_page(k))
        QShortcut(QKeySequence.Find, self, lambda: (self.search.edit.setFocus(), self.search.edit.selectAll()))
        QShortcut(QKeySequence("Ctrl+I"), self, self.import_dialog)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.panel.hide_panel)
        QShortcut(QKeySequence("F5"), self, ui.libraryChanged.emit)
        self._retheme()
        self.show_page("home")
        QTimer.singleShot(1500, self, self.ctx.clean_temp)

    # ------------------------------------------------------------------ armazón
    def _rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("Rail")
        rail.setAttribute(Qt.WA_StyledBackground, True)
        rail.setFixedWidth(98)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(0, 12, 0, 8)
        lay.setSpacing(0)
        logo = QLabel()
        pm = draw_icon(88)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        logo.setToolTip(DISPLAY_NAME)
        lay.addWidget(logo, 0, Qt.AlignHCenter)
        lay.addSpacing(8)
        self.nav: dict[str, QToolButton] = {}
        group = QButtonGroup(self)
        for i, (key, name, ic) in enumerate(SECTIONS):
            if key == "settings":
                lay.addStretch()
            b = QToolButton()
            b.setObjectName("RailButton")
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setText(name)
            b.setProperty("icono", ic)
            b.setIconSize(QSize(21, 21))
            b.setCheckable(True)
            b.setFixedSize(98, 56)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{name} (Ctrl+{(i + 1) % 10})")
            b.clicked.connect(lambda _c=False, k=key: self.show_page(k))
            group.addButton(b)
            self.nav[key] = b
            lay.addWidget(b)
        self.badge = QLabel(self.nav["downloads"])
        self.badge.setObjectName("RailBadge")
        self.badge.move(58, 4)
        self.badge.hide()
        return rail

    def _topbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(24, 10, 18, 10)
        lay.setSpacing(10)
        self.search = SearchEdit("Buscar en mi biblioteca: título, autor, serie, editorial…  (Ctrl+F)")
        self.search.setMaximumWidth(560)
        self._search_timer = QTimer(self, singleShot=True, interval=220)
        self._search_timer.timeout.connect(self._search)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.search.returnPressed.connect(self._search)
        lay.addWidget(self.search, 1)
        lay.addStretch()
        self.task_lbl = button("", "clock", "Ghost", lambda: self.show_page("downloads"), "Ver las tareas en curso")
        self.task_lbl.hide()
        lay.addWidget(self.task_lbl)
        imp = button("Importar", "import_", "Primary")
        m = QMenu(imp)
        m.addAction(icon("file"), "Archivos…", lambda: self.import_dialog("files"))
        m.addAction(icon("folder"), "Carpeta…", lambda: self.import_dialog("folder"))
        imp.setMenu(m)
        imp.setToolTip("Añadir libros y cómics (Ctrl+I). También puedes arrastrarlos a la ventana")
        lay.addWidget(imp)
        self.theme_btn = tool("sun", "Cambiar entre tema claro y oscuro", self.toggle_theme)
        lay.addWidget(self.theme_btn)
        return bar

    def _retheme(self):
        from ui.components.icons import set_icon
        for b in self.nav.values():
            b.setIcon(icon(b.property("icono"), "rail_text"))
        set_icon(self.theme_btn, "sun" if current_theme() == "dark" else "moon")
        for r in self.readers:
            r.apply_theme()

    def toggle_theme(self):
        name = "light" if current_theme() == "dark" else "dark"
        self.ui.set("theme", name)
        apply_theme(name)
        self.ui.settingsChanged.emit()

    # ------------------------------------------------------------------ navegación
    def show_page(self, key: str):
        key, _, tab = key.partition(":")                  # «sources:found» abre Fuentes en Descubiertas
        if tab:
            self.pages[key].show_tab(tab)
        self.nav[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        if key not in WITH_PANEL:
            self.panel.hide_panel()
        fn = getattr(self.pages[key], "on_show", None)
        if fn:
            fn()

    def show_work(self, work_id: int):
        if self.stack.currentWidget() not in [self.pages[k] for k in WITH_PANEL]:
            self.show_page("library")
        self.panel.show_work(work_id)

    def _search(self):
        text = self.search.text().strip()
        if text or self.stack.currentWidget() is self.pages["library"]:
            self.ui.searchLibrary.emit(text)

    def read_work(self, work_id: int, locator):
        from ui.windows.open_reader import open_reader
        try:
            r = open_reader(self.ui, work_id, locator)
        except Exception as exc:  # noqa: BLE001 — se explica al usuario
            log.exception("No se pudo abrir la obra %s", work_id)
            error(self, "No se puede leer", str(exc))
            return
        self.readers.append(r)
        r.destroyed.connect(lambda _o=None, r=r: self.readers.remove(r) if r in self.readers else None)
        r.show()

    # ------------------------------------------------------------------ importación
    def import_dialog(self, what: str = "files", paths: list[str] | None = None):
        from PySide6.QtWidgets import QFileDialog
        from ui.dialogs.import_dialog import ImportDialog
        if paths is None:
            if what == "folder":
                d = QFileDialog.getExistingDirectory(self, "Elegir una carpeta con libros o cómics")
                paths = [d] if d else []
            else:
                paths, _f = QFileDialog.getOpenFileNames(
                    self, "Elegir libros y cómics", "", "Libros y cómics (*.epub *.pdf *.txt *.cbz *.cbr *.cb7 *.zip *.rar *.7z);;"
                    "Todos los archivos (*)")
        if paths:
            ImportDialog(self.ui, paths, self).exec()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        e.acceptProposedAction()
        QTimer.singleShot(0, lambda: self.import_dialog(paths=paths))

    # ------------------------------------------------------------------ avisos
    def _badges(self):
        active = self.ui.tasks.active()
        n = sum(1 for t in active if t.kind == "download")
        self.badge.setText(str(n))
        self.badge.adjustSize()
        self.badge.setVisible(n > 0)
        others = len(active)
        self.task_lbl.setText(f"{others} tarea{'s' if others != 1 else ''} en curso")
        self.task_lbl.setVisible(others > 0)

    def show_toast(self, text: str):
        self.toast.setText(text)
        self.toast.setMaximumWidth(460)
        self.toast.adjustSize()
        self._place_toast()
        self.toast.show()
        self.toast.raise_()
        self._toast_timer.start()

    def _place_toast(self):
        c = self.centralWidget()
        self.toast.move(c.width() - self.toast.width() - 22, c.height() - self.toast.height() - 22)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_toast()

    def closeEvent(self, e):
        active = [t for t in self.ui.tasks.active()]
        if active and self.isVisible():
            from ui.components.widgets import confirm
            if not confirm(self, "Hay tareas en curso", f"{len(active)} tarea(s) sin terminar. Las descargas se pueden reanudar "
                           "la próxima vez.\n\n¿Salir de todos modos?", "Salir"):
                e.ignore()
                return
        for r in list(self.readers):
            r.close()
        self.ui.covers.shutdown()
        super().closeEvent(e)


__all__ = ["MainWindow", "SECTIONS", "label"]
