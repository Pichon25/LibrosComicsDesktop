"""Buscador global: bibliotecas digitales, tiendas, catálogos, foros y la biblioteca propia, con su disponibilidad real."""
from __future__ import annotations

import html
import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMenu, QProgressBar, QScrollArea, QStackedWidget, QVBoxLayout,
                               QWidget)

from app.services.links import DANGEROUS, GONE, LINK_NAMES, OK, SUSPICIOUS, assess
from app.sources.base import (ACCESS_BORROW, ACCESS_BROKEN, CONTENT_TYPES, CT_BOOK, KIND_CATALOG, KIND_COMMUNITY, KIND_LIBRARY, KIND_LOCAL, KIND_PLUGIN,
                              KIND_REPOSITORY, KIND_STORE, KIND_TELEGRAM, KINDS, LANGUAGE_NAMES, STATES)
from app.sources.directory import external
from app.sources.query import FIELDS, SearchQuery
from app.sources.registry import LANGUAGE_GROUPS, merge_results
from app.utils.files import human_size
from ui.components.bg import run_bg
from ui.components.cover_grid import CoverGrid, GridItem
from ui.components.icons import icon
from ui.components.widgets import (Banner, Card, CoverLabel, EmptyState, FlowLayout, PageHeader, SearchEdit, SegmentBar, button, clear_layout, label,
                                   status_badge, tool)
from ui.styles.theme import PAGE_MARGINS

DOWNLOAD_STATES = ("public_domain", "open_license", "free")
# Lo que se puede leer va antes que lo que sólo se nombra; las conversaciones, al final
KIND_ORDER = {KIND_LOCAL: 0, KIND_LIBRARY: 1, KIND_REPOSITORY: 1, KIND_PLUGIN: 1, KIND_CATALOG: 2, KIND_STORE: 2, KIND_COMMUNITY: 4, KIND_TELEGRAM: 4}
BROWSE = (KIND_LIBRARY, KIND_REPOSITORY, KIND_PLUGIN)          # sin texto sólo se piden obras destacadas a quien las tiene
ADVANCED = [("title", "author", "isbn"), ("publisher", "series", "collection"), ("volume", "number", "year"), ("genre",)]
HINTS = {"isbn": "10 o 13 cifras", "volume": "Ej.: 3", "number": "Ej.: 12", "year": "Ej.: 1998"}


def open_url(url: str) -> None:
    if url.lower().startswith(("http://", "https://")):
        QDesktopServices.openUrl(QUrl(url))


class _Partial(QObject):
    got = Signal(int, str, object, object)


