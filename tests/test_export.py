import unittest
import zipfile
from pathlib import Path

from tests.base import Base
from tests import samples as S

from app.exporters.cbz import verify_cbz
from app.exporters.epub import validate_epub
from app.exporters.pdf import inspect_pdf
from app.formats import comicinfo, epubmeta
from app.optimizer.params import MAX
from app.readers.epub import inspect_epub
from app.services.exporter import ExportOptions
from app.services.importer import sha256
from app.utils.pages import open_image, open_pages


class Export(Base):
    def setUp(self):
        super().setUp()
        self.out = self.tmp / "salida"
        self.sources = []

    def comics(self, n=3, pages=3):
        self.sources = [S.make_zip(self.tmp / "Saga A" / f"Saga A - Volumen {i:02d}.cbz", S.pages_bytes(pages, text=f"V{i}"))
                        for i in range(1, n + 1)]
        return sorted(self.add(*self.sources), key=lambda w: w.volume)

    def run_(self, works, **kw):
        opt = ExportOptions(self.out, **kw)
        before = {f.path: sha256(Path(f.path)) for w in works for f in w.files}
        items = self.ctx.exporter.plan(works, opt)
        self.assertFalse(self.out.exists() and any(self.out.iterdir()) and kw.get("on_exists") is None, "el plan no escribe")
        rep = self.ctx.exporter.run(items, opt)
        self.assertEqual(rep.errors, [])
        self.assertEqual({p: sha256(Path(p)) for p in before}, before)        # originales intactos
        self.assertTrue(all(f.stat().st_size > 1000 for f in rep.files))
        return rep, items

    def test_kobo_tree(self):
        works = self.comics()
        integral = self.add(S.make_zip(self.tmp / "Colección B - Integral 01.cbz", S.pages_bytes(2)))
        rep, items = self.run_(works + integral, root="Mi colección")
        self.assertEqual([i.rel.as_posix() for i in items], [
            *[f"Mi colección/Saga A/Saga A - Volumen {i:02d}.cbz" for i in (1, 2, 3)],
            "Mi colección/Colección B/Colección B - Integral 01.cbz"])
        self.assertIn("├── ", self.ctx.exporter.tree(items))
        for i, f in zip(items, rep.files):
            self.assertEqual(f, self.out / i.rel)
        self.assertEqual(verify_cbz(rep.files[0], 3), [])
        self.assertEqual([p.read_bytes() for p in open_pages(rep.files[0])], [b for _n, b in S.pages_bytes(3, text="V1")])   # sin recomprimir
        info = comicinfo.parse(zipfile.ZipFile(rep.files[1]).read("ComicInfo.xml"))
        self.assertEqual((info["series"], info["volume"]), ("Saga A", 2))
        self.assertEqual(len(self.ctx.outputs.recent()), 4)

    def test_merge_and_blocks(self):
        works = self.comics(4, 2)
        rep, _i = self.run_(works, arrange="merge")
        self.assertEqual([f.name for f in rep.files], ["Saga A - Integral.cbz"])
        self.assertEqual([p.read_bytes() for p in open_pages(rep.files[0])], 
                         [b for i in range(1, 5) for _n, b in S.pages_bytes(2, text=f"V{i}")])
        info = comicinfo.parse(zipfile.ZipFile(rep.files[0]).read("ComicInfo.xml"))
        self.assertEqual((info["form"], info["title"]), ("integral", "Saga A - Integral"))
        rep, _i = self.run_(works, arrange="blocks", block_size=3, on_exists="skip")
        self.assertEqual([f.name for f in rep.files], ["Saga A - Tomo 01 (1-3).cbz", "Saga A - Tomo 02 (4).cbz"])
        self.assertEqual([len(open_pages(f)) for f in rep.files], [6, 2])

    def test_rejects_formats_it_cannot_write(self):
        with self.assertRaises(ValueError):
            self.ctx.exporter.plan(self.comics(1), ExportOptions(self.out, comic_format="epub"))

    def test_comic_pdf(self):
        rep, _i = self.run_(self.comics(1, 4), comic_format="pdf")
        self.assertEqual(inspect_pdf(rep.files[0]).pages, 4)
        with zipfile.ZipFile(self.sources[0]) as z:
            self.assertIn(z.read("pag 2.jpg"), rep.files[0].read_bytes())       # JPEG incrustado sin pérdida

    def test_optimized(self):
        S.make_zip(self.tmp / "grande.cbz", S.pages_bytes(3, size=(2200, 3200)))
        works = self.add(self.tmp / "grande.cbz")
        est = self.ctx.exporter.estimate(works, MAX)
        self.assertLess(est[1], est[0])
        rep, _i = self.run_(works, profile=MAX)
        for p in open_pages(rep.files[0]):
            with open_image(p) as im:
                self.assertTrue(im.width <= 1072 and im.height <= 1448, im.size)
        self.assertLess(rep.bytes, rep.source_bytes)
        self.assertLess(abs(rep.bytes - est[1]) / est[1], 0.5)

    def test_convert_every_container(self):
        items = S.pages_bytes(11)
        for f in (S.make_rar(self.tmp / "r.cbr", items), S.make_7z(self.tmp / "s.7z", items[:10], self.tmp / "q"),
                  S.make_folder(self.tmp / "carpeta", items[:9]), S.make_pdf(self.tmp / "p.pdf", 3)):
            (w,) = self.add(f)
            out = self.ctx.exporter.convert_to_cbz(w, self.tmp / "conv")
            n = w.files[0].pages
            self.assertEqual(verify_cbz(out, n), [])
            if w.files[0].format != "pdf":
                self.assertEqual([p.read_bytes() for p in open_pages(out)], [b for _x, b in items[:n]])
            w = self.ctx.works.get(w.id)
            self.assertEqual((len(w.files), w.main_file.format), (2, "cbz"))
            self.assertTrue(f.exists())

    def test_books(self):
        (w,) = self.add(S.make_epub(self.tmp / "l.epub"))
        self.ctx.works.update(w.id, title="Título de la ficha")
        self.ctx.groups.set_for_work(w.id, "saga", ["Los faros"])
        self.ctx.library.set_cover(w.id, S.jpg(S.page(4)))
        w = self.ctx.works.get(w.id)
        toc = [t.title for t in inspect_epub(w.files[0].path).toc]
        for fmt, ext in (("epub", ".epub"), ("kepub", ".kepub.epub")):
            for opt in (False, True):
                rep, items = self.run_([w], book_format=fmt, optimize_books=opt, on_exists="rename")
                f = rep.files[0]
                self.assertTrue(f.name.endswith(ext) and f.parent.name == "Los faros")
                self.assertEqual(validate_epub(f), [])
                m = epubmeta.read(f)
                self.assertEqual((m["title"], m["series"]), ("Título de la ficha", "Los faros"))
                self.assertEqual([t.title for t in inspect_epub(f).toc], toc)
                if opt:
                    self.assertLess(f.stat().st_size, w.files[0].size)
        self.assertIn("koboSpan", "".join(zipfile.ZipFile(f).read(n).decode() for n in zipfile.ZipFile(f).namelist()
                                          if n.endswith("html")))
        rep, _i = self.run_([w], book_format="pdf", on_exists="rename")
        info = inspect_pdf(rep.files[0])
        self.assertGreater(info.pages, 6)
        self.assertEqual(info.title, "Título de la ficha")

    def test_txt_to_epub(self):
        p = self.tmp / "Autora - Cuento.txt"
        p.write_text("Primer párrafo con eñe.\n\nSegundo párrafo.\n" * 40, encoding="utf-8")
        rep, _i = self.run_(self.add(p), book_format="epub")
        self.assertEqual(validate_epub(rep.files[0]), [])

    def test_never_over_the_original(self):
        works = self.comics(1)
        src = Path(works[0].files[0].path)
        opt = ExportOptions(src.parent, folders="none", on_exists="replace")
        before = sha256(src)
        rep = self.ctx.exporter.run(self.ctx.exporter.plan(works, opt), opt)
        self.assertEqual((len(rep.files), len(rep.errors)), (0, 1))
        self.assertEqual(sha256(src), before)

    def test_name_clash(self):
        ws = [self.ctx.works.get(self.ctx.works.create("comic", "oneshot", "Igual")) for _ in range(3)]
        names = [i.rel.name for i in self.ctx.exporter.plan(ws, ExportOptions(self.out))]
        self.assertEqual(len(set(names)), 3)


if __name__ == "__main__":
    unittest.main()
