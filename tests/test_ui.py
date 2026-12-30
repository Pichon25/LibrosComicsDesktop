"""Interfaz y regresión: secciones, temas, diálogos, importación, exportación, plugins, persistencia y migraciones."""
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from tests.base import ROOT, Base, pause, wait

from PySide6.QtWidgets import QDialog

from tests import samples


class UiCase(Base):
    def setUp(self):
        super().setUp()
        from ui.bus import Ui
        from ui.styles.manager import apply_theme
        from ui.windows.main_window import MainWindow
        apply_theme("dark")
        self.ui = Ui(self.ctx)
        self.win = MainWindow(self.ui)
        self.win.resize(1366, 768)
        self.win.show()

    def tearDown(self):
        wait(lambda: not self.ui.tasks.active(), 20000)
        self.win.close()
        pause(30)
        super().tearDown()

    def seed(self):
        for i in range(1, 4):
            samples.make_zip(self.tmp / "in" / f"Serie Azul - Tomo {i}.cbz",
                             [(f"{k}.jpg", samples.jpg(samples.page(k, text=f"V{i}"))) for k in range(1, 5)])
        samples.make_epub(self.tmp / "in" / "libro.epub")
        ws = self.add(self.tmp / "in")
        self.ui.libraryChanged.emit()
        return sorted((w for w in ws if w.is_comic), key=lambda w: w.order_key), next(w for w in ws if not w.is_comic)


class Window(UiCase):
    def test_sections_open_with_empty_and_full_library(self):
        from ui.windows.main_window import SECTIONS
        self.win.pages["explore"].loaded = True        # sin consultar internet
        for full in (False, True):
            if full:
                self.seed()
            for key, *_x in SECTIONS:
                self.win.show_page(key)
                pause(20)
                self.assertIs(self.win.stack.currentWidget(), self.win.pages[key])

    def test_scroll_areas_keep_their_height_after_refresh(self):
        self.seed()
        for key in ("home", "sources"):
            self.win.show_page(key)
            for _ in range(3):
                self.win.pages[key].on_show()
                pause(90)
            page = self.win.pages[key]
            from PySide6.QtWidgets import QScrollArea
            area = page if isinstance(page, QScrollArea) else next(a for a in page.findChildren(QScrollArea) if a.isVisible())
            self.assertGreaterEqual(area.widget().height(), area.widget().minimumSizeHint().height(), key)

    def test_theme_toggle_persists_and_restyles(self):
        from ui.styles.manager import current_theme
        r_bg = lambda: self.win.grab().toImage().pixelColor(700, 740).lightness()  # noqa: E731
        self.win.show_page("collections")
        pause(50)
        dark = r_bg()
        self.win.toggle_theme()
        pause(50)
        self.assertEqual((current_theme(), self.ctx.settings.get("theme")), ("light", "light"))
        self.assertGreater(r_bg(), dark + 100)
        self.win.toggle_theme()

    def test_library_search_filter_and_organize(self):
        comics, book = self.seed()
        lib = self.win.pages["library"]
        self.win.show_page("library")
        self.assertEqual(len(lib.shown), 4)
        lib.set_text("faro")
        self.assertEqual([w.id for w in lib.shown], [book.id])
        lib.set_text("")
        lib.media.set_current("comic")
        lib.refresh()
        self.assertEqual(len(lib.shown), 3)

    def test_panel_shows_work_and_favorite(self):
        comics, _b = self.seed()
        self.ui.showWork.emit(comics[0].id)
        self.assertTrue(self.win.panel.isVisible())

    def test_reader_opens_from_signal(self):
        comics, _b = self.seed()
        self.ui.readWork.emit(comics[0].id, {"page": 2})
        wait(lambda: self.win.readers and self.win.readers[-1].ready())
        self.assertEqual(self.win.readers[-1].page, 2)
        self.win.readers[-1].close()


