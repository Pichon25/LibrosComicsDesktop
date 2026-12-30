"""Exportaciones: selección, opciones, vista previa de la estructura de carpetas e historial."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from app.exporters.pdf import PAGE_SIZES_MM, PdfOptions
from app.optimizer.params import ORIGINAL
from app.services.exporter import ARRANGE, BOOK_OUT, COMIC_OUT, FOLDERS, ExportOptions
from app.utils.files import human_size
from ui.components.widgets import (Banner, Card, EmptyState, PageHeader, button, clear_layout, format_ago, info, label, open_folder,
                                   status_badge)
from ui.styles.theme import PAGE_MARGINS

KINDS = {"export": "Exportación", "optimize": "Optimización", "conversion": "Conversión a CBZ"}


class ExportsPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx, self.works, self.items = ui, ui.ctx, [], []
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(10)
        head = PageHeader("Exportaciones", "Copias listas para tu Kobo, tu tableta o para compartir. Los originales no cambian.")
        head.add(button("Añadir obras…", "plus", None, self._pick))
        head.add(button("Añadir agrupación…", "collections", None, self._pick_group))
        root.addWidget(head)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._new_tab(), "Preparar")
        a = QScrollArea()
        a.setWidgetResizable(True)
        w = QWidget()
        self.hist = QVBoxLayout(w)
        self.hist.setContentsMargins(4, 12, 10, 12)
        self.hist.setSpacing(8)
        a.setWidget(w)
        self.tabs.addTab(a, "Historial")
        self._timer = QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self.preview)
        self.set_works([])

    def _new_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(16)
        left = QVBoxLayout()
        lay.addLayout(left, 2)
        self.sel_lbl = label("Obras", "H3")
        left.addWidget(self.sel_lbl)
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.InternalMove)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.setToolTip("Arrastra para cambiar el orden en los integrales")
        self.list.model().rowsMoved.connect(lambda *_a: self._moved())
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(button("Quitar", "close", "Ghost", self._drop))
        row.addWidget(button("Vaciar", "trash", "Ghost", lambda: self.set_works([])))
        row.addStretch()
        left.addLayout(row)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        box = QWidget()
        f = QFormLayout(box)
        f.setContentsMargins(2, 2, 12, 8)
        f.setVerticalSpacing(9)
        area.setWidget(box)
        lay.addWidget(area, 3)

        def combo(items, tip=""):
            c = QComboBox()
            for k, n in items:
                c.addItem(n, k)
            c.setToolTip(tip)
            c.activated.connect(lambda _i: self._changed())
            return c

        self.cfmt, self.bfmt = combo(COMIC_OUT.items()), combo(BOOK_OUT.items())
        self.profile = combo([(ORIGINAL, "Sin cambios")])
        self.optimize_books = QCheckBox("Ajustar también las imágenes de los EPUB")
        self.arrange = combo(ARRANGE.items())
        self.block = QSpinBox()
        self.block.setRange(2, 200)
        self.block.setValue(6)
        self.merge_title = QLineEdit()
        self.merge_title.setPlaceholderText("Nombre del integral (por defecto, el de la serie)")
        self.folders = combo(FOLDERS.items())
        self.root_ = QLineEdit()
        self.root_.setPlaceholderText("Opcional. Por ejemplo: Mi colección")
        self.exists = combo([("rename", "Guardar con otro nombre"), ("skip", "Saltar"), ("replace", "Reemplazar")])
        self.cover = QCheckBox("Llevar mis portadas personalizadas")
        self.cover.setChecked(True)
        self.dest = QLineEdit(self.ui.get("export_dir") or "")
        self.dest.setPlaceholderText("Elige una carpeta o la unidad de tu Kobo")
        dest = QHBoxLayout()
        dest.addWidget(self.dest, 1)
        dest.addWidget(button("Elegir…", "folder", None, self._browse))
        f.addRow("Cómics a", self.cfmt)
        f.addRow("Libros a", self.bfmt)
        f.addRow("Optimizar páginas", self.profile)
        f.addRow("", self.optimize_books)
        f.addRow("Cómics", self.arrange)
        f.addRow("Números por tomo", self.block)
        f.addRow("Título", self.merge_title)
        f.addRow("Carpetas", self.folders)
        f.addRow("Carpeta raíz", self.root_)
        f.addRow("Si ya existe", self.exists)
        f.addRow("", self.cover)
        self.pdf_page = combo([(k, k) for k in PAGE_SIZES_MM])
        self.pdf_size = QSpinBox()
        self.pdf_size.setRange(7, 24)
        self.pdf_size.setValue(11)
        self.pdf_size.setSuffix(" pt")
        self.pdf_nums = QCheckBox("Numerar las páginas")
        self.pdf_nums.setChecked(True)
        f.addRow("PDF: página", self.pdf_page)
        f.addRow("PDF: letra", self.pdf_size)
        f.addRow("", self.pdf_nums)
        f.addRow("Destino", dest)
        self.form = f

        right = QVBoxLayout()
        lay.addLayout(right, 4)
        right.addWidget(label("Así quedará", "H3"))
        self.tree = QPlainTextEdit()
        self.tree.setObjectName("Tree")
        self.tree.setReadOnly(True)
        self.tree.setLineWrapMode(QPlainTextEdit.NoWrap)
        right.addWidget(self.tree, 1)
        self.notes = Banner()
        self.notes.text.setTextFormat(Qt.RichText)
        right.addWidget(self.notes)
        end = QHBoxLayout()
        self.sum_lbl = label("", "Muted")
        end.addWidget(self.sum_lbl, 1)
        self.go = button("Exportar", "export", "Primary", self.start)
        end.addWidget(self.go)
        right.addLayout(end)
        for x in (self.root_, self.merge_title, self.dest):
            x.textChanged.connect(lambda _t: self._timer.start())
        self.block.valueChanged.connect(lambda _v: self._timer.start())
        self.optimize_books.toggled.connect(lambda _v: self._timer.start())
        return w

    # ------------------------------------------------------------------ selección
    def set_works(self, ids: list[int]):
        self.works = self.ctx.works.many(list(dict.fromkeys(ids)))
        self.list.clear()
        for w in self.works:
            it = QListWidgetItem(" · ".join(x for x in (w.title, w.numbering) if x))
            it.setData(Qt.UserRole, w.id)
            it.setToolTip(f"{w.form_name} · {w.authors}")
            self.list.addItem(it)
        self.tabs.setCurrentIndex(0)
        self._changed()

    def _moved(self):
        order = [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]
        self.works.sort(key=lambda w: order.index(w.id))
        self._timer.start()

    def _pick(self):
        from ui.pages.collections import PickWorksDialog
        d = PickWorksDialog(self.ui, {w.id for w in self.works}, self, "Elegir obras")
        if d.exec():
            self.set_works([w.id for w in self.works] + d.ids)

    def _pick_group(self):
        from ui.components.work_items import pick_group
        gid = pick_group(self.ui, parent=self)
        if gid:
            self.set_works([w.id for w in self.works] + self.group_ids(gid))

    def group_ids(self, gid: int) -> list[int]:
        """Obras de la agrupación y de las que contiene, en orden."""
        ids = [w.id for w in self.ctx.works.in_group(gid)]
        for g in self.ctx.groups.children(gid):
            ids += self.group_ids(g.id)
        return ids

    def _drop(self):
        gone = {it.data(Qt.UserRole) for it in self.list.selectedItems()}
        self.set_works([w.id for w in self.works if w.id not in gone])

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de destino", self.dest.text())
        if d:
            self.dest.setText(d)

    # ------------------------------------------------------------------ plan
    def options(self) -> ExportOptions:
        return ExportOptions(
            Path(self.dest.text().strip() or "."), self.cfmt.currentData(), self.bfmt.currentData(), self.arrange.currentData(),
            self.block.value(), self.folders.currentData(), self.root_.text(), self.merge_title.text(), self.profile.currentData(),
            self.optimize_books.isChecked(), self.cover.isChecked(), self.exists.currentData(),
            PdfOptions(page=self.pdf_page.currentData(), font_size=self.pdf_size.value(), page_numbers=self.pdf_nums.isChecked()))

    def _changed(self):
        comics, books = any(w.is_comic for w in self.works), any(not w.is_comic for w in self.works)
        show = {self.cfmt: comics, self.bfmt: books, self.profile: comics, self.arrange: comics,
                self.optimize_books: books and self.bfmt.currentData() in ("epub", "kepub"),
                self.block: comics and self.arrange.currentData() == "blocks",
                self.merge_title: comics and self.arrange.currentData() != "each"}
        pdf = books and self.bfmt.currentData() == "pdf"
        show |= {self.pdf_page: pdf, self.pdf_size: pdf, self.pdf_nums: pdf}
        for w, on in show.items():
            self.form.setRowVisible(w, bool(on))
        self.preview()

    def preview(self):
        opt = self.options()
        self.items = self.ctx.exporter.plan(self.works, opt) if self.works else []
        good = [i for i in self.items if not i.error]
        self.sel_lbl.setText(f"Obras ({len(self.works)})")
        self.tree.setPlainText(self.ctx.exporter.tree(self.items) if self.items else "Añade obras o una agrupación para ver aquí las carpetas y "
                               "los nombres\nde los archivos antes de empezar.")
        bad = [f"<b>{html.escape(i.rel.name)}</b>: {html.escape(i.error)}" for i in self.items if i.error]
        notes = [f"{html.escape(i.rel.name)}: {html.escape(i.note)}" for i in self.items if i.note]
        lines = (bad + notes)[:5]
        extra = len(bad) + len(notes) - len(lines)
        self.notes.set_text("<br>".join(lines) + (f"<br>…y {extra} avisos más" if extra > 0 else ""))
        self.notes.setVisible(bool(lines))
        size = sum(f.size for i in good for w in i.works for f in [self.ctx.exporter.source_file(w, i.format)] if f)
        self.sum_lbl.setText(f"{len(good)} archivo{'s' if len(good) != 1 else ''} · {human_size(size)} de origen" if self.items else "")
        self.go.setEnabled(bool(good) and bool(self.dest.text().strip()))
        self.go.setToolTip("" if self.dest.text().strip() else "Elige primero la carpeta de destino")

    def start(self):
        opt = self.options()
        dest = Path(self.dest.text().strip())
        if not dest.is_absolute():
            self.ui.toast.emit("Escribe la ruta completa de la carpeta de destino o elígela con el botón.")
            return None
        self.ui.set("export_dir", str(dest))
        self.works = [w for w in (self.ctx.works.get(w.id) for w in self.works) if w]
        items = self.ctx.exporter.plan(self.works, opt)

        def done(rep):
            self.ui.toast.emit("Exportación terminada: " + rep.summary())
            if self.isVisible():
                self.on_show()
            if rep.errors or rep.notes:
                info(self.ui.window, "Exportación terminada con avisos", rep.summary(), "\n".join(rep.errors + rep.notes))

        self.ui.toast.emit("Exportando en segundo plano…")
        return self.ui.tasks.submit("export", f"Exportar {len(items)} archivo(s)", lambda ctx: self.ctx.exporter.run(items, opt, ctx), done,
                                    lambda e: self.ui.toast.emit(f"La exportación falló: {e}"))

    # ------------------------------------------------------------------ historial
    def on_show(self):
        cur = self.profile.currentData()
        self.profile.clear()
        for n in self.ctx.exporter.profile_names():
            self.profile.addItem("Sin cambios" if n == ORIGINAL else n, n)
        self.profile.setCurrentIndex(max(0, self.profile.findData(cur)))
        clear_layout(self.hist)
        rows = self.ctx.outputs.recent()
        if not rows:
            self.hist.addWidget(EmptyState("export", "Aún no has exportado nada", "Aquí quedará el registro de exportaciones y conversiones."))
        else:
            bar = QHBoxLayout()
            bar.addStretch()
            bar.addWidget(button("Vaciar el historial", "check", "Ghost", lambda: (self.ctx.outputs.clear(), self.on_show()),
                                 "Los archivos exportados no se borran"))
            self.hist.addLayout(bar)
        for r in rows:
            c = Card(margins=(14, 8, 12, 8), spacing=2)
            top = QHBoxLayout()
            top.addWidget(label(html.escape(Path(r["path"]).name), "H3"), 1)
            here = Path(r["path"]).exists()
            top.addWidget(status_badge(KINDS.get(r["kind"], r["kind"]), "accent" if here else "off"))
            b = button("Mostrar", "folder", "Ghost", lambda _c=False, p=r["path"]: open_folder(Path(p).parent))
            b.setEnabled(Path(r["path"]).parent.exists())
            top.addWidget(b)
            c.lay.addLayout(top)
            size = human_size(r["bytes"]) + (f" (antes {human_size(r['source_bytes'])})" if r["source_bytes"] and r["bytes"] < r["source_bytes"] else "")
            c.lay.addWidget(label(html.escape(" · ".join(x for x in (size, format_ago(r["created_at"]), "" if here else "ya no está en esa carpeta",
                                                                    str(Path(r["path"]).parent)) if x)), "Faint", wrap=True))
            self.hist.addWidget(c)
        self.hist.addStretch()
