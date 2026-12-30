"""Cuadrícula virtualizada de portadas (escala a miles de elementos: sólo se pintan los visibles)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPixmapCache
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from ui.components.covers import paint_generated_cover
from ui.components.icons import pixmap
from ui.styles.theme import C

CARD_W, COVER_H, CARD_H = 168, 240, 300


@dataclass
class GridItem:
    key: object
    title: str
    subtitle: str = ""
    cover: str | None = None
    progress: float = 0.0
    favorite: bool = False
    badge: str = ""
    tooltip: str = ""
    corner: str = ""          # etiqueta inferior sobre la portada (p. ej. fuente de origen)
    badge_kind: str = "accent"  # accent | ok | warn | muted
    text: str = ""            # descripción, sólo en la vista de lista
    note: str = ""            # texto junto a la fuente, sólo en la vista de lista
    result: bool = False      # resultado del buscador: en la lista, fila alta con descripción y disponibilidad
    kind: str = ""            # tipo de obra para la portada generada cuando no hay portada (Libro, Tomo, Integral…)


class GridModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items: list[GridItem] = []

    def set_items(self, items: list[GridItem]):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def refresh_item(self, item: GridItem) -> None:
        for i, it in enumerate(self.items):
            if it is item:
                idx = self.index(i)
                self.dataChanged.emit(idx, idx)
                return

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        it = self.items[index.row()]
        if role == Qt.DisplayRole:
            return it.title
        if role == Qt.UserRole:
            return it
        if role == Qt.ToolTipRole:
            return it.tooltip or it.title
        return None


def load_cover(path: str | None, w: int, h: int, dpr: float) -> QPixmap | None:
    if not path or not Path(path).exists():
        return None
    key = f"cov:{path}:{w}x{h}@{dpr}:{Path(path).stat().st_mtime_ns}"
    pm = QPixmapCache.find(key)
    if pm is None or pm.isNull():
        src = QPixmap(path)
        if src.isNull():
            return None
        pm = src.scaled(int(w * dpr), int(h * dpr), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        QPixmapCache.insert(key, pm)
    return pm


LIST_ROW_H, LIST_COVER_W, LIST_COVER_H = 76, 46, 66
RESULT_ROW_H, RESULT_COVER_W, RESULT_COVER_H = 122, 72, 104


class CoverDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.list_mode = False

    def sizeHint(self, option, index):
        if self.list_mode:
            view = self.parent()
            w = view.viewport().width() - 4 if view is not None else 600
            it = index.data(Qt.UserRole)
            return QSize(max(300, w), RESULT_ROW_H if it is not None and it.result else LIST_ROW_H)
        return QSize(CARD_W + 16, CARD_H + 10)

    def _paint_row(self, p: QPainter, option, it: "GridItem"):
        """Fila de la vista de lista: miniatura, título, detalle, etiqueta y progreso."""
        r = option.rect.adjusted(4, 3, -4, -3)
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        if hovered or selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["accent_soft"] if selected else C["surface2"]))
            p.drawRoundedRect(QRectF(r), 10, 10)
        cover = QRectF(r.left() + 10, r.top() + (r.height() - LIST_COVER_H) / 2, LIST_COVER_W, LIST_COVER_H)
        path = QPainterPath()
        path.addRoundedRect(cover, 5, 5)
        p.save()
        p.setClipPath(path)
        dpr = p.device().devicePixelRatioF() if p.device() else 1.0
        pm = load_cover(it.cover, LIST_COVER_W, LIST_COVER_H, dpr)
        if pm:
            sx = (pm.width() / dpr - LIST_COVER_W) / 2
            sy = (pm.height() / dpr - LIST_COVER_H) / 2
            p.drawPixmap(cover.toRect(), pm, QRect(int(sx * dpr), int(sy * dpr), int(LIST_COVER_W * dpr),
                                                   int(LIST_COVER_H * dpr)))
        else:
            paint_generated_cover(p, cover, it.title, "")
        p.restore()
        x = cover.right() + 14
        right_w = 220
        text_w = max(80.0, r.right() - x - right_w - 16)
        f = QFont(option.font)
        f.setPointSizeF(10)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(C["text"]))
        title = it.title + ("  ★" if it.favorite else "")
        p.drawText(QRectF(x, r.top() + 14, text_w, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(title, Qt.ElideRight, int(text_w)))
        f2 = QFont(option.font)
        f2.setPointSizeF(8.5)
        p.setFont(f2)
        p.setPen(QColor(C["muted"]))
        kind = it.kind if it.kind and it.kind not in it.subtitle else ""
        sub = " · ".join(x_ for x_ in (kind, it.subtitle, it.corner) if x_)
        p.drawText(QRectF(x, r.top() + 38, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.ElideRight, int(text_w)))
        # Progreso (barra + porcentaje en texto: no sólo color)
        bx = r.right() - right_w
        if it.badge:
            p.setPen(QColor(C["muted"]))
            p.drawText(QRectF(bx, r.top() + 10, right_w - 12, 20), Qt.AlignRight | Qt.AlignVCenter, it.badge)
        bar = QRectF(bx, r.center().y() + 6, right_w - 70, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["surface3"]))
        p.drawRoundedRect(bar, 2, 2)
        if it.progress > 0:
            p.setBrush(QColor(C["accent"]))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * min(1.0, it.progress), 4), 2, 2)
        p.setPen(QColor(C["faint"]))
        p.drawText(QRectF(bar.right() + 8, bar.top() - 8, 56, 20), Qt.AlignRight | Qt.AlignVCenter,
                   f"{it.progress * 100:.0f} %")

    def _paint_result(self, p: QPainter, option, it: "GridItem"):
        """Resultado del buscador: portada, título, autoría, descripción en dos líneas, fuente y disponibilidad."""
        r = option.rect.adjusted(4, 3, -4, -3)
        selected = bool(option.state & QStyle.State_Selected)
        if selected or option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["accent_soft"] if selected else C["surface2"]))
            p.drawRoundedRect(QRectF(r), 10, 10)
        cover = QRectF(r.left() + 10, r.top() + (r.height() - RESULT_COVER_H) / 2, RESULT_COVER_W, RESULT_COVER_H)
        path = QPainterPath()
        path.addRoundedRect(cover, 6, 6)
        p.save()
        p.setClipPath(path)
        dpr = p.device().devicePixelRatioF() if p.device() else 1.0
        pm = load_cover(it.cover, RESULT_COVER_W, RESULT_COVER_H, dpr)
        if pm:
            sx, sy = (pm.width() / dpr - RESULT_COVER_W) / 2, (pm.height() / dpr - RESULT_COVER_H) / 2
            p.drawPixmap(cover.toRect(), pm, QRect(int(sx * dpr), int(sy * dpr), int(RESULT_COVER_W * dpr), int(RESULT_COVER_H * dpr)))
        else:
            paint_generated_cover(p, cover, it.title, "")
        p.restore()

        def font(size: float, bold: bool = False):
            f = QFont(option.font)
            f.setPointSizeF(size)
            f.setWeight(QFont.DemiBold if bold else QFont.Normal)
            p.setFont(f)
            return p.fontMetrics()

        x, right = cover.right() + 16, r.right() - 14
        fm = font(8.5, True)
        bw = fm.horizontalAdvance(it.badge) + 18
        badge = QRectF(right - bw, r.top() + 11, bw, 22)
        color = QColor({"ok": C["ok"], "accent": C["accent"], "warn": C["warn"]}.get(it.badge_kind, C["muted"]))
        p.setPen(QPen(color, 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(badge.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.drawText(badge, Qt.AlignCenter, it.badge)
        w = max(80.0, badge.left() - x - 14)
        fm = font(10.5, True)
        p.setPen(QColor(C["text"]))
        p.drawText(QRectF(x, r.top() + 10, w, 24), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(it.title, Qt.ElideRight, int(w)))
        fm, w = font(8.5), right - x
        p.setPen(QColor(C["muted"]))
        p.drawText(QRectF(x, r.top() + 34, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(" · ".join(s for s in (it.kind, it.subtitle) if s), Qt.ElideRight, int(w)))
        fm = font(9)
        lines, cur = [], ""
        for word in it.text.split():
            test = f"{cur} {word}".strip()
            if cur and fm.horizontalAdvance(test) > w:
                lines.append(cur)
                cur = word
                if len(lines) == 2:
                    break
            else:
                cur = test
        if len(lines) == 2:
            lines[1] = fm.elidedText(lines[1] + " " + cur + " …", Qt.ElideRight, int(w))
        elif cur:
            lines.append(cur)
        p.drawText(QRectF(x, r.top() + 55, w, 36), Qt.AlignLeft | Qt.AlignTop, "\n".join(fm.elidedText(s, Qt.ElideRight, int(w)) for s in lines))
        fm = font(8.5)
        p.setPen(QColor(C["faint"]))
        p.drawText(QRectF(x, r.bottom() - 25, w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(" ".join(s for s in (it.corner, it.note) if s), Qt.ElideRight, int(w)))

    def paint(self, p: QPainter, option, index):
        it: GridItem = index.data(Qt.UserRole)
        if self.list_mode:
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            (self._paint_result if it.result else self._paint_row)(p, option, it)
            p.restore()
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = option.rect
        x, y = r.x() + 8, r.y() + 4
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        lift = -3 if hovered else 0
        cover = QRectF(x, y + 4 + lift, CARD_W, COVER_H)
        path = QPainterPath()
        path.addRoundedRect(cover, 10, 10)
        p.setClipPath(path)
        dpr = p.device().devicePixelRatioF() if p.device() else 1.0
        pm = load_cover(it.cover, CARD_W, COVER_H, dpr)
        if pm:
            sx = (pm.width() / dpr - CARD_W) / 2
            sy = (pm.height() / dpr - COVER_H) / 2
            p.drawPixmap(cover.toRect(), pm, QRect(int(sx * dpr), int(sy * dpr), int(CARD_W * dpr), int(COVER_H * dpr)))
        else:
            paint_generated_cover(p, cover, it.title, it.kind, 22 if it.badge and len(it.corner) > 6 else 0)
        if it.progress > 0:
            bar = QRectF(cover.left(), cover.bottom() - 4, CARD_W, 4)
            p.fillRect(bar, QColor(0, 0, 0, 150))
            p.fillRect(QRectF(bar.left(), bar.top(), CARD_W * min(1.0, it.progress), 4), QColor(C["accent"]))
        if it.corner:
            f0 = QFont(p.font())
            f0.setPointSizeF(7.5)
            f0.setBold(True)
            p.setFont(f0)
            tw0 = p.fontMetrics().horizontalAdvance(it.corner) + 12
            cr = QRectF(cover.left() + 6, cover.bottom() - 26, tw0, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(cr, 5, 5)
            p.setPen(QColor("#ffffff"))
            p.drawText(cr, Qt.AlignCenter, it.corner)
        p.setClipping(False)
        if hovered or selected:
            pen = QPen(QColor(C["accent"] if selected else C["faint"]))
            pen.setWidthF(2.0 if selected else 1.0)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cover.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        if it.favorite:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawEllipse(QRectF(cover.right() - 32, cover.top() + 6, 26, 26))
            p.drawPixmap(int(cover.right() - 27), int(cover.top() + 11), pixmap("star", 16, "#e8bd66", True))
        if it.badge:
            f = QFont(p.font())
            f.setPointSizeF(8)
            f.setBold(True)
            p.setFont(f)
            badge = p.fontMetrics().elidedText(it.badge, Qt.ElideRight, CARD_W - 26)
            tw = p.fontMetrics().horizontalAdvance(badge) + 12
            # Abajo a la derecha, para no tapar el título de la cubierta; arriba si ese sitio lo ocupa el nombre de la fuente
            br = QRectF(cover.left() + 6, cover.top() + 6, tw, 20) if len(it.corner) > 6 else \
                QRectF(cover.right() - 6 - tw, cover.bottom() - 27, tw, 20)
            p.setPen(Qt.NoPen)
            bg = {"ok": C["ok"], "muted": C["surface3"], "warn": C["surface3"]}.get(it.badge_kind, C["accent"])
            p.setBrush(QColor(bg))
            p.drawRoundedRect(br, 6, 6)
            p.setPen(QColor(C["text"] if it.badge_kind in ("muted", "warn") else C["on_accent"]))
            p.drawText(br, Qt.AlignCenter, badge)
        # Título (2 líneas) y subtítulo
        f = QFont(option.font)
        f.setPointSizeF(9.5)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(C["text"]))
        tr = QRectF(x, cover.bottom() + 8 - lift, CARD_W, 36)
        fm = p.fontMetrics()
        title = it.title
        lines = []
        words = title.split()
        cur = ""
        for w in words:
            test = (cur + " " + w).strip()
            if fm.horizontalAdvance(test) <= CARD_W:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                cur = w
            if len(lines) == 2:
                break
        if cur and len(lines) < 2:
            lines.append(cur)
        if len(lines) == 2 and " ".join(lines) != title:
            lines[1] = fm.elidedText(lines[1] + " …", Qt.ElideRight, CARD_W)
        lines = [fm.elidedText(l, Qt.ElideRight, CARD_W) for l in lines[:2]]
        p.drawText(tr, Qt.AlignLeft | Qt.AlignTop, "\n".join(lines))
        f2 = QFont(option.font)
        f2.setPointSizeF(8.5)
        p.setFont(f2)
        p.setPen(QColor(C["muted"]))
        sub_y = tr.top() + max(1, len(lines)) * fm.lineSpacing() + 3
        p.drawText(QRectF(x, sub_y, CARD_W, 18), Qt.AlignLeft,
                   p.fontMetrics().elidedText(it.subtitle, Qt.ElideRight, CARD_W))
        p.restore()


class CoverGrid(QListView):
    """``activated_item``: clic simple; ``opened``: doble clic o Intro; ``menu_requested``: botón derecho."""
    activated_item = Signal(object)
    opened = Signal(object)
    menu_requested = Signal(object, object)

    def __init__(self, horizontal: bool = False, multi: bool = False):
        super().__init__()
        self.setObjectName("Grid")
        self.model_ = GridModel()
        self.setModel(self.model_)
        self.delegate = CoverDelegate(self)
        self.setItemDelegate(self.delegate)
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QListView.ExtendedSelection if multi else QListView.SingleSelection)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setHorizontalScrollMode(QListView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setSpacing(2)
        self.setCursor(Qt.PointingHandCursor)
        if horizontal:
            self.setFlow(QListView.LeftToRight)
            self.setWrapping(False)
            self.setFixedHeight(CARD_H + 30)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.clicked.connect(lambda idx: self.activated_item.emit(idx.data(Qt.UserRole)))
        self.doubleClicked.connect(lambda idx: self.opened.emit(idx.data(Qt.UserRole)))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def _menu(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            if not self.selectionModel().isSelected(idx):
                self.setCurrentIndex(idx)
            self.menu_requested.emit(idx.data(Qt.UserRole), self.viewport().mapToGlobal(pos))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentIndex().isValid():
            self.opened.emit(self.currentIndex().data(Qt.UserRole))
            return
        super().keyPressEvent(e)

    def selected_keys(self) -> list:
        return [i.data(Qt.UserRole).key for i in sorted(self.selectionModel().selectedIndexes(), key=lambda i: i.row())]

    def select_key(self, key) -> bool:
        for i, it in enumerate(self.model_.items):
            if it.key == key:
                self.setCurrentIndex(self.model_.index(i))
                return True
        return False

    def set_items(self, items: list[GridItem]):
        self.model_.set_items(items)

    def set_list_mode(self, on: bool) -> None:
        """Alterna entre cuadrícula de portadas y lista compacta (miniatura, título, detalle y progreso)."""
        if on == self.delegate.list_mode:
            return
        self.delegate.list_mode = on
        self.setViewMode(QListView.ListMode if on else QListView.IconMode)
        self.setSpacing(0 if on else 2)
        self.setWrapping(not on)
        self.setFlow(QListView.TopToBottom if on else QListView.LeftToRight)
        self.setResizeMode(QListView.Adjust)
        self.scheduleDelayedItemsLayout()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.delegate.list_mode:
            self.scheduleDelayedItemsLayout()

    def wheelEvent(self, e):
        if self.flow() == QListView.LeftToRight and not self.isWrapping():
            delta = e.angleDelta().y() or e.angleDelta().x()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta)
            e.accept()
            return
        super().wheelEvent(e)
