"""Fuentes: las instaladas y su estado, las descubiertas que esperan validación y la tabla de las investigadas."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from app.core import paths
from app.services.discovery import METHODS
from app.sources.base import AVAILABILITY, CAPABILITY_NAMES, CONTENT_TYPES, KINDS, LANGUAGE_NAMES
from app.sources.directory import CHECKED, DECISIONS, ENTRIES
from app.sources.query import FIELDS
from app.sources.registry import LANGUAGE_GROUPS, STATUS_NAMES
from ui.components.bg import run_bg
from ui.components.widgets import (Banner, Card, Chip, FlowLayout, PageHeader, SearchEdit, SegmentBar, button, clear_layout, confirm, format_ago,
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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*PAGE_MARGINS)
        outer.setSpacing(10)
        head = PageHeader("Fuentes", "Cada una indica lo que permite de verdad. Aquí no se saltan préstamos, DRM ni pagos.")
        head.add(button("Carpeta de plugins", "folder", "Ghost", self._folder))
        head.add(button("Recargar", "refresh", "Ghost", self._reload, "Volver a leer la carpeta de plugins"))
        head.add(button("Añadir fuente…", "plus", "Primary", self._add))
        outer.addWidget(head)
        self.tabs = SegmentBar([("installed", "Instaladas"), ("found", "Descubiertas"), ("directory", "Investigadas")])
        self.tabs.changed.connect(self.show_tab)
        line = QHBoxLayout()
        line.addWidget(self.tabs)
        line.addStretch()
        outer.addLayout(line)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        first = QWidget()
        root = QVBoxLayout(first)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.found, self.directory = FoundTab(self), DirectoryTab()
        for w in (first, self.found, self.directory):
            self.stack.addWidget(w)
        row = QHBoxLayout()
        self.text = SearchEdit("Buscar una fuente")
        self.text.textChanged.connect(lambda _t: self.refresh())
        row.addWidget(self.text, 1)
        self.ctype, self.avail, self.kind = QComboBox(), QComboBox(), QComboBox()
        self.kind.addItem("Cualquier tipo", "")
        for k, n in KINDS.items():
            self.kind.addItem(n, k)
        self.ctype.addItem("Cualquier contenido", "")
        for k, n in CONTENT_TYPES.items():
            self.ctype.addItem(n, k)
        self.avail.addItem("Cualquier disponibilidad", "")
        for k, (n, _c) in AVAILABILITY.items():
            self.avail.addItem(n, k)
        for c in (self.kind, self.ctype, self.avail):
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

    def show_tab(self, key: str):
        i = ("installed", "found", "directory").index(key)
        self.tabs.set_current(key)
        self.stack.setCurrentIndex(i)
        self.on_show()

    def on_show(self):
        n = len(self.ctx.discovery.all("new"))
        self.tabs.set_text("found", f"Descubiertas ({n})" if n else "Descubiertas")
        if self.stack.currentIndex() == 0:
            self.refresh()
        elif self.stack.currentIndex() == 1:
            self.found.refresh()
        else:
            self.directory.on_show()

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
        srcs = self.reg.select(False, self.ctype.currentData() or None, self.lang or None, self.avail.currentData() or None, self.text.text().strip(),
                               self.kind.currentData() or None)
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
        top.addWidget(status_badge(KINDS[self.reg.kind_of(s.id)]))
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
        by = (["texto libre"] if s.free_text else []) + [FIELDS[f] if f == "isbn" else FIELDS[f].lower() for f in s.search_fields]
        if "author_search" in s.capabilities and "autor" not in by:
            by.append("autor")
        facts = [("Busca por", ", ".join(by)), ("Portadas", "sí" if s.has_covers else "no"),
                 ("Acceso", s.auth or ("requiere configuración" if any(f.required for f in s.config_fields) else "sin cuenta ni clave")),
                 ("Descargas", s.download_terms or ("sólo obras autorizadas" if "download" in s.capabilities else "no"))]
        c.lay.addWidget(label(" · ".join(f"<b>{k}:</b> {html.escape(v).rstrip('.')}" for k, v in facts), "Muted", wrap=True))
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
        row.addWidget(label(html.escape(self.last.get(s.id) or (f"Última comprobación o uso: {format_ago(when)}" if when else "Sin comprobar todavía")), "Faint"))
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
            self.last[sid] = f"{r[1]} · ahora mismo" if r[0] else "La comprobación falló"
            self.ui.sourcesChanged.emit()
            self.refresh()

        run_bg(lambda: self.reg.check(sid, self.ctx.links), done, lambda e: done((False, e)))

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


class FoundTab(QWidget):
    """Catálogos, comunidades y sitios encontrados. Nada se consulta hasta que el usuario lo valida."""

    def __init__(self, page: SourcesPage):
        super().__init__()
        self.page, self.ui, self.disc, self.busy = page, page.ui, page.ctx.discovery, set()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        root.addWidget(label("Busca catálogos OPDS y comunidades de lectura, o analiza una web que conozcas. También se anotan los sitios de libros y los canales "
                             "que mencionan los foros. Ninguno se usa hasta que lo validas.", "Muted", wrap=True))
        row = QHBoxLayout()
        self.topic, self.url = SearchEdit("Tema, idioma o biblioteca: comics, library, français…"), QLineEdit()
        self.url.setPlaceholderText("Dirección de una web, un foro o un canal: https://… o t.me/canal")
        self.topic.returnPressed.connect(self._search)
        self.url.returnPressed.connect(self._analyze)
        self.b_search, self.b_url = button("Descubrir", "sparkle", "Primary", self._search), button("Analizar", "search", None, self._analyze)
        row.addWidget(self.topic, 1)
        row.addWidget(self.b_search)
        row.addSpacing(12)
        row.addWidget(self.url, 1)
        row.addWidget(self.b_url)
        root.addLayout(row)
        self.msg = label("", "Muted", wrap=True)
        self.msg.hide()
        root.addWidget(self.msg)
        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        self.list = QVBoxLayout(body)
        self.list.setContentsMargins(0, 4, 10, 10)
        self.list.setSpacing(10)
        area.setWidget(body)
        root.addWidget(area, 1)

    def say(self, text: str):
        self.msg.setText(text)
        self.msg.setVisible(bool(text))

    def refresh(self):
        clear_layout(self.list)
        items = self.disc.all()
        groups = [("Pendientes de validar", [f for f in items if f.state == "new"]), ("Activadas", [f for f in items if f.state == "active"]),
                  ("Enlaces externos", [f for f in items if f.state == "external"]), ("Descartadas", [f for f in items if f.state == "rejected"])]
        for title, fs in groups:
            if fs:
                self.list.addWidget(label(f"{title} ({len(fs)})", "H2"))
            for f in fs[:60]:
                self.list.addWidget(self._card(f))
        if not items:
            self.list.addWidget(label("Todavía no hay nada. Escribe un tema y pulsa Descubrir.", "Muted"))
        self.list.addStretch()

    def _card(self, f) -> Card:
        c = Card(spacing=6)
        top = QHBoxLayout()
        top.addWidget(label(html.escape(f.name if len(f.name) < 60 else f.name[:59] + "…"), "H3"))
        top.addWidget(status_badge(KINDS.get(f.kind, f.kind)))
        top.addWidget(status_badge(METHODS.get(f.method, f.method), "accent" if f.method != "web" else ""))
        top.addStretch()
        c.lay.addLayout(top)
        if f.note:
            c.lay.addWidget(label(html.escape(f.note), wrap=True))
        c.lay.addWidget(label(html.escape(f"{f.url} · {f.origin}"), "Faint", wrap=True))
        if f.result:
            c.lay.addWidget(label(html.escape(f.result), "Muted" if f.state in ("active", "external") else "WarnText", wrap=True))
        row = QHBoxLayout()
        if f.state == "new":
            b = button("Validando…" if f.id in self.busy else "Validar y activar" if f.method != "web" else "Comprobar y guardar", "check", None, lambda: self._validate(f.id))
            b.setEnabled(f.id not in self.busy)
            row.addWidget(b)
        row.addWidget(button("Abrir en el navegador", "external", "Ghost", lambda: QDesktopServices.openUrl(QUrl(f.url))))
        if f.state in ("new", "external"):
            row.addWidget(button("Descartar", "close", "Ghost", lambda: (self.disc.reject(f.id), self.page.on_show())))
        elif f.state == "rejected":
            row.addWidget(button("Recuperar", "refresh", "Ghost", lambda: (self.disc.restore(f.id), self.page.on_show())))
        row.addStretch()
        c.lay.addLayout(row)
        return c

    def _work(self, text: str, fn, done):
        for b in (self.b_search, self.b_url):
            b.setEnabled(False)
        self.say(text)

        def end(msg: str):
            for b in (self.b_search, self.b_url):
                b.setEnabled(True)
            self.say(msg)
            self.page.on_show()
        run_bg(fn, lambda r: end(done(r)), end)

    def _search(self):
        q = self.topic.text().strip()
        if not q:
            self.say("Escribe un tema para buscar.")
            return

        def done(r):
            n, notes = r
            return " ".join([f"{n} {'nuevas' if n != 1 else 'nueva'} sobre «{q}»." if n else f"No hay nada nuevo sobre «{q}».", *notes])
        self._work(f"Buscando catálogos y comunidades sobre «{q}»…", lambda: self.disc.search(q), done)

    def _analyze(self):
        u = self.url.text().strip()
        if not u:
            self.say("Escribe una dirección para analizarla.")
            return

        def job():
            f = self.disc.analyze(u)
            return f, self.disc.add([f])

        def done(r):
            f, new = r
            return f"{f.name}: {METHODS[f.method].lower()}. {f.note}" if new else f"{f.name}: ya la tenías."
        self._work("Analizando la dirección…", job, done)

    def _validate(self, fid: int):
        self.busy.add(fid)
        self.refresh()

        def done(r):
            self.busy.discard(fid)
            self.say(r[1])
            self.page.ctx.apply_network()
            self.ui.sourcesChanged.emit()
            self.page.on_show()
        run_bg(lambda: self.disc.validate(fid), done, lambda e: done((False, e)))


class DirectoryTab(QWidget):
    """Tabla de las webs investigadas y la razón de cada decisión."""

    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        row = QHBoxLayout()
        d = "/".join(reversed(CHECKED.split("-")))
        row.addWidget(label(f"{len(ENTRIES)} webs comprobadas el {d}, con lo que permite cada una.", "Muted", wrap=True), 1)
        self.decision = QComboBox()
        self.decision.addItem("Todas las decisiones", "")
        for k, (n, _s) in DECISIONS.items():
            self.decision.addItem(n, k)
        self.decision.activated.connect(lambda _i: self.refresh())
        row.addWidget(self.decision)
        root.addLayout(row)
        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        self.list = QVBoxLayout(body)
        self.list.setContentsMargins(0, 4, 10, 10)
        self.list.setSpacing(8)
        area.setWidget(body)
        root.addWidget(area, 1)
        self.built = False

    def on_show(self):
        if not self.built:                               # son muchas tarjetas: sólo se crean si se miran
            self.refresh()

    def refresh(self):
        self.built = True
        clear_layout(self.list)
        last = None
        for e in sorted((e for e in ENTRIES if self.decision.currentData() in ("", e.decision)), key=lambda e: e.kind):
            if e.kind != last:
                self.list.addWidget(label(e.kind, "H2"))
                last = e.kind
            c = Card(spacing=4, margins=(14, 10, 14, 10))
            top = QHBoxLayout()
            top.addWidget(label(html.escape(e.name), "H3"))
            top.addWidget(status_badge(*DECISIONS[e.decision]), 0, Qt.AlignVCenter)
            top.addStretch()
            top.addWidget(button("Abrir", "external", "Ghost", lambda _c=False, u=e.url: QDesktopServices.openUrl(QUrl(u))))
            c.lay.addLayout(top)
            facts = [("Contenido", e.content), ("Idiomas", e.languages), ("Integración", e.method), ("Condiciones", e.terms), ("Estado", e.status), ("Descarga", e.download)]
            c.lay.addWidget(label(" · ".join(f"<b>{k}:</b> {html.escape(v)}" for k, v in facts if v != "—"), "Muted", wrap=True))
            if e.reason:
                c.lay.addWidget(label(html.escape(e.reason), "Faint", wrap=True))
            self.list.addWidget(c)
        self.list.addStretch()
