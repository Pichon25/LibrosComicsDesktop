"""Comunidades de lectura de Lemmy (red social federada de foros), por su API pública y sin cuenta.

Las publicaciones son conversaciones, no archivos: se muestran como «pendiente de verificar» y sus enlaces se comprueban
antes de decir nada de ellos.
"""
from __future__ import annotations

import re

from app.services.links import find_links
from app.sources.base import (ACCESS_PENDING, CAP_CATALOG, CAP_EXTERNAL, CT_BOOK, CT_COMIC, KIND_COMMUNITY, ConfigField, SearchPage, Source, SourceEmpty,
                              SourceWork)

DEFAULT = ["books@lemmy.ml", "books@lemmy.world", "comicbooks@lemmy.world", "freeebooks@sh.itjust.works", "fiction@literature.cafe",
           "nonfiction@literature.cafe", "horrorlit@lemmy.world", "libros@lemmy.world"]
TOPIC = re.compile(r"(?i)book|libro|liter|\blit\b|horrorlit|comic|c[oó]mic|manga|novel|ficti?on|ficci[oó]n|fantas|poe[mts]|read(ing|ers)|lectur|bibli|webtoon|manhwa")
COMIC = re.compile(r"(?i)comic|c[oó]mic|manga|manhwa|webtoon|bd\b")


def handle(actor: str) -> str:
    """https://lemmy.ml/c/books -> books@lemmy.ml"""
    m = re.match(r"https?://([^/]+)/(?:c|m)/([\w\-]+)", actor or "")
    return f"{m.group(2)}@{m.group(1)}".lower() if m else ""


class Lemmy(Source):
    id, name, kind = "lemmy", "Comunidades de Lemmy", KIND_COMMUNITY
    homepage = "https://lemmy.world/c/books"
    languages = ("en", "es", "fr", "de")
    content_types = (CT_BOOK, CT_COMIC)
    capabilities = (CAP_CATALOG, CAP_EXTERNAL)
    min_interval = 2.0
    probe = "dune"
    description = "Foros públicos de libros, cómics y fantasía. Encuentra recomendaciones y enlaces, y busca comunidades nuevas."
    access_method = "API pública de Lemmy, sin cuenta"
    limitations = ("Son opiniones y enlaces de usuarios: ningún enlace se da por autorizado.", "Casi todo está en inglés.")
    terms_note = "Sólo comunidades públicas. Se omite lo marcado como contenido para adultos."
    config_fields = (ConfigField("server", "Servidor", "text", "lemmy.world", help="Servidor de Lemmy al que se le pregunta."),
                     ConfigField("communities", "Comunidades que se incluyen siempre", "text", ", ".join(DEFAULT),
                                 help="Separadas por comas, como libros@lemmy.world. También aparecen otras si su nombre trata de lectura."))

    @property
    def api(self) -> str:
        host = re.sub(r"^https?://|/.*$", "", str(self.config.get("server") or "").strip()) or "lemmy.world"
        return f"https://{host}/api/v3"

    def followed(self) -> list[str]:
        return [c.strip().lower() for c in str(self.config.get("communities") or "").split(",") if "@" in c]

    def _work(self, p: dict) -> SourceWork:
        post, com = p["post"], p["community"]
        body, link = post.get("body") or "", post.get("url")
        links = list(dict.fromkeys(([link] if link else []) + find_links(body)))
        where = f"{com.get('title') or com['name']} ({handle(com['actor_id'])})"
        return SourceWork(self.id, str(post["id"]), post["name"], body[:3000] or None, None, cover=None, url=post["ap_id"],
                          extra={"access": ACCESS_PENDING, "community": where, "links": links[:20], "post": True, "year": None, "date": (post.get("published") or "")[:10],
                                 "content_type": CT_COMIC if COMIC.search(f"{com['name']} {com.get('title')}") else CT_BOOK,
                                 "comments": (p.get("counts") or {}).get("comments")})

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        if query.strip():
            d = self.http.get_json(f"{self.api}/search", {"q": query, "type_": "Posts", "listing_type": "All", "sort": "TopAll", "limit": 50, "page": page}, cache_ttl=600)
        else:
            d = self.http.get_json(f"{self.api}/post/list", {"community_name": (self.followed() or DEFAULT)[0], "sort": "Active", "limit": 30, "page": page}, cache_ttl=600)
        follow, got = set(self.followed()), d.get("posts") or []
        keep = [p for p in got if not p["post"].get("nsfw") and not p["community"].get("nsfw") and not p["post"].get("deleted") and not p["post"].get("removed")
                and (handle(p["community"]["actor_id"]) in follow or TOPIC.search(f"{p['community']['name']} {p['community'].get('title') or ''}"))]
        return SearchPage([self._work(p) for p in keep], page, len(got) >= 30)

    def get_work(self, key: str) -> SourceWork:
        d = self.http.get_json(f"{self.api}/post", {"id": key}, cache_ttl=600)
        if not d.get("post_view"):
            raise SourceEmpty("La publicación ya no existe.")
        return self._work(d["post_view"])

    def communities(self, query: str) -> list[dict]:
        """Comunidades públicas que tratan de ``query`` (para «Fuentes descubiertas»)."""
        d = self.http.get_json(f"{self.api}/search", {"q": query, "type_": "Communities", "listing_type": "All", "sort": "TopAll", "limit": 30}, cache_ttl=3600)
        out = []
        for c in d.get("communities") or []:
            x, n = c["community"], (c.get("counts") or {}).get("subscribers") or 0
            if not x.get("nsfw") and n >= 20 and TOPIC.search(f"{x['name']} {x.get('title') or ''}") and handle(x["actor_id"]):
                out.append({"id": handle(x["actor_id"]), "name": x.get("title") or x["name"], "url": x["actor_id"], "members": n,
                            "text": " ".join((x.get("description") or "").split())[:300]})
        return out


SOURCE = Lemmy()
