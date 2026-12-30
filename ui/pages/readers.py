"""Lectores: lo que se está leyendo, marcadores, historial y preferencias de lectura."""
from __future__ import annotations

import html
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QHeaderView, QProgressBar, QScrollArea, QSpinBox,
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from app.readers.spreads import MODES
from app.services.covers import thumb
from ui.components.widgets import (Card, CoverLabel, EmptyState, PageHeader, button, clear_layout, format_ago, format_duration,
                                   label, tool)
from ui.styles.theme import PAGE_MARGINS
from ui.windows.book_reader import FONTS, THEME_NAMES
from ui.windows.comic_reader import FITS, HELP


class ReadersPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(12)
        root.addWidget(PageHeader("Lectores", "Tus lecturas en curso, los marcadores y cómo te gusta leer"))
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._reading_tab(), "Leyendo")
        self.tabs.addTab(self._marks_tab(), "Marcadores")
        self.tabs.addTab(self._history_tab(), "Historial")
        self.tabs.addTab(self._prefs_tab(), "Preferencias")
        ui.progressChanged.connect(lambda: self.on_show() if self.isVisible() else None)

    @staticmethod
    def _scroll() -> tuple[QScrollArea, QVBoxLayout]:
        a = QScrollArea()
        a.setWidgetResizable(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 14, 10, 14)
        lay.setSpacing(10)
        a.setWidget(w)
        return a, lay

    def _reading_tab(self):
        a, self.reading = self._scroll()
        return a

    def _marks_tab(self):
        a, self.marks = self._scroll()
        return a

    def _history_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 14, 4, 4)
        self.total = label("", "Muted")
        lay.addWidget(self.total)
        self.history = QTreeWidget()
        self.history.setHeaderLabels(["Obra", "Cuándo", "Duración", "Avance"])
        self.history.setRootIsDecorated(False)
        self.history.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.history.header().setStretchLastSection(False)
        for c in (1, 2, 3):
            self.history.setColumnWidth(c, 130)
        self.history.itemDoubleClicked.connect(lambda it, _c: self.ui.showWork.emit(it.data(0, Qt.UserRole)))
        lay.addWidget(self.history, 1)
        return w

    def _prefs_tab(self):
        a, lay = self._scroll()
        lay.addWidget(label("Se guardan solas y también se pueden cambiar mientras lees.", "Muted"))
        cols = QHBoxLayout()
        cols.setSpacing(14)
        comic, book = Card(), Card()
        cols.addWidget(comic, 1, Qt.AlignTop)
        cols.addWidget(book, 1, Qt.AlignTop)
        lay.addLayout(cols)

        def combo(form, name, key, items):
            c = QComboBox()
            for k, n in items:
                c.addItem(n, k)
            c.setCurrentIndex(max(0, c.findData(self.ui.get(key))))
            c.activated.connect(lambda _i: self.ui.set(key, c.currentData()))
            form.addRow(name, c)
            self.prefs[key] = c

        def spin(form, name, key, lo, hi, step, suffix):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setSingleStep(step)
            s.setSuffix(suffix)
            s.setValue(int(self.ui.get(key)))
            s.valueChanged.connect(lambda v: self.ui.set(key, v))
            form.addRow(name, s)
            self.prefs[key] = s

        def check(form, name, key):
            c = QCheckBox(name)
            c.setChecked(bool(self.ui.get(key)))
            c.toggled.connect(lambda v: self.ui.set(key, v))
            form.addRow(c)
            self.prefs[key] = c

        self.prefs: dict = {}
        f1, f2 = QFormLayout(), QFormLayout()
        for card, title, f in ((comic, "Cómics", f1), (book, "Libros", f2)):
            f.setVerticalSpacing(10)
            card.lay.addWidget(label(title, "H2"))
            card.lay.addLayout(f)
        combo(f1, "Modo", "comic_mode", MODES.items())
        combo(f1, "Ajuste", "comic_fit", FITS.items())
        check(f1, "Portada sola en doble página", "comic_cover_alone")
        check(f1, "Mostrar el panel de miniaturas", "comic_thumbs")
        f1.addRow(label("El sentido de lectura se guarda en cada cómic.", "Faint", wrap=True))
        combo(f2, "Tipo de letra", "book_font", [(n, n) for n in FONTS])
        spin(f2, "Tamaño", "book_size", 8, 36, 1, " pt")
        spin(f2, "Interlineado", "book_line", 100, 240, 10, " %")
        spin(f2, "Márgenes", "book_margin", 0, 160, 4, " px")
        spin(f2, "Ancho de lectura", "book_width", 420, 1400, 20, " px")
        combo(f2, "Tema de lectura", "book_theme", THEME_NAMES)
        keys = Card()
        keys.lay.addWidget(label("Atajos del lector de cómics", "H2"))
        keys.lay.addWidget(label(HELP, wrap=True))
        lay.addWidget(keys)
        lay.addStretch()
        return a

    # ------------------------------------------------------------------ datos
    def on_show(self):
        clear_layout(self.reading)
        works = self.ctx.works.continue_reading(60)
        if not works:
            self.reading.addWidget(EmptyState("reader", "No estás leyendo nada", "Abre cualquier obra de la biblioteca y aparecerá aquí.",
                                              "Ir a mi biblioteca", lambda: self.ui.navigate.emit("library")))
        for w in works:
            c = Card(margins=(12, 10, 14, 10))
            row = QHBoxLayout()
            cover = CoverLabel(50, 72, 5)
            cover.set_placeholder(w.title, w.form_name)
            cover.set_cover(thumb(w.cover))
            row.addWidget(cover)
            col = QVBoxLayout()
            col.addWidget(label(html.escape(w.title), "H3"))
            col.addWidget(label(html.escape(" · ".join(x for x in (w.authors, w.numbering, format_ago(w.opened_at)) if x)), "Muted"))
            bar = QProgressBar()
            bar.setObjectName("Thin")
            bar.setRange(0, 1000)
            bar.setValue(round(w.fraction * 1000))
            col.addWidget(bar)
            row.addLayout(col, 1)
            row.addWidget(label(f"{w.fraction * 100:.0f} %", "Muted"))
            row.addWidget(button("Continuar", "play", None, lambda _c=False, i=w.id: self.ui.readWork.emit(i, None)))
            c.lay.addLayout(row)
            self.reading.addWidget(c)
        self.reading.addStretch()

        clear_layout(self.marks)
        n = 0
        for w in self.ctx.works.all():
            rows = self.ctx.reading.bookmarks(w.id) if w.opened_at else []
            if not rows:
                continue
            c = Card(margins=(14, 10, 14, 10), spacing=4)
            c.lay.addWidget(label(html.escape(w.title), "H3"))
            for r in rows:
                n += 1
                line = QHBoxLayout()
                b = button(r["label"].replace("&", "&&"), "bookmark", "Ghost",
                           lambda _c=False, i=w.id, loc=r["locator"]: self.ui.readWork.emit(i, loc))
                line.addWidget(b)
                line.addStretch()
                line.addWidget(label(format_ago(r["created_at"]), "Faint"))
                line.addWidget(tool("trash", "Quitar el marcador", lambda _c=False, i=r["id"]: (self.ctx.reading.remove_bookmark(i), self.on_show())))
                c.lay.addLayout(line)
            self.marks.addWidget(c)
        if not n:
            self.marks.addWidget(EmptyState("bookmark", "Sin marcadores", "Pulsa B mientras lees para guardar una página o un pasaje."))
        self.marks.addStretch()

        self.history.clear()
        for r in self.ctx.reading.history():
            it = QTreeWidgetItem([r["title"], time.strftime("%d/%m/%Y %H:%M", time.localtime(r["started_at"])), format_duration(r["seconds"]),
                                  f"{r['from_fraction'] * 100:.0f} % → {r['to_fraction'] * 100:.0f} %"])
            it.setData(0, Qt.UserRole, r["work_id"])
            self.history.addTopLevelItem(it)
        self.total.setText(f"Tiempo total de lectura: {format_duration(self.ctx.reading.total_seconds())}")
        for key, w in self.prefs.items():                # pueden haber cambiado desde un lector
            v = self.ui.get(key)
            w.blockSignals(True)
            w.setChecked(bool(v)) if isinstance(w, QCheckBox) else w.setValue(int(v)) if isinstance(w, QSpinBox) else \
                w.setCurrentIndex(max(0, w.findData(v)))
            w.blockSignals(False)
