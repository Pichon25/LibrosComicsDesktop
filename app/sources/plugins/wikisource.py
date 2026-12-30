"""Conector de Wikisource mediante la API oficial de MediaWiki (https://www.mediawiki.org/wiki/API:Main_page).

Wikisource es una biblioteca libre de textos de dominio público o con licencias libres (CC BY-SA), con
ediciones en muchos idiomas. Cada idioma es un wiki distinto (``es.wikisource.org``, ``en.…``). Libros & Cómics Desktop:

* Busca obras con ``list=search`` (espacio de nombres principal) y agrupa los resultados por obra raíz.
* Obtiene la estructura con ``list=allpages`` (subpáginas) y el orden de lectura analizando el índice de la
  obra (``action=parse``). Los tomos o partes con subpáginas propias se convierten en volúmenes.
* Descarga el texto de cada capítulo con ``action=parse``, lo convierte a XHTML saneado y compone un EPUB. No se
  usa WS Export porque su robots.txt excluye a los programas.
* Respeta las normas de la API: User-Agent identificable, peticiones en serie con espaciado (maxlag) y caché.
  La política de User-Agent de Wikimedia (https://meta.wikimedia.org/wiki/User-Agent_policy) exige incluir un
  contacto (correo o web) y bloquea con 403 a los clientes sin él. Libros & Cómics Desktop no inventa uno: el usuario lo
  indica en la configuración de la fuente y, mientras tanto, la fuente queda «Pendiente de configuración».

Limitaciones reales: hay obras de una sola página (un capítulo) y páginas de desambiguación que sólo
enumeran ediciones; algunas obras enlazan sus capítulos mediante plantillas y su orden se reconstruye por
numeración.
"""
from __future__ import annotations

import logging
import re
import urllib.parse
from pathlib import Path

import httpx

from app.exporters.epub import EpubChapter, EpubMeta, build_epub
from app.sources.base import (ACCESS_PUBLIC, CAP_AUTHOR_SEARCH, CAP_CATALOG, CAP_CONFIG, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN,
                              CAP_VIEW_ONLINE, CT_BOOK, BookFormat, ConfigField, SearchPage, Source,
                              SourceConfigError, SourceEmpty, SourceError, SourceWork)
from app.sources.http import USER_AGENT
from app.utils.text import natural_key
from app.utils.xhtml import sanitize

log = logging.getLogger(__name__)

PAGE_SIZE = 20
LANGS = [("es", "Español"), ("en", "Inglés"), ("fr", "Francés"), ("it", "Italiano"), ("pt", "Portugués"),
         ("ca", "Catalán"), ("de", "Alemán")]
AUTHOR_NS = r"(?:Autor|Author|Auteur|Autore|Autora)"
SKIP_CLASSES = {"noprint", "ws-noexport", "mw-cite-backlink", "mw-editsection", "ws-pagenum", "pagenum",
                "mw-empty-elt", "navbox", "metadata", "reference-accessibility", "mw-heading-anchor", "toc"}
MAX_CHAPTERS = 400


