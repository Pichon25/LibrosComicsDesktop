"""Lector de libros EPUB, KEPUB y TXT.

Cada sección del EPUB se muestra con un estilo de lectura propio (tipo de letra, tamaño, interlineado, márgenes,
ancho y tema). Las imágenes se leen del archivo sin extraerlo y nunca se cargan recursos de internet.
"""
from __future__ import annotations

import html as htmllib
import logging
import re
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt, QTimer, QUrl
from PySide6.QtGui import (QDesktopServices, QFont, QFontDatabase, QImage, QKeySequence, QShortcut, QTextBlockFormat, QTextCursor,
                           QTextDocument)
from PySide6.QtWidgets import (QComboBox, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSlider,
                               QSpinBox, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from app.formats import epubmeta
from app.readers.epub import EpubBook
from ui.components.bg import run_bg
from ui.components.widgets import ElideLabel, label, tool
from ui.styles.manager import current_theme
from ui.windows.reader_base import ReaderBase

log = logging.getLogger(__name__)
_SVG_IMAGE = re.compile(r"<svg\b[^>]*>.*?<image\b[^>]*?(?:xlink:)?href=[\"']([^\"']+)[\"'][^>]*/?>.*?</svg>", re.S | re.I)
_DROP = re.compile(r"<link\b[^>]*>|<style\b.*?</style>|<script\b.*?</script>|^\s*<\?xml[^>]*\?>|<!DOCTYPE[^>]*>", re.S | re.I)
_EMPTY_TAG = re.compile(r"<(a|span|p|div|i|b|em|strong|td|title)\b([^>]*)/>", re.I)
_TAG = re.compile(r"<[^>]+>")
# Papel, tinta, enlaces
READING_THEMES = {"light": ("#fbfaf5", "#1f2624", "#0f6e5c"), "sepia": ("#f4e8d2", "#43362a", "#8a4b1c"),
                  "dark": ("#13191b", "#d9e1de", "#6fd0b8")}
THEME_NAMES = [("auto", "Como la aplicación"), ("light", "Claro"), ("sepia", "Sepia"), ("dark", "Oscuro")]
FONTS = ["Georgia", "Cambria", "Constantia", "Book Antiqua", "Palatino Linotype", "Times New Roman", "Segoe UI", "Verdana", "Calibri",
         "Atkinson Hyperlegible", "OpenDyslexic"]
HELP = """<b>Avanzar y retroceder</b>: → ← · Espacio · AvPág / RePág<br><b>Capítulos</b>: Ctrl + → · Ctrl + ←<br>
<b>Letra</b>: Ctrl + · Ctrl −<br><b>Buscar</b>: Ctrl + F · <b>Índice</b>: I · <b>Ajustes</b>: A · <b>Marcador</b>: B<br>
<b>Pantalla completa</b>: F11 · <b>Salir</b>: Esc"""


class _View(QTextBrowser):
    def __init__(self, reader: "BookReader"):
        super().__init__()
        self.reader = reader
        self.setOpenLinks(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.NoFocus)

    def loadResource(self, rtype, url: QUrl):
        book = self.reader.epub
        if book is None or url.scheme() in ("http", "https", "file", "ftp"):
            return None                                   # nada de internet ni de otros archivos del equipo
        try:
            data = book.read(book.resolve(self.reader.member, url.toString()))
        except KeyError:
            return None
        if rtype != QTextDocument.ImageResource:
            return QByteArray(data)
        img = QImage.fromData(data)
        room = max(200, self.viewport().width() - 12)
        return img if img.isNull() or img.width() <= room else img.scaledToWidth(room, Qt.SmoothTransformation)

    def wheelEvent(self, e):
        r, sb, down = self.reader, self.verticalScrollBar(), e.angleDelta().y() < 0
        if e.modifiers() & Qt.ControlModifier:
            r.size.setValue(r.size.value() + (-1 if down else 1))
        elif down and sb.value() >= sb.maximum():
            r.next_section()
        elif not down and sb.value() <= 0:
            r.prev_section(at_end=True)
        else:
            super().wheelEvent(e)


class BookReader(ReaderBase):
    def __init__(self, ui, work, file, locator: dict | None = None):
        super().__init__(ui, work, file, (1080, 880))
        self.epub, self.text, self.index, self.member = None, "", 0, ""
        self._restore: float | None = None
        self._weights: list[float] = [1.0]
        if file.format in ("epub", "kepub"):
            if epubmeta.has_drm(file.path):
                raise ValueError("Este libro está protegido con DRM. Sólo se puede leer con la aplicación de la tienda donde lo "
                                 "conseguiste.")
            self.epub = EpubBook(file.path)
            sizes = [max(1, self.epub.zf.getinfo(s).file_size) for s in self.epub.spine]
            total = sum(sizes)
            self._weights = [s / total for s in sizes]
        else:
            raw = Path(file.path).read_bytes()
            try:
                self.text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                self.text = raw.decode("cp1252", "replace")
        self._build()
        self.apply_theme()
        start = locator if locator is not None else self.ctx.reading.get(work.id).get("locator") or {}
        if locator is None and work.status == "finished":
            start = {}
        self.load(int(start.get("section", 0)), scroll=float(start.get("scroll", 0)))

    # ------------------------------------------------------------------ interfaz
    def _build(self):
        s = self.ctx.settings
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
        self.btn_index = tool("list", "Índice y búsqueda (I)", self.toggle_side, checkable=True)
        t.addWidget(self.btn_index)
        self.title_lbl = ElideLabel(self.work.title, "H3")
        t.addWidget(self.title_lbl, 1)
        t.addWidget(tool("zoom_out", "Letra más pequeña (Ctrl −)", lambda: self.size.setValue(self.size.value() - 1)))
        t.addWidget(tool("zoom_in", "Letra más grande (Ctrl +)", lambda: self.size.setValue(self.size.value() + 1)))
        self.btn_style = tool("font", "Letra, márgenes y tema de lectura (A)", self.toggle_style, checkable=True)
        t.addWidget(self.btn_style)
        t.addWidget(tool("search", "Buscar en el libro (Ctrl+F)", self.focus_search))
        self.btn_marks = tool("bookmark", "Marcadores (B añade uno)", lambda: self.show_bookmarks(self.btn_marks))
        t.addWidget(self.btn_marks)
        t.addWidget(tool("info", "Atajos de teclado", self.show_help))
        t.addWidget(tool("fullscreen", "Pantalla completa (F11)", self.toggle_fullscreen))
        root.addWidget(self.top)

        mid = QHBoxLayout()
        mid.setSpacing(0)
        self.side = QTabWidget()
        self.side.setFixedWidth(290)
        self.toc = QListWidget()
        self.toc.setObjectName("FacetList")
        self.toc.setWordWrap(True)
        self.toc.itemClicked.connect(lambda it: self.load(*it.data(Qt.UserRole)))
        for e in self.epub.toc_or_spine() if self.epub else ():
            if e.href in self.epub.spine:
                it = QListWidgetItem("    " * min(e.level, 4) + e.title)
                it.setData(Qt.UserRole, (self.epub.spine.index(e.href), e.fragment))
                self.toc.addItem(it)
        self.side.addTab(self.toc, "Índice")
        box = QWidget()
        bl = QVBoxLayout(box)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Buscar en todo el libro")
        self.query.returnPressed.connect(self.search)
        bl.addWidget(self.query)
        self.found_lbl = label("Escribe y pulsa Intro.", "Faint", wrap=True)
        bl.addWidget(self.found_lbl)
        self.found = QListWidget()
        self.found.setObjectName("FacetList")
        self.found.setWordWrap(True)
        self.found.itemClicked.connect(self._open_hit)
        bl.addWidget(self.found, 1)
        self.side.addTab(box, "Buscar")
        self.side.hide()
        mid.addWidget(self.side)
        self.view = _View(self)
        self.view.setObjectName("BookView")
        self.view.anchorClicked.connect(self._link)
        self.view.verticalScrollBar().valueChanged.connect(lambda _v: self._labels())
        mid.addWidget(self.view, 1)

        self.style_panel = QFrame()
        self.style_panel.setObjectName("SidePanel")
        self.style_panel.setFixedWidth(270)
        f = QFormLayout(self.style_panel)
        f.setContentsMargins(16, 16, 16, 16)
        f.setVerticalSpacing(12)
        f.setRowWrapPolicy(QFormLayout.WrapAllRows)
        self.font_box = QComboBox()
        available = set(QFontDatabase.families())
        for name in [n for n in FONTS if n in available] or ["Georgia"]:
            self.font_box.addItem(name)
        self.font_box.setCurrentText(s.get("book_font"))
        f.addRow("Tipo de letra", self.font_box)

        def spin(key, a, b, step, suffix):
            w = QSpinBox()
            w.setRange(a, b)
            w.setSingleStep(step)
            w.setSuffix(suffix)
            w.setValue(int(s.get(key)))
            return w

        self.size, self.line = spin("book_size", 8, 36, 1, " pt"), spin("book_line", 100, 240, 10, " %")
        f.addRow("Tamaño", self.size)
        f.addRow("Interlineado", self.line)
        self.margin, self.width_ = (QSlider(Qt.Horizontal) for _ in range(2))
        self.margin.setRange(0, 160)
        self.margin.setValue(int(s.get("book_margin")))
        self.width_.setRange(420, 1400)
        self.width_.setValue(int(s.get("book_width")))
        f.addRow("Márgenes", self.margin)
        f.addRow("Ancho de lectura", self.width_)
        self.theme_box = QComboBox()
        for k, n in THEME_NAMES:
            self.theme_box.addItem(n, k)
        self.theme_box.setCurrentIndex(self.theme_box.findData(s.get("book_theme")))
        f.addRow("Tema de lectura", self.theme_box)
        self.style_panel.hide()
        mid.addWidget(self.style_panel)
        root.addLayout(mid, 1)
        for w, sig in ((self.font_box, "currentTextChanged"), (self.size, "valueChanged"), (self.line, "valueChanged"),
                       (self.margin, "valueChanged"), (self.width_, "valueChanged"), (self.theme_box, "currentIndexChanged")):
            getattr(w, sig).connect(lambda *_a: self._style_changed())

        self.bottom = QWidget()
        self.bottom.setObjectName("ReaderBottom")
        self.bottom.setAttribute(Qt.WA_StyledBackground, True)
        b = QHBoxLayout(self.bottom)
        b.setContentsMargins(14, 8, 14, 8)
        b.addWidget(tool("left", "Capítulo anterior (Ctrl + ←)", self.prev_section))
        self.place_lbl = ElideLabel("", "Muted")
        b.addWidget(self.place_lbl, 1)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.sliderMoved.connect(lambda v: self.go_fraction(v / 1000))
        b.addWidget(self.slider, 2)
        self.pct_lbl = label("", "Muted")
        self.pct_lbl.setMinimumWidth(48)
        self.pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        b.addWidget(self.pct_lbl)
        b.addWidget(tool("right", "Capítulo siguiente (Ctrl + →)", self.next_section))
        root.addWidget(self.bottom)
        for keys, fn in (("Ctrl++", lambda: self.size.stepUp()), ("Ctrl+=", lambda: self.size.stepUp()),
                         ("Ctrl+-", lambda: self.size.stepDown()), ("Ctrl+F", self.focus_search), ("F11", self.toggle_fullscreen),
                         ("Ctrl+Right", self.next_section), ("Ctrl+Left", self.prev_section)):
            QShortcut(QKeySequence(keys), self, fn)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: (self._column(), self.setFocus()))

    # ------------------------------------------------------------------ aspecto
    def _colors(self) -> tuple[str, str, str]:
        t = self.theme_box.currentData()
        return READING_THEMES[t if t in READING_THEMES else current_theme()]

    def apply_theme(self):
        bg, fg, _a = self._colors()
        self.view.setStyleSheet(f"QTextBrowser#BookView {{ background: {bg}; color: {fg}; border: none; padding: 0; "
                                f"font-family: '{self.font_box.currentText()}'; font-size: {self.size.value()}pt; "
                                f"selection-background-color: #b9dcd2; selection-color: #10201c; }}")
        self._column()
        if self.member or self.text:
            self.load(self.index, scroll=self.scroll_fraction())

    def _css(self) -> str:
        _bg, fg, accent = self._colors()
        n = self.size.value()
        return (f"body, p, li, td, div, span, blockquote {{ color: {fg}; }} p {{ margin-top: 0; margin-bottom: {n * 0.55:.0f}px; }} "
                f"h1 {{ color: {accent}; font-size: {n * 1.6:.0f}pt; margin-top: {n}px; margin-bottom: {n}px; }} "
                f"h2 {{ color: {accent}; font-size: {n * 1.35:.0f}pt; }} h3, h4 {{ color: {accent}; font-size: {n * 1.15:.0f}pt; }} "
                f"a {{ color: {accent}; }} blockquote {{ margin-left: 28px; margin-right: 28px; }}")

    def _style_changed(self):
        for k, v in (("book_font", self.font_box.currentText()), ("book_size", self.size.value()), ("book_line", self.line.value()),
                     ("book_margin", self.margin.value()), ("book_width", self.width_.value()),
                     ("book_theme", self.theme_box.currentData())):
            self.ctx.settings.set(k, v)
        self.apply_theme()

    def _column(self):
        """Centra una columna del ancho elegido, respetando los márgenes mínimos."""
        side = max(self.margin.value(), (self.view.width() - self.width_.value()) // 2)
        self.view.setViewportMargins(side, 22, side, 22)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "view"):
            self._column()

    # ------------------------------------------------------------------ contenido
    def _html(self, i: int) -> str:
        if self.epub is None:
            body = "".join(f"<p>{htmllib.escape(' '.join(p.split()))}</p>" for p in re.split(r"\n\s*\n", self.text) if p.strip())
            return f"<html><body>{body}</body></html>"
        raw = self.epub.read(self.epub.spine[i])
        enc = re.search(rb"encoding=[\"']([\w\-]+)", raw[:200])
        try:
            h = raw.decode(enc.group(1).decode() if enc else "utf-8", "replace")
        except LookupError:
            h = raw.decode("utf-8", "replace")
        h = _EMPTY_TAG.sub(r"<\1\2></\1>", _DROP.sub("", h))
        return _SVG_IMAGE.sub(lambda m: f'<p align="center"><img src="{m.group(1)}"/></p>', h)

    @property
    def sections(self) -> int:
        return len(self.epub.spine) if self.epub else 1

    def load(self, index: int, fragment: str = "", scroll: float | None = None, find: str = "", nth: int = 0):
        self.index = max(0, min(index, self.sections - 1))
        self.member = self.epub.spine[self.index] if self.epub else ""
        doc = self.view.document()
        f = QFont(self.font_box.currentText(), self.size.value())
        doc.setDefaultFont(f)
        doc.setDocumentMargin(0)
        doc.setDefaultStyleSheet(self._css())
        try:
            self.view.setHtml(self._html(self.index))
        except KeyError:
            self.view.setHtml("<p>Esta sección falta en el archivo.</p>")
        cur = QTextCursor(doc)
        cur.select(QTextCursor.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(float(self.line.value()), QTextBlockFormat.ProportionalHeight.value)
        cur.mergeBlockFormat(fmt)
        sb = self.view.verticalScrollBar()
        self._restore = scroll or 0.0
        if find:
            self._select(find, nth)
        elif fragment:
            self.view.scrollToAnchor(fragment)
        else:
            sb.setValue(int((scroll or 0) * sb.maximum()))
            if scroll:                                   # la altura definitiva se conoce al terminar la maquetación
                QTimer.singleShot(60, self, lambda i=self.index, s=scroll: sb.setValue(int(s * sb.maximum())) if i == self.index else None)
        self._labels()

    def _select(self, text: str, nth: int):
        c = QTextCursor(self.view.document())
        for _ in range(nth + 1):
            c = self.view.document().find(text, c)
            if c.isNull():
                return
        self.view.setTextCursor(c)
        self.view.ensureCursorVisible()
        sb = self.view.verticalScrollBar()
        sb.setValue(sb.value() + self.view.cursorRect().top() - self.view.viewport().height() // 3)

    def _link(self, url: QUrl):
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return
        s = url.toString()
        frag = s.split("#", 1)[1] if "#" in s else ""
        if s.startswith("#"):
            self.view.scrollToAnchor(frag)
        elif self.epub:
            target = self.epub.resolve(self.member, s)
            if target in self.epub.spine:
                self.load(self.epub.spine.index(target), frag)

    # ------------------------------------------------------------------ navegación
    def forward(self):
        sb = self.view.verticalScrollBar()
        if sb.value() < sb.maximum():
            sb.setValue(sb.value() + max(60, self.view.viewport().height() - self.size.value() * 3))
        else:
            self.next_section()

    def back(self):
        sb = self.view.verticalScrollBar()
        if sb.value() > 0:
            sb.setValue(sb.value() - max(60, self.view.viewport().height() - self.size.value() * 3))
        else:
            self.prev_section(at_end=True)

    def next_section(self):
        if self.index + 1 < self.sections:
            self.load(self.index + 1)
        else:
            sb = self.view.verticalScrollBar()
            sb.setValue(sb.maximum())
            self.show_toast("Has llegado al final del libro")

    def prev_section(self, at_end: bool = False):
        if self.index > 0:
            self.load(self.index - 1, scroll=1.0 if at_end else None)

    def go_fraction(self, f: float):
        acc = 0.0
        for i, w in enumerate(self._weights):
            if f <= acc + w or i == len(self._weights) - 1:
                scroll = min(1.0, max(0.0, (f - acc) / w))
                if i != self.index:
                    self.load(i, scroll=scroll)
                else:
                    sb = self.view.verticalScrollBar()
                    sb.setValue(int(scroll * sb.maximum()))
                return
            acc += w

    # ------------------------------------------------------------------ búsqueda
    def focus_search(self):
        self.side.show()
        self.btn_index.setChecked(True)
        self.side.setCurrentIndex(1)
        self.query.setFocus()
        self.query.selectAll()

    def search(self):
        q = self.query.text().strip()
        self.found.clear()
        if len(q) < 2:
            self.found_lbl.setText("Escribe al menos dos letras.")
            return
        self.found_lbl.setText("Buscando…")
        run_bg(lambda: self.find_all(q), lambda hits: self._show_hits(q, hits), self.found_lbl.setText)

    def find_all(self, q: str, limit: int = 300) -> list[tuple[int, int, str]]:
        """(sección, aparición dentro de ella, fragmento) en todo el libro."""
        out, pat = [], re.compile(re.escape(q), re.I)
        for i in range(self.sections):
            h = re.sub(r"<head\b.*?</head>", "", self._html(i), flags=re.S | re.I)
            text = " ".join(htmllib.unescape(_TAG.sub("", re.sub(r"</(p|h\d|div|li|td)>|<br\s*/?>", " ", h, flags=re.I))).split())
            for n, m in enumerate(pat.finditer(text)):
                a, b = max(0, m.start() - 45), min(len(text), m.end() + 55)
                out.append((i, n, ("…" if a else "") + text[a:b] + ("…" if b < len(text) else "")))
                if len(out) >= limit:
                    return out
        return out

    def _show_hits(self, q: str, hits):
        self.found_lbl.setText(f"{len(hits)} resultado{'s' if len(hits) != 1 else ''}" if hits else f"No aparece «{q}».")
        for i, n, text in hits:
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, (i, n, q))
            self.found.addItem(it)

    def _open_hit(self, it):
        i, n, q = it.data(Qt.UserRole)
        self.load(i, find=q, nth=n)
        self.setFocus()

    # ------------------------------------------------------------------ posición
    def scroll_fraction(self) -> float:
        sb = self.view.verticalScrollBar()
        return sb.value() / sb.maximum() if sb.maximum() > 0 else (self._restore or 0.0)

    def locator(self) -> dict:
        return {"section": self.index, "scroll": round(self.scroll_fraction(), 5)}

    def fraction(self) -> float:
        sb = self.view.verticalScrollBar()
        # Una sección que cabe entera en la pantalla está leída en cuanto se ve
        inside = sb.value() / sb.maximum() if sb.maximum() > 0 else (1.0 if self.isVisible() else self._restore or 0.0)
        return min(1.0, sum(self._weights[:self.index]) + self._weights[self.index] * inside)

    def go(self, locator: dict):
        self.load(int(locator.get("section", 0)), scroll=float(locator.get("scroll", 0)))

    def chapter(self) -> str:
        best = ""
        for k in range(self.toc.count()):
            i, _f = self.toc.item(k).data(Qt.UserRole)
            if i > self.index:
                break
            best = self.toc.item(k).text().strip()
        return best

    def place(self) -> str:
        return " · ".join(x for x in (self.chapter(), f"{self.fraction() * 100:.0f} %") if x)

    def _labels(self):
        f = self.fraction()
        self.pct_lbl.setText(f"{f * 100:.0f} %")
        self.slider.blockSignals(True)
        self.slider.setValue(round(f * 1000))
        self.slider.blockSignals(False)
        self.place_lbl.setText(self.chapter() or (f"Sección {self.index + 1} de {self.sections}" if self.sections > 1 else self.work.title))
        row = next((k for k in range(self.toc.count() - 1, -1, -1) if self.toc.item(k).data(Qt.UserRole)[0] <= self.index), -1)
        self.toc.setCurrentRow(row)
        self.moved()

    # ------------------------------------------------------------------ paneles y teclado
    def toggle_side(self):
        self.side.setVisible(self.side.isHidden())
        self.btn_index.setChecked(not self.side.isHidden())

    def toggle_style(self):
        self.style_panel.setVisible(self.style_panel.isHidden())
        self.btn_style.setChecked(not self.style_panel.isHidden())

    def show_help(self):
        from ui.components.widgets import info
        info(self, "Atajos del lector", HELP)

    def keyPressEvent(self, e):
        k = e.key()
        actions = {Qt.Key_Right: self.forward, Qt.Key_Space: self.forward, Qt.Key_PageDown: self.forward, Qt.Key_Left: self.back,
                   Qt.Key_PageUp: self.back, Qt.Key_Home: lambda: self.load(0), Qt.Key_End: lambda: self.load(self.sections - 1),
                   Qt.Key_I: self.toggle_side, Qt.Key_A: self.toggle_style, Qt.Key_B: self.add_bookmark,
                   Qt.Key_Escape: self.toggle_fullscreen if self.isFullScreen() else self.close}
        sb = self.view.verticalScrollBar()
        if k in (Qt.Key_Down, Qt.Key_Up):
            sb.setValue(sb.value() + (60 if k == Qt.Key_Down else -60))
        elif k in actions:
            actions[k]()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        super().closeEvent(e)
        if self.epub:
            self.epub.close()
            self.epub = None
