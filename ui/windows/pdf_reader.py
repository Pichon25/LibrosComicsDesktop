"""Lector de libros en PDF: páginas continuas o sueltas, índice, búsqueda de texto y marcadores."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtPdf import QPdfBookmarkModel, QPdfDocument, QPdfSearchModel
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QSlider, QTabWidget, QTreeView,
                               QVBoxLayout, QWidget)

from ui.components.widgets import ElideLabel, label, tool
from ui.styles.theme import C
from ui.windows.reader_base import ReaderBase

HELP = """<b>Páginas</b>: → ← · Espacio · AvPág / RePág · Inicio · Fin · G (ir a una)<br>
<b>Vista</b>: W ancho · S página entera · + − zoom · C continua o página a página<br>
<b>Buscar</b>: Ctrl + F (F3 siguiente) · <b>Índice</b>: I · <b>Marcador</b>: B · <b>Pantalla completa</b>: F11 · <b>Salir</b>: Esc"""


class PdfReader(ReaderBase):
    def __init__(self, ui, work, file, locator: dict | None = None):
        super().__init__(ui, work, file, (1080, 900))
        self.doc = QPdfDocument(self)
        err = self.doc.load(file.path)
        if err != QPdfDocument.Error.None_:
            raise ValueError({QPdfDocument.Error.IncorrectPassword: "El PDF está protegido con contraseña.",
                              QPdfDocument.Error.UnsupportedSecurityScheme: "El PDF usa una protección (DRM) que no se puede abrir."}
                             .get(err, "El PDF está dañado o no se puede abrir."))
        self.pages = self.doc.pageCount()
        self._build()
        start = locator if locator is not None else self.ctx.reading.get(work.id).get("locator") or {}
        if locator is None and work.status == "finished":
            start = {}
        self._start = start
        self._opened = False

    def showEvent(self, e):
        super().showEvent(e)
        if not self._opened:
            self._opened = True
            QTimer.singleShot(0, lambda: (self.go(self._start), self.setFocus()))

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.top = QWidget()
        self.top.setObjectName("ReaderBar")
        self.top.setAttribute(Qt.WA_StyledBackground, True)
        t = QHBoxLayout(self.top)
        t.setContentsMargins(10, 6, 10, 6)
        t.setSpacing(4)
        t.addWidget(tool("left", "Cerrar el lector (Esc)", self.close))
        self.btn_index = tool("list", "Índice y búsqueda (I)", self.toggle_side, checkable=True)
        t.addWidget(self.btn_index)
        self.title_lbl = ElideLabel(self.work.title, "H3")
        t.addWidget(self.title_lbl, 1)
        self.btn_flow = tool("strip", "Páginas continuas (C)", self.toggle_flow, checkable=True)
        self.btn_flow.setChecked(True)
        t.addWidget(self.btn_flow)
        t.addWidget(tool("fit_width", "Ajustar al ancho (W)", lambda: self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)))
        t.addWidget(tool("fit_screen", "Página entera (S)", lambda: self.view.setZoomMode(QPdfView.ZoomMode.FitInView)))
        t.addWidget(tool("zoom_out", "Alejar (−)", lambda: self.zoom_by(1 / 1.15)))
        t.addWidget(tool("zoom_in", "Acercar (+)", lambda: self.zoom_by(1.15)))
        t.addWidget(tool("search", "Buscar (Ctrl+F)", self.focus_search))
        self.btn_marks = tool("bookmark", "Marcadores (B añade uno)", lambda: self.show_bookmarks(self.btn_marks))
        t.addWidget(self.btn_marks)
        t.addWidget(tool("info", "Atajos de teclado", self.show_help))
        t.addWidget(tool("fullscreen", "Pantalla completa (F11)", self.toggle_fullscreen))
        root.addWidget(self.top)

        mid = QHBoxLayout()
        mid.setSpacing(0)
        self.side = QTabWidget()
        self.side.setFixedWidth(290)
        self.toc_model = QPdfBookmarkModel(self)
        self.toc_model.setDocument(self.doc)
        self.toc = QTreeView()
        self.toc.setHeaderHidden(True)
        self.toc.setModel(self.toc_model)
        self.toc.clicked.connect(lambda i: self.goto(i.data(int(QPdfBookmarkModel.Role.Page.value))))
        self.side.addTab(self.toc, "Índice")
        box = QWidget()
        bl = QVBoxLayout(box)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Buscar en el PDF")
        self.query.returnPressed.connect(self.search)
        bl.addWidget(self.query)
        self.found_lbl = label("Escribe y pulsa Intro.", "Faint", wrap=True)
        bl.addWidget(self.found_lbl)
        self.found = QListWidget()
        self.found.setObjectName("FacetList")
        self.found.setWordWrap(True)
        self.found.currentRowChanged.connect(self._open_hit)
        bl.addWidget(self.found, 1)
        self.side.addTab(box, "Buscar")
        self.side.hide()
        mid.addWidget(self.side)
        self.view = QPdfView(self)
        self.view.setDocument(self.doc)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.view.setFocusPolicy(Qt.NoFocus)
        self.search_model = QPdfSearchModel(self)
        self.search_model.setDocument(self.doc)
        self.view.setSearchModel(self.search_model)
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self._show_hits)
        self.search_model.countChanged.connect(self._search_timer.start)
        self.view.pageNavigator().currentPageChanged.connect(lambda _p: self._labels())
        mid.addWidget(self.view, 1)
        root.addLayout(mid, 1)

        self.bottom = QWidget()
        self.bottom.setObjectName("ReaderBottom")
        self.bottom.setAttribute(Qt.WA_StyledBackground, True)
        b = QHBoxLayout(self.bottom)
        b.setContentsMargins(14, 8, 14, 8)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, max(0, self.pages - 1))
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.valueChanged.connect(self.goto)
        b.addWidget(self.slider, 1)
        self.page_lbl = label("", "Muted")
        self.page_lbl.setMinimumWidth(130)
        self.page_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        b.addWidget(self.page_lbl)
        root.addWidget(self.bottom)
        for keys, fn in (("Ctrl+F", self.focus_search), ("F11", self.toggle_fullscreen), ("F3", lambda: self._step_hit(1)),
                         ("Shift+F3", lambda: self._step_hit(-1))):
            QShortcut(QKeySequence(keys), self, fn)
        self.apply_theme()

    def apply_theme(self):
        p = self.view.palette()
        from PySide6.QtGui import QColor
        p.setColor(p.ColorRole.Dark, QColor(C["reader_bg"]))
        self.view.setPalette(p)

    # ------------------------------------------------------------------ posición
    def current(self) -> int:
        return self.view.pageNavigator().currentPage()

    def goto(self, page: int, y: float = 0.0):
        page = max(0, min(int(page), self.pages - 1))
        self.view.pageNavigator().jump(page, QPointF(0, y))
        self._labels()

    def go(self, locator: dict):
        self.goto(int(locator.get("page", 0)))

    def locator(self) -> dict:
        return {"page": self.current()}

    def fraction(self) -> float:
        return (self.current() + 1) / max(1, self.pages)

    def place(self) -> str:
        return f"Página {self.current() + 1}"

    def ready(self) -> bool:
        return self._opened

    def _labels(self):
        self.page_lbl.setText(f"{self.current() + 1} de {self.pages}  ·  {self.fraction() * 100:.0f} %")
        self.slider.blockSignals(True)
        self.slider.setValue(self.current())
        self.slider.blockSignals(False)
        self.moved()

    # ------------------------------------------------------------------ vista
    def zoom_by(self, f: float):
        if self.view.zoomMode() != QPdfView.ZoomMode.Custom:
            size = self.doc.pagePointSize(self.current())
            dpi = self.view.logicalDpiX() / 72
            w, h = self.view.viewport().width() / (size.width() * dpi), self.view.viewport().height() / (size.height() * dpi)
            now = w if self.view.zoomMode() == QPdfView.ZoomMode.FitToWidth else min(w, h)
            self.view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.view.setZoomFactor(now)
        self.view.setZoomFactor(max(0.2, min(6.0, self.view.zoomFactor() * f)))

    def toggle_flow(self):
        multi = self.view.pageMode() != QPdfView.PageMode.MultiPage
        page = self.current()
        self.view.setPageMode(QPdfView.PageMode.MultiPage if multi else QPdfView.PageMode.SinglePage)
        self.btn_flow.setChecked(multi)
        self.goto(page)

    def toggle_side(self):
        self.side.setVisible(self.side.isHidden())
        self.btn_index.setChecked(not self.side.isHidden())

    # ------------------------------------------------------------------ búsqueda
    def focus_search(self):
        self.side.show()
        self.btn_index.setChecked(True)
        self.side.setCurrentIndex(1)
        self.query.setFocus()
        self.query.selectAll()

    def search(self):
        q = self.query.text().strip()
        self.found.clear()
        self.found_lbl.setText("Buscando…" if q else "Escribe y pulsa Intro.")
        self.search_model.setSearchString(q)
        self._search_timer.start()

    def _show_hits(self):
        n = self.search_model.rowCount(self.search_model.index(-1, -1))
        self.found.blockSignals(True)
        self.found.clear()
        for i in range(min(n, 500)):
            link = self.search_model.resultAtIndex(i)
            text = " ".join(f"{link.contextBefore()}{self.query.text()}{link.contextAfter()}".split())
            it = QListWidgetItem(f"Pág. {link.page() + 1}: {text}")
            self.found.addItem(it)
        self.found.blockSignals(False)
        self.found_lbl.setText(f"{n} resultado{'s' if n != 1 else ''}" if n else "Sin resultados. Si el PDF es un escaneado, no "
                               "contiene texto que buscar.")

    def _open_hit(self, row: int):
        if row >= 0:
            link = self.search_model.resultAtIndex(row)
            self.view.setCurrentSearchResultIndex(row)
            self.goto(link.page(), max(0, link.location().y() - 80))

    def _step_hit(self, step: int):
        if self.found.count():
            self.found.setCurrentRow((self.found.currentRow() + step) % self.found.count())

    # ------------------------------------------------------------------ teclado
    def show_help(self):
        from ui.components.widgets import info
        info(self, "Atajos del lector", HELP)

    def _screen(self, step: int):
        sb = self.view.verticalScrollBar()
        if self.view.pageMode() == QPdfView.PageMode.SinglePage and (sb.value() >= sb.maximum() if step > 0 else sb.value() <= 0):
            self.goto(self.current() + step)
        else:
            sb.setValue(sb.value() + step * int(self.view.viewport().height() * 0.9))

    def goto_dialog(self):
        n, ok = QInputDialog.getInt(self, "Ir a la página", f"Página (1 a {self.pages}):", self.current() + 1, 1, self.pages)
        if ok:
            self.goto(n - 1)

    def keyPressEvent(self, e):
        k, sb = e.key(), self.view.verticalScrollBar()
        actions = {Qt.Key_Right: lambda: self.goto(self.current() + 1), Qt.Key_Left: lambda: self.goto(self.current() - 1),
                   Qt.Key_Space: lambda: self._screen(1), Qt.Key_PageDown: lambda: self._screen(1), Qt.Key_PageUp: lambda: self._screen(-1),
                   Qt.Key_Home: lambda: self.goto(0), Qt.Key_End: lambda: self.goto(self.pages - 1),
                   Qt.Key_Down: lambda: sb.setValue(sb.value() + 70), Qt.Key_Up: lambda: sb.setValue(sb.value() - 70),
                   Qt.Key_Plus: lambda: self.zoom_by(1.15), Qt.Key_Minus: lambda: self.zoom_by(1 / 1.15),
                   Qt.Key_W: lambda: self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth),
                   Qt.Key_S: lambda: self.view.setZoomMode(QPdfView.ZoomMode.FitInView), Qt.Key_C: self.toggle_flow,
                   Qt.Key_G: self.goto_dialog, Qt.Key_I: self.toggle_side, Qt.Key_B: self.add_bookmark,
                   Qt.Key_Escape: self.toggle_fullscreen if self.isFullScreen() else self.close}
        actions[k]() if k in actions else super().keyPressEvent(e)

    def closeEvent(self, e):
        super().closeEvent(e)
        self.search_model.setDocument(None)
