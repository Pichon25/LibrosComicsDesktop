"""Explorar: búsqueda en las fuentes activas, filtros, ficha de cada resultado y descarga autorizada."""
from __future__ import annotations

import html
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QProgressBar, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from app.sources.base import (ACCESS_BORROW, ACCESS_EXTERNAL, ACCESS_NAMES, ACCESS_NONE, ACCESS_OPEN, ACCESS_PUBLIC,
                              ACCESS_RESTRICTED, AVAILABILITY, CONTENT_TYPES, LANGUAGE_NAMES)
from app.sources.registry import LANGUAGE_GROUPS, merge_results
from app.utils.files import human_size
from ui.components.bg import run_bg
from ui.components.cover_grid import CoverGrid, GridItem
from ui.components.widgets import (Banner, CoverLabel, EmptyState, FlowLayout, PageHeader, SearchEdit, button, clear_layout, label,
                                   status_badge, tool)
from ui.styles.theme import PAGE_MARGINS

ACCESS_BADGE = {ACCESS_PUBLIC: "ok", ACCESS_OPEN: "ok", ACCESS_BORROW: "warn", ACCESS_RESTRICTED: "err", ACCESS_EXTERNAL: "accent",
                ACCESS_NONE: ""}
ACCESS_TEXT = {ACCESS_BORROW: "Esta obra se ofrece en préstamo digital. Se pide y se lee en la web oficial, con tu cuenta y durante el plazo "
                              "que marca el servicio: aquí no se puede descargar.",
               ACCESS_RESTRICTED: "El servicio reserva esta obra a determinados usuarios. Sólo se puede consultar su ficha.",
               ACCESS_EXTERNAL: "Esta fuente ofrece la obra en su propia web.",
               ACCESS_NONE: "Sólo hay información de catálogo: esta fuente no ofrece el archivo."}
FILTER_ACCESS = {"download": (ACCESS_PUBLIC, ACCESS_OPEN), "public_domain": (ACCESS_PUBLIC,), "external": (ACCESS_EXTERNAL,),
                 "loan": (ACCESS_BORROW,), "catalog": (ACCESS_NONE, ACCESS_RESTRICTED)}


class _Partial(QObject):
    got = Signal(int, str, object, object)


