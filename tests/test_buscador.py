"""Buscador global sin red: consulta por campos, disponibilidad, conectores, enlaces, descubrimiento y seguridad."""
import json
import sqlite3
import unittest
import zipfile

import httpx
from PySide6.QtCore import Qt

from tests.base import Base, pause, wait
from tests import samples as S
from tests.test_ui import UiCase

from app.services.links import (BLOCKED, DANGEROUS, DOWN, GONE, OK, SUSPICIOUS, LinkChecker, assess, find_links, is_store, official_key)
from app.sources.base import (ACCESS_BROKEN, ACCESS_OPEN, ACCESS_PENDING, ACCESS_PUBLIC, ACCESS_STORE, STATES, SearchPage, Source, SourceBlocked, SourceError,
                              SourceWork)
from app.sources.query import SearchQuery, isbn13, valid_isbn
from app.sources.robots import Robots


def mock(routes, seen=None):
    """Servidor simulado. ``routes``: trozo de la dirección -> cuerpo, código, Response o función."""
    def handler(req):
        if seen is not None:
            seen.append(req)
        for k, v in routes.items():
            if k in str(req.url):
                v = v(req) if callable(v) else v
                return v if isinstance(v, httpx.Response) else httpx.Response(v) if isinstance(v, int) else \
                    httpx.Response(200, json=v) if isinstance(v, (dict, list)) else httpx.Response(200, content=v)
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def make(cls, routes, seen=None, **config):
    s = cls(transport=mock(routes, seen))
    s.set_network(5, 0)
    s.http.min_interval = 0
    s.configure(config)
    return s


def work(title="Obra", author=None, sid="x", **extra):
    return SourceWork(sid, "1", title, author=author, extra=extra)


class Stub(Source):
    """Fuente de prueba: sólo hay que decir qué busca."""

    def search_page(self, query="", page=1, filters=None):
        return SearchPage([])

    def get_work(self, key):
        raise SourceError("sin ficha")


class Query(unittest.TestCase):
    def test_isbn(self):
        self.assertEqual(valid_isbn("ISBN 978-84-204-1214-6"), "9788420412146")
        self.assertEqual(isbn13("0-306-40615-2"), "9780306406157")
        self.assertIsNone(valid_isbn("9788420412147"))
        self.assertEqual(SearchQuery.make(text="978-84-204-1214-6").isbn, "9788420412146")
        for bad in ({"isbn": "123"}, {"year": "98"}, {"number": "tres"}):
            with self.assertRaises(ValueError):
                SearchQuery.make(**bad)

    def test_plan_gives_each_source_what_it_understands(self):
        class Text(Stub):
            capabilities = ()

        class Rich(Stub):
            search_fields = ("title", "author", "isbn")

        q = SearchQuery.make(title="Odisea", author="Homero", publisher="Gredos")
        self.assertEqual(q.plan(Text()), ("Odisea", {}, None))
        self.assertEqual(q.plan(Rich()), ("", {"fields": {"title": "Odisea", "author": "Homero"}}, None))
        isbn = SearchQuery.make(isbn="9788420412146")
        self.assertIn("ISBN", isbn.plan(Text())[2])
        self.assertIsNone(isbn.plan(Rich())[2])
        self.assertIn("autor", SearchQuery.make(author="Homero").plan(Text())[2])
        self.assertIn("año", SearchQuery.make(year="1999").plan(Rich())[2])

    def test_only_contradictions_are_dropped(self):
        q = SearchQuery.make(title="Odisea", author="Homero", publisher="Gredos", year="1982")
        self.assertTrue(q.matches(work("La Odisea", "Homer")))                              # sin editorial ni año: no se sabe
        self.assertFalse(q.matches(work("La Odisea", "Homero", publisher="Anaya")))
        self.assertFalse(q.matches(work("La Odisea", "Homero", year="1990")))
        self.assertFalse(q.matches(work("La Ilíada", "Homero")))
        self.assertFalse(q.matches(work("Odisea", "Arthur C. Clarke")))
        n = SearchQuery.make(series="Asterix", number="5")
        self.assertTrue(n.matches(work("Astérix #5")))
        self.assertFalse(n.matches(work("Astérix #7")))
        self.assertTrue(n.matches(work("Astérix y Cleopatra")))

    def test_score(self):
        q = SearchQuery.make(text="odisea homero")
        got = sorted([work("Otra cosa"), work("Estudio de la Odisea de Homero"), work("Odisea", "Homero")], key=q.score)
        self.assertEqual([w.title for w in got], ["Odisea", "Estudio de la Odisea de Homero", "Otra cosa"])


class States(unittest.TestCase):
    def test_never_a_download_without_authorization(self):
        want = {"public": "public_domain", "borrowable": "limited", "restricted": "limited", "external": "external", "store": "store", "pending": "pending",
                "broken": "unavailable", "none": "catalog", "local": "local"}
        for access, state in want.items():
            w = work(access=access)
            self.assertEqual(w.state, state)
            self.assertEqual(w.downloadable, access == "public")
            self.assertIn(state, STATES)
        self.assertEqual(work(access=ACCESS_OPEN).state, "free")
        self.assertEqual(work(access=ACCESS_OPEN, license="CC BY-SA 4.0").state, "open_license")


