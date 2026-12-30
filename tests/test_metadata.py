import unittest
import zipfile
from pathlib import Path

from tests.base import Base
from tests import samples as S

from app.exporters.epub import validate_epub
from app.formats import comicinfo, epubmeta
from app.formats.archives import ArchiveError
from app.readers.epub import BookError, inspect_epub
from app.services import duplicates
from app.services.importer import sha256


class ComicInfo(Base):
    def test_read(self):
        (w,) = self.add(S.make_zip(self.tmp / "a.cbz", S.pages_bytes(4), S.COMICINFO))
        self.assertEqual((w.title, w.group("series"), w.group("arc"), w.number, w.volume, w.publisher, w.pub_date, w.language),
                         ("El origen", "Saga Ámbar", "La llegada", 3, None, "Editorial Ámbar", "1998-05", "es"))
        self.assertEqual(w.by_role("writer"), ["Ana Guion", "Luis Trama"])
        self.assertEqual((w.by_role("artist"), w.by_role("colorist")), (["Eva Lápiz"], ["Tomás Color"]))
        self.assertEqual((w.tags, w.description, w.form), (["Aventura", "Humor"], "Sinopsis original.", "issue"))

    def test_write_keeps_everything_else(self):
        p = S.make_zip(self.tmp / "a.cbz", S.pages_bytes(4), S.COMICINFO)
        (w,) = self.add(p)
        self.ctx.works.update(w.id, title="Título nuevo", description=None, isbn="9788498470680")
        w = self.ctx.works.get(w.id)
        copy = self.ctx.library.embed_metadata(w, w.files[0])
        self.assertTrue(copy.exists())
        with zipfile.ZipFile(p) as z:
            self.assertEqual([z.read(n) for n, _b in S.pages_bytes(4)], [b for _n, b in S.pages_bytes(4)])
            xml = z.read("ComicInfo.xml").decode()
        for s in ("<Title>Título nuevo</Title>", "<AgeRating>Everyone</AgeRating>", 'Type="FrontCover"', "9788498470680",
                  "<Summary>Sinopsis original.</Summary>", "<Volume>1998</Volume>"):
            self.assertIn(s, xml)                               # lo desconocido se conserva y un vacío no borra
        self.assertEqual(self.ctx.works.get(w.id).files[0].sha256, sha256(p))

    def test_rar_cannot_embed(self):
        (w,) = self.add(S.make_rar(self.tmp / "a.cbr", S.pages_bytes(2)))
        with self.assertRaises(ArchiveError):
            self.ctx.library.embed_metadata(w, w.files[0])

    def test_entities_rejected(self):
        with self.assertRaises(ArchiveError):
            comicinfo.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><ComicInfo><Title>&a;</Title></ComicInfo>')


class Epub(Base):
    def test_edit(self):
        p = S.make_epub(self.tmp / "l.epub")
        out = epubmeta.write(p, self.tmp / "l2.epub", {
            "title": "Otro título", "people": [("author", "Nueva Autora")], "publisher": "", "isbn": "9788498470680",
            "series": "Los faros", "volume": 2.0, "tags": ["Mar"]}, cover=S.jpg(S.page(4, (500, 700))))
        m = epubmeta.read(out)
        self.assertEqual((m["title"], m["people"], m["publisher"], m["isbn"], m["series"], m["volume"], m["tags"]),
                         ("Otro título", [("author", "Nueva Autora")], "Editorial de Prueba", "9788498470680", "Los faros", 2.0,
                          ["Mar"]))
        self.assertEqual(validate_epub(out), [])
        a, b = inspect_epub(p), inspect_epub(out)
        self.assertEqual(([t.title for t in a.toc], a.spine), ([t.title for t in b.toc], b.spine))
        with zipfile.ZipFile(p) as z1, zipfile.ZipFile(out) as z2:
            same = [n for n in z1.namelist() if n not in (a.opf_path, a.cover_member)]
            self.assertTrue(all(z1.read(n) == z2.read(n) for n in same))
            self.assertNotEqual(z1.read(a.cover_member), z2.read(b.cover_member))

    def test_drm_is_refused(self):
        p = S.make_epub(self.tmp / "d.epub")
        with zipfile.ZipFile(p, "a") as z:
            z.writestr("META-INF/encryption.xml", '<encryption><EncryptedData><EncryptionMethod Algorithm='
                       '"http://www.w3.org/2001/04/xmlenc#aes128-cbc"/></EncryptedData></encryption>')
        rep = self.ctx.importer.import_all(self.ctx.importer.scan([p]))
        self.assertIn("DRM", rep.errors[0][1])
        with self.assertRaises(BookError):
            epubmeta.write(p, self.tmp / "o.epub", {"title": "x"})

    def test_isbn(self):
        self.assertEqual(epubmeta.clean_isbn("ISBN 978-84-9847-068-0"), "9788498470680")
        self.assertEqual(epubmeta.clean_isbn("0-306-40615-2"), "0306406152")
        self.assertIsNone(epubmeta.clean_isbn("9788498470681"))


