import shutil
import unittest
import zipfile

from tests.base import Base
from tests import samples as S

from app.formats import archives
from app.formats.archives import ArchiveError, Limits, MissingTool, UnsafeArchive
from app.services.importer import sha256
from app.utils.pages import open_image, open_pages


class Imports(Base):
    def check(self, path, fmt, n=12):
        before = sha256(path)
        (w,) = self.add(path)
        f = w.main_file
        self.assertEqual((f.format, f.pages), (fmt, n))
        pages = self.ctx.library.pages(f)
        self.assertEqual([p.name for p in pages[:3]] if fmt != "pdf" else None,
                         ["pag 1.jpg", "pag 2.jpg", "pag 3.jpg"] if fmt != "pdf" else None)
        with open_image(pages[9]) as im:
            self.assertEqual(im.format, "JPEG")
        if fmt != "pdf":
            self.assertEqual(pages[9].read_bytes(), S.jpg(S.page(10)))        # contenido exacto y en su sitio
        self.assertTrue(w.cover)
        self.assertEqual(sha256(path), before)                               # el original no cambia
        return w

    def test_cbz(self):
        w = self.check(S.make_zip(self.tmp / "Serie Azul" / "Serie Azul - Volumen 02.cbz", S.pages_bytes(12)), "cbz")
        self.assertEqual((w.group("series"), w.volume, w.form), ("Serie Azul", 2, "volume"))

    def test_zip(self):
        self.check(S.make_zip(self.tmp / "Suelto.zip", S.pages_bytes(12)), "zip")

    def test_cbr(self):
        self.check(S.make_rar(self.tmp / "Historia #4.cbr", S.pages_bytes(12)), "cbr")

    def test_rar(self):
        self.check(S.make_rar(self.tmp / "Historia.rar", S.pages_bytes(12)), "rar")

    def test_7z(self):
        self.check(S.make_7z(self.tmp / "Siete.7z", S.pages_bytes(12), self.tmp / "s"), "7z")

    def test_folder(self):
        self.check(S.make_folder(self.tmp / "Mi carpeta", S.pages_bytes(12)), "folder")

    def test_pdf_comic(self):
        self.assertTrue(self.check(S.make_pdf(self.tmp / "Facsímil.pdf", 12), "pdf").is_comic)

    def test_epub(self):
        (w,) = self.add(S.make_epub(self.tmp / "x.epub"))
        self.assertEqual((w.title, w.authors, w.media, w.publisher), ("El faro de prueba", "Autora de Prueba", "book",
                                                                      "Editorial de Prueba"))
        self.assertTrue(w.cover)

    def test_wrong_extension(self):
        """Un .cbr que en realidad es un ZIP (muy habitual) se abre igualmente."""
        self.check(S.make_zip(self.tmp / "Falso.cbr", S.pages_bytes(12)), "cbr")

    def test_folder_tree_and_copy(self):
        S.make_zip(self.tmp / "in" / "Saga" / "Saga - Volumen 01.cbz", S.pages_bytes(2))
        S.make_zip(self.tmp / "in" / "Saga" / "Saga - Volumen 02.cbz", S.pages_bytes(3))
        S.make_epub(self.tmp / "in" / "Autora - Novela.epub", "Novela")
        S.make_folder(self.tmp / "in" / "Álbum suelto", S.pages_bytes(4))
        works = self.add(self.tmp / "in", copy=True, collection="Mi colección")
        self.assertEqual(len(works), 4)
        for w in works:
            self.assertTrue(w.files[0].managed and str(w.files[0].path).startswith(str(self.ctx.library_dir)))
            self.assertEqual(w.group("collection"), "Mi colección")
        self.assertTrue((self.tmp / "in" / "Saga" / "Saga - Volumen 01.cbz").exists())
        again = self.ctx.importer.import_all(self.ctx.importer.scan([self.tmp / "in"]))
        self.assertEqual((len(again.added), len(again.duplicates)), (0, 4))

    def test_generic_volume_uses_folder_name(self):
        (w,) = self.add(S.make_zip(self.tmp / "Los Navegantes" / "Vol 3.cbz", S.pages_bytes(2)))
        self.assertEqual((w.group("series"), w.volume), ("Los Navegantes", 3))


