"""Fuentes sin red: un servidor simulado comprueba el tratamiento de respuestas; la red real, en test_red.py."""
import json
import unittest
import zipfile

import httpx

from tests.base import Base
from tests import samples as S

from app.sources.base import (ACCESS_BORROW, ACCESS_EXTERNAL, ACCESS_OPEN, NotDownloadable, SourceConfigError, SourceError)
from app.sources.declarative import build_source, load_spec, validate

OPDS = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:dcterms="http://purl.org/dc/terms/"><title>C</title>
<link rel="next" href="/p2.atom"/><link rel="search" type="application/opensearchdescription+xml" href="/os.xml"/>
<entry><title>Libro libre</title><id>1</id><author><name>Pérez, Ana</name></author><dcterms:language>es</dcterms:language>
<link rel="http://opds-spec.org/acquisition/open-access" type="application/epub+zip" href="/l.epub"/>
<link rel="http://opds-spec.org/acquisition" type="application/x-mobipocket-ebook" href="/l.mobi"/></entry>
<entry><title>En préstamo</title><id>2</id><link rel="http://opds-spec.org/acquisition/borrow" type="application/epub+zip" href="/b"/>
<link rel="alternate" type="text/html" href="/ficha"/></entry>
<entry><title>A la venta</title><id>3</id><link rel="http://opds-spec.org/acquisition/buy" type="text/html" href="/c"/></entry></feed>"""
RSS = """<rss version="2.0"><channel><item><title>Tira 1</title><guid>g1</guid><description>&lt;b&gt;Hola&lt;/b&gt;</description>
<enclosure url="https://ej.test/1.cbz" type="application/x-cbz" length="123"/></item>
<item><title>Artículo</title><link>https://ej.test/a</link></item></channel></rss>"""
OPDS2 = {"links": [{"rel": "search", "href": "/s{?query}"}], "publications": [{
    "metadata": {"title": "Dos", "author": {"name": "Ana"}, "language": "en", "identifier": "x"},
    "links": [{"rel": "http://opds-spec.org/acquisition/open-access", "type": "application/pdf", "href": "/d.pdf"}]}]}


def server(tmp):
    epub = S.make_epub(tmp / "srv.epub", "Libro libre").read_bytes()
    routes = {"/": OPDS, "/p2.atom": OPDS.replace("Libro libre", "Otra página"), "/rss": RSS, "/v2": json.dumps(OPDS2),
              "/os.xml": '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/"><Url type="application/atom+xml" '
                         'template="https://ej.test/b?q={searchTerms}"/></OpenSearchDescription>',
              "/b": OPDS, "/l.epub": epub, "/malo.epub": b"esto no es un epub",
              "/i.json": json.dumps({"items": [{"title": "Remoto", "files": ["libros/r.epub"]}]}), "/html": "<html>hola</html>",
              "/libros/r.epub": epub}

    def handler(req):
        if req.url.path == "/500":
            return httpx.Response(500)
        body = routes.get(req.url.path)
        return httpx.Response(404) if body is None else httpx.Response(200, content=body)
    return httpx.MockTransport(handler)