class ExplorePage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        self.gen, self.page, self.loaded = 0, 1, False
        self.cancel = threading.Event()
        self.groups: dict[str, list] = {}
        self.errors: dict[str, str] = {}
        self.more: dict[str, bool] = {}
        self.items: list = []
        self.current = None
        self._sig = _Partial()
        self._sig.got.connect(self._partial)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        col = QVBoxLayout()
        col.setContentsMargins(*PAGE_MARGINS)
        col.setSpacing(10)
        root.addLayout(col, 1)
        col.addWidget(PageHeader("Explorar", "Libros y cómics de dominio público, licencia libre y catálogos oficiales"))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.query = SearchEdit("Título, autor o tema (vacío: obras destacadas)")
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        self.field = QComboBox()
        self.field.addItem("En todo", "")
        self.field.addItem("Sólo autor", "author")
        row.addWidget(self.field)
        self.go = button("Buscar", "search", "Primary", self.search)
        row.addWidget(self.go)
        col.addLayout(row)
        filters = QHBoxLayout()
        filters.setSpacing(8)

        def combo(first, items):
            c = QComboBox()
            c.addItem(first, "")
            for k, n in items:
                c.addItem(n, k)
            c.activated.connect(lambda _i: self.search())
            filters.addWidget(c)
            return c

        self.lang = combo("Cualquier idioma", LANGUAGE_GROUPS)
        self.ctype = combo("Cualquier tipo", CONTENT_TYPES.items())
        self.avail = combo("Cualquier disponibilidad", [(k, v[0]) for k, v in AVAILABILITY.items() if k != "config"])
        self.source = combo("Todas las fuentes", [])
        filters.addStretch()
        col.addLayout(filters)
        self.bar = QProgressBar()
        self.bar.setObjectName("Thin")
        self.bar.hide()
        col.addWidget(self.bar)
        self.status = label("", "Muted", wrap=True)
        col.addWidget(self.status)
        self.warn = Banner(kind="warn")
        self.warn.hide()
        col.addWidget(self.warn)
        self.stack = QStackedWidget()
        self.grid = CoverGrid()
        self.grid.activated_item.connect(lambda it: self.show_item(it.key))
        self.empty = EmptyState("explore", "", "")
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.empty)
        col.addWidget(self.stack, 1)
        self.more_btn = button("Cargar más resultados", "down", None, self.load_more)
        self.more_btn.hide()
        col.addWidget(self.more_btn, 0, Qt.AlignHCenter)
        root.addWidget(self._panel())
        ui.covers.ready.connect(self._cover)
        ui.sourcesChanged.connect(self._sources)
        ui.showOnline.connect(self.show_work)
        self._sources()

    # ------------------------------------------------------------------ búsqueda
    def _sources(self):
        cur = self.source.currentData()
        self.source.clear()
        self.source.addItem("Todas las fuentes", "")
        for s in sorted(self.ctx.registry.all(), key=lambda s: s.name.casefold()):
            if self.ctx.registry.usable(s.id):
                self.source.addItem(s.name, s.id)
        self.source.setCurrentIndex(max(0, self.source.findData(cur)))

    def on_show(self):
        if not self.loaded:
            self.search()

    def _ids(self) -> list[str]:
        if self.source.currentData():
            return [self.source.currentData()]
        av = self.avail.currentData() or None
        srcs = self.ctx.registry.select(True, self.ctype.currentData() or None, self.lang.currentData() or None,
                                        None if av == "catalog" else av)
        return [s.id for s in srcs if self.ctx.registry.usable(s.id)]

    def filters(self) -> dict:
        f = {}
        lang = self.lang.currentData()
        if lang in LANGUAGE_NAMES:
            f["languages"] = [lang]
        if self.field.currentData():
            f["field"] = self.field.currentData()
        if self.ctype.currentData():
            f["content_types"] = [self.ctype.currentData()]
        return f

    def search(self):
        self.loaded, self.page = True, 1
        self.groups, self.errors, self.more, self.items = {}, {}, {}, []
        self.hide_panel()
        self._run(self._ids())

    def load_more(self):
        ids = [k for k, v in self.more.items() if v]
        self.page += 1
        self._run(ids)

    def _run(self, ids: list[str]):
        self.cancel.set()
        self.cancel = threading.Event()
        self.gen += 1
        gen, q, page, filters, cancel = self.gen, self.query.text().strip(), self.page, self.filters(), self.cancel
        self.more = {}
        self.more_btn.hide()
        self.warn.hide()
        self.pending = set(ids)
        if not ids:
            self._show()
            return
        self.bar.setRange(0, 0)
        self.bar.show()
        self._show()
        reg = self.ctx.registry

        def job():
            return reg.global_search(q, ids, page, filters=filters, cancel=cancel,
                                     on_partial=lambda sid, items, err: self._sig.got.emit(gen, sid, items, err))

        run_bg(job, lambda r: self._done(gen, r), lambda e: self._failed(gen, e))

    def _partial(self, gen: int, sid: str, items, err):
        if gen != self.gen:
            return
        self.pending.discard(sid)
        if err:
            self.errors[sid] = err
        else:
            self.groups.setdefault(sid, []).extend(items)
        self._show()

    def _done(self, gen: int, res):
        if gen != self.gen:
            return
        self.pending.clear()
        self.errors.update(res.errors)
        self.more = res.has_next
        self.bar.hide()
        self._show()

    def _failed(self, gen: int, text: str):
        if gen == self.gen:
            self.pending.clear()
            self.bar.hide()
            self.status.setText(f"La búsqueda falló: {text}")

    def _show(self):
        # Se intercalan las fuentes para que ninguna monopolice el principio de la lista
        merged = merge_results(list(self.groups.values()))
        by = {}
        for w in merged:
            by.setdefault(w.source_id, []).append(w)
        mixed = [lst[i] for i in range(max(map(len, by.values()), default=0)) for lst in by.values() if i < len(lst)]
        want = FILTER_ACCESS.get(self.avail.currentData())
        lang, ct = self.lang.currentData(), self.ctype.currentData()

        def ok(w):
            if want and w.access not in want:
                return False
            if lang in LANGUAGE_NAMES and w.language and lang != w.language and lang not in (w.extra.get("languages") or ()):
                return False
            return not (ct and w.extra.get("content_type") and w.extra["content_type"] != ct)

        self.items = [w for w in mixed if ok(w)]
        self.cards = {}
        grid = []
        for i, w in enumerate(self.items):
            it = GridItem(i, w.title, " · ".join(str(x) for x in (w.author, w.extra.get("year")) if x), self.ui.covers.request(w, (w.source_id, w.key)),
                          badge=ACCESS_NAMES.get(w.access, ""), corner=self._name(w.source_id),
                          badge_kind={"ok": "ok", "accent": "accent"}.get(ACCESS_BADGE.get(w.access, ""), "muted"),
                          kind={"book": "Libro", "comic": "Cómic"}.get(w.extra.get("content_type", "book"), "Obra"),
                          tooltip=f"{w.title}\n{w.author or ''}".strip())
            self.cards[(w.source_id, w.key)] = it
            grid.append(it)
        pos = self.grid.verticalScrollBar().value()
        self.grid.set_items(grid)
        self.grid.verticalScrollBar().setValue(pos)
        n = len(self.items)
        waiting = f" · esperando a {', '.join(self._name(s) for s in sorted(self.pending))}" if self.pending else ""
        self.status.setText(f"{n} resultado{'s' if n != 1 else ''} de {len(self.groups)} fuente{'s' if len(self.groups) != 1 else ''}{waiting}")
        errs = {k: v for k, v in self.errors.items() if v != "Búsqueda cancelada"}
        self.warn.set_text("Sin respuesta de: " + "; ".join(f"{html.escape(self._name(k))} ({html.escape(v)})" for k, v in errs.items()))
        self.warn.setVisible(bool(errs))
        self.more_btn.setVisible(not self.pending and any(self.more.values()))
        if not n:
            if self.pending:
                self.empty.set_texts("Buscando…", "Cada fuente responde a su ritmo.")
            elif not self.groups and not errs:
                self.empty.set_texts("Ninguna fuente encaja", "Ninguna fuente activa cumple esos filtros. Cámbialos o activa más en Fuentes.")
            else:
                self.empty.set_texts("Sin resultados", "Prueba con otras palabras o quita algún filtro.")
        self.stack.setCurrentIndex(0 if n else 1)

    def _name(self, sid: str) -> str:
        s = self.ctx.registry.get(sid)
        return s.name if s else sid

    def _cover(self, token, path: str):
        it = getattr(self, "cards", {}).get(token) if isinstance(token, tuple) else None
        if it is not None:
            it.cover = path
            self.grid.model_.refresh_item(it)
        if self.current and token == (self.current.source_id, self.current.key):
            self.p_cover.set_cover(path)

    # ------------------------------------------------------------------ ficha
    def _panel(self) -> QFrame:
        self.panel = QFrame()
        self.panel.setObjectName("SidePanel")
        self.panel.setFixedWidth(372)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setContentsMargins(18, 10, 10, 0)
        self.p_source = label("", "Eyebrow")
        head.addWidget(self.p_source, 1)
        head.addWidget(tool("close", "Cerrar la ficha", self.hide_panel))
        lay.addLayout(head)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.p = QVBoxLayout(body)
        self.p.setContentsMargins(18, 6, 18, 18)
        self.p.setSpacing(10)
        area.setWidget(body)
        lay.addWidget(area, 1)
        self.panel.hide()
        return self.panel

    def hide_panel(self):
        self.current = None
        self.panel.hide()

    def show_item(self, i: int):
        self.show_work(self.items[i])

    def show_work(self, w):
        self.current = w
        self._fill(w, None)
        self.panel.show()
        src = self.ctx.registry.get(w.source_id)
        if src is None:
            return

        def load():
            full = src.get_work(w.key)
            return full, (src.get_formats(w.key) if full.downloadable else [])

        run_bg(load, lambda r: self._full(w, r), lambda e: self._fill(w, [], e) if self.current is w else None)

    def _full(self, w, result):
        if self.current is not w:
            return
        full, formats = result
        for k, v in vars(w).items():                      # la ficha completa no pierde datos que sólo venían en la lista
            if k != "extra" and getattr(full, k) in (None, "", []):
                setattr(full, k, v)
        full.extra = {**w.extra, **{k: v for k, v in full.extra.items() if v not in (None, "", [])}}
        self.current = full
        self._fill(full, formats)

    def _fill(self, w, formats, err: str | None = None):
        clear_layout(self.p)
        self.p_source.setText(self._name(w.source_id).upper())
        self.p_cover = CoverLabel(180, 258, 8)
        self.p_cover.set_placeholder(w.title, "Libro" if w.extra.get("content_type", "book") == "book" else "Cómic")
        self.p_cover.set_cover(self.ui.covers.request(w, (w.source_id, w.key)))
        self.p.addWidget(self.p_cover, 0, Qt.AlignHCenter)
        self.p.addWidget(label(html.escape(w.title), "H2", wrap=True))
        if w.author:
            self.p.addWidget(label(html.escape(w.author), "Muted", wrap=True))
        tags = FlowLayout(6)
        tags.addWidget(status_badge(ACCESS_NAMES.get(w.access, "Solo catálogo"), ACCESS_BADGE.get(w.access, "")))
        langs = w.extra.get("languages") or ([w.language] if w.language else [])
        for x in [LANGUAGE_NAMES.get(l, l) for l in langs[:4]] + [str(w.extra[k]) for k in ("year", "publisher") if w.extra.get(k)]:
            tags.addWidget(status_badge(x if len(x) < 40 else x[:39] + "…"))
        self.p.addLayout(tags)
        if err:
            self.p.addWidget(Banner(html.escape(err), "warn"))
        mine = self.ctx.works.by_source(w.source_id, w.key)
        if mine:
            self.p.addWidget(Banner("Ya está en tu biblioteca.", "info", "check"))
            self.p.addWidget(button("Ver en mi biblioteca", "library", None, lambda: self.ui.showWork.emit(mine.id)))
        if w.downloadable:
            if formats is None:
                self.p.addWidget(label("Consultando los formatos disponibles…", "Faint"))
            for f in formats or []:
                text = f"Descargar {f.label}".replace("&", "&&") + (f" · {human_size(f.size)}" if f.size else "")
                self.p.addWidget(button(text, "download", "Primary" if f.recommended else None, lambda _c=False, f=f: self.download(w, f), f.note or None))
            if formats == [] and not err:
                self.p.addWidget(label("La fuente no ofrece ahora ningún archivo compatible.", "Muted", wrap=True))
        else:
            self.p.addWidget(label(ACCESS_TEXT.get(w.access, ""), "Muted", wrap=True))
        if w.url:
            name = {ACCESS_BORROW: "Ir al préstamo oficial", ACCESS_EXTERNAL: "Leer en la web oficial"}.get(w.access, "Abrir la página oficial")
            self.p.addWidget(button(name, "external", None, lambda: QDesktopServices.openUrl(QUrl(w.url))))
        if w.extra.get("license"):
            self.p.addWidget(label(f"Licencia: {html.escape(str(w.extra['license']))}", "Faint", wrap=True))
        if w.description:
            d = label(html.escape(w.description), "Desc", wrap=True)
            d.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.p.addWidget(d)
        if w.genres:
            self.p.addWidget(label(html.escape(" · ".join(w.genres[:10])), "Faint", wrap=True))
        alts = w.extra.get("alternatives") or []
        if alts:
            self.p.addWidget(label("También en", "H3"))
            for a in alts:
                self.p.addWidget(button(f"{self._name(a.source_id)} · {ACCESS_NAMES.get(a.access)}".replace("&", "&&"), "globe", "Ghost",
                                        lambda _c=False, a=a: self.show_work(a)), 0, Qt.AlignLeft)
        self.p.addStretch()

    def download(self, w, fmt):
        def done(wid):
            self.ui.libraryChanged.emit()
            self.ui.toast.emit(f"«{w.title}» ya está en tu biblioteca")
            if self.current is w:
                self._fill(w, [fmt])
        try:
            self.ctx.downloads.enqueue(w, fmt, done)
        except Exception as exc:  # noqa: BLE001
            self.ui.toast.emit(str(exc))
            return
        self.ui.toast.emit("Descarga añadida. Puedes seguirla en Descargas.")