class Security(Base):
    def bad(self, path, exc=ArchiveError):
        with self.assertRaises(exc) as cm:
            open_pages(path)
        self.assertGreater(len(str(cm.exception)), 15)
        rep = self.ctx.importer.import_all(self.ctx.importer.scan([path]))
        self.assertEqual((len(rep.added), len(rep.errors)), (0, 1))
        self.assertEqual(self.ctx.works.count(), 0)

    def test_traversal(self):
        for i, n in enumerate(("../fuera.jpg", "a/../../fuera.jpg", "/abs.jpg", "C:/x.jpg", "..\\w.jpg")):
            self.bad(S.make_zip(self.tmp / f"t{i}.cbz", [(n, S.jpg(S.page(1)))]), UnsafeArchive)

    def test_traversal_rar_7z(self):
        """libarchive no debe escribir fuera de la carpeta de extracción."""
        p = S.make_rar(self.tmp / "t.cbr", [("..\\..\\fuga.jpg", S.jpg(S.page(1))), ("bien.jpg", S.jpg(S.page(2)))])
        try:
            names = [x.name for x in open_pages(p)]
            self.assertNotIn("fuga.jpg", names)
        except ArchiveError:
            pass
        from app.core import paths
        self.assertEqual([x for x in paths.HOME.rglob("fuga.jpg") if paths.EXTRACT_DIR not in x.parents], [])

    def test_bombs(self):
        p = self.tmp / "bomba.cbz"
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a.jpg", b"\0" * 3_000_000)
        with self.assertRaises(UnsafeArchive):
            archives.open_zip(p, Limits(ratio_from=1_000_000))
        with self.assertRaises(UnsafeArchive):
            archives.open_zip(p, Limits(entry_bytes=1_000_000))
        many = S.make_zip(self.tmp / "muchos.cbz", [(f"{i}.jpg", b"x") for i in range(30)])
        with self.assertRaises(UnsafeArchive):
            archives.open_zip(many, Limits(entries=20))
        seven = S.make_7z(self.tmp / "b.7z", [("a.bmp", b"\0" * 40_000_000), ("b.bmp", b"\0" * 40_000_000)], self.tmp / "z")
        self.assertLess(seven.stat().st_size, 1_000_000)
        with self.assertRaises(UnsafeArchive):
            archives.extract(seven, "7z", Limits(ratio_from=1_000_000))
        self.assertEqual([d for d in archives.paths.EXTRACT_DIR.iterdir() if d.name.startswith(".tmp")], [])

    def test_corrupt(self):
        good = S.make_zip(self.tmp / "g.cbz", S.pages_bytes(3)).read_bytes()
        for name, data in (("cortado.cbz", good[:len(good) // 2]), ("texto.cbz", b"hola"), ("vacio.cbz", b""),
                           ("roto.cbr", b"Rar!\x1a\x07\x00" + b"\x99" * 300), ("roto.7z", b"7z\xbc\xaf\x27\x1c" + b"\x01" * 200),
                           ("roto.pdf", b"%PDF-1.4 basura")):
            p = self.tmp / name
            p.write_bytes(data)
            self.bad(p)
            p.unlink()
        S.make_zip(self.tmp / "sinimagenes.cbz", [("leeme.txt", b"x")])
        self.bad(self.tmp / "sinimagenes.cbz")

    def test_missing_tool(self):
        p = S.make_rar(self.tmp / "x.cbr", S.pages_bytes(1))
        old = archives.installed_tools
        archives.installed_tools = lambda: ()
        try:
            with self.assertRaises(MissingTool) as cm:
                open_pages(p)
            self.assertIn("7-Zip", str(cm.exception))
        finally:
            archives.installed_tools = old

    def test_only_images_are_kept(self):
        p = S.make_7z(self.tmp / "prog.7z", [("a.jpg", S.jpg(S.page(1))), ("virus.exe", b"MZ"), ("ComicInfo.xml", b"<x/>")],
                      self.tmp / "p")
        root = archives.extract(p, "7z")
        self.assertEqual(sorted(f.name for f in root.rglob("*") if f.is_file()), ["ComicInfo.xml", "a.jpg"])

    def test_original_never_deleted(self):
        p = S.make_zip(self.tmp / "o.cbz", S.pages_bytes(2))
        (w,) = self.add(p)
        self.assertEqual(self.ctx.library.remove([w.id], delete_managed=True), 0)
        self.assertTrue(p.exists())
        (w,) = self.add(p, copy=True)
        copy = w.files[0].path
        self.assertEqual(self.ctx.library.remove([w.id], delete_managed=True), 1)
        self.assertTrue(p.exists() and not shutil.os.path.exists(copy))


if __name__ == "__main__":
    unittest.main()
