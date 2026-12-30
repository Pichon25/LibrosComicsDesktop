"""Optimizador para tinta electrónica: perfil, comparación antes/después, estimación y proceso por lotes."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QScrollArea, QSpinBox,
                               QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget)

from app.optimizer.engine import optimize_image_bytes
from app.optimizer.params import BALANCED, BUILTIN_PROFILES, CUSTOM, ORIGINAL, PROFILE_DESCRIPTIONS
from app.services.covers import load_rgb
from app.services.exporter import BOOK_OUT, COMIC_OUT, ExportOptions
from app.utils.files import human_size
from ui.components.bg import run_bg
from ui.components.image_view import ImageView
from ui.components.profile_editor import ProfileEditor
from ui.components.widgets import Banner, EmptyState, PageHeader, button, confirm, error, info, label, open_folder
from ui.styles.theme import PAGE_MARGINS


class OptimizerPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctx, self.works, self.pages, self.token = ui, ui.ctx, [], [], 0
        root = QVBoxLayout(self)
        root.setContentsMargins(*PAGE_MARGINS)
        root.setSpacing(10)
        head = PageHeader("Optimizador", "Adapta las páginas a la pantalla de tu lector. Siempre crea archivos nuevos.")
        head.add(button("Elegir obras…", "plus", None, self._pick))
        root.addWidget(head)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.stack.addWidget(EmptyState("optimize", "Elige qué optimizar", "Reduce el tamaño de tus cómics y ajusta las imágenes de tus EPUB a "
                                        "una pantalla de tinta electrónica, sin tocar los originales.", "Elegir obras…", self._pick))
        body = QWidget()
        self.stack.addWidget(body)
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        left = QVBoxLayout()
        lay.addLayout(left)
        self.list = QListWidget()
        self.list.setFixedWidth(320)
        self.list.currentRowChanged.connect(self._work_changed)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(button("Quitar", "close", "Ghost", self._drop))
        row.addWidget(button("Vaciar", "trash", "Ghost", lambda: self.set_works([])))
        row.addStretch()
        left.addLayout(row)
        left.addWidget(label("Perfil", "H3"))
        self.profile = QComboBox()
        left.addWidget(self.profile)
        self.desc = label("", "Muted", wrap=True)
        self.desc.setFixedWidth(320)
        left.addWidget(self.desc)
        self.estimate_lbl = label("", "H3", wrap=True)
        left.addWidget(self.estimate_lbl)
        self.est_btn = button("Estimar el tamaño final", "compare", None, self._estimate, "Procesa unas páginas de muestra de cada cómic")
        left.addWidget(self.est_btn)
        fmts = QHBoxLayout()
        self.cfmt, self.bfmt = QComboBox(), QComboBox()
        for k in ("cbz", "pdf"):
            self.cfmt.addItem(COMIC_OUT[k], k)
        for k in ("kepub", "epub"):
            self.bfmt.addItem(BOOK_OUT[k], k)
        fmts.addWidget(label("Cómics", "Faint"))
        fmts.addWidget(self.cfmt, 1)
        fmts.addWidget(label("Libros", "Faint"))
        fmts.addWidget(self.bfmt, 1)
        left.addLayout(fmts)
        self.run_btn = button("Optimizar…", "optimize", "Primary", self._run)
        left.addWidget(self.run_btn)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        cmp_ = QWidget()
        cl = QVBoxLayout(cmp_)
        cl.setContentsMargins(0, 10, 0, 0)
        bar = QHBoxLayout()
        bar.addWidget(label("Página", "Muted"))
        self.page = QSpinBox()
        self.page.setMinimum(1)
        self.page.setKeyboardTracking(False)
        self.page.valueChanged.connect(lambda _v: self._compare())
        bar.addWidget(self.page)
        self.cmp_info = label("", "Muted")
        bar.addWidget(self.cmp_info, 1)
        bar.addWidget(button("Ajustar", "fit_screen", "Ghost", lambda: self.before.fit()))
        bar.addWidget(button("100 %", "zoom_in", "Ghost", lambda: self.before.set_zoom(1.0)))
        cl.addLayout(bar)
        split = QSplitter(Qt.Horizontal)
        self.before, self.after = ImageView(), ImageView()
        self.before.link(self.after)
        for name, v in (("Original", self.before), ("Optimizada", self.after)):
            w = QWidget()
            vl = QVBoxLayout(w)
            vl.setContentsMargins(0, 0, 0, 0)
            vl.addWidget(label(name, "Eyebrow"))
            vl.addWidget(v, 1)
            split.addWidget(w)
        cl.addWidget(split, 1)
        self.book_note = Banner("En los libros se ajustan sólo las imágenes interiores. El texto, el índice, los metadatos y la estructura "
                                "no cambian, y se comprueba que el EPUB sigue siendo válido.")
        self.book_note.hide()
        cl.addWidget(self.book_note)
        self.tabs.addTab(cmp_, "Antes y después")
        edit = QWidget()
        el = QVBoxLayout(edit)
        eb = QHBoxLayout()
        self.edit_note = label("", "Muted", wrap=True)
        eb.addWidget(self.edit_note, 1)
        eb.addWidget(button("Guardar como…", "check", None, self._save_as))
        self.del_btn = button("Eliminar perfil", "trash", "Ghost", self._delete)
        eb.addWidget(self.del_btn)
        el.addLayout(eb)
        self.editor = ProfileEditor()
        self.editor.changed.connect(self._params_changed)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.editor)
        el.addWidget(area, 1)
        self.tabs.addTab(edit, "Ajustes del perfil")
        self.profile.activated.connect(lambda _i: self._profile_changed())
        self._profiles(BALANCED)

    # ------------------------------------------------------------------ perfiles
    def _profiles(self, select: str):
        self.profile.clear()
        for n in self.ctx.exporter.profile_names():
            if n != ORIGINAL:
                self.profile.addItem(n, n)
        self.profile.setCurrentIndex(max(0, self.profile.findData(select)))
        self._profile_changed()

    def _profile_changed(self):
        n = self.profile.currentData()
        self.editor.set_params(self.ctx.exporter.profile(n))
        fixed = n in BUILTIN_PROFILES and n != CUSTOM
        self.editor.set_read_only(fixed)
        self.edit_note.setText("Perfil incluido: guárdalo con otro nombre para cambiarlo." if fixed else "Los cambios se guardan solos.")
        self.del_btn.setVisible(n not in BUILTIN_PROFILES)
        self.desc.setText(PROFILE_DESCRIPTIONS.get(n, "Perfil propio."))
        self.estimate_lbl.setText("")
        self._compare()

    def _params_changed(self):
        n = self.profile.currentData()
        if n in BUILTIN_PROFILES and n != CUSTOM:
            return
        self.ctx.profiles.save(n, self.editor.params().to_dict())
        self.estimate_lbl.setText("")
        self._compare()

    def _save_as(self):
        n, ok = QInputDialog.getText(self, "Guardar el perfil", "Nombre del perfil:")
        n = n.strip()
        if not ok or not n:
            return
        if n in BUILTIN_PROFILES:
            error(self, "Nombre reservado", "Ese nombre es de un perfil incluido. Elige otro.")
            return
        self.ctx.profiles.save(n, self.editor.params().to_dict())
        self._profiles(n)

    def _delete(self):
        n = self.profile.currentData()
        if confirm(self, "Eliminar perfil", f"¿Eliminar el perfil «{n}»?", "Eliminar", True):
            self.ctx.profiles.delete(n)
            self._profiles(BALANCED)

    # ------------------------------------------------------------------ obras
    def _pick(self):
        from ui.pages.collections import PickWorksDialog
        d = PickWorksDialog(self.ui, {w.id for w in self.works}, self, "Elegir obras")
        if d.exec():
            self.set_works([w.id for w in self.works] + d.ids)

    def set_works(self, ids: list[int]):
        self.works = [w for w in self.ctx.works.many(ids) if any(f.exists for f in w.files)]
        self.list.blockSignals(True)
        self.list.clear()
        for w in self.works:
            f = self.ctx.exporter.source_file(w, "cbz" if w.is_comic else "epub")
            it = QListWidgetItem(f"{w.title}\n{w.form_name} · {human_size(f.size) if f else 'sin archivo'}")
            it.setToolTip(w.title)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.estimate_lbl.setText("")
        self.stack.setCurrentIndex(1 if self.works else 0)
        comics = [w for w in self.works if w.is_comic]
        self.est_btn.setVisible(bool(comics))
        self.cfmt.setEnabled(bool(comics))
        self.bfmt.setEnabled(len(comics) < len(self.works))
        if self.works:
            self.list.setCurrentRow(0)
            self._work_changed(0)

    def on_show(self):
        self.set_works([w.id for w in self.works])

    def _drop(self):
        r = self.list.currentRow()
        if r >= 0:
            self.set_works([w.id for i, w in enumerate(self.works) if i != r])

    def _work_changed(self, r: int):
        self.pages = []
        self.before.set_image(None)
        self.after.set_image(None)
        self.cmp_info.setText("")
        if not 0 <= r < len(self.works):
            return
        w = self.works[r]
        self.book_note.setVisible(not w.is_comic)
        self.page.setEnabled(w.is_comic)
        f = self.ctx.exporter.source_file(w, "cbz")
        if not w.is_comic or f is None:
            return

        def ready(pages):
            if 0 <= self.list.currentRow() < len(self.works) and self.works[self.list.currentRow()] is w:
                self.pages = pages
                self.page.blockSignals(True)
                self.page.setMaximum(len(pages))
                self.page.setSuffix(f" de {len(pages)}")
                self.page.setValue(min(2, len(pages)))
                self.page.blockSignals(False)
                self._compare()

        run_bg(lambda: self.ctx.library.pages(f), ready, self.cmp_info.setText)

    def _compare(self):
        if not self.pages:
            return
        self.token += 1
        token, p, params = self.token, self.pages[self.page.value() - 1], self.editor.params()
        rtl = self.works[self.list.currentRow()].direction == "rtl"
        self.cmp_info.setText("Procesando…")

        def job():
            data = p.read_bytes()
            outs, _i = optimize_image_bytes(data, params, rtl, None, p.suffix)
            return load_rgb(data), load_rgb(outs[0].data), len(data), sum(len(o.data) for o in outs), len(outs)

        def show(r):
            if token != self.token:
                return
            from ui.dialogs.cover_editor import pil_to_qimage
            a, b, na, nb, parts = r
            self.before.set_image(pil_to_qimage(a))
            self.after.set_image(pil_to_qimage(b))
            change = f"{100 * (na - nb) / na:.0f} % menos" if nb < na else "sin reducción"
            split = f" · se divide en {parts}" if parts > 1 else ""
            self.cmp_info.setText(f"{a.width}×{a.height}, {human_size(na)}  →  {b.width}×{b.height}, {human_size(nb)}  ({change}{split})")

        run_bg(job, show, lambda e: self.cmp_info.setText(f"No se puede procesar esta página: {e}") if token == self.token else None)

    # ------------------------------------------------------------------ proceso
    def _estimate(self):
        works, prof = list(self.works), self.profile.currentData()
        self.estimate_lbl.setText("Calculando…")
        self.est_btn.setEnabled(False)

        def done(r):
            self.est_btn.setEnabled(True)
            a, b = r
            pct = f" ({100 * (a - b) / a:.0f} % menos)" if a and b < a else ""
            self.estimate_lbl.setText(f"{human_size(a)} → unos {human_size(b)}{pct}")

        def fail(e):
            self.est_btn.setEnabled(True)
            self.estimate_lbl.setText(f"No se pudo estimar: {e}")

        self.ui.tasks.submit("estimate", f"Estimar {len(works)} obra(s)", lambda ctx: self.ctx.exporter.estimate(works, prof, ctx), done, fail)

    def _run(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta para los archivos optimizados", self.ui.get("export_dir") or "")
        if d:
            self.start(Path(d))

    def start(self, dest: Path):
        """Lanza la optimización de las obras elegidas en ``dest``."""
        self.ui.set("export_dir", str(dest))
        opt = ExportOptions(dest, self.cfmt.currentData(), self.bfmt.currentData(), profile=self.profile.currentData(), optimize_books=True)
        works = [self.ctx.works.get(w.id) for w in self.works]
        items = self.ctx.exporter.plan(works, opt)

        def done(rep):
            self.ui.toast.emit("Optimización terminada: " + rep.summary())
            if rep.errors:
                info(self.ui.window, "Algunas obras no se pudieron optimizar", rep.summary(), "\n".join(rep.errors))
            elif rep.files:
                open_folder(rep.files[0].parent)

        return self.ui.tasks.submit("optimize", f"Optimizar {len(items)} obra(s) · {opt.profile}",
                                    lambda ctx: self.ctx.exporter.run(items, opt, ctx, "optimize"), done,
                                    lambda e: self.ui.toast.emit(f"La optimización falló: {e}"))