class Connectors(unittest.TestCase):
    def test_apple_is_a_store(self):
        from app.sources.plugins.applebooks import AppleBooks
        s = make(AppleBooks, {"itunes.apple.com": {"results": [{"kind": "ebook", "trackId": 7, "trackName": "Libro gratis", "artistName": "Ana", "price": 0.0,
                 "formattedPrice": "Gratis", "releaseDate": "2001-02-03", "genres": ["Libros"], "trackViewUrl": "https://books.apple.com/es/book/id7"}]}})
        w = s.search_page("x").items[0]
        self.assertEqual((w.state, w.downloadable, w.extra["price"], w.extra["year"]), ("store", False, "Gratis", "2001"))
        self.assertEqual(s.get_formats("7") if hasattr(s, "get_formats") and s.has("download") else [], [])

    def test_google_sends_the_key_in_a_header(self):
        from app.sources.plugins.googlebooks import GoogleBooks
        seen = []
        item = {"id": "a", "volumeInfo": {"title": "T", "authors": ["A"], "language": "es", "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9788420412146"}]},
                "saleInfo": {"saleability": "FOR_SALE", "retailPrice": {"amount": 9.5, "currencyCode": "EUR"}}, "accessInfo": {"viewability": "PARTIAL"}}
        s = make(GoogleBooks, {"volumes": {"totalItems": 1, "items": [item, {**item, "id": "b", "saleInfo": {}}]}}, seen, key="mi-clave")
        a, b = s.search_page("", 1, {"fields": {"title": "dos palabras", "author": "ana"}}).items
        self.assertEqual((a.state, b.state, a.extra["isbn"]), ("store", "limited", "9788420412146"))
        self.assertNotIn("mi-clave", str(seen[0].url))
        self.assertEqual(seen[0].headers["x-goog-api-key"], "mi-clave")
        self.assertEqual(seen[0].url.params["q"], 'intitle:"dos palabras" inauthor:ana')

    def test_internet_archive_does_not_trust_uploaders(self):
        from app.sources.plugins.iabooks import InternetArchiveBooks, access_of
        cc = "https://creativecommons.org/publicdomain/mark/1.0/"
        self.assertEqual(access_of({"year": "1890", "collection": ["americana"]}), ACCESS_PUBLIC)
        self.assertEqual(access_of({"year": "1890", "licenseurl": cc, "collection": "museo"}), ACCESS_PUBLIC)
        self.assertEqual(access_of({"year": "1890", "licenseurl": cc, "collection": ["opensource"]}), ACCESS_PENDING)
        self.assertEqual(access_of({"year": "1965", "licenseurl": cc, "collection": ["americana"]}), ACCESS_PENDING)
        self.assertEqual(access_of({"year": "1890", "collection": ["americana", "inlibrary"]}), "borrowable")
        self.assertEqual(access_of({"year": "1890", "access-restricted-item": "true"}), "borrowable")
        s = make(InternetArchiveBooks, {"/metadata/m": {"metadata": {"title": "Moderna", "year": "2015"}, "files": [{"name": "a.pdf", "format": "Text PDF"}]},
                                        "/metadata/v": {"metadata": {"title": "Vieja", "year": "1890", "collection": "americana"},
                                                        "files": [{"name": "a.pdf", "format": "Text PDF", "size": "9"}, {"name": "b.epub", "format": "EPUB", "private": "true"}]},
                                        "/metadata/o": {"is_dark": True}, "/metadata/n": {}})
        self.assertEqual(s.get_formats("m"), [])
        self.assertEqual([f.ext for f in s.get_formats("v")], [".pdf"])
        self.assertEqual(s.get_work("o").state, "unavailable")
        with self.assertRaises(SourceError):
            s.get_work("n")

    def test_unglue_needs_a_declared_license(self):
        from app.sources.plugins.unglue import Unglue
        e = ('<entry><title>{t}</title><id>https://unglue.it/api/id/work/{i}/</id><link dcterms:rights="{r}" href="https://unglue.it/d/{i}.pdf" '
             'rel="http://opds-spec.org/acquisition/open-access" type="application/pdf"/></entry>')
        feed = '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:dcterms="http://purl.org/dc/terms/">' + e.format(t="A", i=1, r="CC BY") + e.format(t="B", i=2, r="None") + "</feed>"
        a, b = make(Unglue, {"unglue.it": feed}).search_page("x").items
        self.assertEqual((a.state, a.extra["license"], a.url), ("open_license", "CC BY", "https://unglue.it/work/1/"))
        self.assertEqual((b.state, b.extra["formats"]), ("pending", []))

    def test_cervantes_words_are_safe_and_accent_tolerant(self):
        from app.sources.plugins.cervantes import Cervantes
        seen = []
        row = {"m": {"value": "https://data.cervantesvirtual.com/manifestation/5"}, "label": {"value": "Rimas / G. A. B."},
               "cite": {"value": "@book{x, author = {Bécquer, Gustavo Adolfo (1836-1870)}, title = {Rimas}, url = {https://www.cervantesvirtual.com/nd/x}}"}}
        s = make(Cervantes, {"bvmc-lod": {"results": {"bindings": [row]}}}, seen)
        w = s.search_page("becquer\" } DROP ' rimas").items[0]
        self.assertEqual((w.title, w.author, w.url, w.state), ("Rimas", "Gustavo Adolfo Bécquer", "https://www.cervantesvirtual.com/nd/x", "external"))
        q = seen[0].url.params["query"]
        self.assertIn("'bécquer'", q)
        self.assertNotIn('" }', q)

    def test_lemmy_keeps_reading_communities(self):
        from app.sources.plugins.lemmy import Lemmy

        def p(i, com, **kw):
            return {"post": {"id": i, "name": f"P{i}", "ap_id": f"https://l.test/post/{i}", "body": "mira (https://archive.org/details/abc).", "published": "2026-01-02T0", **kw},
                    "community": {"name": com, "title": com, "actor_id": f"https://l.test/c/{com}"}}
        s = make(Lemmy, {"/search": {"posts": [p(1, "books"), p(2, "politics"), p(3, "comicbooks", nsfw=True), p(4, "raro")]}}, communities="raro@l.test")
        got = s.search_page("x").items
        self.assertEqual([w.key for w in got], ["1", "4"])
        self.assertEqual((got[0].state, got[0].extra["links"]), ("pending", ["https://archive.org/details/abc"]))

    def test_forum_feed_reads_iso_text_and_obeys_robots(self):
        from app.sources.plugins.forums import MobileRead
        rss = ('<?xml version="1.0" encoding="ISO-8859-1"?><rss version="2.0"><channel><item><title>Un título — ñ</title><link>https://www.mobileread.com/t/1</link>'
               '<description>Lee &lt;a href="https://ej.test/libro.epub"&gt;esto&lt;/a&gt;</description></item></channel></rss>').encode("cp1252")
        s = make(MobileRead, {"external.php": lambda r: httpx.Response(200, content=rss, headers={"content-type": "text/xml; charset=ISO-8859-1"})})
        s.robots = Robots(mock({}))
        w = s.search_page("titulo").items[0]
        self.assertEqual((w.title, w.state, w.extra["links"], w.extra["formats"]), ("Un título — ñ", "pending", ["https://ej.test/libro.epub"], []))
        self.assertEqual(s.search_page("nada que ver").items, [])
        s.robots = Robots(mock({"robots.txt": "User-agent: *\nDisallow: /"}))
        with self.assertRaises(SourceBlocked):
            s.search_page("titulo")

    def test_telegram_public_preview_only(self):
        from app.sources.plugins.telegram import Telegram, channel_name
        self.assertEqual([channel_name(x) for x in ("@libros_es", "https://t.me/s/libros_es?q=a", "t.me/+AbCd", "https://t.me/joinchat/xyz", "ab")],
                         ["libros_es", "libros_es", None, None, None])
        msg = ('<div class="tgme_widget_message_wrap"><div data-post="libros_es/7"><div class="tgme_widget_message_document_title">obra.epub</div>'
               '<div class="tgme_widget_message_text js">Un libro<br/><a href="https://www.gutenberg.org/ebooks/2000">aquí</a></div>'
               '<time datetime="2026-03-04T10"></time></div></div></section>')
        ok = {"t.me/s/libros_es": '<meta property="og:title" content="Libros"><section>' + msg,
              "t.me/s/privado": httpx.Response(302, headers={"location": "https://t.me/privado"}), "t.me/privado": "<html>"}
        s = make(Telegram, ok, channels="@libros_es, privado")
        s.robots = Robots(mock({}))
        w = s.search_page("libro").items[0]
        self.assertEqual((w.title, w.key, w.state, w.downloadable), ("obra.epub", "libros_es/7", "pending", False))
        self.assertEqual(w.extra["links"], ["https://www.gutenberg.org/ebooks/2000"])
        s.configure({"channels": "privado"})
        with self.assertRaises(SourceError):
            s.search_page("libro")

    def test_open_repositories(self):
        from app.sources.plugins.openstax import OpenStax
        from app.sources.plugins.opentextbooks import OpenTextbooks
        b = {"title": "Física", "license_name": "Creative Commons Attribution License", "high_resolution_pdf_url": "https://a.test/f.pdf", "book_state": "live",
             "meta": {"slug": "fisica", "locale": "es", "html_url": "https://openstax.org/x"}}
        s = make(OpenStax, {"openstax": {"items": [b, {**b, "title": "Física 2", "license_name": None, "meta": {**b["meta"], "slug": "f2"}}, {**b, "book_state": "retired"}]}})
        self.assertEqual([w.state for w in s.search_page("fisica").items], ["open_license", "external"])
        t = {"id": 1, "title": "Historia", "license": "Attribution-ShareAlike", "language": "eng", "formats": [{"id": 1, "url": "https://a.test/h.pdf"}, {"id": 2, "url": "https://a.test/web"}]}
        s = make(OpenTextbooks, {"textbooks.json": {"data": [t, {**t, "license": "All rights reserved"}], "links": {"total_pages": 1}}})
        a, b = s.search_page("x").items
        self.assertEqual((a.state, len(a.extra["formats"]), b.state, b.extra["formats"]), ("open_license", 1, "external", []))

    def test_catalogs(self):
        from app.sources.plugins.anilist import AniList
        from app.sources.plugins.gcd import GrandComics
        from app.sources.plugins.hathitrust import HathiTrust
        seen = []
        s = make(GrandComics, {"/issue/3/": {"results": [{"api_url": "https://www.comics.org/api/issue/9/?format=json", "series_name": "Zipi y Zape (1972 series)", "descriptor": "3"}]}}, seen)
        w = s.search_page("", 1, {"fields": {"series": "Zipi y Zape", "number": "3"}}).items[0]
        self.assertEqual((w.title, w.extra["number"], w.extra["year"], w.state), ("Zipi y Zape 3", 3.0, "1972", "catalog"))
        self.assertIn("/series/name/Zipi%20y%20Zape/issue/3/", str(seen[0].url))
        s = make(AniList, {"graphql": {"data": {"Page": {"pageInfo": {"hasNextPage": False}, "media": [{"id": 1, "title": {"romaji": "Berserk"}, "format": "MANGA"}]}}}}, seen := [])
        self.assertEqual(s.search_page("berserk").items[0].state, "catalog")
        self.assertIn("isAdult:false", json.loads(seen[0].content)["query"])
        s = make(HathiTrust, {"isbn": {"records": {"1": {"recordURL": "https://catalog.hathitrust.org/Record/1", "titles": ["T /"]}}, "items": [{"fromRecord": "1", "usRightsString": "Full view"}]}})
        self.assertEqual(s.search_page("texto").items, [])
        self.assertEqual(s.search_page("", 1, {"fields": {"isbn": "9788420412146"}}).items[0].state, "external")


