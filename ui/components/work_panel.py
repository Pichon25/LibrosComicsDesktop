"""Panel lateral con la ficha de una obra. Es único en la ventana y se abre desde cualquier sección."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QProgressBar, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from app.database.models import GROUP_NAMES, ROLES, STATUS_NAMES
from app.sources.base import LANGUAGE_NAMES
from app.utils.files import human_size
from ui.components.widgets import (CoverLabel, ElideLabel, FlowLayout, button, clear_layout, label, open_folder, status_badge,
                                   tool)
from ui.components.work_items import edit_cover, edit_work, work_menu


class WorkPanel(QFrame):
    closed = Signal()

    def __init__(self, ui):
        super().__init__()
        self.ui, self.work = ui, None
        self.setObjectName("SidePanel")
        self.setFixedWidth(348)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setContentsMargins(18, 10, 10, 0)
        head.addWidget(label("FICHA", "Eyebrow"))
        head.addStretch()
        self.more = tool("dots", "Más acciones", self._menu)
        head.addWidget(self.more)
        head.addWidget(tool("close", "Cerrar la ficha (Esc)", self.hide_panel))
        root.addLayout(head)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(18, 6, 18, 18)
        self.lay.setSpacing(10)
        area.setWidget(body)
        root.addWidget(area, 1)
        ui.libraryChanged.connect(self.refresh)
        ui.progressChanged.connect(self.refresh)
        self.hide()

    def show_work(self, work_id: int) -> None:
        self.work = self.ui.ctx.works.get(work_id)
        if self.work is None:
            self.hide_panel()
            return
        self._fill()
        self.show()

    def refresh(self) -> None:
        if self.work is not None and self.isVisible():
            self.show_work(self.work.id)

    def hide_panel(self) -> None:
        self.work = None
        self.hide()
        self.closed.emit()

    def _menu(self):
        if self.work:
            work_menu(self.ui, [self.work.id], self).exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def _fill(self):
        w, ui, lay = self.work, self.ui, self.lay
        clear_layout(lay)
        cover = CoverLabel(190, 274, 8)
        cover.set_placeholder(w.title, w.form_name)
        cover.set_cover(w.cover)
        cover.setCursor(Qt.PointingHandCursor)
        cover.setToolTip("Cambiar la portada")
        cover.mousePressEvent = lambda _e: edit_cover(ui, work_id=w.id)
        lay.addWidget(cover, 0, Qt.AlignHCenter)
        lay.addWidget(label(html.escape(w.title), "H2", wrap=True))
        if w.subtitle:
            lay.addWidget(label(html.escape(w.subtitle), "Muted", wrap=True))
        if w.authors:
            lay.addWidget(label(html.escape(w.authors), "Muted", wrap=True))
        tags = FlowLayout(6)
        tags.addWidget(status_badge(w.form_name, "accent"))
        if w.numbering:
            tags.addWidget(status_badge(w.numbering))
        for f in dict.fromkeys(f.format for f in w.files):
            tags.addWidget(label({"folder": "CARPETA"}.get(f, f.upper()), "FormatTag"))
        lay.addLayout(tags)

        readable = any(f.exists for f in w.files)
        row = QHBoxLayout()
        text = "Continuar" if w.status == "reading" and w.fraction > 0 else "Volver a leer" if w.status == "finished" else "Leer"
        read = button(text, "play", "Primary", lambda: ui.readWork.emit(w.id, None))
        read.setEnabled(readable)
        row.addWidget(read, 1)
        row.addWidget(button("Editar", "edit", None, lambda: edit_work(ui, w.id)))
        fav = tool("star", "Favorito", lambda: self._fav(), checkable=True)
        fav.setChecked(w.favorite)
        row.addWidget(fav)
        lay.addLayout(row)
        if not w.files:
            lay.addWidget(label("Es sólo una ficha: no hay ningún archivo. Consíguela en su página y añade el archivo en Editar → Archivos.",
                                "Muted", wrap=True))
            if (w.source_url or "").startswith("http"):
                lay.addWidget(button("Abrir la página original", "external", None, lambda: QDesktopServices.openUrl(QUrl(w.source_url))))
        elif not readable:
            lay.addWidget(label("No se encuentra el archivo. Puedes volver a enlazarlo en Editar → Archivos.", "WarnText", wrap=True))

        st = QHBoxLayout()
        combo = QComboBox()
        for k, n in STATUS_NAMES.items():
            combo.addItem(n, k)
        combo.setCurrentIndex(combo.findData(w.status))
        combo.activated.connect(lambda _i: self._status(combo.currentData()))
        st.addWidget(combo)
        bar = QProgressBar()
        bar.setObjectName("Thin")
        bar.setRange(0, 1000)
        bar.setValue(round(w.fraction * 1000))
        st.addWidget(bar, 1)
        st.addWidget(label(f"{w.fraction * 100:.0f} %", "Faint"))
        lay.addLayout(st)

        if w.groups:
            fl = FlowLayout(6)
            for gid, kind, name in w.groups:
                b = QPushButton(name if len(name) <= 36 else name[:35] + "…")
                b.setObjectName("Chip")
                b.setToolTip(f"{GROUP_NAMES[kind]}: {name}")
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _c=False, g=gid: ui.showGroup.emit(g))
                fl.addWidget(b)
            lay.addLayout(fl)
        if w.description:
            d = label(html.escape(w.description), "Desc", wrap=True)
            d.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(d)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(5)
        rows = [(ROLES[r], ", ".join(w.by_role(r))) for r in ROLES if r != "author"]
        rows += [("Editorial", w.publisher), ("Publicación", w.pub_date), ("Idioma", LANGUAGE_NAMES.get(w.language or "", w.language)),
                 ("ISBN", w.isbn), ("Géneros", ", ".join(w.tags)), ("Licencia", w.extra.get("license"))]
        for i, (k, v) in enumerate([r for r in rows if r[1]]):
            grid.addWidget(label(k, "Faint"), i, 0, Qt.AlignTop)
            grid.addWidget(label(html.escape(v), wrap=True), i, 1)
        lay.addLayout(grid)
        if w.source_url:
            lay.addWidget(button("Ver en su web de origen", "external", "Ghost",
                                 lambda: QDesktopServices.openUrl(QUrl(w.source_url))), 0, Qt.AlignLeft)
        for f in w.files:
            box = QHBoxLayout()
            info = QVBoxLayout()
            info.setSpacing(0)
            info.addWidget(ElideLabel(f.name))
            detail = [human_size(f.size)] + ([f"{f.pages} {'páginas' if w.is_comic or f.format == 'pdf' else 'secciones'}"] if f.pages else [])
            info.addWidget(label(" · ".join(detail) + ("" if f.exists else " · no se encuentra"), "Faint" if f.exists else "WarnText"))
            box.addLayout(info, 1)
            box.addWidget(tool("folder", "Mostrar en la carpeta", lambda _c=False, p=f.path: open_folder(Path(p).parent), size=16))
            lay.addLayout(box)
        lay.addStretch()

    def _fav(self):
        self.ui.ctx.works.update(self.work.id, favorite=not self.work.favorite)
        self.ui.libraryChanged.emit()

    def _status(self, status: str):
        self.ui.ctx.reading.set_status([self.work.id], status)
        self.ui.libraryChanged.emit()