class WikisourceSource(Source):
    id = "wikisource"
    name = "Wikisource"
    version = "1.0"
    languages = tuple(code for code, _n in LANGS)
    content_types = (CT_BOOK,)
    capabilities = (CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_VIEW_ONLINE, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_CONFIG)
    description = ("Biblioteca libre de Wikimedia: literatura clásica, novelas por capítulos, teatro y poesía de "
                   "dominio público o con licencia libre, en muchos idiomas.")
    homepage = "https://wikisource.org"
    access_method = "API oficial de MediaWiki (action=query / action=parse)"
    terms_note = ("Textos de dominio público o con licencia CC BY-SA. Peticiones en serie con User-Agent "
                  "identificable, como pide la política de uso de la API de Wikimedia.")
    limitations = ("Wikimedia exige un contacto (correo o web) en la identificación de la aplicación: hay que "
                   "indicarlo en la configuración de la fuente.",
                   "Cada idioma es una biblioteca distinta: elige el idioma antes de buscar.",
                   "Algunas obras son de una sola página o páginas de desambiguación que sólo enumeran ediciones.",
                   "El orden de los capítulos se toma del índice de la obra; si el índice usa plantillas se "
                   "reconstruye por numeración.")
    config_fields = (
        ConfigField("contact", "Contacto para Wikimedia (correo o web)", "text", "", [],
                    "Wikimedia exige que las aplicaciones incluyan un contacto en su identificación (User-Agent). "
                    "Sólo se envía a los servidores de Wikimedia.", required=True),
        ConfigField("languages", "Idiomas de búsqueda", "multi", ["es"], LANGS,
                    "Wikis de Wikisource en los que se busca.", required=True),
    )

    min_interval = 0.2

    # ------------------------------------------------------------------ util
    @staticmethod
    def _api(lang: str) -> str:
        if lang not in dict(LANGS):
            raise SourceError(f"Wikisource no está configurado para el idioma «{lang}».")
        return f"https://{lang}.wikisource.org/w/api.php"

    @staticmethod
    def make_key(lang: str, title: str) -> str:
        return f"{lang}:{title}"

    @staticmethod
    def split_key(key: str) -> tuple[str, str]:
        lang, _, title = key.partition(":")
        if not title:
            raise SourceError("Clave de obra de Wikisource no válida.")
        return lang, title

    def _headers(self) -> dict:
        contact = (self.config.get("contact") or "").strip()
        if not contact:
            raise SourceConfigError("Wikisource necesita un contacto (correo o web) en su configuración: "
                                    "Wikimedia lo exige para identificar a las aplicaciones.")
        base = USER_AGENT.split(" (")[0]
        return {"User-Agent": f"{base} (desktop reader; {contact}) python-httpx/{httpx.__version__}"}

    def _q(self, lang: str, ttl: float = 3600, **params) -> dict:
        params = {"action": "query", "format": "json", "formatversion": "2", "maxlag": "5", **params}
        data = self.http.get_json(self._api(lang), params=params, cache_ttl=ttl, headers=self._headers())
        if isinstance(data, dict) and data.get("error"):
            raise SourceError(f"Wikisource: {data['error'].get('info') or data['error'].get('code')}")
        return data

    def _langs(self, filters: dict | None) -> list[str]:
        langs = (filters or {}).get("languages") or self.config.get("languages") or ["es"]
        return [l.split("-")[0] for l in langs if l.split("-")[0] in dict(LANGS)] or ["es"]

    def page_url(self, lang: str, title: str) -> str:
        return f"https://{lang}.wikisource.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))

    # ------------------------------------------------------------------ catálogo
    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        filters = filters or {}
        lang = self._langs(filters)[0]
        q = query.strip()
        author = filters.get("author") or (q if filters.get("field") == "author" else None)
        if filters.get("field") == "author":
            q = ""
        if author:
            q = f'{q} insource:"{author}"'.strip()
        if not q:
            # Sin texto: obras destacadas recientes del wiki (lista pública de nuevas páginas de obras raíz)
            q = "novela"
        offset = (max(1, page) - 1) * PAGE_SIZE
        data = self._q(lang, list="search", srsearch=q, srnamespace="0", srlimit=str(PAGE_SIZE * 2),
                       sroffset=str(offset * 2), srprop="snippet|titlesnippet", srwhat="text")
        hits = data.get("query", {}).get("search", [])
        total = data.get("query", {}).get("searchinfo", {}).get("totalhits")
        roots: list[str] = []
        for h in hits:
            root = h["title"].split("/")[0]
            if root not in roots:
                roots.append(root)
        roots = roots[:PAGE_SIZE]
        items = self._describe_many(lang, roots) if roots else []
        has_next = "continue" in data
        return SearchPage(items, page, has_next, total)

    def _describe_many(self, lang: str, titles: list[str]) -> list[SourceWork]:
        data = self._q(lang, action="query", titles="|".join(titles), prop="pageprops|pageimages|info",
                       pithumbsize="400", redirects="1")
        pages = {p["title"]: p for p in data.get("query", {}).get("pages", []) if not p.get("missing")}
        redirects = {r["from"]: r["to"] for r in data.get("query", {}).get("redirects", [])}
        out, seen = [], set()
        for t in titles:
            real = redirects.get(t, t)
            p = pages.get(real)
            if p is None or real in seen:
                continue
            seen.add(real)
            props = p.get("pageprops") or {}
            if "disambiguation" in props:
                continue
            out.append(SourceWork(
                source_id=self.id, key=self.make_key(lang, real), title=real, language=lang,
                cover=(p.get("thumbnail") or {}).get("source"), url=self.page_url(lang, real),
                extra={"wikidata": props.get("wikibase_item"), "content_type": CT_BOOK, "access": ACCESS_PUBLIC,
                       "languages": [lang]}))
        return out

    def get_work(self, key: str) -> SourceWork:
        lang, title = self.split_key(key)
        items = self._describe_many(lang, [title])
        if not items:
            raise SourceEmpty("La obra no existe en Wikisource o es una página de desambiguación.")
        m = items[0]
        parsed = self._q(lang, action="parse", page=m.title, prop="text|displaytitle", disableeditsection="1",
                         disablelimitreport="1", redirects="1")["parse"]
        html = parsed.get("text", "")
        authors = []
        for a in re.findall(rf'href="/wiki/{AUTHOR_NS}:([^"#?]+)"', html):
            name = urllib.parse.unquote(a).replace("_", " ")
            if name not in authors:
                authors.append(name)
        m.author = ", ".join(authors[:3]) or None
        wd = m.extra.get("wikidata")
        if wd:
            try:
                ent = self.http.get_json("https://www.wikidata.org/w/api.php", cache_ttl=86400,
                                         headers=self._headers(), params={
                    "action": "wbgetentities", "ids": wd, "props": "descriptions|claims", "languages": f"{lang}|en",
                    "format": "json"})["entities"][wd]
                desc = (ent.get("descriptions", {}).get(lang) or ent.get("descriptions", {}).get("en") or {})
                m.extra["wikidata_description"] = desc.get("value")
                date = ent.get("claims", {}).get("P577", [{}])[0].get("mainsnak", {}).get("datavalue", {})
                if date:
                    m.extra["year"] = str(date.get("value", {}).get("time", ""))[1:5]
            except Exception:  # noqa: BLE001 - Wikidata es opcional
                log.info("Sin datos de Wikidata para %s", wd)
        intro = re.search(r'<p>(.{80,1200}?)</p>', html, re.S)
        intro_text = re.sub(r"<[^>]+>", "", intro.group(1)).strip() if intro else ""
        parts = [m.extra.get("wikidata_description") or "", intro_text]
        m.description = "\n\n".join(p for p in parts if p) or None
        n = len(self.chapters(key))
        m.extra["formats"] = [BookFormat("epub", f"EPUB ({n} capítulo{'s' if n != 1 else ''})", key, ".epub",
                                         "application/epub+zip", recommended=True,
                                         note="Compuesto en este equipo con el texto de Wikisource")]
        return m

    # ------------------------------------------------------------------ estructura
    def _subpages(self, lang: str, title: str, limit: int = 3000) -> list[str]:
        out: list[str] = []
        cont: dict = {}
        while len(out) < limit:
            data = self._q(lang, list="allpages", apprefix=title + "/", apnamespace="0", aplimit="500", **cont)
            out += [p["title"] for p in data.get("query", {}).get("allpages", [])]
            if "continue" not in data:
                break
            cont = {"apcontinue": data["continue"]["apcontinue"]}
        return out

    def _ordered_links(self, lang: str, title: str, candidates: set[str]) -> list[str]:
        parsed = self._q(lang, action="parse", page=title, prop="text", disableeditsection="1",
                         disablelimitreport="1")["parse"]
        out = []
        for href in re.findall(r'href="/wiki/([^"#?]+)"', parsed.get("text", "")):
            t = urllib.parse.unquote(href).replace("_", " ")
            if t in candidates and t not in out:
                out.append(t)
        return out

    def chapters(self, key: str) -> list[tuple[str, str, str | None]]:
        """(página, título, parte) en orden de lectura."""
        lang, title = self.split_key(key)
        subs = set(self._subpages(lang, title))
        if not subs:
            return [(title, title, None)]

        def inner(parent: str) -> list[str]:
            kids = {t for t in subs if t.startswith(parent + "/") and "/" not in t[len(parent) + 1:]}
            if not kids:
                return []
            order = self._ordered_links(lang, parent, kids)
            return order + sorted(kids - set(order), key=natural_key)

        out: list[tuple[str, str, str | None]] = []
        for child in inner(title):
            label = child.split("/")[-1]
            grand = inner(child)
            out += [(g, g.split("/")[-1], label) for g in grand] or [(child, label, None)]
        return out

    # ------------------------------------------------------------------ texto
    def _chapter(self, lang: str, page: str, prefix: str) -> tuple[str, dict[str, bytes]]:
        html = self._q(lang, ttl=0, action="parse", page=page, prop="text", disableeditsection="1",
                       disablelimitreport="1", disabletoc="1", redirects="1")["parse"].get("text", "")
        urls: dict[str, str] = {}

        def on_image(src: str, _alt: str) -> str | None:
            url = "https:" + src if src.startswith("//") else src
            if not url.startswith("https://upload.wikimedia.org/") or url.endswith(".svg") or "/static/" in url:
                return None
            ext = (re.search(r"\.(jpe?g|png|gif)(?:$|\?)", url, re.I) or [None, "jpg"])[1].lower()
            name = f"{prefix}_{len(urls) + 1:03d}.{'jpg' if ext == 'jpeg' else ext}"
            urls[name] = url
            return name

        body = sanitize(html, skip_classes=SKIP_CLASSES, skip_ids={"headertemplate", "toc"}, on_image=on_image)
        return body, {n: self.http.get_bytes(u, headers=self._headers()) for n, u in urls.items()}

    def download_format(self, fmt: BookFormat, dest, progress=None, cancel_check=None) -> int:
        """Descarga los capítulos uno a uno con la API y compone un EPUB."""
        work = self.get_work(fmt.url)
        lang, _t = self.split_key(work.key)
        plan = self.chapters(work.key)
        if len(plan) > MAX_CHAPTERS:
            raise SourceError(f"La obra tiene {len(plan)} capítulos; el máximo por descarga es {MAX_CHAPTERS}.")
        chapters = []
        for i, (page, title, part) in enumerate(plan):
            if cancel_check:
                cancel_check()
            body, images = self._chapter(lang, page, f"c{i:04d}")
            if re.sub(r"<[^>]+>", "", body).strip() or images:
                chapters.append(EpubChapter(title, body, images, part))
            if progress:
                progress(i + 1, len(plan))
        if not chapters:
            raise SourceEmpty("La obra no contiene texto.")
        meta = EpubMeta(work.title, work.author, lang, work.description, "Wikisource", work.genres,
                        source_url=work.url)
        build_epub(meta, chapters, dest)
        return Path(dest).stat().st_size

    def fetch_cover(self, work: SourceWork) -> bytes | None:
        return self.http.get_bytes(work.cover, headers=self._headers()) if work.cover else None


SOURCE = WikisourceSource()