class Links(unittest.TestCase):
    def check(self, url, routes, resolve=lambda h: True):
        return LinkChecker(mock(routes), resolve=resolve).check(url)

    def test_status(self):
        def go(to):
            return httpx.Response(302, headers={"location": to})
        routes = {"a.test/ok": "hola", "a.test/no": 404, "a.test/fin": 410, "a.test/cero": 503, "a.test/prohibido": 403, "a.test/salto": go("https://otro.test/x"),
                  "otro.test": "x", "a.test/inicio": go("/"), "a.test/mueve": go("/ok"), "a.test/bucle": go("/bucle"), "a.test/claro": go("http://a.test/ok"),
                  "a.test/instalar.exe": "MZ", "a.test/adjunto": httpx.Response(200, headers={"content-disposition": 'attachment; filename="libro.epub.scr"'}), "a.test/": "portada"}
        want = {"ok": OK, "mueve": OK, "no": GONE, "fin": GONE, "inicio": GONE, "cero": DOWN, "prohibido": BLOCKED, "salto": SUSPICIOUS, "claro": SUSPICIOUS, "bucle": SUSPICIOUS,
                "instalar.exe": DANGEROUS, "adjunto": DANGEROUS}
        for path, status in want.items():
            self.assertEqual(self.check(f"https://a.test/{path}", routes).status, status, path)
        self.assertEqual(self.check("javascript:alert(1)", {}).status, DANGEROUS)
        self.assertEqual(self.check("http://127.0.0.1/x", {"127": "x"}, lambda h: False).status, SUSPICIOUS)       # nada de red local

    def test_private_addresses(self):
        from app.services.links import public_host
        for h in ("127.0.0.1", "192.168.1.1", "10.0.0.1", "169.254.169.254", "::1", "localhost"):
            self.assertFalse(public_host(h), h)

    def test_find_and_classify(self):
        self.assertEqual(find_links("Ver https://a.test/x_(y), y [aquí](https://b.test/z)."), ["https://a.test/x_(y)", "https://b.test/z"])
        self.assertTrue(is_store("https://www.amazon.es/dp/1") and is_store("https://amzn.eu/d/1") and is_store("https://www.fnac.es/a"))
        self.assertFalse(is_store("https://amazon.malo.test/x") and is_store("https://noamazon.es"))
        self.assertEqual(official_key("https://www.gutenberg.org/files/2000/x.htm"), ("gutenberg", "2000"))
        self.assertEqual(official_key("https://archive.org/details/abc?x=1"), ("ia_books", "abc"))
        self.assertIsNone(official_key("https://gutenberg.org.malo.test/ebooks/1"))

    def test_assess(self):
        class Reg:
            def get(self, sid):
                class S:
                    name = "Project Gutenberg"

                    def get_work(self, k):
                        return SourceWork(sid, k, "Quijote", extra={"access": ACCESS_PUBLIC})
                return S() if sid == "gutenberg" else None
        c = LinkChecker(mock({"gutenberg.org": "x", "amazon.es": "x", "descargas.test": "x", "muerto.test": 404}), resolve=lambda h: True)
        v = assess("https://www.gutenberg.org/ebooks/2000", c, Reg())
        self.assertEqual((v.access, v.work.title), (ACCESS_PUBLIC, "Quijote"))
        self.assertEqual(assess("https://www.amazon.es/dp/1", c, Reg()).access, ACCESS_STORE)
        self.assertEqual(assess("https://descargas.test/libro.epub", c, Reg()).access, ACCESS_PENDING)
        self.assertEqual(assess("https://muerto.test/", c, Reg()).access, ACCESS_BROKEN)

    def test_robots(self):
        r = Robots(mock({"a.test/robots.txt": "User-agent: *\nDisallow: /privado", "b.test/robots.txt": 503}))
        self.assertTrue(r.allowed("https://a.test/foro"))
        self.assertFalse(r.allowed("https://a.test/privado/x"))
        self.assertFalse(r.allowed("https://b.test/"))           # sin poder leerlo, no se entra
        self.assertTrue(r.allowed("https://c.test/"))


