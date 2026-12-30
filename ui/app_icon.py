"""Icono de la aplicación: un libro abierto cuya página derecha es una plancha de viñetas."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap, QPolygonF

from app.core import paths


def draw_icon(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 256, size / 256)
    bg = QPainterPath()
    bg.addRoundedRect(QRectF(8, 8, 240, 240), 54, 54)
    p.fillPath(bg, QColor("#123f38"))
    p.setPen(Qt.NoPen)
    # Cubierta de latón que asoma bajo las páginas
    p.setBrush(QColor("#e0b35c"))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in ((38, 82), (128, 100), (218, 82), (218, 196), (128, 214), (38, 196))]))
    p.setBrush(QColor("#fbf8ef"))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in ((48, 66), (125, 88), (125, 200), (48, 180))]))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in ((131, 88), (208, 66), (208, 180), (131, 200))]))
    if size >= 24:
        # Izquierda: líneas de texto. Derecha: viñetas
        p.setBrush(QColor("#8ba39c"))
        for i in range(5):
            y = 88 + i * 18
            w = 58 if i < 4 else 34
            p.drawPolygon(QPolygonF([QPointF(58, y), QPointF(58 + w, y + w * 0.27), QPointF(58 + w, y + 8 + w * 0.27),
                                     QPointF(58, y + 8)]))

        def panel(x0, x1, top, bottom, color):
            def q(x, v):
                return QPointF(x, v - (x - 131) * 0.27)
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([q(x0, top), q(x1, top), q(x1, bottom), q(x0, bottom)]))

        panel(140, 200, 98, 132, "#1f8a74")
        panel(140, 167, 139, 188, "#e0b35c")
        panel(173, 200, 139, 188, "#cf5f45")
    p.end()
    return pm


def app_icon() -> QIcon:
    f = paths.asset("libros_comics.ico")
    if f.exists():
        return QIcon(str(f))
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(draw_icon(s))
    return ic
