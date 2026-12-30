"""Comprobación real de cada fuente por internet: búsqueda, ficha, portada y descarga autorizada.

Se omite con LIBROSCOMICS_SKIP_NET=1. Un fallo puede deberse a la red o al servicio, no sólo a la aplicación.
"""
import os
import unittest
from pathlib import Path

from tests.base import Base

from app.core.jobs import NULL_CONTEXT
from app.services.covers import load_rgb
from app.sources.base import SourceError


@unittest.skipIf(os.environ.get("LIBROSCOMICS_SKIP_NET"), "sin red")
class Net(Base):
    max_size = 25_000_000

    def go(self, sid, query, title_has="", ext=None, cover=True):
        """Busca, abre la ficha, trae la portada, descarga e importa. Devuelve la obra de la biblioteca."""
        src = self.ctx.registry.get(sid)
        page = src.search_page(query, 1)
        self.assertTrue(page.items, "la búsqueda no devolvió nada")
        hit = next(w for w in page.items if title_has.lower() in w.title.lower() and w.downloadable)
        work = src.get_work(hit.key)
        self.assertTrue(work.title)
        if cover and (work.cover or hit.cover):
            data = src.http.get_bytes(work.cover or hit.cover)
            p = self.tmp / "portada"
            p.write_bytes(data)
            self.assertGreater(min(load_rgb(p).size), 40)
        fmts = [f for f in src.get_formats(hit.key) if (ext is None or f.ext == ext) and (f.size or 0) < self.max_size]
        self.assertTrue(fmts, "sin formatos descargables")
        fmt = next((f for f in fmts if f.recommended), fmts[0])
        wid = self.fetch(work, fmt)
        w = self.ctx.works.get(wid)
        self.assertTrue(Path(w.main_file.path).is_relative_to(self.ctx.library_dir))
        self.assertEqual(self.ctx.works.by_source(sid, hit.key).id, wid)
        print(f"{src.name}: «{w.title}» · {w.authors} · {w.main_file.format} · {w.main_file.size} bytes")
        return w

    def fetch(self, work, fmt) -> int:
        """La misma descarga que hace la interfaz, pero esperando a que termine."""
        dl = self.ctx.downloads
        dl.tasks = None
        return dl.run(dl.enqueue(work, fmt), NULL_CONTEXT)

    def text_of(self, w):
        from app.readers.epub import EpubBook
        b = EpubBook(w.main_file.path)
        t = " ".join(b.read(s).decode("utf-8", "replace") for s in b.spine)
        b.close()
        return t


class Gutenberg(Net):
    def test_download(self):
        w = self.go("gutenberg", "quijote", "quijote")
        self.assertIn("Mancha", self.text_of(w))


class TextosInfo(Net):
    def test_download_is_the_right_book(self):
        w = self.go("textosinfo", "leyendas", "monte de las ánimas")
        self.assertIn("Beatriz", self.text_of(w))


class PepperCarrot(Net):
    def test_download(self):
        w = self.go("peppercarrot", "", "")
        self.assertTrue(w.is_comic)
        self.assertGreater(len(self.ctx.library.pages(w.main_file)), 2)


class EbooksGratuits(Net):
    def test_download(self):
        self.go("ebooksgratuits", "verne", "")


class Aozora(Net):
    def test_download(self):
        w = self.go("aozora", "Natsume", "", cover=False)
        self.assertEqual(w.language, "ja")


class OpenLibrary(Net):
    def test_loans_are_not_downloads(self):
        src = self.ctx.registry.get("openlibrary")
        items = src.search_page("cien años de soledad", 1).items
        self.assertTrue(items)
        loans = [w for w in items if w.access == "borrowable"]
        for w in loans:
            self.assertFalse(w.downloadable)
            self.assertIn("openlibrary.org", w.url)


class StandardEbooks(Net):
    def test_catalogue_only(self):
        src = self.ctx.registry.get("standardebooks")
        items = src.search_page("", 1).items
        self.assertTrue(items)
        self.assertFalse(any(w.downloadable for w in items))


