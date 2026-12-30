"""Entorno común: carpeta de datos temporal, para no tocar nunca la biblioteca real."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
if "LIBROSCOMICS_TEST_HOME" not in os.environ:
    os.environ["LIBROSCOMICS_TEST_HOME"] = os.environ["LIBROSCOMICS_HOME"] = tempfile.mkdtemp(prefix="lcd_pruebas_")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])


def pause(ms: int) -> None:
    """Deja correr la interfaz. ``QTest.qWait`` retiene el intérprete y los hilos de carga no avanzarían."""
    end = time.monotonic() + ms / 1000
    while True:
        APP.processEvents()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.005, left))


def wait(cond, ms=8000) -> None:
    """Espera a que se cumpla la condición sin detener la interfaz."""
    end = time.monotonic() + ms / 1000
    while not cond():
        if time.monotonic() > end:
            raise AssertionError("tiempo agotado")
        pause(10)


class Base(unittest.TestCase):
    """Cada prueba empieza con una biblioteca vacía."""

    def setUp(self):
        from app.core import paths
        from app.core.context import AppContext
        self.tmp = Path(tempfile.mkdtemp(prefix="caso_", dir=os.environ["LIBROSCOMICS_TEST_HOME"]))
        self.ctx = AppContext(self.tmp / "biblioteca.db")
        self.ctx.set_library_dir(self.tmp / "Biblioteca")
        self.assertTrue(str(paths.HOME).startswith(os.environ["LIBROSCOMICS_TEST_HOME"]))

    def tearDown(self):
        self.ctx.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, *files, **kw):
        """Importa y devuelve las obras."""
        rep = self.ctx.importer.import_all(self.ctx.importer.scan(list(files)), **kw)
        self.assertEqual(rep.errors, [])
        return self.ctx.works.many(rep.added)
