"""Inicio: seguir leyendo, novedades, favoritos y un resumen de la biblioteca."""
from __future__ import annotations

import html
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QProgressBar, QScrollArea, QVBoxLayout, QWidget

from ui.components.cover_grid import CoverGrid
from ui.components.widgets import CoverLabel, EmptyState, StatTile, button, clear_layout, format_ago, format_duration, label
from ui.components.work_items import work_item, work_menu
from ui.styles.theme import PAGE_MARGINS


class HomePage(QScrollArea):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        self.setWidgetResizable(True)
        body = QWidget()
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(*PAGE_MARGINS)
        self.lay.setSpacing(14)
        self.setWidget(body)
        ui.libraryChanged.connect(self._maybe)
        ui.progressChanged.connect(self._maybe)

    def _maybe(self):
        if self.isVisible():
            self.on_show()

    def on_show(self):
        ctx, lay = self.ctx, self.lay
        clear_layout(lay)
        if not ctx.works.count():
            lay.addStretch()
            lay.addWidget(EmptyState("library", "Tu biblioteca está vacía",
                                     "Importa tus libros (EPUB, PDF, TXT) y cómics (CBZ, CBR, ZIP, RAR, 7Z, PDF o carpetas de "
                                     "imágenes). Se quedan donde están: la aplicación no los mueve ni los modifica.",
                                     "Importar una carpeta", lambda: self.ui.window.import_dialog("folder")))
            b = button("Descubrir lecturas gratuitas", "explore", "Ghost", lambda: self.ui.navigate.emit("explore"))
            lay.addWidget(b, 0, Qt.AlignHCenter)
            lay.addStretch()
            return
        reading = ctx.works.continue_reading(12)
        if reading:
            lay.addWidget(self._hero(reading[0]))
        if len(reading) > 1:
            self._shelf("Seguir leyendo", reading[1:], lambda w: f"{w.fraction * 100:.0f} % · {format_ago(w.opened_at)}")
        self._shelf("Añadidos hace poco", ctx.works.recent(18))
        favs = [w for w in ctx.works.all() if w.favorite][:18]
        if favs:
            self._shelf("Favoritos", favs)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(StatTile("Libros", "reader", str(ctx.works.count("book"))))
        row.addWidget(StatTile("Cómics", "comic", str(ctx.works.count("comic"))))
        n = len(ctx.groups.all())
        row.addWidget(StatTile("Series, sagas y colecciones", "collections", str(n)))
        month = ctx.reading.total_seconds(time.time() - 30 * 86400)
        row.addWidget(StatTile("Lectura en 30 días", "clock", format_duration(month) if month >= 60 else "—"))
        lay.addLayout(row)
        lay.addStretch()

    def _hero(self, w) -> QFrame:
        card = QFrame()
        card.setObjectName("Hero")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(20, 18, 24, 18)
        lay.setSpacing(22)
        cover = CoverLabel(134, 194, 7)
        cover.set_placeholder(w.title, w.form_name)
        cover.set_cover(w.cover)
        lay.addWidget(cover)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addStretch()
        col.addWidget(label("ESTÁS LEYENDO", "Eyebrow"))
        col.addWidget(label(html.escape(w.title), "H1", wrap=True))
        sub = " · ".join(x for x in (w.authors, w.numbering, w.group("series")) if x)
        if sub:
            col.addWidget(label(html.escape(sub), "Muted", wrap=True))
        bar = QProgressBar()
        bar.setObjectName("Thin")
        bar.setRange(0, 1000)
        bar.setValue(round(w.fraction * 1000))
        bar.setMaximumWidth(420)
        col.addSpacing(4)
        col.addWidget(bar)
        col.addWidget(label(f"{w.fraction * 100:.0f} % leído · {format_ago(w.opened_at)}", "Faint"))
        col.addSpacing(4)
        row = QHBoxLayout()
        row.addWidget(button("Continuar", "play", "Primary", lambda: self.ui.readWork.emit(w.id, None)))
        row.addWidget(button("Ver ficha", "info", None, lambda: self.ui.showWork.emit(w.id)))
        row.addStretch()
        col.addLayout(row)
        col.addStretch()
        lay.addLayout(col, 1)
        return card

    def _shelf(self, title: str, works, sub=None):
        self.lay.addWidget(label(title, "H2"))
        g = CoverGrid(horizontal=True)
        g.set_items([work_item(w, sub(w) if sub else None) for w in works])
        g.activated_item.connect(lambda it: self.ui.showWork.emit(it.key))
        g.opened.connect(lambda it: self.ui.readWork.emit(it.key, None))
        g.menu_requested.connect(lambda it, pos: work_menu(self.ui, [it.key], self).exec(pos))
        self.lay.addWidget(g)