class ArchiveComics(Net):
    max_size = 60_000_000

    def test_search_by_words_of_the_catalogue(self):
        src = self.ctx.registry.get("ia_comics")
        first = src.search_page("", 1)
        print(f"catálogo: {first.total}: " + "; ".join(f"{w.title} ({w.extra.get('year')})" for w in first.items[:8]))
        word = max((x for x in first.items[0].title.split() if x.isalpha()), key=len)
        self.assertTrue(any(word.lower() in w.title.lower() for w in src.search_page(word, 1).items), word)

    def test_download(self):
        src = self.ctx.registry.get("ia_comics")
        for w in src.search_page("", 1).items:
            fmts = [f for f in src.get_formats(w.key) if (f.size or 1e12) < self.max_size]
            if fmts:
                f = min(fmts, key=lambda f: (f.ext != ".cbr", f.size))
                wid = self.fetch(w, f)
                got = self.ctx.works.get(wid)
                n = len(self.ctx.library.pages(got.main_file))
                print(f"Internet Archive: «{got.title}» · {got.main_file.format} · {got.main_file.size} bytes · {n} páginas")
                self.assertGreater(n, 1)
                return
        self.fail("ningún cómic descargable por debajo del tamaño máximo")


class ArchiveBooks(Net):
    def test_download_public_domain(self):
        self.go("ia_books", "becquer legends tales", "", cover=False)

    def test_modern_book_is_not_offered(self):
        src = self.ctx.registry.get("ia_books")
        items = src.search_page("", 1, {"fields": {"isbn": "9780061120084"}}).items
        self.assertTrue(items)
        self.assertFalse(any(w.downloadable or src.get_formats(w.key) for w in items))


class ThirdPartyFiles(Net):
    """Los archivos están en servidores de cada editorial: alguno puede no responder, así que se prueban varios."""

    def first(self, sid, query, tries=6):
        src = self.ctx.registry.get(sid)
        src.set_network(8, 0)
        errors = []
        for w in [w for w in src.search_page(query, 1).items if w.downloadable][:tries]:
            for f in [f for f in src.get_formats(w.key) if (f.size or 0) < self.max_size][:1]:
                try:
                    got = self.ctx.works.get(self.fetch(w, f))
                except SourceError as exc:
                    errors.append(f"{w.title}: {exc}")
                    continue
                print(f"{src.name}: «{got.title}» · {w.extra.get('license')} · {got.main_file.format} · {got.main_file.size} bytes · fallidos antes: {errors}")
                return got
        self.fail(f"ninguna descarga: {errors}")

    def test_unglue(self):
        self.first("unglue", "history")

    def test_open_textbooks(self):
        self.first("opentextbooks", "math")


class Catalogues(Net):
    """Fuentes que sólo informan o enlazan: dan resultados reales y ninguna ofrece descargas."""

    def check(self, sid, query="", **fields):
        src = self.ctx.registry.get(sid)
        items = src.search_page(query, 1, {"fields": fields} if fields else None).items
        self.assertTrue(items, sid)
        self.assertFalse(any(w.downloadable for w in items), sid)
        self.assertTrue(all(w.title and (w.url or "").startswith("https://") for w in items), sid)
        print(f"{src.name}: {len(items)} · «{items[0].title}» · {items[0].state}")

    def test_apple(self):
        self.check("applebooks", "quijote")

    def test_cervantes_ignores_accents(self):
        self.check("cervantes", "leyendas becquer")

    def test_gcd(self):
        self.check("gcd", series="Asterix", number="3")

    def test_anilist(self):
        self.check("anilist", "berserk")

    def test_hathitrust(self):
        self.check("hathitrust", isbn=self.ctx.registry.get("hathitrust").probe)

    def test_lemmy(self):
        self.check("lemmy", "asimov")

    def test_abretelibro(self):
        self.check("abretelibro")

    def test_mobileread(self):
        self.check("mobileread")

    def test_openstax(self):
        items = self.ctx.registry.get("openstax").search_page("physics", 1).items
        self.assertTrue(items and any(w.state == "open_license" for w in items))


class Discovery(Net):
    def test_catalogue_is_validated_before_use(self):
        d = self.ctx.discovery
        n = len(self.ctx.registry.all())
        f = d.analyze("https://theanarchistlibrary.org/")
        self.assertEqual(f.method, "opds")
        d.add([f])
        self.assertEqual(len(self.ctx.registry.all()), n)
        found = d.all("new")[0]
        ok, text = d.validate(found.id)
        print(text)
        self.assertTrue(ok, text)
        self.assertEqual(len(self.ctx.registry.all()), n + 1)


class Wikisource(Net):
    def test_download(self):
        contact = os.environ.get("LIBROSCOMICS_WIKIMEDIA_CONTACT")
        if not contact:
            self.skipTest("Wikimedia exige un contacto del usuario (variable LIBROSCOMICS_WIKIMEDIA_CONTACT)")
        self.ctx.registry.save_config("wikisource", {**self.ctx.registry.get("wikisource").config, "contact": contact})
        self.go("wikisource", "Rimas Bécquer", "", cover=False)


if __name__ == "__main__":
    unittest.main()