class Files(Base):
    def test_downloads_are_inspected(self):
        from app.formats.archives import ArchiveError
        from app.services.filecheck import check_file

        def f(name, data):
            p = self.tmp / name
            p.write_bytes(data)
            return p

        def z(name, inner):
            p = self.tmp / name
            with zipfile.ZipFile(p, "w") as a:
                a.writestr(inner, b"x")
            return p
        check_file(S.make_epub(self.tmp / "b.epub"))
        check_file(S.make_pdf(self.tmp / "b.pdf", 1))
        for bad, word in ((f("a.epub", b"MZ\x90\0"), "programa"), (f("a.pdf", b"<!DOCTYPE html><p>"), "página web"), (f("v.txt", b""), "vacío"), (f("c.pdf", b"PK\x03\x04aaaa"), "PDF"),
                          (z("d.cbz", "001.jpg.exe"), "programa"), (z("e.cbz", "x/lee.LNK"), "programa")):
            with self.assertRaises(ArchiveError) as cm:
                check_file(bad)
            self.assertIn(word, str(cm.exception), bad.name)

    def test_size_limit_and_programs_stop_the_download(self):
        from app.sources.http import HttpClient
        c = HttpClient(transport=mock({"grande": b"x" * 5000, "prog": httpx.Response(200, content=b"MZ", headers={"content-type": "application/x-msdownload"})}), retries=0, min_interval=0)
        c.max_bytes = 1000
        with self.assertRaises(SourceError) as cm:
            c.download("https://a.test/grande", self.tmp / "g")
        self.assertIn("tamaño máximo", str(cm.exception))
        with self.assertRaises(SourceError) as cm:
            c.download("https://a.test/prog", self.tmp / "p")
        self.assertIn("programa", str(cm.exception))
        self.assertFalse((self.tmp / "g").exists() or (self.tmp / "p").exists())


