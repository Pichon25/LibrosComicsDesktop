"""Conector de Ebooks libres et gratuits (https://www.ebooksgratuits.com) mediante su catálogo OPDS público."""
from __future__ import annotations

from app.sources.base import CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL, CT_BOOK
from app.sources.opds import FeedSource


class EbooksGratuits(FeedSource):
    id = "ebooksgratuits"
    name = "Ebooks libres et gratuits"
    homepage = "https://www.ebooksgratuits.com"
    url = "https://www.ebooksgratuits.com/opds/index.php"
    start = "https://www.ebooksgratuits.com/opds/feed.php"
    languages = ("fr",)
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL)
    min_interval = 1.0
    description = "Clásicos en francés preparados y revisados por voluntarios."
    limitations = ("Sólo libros en francés.",)
    terms_note = "Catálogo OPDS público del sitio. Los archivos son gratuitos para uso no comercial."


SOURCE = EbooksGratuits()