class Declarative(Base):
    def src(self, **kw):
        s = build_source({"name": "Prueba", **kw}, self.tmp, server(self.tmp))
        s.set_network(5, 0)
        return s

    def test_opds(self):
        s = self.src(type="opds", url="https://ej.test/")
        p = s.search_page("algo")
        self.assertEqual([(w.title, w.author, w.access) for w in p.items], [
            ("Libro libre", "Ana Pérez", ACCESS_OPEN), ("En préstamo", None, ACCESS_BORROW), ("A la venta", None, ACCESS_EXTERNAL)])
        self.assertEqual([f.ext for f in p.items[0].extra["formats"]], [".epub"])      # MOBI no se puede importar
        self.assertEqual(p.items[1].extra["formats"], [])
        self.assertTrue(p.has_next)
        self.assertEqual(s.search_page("algo", 2).items[0].title, "Otra página")
        self.assertEqual(self.src(type="opds", url="https://ej.test/").get_work(p.items[0].key).title, "Libro libre")

    def test_opds2_and_rss(self):
        w = self.src(type="opds", url="https://ej.test/v2").search_page("").items[0]
        self.assertEqual((w.title, w.author, w.language, w.extra["formats"][0].url), ("Dos", "Ana", "en", "https://ej.test/d.pdf"))
        a, b = self.src(type="feed", url="https://ej.test/rss").search_page("").items
        self.assertEqual((a.extra["formats"][0].ext, a.description, a.access, b.access), (".cbz", "Hola", ACCESS_OPEN, ACCESS_EXTERNAL))

    def test_errors_are_clear(self):
        for path, word in (("html", "OPDS"), ("500", "500"), ("nada", "404")):
            with self.assertRaises(SourceError) as cm:
                self.src(type="opds", url=f"https://ej.test/{path}").search_page("")
            self.assertIn(word, str(cm.exception))

    def test_validation(self):
        ok = {"name": "N", "type": "opds", "url": "https://a.b"}
        self.assertEqual(validate(ok)["id"], "n")
        for bad, word in (({}, "name"), ({**ok, "type": "exe"}, "type"), ({**ok, "url": "file:///c:/x"}, "http"),
                          ({**ok, "url": ""}, "url"), ({**ok, "comando": "rm"}, "desconocidos"), ({**ok, "id": "../x"}, "id"),
                          ({**ok, "languages": ["español"]}, "Idioma"), ({**ok, "content_types": ["manga"]}, "contenido"),
                          ({**ok, "search": "https://a.b/?q="}, "searchTerms"), ({**ok, "license": "pirata"}, "license")):
            with self.assertRaises(SourceConfigError) as cm:
                validate(bad)
            self.assertIn(word, str(cm.exception))
        for name, text, word in (("a.json", '{"name": }', "línea 1"), ("a.yaml", "a: [1", "YAML"), ("b.yaml", "- 1", "objeto"),
                                 ("c.yaml", "!!python/object/apply:os.system ['echo']", "YAML")):
            f = self.tmp / name
            f.write_text(text, encoding="utf-8")
            with self.assertRaises(SourceConfigError) as cm:
                load_spec(f)
            self.assertIn(word, str(cm.exception))

    def index(self, items):
        f = self.tmp / "indice.yaml"
        f.write_text("name: Mi índice\nitems:\n" + items, encoding="utf-8")
        return build_source(load_spec(f), self.tmp)

    def test_index(self):
        S.make_epub(self.tmp / "libros" / "a.epub")
        s = self.index("  - title: Uno\n    author: Ana\n    language: es\n    files: [libros/a.epub]\n  - title: Dos\n    url: https://x.y\n")
        a, b = s.search_page("").items
        self.assertEqual((a.access, b.access, len(s.search_page("ana").items)), (ACCESS_OPEN, ACCESS_EXTERNAL, 1))
        did = self.ctx.downloads
        did.registry.register(s, "usuario")
        d = self.ctx.downloads_repo.add(s.id, a.key, a.title, "EPUB", {
            "title": a.title, "description": None, "author": "Ana", "language": "es", "genres": [], "cover": None, "url": None,
            "format": vars(a.extra["formats"][0]), "extra": {}})
        from app.core.jobs import JobContext
        w = self.ctx.works.get(did.run(d, JobContext()))
        self.assertEqual((w.title, w.authors), ("Uno", "Ana"))
        self.assertTrue((self.tmp / "libros" / "a.epub").exists())

    def test_index_cannot_leave_its_folder(self):
        for url in ("../secreto.epub", "C:/Windows/x.epub", "file:///c:/x.epub", "/etc/x.epub", "\\\\\\\\srv\\\\x.epub"):
            with self.assertRaises(SourceConfigError):
                self.index(f'  - title: Malo\n    files: ["{url}"]\n').search_page("")
        with self.assertRaises(SourceConfigError):
            self.index("  - title: Prog\n    files: [a.exe]\n").search_page("")

    def test_remote_index_and_package(self):
        s = self.src(type="index", url="https://ej.test/i.json")
        f = s.search_page("").items[0].extra["formats"][0]
        self.assertEqual(f.url, "https://ej.test/libros/r.epub")
        self.assertGreater(s.download_format(f, self.tmp / "o.epub"), 1000)
        with zipfile.ZipFile(self.tmp / "p.zip", "w") as z:
            z.writestr("indice.json", json.dumps([{"title": "Con portada", "cover": "c.jpg", "url": "https://x.y"}]))
            z.writestr("c.jpg", b"JPG")
        s = self.src(type="index", path="p.zip")
        self.assertEqual(s.fetch_cover(s.search_page("").items[0]), b"JPG")

    def test_folder(self):
        S.make_zip(self.tmp / "c" / "Serie - Volumen 3.cbz", S.pages_bytes(1))
        w = self.src(type="folder", path="c").search_page("serie").items[0]
        self.assertEqual((w.extra["series"], w.extra["volume"], w.access), ("Serie", 3, ACCESS_OPEN))


