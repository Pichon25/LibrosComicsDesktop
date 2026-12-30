"""Lectores: páginas dobles, tira, orden, EPUB, TXT, PDF, marcadores, progreso y persistencia."""
import re
import unittest
from pathlib import Path

from tests.base import Base, pause, wait  # prepara el entorno antes de importar Qt

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.readers import spreads as sp
from tests import samples


class Spreads(unittest.TestCase):
    P, W = (1000, 1500), (2000, 1500)

    def test_single(self):
        self.assertEqual(sp.build([self.P] * 3, sp.SINGLE), [(0,), (1,), (2,)])

    def test_double_with_and_without_cover_alone(self):
        self.assertEqual(sp.build([self.P] * 5, sp.DOUBLE, True), [(0,), (1, 2), (3, 4)])
        self.assertEqual(sp.build([self.P] * 5, sp.DOUBLE, False), [(0, 1), (2, 3), (4,)])

    def test_wide_pages_go_alone(self):
        s = sp.build([self.P, self.P, self.W, self.P, self.P], sp.DOUBLE, True)
        self.assertEqual(s, [(0,), (1,), (2,), (3, 4)])

    def test_smart_keeps_single_when_narrow_or_different(self):
        self.assertEqual(len(sp.build([self.P] * 5, sp.SMART, True, 0.7)), 5)
        self.assertEqual(sp.build([self.P] * 3, sp.SMART, True, 1.7), [(0,), (1, 2)])
        self.assertEqual(sp.build([self.P, self.P, (1000, 1100)], sp.SMART, True, 1.7), [(0,), (1,), (2,)])

    def test_every_page_appears_once(self):
        sizes = [self.P, self.W, self.P, self.P, self.P, self.W, self.P, (0, 0)]
        for mode in (sp.SINGLE, sp.DOUBLE, sp.SMART):
            for alone in (True, False):
                self.assertEqual([i for s in sp.build(sizes, mode, alone) for i in s], list(range(8)))


class ReaderCase(Base):
    def setUp(self):
        super().setUp()
        from ui.bus import Ui
        from ui.styles.manager import apply_theme
        apply_theme("dark")
        self.ui = Ui(self.ctx)
        self.open_ = []

    def tearDown(self):
        for r in self.open_:
            try:
                r.close()
            except RuntimeError:
                pass
        pause(30)
        super().tearDown()

    def read(self, work, locator=None):
        from ui.windows.open_reader import open_reader
        r = open_reader(self.ui, work.id, locator)
        self.open_.append(r)
        r.show()
        wait(r.ready)
        pause(120)
        if hasattr(r, "loader") and r.mode != "strip":
            wait(lambda: not r.message.isVisible())
        return r

    def comic(self, n=8, name="Cómic - 01.cbz"):
        return self.add(samples.make_zip(self.tmp / name, samples.pages_bytes(n)))[0]


