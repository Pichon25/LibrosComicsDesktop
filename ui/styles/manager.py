"""Cambio de tema en caliente: actualiza la paleta, la hoja de estilos y los iconos sin reiniciar."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QPalette, QColor, QPainter, QPixmap, QPixmapCache
from PySide6.QtWidgets import QAbstractButton, QApplication

from ui.styles.theme import C, build_qss, set_palette


class _ThemeSignals(QObject):
    changed = Signal(str)


theme_signals = _ThemeSignals()


def _qpalette() -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(C["bg"]))
    pal.setColor(QPalette.WindowText, QColor(C["text"]))
    pal.setColor(QPalette.Base, QColor(C["surface"]))
    pal.setColor(QPalette.AlternateBase, QColor(C["surface2"]))
    pal.setColor(QPalette.Text, QColor(C["text"]))
    pal.setColor(QPalette.Button, QColor(C["surface2"]))
    pal.setColor(QPalette.ButtonText, QColor(C["text"]))
    pal.setColor(QPalette.Highlight, QColor(C["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor(C["on_accent"]))
    pal.setColor(QPalette.ToolTipBase, QColor(C["surface3"]))
    pal.setColor(QPalette.ToolTipText, QColor(C["text"]))
    pal.setColor(QPalette.PlaceholderText, QColor(C["faint"]))
    pal.setColor(QPalette.Link, QColor(C["accent"]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(C["faint"]))
    return pal


def _arrow_files(name: str) -> dict | None:
    """Flechas de los desplegables en el color del tema (PNG en la caché de la aplicación)."""
    try:
        from app.core import paths
        from ui.components.icons import pixmap
        d = paths.CACHE_DIR / "tema"
        d.mkdir(parents=True, exist_ok=True)
        out = {}
        for key, icon_name in (("down", "down"), ("up", "up")):
            f = d / f"{name}_{key}.png"
            pixmap(icon_name, 12, "muted", dpr=2.0).save(str(f), "PNG")
            out[key] = str(f)
        # Marca de casilla (✓) y punto de opción: el estado no se comunica sólo con el color
        f = d / f"{name}_check.png"
        pixmap("check", 14, C["on_accent"], dpr=2.0).save(str(f), "PNG")
        out["check"] = str(f)
        dot = QPixmap(32, 32)
        dot.fill(Qt.transparent)
        p = QPainter(dot)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["accent"]))
        p.drawEllipse(8, 8, 16, 16)
        p.end()
        f = d / f"{name}_dot.png"
        dot.save(str(f), "PNG")
        out["dot"] = str(f)
        return out
    except Exception:  # noqa: BLE001 — sin flechas en imagen se usan las de bordes
        return None


class _KeyboardFocus(QObject):
    """Los botones sólo toman el foco con el teclado (Tab), no al hacer clic.
    Así el indicador de foco (borde de acento) aparece al navegar con el teclado y no queda «pegado» tras un clic."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Polish and isinstance(obj, QAbstractButton):
            if obj.focusPolicy() in (Qt.StrongFocus, Qt.WheelFocus, Qt.ClickFocus):
                obj.setFocusPolicy(Qt.TabFocus)
        return False


_focus_filter: _KeyboardFocus | None = None


def install_focus_policy(app: QApplication) -> None:
    global _focus_filter
    if _focus_filter is None:
        _focus_filter = _KeyboardFocus(app)
        app.installEventFilter(_focus_filter)


def apply_theme(name: str, app: QApplication | None = None) -> None:
    app = app or QApplication.instance()
    set_palette(name)
    if app is None:
        return
    install_focus_policy(app)
    app.setPalette(_qpalette())
    app.setStyleSheet(build_qss(arrows=_arrow_files(name)))
    QPixmapCache.clear()
    from ui.components.icons import refresh_icons
    refresh_icons()
    for w in app.allWidgets():
        w.update()
    theme_signals.changed.emit(name)


def current_theme() -> str:
    return C.get("name", "dark")
