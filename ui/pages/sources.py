"""Fuentes: qué ofrece cada una de verdad, su estado, activación, comprobación y fuentes propias."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from app.core import paths
from app.sources.base import AVAILABILITY, CAPABILITY_NAMES, CONTENT_TYPES, LANGUAGE_NAMES
from app.sources.registry import LANGUAGE_GROUPS, STATUS_NAMES
from ui.components.bg import run_bg
from ui.components.widgets import (Banner, Card, Chip, FlowLayout, PageHeader, SearchEdit, button, clear_layout, confirm, format_ago,
                                   label, open_folder, status_badge)
from ui.styles.theme import PAGE_MARGINS

STATUS_KIND = {"available": "ok", "limited": "ok", "needs_config": "warn", "rate_limited": "warn", "connection": "err", "blocked": "err",
               "error": "err", "disabled": "off"}


class SourcesPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx, self.reg = ui, ui.ctx, ui.ctx.registry
        self.busy: set[str] = set()
        self.last: dict[str, str] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(10)
        head = PageHeader("Fuentes", "Cada una indica lo que permite de verdad. Aquí no se saltan préstamos, DRM ni pagos.")
        head.add(button("Carpeta de plugins", "folder", "Ghost", self._folder))
        head.add(button("Recargar", "refresh", "Ghost", self._reload, "Volver a leer la carpeta de plugins"))
        head.add(button("Añadir fuente…", "plus", "Primary", self._add))
        root.addWidget(head)
        row = QHBoxLayout()
        self.text = SearchEdit("Buscar una fuente")
        self.text.textChanged.connect(lambda _t: self.refresh())
        row.addWidget(self.text, 1)
        self.ctype, self.avail = QComboBox(), QComboBox()
        self.ctype.addItem("Cualquier contenido", "")
        for k, n in CONTENT_TYPES.items():
            self.ctype.addItem(n, k)
        self.avail.addItem("Cualquier disponibilidad", "")
        for k, (n, _c) in AVAILABILITY.items():
            self.avail.addItem(n, k)
        for c in (self.ctype, self.avail):
            c.activated.connect(lambda _i: self.refresh())
            row.addWidget(c)
        row.addWidget(button("Comprobar todas", "refresh", None, self._check_all))
        root.addLayout(row)
        self.chips = FlowLayout(6)
        self.lang = ""
        self.chip_w: dict[str, Chip] = {}
        for k, n in [("", "Todos los idiomas"), *LANGUAGE_GROUPS]:
            c = Chip(n, k == "")
            c.clicked.connect(lambda _c=False, k=k: self._lang(k))
            self.chip_w[k] = c
            self.chips.addWidget(c)
        root.addLayout(self.chips)
        self.notice = Banner(kind="warn")
        self.notice.hide()
        root.addWidget(self.notice)
        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        self.list = QVBoxLayout(body)
        self.list.setContentsMargins(0, 4, 10, 10)
        self.list.setSpacing(10)
        area.setWidget(body)
        root.addWidget(area, 1)

    def on_show(self):
        self.refresh()

    def _lang(self, k: str):
        self.lang = k
        for key, c in self.chip_w.items():
            c.setChecked(key == k)
        self.refresh()

    def refresh(self):
        counts = self.reg.counts_by_language()
        for k, n in LANGUAGE_GROUPS:
            self.chip_w[k].setText(f"{n} ({counts[k]})")
        self.notice.setVisible(bool(self.reg.load_errors))
        self.notice.set_text("No se pudieron cargar algunos plugins:<br>" + "<br>".join(html.escape(e) for e in self.reg.load_errors))
        clear_layout(self.list)
        for f in self.reg.untrusted:
            self.list.addWidget(self._untrusted(f))
        srcs = self.reg.select(False, self.ctype.currentData() or None, self.lang or None, self.avail.currentData() or None, self.text.text().strip())
        for s in sorted(srcs, key=lambda s: (not self.reg.is_enabled(s.id), s.name.casefold())):
            self.list.addWidget(self._card(s))
        if not srcs:
            self.list.addWidget(label("Ninguna fuente cumple esos filtros.", "Muted"))
        self.list.addStretch()

    def _card(self, s) -> Card:
        c = Card(spacing=7)
        top = QHBoxLayout()
        top.addWidget(label(html.escape(s.name), "H2"))
        st = self.reg.status(s.id)
        top.addWidget(status_badge("Comprobando…" if s.id in self.busy else STATUS_NAMES[st], "accent" if s.id in self.busy else STATUS_KIND[st]))
        origin = self.reg.origins.get(s.id)
        if origin != "incluido":
            top.addWidget(status_badge("Añadida por ti" if origin == "usuario" else "Plugin"))
        top.addStretch()
        on = QCheckBox("Activa")
        on.setChecked(self.reg.is_enabled(s.id))
        on.clicked.connect(lambda v, i=s.id: (self.reg.set_enabled(i, v), self.ui.sourcesChanged.emit(), self.refresh()))
        top.addWidget(on)
        c.lay.addLayout(top)
        c.lay.addWidget(label(html.escape(s.description), wrap=True))
        langs = ", ".join(LANGUAGE_NAMES.get(l, l) for l in s.languages[:8]) + ("…" if len(s.languages) > 8 else "")
        kinds = ", ".join(CONTENT_TYPES[t] for t in s.content_types)
        c.lay.addWidget(label(html.escape(" · ".join(x for x in (langs, kinds, s.access_method, f"versión {s.version}", f"id: {s.id}") if x)), "Faint", wrap=True))
        caps = FlowLayout(6)
        for k in s.capabilities:
            caps.addWidget(status_badge(CAPABILITY_NAMES[k], "accent" if k in ("download", "public_domain") else ""))
        c.lay.addLayout(caps)
        if s.limitations:
            c.lay.addWidget(label("Limitaciones: " + html.escape(" ".join(s.limitations)), "Muted", wrap=True))
        if s.terms_note:
            c.lay.addWidget(label(html.escape(s.terms_note), "Faint", wrap=True))
        err = self.reg.last_error(s.id)
        if err and self.reg.is_enabled(s.id):
            c.lay.addWidget(label("Último error: " + html.escape(err), "WarnText", wrap=True))
        when = self.reg.checked_at(s.id)
        row = QHBoxLayout()
        chk = button("Comprobar", "refresh", None, lambda: self._check(s.id))
        chk.setEnabled(s.id not in self.busy)
        row.addWidget(chk)
        if s.config_fields:
            row.addWidget(button("Configurar…", "settings", "Primary" if st == "needs_config" else None, lambda: self._config(s)))
        if s.homepage.startswith("http"):
            row.addWidget(button("Web oficial", "external", "Ghost", lambda: QDesktopServices.openUrl(QUrl(s.homepage))))
        if origin == "usuario":
            row.addWidget(button("Editar…", "edit", "Ghost", lambda: self._edit(s)))
            row.addWidget(button("Quitar", "trash", "Ghost", lambda: self._remove(s)))
        row.addStretch()
        row.addWidget(label(html.escape(self.last.get(s.id) or (f"Usada {format_ago(when)}" if when else "Sin comprobar todavía")), "Faint"))
        c.lay.addLayout(row)
        return c

    def _untrusted(self, f: Path) -> Card:
        c = Card()
        c.lay.addWidget(label(f"Plugin pendiente de autorización: {html.escape(f.name)}", "H2"))
        c.lay.addWidget(label("Es un programa en Python y tendría los mismos permisos que tú en este equipo. Autorízalo sólo si conoces su "
                              "origen. La autorización deja de valer si el archivo cambia.", "Muted", wrap=True))
        row = QHBoxLayout()
        row.addWidget(button("Autorizar y cargar", "check", None, lambda: self._trust(f)))
        row.addWidget(button("Mostrar archivo", "folder", "Ghost", lambda: open_folder(f.parent)))
        row.addStretch()
        c.lay.addLayout(row)
        return c

    # ------------------------------------------------------------------ acciones
    def _check(self, sid: str):
        if sid in self.busy:
            return
        self.busy.add(sid)
        self.refresh()

        def done(r):
            self.busy.discard(sid)
            self.last[sid] = r[1] if r[0] else "La comprobación falló"
            self.ui.sourcesChanged.emit()
            self.refresh()

        run_bg(lambda: self.reg.check(sid), done, lambda e: done((False, e)))

    def _check_all(self):
        for s in self.reg.all():
            if self.reg.usable(s.id):
                self._check(s.id)

    def _config(self, s):
        from ui.dialogs.source_dialogs import ConfigDialog
        if ConfigDialog(self.ui, s, self).exec():
            self.ui.sourcesChanged.emit()
            self._check(s.id)

    def _add(self):
        from ui.dialogs.source_dialogs import AddSourceDialog
        if AddSourceDialog(self.ui, None, self).exec():
            self.ui.sourcesChanged.emit()
            self.refresh()

    def _edit(self, s):
        from ui.dialogs.source_dialogs import AddSourceDialog
        if AddSourceDialog(self.ui, s.spec, self).exec():
            self.ui.sourcesChanged.emit()
            self.refresh()

    def _remove(self, s):
        if confirm(self, "Quitar la fuente", f"¿Quitar «{s.name}»? Lo que ya hayas descargado se conserva.", "Quitar", True):
            self.ctx.source_state.delete_user_source(s.id)
            self.reg.unregister(s.id)
            self.ui.sourcesChanged.emit()
            self.refresh()

    def _trust(self, f: Path):
        if confirm(self, "Autorizar un plugin", f"«{f.name}» podrá ejecutar código en tu equipo con tus permisos.\n\n¿Confías en su origen?", "Autorizar", True):
            self.reg.trust(f)
            self._reload()

    def _reload(self):
        self.reg.reload_plugins(paths.USER_PLUGINS_DIR)
        self.ctx.apply_network()
        self.ui.sourcesChanged.emit()
        self.refresh()

    @staticmethod
    def _folder():
        paths.USER_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
        open_folder(paths.USER_PLUGINS_DIR)


