"""Orden personalizado de las páginas de un cómic. Sólo se guarda en la ficha: el archivo no cambia."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListView, QListWidget, QListWidgetItem, QVBoxLayout

from app.readers.page_loader import PageLoader
from app.utils.pages import apply_order, open_pages
from ui.components.widgets import button, label


class PageOrderDialog(QDialog):
    def __init__(self, ui, work, file, parent=None):
        super().__init__(parent)
        self.ui, self.file = ui, file
        self.setWindowTitle("Orden de las páginas")
        self.resize(860, 640)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Orden de las páginas", "H2"))
        lay.addWidget(label("Arrastra las páginas para cambiar el orden de lectura. El archivo original no se modifica; el orden se "
                            "aplica también al exportar.", "Muted", wrap=True))
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setIconSize(QSize(110, 156))
        self.list.setGridSize(QSize(132, 196))
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Snap)
        self.list.setDragDropMode(QListWidget.InternalMove)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        lay.addWidget(self.list, 1)
        self.natural = open_pages(file.path)
        self.loader = PageLoader(2000, 2, 220)
        self.loader.set_pages(self.natural)
        self.loader.loaded.connect(self._thumb)
        self._fill(apply_order(list(range(len(self.natural))), file.page_order))
        row = QHBoxLayout()
        row.addWidget(button("Orden original", "refresh", "Ghost", lambda: self._fill(range(len(self.natural)))))
        row.addWidget(button("Invertir", "swap", "Ghost", lambda: self._fill(self.order()[::-1])))
        row.addWidget(button("Mover antes", "left", "Ghost", lambda: self._move(-1)))
        row.addWidget(button("Mover después", "right", "Ghost", lambda: self._move(1)))
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        row.addWidget(button("Guardar orden", "check", "Primary", self._save))
        lay.addLayout(row)
        for i in range(len(self.natural)):
            self.loader.request(i)

    def _fill(self, order):
        self.list.clear()
        for i in list(order):
            it = QListWidgetItem(f"{i + 1}")
            it.setToolTip(self.natural[i].name)
            it.setData(Qt.UserRole, i)
            it.setTextAlignment(Qt.AlignHCenter)
            img = self.loader.get(i)
            if img is not None and not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))
            self.list.addItem(it)

    def _thumb(self, i, img):
        for k in range(self.list.count()):
            it = self.list.item(k)
            if it.data(Qt.UserRole) == i and not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))
                return

    def _move(self, step: int):
        order, row = self.order(), self.list.currentRow()
        if row < 0 or not 0 <= row + step < len(order):
            return
        order[row], order[row + step] = order[row + step], order[row]
        self._fill(order)
        self.list.setCurrentRow(row + step)

    def order(self) -> list[int]:
        """Orden tal y como se ve: por filas y, dentro de cada una, de izquierda a derecha."""
        rows = [(self.list.visualItemRect(self.list.item(k)), k) for k in range(self.list.count())]
        if self.list.isVisible():
            rows.sort(key=lambda r: (round(r[0].center().y() / 196), r[0].center().x()))
        return [self.list.item(k).data(Qt.UserRole) for _r, k in rows]

    def _save(self):
        order = self.order()
        self.ui.ctx.works.update_file(self.file.id, page_order=None if order == list(range(len(order))) else order)
        self.accept()

    def done(self, r):
        self.loader.close()
        super().done(r)
