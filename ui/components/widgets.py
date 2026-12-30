"""Componentes visuales reutilizables."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import re
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)
from shiboken6 import isValid

from ui.components.icons import icon, pixmap, set_icon, set_pixmap
from ui.styles.theme import C


_ENTITY = re.compile(r"&(?:#x?[0-9a-fA-F]+|[a-z]+);")


def set_text(lb: QLabel, text: str) -> None:
    """Texto que puede venir de ``html.escape``. Qt sólo reconoce el HTML por sus etiquetas: «&#x27;» suelto lo mostraría tal cual."""
    lb.setTextFormat(Qt.RichText if _ENTITY.search(text) else Qt.AutoText)
    lb.setText(text)


def label(text: str = "", obj: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel()
    set_text(lb, text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    return lb


def button(text: str, icon_name: str | None = None, obj: str | None = None, slot=None, tip: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if icon_name:
        set_icon(b, icon_name, "on_accent" if obj == "Primary" else ("err" if obj == "Danger" else None))
        b.setIconSize(QSize(16, 16))
    if obj:
        b.setObjectName(obj)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def tool(icon_name: str, tip: str, slot=None, checkable: bool = False, size: int = 18) -> QToolButton:
    b = QToolButton()
    set_icon(b, icon_name)
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


class ElideLabel(QLabel):
    """Etiqueta de una línea que acorta el texto con «…» (por el centro en rutas) y lo muestra entero al pasar
    el ratón: nunca se desborda ni se corta a mitad de letra."""

    def __init__(self, text: str = "", obj: str | None = None, mode=Qt.ElideRight):
        super().__init__()
        self._full = ""
        self._mode = mode
        if obj:
            self.setObjectName(obj)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 — API de Qt
        self._full = text or ""
        self.setToolTip(self._full if self._full else "")
        self._elide()

    def full_text(self) -> str:
        return self._full

    def _elide(self):
        mode = Qt.ElideMiddle if ("\\" in self._full or "/" in self._full) else self._mode
        super().setText(self.fontMetrics().elidedText(self._full, mode, max(10, self.contentsRect().width())))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()


class Card(QFrame):
    def __init__(self, parent=None, flat: bool = False, margins=(16, 14, 16, 14), spacing: int = 10):
        super().__init__(parent)
        self.setObjectName("CardFlat" if flat else "Card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(*margins)
        self.lay.setSpacing(spacing)


class StatTile(Card):
    def __init__(self, title: str, icon_name: str, value: str = "—", hint: str = ""):
        super().__init__(margins=(16, 14, 16, 14), spacing=4)
        top = QHBoxLayout()
        ic = QLabel()
        set_pixmap(ic, icon_name, 18, "accent")
        top.addWidget(ic)
        top.addWidget(label(title, "Muted"))
        top.addStretch()
        self.lay.addLayout(top)
        self.value = label(value, "StatValue")
        self.hint = ElideLabel(hint, "Faint")
        self.lay.addWidget(self.value)
        self.lay.addWidget(self.hint)

    def set(self, value: str, hint: str | None = None):
        self.value.setText(value)
        if hint is not None:
            self.hint.setText(hint)


class EmptyState(QWidget):
    def __init__(self, icon_name: str, title: str, text: str, action_text: str | None = None, action=None):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        ic = QLabel()
        set_pixmap(ic, icon_name, 48, "faint")
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        t = label(title, "H2")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        self._title = t
        d = label(text, "Muted", wrap=True)
        d.setAlignment(Qt.AlignCenter)
        d.setMaximumWidth(460)
        lay.addWidget(d, 0, Qt.AlignCenter)
        self._text = d
        d.setVisible(bool(text))
        if action_text and action:
            b = button(action_text, "import", "Primary", action)
            lay.addSpacing(8)
            lay.addWidget(b, 0, Qt.AlignCenter)

    def set_texts(self, title: str, text: str = "") -> None:
        self._title.setText(title)
        self._text.setText(text)
        self._text.setVisible(bool(text))


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label(title, "H1")
        col.addWidget(self.title)
        if subtitle:
            self.subtitle = label(subtitle, "Muted")
            col.addWidget(self.subtitle)
        self.lay.addLayout(col)
        self.lay.addStretch()

    def add(self, w: QWidget):
        self.lay.addWidget(w)
        return w


class Separator(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Separator")
        self.setFrameShape(QFrame.NoFrame)


class CoverLabel(QLabel):
    """Portada con esquinas redondeadas."""

    def __init__(self, w: int = 150, h: int = 215, radius: int = 10):
        super().__init__()
        self._w, self._h, self._r = w, h, radius
        self._path = None
        self._ph_title, self._ph_kind = "", ""
        self.setFixedSize(w, h)
        from ui.styles.manager import theme_signals
        theme_signals.changed.connect(self._retheme)

    def _retheme(self, _name=None):
        try:
            self.set_cover(self._path)
        except RuntimeError:  # widget ya destruido
            pass

    def set_placeholder(self, title: str, kind: str = "") -> None:
        """Título y tipo de obra para la portada generada que se muestra si no hay imagen."""
        self._ph_title, self._ph_kind = title or "", kind or ""

    def set_cover(self, path: str | None):
        self._path = path
        pm = QPixmap(path) if path and Path(path).exists() else QPixmap()
        dpr = self.devicePixelRatioF()
        out = QPixmap(int(self._w * dpr), int(self._h * dpr))
        out.setDevicePixelRatio(dpr)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, self._w, self._h, self._r, self._r)
        p.setClipPath(clip)
        if pm.isNull():
            if self._ph_title:
                from ui.components.covers import paint_generated_cover
                from PySide6.QtCore import QRectF
                paint_generated_cover(p, QRectF(0, 0, self._w, self._h), self._ph_title, self._ph_kind)
            else:
                p.fillRect(0, 0, self._w, self._h, _qcolor(C["cover_ph"]))
                p.drawPixmap(self._w // 2 - 16, self._h // 2 - 16, pixmap("book_open", 32, "faint"))
        else:
            scaled = pm.scaled(QSize(int(self._w * dpr), int(self._h * dpr)), Qt.KeepAspectRatioByExpanding,
                               Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(dpr)
            p.drawPixmap(0, 0, scaled)
        p.end()
        self.setPixmap(out)


def _qcolor(hex_: str):
    from PySide6.QtGui import QColor
    return QColor(hex_)


class TaskRow(QFrame):
    """Fila de progreso para una tarea en segundo plano."""
    cancelRequested = Signal(int)
    pauseRequested = Signal(int)

    def __init__(self, info):
        super().__init__()
        self.setObjectName("Card")
        self.task_id = info.id
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.title = label(info.title, "H3")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.title, 1)
        self.status = label("", "Badge")
        top.addWidget(self.status)
        self.pause_btn = tool("pause", "Pausar / reanudar", lambda: self.pauseRequested.emit(self.task_id))
        self.cancel_btn = tool("close", "Cancelar", lambda: self.cancelRequested.emit(self.task_id))
        top.addWidget(self.pause_btn)
        top.addWidget(self.cancel_btn)
        lay.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
        lay.addWidget(self.bar)
        self.detail = label("", "Faint")
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.detail)
        self.update_info(info)

    def update_info(self, info):
        names = {"queued": "En cola", "running": "En curso", "paused": "En pausa", "done": "Completada",
                 "failed": "Error", "cancelled": "Cancelada"}
        self.status.setText(names.get(info.status, info.status))
        self.status.setObjectName("BadgeAccent" if info.status in ("running",) else "Badge")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        active = info.status in ("queued", "running", "paused")
        self.cancel_btn.setVisible(active)
        self.pause_btn.setVisible(active)
        set_icon(self.pause_btn, "resume" if info.status == "paused" else "pause")
        if info.total:
            self.bar.setRange(0, info.total)
            self.bar.setValue(info.done)
        else:
            self.bar.setRange(0, 0 if active else 1)
            if not active:
                self.bar.setValue(1)
        parts = []
        if info.total:
            parts.append(f"{info.done}/{info.total} ({100 * info.fraction:.0f}%)")
        if info.status == "running" and info.rate > 0:
            parts.append(f"{info.rate:.1f}/s")
            eta = info.eta_seconds
            if eta is not None:
                parts.append(f"quedan {format_duration(eta)}")
        if info.message:
            parts.append(info.message)
        self.detail.setText(" · ".join(parts))
        self.detail.setToolTip(info.message)


def format_duration(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec // 3600} h {(sec % 3600) // 60:02d} min"


def format_ago(ts: float | None) -> str:
    if not ts:
        return "nunca"
    d = time.time() - ts
    if d < 60:
        return "hace un momento"
    if d < 3600:
        return f"hace {int(d // 60)} min"
    if d < 86400:
        return f"hace {int(d // 3600)} h"
    if d < 86400 * 30:
        return f"hace {int(d // 86400)} días"
    return time.strftime("%d/%m/%Y", time.localtime(ts))


def fade_in(w: QWidget, ms: int = 180):
    eff = QGraphicsOpacityEffect(w)
    w.setGraphicsEffect(eff)
    anim = QPropertyAnimation(eff, b"opacity", w)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.finished.connect(lambda: w.setGraphicsEffect(None))
    anim.start(QPropertyAnimation.DeleteWhenStopped)


def open_folder(path: str | Path):
    p = Path(path)
    if not p.exists():
        p = p.parent
    if sys.platform == "win32":
        os.startfile(str(p))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


def confirm(parent, title: str, text: str, ok_text: str = "Aceptar", danger: bool = False) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Warning if danger else QMessageBox.Question)
    ok = box.addButton(ok_text, QMessageBox.AcceptRole)
    box.addButton("Cancelar", QMessageBox.RejectRole)
    if danger:
        ok.setObjectName("Danger")
    box.exec()
    return box.clickedButton() is ok


def info(parent, title: str, text: str, details: str | None = None):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Information)
    if details:
        box.setDetailedText(details)
    box.exec()


def error(parent, title: str, text: str, details: str | None = None):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Critical)
    if details:
        box.setDetailedText(details)
    box.exec()


# ---------------------------------------------------------------------------------------------- v2
class Chip(QPushButton):
    """Botón-filtro redondeado (comprobable)."""

    def __init__(self, text: str, checked: bool = False, icon_name: str | None = None, tip: str | None = None):
        super().__init__(text)
        self.setObjectName("Chip")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        if icon_name:
            set_icon(self, icon_name)
            self.setIconSize(QSize(14, 14))
        if tip:
            self.setToolTip(tip)


class SegmentBar(QFrame):
    """Selector segmentado (como pestañas compactas)."""
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str | None = None):
        super().__init__()
        self.setObjectName("SegmentBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.buttons: dict[str, QPushButton] = {}
        from PySide6.QtWidgets import QButtonGroup
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for key, text in options:
            b = QPushButton(text)
            b.setObjectName("Segment")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, k=key: self.changed.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            b.ensurePolished()
            b.setMinimumWidth(b.sizeHint().width())
            lay.addWidget(b)
        if options:
            self.set_current(current or options[0][0])

    def set_current(self, key: str) -> None:
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def current(self) -> str | None:
        for k, b in self.buttons.items():
            if b.isChecked():
                return k
        return None

    def set_text(self, key: str, text: str) -> None:
        if key in self.buttons:
            self.buttons[key].setText(text)


class SearchEdit(QWidget):
    """Campo de búsqueda redondeado con icono que sigue el tema."""

    def __init__(self, placeholder: str = "Buscar…"):
        super().__init__()
        from PySide6.QtWidgets import QLineEdit
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setObjectName("Search")
        self.edit.setPlaceholderText(placeholder)
        self.edit.setClearButtonEnabled(True)
        from PySide6.QtWidgets import QLineEdit as _LE
        self._action = self.edit.addAction(icon("search"), _LE.LeadingPosition)
        lay.addWidget(self.edit)
        from ui.styles.manager import theme_signals
        theme_signals.changed.connect(self._retheme)

    def _retheme(self, _n=None):
        try:
            self._action.setIcon(icon("search"))
        except RuntimeError:
            pass

    # Delegación de la API básica de QLineEdit
    def text(self) -> str:
        return self.edit.text()

    def setText(self, t: str) -> None:
        self.edit.setText(t)

    def setPlaceholderText(self, t: str) -> None:
        self.edit.setPlaceholderText(t)

    @property
    def textChanged(self):
        return self.edit.textChanged

    @property
    def returnPressed(self):
        return self.edit.returnPressed


class Banner(QFrame):
    """Aviso destacado con icono (información o advertencia)."""

    def __init__(self, text: str = "", kind: str = "info", icon_name: str | None = None):
        super().__init__()
        self.setObjectName("WarnBanner" if kind == "warn" else "Banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(10)
        ic = QLabel()
        set_pixmap(ic, icon_name or ("warning" if kind == "warn" else "info"), 18, "warn" if kind == "warn" else "accent")
        lay.addWidget(ic, 0, Qt.AlignTop)
        self.text = label(text, wrap=True)
        lay.addWidget(self.text, 1)

    def set_text(self, t: str) -> None:
        if self.text.textFormat() == Qt.PlainText:
            self.text.setText(t)
        else:
            set_text(self.text, t)


def status_badge(text: str, kind: str = "") -> QLabel:
    """Etiqueta de estado: kind = ok | warn | err | off | accent | (neutra)."""
    obj = {"ok": "BadgeOk", "warn": "BadgeWarn", "err": "BadgeErr", "off": "BadgeOff",
           "accent": "BadgeAccent"}.get(kind, "Badge")
    return label(text, obj)


def set_badge_kind(lbl: QLabel, kind: str) -> None:
    lbl.setObjectName({"ok": "BadgeOk", "warn": "BadgeWarn", "err": "BadgeErr", "off": "BadgeOff",
                       "accent": "BadgeAccent"}.get(kind, "Badge"))
    lbl.style().unpolish(lbl)
    lbl.style().polish(lbl)


class FlowLayout(QLayout):
    """Disposición que coloca los elementos en fila y salta de línea cuando no caben (chips, etiquetas).
    Ningún elemento se encoge por debajo de su tamaño ni se solapa con el siguiente."""

    def __init__(self, spacing: int = 6):
        super().__init__()
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):  # noqa: N802 — API de Qt
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, width):  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        return size

    def _do_layout(self, rect, test_only: bool) -> int:
        x, y, line_h = rect.x(), rect.y(), 0
        sp = self.spacing()
        for it in self._items:
            if it.widget() is not None and it.widget().isHidden():
                continue
            hint = it.sizeHint()
            if x + hint.width() > rect.right() + 1 and line_h > 0:
                x, y, line_h = rect.x(), y + line_h + sp, 0
            if not test_only:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + sp
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()

    def clear(self) -> None:
        while self._items:
            it = self._items.pop()
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self.invalidate()


def ask_text(parent, title: str, label_text: str, value: str = "") -> str | None:
    from PySide6.QtWidgets import QInputDialog
    text, ok = QInputDialog.getText(parent, title, label_text, text=value)
    return text.strip() if ok and text.strip() else None


def _settle(area: QScrollArea) -> None:
    if isValid(area):
        QApplication.sendEvent(area, QEvent(QEvent.LayoutRequest))


def clear_layout(lay) -> None:
    """Vacía un contenedor que se va a rellenar otra vez. Si está en una zona desplazable, ésta recalcula después su altura
    (Qt no siempre lo hace solo cuando se cambian todos los elementos de golpe)."""
    p = lay.parentWidget()
    while p is not None and not isinstance(p, QScrollArea):
        p = p.parentWidget()
    if p is not None:
        for ms in (0, 40):
            QTimer.singleShot(ms, lambda a=p: _settle(a))
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            # Se oculta y se separa ya: deleteLater sólo actúa al volver al bucle de eventos
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())