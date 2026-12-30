"""Visor de imagen con zoom/desplazamiento y sincronización entre dos vistas (comparador)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView


class ImageView(QGraphicsView):
    zoomChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self._zoom = 1.0
        self._fit = True
        self._peers: list[ImageView] = []
        self._syncing = False
        self.horizontalScrollBar().valueChanged.connect(self._sync_scroll)
        self.verticalScrollBar().valueChanged.connect(self._sync_scroll)

    def link(self, other: "ImageView"):
        self._peers.append(other)
        other._peers.append(self)

    def set_image(self, img: QImage | QPixmap | None, keep_view: bool = False):
        if img is None:
            self.item.setPixmap(QPixmap())
            return
        pm = QPixmap.fromImage(img) if isinstance(img, QImage) else img
        self.item.setPixmap(pm)
        self.scene().setSceneRect(QRectF(pm.rect()))
        if not keep_view or self._fit:
            self.fit()
        else:
            self.set_zoom(self._zoom)

    def fit(self):
        self._fit = True
        if self.item.pixmap().isNull():
            return
        self.fitInView(self.item, Qt.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self.zoomChanged.emit(self._zoom)
        self._propagate_zoom()

    def set_zoom(self, z: float, propagate: bool = True):
        z = max(0.05, min(z, 16.0))
        self._fit = False
        self._zoom = z
        self.setTransform(QTransform.fromScale(z, z))
        self.zoomChanged.emit(z)
        if propagate:
            self._propagate_zoom()

    def zoom(self) -> float:
        return self._zoom

    def _propagate_zoom(self):
        if self._syncing:
            return
        for p in self._peers:
            p._syncing = True
            # Zoom relativo al tamaño de cada imagen → misma región visible aunque las resoluciones difieran
            ratio = self._img_w() / p._img_w() if p._img_w() else 1.0
            p._fit = self._fit
            p._zoom = self._zoom * ratio
            p.setTransform(QTransform.fromScale(p._zoom, p._zoom))
            p.zoomChanged.emit(p._zoom)
            p._syncing = False
        self._sync_scroll()

    def _img_w(self) -> int:
        return self.item.pixmap().width()

    def _sync_scroll(self):
        if self._syncing:
            return
        center = self.mapToScene(self.viewport().rect().center())
        w = self._img_w() or 1
        h = self.item.pixmap().height() or 1
        fx, fy = center.x() / w, center.y() / h
        for p in self._peers:
            p._syncing = True
            p.centerOn(fx * (p._img_w() or 1), fy * (p.item.pixmap().height() or 1))
            p._syncing = False

    def wheelEvent(self, e):
        # La rueda siempre hace zoom (anclado bajo el cursor); el desplazamiento se hace arrastrando.
        factor = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        self.set_zoom(self._zoom * factor)
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fit:
            self.fit()