class Comic(ReaderCase):
    def test_navigation_progress_and_reopen(self):
        w = self.comic()
        r = self.read(w)
        r.set_mode("single")
        for _ in range(3):
            QTest.keyClick(r, Qt.Key_Right)
        self.assertEqual(r.page, 3)
        QTest.keyClick(r, Qt.Key_Left)
        r.close()
        self.assertEqual(self.ctx.reading.get(w.id)["locator"], {"page": 2})
        self.assertAlmostEqual(self.ctx.works.get(w.id).fraction, 3 / 8)
        self.assertEqual(self.ctx.works.get(w.id).status, "reading")
        self.assertEqual(self.read(w).page, 2)

    def test_last_page_marks_finished_and_restarts(self):
        w = self.comic(4)
        r = self.read(w)
        QTest.keyClick(r, Qt.Key_End)
        r.close()
        self.assertEqual(self.ctx.works.get(w.id).status, "finished")
        self.assertEqual(self.read(self.ctx.works.get(w.id)).page, 0)

    def test_double_page_draws_two_and_rtl_swaps(self):
        r = self.read(self.comic())
        r.set_mode("double")
        r.goto(1)
        wait(lambda: not r.items[1].pixmap().isNull())
        self.assertEqual(r._spread(), (1, 2))
        first = r.items[0].pixmap().toImage()
        r.toggle_direction()
        self.assertEqual(r.items[1].pixmap().toImage(), first)
        r.next_page()
        self.assertEqual(r.page, 3)
        QTest.keyClick(r, Qt.Key_Right)               # en lectura oriental, derecha retrocede
        self.assertEqual(r.page, 1)
        self.assertEqual(self.ctx.works.get(r.work.id).direction, "rtl")

    def test_cover_alone_option_is_saved(self):
        r = self.read(self.comic())
        r.set_mode("double")
        r.goto(0)
        self.assertEqual(r._spread(), (0,))
        r.toggle_cover_alone()
        self.assertEqual(r._spread(), (0, 1))
        self.assertFalse(self.ctx.settings.get("comic_cover_alone"))

    def test_strip_scrolls_through_pages(self):
        w = self.comic()
        r = self.read(w)
        r.set_mode("strip")
        pause(200)
        r.goto(5)
        pause(200)
        self.assertEqual(r.page, 5)
        sb = r.canvas.verticalScrollBar()
        sb.setValue(sb.maximum())
        pause(100)
        self.assertEqual(r.page, 7)
        r.close()
        self.assertEqual(self.ctx.reading.get(w.id)["locator"]["page"], 7)

    def test_fit_and_zoom(self):
        r = self.read(self.comic())
        r.set_mode("single")
        scale = lambda: r.canvas.transform().m11()  # noqa: E731
        r.set_fit("screen")
        a = scale()
        r.set_fit("width")
        self.assertGreater(scale(), a)
        r.set_fit("height")
        self.assertGreater(scale(), 0)
        r.set_fit("screen")
        r.zoom_by(2)
        self.assertAlmostEqual(scale() / a, 2, delta=0.1)

    def test_custom_page_order_is_used(self):
        w = self.comic(4)
        from ui.dialogs.page_order import PageOrderDialog
        d = PageOrderDialog(self.ui, w, w.main_file)
        pause(150)
        d.list.setCurrentRow(3)
        for _ in range(3):
            d._move(-1)
        self.assertEqual(d.order(), [3, 0, 1, 2])
        d._save()
        f = self.ctx.works.get(w.id).main_file
        self.assertEqual([p.name for p in self.ctx.library.pages(f)][0][-7:], samples.pages_bytes(4)[3][0][-7:])

    def test_damaged_page_does_not_break_reader(self):
        items = samples.pages_bytes(3)
        items[1] = (items[1][0], b"\xff\xd8 esto no es una imagen")
        r = self.read(self.add(samples.make_zip(self.tmp / "x.cbz", items))[0])
        r.set_mode("single")
        r.goto(1)
        wait(lambda: "dañada" in r.message.text())
        r.goto(2)
        wait(lambda: not r.message.isVisible())

    def test_next_in_series(self):
        for i in range(1, 4):
            samples.make_zip(self.tmp / "s" / f"Serie - Tomo {i}.cbz", [(n, samples.jpg(samples.page(k, text=f"V{i}"))) for k, (n, _b) in enumerate(samples.pages_bytes(2), 1)])
        ws = sorted(self.add(self.tmp / "s"), key=lambda w: w.order_key)
        r = self.read(ws[0])
        self.assertEqual(r.neighbour(1).id, ws[1].id)
        self.assertIsNone(r.neighbour(-1))

    def test_missing_file_message(self):
        from ui.windows.open_reader import open_reader
        w = self.comic()
        Path(w.main_file.path).unlink()
        with self.assertRaisesRegex(FileNotFoundError, "volver? a enlaz|vuelve a enlaz"):
            open_reader(self.ui, w.id)

    def test_pdf_comic_uses_comic_reader(self):
        w = self.add(samples.make_pdf(self.tmp / "c.pdf", 4))[0]
        self.ctx.works.update(w.id, media="comic", form="single")
        r = self.read(self.ctx.works.get(w.id))
        self.assertEqual(type(r).__name__, "ComicReader")
        self.assertEqual(len(r.pages), 4)


