"""Sistema de diseño de Libros & Cómics Desktop: tokens (color, tipografía, espaciado, radios) y hoja de estilos QSS.

Identidad: la sala de una biblioteca. Verde botella para lo que se puede pulsar, latón para lo que informa
(formatos, series, progreso) y títulos en letra de imprenta. Las portadas son las protagonistas: superficies
neutras y sin degradados.

`C` es la paleta activa y se actualiza *en el mismo diccionario* al cambiar de tema, de modo que los
componentes que pintan a mano (cuadrícula, lector, comparador) leen siempre los colores vigentes.
Los iconos se regeneran mediante `ui.components.icons.refresh_icons()`.

Contraste (WCAG 2.1, comprobado en tests/test_design.py): texto ≥ 13:1, texto secundario ≥ 6:1,
texto auxiliar, acento y estados ≥ 4,5:1 sobre el fondo en ambos temas.
"""
from __future__ import annotations

# ---------------------------------------------------------------------------------------------- tokens
TITLE_FAMILY = '"Sitka Heading", "Sitka", "Georgia", serif'
FONT_FAMILY = '"Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif'
# Escala tipográfica (pt): seis tamaños y tres pesos (400, 600, 700)
FONT = {"display": 20, "title": 13, "subtitle": 11, "body": 10, "small": 9, "caption": 8.5}
# Escala de espaciado (px), múltiplos de 4
SPACE = {"xxs": 2, "xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24, "xxl": 32}
# Radios (px)
RADIUS = {"sm": 6, "md": 9, "lg": 12, "xl": 16}
# Iconos (px)
ICON = {"sm": 14, "md": 16, "lg": 18, "xl": 48}
# Altura mínima de los controles interactivos (px): ≥ 32 para un área de clic cómoda
CONTROL_H = 32
PAGE_MARGINS = (32, 28, 32, 24)

DARK = {
    "name": "dark",
    "bg": "#0f1416", "sidebar": "#0a0e10", "surface": "#161d20", "surface2": "#1e272a", "surface3": "#293437",
    "border": "#344145", "border_soft": "#222c2f",
    "text": "#eaf0ee", "muted": "#a2b0ad", "faint": "#869592",
    "accent": "#4fc1a6", "accent_hover": "#74d3bc", "accent_dim": "#1d4a40", "accent_soft": "#142b27",
    "on_accent": "#04201a",
    "accent2": "#e0b35c", "accent2_soft": "#2d2617",
    "ok": "#6fce8f", "warn": "#efb45a", "err": "#f28482", "info": "#7dbbe6",
    "shadow": "#000000", "overlay": "rgba(8, 12, 13, 0.74)", "reader_bg": "#080b0c", "cover_ph": "#1e272a",
    "chip": "#182023", "focus": "#e0b35c",
}

LIGHT = {
    "name": "light",
    "bg": "#f5f6f3", "sidebar": "#123f38", "surface": "#ffffff", "surface2": "#edf0eb", "surface3": "#dfe5de",
    "border": "#c8d0c8", "border_soft": "#e0e5de",
    "text": "#17211f", "muted": "#4a5956", "faint": "#62706d",
    "accent": "#0f6e5c", "accent_hover": "#0a5949", "accent_dim": "#b9dcd2", "accent_soft": "#e0f1ec",
    "on_accent": "#ffffff",
    "accent2": "#7d5a12", "accent2_soft": "#f7eed8",
    "ok": "#1f7a45", "warn": "#8d5a06", "err": "#b93232", "info": "#1f659c",
    "shadow": "#1c2a26", "overlay": "rgba(245, 246, 243, 0.86)", "reader_bg": "#dde2dc", "cover_ph": "#dfe5de",
    "chip": "#ffffff", "focus": "#7d5a12",
}
# La barra lateral es oscura en los dos temas (el «lomo» de la aplicación) y tiene sus propios colores
for _t in (DARK, LIGHT):
    _t.update(rail_text="#b9c9c4", rail_on="#ffffff", rail_mark="#e0b35c",
              rail_sel="#1b2a2b" if _t is DARK else "#1f5a50")

# Tonos de las portadas generadas (obras sin portada): apagados y con texto claro legible en ambos temas
COVER_TONES = ["#23554b", "#3b4f63", "#6b4a2b", "#5a3d4f", "#41562f", "#31566b", "#6a3f36", "#4b4770"]

THEMES = {"dark": DARK, "light": LIGHT}
C: dict[str, str] = dict(DARK)


def set_palette(name: str) -> None:
    C.clear()
    C.update(THEMES.get(name, DARK))


def is_dark() -> bool:
    return C.get("name") == "dark"


def build_qss(c: dict | None = None, arrows: dict | None = None) -> str:
    """Hoja de estilos del tema. ``arrows`` = rutas de las imágenes (flechas, marca de casilla, punto de opción)
    generadas por el gestor de temas en el color del tema; sin ellas se dibujan con bordes."""
    c = c or C
    f, r = FONT, RADIUS
    return _image_qss(c, arrows) + f"""
* {{
    font-family: {FONT_FAMILY};
    font-size: {f['body']}pt;
    color: {c['text']};
    outline: none;
}}
QMainWindow, QDialog, #Page {{ background: {c['bg']}; }}

/* ---------------------------------------------------------------- navegación */
QWidget#Rail {{ background: {c['sidebar']}; }}
QLabel#RailMark {{ color: {c['rail_mark']}; font-family: {TITLE_FAMILY}; font-size: 9pt; font-weight: 700; }}
QToolButton#RailButton {{ color: {c['rail_text']}; background: transparent; border: none; border-left: 3px solid transparent;
    border-radius: 0; padding: 7px 2px 6px 0; font-size: {f['caption']}pt; }}
QToolButton#RailButton:hover {{ color: {c['rail_on']}; background: {c['rail_sel']}; }}
QToolButton#RailButton:focus {{ color: {c['rail_on']}; border-left: 3px solid {c['rail_text']}; }}
QToolButton#RailButton:checked {{ color: {c['rail_on']}; background: {c['rail_sel']}; border-left: 3px solid {c['rail_mark']};
    font-weight: 600; }}
QLabel#RailBadge {{ background: {c['rail_mark']}; color: #211803; border-radius: 8px; padding: 0 5px; font-size: 8pt;
    font-weight: 700; }}
QWidget#TopBar {{ background: {c['bg']}; border-bottom: 1px solid {c['border_soft']}; }}
QFrame#SidePanel {{ background: {c['surface']}; border-left: 1px solid {c['border_soft']}; }}
QFrame#Facets {{ background: transparent; border-right: 1px solid {c['border_soft']}; }}
QListWidget#FacetList {{ background: transparent; border: none; }}
QListWidget#FacetList::item {{ padding: 6px 8px; border-radius: 6px; }}
QPlainTextEdit#Tree {{ font-family: "Cascadia Mono", "Consolas", monospace; }}

/* ---------------------------------------------------------------- tipografía */
QLabel#H1 {{ font-family: {TITLE_FAMILY}; font-size: {f['display']}pt; font-weight: 700; }}
QLabel#H2 {{ font-family: {TITLE_FAMILY}; font-size: {f['title']}pt; font-weight: 600; }}
QLabel#H3 {{ font-size: {f['subtitle']}pt; font-weight: 600; }}
QLabel#Muted {{ color: {c['muted']}; }}
QLabel#Faint {{ color: {c['faint']}; font-size: {f['small']}pt; }}
QLabel#Desc {{ color: {c['muted']}; }}
QLabel#Eyebrow {{ color: {c['accent']}; font-size: {f['caption']}pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#StatValue {{ font-family: {TITLE_FAMILY}; font-size: {f['display']}pt; font-weight: 700; }}

/* ---------------------------------------------------------------- etiquetas de estado: texto + borde, nunca sólo color */
QLabel#Badge {{ background: {c['surface3']}; color: {c['muted']}; border-radius: {r['sm']}px; padding: 2px 8px;
    font-size: {f['caption']}pt; }}
QLabel#BadgeAccent {{ background: {c['accent_soft']}; color: {c['accent']}; border: 1px solid {c['accent_dim']};
    border-radius: {r['sm']}px; padding: 1px 7px; font-size: {f['caption']}pt; font-weight: 600; }}
QLabel#BadgeOk {{ background: transparent; color: {c['ok']}; border: 1px solid {c['ok']}; border-radius: {r['sm']}px;
    padding: 1px 7px; font-size: {f['caption']}pt; font-weight: 600; }}
QLabel#BadgeWarn {{ background: transparent; color: {c['warn']}; border: 1px solid {c['warn']}; border-radius: {r['sm']}px;
    padding: 1px 7px; font-size: {f['caption']}pt; font-weight: 600; }}
QLabel#BadgeErr {{ background: transparent; color: {c['err']}; border: 1px solid {c['err']}; border-radius: {r['sm']}px;
    padding: 1px 7px; font-size: {f['caption']}pt; font-weight: 600; }}
QLabel#BadgeOff {{ background: transparent; color: {c['faint']}; border: 1px dashed {c['faint']}; border-radius: {r['sm']}px;
    padding: 1px 7px; font-size: {f['caption']}pt; }}
QLabel#FormatTag {{ background: {c['accent2_soft']}; color: {c['accent2']}; border-radius: {r['sm']}px; padding: 1px 7px;
    font-size: {f['caption']}pt; font-weight: 700; }}
QLabel#OkText {{ color: {c['ok']}; }}
QLabel#WarnText {{ color: {c['warn']}; }}
QLabel#ErrText {{ color: {c['err']}; }}
QLabel#Toast {{ background: {c['surface3']}; color: {c['text']}; padding: 12px 16px; border-radius: {r['lg']}px;
    border: 1px solid {c['border']}; border-left: 3px solid {c['accent']}; }}

/* ---------------------------------------------------------------- superficies */
QFrame#Card {{ background: {c['surface']}; border: 1px solid {c['border_soft']}; border-radius: {r['xl']}px; }}
QFrame#CardFlat {{ background: {c['surface']}; border-radius: {r['xl']}px; }}
QFrame#Hero {{ background: {c['surface']}; border: 1px solid {c['border_soft']}; border-radius: {r['xl']}px; }}
QFrame#Separator {{ background: {c['border_soft']}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#Banner {{ background: {c['accent2_soft']}; border: 1px solid {c['border_soft']}; border-left: 3px solid {c['accent2']};
    border-radius: {r['lg']}px; }}
QFrame#WarnBanner {{ background: transparent; border: 1px solid {c['warn']}; border-left: 3px solid {c['warn']};
    border-radius: {r['lg']}px; }}
QFrame#EmptyCard {{ background: transparent; border: 1px dashed {c['border']}; border-radius: {r['xl']}px; }}

/* ---------------------------------------------------------------- botones */
QPushButton {{
    background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: {r['md']}px;
    padding: 6px 14px; color: {c['text']}; min-height: 20px;
}}
QPushButton:hover {{ background: {c['surface3']}; }}
QPushButton:pressed {{ background: {c['border']}; }}
QPushButton:focus {{ border: 1px solid {c['focus']}; }}
QPushButton:disabled {{ color: {c['faint']}; background: transparent; border: 1px dashed {c['border']}; }}
QPushButton#Primary {{ background: {c['accent']}; border: 1px solid {c['accent']}; color: {c['on_accent']}; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#Primary:focus {{ border: 1px solid {c['text']}; }}
QPushButton#Primary:disabled {{ background: {c['accent_dim']}; border: 1px solid {c['accent_dim']}; color: {c['muted']}; }}
QPushButton#Danger {{ color: {c['err']}; }}
QPushButton#Danger:hover {{ border-color: {c['err']}; }}
QPushButton#Ghost {{ background: transparent; border: 1px solid transparent; color: {c['muted']}; padding: 6px 10px; }}
QPushButton#Ghost:hover {{ color: {c['text']}; background: {c['surface2']}; }}
QPushButton#Ghost:focus {{ border: 1px solid {c['focus']}; }}
QPushButton#Ghost:checked {{ color: {c['accent']}; background: {c['accent_soft']}; }}
QPushButton#Ghost:disabled {{ border: 1px solid transparent; }}
QPushButton#Chip {{ background: {c['chip']}; border: 1px solid {c['border']}; border-radius: 15px; padding: 4px 12px;
    min-height: 20px; color: {c['muted']}; }}
QPushButton#Chip:hover {{ color: {c['text']}; border-color: {c['faint']}; }}
QPushButton#Chip:focus {{ border-color: {c['focus']}; }}
QPushButton#Chip:checked {{ background: {c['accent_soft']}; border-color: {c['accent']}; color: {c['text']}; font-weight: 600; }}
QPushButton#Segment {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 5px 16px;
    color: {c['muted']}; font-weight: 600; min-height: 20px; }}
QPushButton#Segment:hover {{ color: {c['text']}; }}
QPushButton#Segment:focus {{ border-color: {c['focus']}; }}
QPushButton#Segment:checked {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; }}
QPushButton#FormatTile {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: {r['lg']}px;
    padding: 10px 12px; text-align: left; color: {c['muted']}; min-height: 58px; }}
QPushButton#FormatTile:hover {{ border-color: {c['faint']}; color: {c['text']}; }}
QPushButton#FormatTile:focus {{ border-color: {c['focus']}; }}
QPushButton#FormatTile:checked {{ background: {c['accent_soft']}; border: 2px solid {c['accent']}; color: {c['text']};
    font-weight: 600; }}
QFrame#SegmentBar {{ background: {c['surface2']}; border: 1px solid {c['border_soft']}; border-radius: 10px; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 6px; }}
QToolButton:hover {{ background: {c['surface3']}; }}
QToolButton:focus {{ border-color: {c['focus']}; }}
QToolButton:checked {{ background: {c['accent_soft']}; border-color: {c['accent_dim']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* ---------------------------------------------------------------- campos */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QDateEdit {{
    background: {c['surface']}; border: 1px solid {c['border']}; border-radius: {r['md']}px; padding: 6px 10px;
    selection-background-color: {c['accent_dim']}; selection-color: {c['text']};
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit {{ min-height: 20px; }}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {c['faint']}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {c['focus']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {c['faint']}; background: {c['surface2']}; }}
QLineEdit#Search {{ border-radius: 19px; padding: 8px 14px; background: {c['surface']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {c['surface']}; border: 1px solid {c['border']}; padding: 4px;
    selection-background-color: {c['accent_soft']}; selection-color: {c['text']}; outline: none; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 18px; border: none; }}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator {{ border: 1px solid {c['faint']}; border-radius: 5px; background: {c['surface']}; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {c['accent']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
QCheckBox::indicator:disabled {{ background: {c['surface2']}; border-color: {c['border']}; }}
QCheckBox:focus, QRadioButton:focus {{ color: {c['accent']}; }}
QRadioButton::indicator {{ border: 1px solid {c['faint']}; border-radius: 9px; background: {c['surface']}; }}
QRadioButton::indicator:checked {{ border: 1px solid {c['accent']}; background: {c['surface']}; }}

/* ---------------------------------------------------------------- progreso */
QProgressBar {{ background: {c['surface3']}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px;
    text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 4px; }}
QProgressBar#Thin {{ max-height: 4px; min-height: 4px; border-radius: 2px; }}
QProgressBar#Thin::chunk {{ border-radius: 2px; }}
QSlider::groove:horizontal {{ height: 4px; background: {c['surface3']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {c['accent']}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover {{ background: {c['accent_hover']}; }}

/* ---------------------------------------------------------------- desplazamiento */
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['surface3']}; border-radius: 4px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {c['faint']}; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['surface3']}; border-radius: 4px; min-width: 36px; }}
QScrollBar::handle:horizontal:hover {{ background: {c['faint']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------------------------------------------------------------- listas y tablas */
QListView, QListWidget, QTreeWidget, QTreeView, QTableWidget, QTableView {{
    background: {c['surface']}; border: 1px solid {c['border_soft']}; border-radius: {r['lg']}px;
    alternate-background-color: {c['surface']}; padding: 4px;
}}
QListView#Grid {{ background: transparent; border: none; }}
QListWidget::item, QTreeWidget::item, QTreeView::item {{ padding: 6px 6px; border-radius: 6px; }}
QListWidget::item:selected, QTreeWidget::item:selected, QTreeView::item:selected, QTableWidget::item:selected {{
    background: {c['accent_soft']}; color: {c['text']}; }}
QListWidget::item:hover, QTreeWidget::item:hover, QTreeView::item:hover {{ background: {c['surface2']}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {c['surface']}; color: {c['faint']}; border: none; border-bottom: 1px solid {c['border_soft']};
    padding: 8px 6px; font-weight: 600; font-size: {f['small']}pt; }}
QTableCornerButton::section {{ background: {c['surface']}; border: none; }}

QTabWidget::pane {{ border: none; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {c['muted']}; padding: 8px 14px; margin-right: 4px; border: none;
    border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {c['text']}; border-bottom-color: {c['accent']}; }}
QTabBar::tab:hover {{ color: {c['text']}; }}

/* ---------------------------------------------------------------- menús, diálogos, varios */
QToolTip {{ background: {c['surface3']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 6px 8px; border-radius: 6px; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['border']}; padding: 6px; border-radius: {r['lg']}px; }}
QMenu::item {{ padding: 7px 24px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c['accent_soft']}; color: {c['text']}; }}
QMenu::item:disabled {{ color: {c['faint']}; }}
QMenu::separator {{ height: 1px; background: {c['border_soft']}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QGroupBox {{ border: 1px solid {c['border_soft']}; border-radius: {r['lg']}px; margin-top: 18px; padding: 16px 14px 14px 14px;
    background: {c['surface']}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 4px; color: {c['muted']}; font-weight: 600; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {c['border_soft']}; }}
QGraphicsView {{ background: {c['reader_bg']}; border: none; }}
QGraphicsView#Compare {{ border-radius: {r['lg']}px; }}
QMessageBox {{ background: {c['bg']}; }}
QMessageBox QLabel {{ color: {c['text']}; }}
QDialogButtonBox QPushButton {{ min-width: 96px; }}
QStatusBar {{ background: {c['sidebar']}; color: {c['muted']}; }}
#ReaderBar, #ReaderBottom {{ background: {c['surface']}; }}
#ReaderBar {{ border-bottom: 1px solid {c['border_soft']}; }}
#ReaderBottom {{ border-top: 1px solid {c['border_soft']}; }}
QLabel#ReaderToast {{ background: {c['surface3']}; color: {c['text']}; padding: 10px 16px; border-radius: 10px;
    border: 1px solid {c['border']}; }}
QFrame#CropFrame {{ background: {c['reader_bg']}; border-radius: {r['lg']}px; }}
"""


def _image_qss(c: dict, arrows: dict | None) -> str:
    if arrows:
        def u(k):
            return arrows[k].replace("\\", "/")
        out = (f'QComboBox::down-arrow {{ image: url("{u("down")}"); width: 12px; height: 12px; margin-right: 8px; }}\n'
               f'QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{u("up")}"); width: 10px; height: 10px; }}\n'
               f'QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{u("down")}"); width: 10px; height: 10px; }}\n')
        if "check" in arrows:
            out += f'QCheckBox::indicator:checked {{ image: url("{u("check")}"); }}\n'
        if "dot" in arrows:
            out += f'QRadioButton::indicator:checked {{ image: url("{u("dot")}"); }}\n'
        return out
    return (f"QComboBox::down-arrow {{ image: none; border-left: 4px solid transparent; border-right: 4px solid "
            f"transparent; border-top: 5px solid {c['muted']}; width: 0; height: 0; margin-right: 8px; }}\n")


# Compatibilidad con código que importa QSS directamente
QSS = build_qss(DARK)
