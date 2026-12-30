"""Conector de textos.info, biblioteca digital abierta en español (https://www.textos.info).

Usa el catálogo OPDS que el propio sitio publica para programas de lectura. Su robots.txt pide 5 segundos entre
peticiones de los rastreadores; aquí cada petición responde a una acción del usuario y se espacian 2 segundos.
"""
from __future__ import annotations

from app.sources.base import CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL, CT_BOOK
from app.sources.opds import FeedSource


class TextosInfo(FeedSource):
    id = "textosinfo"
    name = "textos.info"
    homepage = "https://www.textos.info"
    url = "https://www.textos.info/catalogo.atom"
    start = "https://www.textos.info/populares.atom"
    languages = ("es",)
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL)
    min_interval = 2.0
    description = "Biblioteca abierta de textos en español: clásicos, cuentos, novela, ensayo y teatro, en EPUB y PDF."
    limitations = ("Mezcla obras de dominio público con otras publicadas con permiso de su autor; la licencia de cada una "
                   "figura en su página.",)
    terms_note = "Catálogo OPDS público del propio sitio. Se descarga un archivo por petición del usuario."


SOURCE = TextosInfo()