class Book(ReaderCase):
    def book(self):
        return self.add(samples.make_epub(self.tmp / "libro.epub"))[0]

    def test_index_position_and_persistence(self):
        w = self.book()
        r = self.read(w)
        self.assertGreaterEqual(r.toc.count(), 6)
        it = next(r.toc.item(i) for i in range(r.toc.count()) if "Capítulo 3" in r.toc.item(i).text())
        r.load(*it.data(Qt.UserRole))
        sb = r.view.verticalScrollBar()
        self.assertGreater(sb.maximum(), 0)
        sb.setValue(sb.maximum() // 2)
        section, value = r.index, r.scroll_fraction()
        self.assertIn("Capítulo 3", r.chapter())
        r.close()
        r = self.read(w)
        pause(150)
        self.assertEqual(r.index, section)
        self.assertAlmostEqual(r.scroll_fraction(), value, delta=0.03)

    def test_reaching_end_finishes_book(self):
        w = self.book()
        r = self.read(w)
        r.load(r.sections - 1, scroll=1.0)
        pause(120)
        sb = r.view.verticalScrollBar()
        sb.setValue(sb.maximum())
        r.close()
        self.assertEqual(self.ctx.works.get(w.id).status, "finished")

    def test_search_finds_and_selects(self):
        r = self.read(self.book())
        hits = r.find_all("albatros")
        self.assertEqual(len(hits), 1)
        r._show_hits("albatros", hits)
        r._open_hit(r.found.item(0))
        self.assertEqual(r.view.textCursor().selectedText().lower(), "albatros")

    def test_style_applies_and_is_saved(self):
        w = self.book()
        r = self.read(w)
        r.size.setValue(20)
        r.line.setValue(180)
        r.font_box.setCurrentText("Verdana")
        r.width_.setValue(500)
        r.theme_box.setCurrentIndex(r.theme_box.findData("sepia"))
        f = r.view.document().defaultFont()
        self.assertEqual((f.family(), f.pointSize()), ("Verdana", 20))
        self.assertLessEqual(r.view.viewport().width(), 520)
        r.close()
        r = self.read(w)
        self.assertEqual((r.size.value(), r.line.value(), r.font_box.currentText(), r.theme_box.currentData()), (20, 180, "Verdana", "sepia"))
        f = r.view.document().defaultFont()
        self.assertEqual((f.family(), f.pointSize()), ("Verdana", 20))

    def test_images_inside_epub_load(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextDocument
        r = self.read(self.book())
        i = next(k for k in range(r.sections) if "lamina" in r._html(k))
        r.load(i)
        src = re.search(r'<img[^>]*src="([^"]*lamina[^"]*)"', r._html(i)).group(1)
        img = r.view.loadResource(QTextDocument.ImageResource.value, QUrl(src))
        self.assertGreater(img.width(), 100)

    def test_bookmarks(self):
        w = self.book()
        r = self.read(w)
        r.load(3, scroll=0.5)
        pause(100)
        self.ctx.reading.add_bookmark(w.id, w.main_file.id, r.locator(), r.place())
        r.load(0)
        r.go(self.ctx.reading.bookmarks(w.id)[0]["locator"])
        pause(100)
        self.assertEqual(r.index, 3)
        self.assertAlmostEqual(r.scroll_fraction(), 0.5, delta=0.05)

    def test_txt(self):
        p = self.tmp / "a.txt"
        p.write_bytes("Año nuevo.\r\n\r\nSegundo <párrafo>.".encode("cp1252"))
        r = self.read(self.add(p)[0])
        self.assertIn("Año nuevo.", r.view.toPlainText())
        self.assertIn("Segundo <párrafo>.", r.view.toPlainText())

    def test_drm_is_refused(self):
        import zipfile
        p = samples.make_epub(self.tmp / "drm.epub")
        w = self.add(p)[0]
        with zipfile.ZipFile(p, "a") as z:
            z.writestr("META-INF/rights.xml", "<rights/>")
            z.writestr("META-INF/encryption.xml", '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns='
                       '"http://www.w3.org/2001/04/xmlenc#"><EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
                       '<CipherData><CipherReference URI="OEBPS/a.xhtml"/></CipherData></EncryptedData></encryption>')
        from ui.windows.open_reader import open_reader
        with self.assertRaisesRegex(ValueError, "DRM"):
            open_reader(self.ui, w.id)


class Pdf(ReaderCase):
    def test_text_pdf(self):
        from app.services.exporter import ExportOptions
        w = self.add(samples.make_epub(self.tmp / "libro.epub"))[0]
        opt = ExportOptions(self.tmp / "o", book_format="pdf")
        pdf = self.ctx.exporter.run(self.ctx.exporter.plan([w], opt), opt).files[0]
        w = self.add(pdf)[0]
        self.assertFalse(w.is_comic)
        r = self.read(w)
        self.assertEqual(type(r).__name__, "PdfReader")
        r.goto(4)
        pause(100)
        self.assertEqual(r.current(), 4)
        r.query.setText("albatros")
        r.search()
        wait(lambda: r.found.count() == 1)
        r.close()
        self.assertEqual(self.ctx.reading.get(w.id)["locator"], {"page": 4})
        r = self.read(w)
        pause(100)
        self.assertEqual(r.current(), 4)


if __name__ == "__main__":
    unittest.main()
