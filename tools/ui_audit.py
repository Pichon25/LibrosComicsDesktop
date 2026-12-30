"""Auditoría visual automática de la interfaz de escritorio (Qt), con datos de ejemplo.

Uso:  python tools/ui_audit.py CARPETA [--themes=dark,light] [--sizes=1280x720,1920x1080] [--no-shots]

Abre todas las secciones, diálogos y lectores sobre los widgets reales, guarda una captura de cada uno y busca textos
recortados, elementos que se salen o se solapan, controles demasiado pequeños (< 24 px) y contraste insuficiente (WCAG).

Usa un LIBROSCOMICS_HOME temporal: no toca la biblioteca real.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

# Capas superpuestas a propósito (insignias, avisos flotantes)
OVERLAYS = {"RailBadge", "Toast", "ReaderToast", "qt_scrollarea_viewport", "qt_scrollarea_vcontainer",
            "qt_scrollarea_hcontainer"}
SIZES = [(1280, 720), (1366, 768), (1600, 900), (1920, 1080)]
MIN_TARGET = 24


def contrast(a: str, b: str) -> float:
    def lum(h):
        h = h.lstrip("#")
        r, g, bl = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        f = (lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl)
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# (primer plano, fondo, mínimo): texto normal ≥ 4,5:1 (WCAG AA)
CONTRAST_PAIRS = [("text", "bg", 7.0), ("text", "surface", 7.0), ("muted", "bg", 4.5), ("muted", "surface", 4.5),
                  ("muted", "surface2", 4.5), ("faint", "bg", 4.5), ("faint", "surface", 4.5),
                  ("accent", "bg", 4.5), ("accent", "surface", 4.5), ("on_accent", "accent", 4.5),
                  ("rail_text", "sidebar", 4.5), ("rail_on", "rail_sel", 4.5), ("rail_mark", "sidebar", 3.0), ("ok", "surface", 4.5), ("warn", "surface", 4.5), ("err", "surface", 4.5),
                  ("info", "surface", 4.5), ("accent2", "accent2_soft", 4.5), ("text", "accent_soft", 7.0)]


def check_contrast() -> list[dict]:
    from ui.styles.theme import THEMES
    out = []
    for name, pal in THEMES.items():
        for fg, bg, need in CONTRAST_PAIRS:
            if fg not in pal or bg not in pal:      # tokens que no existen en versiones anteriores
                continue
            ratio = contrast(pal[fg], pal[bg])
            out.append({"theme": name, "fg": fg, "bg": bg, "ratio": round(ratio, 2), "min": need, "ok": ratio >= need})
    return out


def _visible(w) -> bool:
    return w.isVisible() and w.width() > 0 and w.height() > 0


def _name(w) -> str:
    from PySide6.QtWidgets import QAbstractButton, QLabel
    txt = ""
    if isinstance(w, (QLabel, QAbstractButton)):
        txt = (w.text() or w.toolTip() or "").replace("\n", " ")[:50]
    return f"{type(w).__name__}#{w.objectName() or '-'} «{txt}»"


def audit_widget_tree(root) -> list[dict]:
    """Incidencias en los widgets visibles bajo ``root``."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QCheckBox, QComboBox, QLabel,
                                   QRadioButton, QScrollArea, QWidget)
    issues = []
    for w in [root, *root.findChildren(QWidget)]:
        if not _visible(w) or not w.isVisibleTo(root.window()):
            continue
        # Elementos dentro de zonas desplazables o fuera de la vista actual no se evalúan por posición
        par = w.parentWidget()
        in_scroll = False
        p = par
        while p is not None:
            if isinstance(p, QAbstractScrollArea):
                in_scroll = True
                break
            p = p.parentWidget()
        if isinstance(w, QLabel) and not w.wordWrap() and w.pixmap().isNull() and w.text() \
                and w.textFormat() != Qt.RichText and "<" not in w.text():
            fm = w.fontMetrics()
            need = max(fm.horizontalAdvance(line) for line in w.text().split("\n"))
            cr = w.contentsRect()
            avail = cr.width() - 2 * w.margin() - w.indent() if w.indent() > 0 else cr.width() - 2 * w.margin()
            if need > avail + 2:
                issues.append({"type": "texto recortado", "widget": _name(w), "need": need, "have": avail})
        elif isinstance(w, QAbstractButton) and w.text() and not isinstance(w, (QCheckBox, QRadioButton)):
            need = w.sizeHint().width()
            if need > w.width() + 2:
                issues.append({"type": "botón recortado", "widget": _name(w), "need": need, "have": w.width()})
        if isinstance(w, QComboBox) and w.currentText():
            fm = w.fontMetrics()
            need = fm.horizontalAdvance(w.currentText()) + 44      # texto + relleno + flecha
            if need > w.width() + 2:
                issues.append({"type": "desplegable recortado", "widget": f"QComboBox «{w.currentText()[:40]}»",
                               "need": need, "have": w.width()})
        # Los botones internos de QLineEdit (lupa decorativa, borrar) son de Qt y tienen su tamaño estándar
        if isinstance(w, QAbstractButton) and w.isEnabled() and type(par).__name__ != "QLineEdit":
            min_side = 16 if isinstance(w, (QCheckBox, QRadioButton)) else MIN_TARGET
            if w.height() < min_side or (w.width() < min_side and not isinstance(w, (QCheckBox, QRadioButton))):
                issues.append({"type": "área de clic pequeña", "widget": _name(w),
                               "size": f"{w.width()}x{w.height()}"})
        # Elementos hermanos que se pisan (p. ej. chips o desplegables comprimidos por el layout)
        if par is not None and w.isWindow() is False and w.objectName() not in OVERLAYS:
            g = w.geometry()
            for sib in par.children():
                if sib is w or not isinstance(sib, QWidget) or not _visible(sib) or sib.isWindow():
                    continue
                if sib.objectName() in OVERLAYS or id(sib) < id(w):
                    continue
                inter = g.intersected(sib.geometry())
                if inter.width() > 2 and inter.height() > 2:
                    issues.append({"type": "elementos solapados", "widget": f"{_name(w)} ↔ {_name(sib)}",
                                   "overlap": f"{inter.width()}x{inter.height()}"})
        if par is not None and not in_scroll and not isinstance(par, QScrollArea) and w.isWindow() is False:
            g = w.geometry()
            if g.right() > par.width() + 2 or g.bottom() > par.height() + 2 or g.left() < -2 or g.top() < -2:
                issues.append({"type": "se sale del contenedor", "widget": _name(w),
                               "geom": f"{g.x()},{g.y()} {g.width()}x{g.height()} en {par.width()}x{par.height()}"})
    return issues


