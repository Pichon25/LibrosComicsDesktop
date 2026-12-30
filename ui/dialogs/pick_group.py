"""Elegir una agrupación existente o crear una nueva."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from app.database.models import GROUP_NAMES
from app.utils.text import normalize_name
from ui.components.widgets import button, label


class PickGroupDialog(QDialog):
    def __init__(self, ui, kinds=("collection", "saga", "arc", "series"), parent=None):
        super().__init__(parent)
        self.ui, self.kinds, self.result_id = ui, kinds, None
        self.setWindowTitle("Añadir a una agrupación")
        self.resize(440, 480)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Añadir a una agrupación", "H2"))
        lay.addWidget(label("Agrupar sólo cambia la ficha: los archivos se quedan donde están.", "Muted", wrap=True))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Buscar o escribir un nombre nuevo")
        self.name.textChanged.connect(self._fill)
        lay.addWidget(self.name)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._pick)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(label("Crear como", "Muted"))
        self.kind = QComboBox()
        for k in kinds:
            self.kind.addItem(GROUP_NAMES[k], k)
        row.addWidget(self.kind)
        self.new_btn = button("Crear", "plus", None, self._create)
        row.addWidget(self.new_btn)
        row.addStretch()
        lay.addLayout(row)
        end = QHBoxLayout()
        end.addStretch()
        end.addWidget(button("Cancelar", slot=self.reject))
        self.ok = button("Añadir", "check", "Primary", lambda: self._pick(self.list.currentItem()))
        end.addWidget(self.ok)
        lay.addLayout(end)
        self.list.currentItemChanged.connect(lambda *_a: self.ok.setEnabled(self.list.currentItem() is not None))
        self._fill("")

    def _fill(self, text: str):
        self.list.clear()
        want = normalize_name(text)
        for g in self.ui.ctx.groups.all():
            if g.kind in self.kinds and want in normalize_name(g.name):
                it = QListWidgetItem(f"{g.name}   ·  {g.kind_name}, {g.count} obra{'s' if g.count != 1 else ''}")
                it.setData(Qt.UserRole, g.id)
                self.list.addItem(it)
        self.new_btn.setEnabled(bool(text.strip()))
        self.ok.setEnabled(False)

    def _create(self):
        self.result_id = self.ui.ctx.groups.ensure(self.kind.currentData(), self.name.text())
        self.accept()

    def _pick(self, it):
        if it is not None:
            self.result_id = it.data(Qt.UserRole)
            self.accept()