class Dialogs(UiCase):
    def test_import_dialog_imports_in_background(self):
        from ui.dialogs.import_dialog import ImportDialog
        samples.make_zip(self.tmp / "in" / "Uno.cbz", samples.pages_bytes(3))
        (self.tmp / "in" / "malo.cbz").write_bytes(b"no es un zip")
        d = ImportDialog(self.ui, [str(self.tmp / "in")], self.win)
        wait(lambda: d.items)
        self.assertEqual(len(d._checked()), 1)
        self.assertTrue(any(c.error for c in d.items))
        d.collection.setText("Pruebas")
        d._start()
        wait(lambda: self.ctx.works.count() == 1 and not self.ui.tasks.active())
        self.assertEqual([g.name for g in self.ctx.groups.all("collection")], ["Pruebas"])

    def test_edit_work_saves_everything(self):
        from ui.dialogs.edit_work import EditWorkDialog
        comics, _b = self.seed()
        d = EditWorkDialog(self.ui, comics[0], self.win)
        d.title.setText("Título nuevo")
        d.date.setText("1999-05")
        d.isbn.setText("978-84-376-0494-7")
        d.volume.setText("1,5")
        d.people["writer"].setText("Ana Guion; García, Luis")
        d.groups["saga"].setText("Saga Azul")
        d.groups["collection"].setText("Favoritos; Verano")
        d.description.setPlainText("Texto")
        d._save()
        w = self.ctx.works.get(comics[0].id)
        self.assertEqual((w.title, w.pub_date, w.volume, w.isbn, w.description), ("Título nuevo", "1999-05", 1.5, "9788437604947", "Texto"))
        self.assertEqual(w.by_role("writer"), ["Ana Guion", "García, Luis"])
        self.assertEqual({(k, n) for _i, k, n in w.groups}, {("series", "Serie Azul"), ("saga", "Saga Azul"),
                                                            ("collection", "Favoritos"), ("collection", "Verano")})

    def test_edit_work_rejects_bad_values(self):
        from ui.dialogs.edit_work import EditWorkDialog
        comics, _b = self.seed()
        d = EditWorkDialog(self.ui, comics[0], self.win)
        for field, bad in ((d.title, "  "), (d.date, "mayo"), (d.isbn, "123"), (d.volume, "uno")):
            old = field.text()
            field.setText(bad)
            with self.assertRaises(ValueError):
                d.values()
            field.setText(old)
        d.values()

    def test_cover_editor_crops_without_touching_file(self):
        from PIL import Image
        from ui.dialogs.cover_editor import CoverEditorDialog
        comics, _b = self.seed()
        before = Path(comics[0].main_file.path).read_bytes()
        d = CoverEditorDialog(self.ui, comics[0].id, None, self.win)
        d.page.setValue(3)
        d._save()
        w = self.ctx.works.get(comics[0].id)
        self.assertTrue(w.cover_custom)
        with Image.open(w.cover) as im:
            self.assertAlmostEqual(im.width / im.height, 1072 / 1448, delta=0.02)
        self.assertEqual(Path(w.main_file.path).read_bytes(), before)
        g = self.ctx.groups.all("series")[0]
        d = CoverEditorDialog(self.ui, None, g.id, self.win)
        d.page.setValue(2)
        d._save()
        self.assertNotEqual(self.ctx.library.group_cover(self.ctx.groups.get(g.id)), w.cover)

    def test_duplicates_dialog_never_deletes_files(self):
        from ui.dialogs.duplicates import DuplicatesDialog
        a = samples.make_epub(self.tmp / "a.epub", "Mismo libro")
        b = samples.make_epub(self.tmp / "b.epub", "Mismo libro", chapters=5)
        self.add(a, b)
        d = DuplicatesDialog(self.ui, self.win)
        wait(lambda: getattr(d, "matches", None))
        with mock.patch("ui.dialogs.duplicates.confirm", return_value=True):
            d._merge(d.matches[0])
        self.assertEqual(self.ctx.works.count(), 1)
        self.assertEqual(len(self.ctx.works.all()[0].files), 2)
        self.assertTrue(a.exists() and b.exists())

    def test_source_dialog_adds_working_folder_source(self):
        from ui.dialogs.source_dialogs import AddSourceDialog
        samples.make_epub(self.tmp / "cat" / "libro.epub")
        d = AddSourceDialog(self.ui, None, self.win)
        d._save()
        self.assertFalse(d.result_box.isHidden())      # sin datos: explica qué falta
        d.type.setCurrentIndex(d.type.findData("folder"))
        d.name.setText("Mi carpeta")
        d.url.setText(str(self.tmp / "cat"))
        d._save()
        self.assertEqual(d.result(), QDialog.Accepted)
        s = next(s for s in self.ctx.registry.all() if s.name == "Mi carpeta")
        self.assertEqual(len(s.search_page("", 1).items), 1)