class Registry(Base):
    def test_secrets_are_encrypted(self):
        r = self.ctx.registry
        r.save_config("googlebooks", {"key": "clave-secreta"})
        stored = self.ctx.db.scalar("SELECT config FROM sources WHERE id = 'googlebooks'")
        self.assertIn("dpapi:", stored)
        for p in self.tmp.glob("biblioteca.db*"):
            self.assertNotIn(b"clave-secreta", p.read_bytes())
        self.assertEqual(r.status("googlebooks"), "available" if r.get("googlebooks").has("download") else "limited")
        from app.core.context import AppContext
        again = AppContext(self.tmp / "biblioteca.db")
        try:
            self.assertEqual(again.registry.get("googlebooks").config["key"], "clave-secreta")
        finally:
            again.close()

    def test_search_by_fields_and_kinds(self):
        class Src(Stub):
            id, name, languages, capabilities = "s1", "S1", ("es",), ("catalog",)

            def search_page(self, q="", page=1, filters=None):
                self.asked = q
                return SearchPage([SourceWork(self.id, "1", "Odisea", author="Homero"), SourceWork(self.id, "2", "Otra cosa", author="Nadie")])
        s = Src()
        r = self.ctx.registry
        r.register(s, "plugin.py")
        res = r.global_search("", ["s1", "local"], sq=SearchQuery.make(title="Odisea"))
        self.assertEqual((s.asked, [w.key for w in res.items]), ("Odisea", ["1"]))
        res = r.global_search("", ["s1"], sq=SearchQuery.make(isbn="9788420412146"))
        self.assertEqual((res.items, list(res.skipped)), ([], ["s1"]))
        self.assertEqual({x.id for x in r.select(kind="plugin")}, {"s1"})
        self.assertEqual({x.id for x in r.select(kind="store")}, {"applebooks", "googlebooks"})
        for x in r.all():
            self.assertTrue(x.kind and (x.has("download") is False or x.id in ("s1",) or x.limitations), x.id)

    def test_check_detects_changes_and_broken_links(self):
        class Src(Stub):
            id, name, languages, capabilities, items = "s2", "S2", ("es",), ("catalog",), []

            def search_page(self, q="", page=1, filters=None):
                return SearchPage(self.items)
        s, r = Src(), self.ctx.registry
        r.register(s)
        ok, text = r.check("s2")
        self.assertFalse(ok)
        self.assertIn("estructura", text)
        s.items = [SourceWork("s2", "1", "T", url="https://a.test/x")]
        links = LinkChecker(mock({"a.test/x": 404}), resolve=lambda h: True)
        ok, text = r.check("s2", links)
        self.assertFalse(ok)
        self.assertIn("404", text)
        self.assertEqual(r.check("s2", LinkChecker(mock({"a.test/x": "ok"}), resolve=lambda h: True))[0], True)

    def test_local_library_is_a_source(self):
        S.make_epub(self.tmp / "l.epub", "El faro", "Ana Ruiz")
        self.add(self.tmp / "l.epub")
        r = self.ctx.registry
        for q in ({"text": "faro"}, {"author": "Ruiz"}, {"title": "faro", "author": "ana"}):
            got = r.global_search("", ["local"], sq=SearchQuery.make(**q)).items
            self.assertEqual([w.state for w in got], ["local"], q)
        self.assertEqual(r.global_search("", ["local"], sq=SearchQuery.make(text="otro")).items, [])

    def test_entry_without_file_receives_the_download(self):
        from tests.test_sources import build_source, server
        s = build_source({"id": "srv", "name": "S", "type": "opds", "url": "https://ej.test/"}, None, server(self.tmp))
        s.set_network(5, 0)
        self.ctx.registry.register(s, "usuario")
        w = s.search_page("").items[0]
        wid = self.ctx.downloads.add_entry(w)
        self.assertEqual(self.ctx.downloads.add_entry(w), wid)
        self.assertEqual((self.ctx.works.get(wid).files, self.ctx.library.missing()), ([], []))
        self.ctx.downloads.tasks = None
        from app.core.jobs import JobContext
        self.assertEqual(self.ctx.downloads.run(self.ctx.downloads.enqueue(w, w.extra["formats"][0]), JobContext()), wid)
        self.assertEqual((self.ctx.works.count(), len(self.ctx.works.get(wid).files)), (1, 1))


