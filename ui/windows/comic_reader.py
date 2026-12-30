"""Lector de cómics: una página, doble, doble inteligente y tira vertical, en cualquier sentido de lectura."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (QComboBox, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView, QHBoxLayout, QInputDialog, QListView, QListWidget, QListWidgetItem, QMenu, QSlider,
                               QVBoxLayout, QWidget)

from app.readers import spreads as sp
from app.readers.page_loader import PageLoader, page_dimensions
from ui.components.bg import run_bg
from ui.components.widgets import ElideLabel, label, tool
from ui.styles.theme import C
from ui.windows.reader_base import ReaderBase

STRIP_W = 1000.0
FITS = {"screen": "Ajustar a la pantalla", "width": "Ajustar al ancho", "height": "Ajustar al alto", "original": "Tamaño original"}
HELP = """<b>Pasar página</b>: ← → · Espacio · AvPág / RePág · rueda del ratón · clic en los lados<br>
<b>Ir</b>: Inicio · Fin · G (a una página) · N / P (obra siguiente / anterior de la serie)<br>
<b>Modo</b>: 1 una página · 2 doble · 3 doble inteligente · 4 tira vertical · C portada sola<br>
<b>Ajuste</b>: S pantalla · W ancho · H alto · O tamaño original · + − 0 zoom (o Ctrl + rueda)<br>
<b>Otros</b>: R sentido de lectura · B marcador · M miniaturas · F11 pantalla completa · Tab barras · Esc salir"""


class _Canvas(QGraphicsView):
    def __init__(self, reader: "ComicReader"):
        super().__init__()
        self.reader = reader
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        self.setFocusPolicy(Qt.NoFocus)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setAlignment(Qt.AlignCenter)
        self.setFrameShape(QGraphicsView.NoFrame)
        self._press: QPoint | None = None

    def mousePressEvent(self, e):
        self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        press, self._press = self._press, None
        if press is None or e.button() != Qt.LeftButton or (e.position().toPoint() - press).manhattanLength() >= 6:
            return
        x = e.position().x() / max(1, self.viewport().width())
        r = self.reader
        r.left_action() if x < 0.3 else r.right_action() if x > 0.7 else r.set_bars(not r.top.isVisible())

    def wheelEvent(self, e):
        r, down = self.reader, e.angleDelta().y() < 0
        if e.modifiers() & Qt.ControlModifier:
            r.zoom_by(1 / 1.15 if down else 1.15)
            return
        sb = self.verticalScrollBar()
        if r.mode != sp.STRIP and (sb.maximum() == sb.minimum() or (sb.value() >= sb.maximum() if down else sb.value() <= sb.minimum())):
            r.next_page() if down else r.prev_page(to_bottom=True)
            return
        super().wheelEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.reader.view_resized()


class ComicReader(ReaderBase):
    def __init__(self, ui, work, file, locator: dict | None = None):
        super().__init__(ui, work, file)
        s = self.ctx.settings
        self.mode, self.fit = s.get("comic_mode"), s.get("comic_fit")
        self.cover_alone = bool(s.get("comic_cover_alone"))
        self.rtl = work.direction == "rtl"
        self.zoom, self.page = 1.0, 0
        self.pages, self.sizes, self.spreads = [], [], []
        self._end_warned = False
        self.loader, self.thumb_loader = PageLoader(12), PageLoader(400, 1, 190)
        self.loader.loaded.connect(self._loaded)
        self.thumb_loader.loaded.connect(self._thumb_loaded)
        self._strip: list = []
        self._build()
        start = locator if locator is not None else self.ctx.reading.get(work.id).get("locator") or {}
        if locator is None and work.status == "finished":
            start = {}
        run_bg(lambda: self.ctx.library.pages(file), lambda pages: self._open(pages, int(start.get("page", 0))), self._failed)

    # ------------------------------------------------------------------ interfaz
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.top = QWidget()
        self.top.setObjectName("ReaderBar")
        self.top.setAttribute(Qt.WA_StyledBackground, True)
        t = QHBoxLayout(self.top)
        t.setContentsMargins(10, 6, 10, 6)
        t.setSpacing(4)
        t.addWidget(tool("left", "Cerrar el lector (Esc)", self.close))
        self.title_lbl = ElideLabel(self.work.title, "H3")
        t.addWidget(self.title_lbl, 1)
        self.btn_thumbs = tool("thumbs", "Miniaturas (M)", self.toggle_thumbs, checkable=True)
        t.addWidget(self.btn_thumbs)
        self.mode_box = QComboBox()
        for k, n in sp.MODES.items():
            self.mode_box.addItem(n, k)
        self.mode_box.setToolTip("Modo de lectura (1 a 4)")
        self.mode_box.setFocusPolicy(Qt.ClickFocus)
        self.mode_box.activated.connect(lambda _i: (self.set_mode(self.mode_box.currentData()), self.setFocus()))
        t.addWidget(self.mode_box)
        self.btn_cover = tool("page", "Portada sola: las parejas empiezan tras la portada (C)", self.toggle_cover_alone, checkable=True)
        self.btn_dir = tool("swap", "Leer de derecha a izquierda (R)", self.toggle_direction, checkable=True)
        t.addWidget(self.btn_cover)
        t.addWidget(self.btn_dir)
        t.addSpacing(8)
        self.fit_btns = {}
        for k, ic, key in (("screen", "fit_screen", "S"), ("width", "fit_width", "W"), ("height", "fit_height", "H")):
            b = self.fit_btns[k] = tool(ic, f"{FITS[k]} ({key})", lambda _c=False, k=k: self.set_fit(k), checkable=True)
            t.addWidget(b)
        t.addWidget(tool("zoom_out", "Alejar (−)", lambda: self.zoom_by(1 / 1.2)))
        self.zoom_lbl = label("100 %", "Faint")
        self.zoom_lbl.setFixedWidth(46)
        self.zoom_lbl.setAlignment(Qt.AlignCenter)
        t.addWidget(self.zoom_lbl)
        t.addWidget(tool("zoom_in", "Acercar (+)", lambda: self.zoom_by(1.2)))
        t.addSpacing(8)
        self.btn_marks = tool("bookmark", "Marcadores (B añade uno)", lambda: self.show_bookmarks(self.btn_marks))
        t.addWidget(self.btn_marks)
        self.btn_more = tool("dots", "Más opciones", self._more)
        t.addWidget(self.btn_more)
        t.addWidget(tool("fullscreen", "Pantalla completa (F11)", self.toggle_fullscreen))
        root.addWidget(self.top)

        mid = QHBoxLayout()
        mid.setSpacing(0)
        self.thumbs = QListWidget()
        self.thumbs.setObjectName("FacetList")
        self.thumbs.setViewMode(QListView.IconMode)
        self.thumbs.setIconSize(QSize(96, 138))
        self.thumbs.setGridSize(QSize(118, 170))
        self.thumbs.setMovement(QListView.Static)
        self.thumbs.setResizeMode(QListView.Adjust)
        self.thumbs.setUniformItemSizes(True)
        self.thumbs.setFixedWidth(146)
        self.thumbs.setFocusPolicy(Qt.NoFocus)
        self.thumbs.itemClicked.connect(lambda it: self.goto(self.thumbs.row(it)))
        self.thumbs.verticalScrollBar().valueChanged.connect(lambda _v: self._load_thumbs())
        self.thumbs.setVisible(bool(self.ctx.settings.get("comic_thumbs")))
        mid.addWidget(self.thumbs)
        self.canvas = _Canvas(self)
        self.items = [QGraphicsPixmapItem(), QGraphicsPixmapItem()]
        for it in self.items:
            it.setTransformationMode(Qt.SmoothTransformation)
            self.canvas.scene().addItem(it)
        self.message = QGraphicsSimpleTextItem("Abriendo…")
        f = QFont()
        f.setPointSize(14)
        self.message.setFont(f)
        self.canvas.scene().addItem(self.message)
        self.canvas.verticalScrollBar().valueChanged.connect(self._strip_scrolled)
        mid.addWidget(self.canvas, 1)
        root.addLayout(mid, 1)

        self.bottom = QWidget()
        self.bottom.setObjectName("ReaderBottom")
        self.bottom.setAttribute(Qt.WA_StyledBackground, True)
        b = QHBoxLayout(self.bottom)
        b.setContentsMargins(14, 8, 14, 8)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.valueChanged.connect(self.goto)
        b.addWidget(self.slider, 1)
        self.page_lbl = label("", "Muted")
        self.page_lbl.setMinimumWidth(130)
        self.page_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        b.addWidget(self.page_lbl)
        root.addWidget(self.bottom)
        QShortcut(QKeySequence("F11"), self, self.toggle_fullscreen)
        self.apply_theme()
        self._sync()

    def apply_theme(self):
        self.canvas.setBackgroundBrush(QColor(C["reader_bg"]))
        self.message.setBrush(QColor(C["muted"]))

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: self.setFocus(Qt.OtherFocusReason))

    # ------------------------------------------------------------------ carga
    def _failed(self, text: str):
        self._say(f"No se puede abrir este cómic.\n{text}")

    def _say(self, text: str):
        self.message.setText(text)
        self.message.show()
        for it in self.items:
            it.setPixmap(QPixmap())
        self.canvas.scene().setSceneRect(self.message.boundingRect())
        self.canvas.resetTransform()

    def _open(self, pages: list, start: int):
        self.pages, self.sizes = pages, [(0, 0)] * len(pages)
        self.loader.set_pages(pages)
        self.thumb_loader.set_pages(pages)
        self.thumbs.clear()
        blank = QPixmap(96, 138)
        blank.fill(QColor(C["cover_ph"]))
        for i in range(len(pages)):
            it = QListWidgetItem(QIcon(blank), str(i + 1))
            it.setTextAlignment(Qt.AlignHCenter)
            self.thumbs.addItem(it)
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(pages) - 1)
        self.slider.blockSignals(False)
        self.page = max(0, min(start, len(pages) - 1))
        self._relayout()
        self._load_thumbs()
        run_bg(lambda: page_dimensions(pages), lambda sizes: self._sized(pages, sizes))
        self.moved()

    def _sized(self, pages, sizes):
        if pages is self.pages:
            self.sizes = sizes
            self._relayout()

    def ready(self) -> bool:
        return bool(self.pages)

    def _relayout(self):
        """Recalcula las vistas al cambiar de modo, de orden o al conocer el tamaño de las páginas."""
        if not self.pages:
            return
        view = self.canvas.viewport()
        self.spreads = sp.build(self.sizes, self.mode, self.cover_alone, view.width() / max(1, view.height()))
        self._build_strip()
        self.render(True)

    # ------------------------------------------------------------------ dibujo
    def _spread(self) -> tuple[int, ...]:
        return self.spreads[sp.index_of(self.spreads, self.page)] if self.spreads else (0,)

    def render(self, reset: bool = False, to_bottom: bool = False):
        if not self.pages:
            return
        self._labels()
        if self.mode == sp.STRIP:
            self.message.hide()
            if reset:
                self._strip_to(self.page)
            self._strip_scrolled()
            return
        spread = self._spread()
        for i in (*spread, spread[-1] + 1, spread[-1] + 2, spread[-1] + 3, spread[0] - 1):
            self.loader.request(i)
        imgs = [self.loader.get(i) for i in spread]
        if any(im is None for im in imgs):
            self._say("Cargando…")
            return
        if all(im.isNull() for im in imgs):
            self._say(f"La página {spread[0] + 1} está dañada y no se puede mostrar.")
            return
        self.message.hide()
        imgs = [im if not im.isNull() else QImage() for im in imgs]
        if self.rtl:
            imgs.reverse()                             # la primera página de la pareja va a la derecha
        hmax = max(im.height() for im in imgs)
        x = 0.0
        for it, im in zip(self.items, imgs + [QImage()] * (2 - len(imgs))):
            it.setPixmap(QPixmap.fromImage(im) if not im.isNull() else QPixmap())
            if im.isNull():
                continue
            k = hmax / im.height()
            it.setTransform(QTransform.fromScale(k, k))
            it.setPos(x, 0)
            x += im.width() * k
        self.canvas.scene().setSceneRect(QRectF(0, 0, x, hmax))
        self.apply_fit()
        if reset or to_bottom:
            v, h = self.canvas.verticalScrollBar(), self.canvas.horizontalScrollBar()
            v.setValue(v.maximum() if to_bottom else v.minimum())
            h.setValue(h.maximum() if self.rtl else h.minimum())

    def apply_fit(self):
        rect = self.canvas.scene().sceneRect()
        if rect.width() <= 0 or self.message.isVisible():
            return
        view = self.canvas.maximumViewportSize()
        bar = self.canvas.verticalScrollBar().sizeHint().width()
        fw, fh = (view.width() - 2) / rect.width(), (view.height() - 2) / rect.height()
        if self.mode == sp.STRIP:
            base = min(view.width() - bar - 4, 900) / STRIP_W
        elif self.fit == "width":
            base = fw if rect.height() * fw <= view.height() else (view.width() - bar - 2) / rect.width()
        elif self.fit == "height":
            base = fh
        elif self.fit == "original":
            base = 1 / self.devicePixelRatioF()
        else:
            base = min(fw, fh)
        z = base * self.zoom
        self.canvas.setTransform(QTransform.fromScale(z, z))
        self.zoom_lbl.setText(f"{self.zoom * 100:.0f} %")

    def view_resized(self):
        if not self.pages:
            return
        if self.mode == sp.SMART:
            view = self.canvas.viewport()
            new = sp.build(self.sizes, self.mode, self.cover_alone, view.width() / max(1, view.height()))
            if new != self.spreads:
                self.spreads = new
                self.render(True)
                return
        self.apply_fit()

    def _loaded(self, i: int, img: QImage):
        if self.mode == sp.STRIP:
            if i < len(self._strip):
                self._strip_paint(i, img)
        elif i in self._spread():
            self.render(True)

    def _labels(self):
        n, s = len(self.pages), self._spread()
        shown = f"{self.page + 1}" if self.mode == sp.STRIP or len(s) == 1 else f"{s[0] + 1}-{s[-1] + 1}"
        self.page_lbl.setText(f"{shown} de {n}  ·  {self.fraction() * 100:.0f} %")
        self.slider.blockSignals(True)
        self.slider.setInvertedAppearance(self.rtl and self.mode != sp.STRIP)
        self.slider.setValue(self.page)
        self.slider.blockSignals(False)
        self.thumbs.setCurrentRow(self.page)

    # ------------------------------------------------------------------ tira vertical
    def _build_strip(self):
        for bg, pm in self._strip:
            self.canvas.scene().removeItem(bg)
            self.canvas.scene().removeItem(pm)
        self._strip = []
        self._tops: list[float] = []
        strip = self.mode == sp.STRIP
        for it in self.items:
            it.setVisible(not strip)
        if not strip:
            return
        known = [h / w for w, h in self.sizes if w and h]
        usual = sorted(known)[len(known) // 2] if known else 1.45
        y = 0.0
        for w, h in self.sizes:
            height = STRIP_W * (h / w if w and h else usual)
            bg = QGraphicsRectItem(0, 0, STRIP_W, height)
            bg.setPen(Qt.NoPen)
            bg.setBrush(QColor(C["cover_ph"]))
            pm = QGraphicsPixmapItem()
            pm.setTransformationMode(Qt.SmoothTransformation)
            for it in (bg, pm):
                it.setPos(0, y)
                self.canvas.scene().addItem(it)
            self._strip.append((bg, pm))
            self._tops.append(y)
            y += height
        self.canvas.scene().setSceneRect(0, 0, STRIP_W, y)
        self.message.hide()
        self.apply_fit()

    def _strip_paint(self, i: int, img: QImage):
        bg, pm = self._strip[i]
        if img.isNull():
            return
        pm.setPixmap(QPixmap.fromImage(img))
        pm.setTransform(QTransform.fromScale(STRIP_W / img.width(), bg.rect().height() / img.height()))
        bg.hide()

    def _strip_to(self, page: int):
        if page < len(self._tops):
            self.canvas.verticalScrollBar().setValue(int(self._tops[page] * self.canvas.transform().m22()))

    def _strip_scrolled(self, _v=None):
        if self.mode != sp.STRIP or not self._strip:
            return
        z = self.canvas.transform().m22()
        sb = self.canvas.verticalScrollBar()
        top, bottom = sb.value() / z, (sb.value() + self.canvas.viewport().height()) / z
        middle = (top + bottom) / 2
        cur = max((i for i, t in enumerate(self._tops) if t <= middle), default=0)
        if sb.value() >= sb.maximum() and sb.maximum() > 0:
            cur = len(self.pages) - 1
        first = max((i for i, t in enumerate(self._tops) if t <= top), default=0)
        last = max((i for i, t in enumerate(self._tops) if t <= bottom), default=0)
        for i in range(max(0, first - 1), min(len(self.pages), last + 3)):
            img = self.loader.get(i)
            if img is None:
                self.loader.request(i)
            elif self._strip[i][1].pixmap().isNull():
                self._strip_paint(i, img)
        for i, (bg, pm) in enumerate(self._strip):       # libera lo que queda lejos
            if (i < first - 5 or i > last + 6) and not pm.pixmap().isNull():
                pm.setPixmap(QPixmap())
                bg.show()
        if cur != self.page:
            self.page = cur
            self._labels()
            self.moved()

    # ------------------------------------------------------------------ miniaturas
    def _load_thumbs(self):
        if not self.thumbs.isVisible() or not self.pages:
            return
        r = self.thumbs.viewport().rect()
        a = self.thumbs.indexAt(QPoint(r.width() // 2, 6)).row()
        a = max(0, a if a >= 0 else self.page)
        for i in range(max(0, a - 1), min(len(self.pages), a + r.height() // 170 + 3)):
            self.thumb_loader.request(i)

    def _thumb_loaded(self, i: int, img: QImage):
        it = self.thumbs.item(i)
        if it and not img.isNull():
            it.setIcon(QIcon(QPixmap.fromImage(img.scaled(192, 276, Qt.KeepAspectRatio, Qt.SmoothTransformation))))

    def toggle_thumbs(self):
        on = not self.thumbs.isVisible()
        self.thumbs.setVisible(on)
        self.ctx.settings.set("comic_thumbs", on)
        self._sync()
        if on:
            self.thumbs.scrollToItem(self.thumbs.item(self.page), QListWidget.PositionAtCenter)
            QTimer.singleShot(50, self._load_thumbs)

    # ------------------------------------------------------------------ navegación
    def next_page(self):
        if not self.pages:
            return
        if self.mode == sp.STRIP:
            sb = self.canvas.verticalScrollBar()
            if sb.value() < sb.maximum():
                sb.setValue(sb.value() + int(self.canvas.viewport().height() * 0.88))
                return
        else:
            k = sp.index_of(self.spreads, self.page)
            if k + 1 < len(self.spreads):
                self._turn(self.spreads[k + 1][0])
                return
        nxt = self.neighbour(1)
        if nxt and self._end_warned:
            self.open_neighbour(1)
            return
        self._end_warned = True
        self.save_progress()
        self.show_toast(f"Fin. Pulsa otra vez para abrir «{nxt.title}»" if nxt else "Has llegado al final")

    def prev_page(self, to_bottom: bool = False):
        if not self.pages:
            return
        if self.mode == sp.STRIP:
            sb = self.canvas.verticalScrollBar()
            sb.setValue(sb.value() - int(self.canvas.viewport().height() * 0.88))
            return
        k = sp.index_of(self.spreads, self.page)
        if k > 0:
            self._turn(self.spreads[k - 1][0], to_bottom)
        else:
            self.show_toast("Esta es la primera página")

    def _turn(self, page: int, to_bottom: bool = False):
        self.page, self._end_warned = page, False
        self.render(not to_bottom, to_bottom)
        self.moved()

    def goto(self, page: int):
        if self.pages:
            self._turn(max(0, min(page, len(self.pages) - 1)))

    def left_action(self):
        self.next_page() if self.rtl else self.prev_page()

    def right_action(self):
        self.prev_page() if self.rtl else self.next_page()

    def goto_dialog(self):
        n, ok = QInputDialog.getInt(self, "Ir a la página", f"Página (1 a {len(self.pages)}):", self.page + 1, 1, max(1, len(self.pages)))
        if ok:
            self.goto(n - 1)

    # ------------------------------------------------------------------ posición
    def locator(self) -> dict:
        return {"page": self.page}

    def fraction(self) -> float:
        if not self.pages:
            return self.work.fraction
        last = self.page if self.mode == sp.STRIP else self._spread()[-1]
        return (last + 1) / len(self.pages)

    def go(self, locator: dict):
        self.goto(int(locator.get("page", 0)))

    def place(self) -> str:
        return f"Página {self.page + 1}"

    # ------------------------------------------------------------------ modos
    def _sync(self):
        self.mode_box.setCurrentIndex(self.mode_box.findData(self.mode))
        self.btn_cover.setChecked(self.cover_alone)
        self.btn_cover.setEnabled(self.mode in (sp.DOUBLE, sp.SMART))
        self.btn_dir.setChecked(self.rtl)
        self.btn_thumbs.setChecked(not self.thumbs.isHidden())
        for k, b in self.fit_btns.items():
            b.setChecked(k == self.fit)
            b.setEnabled(self.mode != sp.STRIP)

    def set_mode(self, mode: str):
        self.mode, self.zoom = mode, 1.0
        self.ctx.settings.set("comic_mode", mode)
        self._sync()
        self._relayout()

    def toggle_cover_alone(self):
        self.cover_alone = not self.cover_alone
        self.ctx.settings.set("comic_cover_alone", self.cover_alone)
        self._sync()
        self._relayout()

    def toggle_direction(self):
        self.rtl = not self.rtl
        self.ctx.works.update(self.work.id, direction="rtl" if self.rtl else "ltr")
        self._sync()
        self.render()
        self.show_toast("Lectura de derecha a izquierda" if self.rtl else "Lectura de izquierda a derecha")

    def set_fit(self, fit: str):
        self.fit, self.zoom = fit, 1.0
        self.ctx.settings.set("comic_fit", fit)
        self._sync()
        self.apply_fit()

    def zoom_by(self, f: float):
        keep = self.page
        self.zoom = max(0.2, min(8.0, self.zoom * f))
        self.apply_fit()
        if self.mode == sp.STRIP:
            self._strip_to(keep)

    def _more(self):
        m = QMenu(self)
        m.addAction("Ir a la página…  (G)", self.goto_dialog)
        m.addAction("Tamaño original  (O)", lambda: self.set_fit("original"))
        m.addAction("Cambiar el orden de las páginas…", self.edit_order)
        m.addAction("Usar esta página como portada", self.use_as_cover)
        m.addSeparator()
        for step, text in ((-1, "Anterior"), (1, "Siguiente")):
            w = self.neighbour(step)
            if w:
                m.addAction(f"{text}: {w.title}", lambda s=step: self.open_neighbour(s))
        m.addAction("Atajos de teclado", self.show_help)
        m.exec(self.btn_more.mapToGlobal(self.btn_more.rect().bottomLeft()))

    def show_help(self):
        from ui.components.widgets import info
        info(self, "Atajos del lector", HELP)

    def edit_order(self):
        from ui.dialogs.page_order import PageOrderDialog
        dlg = PageOrderDialog(self.ui, self.work, self.file, self)
        if dlg.exec():
            self.file = self.ctx.works.file(self.file.id)
            self._open(self.ctx.library.pages(self.file), 0)

    def use_as_cover(self):
        if self.pages:
            self.ctx.library.set_cover(self.work.id, self.pages[self.page])
            self.ui.libraryChanged.emit()
            self.show_toast(f"La página {self.page + 1} es ahora la portada")

    # ------------------------------------------------------------------ eventos
    def keyPressEvent(self, e):
        k, sb = e.key(), self.canvas.verticalScrollBar()
        page_h = int(self.canvas.viewport().height() * 0.85)
        actions = {Qt.Key_Right: self.right_action, Qt.Key_Left: self.left_action, Qt.Key_Backspace: self.prev_page,
                   Qt.Key_PageDown: self.next_page, Qt.Key_PageUp: self.prev_page, Qt.Key_Home: lambda: self.goto(0),
                   Qt.Key_End: lambda: self.goto(len(self.pages) - 1), Qt.Key_Down: lambda: sb.setValue(sb.value() + 90),
                   Qt.Key_Up: lambda: sb.setValue(sb.value() - 90), Qt.Key_Plus: lambda: self.zoom_by(1.2),
                   Qt.Key_Equal: lambda: self.zoom_by(1.2), Qt.Key_Minus: lambda: self.zoom_by(1 / 1.2),
                   Qt.Key_0: lambda: self.zoom_by(1 / self.zoom), Qt.Key_S: lambda: self.set_fit("screen"),
                   Qt.Key_W: lambda: self.set_fit("width"), Qt.Key_H: lambda: self.set_fit("height"),
                   Qt.Key_O: lambda: self.set_fit("original"), Qt.Key_1: lambda: self.set_mode(sp.SINGLE),
                   Qt.Key_2: lambda: self.set_mode(sp.DOUBLE), Qt.Key_3: lambda: self.set_mode(sp.SMART),
                   Qt.Key_4: lambda: self.set_mode(sp.STRIP), Qt.Key_C: self.toggle_cover_alone, Qt.Key_R: self.toggle_direction,
                   Qt.Key_B: self.add_bookmark, Qt.Key_G: self.goto_dialog, Qt.Key_M: self.toggle_thumbs,
                   Qt.Key_N: lambda: self.open_neighbour(1), Qt.Key_P: lambda: self.open_neighbour(-1),
                   Qt.Key_F: self.toggle_fullscreen, Qt.Key_Tab: lambda: self.set_bars(not self.top.isVisible()),
                   Qt.Key_Escape: self.toggle_fullscreen if self.isFullScreen() else self.close}
        if k == Qt.Key_Space:
            sb.setValue(sb.value() + page_h) if self.mode != sp.STRIP and sb.value() < sb.maximum() else self.next_page()
        elif k in actions:
            actions[k]()
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, _next):              # Tab muestra y oculta las barras
        return False

    def closeEvent(self, e):
        super().closeEvent(e)
        self.loader.close()
        self.thumb_loader.close()