class Pages(UiCase):
    def test_collections_add_reorder_delete(self):
        comics, book = self.seed()
        gid = self.ctx.groups.ensure("collection", "Mía")
        self.ctx.groups.add(gid, [w.id for w in comics])
        self.ui.showGroup.emit(gid)
        page = self.win.pages["collections"]
        self.assertEqual(len(page.works), 3)
        from ui.pages.collections import ReorderDialog
        d = ReorderDialog(page.works, self.win)
        d.list.setCurrentRow(2)
        d._move(-1)
        d._move(-1)
        self.ctx.groups.reorder(gid, d.ids())
        page.open_group(gid)
        self.assertEqual(page.works[0].id, comics[2].id)
        with mock.patch("ui.pages.collections.confirm", return_value=True):
            page._delete(gid)
        self.assertIsNone(self.ctx.groups.get(gid))
        self.assertEqual(self.ctx.works.count(), 4)

    def test_export_page_preview_matches_result(self):
        comics, book = self.seed()
        page = self.win.pages["exports"]
        self.ui.exportWorks.emit([*(w.id for w in comics), book.id])
        self.assertFalse(page.go.isEnabled())           # falta el destino
        page.root_.setText("Mi colección")
        page.dest.setText(str(self.tmp / "kobo"))
        page.bfmt.setCurrentIndex(page.bfmt.findData("kepub"))
        page.preview()
        want = {i.rel.as_posix() for i in page.items}
        self.assertIn("Serie Azul - Volumen 01.cbz", page.tree.toPlainText())
        self.assertFalse((self.tmp / "kobo").exists())  # la vista previa no escribe nada
        page.start()
        wait(lambda: len(self.ctx.outputs.recent()) == 4, 30000)
        got = {p.relative_to(self.tmp / "kobo").as_posix() for p in (self.tmp / "kobo").rglob("*") if p.is_file()}
        self.assertEqual(got, want)

    def test_optimizer_compare_estimate_and_run(self):
        comics, _b = self.seed()
        page = self.win.pages["optimizer"]
        self.ui.optimizeWorks.emit([comics[0].id])
        wait(lambda: "→" in page.cmp_info.text(), 15000)
        page._estimate()
        wait(lambda: "→" in page.estimate_lbl.text(), 20000)
        page.start(self.tmp / "opt")
        wait(lambda: self.ctx.outputs.recent("optimize"), 30000)
        self.assertEqual(len(list((self.tmp / "opt").rglob("*.cbz"))), 1)

    def test_explore_shows_partial_results_and_errors(self):
        from app.sources.base import SearchPage, Source, SourceError, SourceWork

        class Good(Source):
            id, name, languages = "buena", "Buena", ("es",)

            def get_work(self, key):
                return self.search_page().items[0]

            def get_formats(self, key):
                return []

            def search_page(self, q="", page=1, filters=None):
                return SearchPage([SourceWork("buena", "1", "Obra <b>rara</b>", author="X", extra={"access": "borrowable"})])

        class Bad(Source):
            id, name, languages = "mala", "Mala", ("es",)

            def get_work(self, key):
                raise SourceError("x")

            get_formats = get_work

            def search_page(self, q="", page=1, filters=None):
                raise SourceError("El servidor no responde")

        for s in (Good(), Bad()):
            self.ctx.registry.register(s)
        ex = self.win.pages["explore"]
        ex._ids = lambda: ["buena", "mala"]
        ex.loaded = True
        self.win.show_page("explore")
        ex.search()
        wait(lambda: not ex.pending and ex.errors)
        self.assertEqual(len(ex.items), 1)
        self.assertIn("El servidor no responde", ex.warn.text.text())
        ex.show_item(0)
        pause(150)
        from PySide6.QtWidgets import QPushButton
        texts = [b.text() for b in ex.panel.findChildren(QPushButton) if b.isVisible()]
        self.assertFalse(any("Descargar" in t for t in texts), "un préstamo no se descarga")

    def test_settings_relink_and_backup(self):
        comics, _b = self.seed()
        (self.tmp / "otro").mkdir()
        for w in comics:
            p = Path(w.main_file.path)
            p.rename(self.tmp / "otro" / p.name)
        page = self.win.pages["settings"]
        self.assertEqual(len(self.ctx.library.missing()), 3)
        self.assertEqual(page.relink(self.tmp / "otro"), (3, 0))
        page.backup(self.tmp / "copia.db")
        c = sqlite3.connect(self.tmp / "copia.db")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM works").fetchone()[0], 4)
        c.close()
        with self.assertRaises(ValueError):
            page.backup(Path(self.ctx.db.path))