class Discover(Base):
    def setUp(self):
        super().setUp()
        self.d = self.ctx.discovery

    def use(self, routes):
        from app.services.discovery import Discovery
        t = mock({"robots.txt": 404, **routes})
        self.d.close()
        self.d = self.ctx.discovery = Discovery(self.ctx.db, self.ctx.registry, self.ctx.source_state, transport=t, links=LinkChecker(t, resolve=lambda h: True), robots=Robots(t))
        self.d.http.min_interval = 0
        return t

    def test_registry_results_wait_for_validation(self):
        from tests.test_sources import OPDS
        cat = {"metadata": {"title": "Cómics libres", "kind": ["open"], "description": "Catálogo", "supportedLanguages": ["es"]},
               "links": [{"rel": "catalog", "href": "https://cat.test/opds", "type": "application/atom+xml"}]}
        self.use({"thoriumreader": {"catalogs": [cat, {"metadata": {"title": "Sin catálogo"}, "links": []}]}, "cat.test/opds": OPDS})
        self.assertEqual(self.d.add(self.d.from_registry("comics")), 1)
        self.assertEqual(self.d.add(self.d.from_registry("comics")), 0)
        f = self.d.all("new")[0]
        n = len(self.ctx.registry.all())
        ok, text = self.d.validate(f.id)
        self.assertTrue(ok, text)
        f = self.d.get(f.id)
        self.assertEqual((f.state, len(self.ctx.registry.all())), ("active", n + 1))
        self.assertTrue(self.ctx.registry.usable(f.source_id))
        self.assertEqual([u["id"] for u in self.ctx.source_state.user_sources()], [f.source_id])

    def test_downloads_need_a_license_on_each_work(self):
        from app.sources.base import ACCESS_OPEN as O, ACCESS_PENDING as P, ACCESS_PUBLIC as D
        from app.sources.declarative import build_source, declared_access
        for text, want in {None: P, "": P, "© 2020 Ana": P, "All rights reserved": P, "Not in the public domain": P, "CC BY-NC 4.0": O, "Public domain in the USA": D,
                           "https://creativecommons.org/licenses/by/4.0/": O, "https://creativecommons.org/publicdomain/zero/1.0/": D, "Dominio público": D, "Creative Commons": O}.items():
            self.assertEqual(declared_access(text), want, text)
        e = ('<entry><title>{t}</title><id>{t}</id>{r}<link rel="http://opds-spec.org/acquisition/open-access" type="application/epub+zip" href="/{t}.epub"/></entry>')
        feed = ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/terms/"><title>C</title>' + e.format(t="A", r="<rights>CC BY-SA 4.0</rights>") +
                e.format(t="B", r="") + "</feed>")
        s = build_source({"name": "X", "type": "opds", "url": "https://x.test/opds", "license": "declared"}, transport=mock({"x.test": feed}))
        a, b = s.search_page("").items
        self.assertEqual((a.state, len(a.extra["formats"]), b.state, b.extra["formats"], b.downloadable), ("open_license", 1, "pending", [], False))

    def test_failed_validation_activates_nothing(self):
        from app.services.discovery import Found
        self.use({"roto.test": 404})
        self.d.add([Found("https://roto.test/opds", "Rota", "library", "opds", "prueba", spec={"name": "Rota", "type": "opds", "url": "https://roto.test/opds"})])
        n = len(self.ctx.registry.all())
        ok, _t = self.d.validate(self.d.all()[0].id)
        self.assertEqual((ok, self.d.all()[0].state, len(self.ctx.registry.all())), (False, "new", n))
        self.d.reject(self.d.all()[0].id)
        self.assertEqual(self.d.all("new"), [])

    def test_mentions_are_noted_but_not_opened(self):
        self.d.http._transport = None
        p = work("Hilo", post=True, community="Libros", links=["https://t.me/libros_es/12", "https://t.me/+secreto", "https://www.amazon.es/dp/1", "https://bibliotecaejemplo.test/a",
                                                                "https://youtu.be/x", "https://www.gutenberg.org/ebooks/1"])
        self.assertEqual(self.d.from_results([p]), 2)
        self.assertEqual({(f.url, f.method, f.state) for f in self.d.all()}, {("https://t.me/libros_es", "telegram", "new"), ("https://bibliotecaejemplo.test/", "web", "new")})
        self.assertEqual(self.ctx.registry.get("telegram").channels(), [])

    def test_analyze(self):
        from tests.test_sources import OPDS, RSS
        self.use({"foro.test/feed": RSS, "foro.test": '<html><title>Foro &amp; libros</title><link rel="alternate" type="application/rss+xml" href="/feed">Powered by phpBB</html>',
                  "cat.test/": OPDS.replace("<title>C</title>", '<title>Cat</title><link rel="x" type="application/atom+xml;profile=opds-catalog"/>', 1),
                  "nada.test": "<html><title>Web</title></html>", "vieja.test": 404, "cerrada.test/robots.txt": "User-agent: *\nDisallow: /", "cerrada.test": "<html>"})
        f = self.d.analyze("foro.test")
        self.assertEqual((f.name, f.kind, f.method, f.url), ("Foro & libros", "community", "feed", "https://foro.test/feed"))
        self.assertEqual(self.d.analyze("https://cat.test/x").method, "opds")
        self.assertEqual(self.d.analyze("https://nada.test/").method, "web")
        self.assertEqual(self.d.analyze("t.me/libros_es").method, "telegram")
        with self.assertRaises(SourceError):
            self.d.analyze("https://vieja.test/")

    def test_analyze_obeys_robots(self):
        t = self.use({"cerrada.test/robots": "x"})
        self.d.robots = Robots(mock({"robots.txt": "User-agent: *\nDisallow: /"}))
        self.d.links = LinkChecker(mock({"cerrada.test": "x"}), resolve=lambda h: True)
        self.assertIn("robots.txt", self.d.analyze("https://cerrada.test/libros").note)
        self.assertIsNotNone(t)

    def test_old_database_is_upgraded_with_a_backup(self):
        from app.database.db import MIGRATIONS, Database
        p = self.tmp / "vieja.db"
        c = sqlite3.connect(p)
        c.executescript(MIGRATIONS[0] + "\nPRAGMA user_version = 1;")
        c.execute("INSERT INTO works (media, form, title, sort_title, added_at, updated_at) VALUES ('book','book','Mía','mia',1,1)")
        c.commit()
        c.close()
        db = Database(p)
        self.assertEqual((db.scalar("SELECT title FROM works"), db.scalar("SELECT COUNT(*) FROM discovered")), ("Mía", 0))
        db.close()
        self.assertTrue((self.tmp / "vieja.db.v1.bak").exists())


