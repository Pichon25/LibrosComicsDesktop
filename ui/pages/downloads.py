"""Descargas y tareas en segundo plano, con su historial."""
from __future__ import annotations

import html
import time

from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from app.utils.files import human_size
from ui.components.widgets import (Card, EmptyState, PageHeader, TaskRow, button, clear_layout, format_ago, label, status_badge,
                                   tool)
from ui.styles.theme import PAGE_MARGINS

STATUS = {"queued": ("En cola", ""), "running": ("Descargando", "accent"), "done": ("Completada", "ok"), "failed": ("Error", "err"),
          "cancelled": ("Cancelada", "off"), "interrupted": ("Interrumpida", "warn")}
KINDS = {"import": "Importación", "download": "Descarga", "export": "Exportación", "optimize": "Optimización", "convert": "Conversión",
         "estimate": "Estimación"}


class DownloadsPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        self.rows: dict[int, TaskRow] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(12)
        root.addWidget(PageHeader("Descargas", "Descargas autorizadas y tareas en segundo plano"))
        self.active_box = QVBoxLayout()
        self.active_box.setSpacing(8)
        root.addLayout(self.active_box)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.dl, self.hist = (self._tab(n) for n in ("Descargas", "Otras tareas"))
        ui.tasks.taskAdded.connect(self._added)
        ui.tasks.taskUpdated.connect(self._updated)
        ui.tasks.taskFinished.connect(self._finished)

    def _tab(self, name: str) -> QVBoxLayout:
        a = QScrollArea()
        a.setWidgetResizable(True)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 12, 10, 12)
        lay.setSpacing(8)
        a.setWidget(w)
        self.tabs.addTab(a, name)
        return lay

    # ------------------------------------------------------------------ en curso
    def _added(self, t):
        row = TaskRow(t)
        row.cancelRequested.connect(self.ui.tasks.cancel)
        row.pauseRequested.connect(self.ui.tasks.toggle_pause)
        self.rows[t.id] = row
        self.active_box.addWidget(row)

    def _updated(self, t):
        if t.id in self.rows:
            self.rows[t.id].update_info(t)

    def _finished(self, t):
        row = self.rows.pop(t.id, None)
        if row:
            row.hide()
            row.deleteLater()
        if self.isVisible():
            self.on_show()

    # ------------------------------------------------------------------ historial
    def on_show(self):
        clear_layout(self.dl)
        rows = [r for r in self.ctx.downloads_repo.all() if r["status"] not in ("running", "queued") or
                not self.ui.tasks.by_ref("download", r["id"])]
        if rows:
            bar = QHBoxLayout()
            bar.addStretch()
            bar.addWidget(button("Limpiar completadas", "check", "Ghost", lambda: (self.ctx.downloads_repo.clear_finished(), self.on_show()),
                                 "Vacía la lista. Las obras siguen en la biblioteca"))
            self.dl.addLayout(bar)
        else:
            self.dl.addWidget(EmptyState("download", "Sin descargas", "Busca en el Buscador global una obra de dominio público o de licencia libre.",
                                         "Abrir el buscador", lambda: self.ui.navigate.emit("explore")))
        for r in rows:
            c = Card(margins=(14, 10, 12, 10), spacing=4)
            top = QHBoxLayout()
            top.addWidget(label(html.escape(r["title"]), "H3"), 1)
            name, kind = STATUS.get(r["status"], (r["status"], ""))
            top.addWidget(status_badge(name, kind))
            if r["status"] == "done" and r.get("work_id"):
                top.addWidget(button("Ver", "info", None, lambda _c=False, w=r["work_id"]: self.ui.showWork.emit(w)))
            elif r["status"] != "done":
                top.addWidget(button("Reintentar" if r["status"] == "failed" else "Reanudar", "refresh", None, lambda _c=False, i=r["id"]: self._retry(i)))
            top.addWidget(tool("close", "Quitar de la lista", lambda _c=False, i=r["id"]: (self.ctx.downloads.remove(i), self.on_show())))
            c.lay.addLayout(top)
            src = self.ctx.registry.get(r["source_id"])
            detail = [src.name if src else r["source_id"], r["format"] or "", human_size(r["bytes"]) if r.get("bytes") else "", format_ago(r["created_at"])]
            c.lay.addWidget(label(html.escape(" · ".join(x for x in detail if x)), "Faint"))
            if r.get("error"):
                c.lay.addWidget(label(html.escape(r["error"]), "WarnText", wrap=True))
            self.dl.addWidget(c)
        self.dl.addStretch()

        clear_layout(self.hist)
        tasks = [t for t in self.ctx.task_repo.recent() if t["kind"] != "download" and t["status"] != "running"]
        if tasks:
            bar = QHBoxLayout()
            bar.addStretch()
            bar.addWidget(button("Vaciar el historial", "check", "Ghost", lambda: (self.ctx.task_repo.clear(), self.on_show())))
            self.hist.addLayout(bar)
        else:
            self.hist.addWidget(EmptyState("clock", "Sin tareas", "Aquí aparecen las importaciones, conversiones y exportaciones."))
        for t in tasks:
            c = Card(margins=(14, 8, 14, 8), spacing=2)
            top = QHBoxLayout()
            top.addWidget(label(html.escape(t["title"])), 1)
            name, kind = {"done": ("Completada", "ok")}.get(t["status"], STATUS.get(t["status"], (t["status"], "")))
            top.addWidget(status_badge(name, kind))
            c.lay.addLayout(top)
            when = time.strftime("%d/%m/%Y %H:%M", time.localtime(t["started_at"]))
            c.lay.addWidget(label(html.escape(" · ".join(x for x in (KINDS.get(t["kind"], t["kind"]), when, t["message"]) if x)), "Faint", wrap=True))
            self.hist.addWidget(c)
        self.hist.addStretch()

    def _retry(self, did: int):
        self.ctx.downloads.start(did, lambda _w: self.ui.libraryChanged.emit())
        self.on_show()