class Regression(Base):
    def test_everything_survives_restart(self):
        from app.core.context import AppContext
        w = self.add(samples.make_epub(self.tmp / "libro.epub"))[0]
        g = self.ctx.groups.ensure("saga", "Persistente")
        self.ctx.groups.add(g, [w.id])
        self.ctx.reading.save(w.id, w.main_file.id, {"section": 2, "scroll": 0.4}, 0.4)
        self.ctx.reading.add_bookmark(w.id, w.main_file.id, {"section": 1, "scroll": 0}, "Aquí")
        self.ctx.settings.set("theme", "light")
        self.ctx.profiles.save("Mío", {"max_width": 800})
        self.ctx.close()
        self.ctx = AppContext(self.tmp / "biblioteca.db")
        w2 = self.ctx.works.get(w.id)
        self.assertEqual(w2.group("saga"), "Persistente")
        self.assertEqual(self.ctx.reading.get(w.id)["locator"], {"section": 2, "scroll": 0.4})
        self.assertEqual(self.ctx.reading.bookmarks(w.id)[0]["label"], "Aquí")
        self.assertEqual(self.ctx.settings.get("theme"), "light")
        self.assertIn("Mío", self.ctx.exporter.profile_names())

    def test_database_from_newer_version_is_not_touched(self):
        from app.database.db import Database
        p = self.tmp / "futura.db"
        c = sqlite3.connect(p)
        c.execute("CREATE TABLE x (a)")
        c.execute("PRAGMA user_version = 999")
        c.commit()
        c.close()
        before = p.read_bytes()
        with self.assertRaises(Exception):
            Database(p)
        self.assertEqual(p.read_bytes(), before)

    def test_independent_from_manga_desktop(self):
        """Ni el código ni los datos dependen de la otra aplicación."""
        from app.core import paths
        self.assertEqual(paths.APP_NAME, "LibrosComicsDesktop")
        for f in [*ROOT.glob("app/**/*.py"), *ROOT.glob("ui/**/*.py"), ROOT / "main.py"]:
            t = f.read_text(encoding="utf-8")
            self.assertNotIn("KotatsuDesktop", t, f.name)

    def test_theme_palettes_have_the_same_roles(self):
        from ui.styles.theme import DARK, LIGHT
        self.assertEqual(set(DARK), set(LIGHT))

    def test_untrusted_plugin_does_not_run(self):
        folder = self.tmp / "plugins"
        folder.mkdir()
        flag = self.tmp / "ejecutado"
        f = folder / "intruso.py"
        f.write_text(f"open({str(flag)!r}, 'w').close()\nSOURCES = []\n", encoding="utf-8")
        self.ctx.registry.reload_plugins(folder)
        self.assertFalse(flag.exists())
        self.assertEqual([p.name for p in self.ctx.registry.untrusted], ["intruso.py"])


if __name__ == "__main__":
    unittest.main()
