"""Revisión de duplicados. No se borra nada: el usuario decide qué hacer con cada pareja."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QProgressBar, QScrollArea, QVBoxLayout, QWidget

from app.services import duplicates as dup
from app.services.covers import thumb
from app.utils.files import human_size
from ui.components.bg import run_bg
from ui.components.widgets import CoverLabel, EmptyState, button, clear_layout, confirm, label, status_badge
from ui.components.work_items import remove_works

HINTS = {"exact": "Son el mismo archivo repetido.", "edition": "Pueden ser dos ediciones o digitalizaciones de la misma obra.",
         "formats": "La misma obra en dos formatos: puedes reunirlos en una sola ficha.",
         "similar": "Probablemente son tomos distintos. Revisa su numeración."}
BADGE = {"exact": "err", "edition": "warn", "formats": "accent", "similar": ""}


class DuplicatesDialog(QDialog):
    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui, self.ctx = ui, ui.ctx
        self.setWindowTitle("Duplicados")
        self.resize(820, 640)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Posibles duplicados", "H2"))
        lay.addWidget(label("La aplicación compara contenido, título, autor, numeración e ISBN. Nunca borra nada por su cuenta.", "Muted", wrap=True))
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        self.list = QVBoxLayout(body)
        self.list.setSpacing(10)
        area.setWidget(body)
        lay.addWidget(area, 1)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Cerrar", slot=self.accept))
        lay.addLayout(row)
        self.scan()

    def scan(self):
        self.bar.show()
        run_bg(lambda: dup.find(self.ctx.works.all(), self.ctx.works.ignored_duplicates()), self.show_matches,
               lambda e: self.ui.toast.emit(e))

    def show_matches(self, matches):
        self.bar.hide()
        clear_layout(self.list)
        self.matches = matches
        if not matches:
            self.list.addWidget(EmptyState("check", "Sin duplicados", "No se ha encontrado ninguna obra repetida."))
        order = list(dup.KIND_NAMES)
        for m in sorted(matches, key=lambda m: order.index(m.kind))[:200]:
            self.list.addWidget(self._card(m))
        self.list.addStretch()

    def _card(self, m) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        top = QHBoxLayout()
        top.addWidget(status_badge(dup.KIND_NAMES[m.kind], BADGE[m.kind]))
        top.addWidget(label(HINTS[m.kind], "Muted"), 1)
        lay.addLayout(top)
        pair = QHBoxLayout()
        for w in (m.a, m.b):
            side = QHBoxLayout()
            c = CoverLabel(58, 84, 5)
            c.set_placeholder(w.title, w.form_name)
            c.set_cover(thumb(w.cover))
            side.addWidget(c, 0, Qt.AlignTop)
            f = w.main_file
            text = label(f"<b>{html.escape(w.title)}</b><br>{html.escape(' · '.join(x for x in (w.authors, w.numbering, w.publisher or '') if x))}"
                         f"<br>{html.escape(f.format.upper() + ' · ' + human_size(f.size) if f else 'Sin archivo')}", wrap=True)
            text.setToolTip(f.path if f else "")
            side.addWidget(text, 1)
            pair.addLayout(side, 1)
        lay.addLayout(pair)
        lay.addWidget(label(html.escape(" · ".join(m.reasons)), "Faint", wrap=True))
        row = QHBoxLayout()
        row.addWidget(button("Ver la primera", None, "Ghost", lambda: self._open(m.a)))
        row.addWidget(button("Ver la segunda", None, "Ghost", lambda: self._open(m.b)))
        row.addStretch()
        if m.kind in ("formats", "edition", "exact"):
            row.addWidget(button("Reunir en una ficha", "merge", None, lambda: self._merge(m)))
        row.addWidget(button("Quitar una…", "trash", None, lambda: self._remove(m)))
        row.addWidget(button("No son duplicados", "check", None, lambda: self._ignore(m)))
        lay.addLayout(row)
        return card

    def _open(self, w):
        self.accept()
        self.ui.showWork.emit(w.id)

    def _ignore(self, m):
        self.ctx.works.ignore_duplicate(m.a.id, m.b.id)
        self.scan()

    def _merge(self, m):
        if confirm(self, "Reunir en una ficha", f"Los archivos de «{m.b.title}» pasarán a la ficha de «{m.a.title}», que conserva sus "
                   "datos. No se borra ningún archivo.", "Reunir"):
            self.ctx.works.merge(m.a.id, m.b.id)
            self.ui.libraryChanged.emit()
            self.scan()

    def _remove(self, m):
        from PySide6.QtWidgets import QInputDialog
        names = [f"1. {m.a.title}", f"2. {m.b.title}"]
        c, ok = QInputDialog.getItem(self, "Quitar una", "¿Cuál quitas de la biblioteca?", names, 1, False)
        if ok and remove_works(self.ui, [(m.a, m.b)[names.index(c)].id]):
            self.scan()