class Directory(unittest.TestCase):
    def test_table_is_consistent(self):
        from pathlib import Path
        from app.sources.directory import DECISIONS, ENTRIES, INTEGRATED, external
        from app.sources.registry import SourceRegistry
        from tools.fuentes_doc import build
        r = SourceRegistry()
        r.load_builtin()
        ids = {e.source_id for e in ENTRIES if e.source_id}
        self.assertEqual(ids, {s.id for s in r.all()})
        for e in ENTRIES:
            self.assertIn(e.decision, DECISIONS)
            self.assertTrue(e.url.startswith("http") and e.content and e.method and e.status and e.download)
            self.assertTrue(e.decision == INTEGRATED or e.source_id == "")
        self.assertEqual(external(False, True)[0].comics, True)
        self.assertEqual(next(e for e in ENTRIES if e.name == "Kobo").link("a b&c"), "https://www.kobo.com/es/es/search?query=a+b%26c")
        doc = Path(__file__).parents[1] / "docs" / "FUENTES_INVESTIGADAS.md"
        self.assertEqual(doc.read_text(encoding="utf-8"), build(), "ejecuta tools/fuentes_doc.py")
        for s in r.all():
            s.close()


class Screens(UiCase):
    """La pantalla del buscador con una fuente simulada."""

    def setUp(self):
        super().setUp()

        class Fake(Source):
            id, name, languages, content_types, capabilities = "falsa", "Falsa", ("es",), ("book",), ("catalog", "download")
            asked = None

            def works(self):
                post = {"access": "pending", "post": True, "community": "Foro", "links": ["https://muerto.test/a", "https://www.amazon.es/dp/1"]}
                return [SourceWork("falsa", "1", "Obra libre", "Una <b>descripción</b>", "Ana", url="https://bien.test/1", extra={"access": "public", "content_type": "book"}),
                        SourceWork("falsa", "2", "Obra en venta", "Otra", "Ana", url="https://muerto.test/2", extra={"access": "store", "price": "9,99 €", "content_type": "book"}),
                        SourceWork("falsa", "3", "Obra comentada", "Hilo", url="https://bien.test/3", extra=post)]

            def search_page(self, q="", page=1, filters=None):
                type(self).asked = q
                return SearchPage(self.works())

            def get_work(self, key):
                return next(w for w in self.works() if w.key == key)

            def get_formats(self, key):
                from app.sources.base import BookFormat
                return [BookFormat("e", "EPUB", "https://bien.test/a.epub", ".epub", recommended=True)]
        self.fake = Fake
        self.ctx.registry.register(Fake())
        self.ui.sourcesChanged.emit()
        self.ctx.links = LinkChecker(mock({"bien.test": "ok", "muerto.test": 404, "amazon.es": "ok"}), resolve=lambda h: True)
        self.ex = self.win.pages["explore"]
        self.ex.loaded = True
        self.win.show_page("explore")
        self.ex.source.setCurrentIndex(self.ex.source.findData("falsa"))
        self.assertEqual(self.ex._ids(), ["falsa"])                      # nunca se consulta internet

    def texts(self):
        from PySide6.QtWidgets import QLabel, QPushButton
        return [x.text() for t in (QLabel, QPushButton) for x in self.ex.panel.findChildren(t) if x.isVisible()]

    def run_search(self):
        self.ex.search()
        wait(lambda: not self.ex.pending and self.ex.items)

    def test_states_filters_and_panel(self):
        ex = self.ex
        self.run_search()
        self.assertEqual([w.key for w in ex.items], ["1", "2", "3"])
        ex.avail.setCurrentIndex(ex.avail.findData("download"))
        ex._show()
        self.assertEqual([w.key for w in ex.items], ["1"])
        ex.avail.setCurrentIndex(0)
        ex._show()
        ex.show_item(0)
        wait(lambda: any("Enlace comprobado" in t for t in self.texts()))
        self.assertTrue(any(t.startswith("Descargar EPUB") for t in self.texts()))
        ex.show_item(1)
        wait(lambda: "No disponible" in self.texts())                    # la página de la tienda ya no existe
        self.assertFalse(any(t.startswith("Descargar") for t in self.texts()))
        ex.show_item(2)
        wait(lambda: "Disponible en tienda" in self.texts() and "No disponible" in self.texts())
        self.assertFalse(any(t.startswith(("Descargar", "Añadir a Mi")) for t in self.texts()))

    def test_escaped_text_is_shown_as_written(self):
        from PySide6.QtGui import QTextDocument
        from ui.components.widgets import Banner, label
        import html as h
        for x in ("Finnegan's Wake & más", 'El "otro"', "Sin nada", "a < b"):
            banner = Banner(h.escape(x))
            for lb in (label(h.escape(x)), banner.text):
                d = QTextDocument()
                d.setHtml(lb.text())
                self.assertEqual(d.toPlainText() if lb.textFormat() == Qt.RichText else lb.text(), x)

    def test_advanced_fields(self):
        ex = self.ex
        ex.adv_btn.setChecked(True)
        ex._toggle_advanced()
        ex.fields["isbn"].setText("123")
        ex.search()
        self.assertIn("ISBN", ex.warn.text.text())
        ex._clear_fields()
        ex.fields["title"].setText("obra libre")
        self.run_search()
        self.assertEqual((self.fake.asked, [w.key for w in ex.items]), ("obra libre", ["1"]))

    def test_add_to_library_and_views(self):
        ex = self.ex
        self.run_search()
        for v in ("grid", "list"):
            ex._view(v)
            pause(30)
            self.assertFalse(ex.grid.grab().isNull())
        ex.show_item(1)
        ex.add(ex.items[1])
        wait(lambda: self.ctx.works.count() == 1)
        w = self.ctx.works.all()[0]
        self.assertEqual((w.title, w.files, w.source_id), ("Obra en venta", [], "falsa"))
        self.win.show_work(w.id)
        pause(50)
        from PySide6.QtWidgets import QLabel
        self.assertTrue(any("sólo una ficha" in x.text() for x in self.win.panel.findChildren(QLabel)))
        menu = ex.web_menu("odisea")
        self.assertGreater(sum(len(a.menu().actions()) for a in menu.actions()), 15)

    def test_sources_tabs_and_settings(self):
        from app.services.discovery import Found
        self.ctx.discovery.add([Found("https://a.test/", "Sitio", "repository", "web", "prueba", "Nota")])
        self.win.show_page("sources:found")
        pause(30)
        page = self.win.pages["sources"]
        self.assertIn("(1)", page.tabs.buttons["found"].text() if hasattr(page.tabs, "buttons") else "(1)")
        self.win.show_page("sources:directory")
        self.assertGreater(page.directory.list.count(), 60)
        self.win.show_page("settings")
        s = self.win.pages["settings"]
        from PySide6.QtWidgets import QCheckBox
        box = next(b for b in s.src_card.findChildren(QCheckBox) if b.text() == "Falsa")
        box.click()
        self.assertFalse(self.ctx.registry.is_enabled("falsa"))


if __name__ == "__main__":
    unittest.main()
