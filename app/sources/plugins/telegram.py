"""Canales públicos de Telegram, por la vista previa web que Telegram publica sin cuenta (https://t.me/s/<canal>).

Telegram no ofrece ningún buscador público de canales, y esta aplicación no inicia sesión ni entra en grupos: sólo busca
en los canales que tú añadas. No viene ninguno de serie: al investigarlo, los que llevaban nombre de bibliotecas y
editoriales estaban vacíos o eran ajenos a ellas, y no se recomienda lo que no se ha podido verificar.
"""
from __future__ import annotations

import html
import re

from app.services.links import find_links
from app.sources.base import (ACCESS_PENDING, CAP_CATALOG, CAP_CONFIG, CAP_EXTERNAL, CT_BOOK, CT_COMIC, KIND_TELEGRAM, ConfigField, SearchPage, Source, SourceEmpty,
                              SourceError, SourceWork)
from app.sources.opds import strip_html
from app.sources.robots import ROBOTS

NAME = re.compile(r"(?i)^(?:https?://)?(?:t\.me|telegram\.me)/(?:s/)?([a-z]\w{3,31})/?(?:\?.*)?$|^@?([a-z]\w{3,31})$")
BLOCK = re.compile(r'<div class="tgme_widget_message_wrap.*?(?=<div class="tgme_widget_message_wrap|</section>)', re.S)


def channel_name(text: str) -> str | None:
    m = NAME.match((text or "").strip())
    return (m.group(1) or m.group(2)) if m else None


class Telegram(Source):
    id, name, kind = "telegram", "Canales de Telegram", KIND_TELEGRAM
    homepage = "https://telegram.org/faq_channels/es"
    languages = ("es", "en")
    content_types = (CT_BOOK, CT_COMIC)
    capabilities = (CAP_CATALOG, CAP_EXTERNAL, CAP_CONFIG)
    min_interval = 2.0
    description = "Busca publicaciones en los canales públicos de Telegram que tú elijas, sin cuenta."
    access_method = "Vista previa web pública de Telegram (t.me/s/…)"
    limitations = ("No viene ningún canal de serie: añade los que conozcas y sean de confianza.",
                   "Los grupos, los canales privados y los que ocultan la vista previa no se pueden consultar.",
                   "Los archivos publicados en Telegram nunca se descargan desde aquí.")
    terms_note = "Sólo lo que Telegram muestra a cualquiera en su web. No se inicia sesión ni se entra en grupos."
    config_fields = (ConfigField("channels", "Canales públicos", "text", "", required=True, help="Separados por comas: @canal o t.me/canal."),)
    robots = ROBOTS

    def channels(self) -> list[str]:
        return list(dict.fromkeys(n for n in map(channel_name, str(self.config.get("channels") or "").split(",")) if n))

    def _page(self, channel: str, params: dict) -> str:
        url = f"https://t.me/s/{channel}"
        self.robots.require(url)
        resp = self.http.request("GET", url, params=params)
        if "/s/" not in str(resp.url):
            raise SourceEmpty(f"@{channel} no existe, es un grupo o no permite la vista previa pública.")
        return resp.text

    def _parse(self, channel: str, text: str) -> list[SourceWork]:
        title = html.unescape((re.search(r'og:title" content="([^"]*)', text) or [0, channel])[1])
        out = []
        for b in BLOCK.findall(text):
            post = re.search(r'data-post="[^"/]+/(\d+)"', b)
            body = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', b, re.S)
            doc = re.search(r'tgme_widget_message_document_title[^>]*>(.*?)</div>', b, re.S)
            plain = strip_html(re.sub(r"<br\s*/?>", "\n", body.group(1))) if body else ""
            name = strip_html(doc.group(1)) if doc else ""
            if not post or not (plain or name) or "service_message" in b:
                continue
            links = [u for u in dict.fromkeys(find_links(" ".join(re.findall(r'href="(https?://[^"]+)"', body.group(1) if body else ""))) + find_links(plain or ""))
                     if not re.match(rf"https?://t\.me/{channel}\b", u, re.I)]
            head = name or next((l.strip() for l in (plain or "").splitlines() if l.strip()), "Publicación")
            photo = re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)", b)
            when = re.search(r'datetime="(\d{4}-\d\d-\d\d)', b)
            out.append(SourceWork(self.id, f"{channel}/{post.group(1)}", head[:160], plain or None, cover=photo.group(1) if photo else None,
                                  url=f"https://t.me/{channel}/{post.group(1)}",
                                  extra={"access": ACCESS_PENDING, "community": f"{title} (@{channel})", "links": links[:20], "post": True, "attachment": name or None,
                                         "date": when.group(1) if when else None,
                                         "content_type": CT_COMIC if re.search(r"(?i)c[oó]mic|manga|\.cb[rz7]\b", f"{head} {title}") else CT_BOOK}))
        return out[::-1]                                              # las más recientes, primero

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        if page > 1:
            return SearchPage([], page)
        items, errors, chans = [], [], self.channels()
        if not chans:
            raise SourceError("Ningún nombre de canal es válido. Escríbelos como @canal.")
        for c in chans[:20]:
            try:
                items += self._parse(c, self._page(c, {"q": query} if query.strip() else {}))
            except SourceError as exc:
                errors.append(str(exc))
        if errors and len(errors) == len(chans[:20]):
            raise SourceError(" ".join(errors[:3]))
        return SearchPage(items, 1, False, len(items))

    def get_work(self, key: str) -> SourceWork:
        channel, _, num = key.partition("/")
        if channel_name(channel) is None or not num.isdigit():
            raise SourceEmpty("Publicación no válida.")
        w = next((w for w in self._parse(channel, self._page(channel, {"before": int(num) + 1})) if w.key == key), None)
        if w is None:
            raise SourceEmpty("La publicación ya no existe.")
        return w


SOURCE = Telegram()
