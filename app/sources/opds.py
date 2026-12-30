"""Catálogos OPDS 1.x (Atom), OPDS 2.0 (JSON) y canales RSS/Atom.

``FeedSource`` sirve tanto para conectores incluidos (subclases con la URL fija) como para los catálogos que añade
el usuario. Sólo se ofrecen como descarga los enlaces que el catálogo declara de adquisición abierta; los de
préstamo, compra o suscripción se muestran como tales, con un enlace a su web.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from collections import OrderedDict
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from app.utils.naming import person_name
from app.sources.base import (ACCESS_BORROW, ACCESS_EXTERNAL, ACCESS_NONE, ACCESS_OPEN, ACCESS_PUBLIC, CT_BOOK, CT_COMIC,
                              BookFormat, SearchPage, Source, SourceEmpty, SourceError, SourceWork)

ATOM = "{http://www.w3.org/2005/Atom}"
ACQ = "http://opds-spec.org/acquisition"
MIMES = {"application/epub+zip": (".epub", "EPUB"), "application/kepub+zip": (".kepub.epub", "KEPUB (Kobo)"),
         "application/pdf": (".pdf", "PDF"), "text/plain": (".txt", "Texto"),
         "application/vnd.comicbook+zip": (".cbz", "CBZ"), "application/x-cbz": (".cbz", "CBZ"),
         "application/vnd.comicbook-rar": (".cbr", "CBR"), "application/x-cbr": (".cbr", "CBR"),
         "application/x-cb7": (".cb7", "CB7")}
EXT_LABEL = {e: n for e, n in MIMES.values()}
RANK = [".kepub.epub", ".epub", ".cbz", ".cbr", ".cb7", ".pdf", ".txt"]
COMIC_EXT = (".cbz", ".cbr", ".cb7")


def file_type(url: str, mime: str = "") -> tuple[str, str] | None:
    """(extensión, etiqueta) si es un formato que la aplicación sabe importar."""
    hit = MIMES.get(mime.split(";")[0].strip().lower())
    if hit:
        return hit
    path = urllib.parse.urlsplit(url).path.lower()
    return next(((e, n) for e, n in EXT_LABEL.items() if path.endswith(e)), None)


def web_url(url: str | None) -> str | None:
    return url if url and url.lower().startswith(("http://", "https://")) else None


def strip_html(s: str | None) -> str | None:
    if not s:
        return None
    s = re.sub(r"(?i)<br\s*/?>|</p>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", s)).strip() or None


_BAD_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
_BARE_AMP = re.compile(r"&(?!#\d+;|#x[0-9a-fA-F]+;|[A-Za-z]\w*;)")


def parse_xml(text: str) -> ET.Element:
    if "<!ENTITY" in text[:20_000]:
        raise SourceError("El catálogo contiene entidades XML no permitidas.")
    # El texto ya está descodificado: la codificación que declara el XML dejaría de ser cierta
    text = re.sub(r"^<\?xml[^>]*\?>", "", _BAD_CHARS.sub("", text.strip().lstrip("\ufeff")))
    # Muchos canales declaran ISO-8859-1 y usan rayas y comillas de Windows
    text = re.sub("[\x80-\x9f]", lambda m: m.group().encode("latin-1").decode("cp1252", "ignore"), text)
    try:
        try:
            return ET.fromstring(text.encode("utf-8"))
        except ET.ParseError:                            # «&» sin escapar, frecuente en títulos y direcciones
            return ET.fromstring(_BARE_AMP.sub("&amp;", text).encode("utf-8"))
    except ET.ParseError as exc:
        raise SourceError(f"El catálogo no es un XML válido: {exc}") from exc


@dataclass
class Feed:
    works: list[SourceWork] = field(default_factory=list)
    next: str | None = None
    search: str | None = None            # descriptor OpenSearch o plantilla
    lists: list[str] = field(default_factory=list)       # subcatálogos, primero los que contienen obras
    total: int | None = None


class FeedSource(Source):
    """Fuente basada en un catálogo OPDS o un canal RSS/Atom."""
    url: str = ""                        # catálogo raíz
    start: str = ""                      # lista que se muestra sin texto de búsqueda (opcional)
    search_template: str = ""            # plantilla con {searchTerms}; si falta, se lee del catálogo
    public_domain: bool = False          # todas las obras son de dominio público
    access_method = "Catálogo OPDS"
    keep_raw = False                     # conserva el HTML de cada entrada en extra["raw"] (para sacar sus enlaces)

    def __init__(self, transport=None):
        super().__init__(transport)
        self._works: OrderedDict[str, SourceWork] = OrderedDict()
        self._next: dict[tuple[str, int], str] = {}
        self._template: str | None = None

    # ------------------------------------------------------------------ lectura
    def _feed(self, url: str) -> Feed:
        text = self.http.get_text(url, cache_ttl=600)
        feed = self._json(text, url) if text.lstrip()[:1] == "{" else self._xml(text, url)
        for w in feed.works:
            self._works[w.key] = w
            self._works.move_to_end(w.key)
        while len(self._works) > 2000:
            self._works.popitem(last=False)
        return feed

    def _finish(self, w: SourceWork, links: list[tuple[str, str, str, str, int | None]]) -> SourceWork:
        """Decide disponibilidad y formatos. ``links``: (rel, url, mime, título, tamaño)."""
        formats, loan, external = [], False, False
        for rel, url, mime, title, size in links:
            if not web_url(url):
                continue
            if rel.endswith("/borrow"):
                loan = True
            elif rel.endswith(("/buy", "/subscribe")):
                external = True
            elif rel.endswith("/sample") or rel.endswith("/preview"):
                continue
            else:
                t = file_type(url, mime)
                if t and all(f.url != url for f in formats):
                    formats.append(BookFormat(f"{t[0]}:{len(formats)}", title or t[1], url, t[0], mime, size))
        formats.sort(key=lambda f: RANK.index(f.ext))
        if formats:
            formats[0].recommended = True
        w.extra["formats"] = formats
        w.extra["access"] = ((ACCESS_PUBLIC if self.public_domain else ACCESS_OPEN) if formats else ACCESS_BORROW if loan
                             else ACCESS_EXTERNAL if external or w.url else ACCESS_NONE)
        comic = any(f.ext in COMIC_EXT for f in formats) or self.content_types == (CT_COMIC,)
        w.extra["content_type"] = CT_COMIC if comic else CT_BOOK
        langs = [w.language] if w.language else list(self.languages) if len(self.languages) == 1 else []
        w.language = w.language or (langs[0] if langs else None)
        w.extra["languages"] = langs
        return w

    def _xml(self, text: str, base: str) -> Feed:
        root = parse_xml(text)
        if root.tag.split("}")[-1].lower() in ("rss", "rdf"):
            return self._rss(root, base)
        if root.tag == ATOM + "entry":
            wrap = ET.Element(ATOM + "feed")
            wrap.append(root)
            root = wrap
        if root.tag != ATOM + "feed":
            raise SourceError("La dirección no corresponde a un catálogo OPDS ni a un canal RSS/Atom.")
        out = Feed()
        for l in root.findall(ATOM + "link"):
            rel, href, typ = l.get("rel", ""), urllib.parse.urljoin(base, l.get("href", "")), l.get("type", "")
            if rel == "next":
                out.next = href
            elif rel == "search":
                out.search = href
            elif "opds-spec.org/sort" in rel:
                out.lists.insert(0, href)
        n = next((e.text for e in root if e.tag.endswith("}totalResults")), None)
        out.total = int(n) if n and n.strip().isdigit() else None
        for e in root.findall(ATOM + "entry"):
            links, cover, thumb, page, nav, self_link, rights = [], None, None, None, None, None, None
            for l in e.findall(ATOM + "link"):
                rel, typ = l.get("rel", "alternate"), l.get("type", "")
                href = urllib.parse.urljoin(base, l.get("href", ""))
                if rel.startswith(ACQ) or rel == "enclosure":
                    size = l.get("length", "")
                    rights = rights or l.get("{http://purl.org/dc/terms/}rights")
                    links.append((rel, href, typ, l.get("title", ""), int(size) if size.isdigit() else None))
                elif rel.endswith("image/thumbnail") or rel == "x-stanza-cover-image-thumbnail":
                    thumb = href
                elif rel.endswith("opds-spec.org/image") or rel == "http://opds-spec.org/cover":
                    cover = href
                elif "type=entry" in typ:
                    self_link = href
                elif "application/atom+xml" in typ or rel == "subsection":
                    nav = href
                elif typ.startswith("text/html") and rel in ("alternate", "related", ""):
                    page = page or href
                elif rel == "alternate" and not typ:
                    page = page or href
            if not links and nav:
                out.lists.append(nav)
                continue
            title = "".join(e.find(ATOM + "title").itertext()).strip() if e.find(ATOM + "title") is not None else ""
            if not title:
                continue

            def dc(name):
                return next(((x.text or "").strip() for x in e if x.tag.split("}")[-1] == name and x.text), None)

            body = e.find(ATOM + "summary")
            content = e.find(ATOM + "content")
            desc = "".join((content if content is not None and len("".join(content.itertext())) >
                            len("".join(body.itertext()) if body is not None else "") else body).itertext()) \
                if body is not None or content is not None else None
            ident = (e.findtext(ATOM + "id") or title).strip()
            authors = [a.findtext(ATOM + "name", "").strip() for a in e.findall(ATOM + "author")]
            date = dc("issued") or dc("date")
            w = SourceWork(self.id, self_link if self_link and not links else f"{base}#{ident}", title, strip_html(desc),
                           ", ".join(person_name(a) for a in authors if a) or None, None,
                           [c.get("label") or c.get("term", "") for c in e.findall(ATOM + "category")][:8],
                           (dc("language") or "").split("-")[0].lower() or None, web_url(cover) or web_url(thumb),
                           url=web_url(page),
                           extra={"year": date[:4] if date and date[:4].isdigit() else None, "publisher": dc("publisher")})
            isbn = next((i for i in ((x.text or "").strip() for x in e if x.tag.split("}")[-1] == "identifier") if i.lower().startswith("urn:isbn:")), None)
            w.extra |= {k: v for k, v in (("license", rights or dc("rights")), ("isbn", isbn[9:] if isbn else None)) if v}
            if self.keep_raw:
                w.extra["raw"] = desc or ""
            out.works.append(self._finish(w, links))
        return out

    def _rss(self, root: ET.Element, base: str) -> Feed:
        out = Feed()
        for it in (e for e in root.iter() if e.tag.split("}")[-1] == "item"):
            v: dict[str, str] = {}
            links, cover = [], None
            for c in it:
                name = c.tag.split("}")[-1]
                if name in ("enclosure", "content") and c.get("url"):
                    href = urllib.parse.urljoin(base, c.get("url"))
                    if c.get("type", "").startswith("image/"):
                        cover = cover or href
                    else:
                        size = c.get("length") or c.get("fileSize") or ""
                        links.append(("enclosure", href, c.get("type", ""), "", int(size) if size.isdigit() else None))
                elif name in ("thumbnail", "image") and c.get("url"):
                    cover = urllib.parse.urljoin(base, c.get("url"))
                elif c.text:
                    v.setdefault(name, c.text.strip())
            if not v.get("title"):
                continue
            link = web_url(v.get("link"))
            if link and file_type(link) and not links:
                links.append(("enclosure", link, "", "", None))
            w = SourceWork(self.id, f"{base}#{v.get('guid') or link or v['title']}", html.unescape(v["title"]),
                           strip_html(v.get("description")), v.get("creator") or None, cover=web_url(cover), url=link)
            if self.keep_raw:
                w.extra["raw"] = f"{v.get('description', '')} {v.get('encoded', '')}"
            out.works.append(self._finish(w, links))
        return out

    def _json(self, text: str, base: str) -> Feed:
        """OPDS 2.0."""
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise SourceError(f"El catálogo no es un JSON válido: {exc}") from exc
        out = Feed()

        def rels(l: dict) -> list[str]:
            r = l.get("rel") or []
            return [r] if isinstance(r, str) else [str(x) for x in r]

        def name(v) -> str | None:
            v = v[0] if isinstance(v, list) and v else v
            v = v.get("name") if isinstance(v, dict) else v
            v = next(iter(v.values()), None) if isinstance(v, dict) else v
            return v if isinstance(v, str) else None

        for l in data.get("links") or []:
            href = urllib.parse.urljoin(base, l.get("href", ""))
            if "next" in rels(l):
                out.next = href
            elif "search" in rels(l):
                out.search = re.sub(r"\{\?([^}]*)\}", lambda m: "?" + "&".join(
                    f"{k}={{searchTerms}}" for k in m.group(1).split(",") if k in ("query", "q")), l.get("href", ""))
                out.search = urllib.parse.urljoin(base, out.search)
        pubs = list(data.get("publications") or [])
        for g in data.get("groups") or []:
            pubs += g.get("publications") or []
            out.lists += [urllib.parse.urljoin(base, l["href"]) for l in g.get("links") or [] if l.get("href")]
        out.lists += [urllib.parse.urljoin(base, l["href"]) for l in data.get("navigation") or [] if l.get("href")]
        for p in pubs:
            md = p.get("metadata") or {}
            title = name(md.get("title"))
            if not title:
                continue
            links, key, page = [], None, None
            for l in p.get("links") or []:
                href = urllib.parse.urljoin(base, l.get("href", ""))
                rel = next((r for r in rels(l) if r.startswith(ACQ)), None)
                if rel:
                    links.append((rel, href, l.get("type", ""), "", None))
                elif "self" in rels(l):
                    key = href
                elif (l.get("type") or "").startswith("text/html"):
                    page = href
            imgs = [i for i in p.get("images") or [] if i.get("href")]
            subj = md.get("subject") or []
            w = SourceWork(self.id, f"{base}#{md.get('identifier') or key or title}", title,
                           strip_html(name(md.get("description"))), name(md.get("author")),
                           genres=[s for s in (name(x) for x in (subj if isinstance(subj, list) else [subj])) if s][:8],
                           language=(name(md.get("language")) or "").split("-")[0] or None,
                           cover=web_url(urllib.parse.urljoin(base, imgs[0]["href"])) if imgs else None, url=web_url(page),
                           extra={"year": str(md.get("published") or "")[:4] or None, "publisher": name(md.get("publisher"))})
            out.works.append(self._finish(w, links))
        return out

    # ------------------------------------------------------------------ búsqueda
    def _first_list(self) -> Feed:
        """Primera lista con obras a partir del catálogo raíz."""
        feed = self._feed(self.start or self.url)
        for depth in range(3):
            if feed.works or not feed.lists:
                break
            feed = self._feed(feed.lists[0])
        return feed

    def _search_url(self, query: str) -> str | None:
        if self._template is None:
            tpl = self.search_template
            if not tpl:
                link = self._feed(self.url).search
                if link and "{searchTerms}" not in link:
                    root = parse_xml(self.http.get_text(link, cache_ttl=86400))
                    urls = [u for u in root.iter() if u.tag.split("}")[-1] == "Url"]
                    best = next((u for u in urls if "atom" in u.get("type", "")), None)
                    link = urllib.parse.urljoin(link, best.get("template", "")) if best is not None else None
                tpl = link or ""
            if "?" not in tpl:                           # plantillas mal escritas: «busqueda.atom&query={searchTerms}»
                tpl = tpl.replace("&", "?", 1)
            self._template = tpl
        if not self._template:
            return None
        url = self._template.replace("{searchTerms}", urllib.parse.quote(query))
        url = url.replace("{startPage?}", "1").replace("{startPage}", "1")
        return re.sub(r"\{[^}]*\}", "", url)

    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        q = query.strip()
        langs = set((filters or {}).get("languages") or [])
        if langs and self.languages and not langs & set(self.languages):
            return SearchPage([], page, False, 0)
        local = False
        if page > 1:
            url = self._next.get((q, page))
            if not url:
                return SearchPage([], page)
            feed = self._feed(url)
        elif q:
            url = self._search_url(q)
            feed, local = (self._feed(url), False) if url else (self._first_list(), True)
        else:
            feed = self._first_list()
        if feed.next:
            self._next[(q, page + 1)] = feed.next
        items = feed.works
        if local:            # el catálogo no tiene buscador: se filtra la lista que ofrece
            items = [w for w in items if all(t in f"{w.title} {w.author or ''}".casefold() for t in q.casefold().split())]
        if (filters or {}).get("field") == "author" and q:
            items = [w for w in items if any(t in (w.author or "").casefold() for t in q.casefold().split())]
        if langs:
            items = [w for w in items if not w.language or w.language in langs]
        return SearchPage(items, page, bool(feed.next), None if local or langs else feed.total)

    def get_work(self, key: str) -> SourceWork:
        w = self._works.get(key)
        if w is not None and w.extra.get("formats"):
            return w
        url, _, ident = key.partition("#")
        if not web_url(url):
            raise SourceEmpty("Identificador de obra no válido.")
        feed = self._feed(url)
        found = next((x for x in feed.works if x.key == key), feed.works[0] if not ident and feed.works else w)
        if found is None:
            raise SourceEmpty("La obra ya no aparece en el catálogo.")
        found.key = key
        self._works[key] = found
        return found