class Covers(Base):
    def test_covers(self):
        p = S.make_zip(self.tmp / "Serie" / "Serie - Volumen 1.cbz", S.pages_bytes(5))
        (w,) = self.add(p)
        before, lib = sha256(p), self.ctx.library
        lib.set_cover(w.id, lib.pages(w.files[0])[3], crop=(0, 0, 300, 400))
        w2 = self.ctx.works.get(w.id)
        self.assertTrue(w2.cover_custom and w2.cover != w.cover and Path(w2.cover).exists() and not Path(w.cover).exists())
        gid = next(i for i, k, _n in w2.groups if k == "series")
        self.assertEqual(lib.group_cover(self.ctx.groups.get(gid)), w2.cover)      # sin portada propia: la del tomo
        lib.set_group_cover(gid, S.jpg(S.page(2)))
        self.assertNotEqual(lib.group_cover(self.ctx.groups.get(gid)), w2.cover)   # y distinta después
        lib.reset_cover(w2)
        self.assertFalse(self.ctx.works.get(w.id).cover_custom)
        self.assertEqual(sha256(p), before)
        with self.assertRaises(ValueError):
            lib.set_cover(w.id, S.jpg(S.page(1)), crop=(0, 0, 3, 3))


class Groups(Base):
    def test_grouping_is_only_metadata(self):
        files = [S.make_zip(self.tmp / f"Suelto {n}.cbz", S.pages_bytes(n + 1)) for n in range(1, 5)]
        works = self.add(*files)
        g = self.ctx.groups
        a, b = g.ensure("saga", "Saga A"), g.ensure("collection", "Mi colección")
        g.update(a, parent_id=b)
        with self.assertRaises(ValueError):
            g.update(b, parent_id=a)                     # ciclo
        ids = [w.id for w in works]
        self.assertEqual(g.add(a, ids), 4)
        g.reorder(a, ids[::-1])
        self.assertEqual([w.id for w in self.ctx.works.in_group(a)], ids[::-1])
        self.assertEqual([c.name for c in g.children(b)], ["Saga A"])
        g.delete(a)
        self.assertEqual(self.ctx.works.count(), 4)
        self.assertTrue(all(f.exists() for f in files))

    def test_organize(self):
        from app.services.library import ORGANIZE, SORTS, organize, sort_works
        S.make_zip(self.tmp / "x" / "Beta - Volumen 2.cbz", S.pages_bytes(1))
        S.make_zip(self.tmp / "x" / "Beta - Volumen 10.cbz", S.pages_bytes(2))
        S.make_epub(self.tmp / "x" / "z.epub")
        self.add(self.tmp / "x")
        works = self.ctx.works.all()
        for by in ORGANIZE:
            self.assertEqual({w.id for ws in organize(works, by).values() for w in ws}, {w.id for w in works})
        for s in SORTS:
            self.assertEqual(len(sort_works(works, s)), 3)
        self.assertEqual([w.volume for w in sort_works(organize(works, "series")["Beta"], "number")], [2, 10])


class Duplicates(Base):
    def kinds(self):
        return {(m.kind, *sorted((m.a.title, m.b.title))) for m in
                duplicates.find(self.ctx.works.all(), self.ctx.works.ignored_duplicates())}

    def test_kinds(self):
        a = S.make_zip(self.tmp / "1" / "Marea alta.cbz", S.pages_bytes(3))
        b = S.make_zip(self.tmp / "2" / "Marea Alta (2010).cbz", S.pages_bytes(4))
        c = S.make_epub(self.tmp / "El jardín.epub", "El jardín")
        d = S.make_pdf(self.tmp / "d.pdf", 2)
        e = S.make_zip(self.tmp / "Norte vol 1.cbz", S.pages_bytes(5))
        f = S.make_zip(self.tmp / "Norte vol 2.cbz", S.pages_bytes(6))
        works = {Path(w.files[0].path): w for w in self.add(a, b, c, d, e, f)}
        W, G = self.ctx.works, self.ctx.groups
        wid = W.create("book", "book", "El Jardín", people=[("author", "Autora de Prueba")])
        W.add_file(wid, str(self.tmp / "otro.pdf"), "pdf", size=10, sha256="x")
        k = self.kinds()
        self.assertIn(("edition", "Marea Alta", "Marea alta"), k)
        self.assertIn(("formats", "El Jardín", "El jardín"), k)
        self.assertFalse(any("Norte" in x[1] for x in k))            # numerados en su serie: no son duplicados
        for w in W.all():
            G.set_for_work(w.id, "series", [])
        self.assertTrue(any(x[0] == "similar" and "Norte" in x[1] for x in self.kinds()))
        m = next(m for m in duplicates.find(W.all()) if m.kind == "formats")
        W.ignore_duplicate(m.a.id, m.b.id)
        self.assertFalse(any(x[0] == "formats" for x in self.kinds()))
        W.merge(works[c.resolve()].id, wid)
        self.assertEqual({f.format for f in W.get(works[c.resolve()].id).files}, {"epub", "pdf"})

    def test_exact(self):
        a = S.make_zip(self.tmp / "a.cbz", S.pages_bytes(3))
        (w,) = self.add(a)
        wid = self.ctx.works.create("comic", "oneshot", "Otro nombre")
        self.ctx.works.add_file(wid, str(self.tmp / "copia.cbz"), "cbz", sha256=w.files[0].sha256)
        self.assertEqual([m.kind for m in duplicates.find(self.ctx.works.all())], ["exact"])


if __name__ == "__main__":
    unittest.main()
