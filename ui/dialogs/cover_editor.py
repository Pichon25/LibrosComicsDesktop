"""Editor de portada: elegir una imagen, una página o la del archivo, recortarla y guardarla.

La portada se guarda aparte: nunca se modifican las páginas ni el archivo original.
"""
from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QSpinBox, QVBoxLayout, QWidget

from app.database.models import COMIC_FORMATS
from app.services.covers import load_rgb
from ui.components.widgets import button, error, label
from ui.styles.theme import C

ASPECT = 1072 / 1448  # proporción de la pantalla de la Kobo Clara (ancho / alto)
HANDLE = 10


def pil_to_qimage(im: Image.Image) -> QImage:
    im = im.convert("RGB")
    return QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()


class CropView(QWidget):
    """Muestra la imagen y un rectángulo de recorte desplazable y redimensionable."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 480)
        self.setMouseTracking(True)
        self.pm: QPixmap | None = None
        self.img_size = (1, 1)
        self.crop = QRectF()   # en coordenadas de imagen
        self.locked = True
        self._drag = None
        self._start = QPointF()
        self._start_crop = QRectF()

    def set_image(self, im: Image.Image):
        self.pm = QPixmap.fromImage(pil_to_qimage(im))
        self.img_size = (im.width, im.height)
        self.reset_crop()

    def reset_crop(self):
        w, h = self.img_size
        if self.locked:
            if w / h > ASPECT:
                cw, ch = h * ASPECT, h
            else:
                cw, ch = w, w / ASPECT
        else:
            cw, ch = w, h
        self.crop = QRectF((w - cw) / 2, (h - ch) / 2, cw, ch)
        self.update()
        self.changed.emit()

    def set_locked(self, v: bool):
        self.locked = v
        self.reset_crop()

    # geometría
    def _view_rect(self) -> QRectF:
        w, h = self.img_size
        s = min((self.width() - 20) / w, (self.height() - 20) / h)
        vw, vh = w * s, h * s
        return QRectF((self.width() - vw) / 2, (self.height() - vh) / 2, vw, vh)

    def _scale(self) -> float:
        return self._view_rect().width() / self.img_size[0]

    def _to_view(self, r: QRectF) -> QRectF:
        v, s = self._view_rect(), self._scale()
        return QRectF(v.left() + r.left() * s, v.top() + r.top() * s, r.width() * s, r.height() * s)

    def crop_box(self) -> tuple[int, int, int, int]:
        r = self.crop
        return (int(round(r.left())), int(round(r.top())), int(round(r.right())), int(round(r.bottom())))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(C["reader_bg"]))
        if not self.pm:
            p.setPen(QColor(C["muted"]))
            p.drawText(self.rect(), Qt.AlignCenter, "Elige una imagen o una página")
            return
        v = self._view_rect()
        p.drawPixmap(v, self.pm, QRectF(self.pm.rect()))
        cr = self._to_view(self.crop)
        shade = QPainterPath()
        shade.addRect(v)
        hole = QPainterPath()
        hole.addRect(cr)
        p.fillPath(shade.subtracted(hole), QColor(0, 0, 0, 150))
        pen = QPen(QColor(C["accent"]))
        pen.setWidthF(2)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(cr)
        pen.setWidthF(1)
        pen.setColor(QColor(255, 255, 255, 90))
        p.setPen(pen)
        for i in (1, 2):
            x = cr.left() + cr.width() * i / 3
            y = cr.top() + cr.height() * i / 3
            p.drawLine(QPointF(x, cr.top()), QPointF(x, cr.bottom()))
            p.drawLine(QPointF(cr.left(), y), QPointF(cr.right(), y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["accent"]))
        for pt in (cr.topLeft(), cr.topRight(), cr.bottomLeft(), cr.bottomRight()):
            p.drawEllipse(pt, HANDLE / 2 + 1, HANDLE / 2 + 1)

    def _hit(self, pos: QPointF):
        cr = self._to_view(self.crop)
        for name, pt in (("tl", cr.topLeft()), ("tr", cr.topRight()), ("bl", cr.bottomLeft()),
                         ("br", cr.bottomRight())):
            if (pt - pos).manhattanLength() <= HANDLE * 1.6:
                return name
        return "move" if cr.contains(pos) else None

    def mousePressEvent(self, e):
        if not self.pm:
            return
        self._drag = self._hit(e.position())
        self._start = e.position()
        self._start_crop = QRectF(self.crop)

    def mouseMoveEvent(self, e):
        if not self.pm:
            return
        if not self._drag:
            h = self._hit(e.position())
            self.setCursor({"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor,
                            "bl": Qt.SizeBDiagCursor, "move": Qt.SizeAllCursor}.get(h, Qt.ArrowCursor))
            return
        s = self._scale()
        d = (e.position() - self._start) / s
        w, h = self.img_size
        r = QRectF(self._start_crop)
        if self._drag == "move":
            r.translate(d)
            r.moveLeft(max(0, min(w - r.width(), r.left())))
            r.moveTop(max(0, min(h - r.height(), r.top())))
        else:
            # Esquina opuesta fija
            anchor = {"tl": r.bottomRight(), "tr": r.bottomLeft(), "bl": r.topRight(), "br": r.topLeft()}[self._drag]
            corner = {"tl": r.topLeft(), "tr": r.topRight(), "bl": r.bottomLeft(), "br": r.bottomRight()}[self._drag] + d
            corner.setX(max(0, min(w, corner.x())))
            corner.setY(max(0, min(h, corner.y())))
            nw, nh = abs(corner.x() - anchor.x()), abs(corner.y() - anchor.y())
            if self.locked:
                if nw / max(nh, 1) > ASPECT:
                    nw = nh * ASPECT
                else:
                    nh = nw / ASPECT
            nw, nh = max(nw, 40), max(nh, 40 / (ASPECT if self.locked else 1))
            sx = -1 if self._drag in ("tl", "bl") else 1
            sy = -1 if self._drag in ("tl", "tr") else 1
            x0 = anchor.x() if sx > 0 else anchor.x() - nw
            y0 = anchor.y() if sy > 0 else anchor.y() - nh
            r = QRectF(x0, y0, nw, nh)
            if r.left() < 0 or r.top() < 0 or r.right() > w + 0.5 or r.bottom() > h + 0.5:
                return
        self.crop = r
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, _e):
        self._drag = None


class CoverEditorDialog(QDialog):
    """Portada de una obra (``work_id``) o de una agrupación (``group_id``)."""

    def __init__(self, ui, work_id: int | None = None, group_id: int | None = None, parent=None):
        super().__init__(parent)
        self.ui, self.ctx = ui, ui.ctx
        self.work = self.ctx.works.get(work_id) if work_id else None
        self.group = self.ctx.groups.get(group_id) if group_id else None
        self.source, self.pages = None, []
        name = self.work.title if self.work else self.group.name
        self.setWindowTitle("Portada")
        self.resize(780, 660)
        lay = QHBoxLayout(self)
        lay.setSpacing(18)
        self.crop = CropView()
        lay.addWidget(self.crop, 1)
        col = QVBoxLayout()
        lay.addLayout(col)
        t = label(name, "H2", wrap=True)
        t.setTextFormat(Qt.PlainText)
        t.setFixedWidth(270)
        col.addWidget(t)
        col.addWidget(label("La portada se guarda en la ficha. El archivo original no se modifica.", "Muted", wrap=True))
        col.addSpacing(6)
        col.addWidget(button("Elegir una imagen…", "image", None, self._file))
        if self.work:
            col.addWidget(button("Usar la del archivo", "book_open", None, self._from_file))
        works = [self.work] if self.work else self.ctx.works.in_group(self.group.id)
        self.works = [w for w in works if w and w.main_file and w.main_file.exists]
        comics = [w for w in self.works if w.main_file.format in COMIC_FORMATS or w.main_file.format == "pdf"]
        if self.group and self.works:
            col.addWidget(label("Portada de una obra", "Muted"))
            self.pick = QComboBox()
            self.pick.setMaximumWidth(270)
            for w in self.works:
                if w.cover:
                    self.pick.addItem(w.title, w.id)
            self.pick.activated.connect(self._from_work)
            col.addWidget(self.pick)
        if comics:
            col.addWidget(label("Página", "Muted"))
            row = QHBoxLayout()
            if self.group and len(comics) > 1:
                self.page_work = QComboBox()
                self.page_work.setMaximumWidth(190)
                for w in comics:
                    self.page_work.addItem(w.title, w.id)
                self.page_work.activated.connect(lambda _i: self._load_pages(self.page_work.currentData()))
                row.addWidget(self.page_work, 1)
            self.page = QSpinBox()
            self.page.setMinimum(1)
            self.page.setKeyboardTracking(False)
            self.page.valueChanged.connect(self._page)
            row.addWidget(self.page)
            col.addLayout(row)
            self._load_pages(comics[0].id)
        self.lock = QCheckBox("Proporción de lector (3:4)")
        self.lock.setChecked(True)
        self.lock.toggled.connect(self.crop.set_locked)
        col.addSpacing(6)
        col.addWidget(self.lock)
        col.addWidget(button("Imagen completa", "fit_screen", "Ghost", self._whole))
        col.addStretch()
        self.reset = button("Volver a la automática", "refresh", "Ghost", self._reset)
        self.reset.setVisible(bool((self.work or self.group).cover_custom))
        col.addWidget(self.reset)
        end = QHBoxLayout()
        end.addWidget(button("Cancelar", slot=self.reject))
        self.save_btn = button("Guardar", "check", "Primary", self._save)
        self.save_btn.setEnabled(False)
        end.addWidget(self.save_btn)
        col.addLayout(end)
        cover = self.work.cover if self.work else self.ctx.library.group_cover(self.group)
        if cover:
            self._show(cover)

    def _show(self, source):
        try:
            im = load_rgb(source)
        except Exception as exc:  # noqa: BLE001
            error(self, "Imagen no válida", f"No se puede abrir la imagen:\n{exc}")
            return
        self.source = source
        self.crop.set_image(im)
        self.save_btn.setEnabled(True)

    def _file(self):
        p, _f = QFileDialog.getOpenFileName(self, "Elegir una imagen", "", "Imágenes (*.jpg *.jpeg *.png *.webp *.bmp *.gif *.tif *.tiff)")
        if p:
            self._show(p)

    def _from_file(self):
        try:
            self._show(self.ctx.library.extract_cover(self.work))
        except Exception as exc:  # noqa: BLE001
            error(self, "Sin portada", str(exc))

    def _from_work(self):
        w = self.ctx.works.get(self.pick.currentData())
        if w and w.cover:
            self._show(w.cover)

    def _load_pages(self, work_id: int):
        try:
            self.pages = self.ctx.library.pages(self.ctx.works.get(work_id).main_file)
        except Exception as exc:  # noqa: BLE001
            self.pages = []
            error(self, "No se pueden leer las páginas", str(exc))
        self.page.blockSignals(True)
        self.page.setMaximum(max(1, len(self.pages)))
        self.page.setSuffix(f" de {len(self.pages)}")
        self.page.setValue(1)
        self.page.blockSignals(False)

    def _page(self, n: int):
        if self.pages:
            self._show(self.pages[n - 1])

    def _whole(self):
        self.lock.setChecked(False)
        self.crop.reset_crop()

    def _reset(self):
        try:
            self.ctx.library.reset_cover(self.work) if self.work else self.ctx.library.reset_group_cover(self.group.id)
        except Exception as exc:  # noqa: BLE001
            error(self, "No se pudo restaurar", str(exc))
            return
        self.accept()

    def _save(self):
        try:
            box = self.crop.crop_box()
            if self.work:
                self.ctx.library.set_cover(self.work.id, self.source, box)
            else:
                self.ctx.library.set_group_cover(self.group.id, self.source, box)
        except Exception as exc:  # noqa: BLE001
            error(self, "No se pudo guardar la portada", str(exc))
            return
        self.accept()
