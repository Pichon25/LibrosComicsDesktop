"""Conector de Standard Ebooks (https://standardebooks.org).

Standard Ebooks no tiene una API de búsqueda pública: su catálogo OPDS/Atom completo está reservado a
los miembros del Patrons Circle (responde 401 sin credenciales) y Libros & Cómics Desktop no lo usa. Lo que sí es público
es su catálogo web, que se sirve como XHTML con marcado semántico (RDFa de schema.org). Este conector:

* Busca con el buscador del propio catálogo (``/ebooks?query=…``) y lee los resultados del marcado
  ``typeof="schema:Book"`` (título, autor, portada, enlace).
* Lee la ficha de cada libro (descripción, idioma, fecha, materias).
* No descarga: desde 2026 el sitio pide una verificación humana antes de cada archivo. No se intenta superar; la
  aplicación abre la página oficial en el navegador y el archivo descargado se importa a mano.
* Todos los libros son de dominio público en EE. UU. y están en inglés.
"""
from __future__ import annotations

import html
import logging
import re

from app.sources.base import (ACCESS_EXTERNAL, CAP_CATALOG, CAP_EXTERNAL, CAP_VIEW_ONLINE, CT_BOOK, SearchPage, Source,
                              SourceEmpty, SourceWork)

log = logging.getLogger(__name__)

BASE = "https://standardebooks.org"
PAGE_SIZE = 24

_LI = re.compile(r'<li typeof="schema:Book" about="([^"]+)">(.*?)</li>', re.S)
_NAME = re.compile(r'property="schema:name">([^<]*)<')
_IMG = re.compile(r'<img src="([^"]+)"[^>]*property="schema:image"')


def _text(fragment: str) -> str:
    t = re.sub(r"</p>\s*<p[^>]*>", "\n\n", fragment)
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"[ \t\r]+", " ", html.unescape(t)).strip()


def _abs(url: str) -> str:
    return url if url.startswith("http") else BASE + url


class StandardEbooksSource(Source):
    id = "standardebooks"
    name = "Standard Ebooks"
    languages = ("en",)
    description = ("Ediciones cuidadas de clásicos de dominio público (en inglés). La descarga se hace en su web.")
    homepage = BASE
    version = "1.1"
    min_interval = 1.0
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_VIEW_ONLINE, CAP_EXTERNAL)
    access_method = "Catálogo HTML público (el OPDS es sólo para socios de pago y no se usa)"
    limitations = ("Sólo libros en inglés.",
                   "La web pide una verificación humana para descargar: hay que hacerlo desde el navegador e importar "
                   "después el archivo.",
                   "Su catálogo OPDS exige suscripción; se usa el catálogo web público.")
    terms_note = ("Se usa el catálogo web público (su OPDS completo es sólo para miembros y no se usa). ")

    def __init__(self, transport=None):
        super().__init__(transport)

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        filters = filters or {}
        langs = filters.get("languages")
        if langs and "en" not in langs:
            # Todo el catálogo está en inglés: un filtro de otro idioma no tiene resultados reales.
            return SearchPage([], page, False, 0)
        params = {"per-page": PAGE_SIZE, "page": max(1, page)}
        if query.strip():
            params["query"] = query.strip()
        else:
            params["sort"] = "newest"
        text = self.http.get_text(f"{BASE}/ebooks", params=params, cache_ttl=600)
        items = []
        for about, body in _LI.findall(text):
            names = _NAME.findall(body)
            if not names:
                continue
            img = _IMG.search(body)
            items.append(SourceWork(
                source_id=self.id, key=about, title=html.unescape(names[0]).strip(),
                author=", ".join(html.unescape(n).strip() for n in names[1:]) or None, language="en",
                cover=_abs(img.group(1)) if img else None, url=_abs(about),
                extra={"access": ACCESS_EXTERNAL, "languages": ["en"]}))
        nxt = re.search(r'<a[^>]*rel="next"|<a href="[^"]+"[^>]*>Next</a>', text)
        total = re.search(r"of ([\d,]+) ebooks", text)
        return SearchPage(items, page, bool(nxt), int(total.group(1).replace(",", "")) if total else None)

    def get_work(self, key: str) -> SourceWork:
        if not key.startswith("/ebooks/"):
            raise SourceEmpty("Identificador de Standard Ebooks no válido.")
        text = self.http.get_text(_abs(key), cache_ttl=3600)
        title = re.search(r'<h1 property="schema:name">(.*?)</h1>', text, re.S)
        hg = re.search(r"<hgroup>(.*?)</hgroup>", text, re.S)
        authors = re.findall(r'property="schema:author"[^>]*>\s*<span property="schema:name">([^<]+)</span>',
                             hg.group(1) if hg else "")
        desc = re.search(r'<div property="schema:description">(.*?)</div>', text, re.S)
        lang = re.search(r'property="schema:inLanguage" content="([^"]+)"', text)
        date = re.search(r'property="schema:datePublished" content="([^"]+)"', text)
        tags = re.search(r'<ul class="tags">(.*?)</ul>', text, re.S)
        slug = key.strip("/").split("/", 1)[-1].replace("/", "_")
        cover = re.search(r'<img src="(/images/covers/' + re.escape(slug) + r'/[^"]+/cover\.jpg)"', text) or \
            re.search(r'<meta property="og:image" content="([^"]+)"', text)
        m = SourceWork(
            source_id=self.id, key=key, title=_text(title.group(1)) if title else key.split("/")[-1],
            author=", ".join(dict.fromkeys(html.unescape(a) for a in authors)) or None,
            description=_text(desc.group(1)) if desc else None,
            language=(lang.group(1).split("-")[0] if lang else "en"),
            cover=_abs(cover.group(1)) if cover else None, url=_abs(key), status="completed",
            genres=[_text(t) for t in re.findall(r"<a[^>]*>(.*?)</a>", tags.group(1))] if tags else [],
            extra={"access": ACCESS_EXTERNAL, "languages": [lang.group(1) if lang else "en"],
                   "year": date.group(1)[:4] if date else None, "publisher": "Standard Ebooks"})
        return m


SOURCE = StandardEbooksSource()
