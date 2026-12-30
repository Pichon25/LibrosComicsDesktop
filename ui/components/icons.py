"""Iconos vectoriales de trazo (estilo lineal coherente) renderizados con QtSvg.

Los colores se indican por *rol* de la paleta ("muted", "accent", "warn"…) o en hexadecimal. Los
widgets creados con `set_icon()`/`set_pixmap()` recuerdan su icono y se regeneran al cambiar de tema
con `refresh_icons()`.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from ui.styles.theme import C

_P = {
    "import_": '<path d="M12 15V3M8 7l4-4 4 4M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/>',
    "collections": '<rect x="3" y="8" width="11" height="13" rx="1.5"/><path d="M7 8V5.5A1.5 1.5 0 0 1 8.500 4H17a1.500 1.500 0 0 1 1.500 1.500V18H14M11 4V3h9a1 1 0 0 1 1 1v11"/>',
    "reader": '<path d="M12 6.500C10 5 6.500 4.500 3 5v14c3.500-.5 7 0 9 1.500 2-1.500 5.500-2 9-1.500V5c-3.500-.5-7 0-9 1.500zM12 6.500v14"/>',
    "comic": '<rect x="4" y="3" width="16" height="18" rx="1.500"/><path d="M4 10h16M11 10v11M11 15.500h9"/>',
    "strip": '<rect x="7" y="2.500" width="10" height="5.500"/><rect x="7" y="9.500" width="10" height="5.500"/><path d="M7 21.500v-5h10v5"/>',
    "thumbs": '<rect x="3" y="4" width="5" height="7"/><rect x="3" y="13" width="5" height="7"/><rect x="11" y="4" width="10" height="16"/>',
    "font": '<path d="M4 19 9.500 5h1L16 19M6 14.500h8M16 19c0-5 5-5 5-2.500S16.500 20 16.500 17"/>',
    "fit_height": '<path d="M12 3v18M8.500 6.500 12 3l3.500 3.500M8.500 17.500 12 21l3.500-3.500M4 3h2M4 21h2M18 3h2M18 21h2"/>',
    "home": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "explore": '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
    "library": '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="m16.2 4.8 3.4-.9 3.4 15.4-3.4.9z"/>',
    "download": '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>',
    "optimize": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "storage": '<rect x="3" y="13" width="18" height="7" rx="2"/><path d="M5 13 8 4h8l3 9M7 16.5h.01M11 16.5h.01"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    "play": '<path d="M7 4.5v15l12-7.5z"/>',
    "star": '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z"/>',
    "import": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 10v6M9 13h6"/>',
    "file": '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5M12 11v6M9 14h6"/>',
    "export": '<path d="M12 15V3M7 8l5-5 5 5M5 14v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "resume": '<path d="M7 4.5v15l12-7.5z"/>',
    "check": '<path d="m5 12 5 5 9-10"/>',
    "left": '<path d="m15 5-7 7 7 7"/>',
    "right": '<path d="m9 5 7 7-7 7"/>',
    "up": '<path d="m5 15 7-7 7 7"/>',
    "down": '<path d="m5 9 7 7 7-7"/>',
    "fullscreen": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
    "bookmark": '<path d="M6 3h12v18l-6-4-6 4z"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
    "usb": '<rect x="7" y="10" width="10" height="11" rx="2"/><path d="M9 10V3h6v7M10.5 6h.01M13.5 6h.01"/>',
    "compare": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M12 4v16"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "zoom_in": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M8 11h6"/>',
    "fit_width": '<path d="M3 12h18M6 9l-3 3 3 3M18 9l3 3-3 3M3 4v16M21 4v16"/>',
    "fit_screen": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M9 9h6v6H9z"/>',
    "book_open": '<path d="M2 5h7a3 3 0 0 1 3 3v12a2 2 0 0 0-2-2H2zM22 5h-7a3 3 0 0 0-3 3v12a2 2 0 0 1 2-2h8z"/>',
    "page": '<rect x="6" y="3" width="12" height="18" rx="2"/>',
    "swap": '<path d="M4 8h14l-4-4M20 16H6l4 4"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5h.01"/>',
    "warning": '<path d="M12 3 2 20h20zM12 10v4M12 17h.01"/>',
    "sparkle": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16zM14 6l4 4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "unlink": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1M3 3l18 18"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14M2 6h14a2 2 0 0 1 2 2v14"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "filter": '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
    "sort": '<path d="M7 4v16M3 16l4 4 4-4M17 20V4M13 8l4-4 4 4"/>',
    "backup": '<path d="M4 7c0-2 3.6-3 8-3s8 1 8 3-3.6 3-8 3-8-1-8-3z"/><path d="M4 7v10c0 2 3.6 3 8 3s8-1 8-3V7M4 12c0 2 3.6 3 8 3s8-1 8-3"/>',
    "merge": '<path d="M6 3v6a6 6 0 0 0 6 6h6M15 12l3 3-3 3M6 21v-3"/>',
    "hash": '<path d="M5 9h14M5 15h14M10 3 8 21M16 3l-2 18"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "copy": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "dots": '<path d="M5 12h.01M12 12h.01M19 12h.01"/>',
    "kobo": '<rect x="5" y="2.5" width="14" height="19" rx="2.5"/><path d="M8 6h8v10H8zM11 19h2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
}


def resolve(color: str | None, default: str = "muted") -> str:
    if not color:
        return C[default]
    return C.get(color, color)


def _svg(name: str, color: str, filled: bool = False) -> bytes:
    fill = color if filled else "none"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="{fill}" stroke="{color}" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_P[name]}</svg>').encode()


@lru_cache(maxsize=1024)
def _pixmap(name: str, size: int, color: str, filled: bool, dpr: float) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(_svg(name, color, filled)))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, 0, size * dpr, size * dpr))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def pixmap(name: str, size: int = 18, color: str | None = None, filled: bool = False, dpr: float = 2.0) -> QPixmap:
    return _pixmap(name, size, resolve(color), filled, dpr)


@lru_cache(maxsize=512)
def _icon(name: str, color: str, filled: bool, text: str, accent: str, faint: str) -> QIcon:
    ic = QIcon()
    ic.addPixmap(_pixmap(name, 20, color, filled, 2.0), QIcon.Normal, QIcon.Off)
    ic.addPixmap(_pixmap(name, 20, text if color == C["muted"] else color, filled, 2.0), QIcon.Active, QIcon.Off)
    ic.addPixmap(_pixmap(name, 20, accent, filled, 2.0), QIcon.Normal, QIcon.On)
    ic.addPixmap(_pixmap(name, 20, faint, filled, 2.0), QIcon.Disabled, QIcon.Off)
    return ic


def icon(name: str, color: str | None = None, filled: bool = False) -> QIcon:
    on = C["rail_on"] if color == "rail_text" else C["accent"]        # la barra lateral es oscura en los dos temas
    return _icon(name, resolve(color), filled, C["text"], on, C["faint"])


def set_icon(w: QAbstractButton, name: str, color: str | None = None, filled: bool = False) -> None:
    """Asigna un icono que se regenera solo al cambiar de tema. `color` debe ser un rol de la paleta."""
    w.setProperty("_ki", (name, color, filled))
    w.setIcon(icon(name, color, filled))


def set_pixmap(lbl: QLabel, name: str, size: int = 18, color: str | None = None, filled: bool = False) -> None:
    lbl.setProperty("_kp", (name, size, color, filled))
    lbl.setPixmap(pixmap(name, size, color, filled))


def refresh_icons() -> None:
    """Vuelve a generar todos los iconos registrados con los colores del tema activo."""
    for w in QApplication.allWidgets():
        ki = w.property("_ki")
        if ki and isinstance(w, QAbstractButton):
            name, color, filled = ki
            w.setIcon(icon(name, color, filled))
            continue
        kp = w.property("_kp")
        if kp and isinstance(w, QLabel):
            name, size, color, filled = kp
            w.setPixmap(pixmap(name, size, color, filled))
