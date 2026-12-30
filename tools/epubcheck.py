"""Valida con EPUBCheck (W3C) los EPUB y KEPUB que genera la aplicación.

Uso:  python tools/epubcheck.py RUTA_A_epubcheck.jar          Necesita Java. EPUBCheck: https://www.w3.org/publishing/epubcheck/
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["LIBROSCOMICS_TEST_HOME"] = os.environ["LIBROSCOMICS_HOME"] = tempfile.mkdtemp(prefix="lcd_epubcheck_")


def main(jar: str) -> int:
    from app.core.context import AppContext
    from app.services.exporter import ExportOptions
    from tests import samples
    import tests.base  # noqa: F401  (crea la aplicación Qt)
    ctx, tmp, bad = AppContext(), Path(os.environ["LIBROSCOMICS_HOME"]) / "m", 0
    samples.make_epub(tmp / "libro.epub")
    (tmp / "relato.txt").write_text("Uno & dos.\n\nTres <cuatro>.", encoding="utf-8")
    works = ctx.works.many(ctx.importer.import_all(ctx.importer.scan([tmp])).added)
    for w in works:                                   # con la ficha editada, para que se reescriban los metadatos
        ctx.works.update(w.id, title=w.title + " (edición & revisada)", description="Descripción <nueva> & corregida")
    works = [ctx.works.get(w.id) for w in works]
    for fmt, prof, books in (("epub", "Original", False), ("kepub", "Equilibrado E-Ink", True), ("epub", "Máxima compresión legible", True)):
        opt = ExportOptions(tmp / f"{fmt}_{prof[:4]}", "cbz", fmt, profile=prof, optimize_books=books)
        rep = ctx.exporter.run(ctx.exporter.plan(works, opt), opt)
        for f in rep.files:
            shutil.copyfile(f, tmp / "revisar.epub")          # Java no abre bien rutas con algunos acentos
            r = subprocess.run(["java", "-jar", jar, "--failonwarnings", str(tmp / "revisar.epub")], capture_output=True, text=True, encoding="utf-8", errors="replace")
            bad += bool(r.returncode)
            print("CORRECTO" if not r.returncode else "CON ERRORES", prof, f.name)
            if r.returncode:
                print("\n".join((r.stdout + r.stderr).splitlines()[:14]))
        bad += len(rep.errors)
        for e in rep.errors:
            print("ERROR", e)
    ctx.close()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
