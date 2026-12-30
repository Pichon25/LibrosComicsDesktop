"""Foros de lectura por el canal RSS o Atom que publican ellos mismos.

Sus buscadores están vedados a los programas (robots.txt), así que sólo se miran los mensajes recientes de su canal.
"""
from __future__ import annotations

import re

from app.services.links import domain, find_links
from app.sources.base import ACCESS_PENDING, CAP_CATALOG, CAP_EXTERNAL, CT_BOOK, KIND_COMMUNITY, SearchPage
from app.sources.opds import FeedSource
from app.sources.query import words
from app.sources.robots import ROBOTS


class ForumFeed(FeedSource):
    kind = KIND_COMMUNITY
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_EXTERNAL)
    has_covers = False
    keep_raw = True
    min_interval = 5.0
    access_method = "Canal RSS o Atom público del foro"
    terms_note = "Se lee el canal que publica el foro, respetando su robots.txt. No se entra con cuenta ni se lee nada privado."
    robots = ROBOTS

    def _finish(self, w, links):
        own = domain(self.homepage)
        w.extra.update(access=ACCESS_PENDING, formats=[], post=True, content_type=CT_BOOK, community=self.name, languages=list(self.languages),
                       links=[u for u in find_links(f"{w.description or ''} {w.extra.pop('raw', '')}") if domain(u) != own][:20])
        w.title = re.sub(r"\s*•\s*(?:Re:\s*)?", " · ", w.title)
        w.language = self.languages[0]
        w.cover = None
        return w

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        if page > 1:
            return SearchPage([], page)
        self.robots.require(self.url)
        items = self._feed(self.url).works
        want = set(words(query)) if query.strip() else set()
        items = [w for w in items if want <= set(words(f"{w.title} {w.description or ''}"))]
        return SearchPage(items, 1, False, len(items))


class AbreteLibro(ForumFeed):
    id, name = "abretelibro", "Foro ¡¡Ábrete libro!!"
    homepage = "https://www.abretelibro.com/foro/"
    url = "https://www.abretelibro.com/foro/app.php/feed"
    languages = ("es",)
    description = "Uno de los foros de literatura en español más veteranos: opiniones, autores y recomendaciones."
    limitations = ("Sólo los últimos mensajes: su buscador no admite programas.", "Es un lugar para conversar, no para descargar.")


class MobileRead(ForumFeed):
    id, name = "mobileread", "MobileRead Forums"
    homepage = "https://www.mobileread.com/forums/"
    url = "https://www.mobileread.com/forums/external.php?type=RSS2"
    languages = ("en",)
    description = "Foro internacional de libros electrónicos, con ediciones de clásicos de dominio público hechas por sus usuarios."
    limitations = ("Sólo los últimos mensajes.", "Sus libros se descargan en el foro: cada país tiene sus plazos de derechos de autor.")


SOURCES = [AbreteLibro(), MobileRead()]
