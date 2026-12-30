"""Libros & Cómics Desktop — biblioteca, lector, optimizador y exportador de libros y cómics.

Uso:
    python main.py                  inicia la aplicación
    python main.py ARCHIVO…         inicia la aplicación y propone importar esos archivos o carpetas
    python main.py --selftest RUTA  comprueba recursos, base de datos, fuentes, lectores, conversiones e interfaz con
                                    datos temporales y escribe el resultado en RUTA
"""
from __future__ import annotations

import logging
import os
import sys


def selftest(out: str | None) -> int:
    """Prueba de humo sin interacción, válida también sobre el ejecutable."""
    import tempfile
    import time
    import traceback
    from pathlib import Path

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["LIBROSCOMICS_HOME"] = tempfile.mkdtemp(prefix="lcd_selftest_")     # nunca la biblioteca del usuario
    lines, st = [], {"ok": True}

    def check(name, fn):
        try:
            detail = fn()
            lines.append(f"OK    {name}" + (f" — {detail}" if detail else ""))
        except Exception as exc:  # noqa: BLE001
            st["ok"] = False
            lines.append(f"FALLO {name} — {type(exc).__name__}: {exc}\n{traceback.format_exc()}")

    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    from app.core import paths
    tmp = Path(os.environ["LIBROSCOMICS_HOME"]) / "muestras"
    tmp.mkdir()

    def resources():
        ico = paths.asset("libros_comics.ico")
        return f"icono de {ico.stat().st_size} bytes · recursos en {paths.RESOURCES} · datos en {paths.HOME}"

    def database():
        from app.core.context import AppContext
        st["ctx"] = c = AppContext()
        return f"esquema v{c.db.scalar('PRAGMA user_version')}"

    def sources():
        reg = st["ctx"].registry
        if reg.load_errors or len(reg.all()) < 25:
            raise RuntimeError("; ".join(reg.load_errors) or "faltan conectores")
        return ", ".join(s.id for s in reg.all())

    def importing():
        import io
        import zipfile
        from PIL import Image, ImageDraw
        with zipfile.ZipFile(tmp / "Serie de prueba 01.cbz", "w") as zf:
            for i in range(4):
                im = Image.new("RGB", (600, 880), (240, 236 - i * 20, 220))
                ImageDraw.Draw(im).rectangle((60, 60, 540, 400 + i * 40), outline="black", width=6)
                b = io.BytesIO()
                im.save(b, "JPEG")
                zf.writestr(f"{i:03d}.jpg", b.getvalue())
        (tmp / "Relato.txt").write_text("Primer párrafo.\n\nSegundo párrafo con acentos: ñandú.", encoding="utf-8")
        c = st["ctx"]
        rep = c.importer.import_all(c.importer.scan([tmp]))
        if rep.errors or len(rep.added) != 2:
            raise RuntimeError(str(rep))
        st["works"] = c.works.many(rep.added)
        return rep.summary()

    def exporting():
        from app.exporters.epub import validate_epub
        from app.exporters.pdf import inspect_pdf
        from app.services.exporter import ExportOptions
        c, got = st["ctx"], []
        for cf, bf in (("cbz", "epub"), ("pdf", "kepub"), ("cbz", "pdf")):
            opt = ExportOptions(tmp / "salida" / bf, cf, bf, profile="Equilibrado E-Ink")
            rep = c.exporter.run(c.exporter.plan(st["works"], opt), opt)
            if rep.errors or len(rep.files) != 2:
                raise RuntimeError(str(rep.errors))
            for f in rep.files:
                if f.name.endswith(".epub") and validate_epub(f):
                    raise RuntimeError(f"{f.name}: {validate_epub(f)}")
                if f.suffix == ".pdf" and not inspect_pdf(f).pages:
                    raise RuntimeError(f"{f.name} sin páginas")
                got.append(f.name)
        return ", ".join(got)

    def interface():
        from ui.bus import Ui
        from ui.styles.manager import apply_theme
        from ui.windows.main_window import SECTIONS, MainWindow
        from ui.windows.open_reader import open_reader
        apply_theme("dark", app)
        ui = Ui(st["ctx"])
        w = MainWindow(ui)
        for k, _n, _i in SECTIONS:
            if k != "explore":                             # Explorar consulta internet al abrirse
                w.show_page(k)
        for work in st["works"]:
            r = open_reader(ui, work.id)
            r.show()
            end = time.monotonic() + 8
            while time.monotonic() < end and not r.ready():
                app.processEvents()
                time.sleep(0.01)
            if not r.ready():
                raise RuntimeError(f"el lector no abrió «{work.title}»")
            r.close()
        apply_theme("light", app)
        w.close()
        return f"{len(SECTIONS)} secciones, dos lectores, temas claro y oscuro"

    check("Recursos", resources)
    check("Base de datos", database)
    if "ctx" in st:
        for name, fn in (("Fuentes", sources), ("Importación", importing), ("Exportación", exporting), ("Interfaz", interface)):
            check(name, fn)
        st["ctx"].close()
    text = f"SELFTEST {'CORRECTO' if st['ok'] else 'CON ERRORES'}\n" + "\n".join(lines) + "\n"
    if out:
        Path(out).write_text(text, encoding="utf-8")
    if sys.stdout:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0 if st["ok"] else 1


def main() -> int:
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        return selftest(sys.argv[i + 1] if len(sys.argv) > i + 1 else None)

    from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTimer, QTranslator
    from PySide6.QtGui import QFont, QPixmapCache
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.core import paths
    from app.core.logging_setup import setup_logging
    paths.ensure_dirs()
    setup_logging()
    log = logging.getLogger("libroscomics")
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pichon25.LibrosComicsDesktop")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(paths.DISPLAY_NAME)
    app.setOrganizationName(paths.APP_NAME)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    QLocale.setDefault(QLocale(QLocale.Spanish))
    tr = QTranslator(app)                                 # diálogos propios de Qt en español
    if tr.load("qtbase_es", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    QPixmapCache.setCacheLimit(128 * 1024)

    from ui.app_icon import app_icon
    from ui.styles.manager import apply_theme
    app.setWindowIcon(app_icon())
    ctx = None
    try:
        from app.core.context import AppContext
        from ui.bus import Ui
        from ui.windows.main_window import MainWindow
        ctx = AppContext()
        apply_theme(ctx.settings.get("theme"), app)
        win = MainWindow(Ui(ctx))
        win.show()
        files = [a for a in sys.argv[1:] if os.path.exists(a)]
        if files:
            QTimer.singleShot(300, lambda: win.import_dialog(paths=files))
    except Exception as exc:  # noqa: BLE001
        log.exception("Error al iniciar")
        QMessageBox.critical(None, paths.DISPLAY_NAME, f"No se pudo iniciar la aplicación:\n\n{exc}\n\nEl detalle está en:\n{paths.LOGS_DIR}")
        if ctx:
            ctx.close()
        return 1
    code = app.exec()
    ctx.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
