"""Mi biblioteca: panel «organizar por», filtros, cuadrícula o lista y acciones sobre varias obras."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QStackedWidget, QVBoxLayout, QWidget)

from app.database.models import FORMS, STATUS_NAMES
from app.services.library import ORGANIZE, SORTS, organize, sort_works
from app.sources.base import LANGUAGE_NAMES
from app.utils.text import normalize_name
from ui.components.cover_grid import CoverGrid
from ui.components.widgets import EmptyState, SegmentBar, button, label, tool
from ui.components.work_items import add_to_group, remove_works, work_item, work_menu

NONE_NAMES = {"series": "Sin serie", "author": "Sin autor", "collection": "Sin colección", "publisher": "Sin editorial",
              "saga": "Sin saga", "arc": "Sin arco", "year": "Sin fecha", "language": "Sin idioma"}


class LibraryPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        self.text, self.works, self.shown = "", [], []
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.facets = self._facets()
        root.addWidget(self.facets)
        col = QVBoxLayout()
        col.setContentsMargins(22, 18, 14, 0)
        col.setSpacing(10)
        root.addLayout(col, 1)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = label("Mi biblioteca", "H1")
        head.addWidget(self.title)
        self.count = label("", "Muted")
        head.addWidget(self.count, 0, Qt.AlignBottom)
        head.addStretch()
        head.addWidget(button("Duplicados", "copy", "Ghost", self._duplicates, "Buscar obras repetidas (no borra nada)"))
        col.addLayout(head)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.media = SegmentBar([("", "Todo"), ("book", "Libros"), ("comic", "Cómics")])
        self.media.changed.connect(lambda _k: self.refresh())
        bar.addWidget(self.media)
        self.form = QComboBox()
        self.form.addItem("Cualquier tipo", "")
        for k, (_m, n) in FORMS.items():
            self.form.addItem(n, k)
        self.status = QComboBox()
        self.status.addItem("Cualquier estado", "")
        for k, n in STATUS_NAMES.items():
            self.status.addItem(n, k)
        self.status.addItem("Favoritos", "fav")
        self.status.addItem("Archivo no encontrado", "missing")
        self.sort = QComboBox()
        for k, n in SORTS.items():
            self.sort.addItem(n, k)
        self.sort.setCurrentIndex(max(0, self.sort.findData(ui.get("library_sort"))))
        self.sort.setToolTip("Ordenar por")
        self.form.activated.connect(lambda _i: self.refresh())
        self.status.activated.connect(lambda _i: self.refresh())
        self.sort.activated.connect(lambda _i: (ui.set("library_sort", self.sort.currentData()), self.refresh()))
        for w in (self.form, self.status):
            bar.addWidget(w)
        bar.addStretch()
        bar.addWidget(self.sort)
        self.view_btn = tool("list", "Cambiar entre cuadrícula y lista", self._toggle_view)
        bar.addWidget(self.view_btn)
        col.addLayout(bar)

        self.selbar = QFrame()
        self.selbar.setObjectName("Banner")
        sl = QHBoxLayout(self.selbar)
        sl.setContentsMargins(12, 6, 8, 6)
        self.sel_lbl = label("")
        sl.addWidget(self.sel_lbl, 1)
        sl.addWidget(button("Agrupar", "collections", "Ghost", lambda: add_to_group(ui, self.grid.selected_keys())))
        sl.addWidget(button("Exportar", "export", "Ghost", lambda: ui.exportWorks.emit(self.grid.selected_keys())))
        sl.addWidget(button("Más…", "dots", "Ghost", self._sel_menu))
        sl.addWidget(button("Quitar", "trash", "Ghost", lambda: remove_works(ui, self.grid.selected_keys())))
        self.selbar.hide()
        col.addWidget(self.selbar)

        self.stack = QStackedWidget()
        self.grid = CoverGrid(multi=True)
        self.grid.activated_item.connect(self._clicked)
        self.grid.opened.connect(lambda it: ui.readWork.emit(it.key, None))
        self.grid.menu_requested.connect(lambda _it, pos: work_menu(ui, self.grid.selected_keys(), self).exec(pos))
        self.grid.model_.modelReset.connect(self._selection)
        self.grid.selectionModel().selectionChanged.connect(lambda *_a: self._selection())
        self.stack.addWidget(self.grid)
        self.empty = EmptyState("library", "", "")
        self.stack.addWidget(self.empty)
        col.addWidget(self.stack, 1)
        self._apply_view()
        ui.libraryChanged.connect(self._maybe)
        ui.progressChanged.connect(self._maybe)
        ui.searchLibrary.connect(self.set_text)

    def _facets(self) -> QFrame:
        f = QFrame()
        f.setObjectName("Facets")
        f.setFixedWidth(232)
        lay = QVBoxLayout(f)
        lay.setContentsMargins(16, 20, 10, 10)
        lay.setSpacing(8)
        lay.addWidget(label("ORGANIZAR POR", "Eyebrow"))
        self.by = QComboBox()
        for k, n in ORGANIZE.items():
            self.by.addItem(n, k)
        self.by.setCurrentIndex(max(0, self.by.findData(self.ui.get("library_by"))))
        self.by.activated.connect(lambda _i: (self.ui.set("library_by", self.by.currentData()), self.values.setCurrentRow(0), self.refresh()))
        lay.addWidget(self.by)
        self.values = QListWidget()
        self.values.setObjectName("FacetList")
        self.values.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.values.setTextElideMode(Qt.ElideRight)
        self.values.currentRowChanged.connect(lambda _r: None if self.values.signalsBlocked() else self._show())
        lay.addWidget(self.values, 1)
        return f

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.facets.setVisible(self.width() >= 1000)        # con la ficha abierta en pantallas pequeñas no caben las dos

    # ------------------------------------------------------------------ datos
    def _maybe(self):
        if self.isVisible():
            self.refresh()

    def on_show(self):
        self.refresh()

    def set_text(self, text: str):
        self.text = text
        self.values.blockSignals(True)
        self.values.setCurrentRow(0)
        self.values.blockSignals(False)
        self.refresh()

    def refresh(self):
        works = self.ctx.works.all()
        self.total = len(works)
        media, form, st = self.media.current(), self.form.currentData(), self.status.currentData()
        terms = normalize_name(self.text).split()

        def ok(w):
            if media and w.media != media or form and w.form != form:
                return False
            if st == "fav" and not w.favorite or st in STATUS_NAMES and w.status != st:
                return False
            if st == "missing" and (not w.files or any(f.exists for f in w.files)):
                return False
            if terms:
                hay = normalize_name(" ".join([w.title, w.subtitle or "", w.publisher or "", w.isbn or "", *w.tags,
                                               *(n for _r, n in w.people), *(n for _i, _k, n in w.groups)]))
                return all(t in hay for t in terms)
            return True

        self.works = [w for w in works if ok(w)]
        by = self.by.currentData()
        self.grouped = organize(self.works, by)
        cur = self.values.currentItem().data(Qt.UserRole) if self.values.currentItem() else None
        self.values.blockSignals(True)
        self.values.clear()

        def add(name, key, n):
            it = QListWidgetItem(f"{name}  ({n})")
            it.setData(Qt.UserRole, key)
            it.setToolTip(name)
            self.values.addItem(it)

        add("Todo", None, len(self.works))
        for k, ws in self.grouped.items():
            add((LANGUAGE_NAMES.get(k, k) if by == "language" else k) or NONE_NAMES.get(by, "Sin dato"), k, len(ws))
        row = next((i for i in range(self.values.count()) if self.values.item(i).data(Qt.UserRole) == cur), 0)
        self.values.setCurrentRow(row)
        self.values.blockSignals(False)
        self._show()

    def _show(self):
        it = self.values.currentItem()
        key = it.data(Qt.UserRole) if it else None
        works = self.works if key is None else self.grouped.get(key, [])
        # Dentro de una serie o saga lo natural es el orden de lectura
        natural = key and self.by.currentData() in ("series", "saga", "arc", "collection") and self.sort.currentData() == "title"
        self.shown = sort_works(works, "number" if natural else self.sort.currentData())
        keep = self.grid.selected_keys()
        self.grid.set_items([work_item(w) for w in self.shown])
        if len(keep) == 1:
            self.grid.select_key(keep[0])
        self.title.setText("Mi biblioteca" if key is None else (LANGUAGE_NAMES.get(key, key) or it.toolTip()))
        self.count.setText(f"{len(self.shown)} obra{'s' if len(self.shown) != 1 else ''}")
        if not self.shown:
            if self.total:
                self.empty.set_texts("Nada por aquí", "Ninguna obra cumple los filtros o la búsqueda.")
            else:
                self.empty.set_texts("Tu biblioteca está vacía", "Usa el botón Importar o arrastra archivos a la ventana.")
        self.stack.setCurrentIndex(0 if self.shown else 1)

    # ------------------------------------------------------------------ acciones
    def _clicked(self, it):
        if len(self.grid.selected_keys()) == 1:
            self.ui.showWork.emit(it.key)

    def _selection(self):
        n = len(self.grid.selected_keys())
        self.selbar.setVisible(n > 1)
        self.sel_lbl.setText(f"{n} obras seleccionadas")

    def _sel_menu(self):
        from PySide6.QtGui import QCursor
        work_menu(self.ui, self.grid.selected_keys(), self).exec(QCursor.pos())

    def _toggle_view(self):
        self.ui.set("library_view", "grid" if self.ui.get("library_view") == "list" else "list")
        self._apply_view()

    def _apply_view(self):
        from ui.components.icons import set_icon
        lst = self.ui.get("library_view") == "list"
        self.grid.set_list_mode(lst)
        set_icon(self.view_btn, "grid" if lst else "list")

    def _duplicates(self):
        from ui.dialogs.duplicates import DuplicatesDialog
        DuplicatesDialog(self.ui, self).exec()
