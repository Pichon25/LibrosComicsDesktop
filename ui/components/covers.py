"""Portadas generadas para obras sin portada propia.

En lugar de un rectángulo gris con un icono, se dibuja una cubierta tipográfica: tono apagado estable por
título (la misma obra siempre tiene el mismo color), título en varias líneas y el tipo de obra al pie. No se
guarda en disco ni sustituye la portada real: es sólo la presentación de un hueco vacío.
"""
from __future__ import annotations

import zlib

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen

from ui.styles.theme import COVER_TONES


def tone_for(title: str) -> QColor:
    return QColor(COVER_TONES[zlib.crc32((title or "?").strip().lower().encode("utf-8")) % len(COVER_TONES)])


def _wrap(fm: QFontMetrics, text: str, width: float, max_lines: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if fm.horizontalAdvance(test) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fm.elidedText(lines[-1] + " …", Qt.ElideRight, int(width))
    return [fm.elidedText(l, Qt.ElideRight, int(width)) for l in lines]


def paint_generated_cover(p: QPainter, rect: QRectF, title: str, kind: str = "", top: float = 0) -> None:
    """Pinta una portada tipográfica dentro de ``rect`` (el recorte redondeado lo pone quien llama)."""
    p.save()
    base = tone_for(title)
    p.fillRect(rect, base)
    # Franja inferior algo más oscura para el tipo de obra
    band_h = max(22.0, rect.height() * 0.13)
    band = QRectF(rect.left(), rect.bottom() - band_h, rect.width(), band_h)
    p.fillRect(band, base.darker(125))
    # Filete fino cerca del lomo, como en una cubierta de libro
    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
    x = rect.left() + max(6.0, rect.width() * 0.06)
    p.drawLine(int(x), int(rect.top()), int(x), int(band.top()))

    if rect.width() < 70:
        # Miniatura: sólo la inicial, grande y centrada (un título a 6 px no se lee)
        f = QFont("Georgia")
        f.setWeight(QFont.DemiBold)
        f.setPixelSize(int(rect.width() * 0.5))
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 225))
        p.drawText(rect, Qt.AlignCenter, (title or "?").strip()[:1].upper())
        p.restore()
        return
    pad = max(10.0, rect.width() * 0.1)
    f = QFont("Georgia")
    f.setWeight(QFont.DemiBold)
    f.setPixelSize(max(11, int(rect.width() * 0.105)))
    p.setFont(f)
    fm = QFontMetrics(f)
    inner_w = rect.width() - pad * 2
    max_lines = max(2, int((band.top() - rect.top() - top - pad * 2) / fm.lineSpacing()) - 1)
    lines = _wrap(fm, title or "Sin título", inner_w, min(5, max_lines))
    p.setPen(QColor(255, 255, 255, 235))
    y = rect.top() + top + pad + fm.ascent()
    for line in lines:
        p.drawText(int(rect.left() + pad), int(y), line)
        y += fm.lineSpacing()
    if kind:
        f2 = QFont("Segoe UI")
        f2.setWeight(QFont.Bold)
        f2.setPixelSize(max(9, int(rect.width() * 0.062)))
        f2.setLetterSpacing(QFont.PercentageSpacing, 108)
        p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(band.adjusted(pad, 0, -pad, 0), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f2).elidedText(kind.upper(), Qt.ElideRight, int(inner_w)))
    p.restore()