class Registry(Base):
    def test_builtin(self):
        r = self.ctx.registry
        self.assertEqual(r.load_errors, [])
        self.assertEqual(len(r.all()), 25)
        for s in r.all():
            self.assertTrue(s.id and s.name and (s.homepage or s.id == "local") and s.languages and s.capabilities and s.version and s.description
                            and s.limitations, s.id)
        self.assertEqual(r.status("wikisource"), "needs_config")
        self.assertEqual({s.id for s in r.select(availability="loan")}, {"openlibrary", "ia_books"})
        catalog = {s.id for s in r.select(availability="catalog")}
        self.assertLessEqual({"standardebooks", "applebooks", "gcd", "telegram"}, catalog)
        self.assertFalse(any(r.get(x).has("download") for x in catalog))
        self.assertIn("peppercarrot", {s.id for s in r.select(content_type="comic", language="es")})

    def test_python_plugins_need_permission(self):
        from app.core import paths
        f = paths.USER_PLUGINS_DIR / "mio.py"
        code = ("from app.sources.base import *\nclass X(Source):\n    id='mio'; name='Mía'\n    def search_page(self,*a,**k): return "
                "SearchPage([])\n    def get_work(self,k): raise SourceEmpty('')\nSOURCE=X()\n")
        f.write_text(code, encoding="utf-8")
        try:
            r = self.ctx.registry
            r.reload_plugins(paths.USER_PLUGINS_DIR)
            self.assertIsNone(r.get("mio"))
            self.assertEqual(r.untrusted, [f])
            r.trust(f)
            r.reload_plugins(paths.USER_PLUGINS_DIR)
            self.assertEqual(r.get("mio").name, "Mía")
            f.write_text(code + "#cambio", encoding="utf-8")
            r.reload_plugins(paths.USER_PLUGINS_DIR)
            self.assertIsNone(r.get("mio"))                    # si el archivo cambia hay que autorizarlo de nuevo
        finally:
            f.unlink()

    def test_user_source_persists(self):
        self.ctx.source_state.save_user_source("u_x", "opds", validate({"id": "u_x", "name": "X", "type": "opds", "url": "https://a.b"}))
        from app.core import paths
        self.ctx.registry.reload_plugins(paths.USER_PLUGINS_DIR)
        self.assertEqual(self.ctx.registry.origins["u_x"], "usuario")

    def download(self, path, access=ACCESS_OPEN):
        from app.core.jobs import JobContext
        s = build_source({"id": "srv", "name": "S", "type": "opds", "url": "https://ej.test/"}, None, server(self.tmp))
        s.set_network(5, 0)
        self.ctx.registry.register(s, "usuario")
        w = s.search_page("").items[0]
        w.extra["access"] = access
        w.extra["formats"][0].url = f"https://ej.test/{path}"
        self.ctx.downloads.tasks = None
        did = self.ctx.downloads.enqueue(w, w.extra["formats"][0])
        try:
            self.ctx.downloads.run(did, JobContext())
        except Exception:                                      # noqa: BLE001 — se comprueba el estado registrado
            pass
        return self.ctx.downloads_repo.get(did)

    def test_download(self):
        d = self.download("l.epub")
        self.assertEqual((d["status"], d["error"]), ("done", None))
        w = self.ctx.works.get(d["work_id"])
        self.assertEqual((w.title, w.source_id, w.authors), ("Libro libre", "srv", "Ana Pérez"))
        self.assertTrue(w.files[0].managed and w.files[0].exists)

    def test_download_failures(self):
        for path, word in (("malo.epub", "EPUB"), ("nada.epub", "404")):
            d = self.download(path)
            self.assertEqual(d["status"], "failed")
            self.assertIn(word, d["error"])
        self.assertEqual(self.ctx.works.count(), 0)
        self.assertEqual([f for f in self.ctx.library_dir.rglob("*") if f.is_file()], [])
        with self.assertRaises(NotDownloadable):
            self.download("l.epub", ACCESS_BORROW)


class BrokenFeeds(Base):
    """Errores reales vistos en catálogos públicos."""

    def test_bare_ampersand_and_control_characters(self):
        from app.sources.opds import parse_xml
        r = parse_xml('<a><b href="x?a=1&b=2">Tom & Jerry\x03 &amp; &#241;</b></a>')
        self.assertEqual(r[0].text, "Tom & Jerry & ñ")
        self.assertEqual(r[0].get("href"), "x?a=1&b=2")

    def test_search_template_without_question_mark(self):
        from app.sources.opds import FeedSource
        s = FeedSource()
        s.search_template = "https://ejemplo.test/busqueda.atom&query={searchTerms}"
        self.assertEqual(s._search_url("año"), "https://ejemplo.test/busqueda.atom?query=a%C3%B1o")


if __name__ == "__main__":
    unittest.main()