class ExplorePage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx = ui, ui.ctx
        self.gen, self.page, self.loaded = 0, 1, False
        self.cancel = threading.Event()
        self.pending: set[str] = set()
        self.groups: dict[str, list] = {}
        self.errors: dict[str, str] = {}
        self.skipped: dict[str, str] = {}
        self.more: dict[str, bool] = {}
        self.items: list = []
        self.current = None
        self.sq = SearchQuery()
        self._sig = _Partial()
        self._sig.got.connect(self._partial)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        col = QVBoxLayout()
        col.setContentsMargins(*PAGE_MARGINS)
        col.setSpacing(10)
        root.addLayout(col, 1)
        head = PageHeader("Buscador global", "Bibliotecas digitales, tiendas, catálogos y comunidades de lectura")
        self.view = SegmentBar([("list", "Lista"), ("grid", "Portadas")])
        self.view.changed.connect(self._view)
        head.add(self.view)
        col.addWidget(head)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.query = SearchEdit("Título, autor, serie o ISBN (vacío: obras destacadas)")
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        self.adv_btn = button("Más campos", "filter", None, self._toggle_advanced, "Editorial, serie, tomo, número, género, año…")
        self.adv_btn.setCheckable(True)
        row.addWidget(self.adv_btn)
        self.go = button("Buscar", "search", "Primary", self.search)
        row.addWidget(self.go)
        col.addLayout(row)
        col.addWidget(self._advanced())
        filters = FlowLayout(8)                          # con la ficha abierta pasan a dos líneas

        def combo(first, items, again=False):
            c = QComboBox()
            c.addItem(first, "")
            for k, n in items:
                c.addItem(n, k)
            c.activated.connect(lambda _i: self.search() if again else self._show())
            filters.addWidget(c)
            return c

        self.ctype = combo("Todo", CONTENT_TYPES.items(), True)
        self.lang = combo("Cualquier idioma", LANGUAGE_GROUPS, True)
        self.kind = combo("Cualquier tipo de fuente", KINDS.items(), True)
        self.source = combo("Todas las fuentes", [], True)
        self.source.setMaximumWidth(230)
        self.avail = combo("Cualquier disponibilidad", [("download", "Se puede descargar"), *[(k, v[0]) for k, v in STATES.items() if k != "local"]])
        col.addLayout(filters)
        self.bar = QProgressBar()
        self.bar.setObjectName("Thin")
        self.bar.hide()
        col.addWidget(self.bar)
        line = QHBoxLayout()
        self.status = label("", "Muted", wrap=True)
        line.addWidget(self.status, 1)
        self.found_btn = button("", "sparkle", "Ghost", lambda: self.ui.navigate.emit("sources:found"))
        self.found_btn.hide()
        line.addWidget(self.found_btn)
        self.web = button("Buscar en otras webs", "external", "Ghost", self._web_menu, "Tiendas y bibliotecas que sólo se pueden consultar en el navegador")
        line.addWidget(self.web)
        col.addLayout(line)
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
        self.view.set_current(ui.get("explore_view"))
        self.grid.set_list_mode(self.view.current() == "list")
        self._sources()

    # ------------------------------------------------------------------ búsqueda
    def _advanced(self) -> Card:
        self.adv = Card()
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.fields: dict[str, QLineEdit] = {}
        for r, names in enumerate(ADVANCED):
            for c, k in enumerate(names):
                e = QLineEdit()
                e.setPlaceholderText(HINTS.get(k, ""))
                e.returnPressed.connect(self.search)
                e.setAccessibleName(FIELDS[k])
                grid.addWidget(label(FIELDS[k], "Muted"), r, c * 2)
                grid.addWidget(e, r, c * 2 + 1)
                grid.setColumnStretch(c * 2 + 1, 1)
                self.fields[k] = e
        grid.addWidget(button("Vaciar campos", "close", "Ghost", self._clear_fields), len(ADVANCED) - 1, 5, Qt.AlignRight)
        self.adv.lay.addLayout(grid)
        self.adv.hide()
        return self.adv

    def _toggle_advanced(self):
        self.adv.setVisible(self.adv_btn.isChecked())
        if self.adv_btn.isChecked():
            self.fields["title"].setFocus()

    def _clear_fields(self):
        for e in self.fields.values():
            e.clear()

    def _view(self, k: str):
        self.ui.set("explore_view", k)
        self.grid.set_list_mode(k == "list")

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
        reg, kind = self.ctx.registry, self.kind.currentData() or None
        srcs = [s for s in reg.select(True, self.ctype.currentData() or None, self.lang.currentData() or None, kind=kind) if reg.usable(s.id)]
        if self.sq.empty and not kind:
            srcs = [s for s in srcs if reg.kind_of(s.id) in BROWSE]
        return [s.id for s in srcs]

    def filters(self) -> dict:
        f = {}
        lang = self.lang.currentData()
        if lang in LANGUAGE_NAMES:
            f["languages"] = [lang]
        if self.ctype.currentData():
            f["content_types"] = [self.ctype.currentData()]
        return f

    def search(self):
        try:                                             # los campos ocultos no cuentan: nadie los vería
            extra = {k: e.text() for k, e in self.fields.items()} if self.adv_btn.isChecked() else {}
            self.sq = SearchQuery.make(text=self.query.text(), **extra)
        except ValueError as exc:
            self.warn.set_text(html.escape(str(exc)))
            self.warn.show()
            return
        self.loaded, self.page = True, 1
        self.groups, self.errors, self.skipped, self.more, self.items = {}, {}, {}, {}, []
        self.found_btn.hide()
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
        gen, sq, page, filters, cancel = self.gen, self.sq, self.page, self.filters(), self.cancel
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
            return reg.global_search(sq.main, ids, page, filters=filters, cancel=cancel, sq=sq,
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
        self.skipped.update(res.skipped)
        self.more = res.has_next
        self.bar.hide()
        self._show()
        posts = [w for g in self.groups.values() for w in g if w.extra.get("post")]
        if posts:                                        # sitios y canales que mencionan: se anotan, no se abren
            run_bg(lambda: self.ctx.discovery.from_results(posts), lambda n: self._found(gen, n), lambda _e: None)

    def _found(self, gen: int, n: int):
        if gen == self.gen and n:
            self.found_btn.setText(f"{n} sitio{'s' if n != 1 else ''} por validar")
            self.found_btn.show()

    def _failed(self, gen: int, text: str):
        if gen == self.gen:
            self.pending.clear()
            self.bar.hide()
            self.status.setText(f"La búsqueda falló: {text}")

    def _wanted(self, w) -> bool:
        want, lang, ct = self.avail.currentData(), self.lang.currentData(), self.ctype.currentData()
        if want and w.state != want and not (want == "download" and w.state in DOWNLOAD_STATES):
            return False
        if lang in LANGUAGE_NAMES and w.language and lang != w.language and lang not in (w.extra.get("languages") or ()):
            return False
        return not (ct and w.extra.get("content_type") and w.extra["content_type"] != ct)

    def _show(self):
        reg = self.ctx.registry
        order = {sid: (KIND_ORDER.get(reg.kind_of(sid), 3), i) for i, sid in enumerate(s.id for s in reg.all())}
        groups = [[w for w in self.groups[sid] if self._wanted(w)] for sid in sorted(self.groups, key=lambda s: order.get(s, (9, 0)))]
        merged = merge_results(groups)
        rank = {}
        for w in merged:                                 # mejores coincidencias primero, alternando las fuentes
            score, kind = self.sq.score(w), order.get(w.source_id, (9, 0))[0]
            n = rank[(w.source_id, score)] = rank.get((w.source_id, score), -1) + 1
            w.extra["_rank"] = (kind == 4, score, kind != 0, w.state == "pending", n // 3, kind, n)
        self.items = sorted(merged, key=lambda w: w.extra["_rank"])
        self.cards = {}
        grid = []
        for i, w in enumerate(self.items):
            e, (name, _, style) = w.extra, STATES[w.state]
            who = [w.author, e.get("year"), LANGUAGE_NAMES.get(w.language), e.get("price")] if not e.get("post") else [w.author, e.get("community"), e.get("date")]
            alts = len(e.get("alternatives") or [])
            it = GridItem(i, w.title, " · ".join(str(x) for x in who if x), self.ui.covers.request(w, (w.source_id, w.key)), badge=name, corner=self._name(w.source_id),
                          badge_kind=style if style in ("ok", "accent", "warn") else "muted", text=" ".join((w.description or "").split())[:320],
                          note=f"y {alts} más" if alts else "", kind="Publicación" if e.get("post") else e.get("form_name") or
                          ("Libro" if e.get("content_type", CT_BOOK) == CT_BOOK else "Cómic"), tooltip=f"{w.title}\n{w.author or ''}".strip(), result=True)
            self.cards[(w.source_id, w.key)] = it
            grid.append(it)
        pos = self.grid.verticalScrollBar().value()
        self.grid.set_items(grid)
        self.grid.verticalScrollBar().setValue(pos)
        n, answered = len(self.items), len(self.groups)
        waiting = f" · esperando a {self._names(self.pending)}" if self.pending else ""
        skipped = f" · {len(self.skipped)} sin consultar" if self.skipped else ""
        self.status.setText(f"{n} resultado{'s' if n != 1 else ''} de {answered} fuente{'s' if answered != 1 else ''}{waiting}{skipped}")
        self.status.setToolTip("\n".join(f"{self._name(k)}: {v}" for k, v in self.skipped.items()))
        errs = {k: v for k, v in self.errors.items() if v != "Búsqueda cancelada"}
        self.warn.set_text("Sin respuesta de: " + "; ".join(f"{html.escape(self._name(k))} ({html.escape(v)})" for k, v in errs.items()))
        self.warn.setVisible(bool(errs))
        self.more_btn.setVisible(not self.pending and any(self.more.values()))
        if not n:
            if self.pending:
                self.empty.set_texts("Buscando…", "Cada fuente responde a su ritmo.")
            elif not self.groups and not errs:
                self.empty.set_texts("Ninguna fuente encaja", "Ninguna fuente activa admite esa búsqueda. Cambia los filtros o los campos, o activa más en Fuentes.")
            else:
                self.empty.set_texts("Sin resultados", "Prueba con otras palabras, quita algún filtro o busca en otras webs.")
        self.stack.setCurrentIndex(0 if n else 1)

    def _names(self, ids) -> str:
        names = sorted(self._name(s) for s in ids)
        return ", ".join(names[:3]) + (f" y {len(names) - 3} más" if len(names) > 3 else "")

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

    def web_menu(self, query: str | None = None) -> QMenu:
        """Webs que no admiten programas: se abren en el navegador, con la búsqueda hecha si la web lo permite."""
        q, ct = query if query is not None else self.sq.main or self.query.text().strip(), self.ctype.currentData()
        m, subs = QMenu(self), {}
        m.setToolTipsVisible(True)
        for e in external(ct in ("", None, CT_BOOK), ct != CT_BOOK):
            sub = subs.get(e.kind) or subs.setdefault(e.kind, m.addMenu(e.kind))
            a = sub.addAction(icon("external"), e.name if e.search and q else f"{e.name} (portada)")
            a.triggered.connect(lambda _c=False, u=e.link(q): open_url(u))
        return m

    def _web_menu(self):
        self.web_menu().exec(self.web.mapToGlobal(self.web.rect().bottomLeft()))

    # ------------------------------------------------------------------ ficha
    def _panel(self) -> QFrame:
        self.panel = QFrame()
        self.panel.setObjectName("SidePanel")
        self.panel.setFixedWidth(372)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.setContentsMargins(18, 10, 10, 0)
        self.p_source = label("", "Eyebrow", wrap=True)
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
        self.current, self.link, self.verdicts = w, None, {}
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
        self._verify(full, formats)

    def _verify(self, w, formats):
        """Comprueba en segundo plano que la página y los enlaces de la ficha existen."""
        ctx = self.ctx
        if (w.url or "").startswith("http"):
            run_bg(lambda: ctx.links.check(w.url), lambda r: self._link_checked(w, formats, r), lambda _e: None)
        for u in (w.extra.get("links") or [])[:10]:
            run_bg(lambda u=u: assess(u, ctx.links, ctx.registry), lambda v, u=u: self._assessed(w, formats, u, v), lambda _e: None)

    def _link_checked(self, w, formats, rep):
        if self.current is w:
            self.link = rep
            if rep.status in (GONE, DANGEROUS):
                w.extra["access"] = ACCESS_BROKEN
            self._fill(w, formats)

    def _assessed(self, w, formats, url: str, verdict):
        if self.current is w:
            self.verdicts[url] = verdict
            self._fill(w, formats)

    def _fill(self, w, formats, err: str | None = None):
        clear_layout(self.p)
        e, post, local = w.extra, bool(w.extra.get("post")), w.state == "local"
        self.p_source.setText(self._name(w.source_id).upper())
        self.p_cover = CoverLabel(180, 258, 8)
        self.p_cover.set_placeholder(w.title, "Publicación" if post else "Libro" if e.get("content_type", CT_BOOK) == CT_BOOK else "Cómic")
        self.p_cover.set_cover(self.ui.covers.request(w, (w.source_id, w.key)))
        self.p.addWidget(self.p_cover, 0, Qt.AlignHCenter)
        self.p_cover.setVisible(not post or bool(w.cover))
        self.p.addWidget(label(html.escape(w.title), "H2", wrap=True))
        if w.author:
            self.p.addWidget(label(html.escape(w.author), "Muted", wrap=True))
        name, text, style = STATES[w.state]
        tags = FlowLayout(6)
        tags.addWidget(status_badge(name, style))
        langs = e.get("languages") or ([w.language] if w.language else [])
        for x in [LANGUAGE_NAMES.get(l, l) for l in langs[:4]] + [str(e[k]) for k in ("price", "year", "date", "publisher", "form_name") if e.get(k)]:
            tags.addWidget(status_badge(x if len(x) < 40 else x[:39] + "…"))
        self.p.addLayout(tags)
        if e.get("community"):
            self.p.addWidget(label(html.escape(e["community"]), "Muted", wrap=True))
        if err:
            self.p.addWidget(Banner(html.escape(err), "warn"))
        self.p.addWidget(label(text, "Muted", wrap=True))
        if w.downloadable:
            if formats is None:
                self.p.addWidget(label("Consultando los formatos disponibles…", "Faint"))
            for f in formats or []:
                t = f"Descargar {f.label}".replace("&", "&&") + (f" · {human_size(f.size)}" if f.size else "")
                self.p.addWidget(button(t, "download", "Primary" if f.recommended else None, lambda _c=False, f=f: self.download(w, f), f.note or None))
            if formats == [] and not err:
                self.p.addWidget(label("La fuente no ofrece ahora ningún archivo compatible.", "Muted", wrap=True))
        self._library(w, post, local)
        if w.url:
            t = {"limited": "Ir al préstamo oficial" if w.access == ACCESS_BORROW else "Abrir la página original", "external": "Leer en la web oficial",
                 "store": "Ver en la tienda"}.get(w.state, "Abrir la publicación" if post else "Abrir la página original")
            self.p.addWidget(button(t, "external", None, lambda: open_url(w.url)))
            if self.link:
                good = self.link.status == OK
                self.p.addWidget(label(("Enlace comprobado: " if good else "Enlace: ") + html.escape(self.link.detail.lower() if good else self.link.detail),
                                       "Faint" if good or self.link.status == "blocked" else "WarnText", wrap=True))
        self._links(w)
        for n, u in e.get("official") or []:
            if u.startswith("http"):
                self.p.addWidget(button(n.replace("&", "&&"), "external", "Ghost", lambda _c=False, u=u: open_url(u)), 0, Qt.AlignLeft)
        if e.get("license"):
            self.p.addWidget(label(f"Licencia: {html.escape(str(e['license']))}", "Faint", wrap=True))
        if e.get("isbn"):
            self.p.addWidget(label(f"ISBN: {html.escape(str(e['isbn']))}", "Faint"))
        if w.description:
            d = label(html.escape(w.description).replace("\n", "<br>"), "Desc", wrap=True)
            d.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.p.addWidget(d)
        if w.genres:
            self.p.addWidget(label(html.escape(" · ".join(w.genres[:10])), "Faint", wrap=True))
        alts = e.get("alternatives") or []
        if alts:
            self.p.addWidget(label("También en", "H3"))
            for a in alts:
                self.p.addWidget(button(f"{self._name(a.source_id)} · {STATES[a.state][0]}".replace("&", "&&"), "globe", "Ghost",
                                        lambda _c=False, a=a: self.show_work(a)), 0, Qt.AlignLeft)
        self.p.addStretch()

    def _library(self, w, post: bool, local: bool):
        if post:
            return
        mine = self.ctx.works.get(w.extra["local_id"]) if local and w.extra.get("local_id") else self.ctx.works.by_source(w.source_id, w.key)
        if mine:
            self.p.addWidget(Banner("Está en tu biblioteca." if mine.files else "Está en tu biblioteca como ficha, sin archivo.", "info", "check"))
            self.p.addWidget(button("Ver en mi biblioteca", "library", None, lambda: self.ui.showWork.emit(mine.id)))
        elif not local and w.state != "unavailable":
            self.p.addWidget(button("Añadir a Mi biblioteca", "plus", None, lambda: self.add(w), "Guarda la ficha y la portada, sin ningún archivo"))

    def _links(self, w):
        links = w.extra.get("links") or []
        if not links:
            return
        self.p.addWidget(label("Enlaces que menciona", "H3"))
        for u in links[:10]:
            v = self.verdicts.get(u)
            c = Card(margins=(10, 8, 10, 8), spacing=5)
            c.lay.addWidget(label(html.escape(u if len(u) < 90 else u[:89] + "…").replace("/", "/\u200b"), "Faint", wrap=True))
            if v is None:
                c.lay.addWidget(label("Comprobando…", "Faint"))
            else:
                fake = type(w)(w.source_id, "", "", extra={"access": v.access})
                name, _, style = STATES[fake.state]
                row = FlowLayout(6)
                row.addWidget(status_badge(name, style))
                if v.report.status == SUSPICIOUS:
                    row.addWidget(status_badge(LINK_NAMES[SUSPICIOUS], "warn"))
                c.lay.addLayout(row)
                c.lay.addWidget(label(html.escape(v.reason), "Muted", wrap=True))
                if v.work is not None:
                    c.lay.addWidget(button("Ver la ficha", "book_open", None, lambda _c=False, x=v.work: self.show_work(x)), 0, Qt.AlignLeft)
                elif v.report.alive or v.report.status == SUSPICIOUS:
                    c.lay.addWidget(button("Abrir en el navegador", "external", "Ghost", lambda _c=False, u=u: open_url(u)), 0, Qt.AlignLeft)
            self.p.addWidget(c)
        if len(links) > 10:
            self.p.addWidget(label(f"Y {len(links) - 10} más en la publicación.", "Faint"))

    def add(self, w):
        def done(_wid):
            self.ui.libraryChanged.emit()
            self.ui.toast.emit(f"«{w.title}» se ha guardado como ficha, sin archivo")
            if self.current is w:
                self.show_work(w)
        run_bg(lambda: self.ctx.downloads.add_entry(w), done, lambda err: self.ui.toast.emit(f"No se pudo añadir: {err}"))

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
