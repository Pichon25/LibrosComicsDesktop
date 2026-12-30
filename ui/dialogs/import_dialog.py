"""Importación de archivos y carpetas: exploración, revisión de lo encontrado y opciones."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLineEdit, QProgressBar, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from app.core.jobs import JobContext
from app.database.models import MEDIA_NAMES
from app.utils.files import human_size
from ui.components.bg import run_bg
from ui.components.widgets import Banner, button, info, label


class ImportDialog(QDialog):
    def __init__(self, ui, paths: list[str], parent=None):
        super().__init__(parent)
        self.ui, self.ctx = ui, ui.ctx
        self.items: list = []
        self.job = JobContext()
        self.setWindowTitle("Importar")
        self.resize(860, 600)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(label("Importar a la biblioteca", "H2"))
        self.info = label("Buscando libros y cómics…", "Muted", wrap=True)
        lay.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        self.warn = Banner(kind="warn")
        self.warn.hide()
        lay.addWidget(self.warn)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Archivo", "Leer como", "Formato", "Tamaño", "Estado"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 116), (2, 80), (3, 86), (4, 168)):
            self.tree.setColumnWidth(c, w)
        self.tree.itemChanged.connect(lambda *_a: self._count())
        lay.addWidget(self.tree, 1)
        opt = QHBoxLayout()
        opt.addWidget(label("Añadir también a la colección", "Muted"))
        self.collection = QLineEdit()
        self.collection.setPlaceholderText("Opcional")
        opt.addWidget(self.collection, 1)
        self.copy = QCheckBox("Copiar a la carpeta de la biblioteca")
        self.copy.setToolTip("Sin marcar, los archivos se quedan donde están y la aplicación sólo los enlaza.")
        self.copy.setChecked(bool(ui.get("import_copy")))
        opt.addWidget(self.copy)
        lay.addLayout(opt)
        row = QHBoxLayout()
        self.all_btn = button("Marcar todo", None, "Ghost", lambda: self._check_all(True))
        self.none_btn = button("Desmarcar todo", None, "Ghost", lambda: self._check_all(False))
        row.addWidget(self.all_btn)
        row.addWidget(self.none_btn)
        row.addStretch()
        row.addWidget(button("Cancelar", slot=self.reject))
        self.ok = button("Importar", "import_", "Primary", self._start)
        self.ok.setEnabled(False)
        row.addWidget(self.ok)
        lay.addLayout(row)
        run_bg(lambda: self.ctx.importer.scan(paths, self.job), self._found, self._failed)

    def _failed(self, text: str):
        self.bar.hide()
        self.info.setText(f"No se pudo explorar: {text}")

    def _found(self, items):
        self.items = items
        self.bar.hide()
        self.tree.blockSignals(True)
        bad = 0
        for c in items:
            state = c.error or (f"Ya en la biblioteca: {c.exists_as}" if c.exists_as else "Nuevo")
            it = QTreeWidgetItem([c.path.name, "", {"folder": "Carpeta"}.get(c.format, c.format.upper()), human_size(c.size), state])
            it.setToolTip(0, str(c.path))
            it.setToolTip(4, state)
            usable = not c.error and not c.exists_as
            bad += bool(c.error)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable if usable else it.flags() & ~Qt.ItemIsUserCheckable & ~Qt.ItemIsEnabled)
            it.setCheckState(0, Qt.Checked if usable else Qt.Unchecked)
            self.tree.addTopLevelItem(it)
            if usable and c.format == "pdf":
                box = QComboBox()
                for k, n in MEDIA_NAMES.items():
                    box.addItem(n, k)
                box.setCurrentIndex(box.findData(c.media))
                box.setToolTip("Un PDF puede ser un libro (con texto) o un cómic (páginas dibujadas)")
                box.activated.connect(lambda _i, b=box, c=c: setattr(c, "media", b.currentData()))
                self.tree.setItemWidget(it, 1, box)
            elif not c.error:
                it.setText(1, MEDIA_NAMES[c.media])
        self.tree.blockSignals(False)
        if bad:
            self.warn.set_text(f"{bad} archivo(s) no se pueden importar. El motivo aparece en la columna Estado.")
            self.warn.show()
        self._count()

    def _checked(self) -> list:
        return [c for i, c in enumerate(self.items) if self.tree.topLevelItem(i).checkState(0) == Qt.Checked]

    def _count(self):
        n = len(self._checked())
        self.info.setText(f"{len(self.items)} elementos encontrados, {n} seleccionados. Tus archivos no se mueven ni se modifican."
                          if self.items else "No hay libros ni cómics compatibles en lo que has elegido.")
        self.ok.setEnabled(n > 0)
        self.ok.setText(f"Importar {n}" if n else "Importar")

    def _check_all(self, on: bool):
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.flags() & Qt.ItemIsUserCheckable:
                it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._count()

    def _start(self):
        items, copy, col, ui = self._checked(), self.copy.isChecked(), self.collection.text().strip() or None, self.ui
        ui.set("import_copy", copy)

        def done(rep):
            ui.libraryChanged.emit()
            ui.toast.emit("Importación terminada: " + rep.summary())
            if rep.errors:
                info(ui.window, "Algunos archivos no se importaron", rep.summary(), "\n\n".join(f"{p}\n   {e}" for p, e in rep.errors))

        ui.tasks.submit("import", f"Importar {len(items)} archivo(s)", lambda ctx: self.ctx.importer.import_all(items, copy, col, ctx),
                        done, lambda e: ui.toast.emit(f"La importación falló: {e}"))
        ui.toast.emit(f"Importando {len(items)} archivo(s) en segundo plano…")
        self.accept()

    def reject(self):
        self.job.cancel()
        super().reject()