def main(out: Path, themes, sizes, shots: bool = True) -> int:
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    from app.core.context import AppContext
    from app.sources.base import SearchPage, Source, SourceWork
    from tools import demo
    from ui.bus import Ui
    from ui.styles.manager import apply_theme
    from ui.windows.main_window import MainWindow
    from ui.windows.open_reader import open_reader

    class Offline(Source):
        """Resultados fijos: la auditoría no usa internet."""
        id, name, languages, content_types = "demo", "Biblioteca de muestra", ("es",), ("book", "comic")
        capabilities = ("catalog", "public_domain", "loan", "external")

        def works(self):
            base = [("Fábulas del monte", "public"), ("Crónica de un naufragio imaginario", "open"), ("El sastre y la luna", "borrowable"),
                    ("Aventuras de Tobías", "external"), ("Atlas de lugares que no existen", "store"), ("Cuentos de la vía", "pending")]
            text = "Descripción de ejemplo de una obra inventada, con la longitud suficiente para ocupar las dos líneas que reserva la lista y comprobar el recorte. " * 2
            out = [SourceWork("demo", str(i), t, text, "Autoría de muestra", language="es", url="https://example.org",
                              extra={"access": a, "year": 1900 + i, "content_type": "book", "license": "CC BY-SA" if a == "open" else None}) for i, (t, a) in enumerate(base)]
            return [*out, SourceWork("demo", "6", "¿Dónde puedo leer las fábulas del monte?", "Un comentario de ejemplo en un foro.", "Alguien", url="https://example.org/foro", extra={
                "access": "pending", "post": True, "community": "Foro de muestra", "date": "2026-01-02", "links": ["https://example.org/libro-de-ejemplo", "https://tienda.example.org/x"]})]

        def search_page(self, query="", page=1, filters=None):
            return SearchPage(self.works())

        def get_work(self, key):
            return self.works()[int(key)]

        def get_formats(self, key):
            from app.sources.base import BookFormat
            return [BookFormat("e", "EPUB", "https://example.org/a.epub", ".epub", size=812000, recommended=True),
                    BookFormat("t", "Texto", "https://example.org/a.txt", ".txt", size=240000)]

    out.mkdir(parents=True, exist_ok=True)
    ctx = AppContext()
    home = Path(os.environ["LIBROSCOMICS_HOME"])
    ids = demo.fill(ctx, home / "muestras")
    ctx.registry.register(Offline())
    from app.services.discovery import Found
    from app.services.links import LinkChecker, LinkReport
    ctx.links = LinkChecker()
    ctx.links.check = lambda u: LinkReport(u, "gone", "La página ya no existe (404).") if "tienda" in u else LinkReport(u, "ok", "Responde", u)
    ctx.discovery.add([Found("https://catalogo.example.org/opds", "Catálogo de ejemplo", "repository", "opds", "Registro de catálogos OPDS (Thorium)", "Acceso abierto."),
                       Found("https://foro.example.org/c/libros", "Libros y lectores", "community", "lemmy", "Buscador de comunidades de Lemmy", "1200 miembros."),
                       Found("https://web.example.org/", "Una web de lectura", "repository", "web", "Añadida por ti", "No ofrece ningún catálogo.")])
    apply_theme(themes[0])
    ui = Ui(ctx)
    w = MainWindow(ui)
    w.show()

    def pump(ms=250):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    P = w.pages

    def explore(panel=None, view="list", advanced=False):
        ex = P["explore"]
        ex.view.set_current(view)
        ex._view(view)
        ex.adv_btn.setChecked(advanced)
        ex._toggle_advanced()
        ex.loaded = True
        w.show_page("explore")
        ex.source.setCurrentIndex(ex.source.findData("demo"))
        ex.search()
        pump(400)
        if panel is not None:
            ex.show_item(panel)
            pump(300)

    def library(view="grid", panel=False, filters=True):
        w.panel.hide_panel()
        ui.set("library_view", view)
        P["library"]._apply_view()
        w.show_page("library")
        if panel:
            ui.showWork.emit(ids["isla"])

    def collection():
        w.panel.hide_panel()
        ui.showGroup.emit(ids["coleccion"])

    def collections():
        P["collections"].gid = None
        w.show_page("collections")
        P["collections"].back()

    def readers(tab):
        w.show_page("readers")
        P["readers"].tabs.setCurrentIndex(tab)

    def optimizer(tab):
        ui.optimizeWorks.emit([ids["isla"], ids["tiza"], ids["faro"]])
        P["optimizer"].tabs.setCurrentIndex(tab)
        pump(700)

    def exports():
        ui.exportWorks.emit([x.id for x in ctx.works.in_group(ids["saga"])])
        P["exports"].root_.setText("Mi colección")
        P["exports"].dest.setText("E:\\")
        pump(200)

    screens = {"inicio": lambda: (w.panel.hide_panel(), w.show_page("home")), "biblioteca": library,
               "biblioteca_lista": lambda: library("list"), "ficha": lambda: library(panel=True), "explorar": explore,
               "explorar_ficha": lambda: explore(0), "explorar_foro": lambda: explore(6), "explorar_portadas": lambda: explore(view="grid"),
               "explorar_campos": lambda: explore(advanced=True), "fuentes": lambda: w.show_page("sources:installed"),
               "fuentes_descubiertas": lambda: w.show_page("sources:found"), "fuentes_investigadas": lambda: w.show_page("sources:directory"), "colecciones": collections,
               "coleccion": collection, "descargas": lambda: w.show_page("downloads"), "lectores": lambda: readers(0),
               "lectores_preferencias": lambda: readers(3), "optimizador": lambda: optimizer(0),
               "optimizador_ajustes": lambda: optimizer(1), "exportaciones": exports, "configuracion": lambda: w.show_page("settings")}

    def dialogs():
        from app.services.duplicates import compare
        from ui.dialogs.cover_editor import CoverEditorDialog
        from ui.dialogs.duplicates import DuplicatesDialog
        from ui.dialogs.edit_work import EditWorkDialog
        from ui.dialogs.import_dialog import ImportDialog
        from ui.dialogs.page_order import PageOrderDialog
        from ui.dialogs.pick_group import PickGroupDialog
        from ui.dialogs.source_dialogs import AddSourceDialog, ConfigDialog
        from ui.pages.collections import EditGroupDialog, PickWorksDialog, ReorderDialog
        work = ctx.works.get(ids["isla"])
        for tab in range(4):
            d = EditWorkDialog(ui, work, w)
            d.tabs.setCurrentIndex(tab)
            yield f"editar_{tab}", d
        yield "portada", CoverEditorDialog(ui, ids["isla"], None, w)
        yield "portada_grupo", CoverEditorDialog(ui, None, ids["saga"], w)
        yield "importar", ImportDialog(ui, [str(home / "muestras")], w)
        dup = DuplicatesDialog(ui, w)
        pump(300)
        a, b = ctx.works.get(ids["tiza"]), ctx.works.get(ids["tiza"])
        b.id = -1
        dup.show_matches([compare(a, b)])
        yield "duplicados", dup
        yield "orden_paginas", PageOrderDialog(ui, work, work.main_file, w)
        yield "agrupar", PickGroupDialog(ui, parent=w)
        yield "fuente_nueva", AddSourceDialog(ui, None, w)
        yield "fuente_configurar", ConfigDialog(ui, ctx.registry.get("wikisource"), w)
        yield "fuente_clave", ConfigDialog(ui, ctx.registry.get("googlebooks"), w)
        yield "grupo", EditGroupDialog(ui, ctx.groups.get(ids["coleccion"]), w)
        yield "elegir_obras", PickWorksDialog(ui, set(), w)
        yield "reordenar", ReorderDialog(ctx.works.in_group(ids["saga"]), w)

    report = {"contrast": check_contrast(), "screens": []}

    def record(name, theme, size, widget, folder):
        report["screens"].append({"screen": name, "theme": theme, "size": f"{size[0]}x{size[1]}", "issues": audit_widget_tree(widget)})
        if shots:
            widget.grab().save(str(folder / f"{name}.png"))

    for theme in themes:
        apply_theme(theme)
        for n, size in enumerate(sizes):
            w.resize(*size)
            d = out / theme / f"{size[0]}x{size[1]}"
            d.mkdir(parents=True, exist_ok=True)
            for name, show in screens.items():
                show()
                pump()
                record(name, theme, size, w, d)
            if n == 0:
                for name, dlg in dialogs():
                    dlg.show()
                    pump(350)
                    record("dlg_" + name, theme, size, dlg, d)
                    dlg.close()
            for name, wid, setup in (
                    ("lector_comic", ids["isla"], lambda r: r.set_mode("single")),
                    ("lector_comic_doble", ids["isla"], lambda r: (r.set_mode("double"), r.goto(1), r.thumbs.isHidden() and r.toggle_thumbs())),
                    ("lector_comic_tira", ids["isla"], lambda r: r.set_mode("strip")),
                    ("lector_libro", ids["faro"], lambda r: None),
                    ("lector_libro_ajustes", ids["faro"], lambda r: (r.toggle_side(), r.toggle_style(), r.theme_box.setCurrentIndex(2)))):
                r = open_reader(ui, wid)
                r.resize(*size)
                r.show()
                pump(350)
                setup(r)
                pump(450)
                record(name, theme, size, r, d)
                if name == "lector_libro_ajustes":
                    r.theme_box.setCurrentIndex(0)
                r.close()
    bad = [c for c in report["contrast"] if not c["ok"]]
    total = sum(len(s["issues"]) for s in report["screens"])
    lines = [f"Pantallas auditadas: {len(report['screens'])}", f"Incidencias de composición: {total}",
             f"Pares de contraste por debajo del mínimo: {len(bad)} de {len(report['contrast'])}"]
    lines += [f"  contraste {c['theme']}: {c['fg']} sobre {c['bg']} = {c['ratio']} (mínimo {c['min']})" for c in bad]
    seen = set()
    for s in report["screens"]:
        for i in s["issues"]:
            key = (s["screen"], i["type"], i["widget"])
            if key not in seen:
                seen.add(key)
                extra = {k: v for k, v in i.items() if k not in ("type", "widget")}
                lines.append(f"  [{s['theme']} {s['size']}] {s['screen']}: {i['type']} — {i['widget']} {extra}")
    (out / f"informe_{'_'.join(themes)}.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:120]))
    w.hide()
    w.close()
    ctx.close()
    return 1 if bad or total else 0


if __name__ == "__main__":
    os.environ["LIBROSCOMICS_HOME"] = tempfile.mkdtemp(prefix="lcd_auditoria_")   # nunca la biblioteca real
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    sizes = [tuple(int(x) for x in s.split("x")) for s in opts["sizes"].split(",")] if "sizes" in opts else SIZES
    sys.exit(main(Path(args[0]) if args else ROOT / "build_shots", opts.get("themes", "dark,light").split(","), sizes,
                  "--no-shots" not in sys.argv))
