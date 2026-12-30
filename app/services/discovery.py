"""Fuentes descubiertas: encuentra catálogos, foros y canales nuevos y los deja pendientes hasta que el usuario los valida.

De dónde salen:

* el registro público de catálogos OPDS que usa el lector Thorium (registry.thoriumreader.com);
* el buscador de comunidades de Lemmy;
* una dirección que el usuario pide analizar (se detecta OPDS, RSS/Atom, foro, canal de Telegram o web normal);
* los canales y sitios que se enlazan en los resultados de foros y canales.

Nada de lo descubierto se consulta en las búsquedas antes de validarlo, y validar significa probarlo de verdad.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field

from app.services.links import LinkChecker, domain, is_store, official_key
from app.sources.base import KIND_COMMUNITY, KIND_LIBRARY, KIND_REPOSITORY, KIND_STORE, KIND_TELEGRAM, SourceError
from app.sources.declarative import build_source, slug
from app.sources.http import HttpClient
from app.sources.plugins.telegram import channel_name
from app.sources.robots import ROBOTS

REGISTRY = "https://registry.thoriumreader.com/search"
METHODS = {"opds": "Catálogo OPDS", "feed": "Canal RSS o Atom", "lemmy": "Comunidad de Lemmy", "telegram": "Canal público de Telegram",
           "web": "Sólo página web"}
FORUM = [("phpBB", r"phpbb"), ("vBulletin", r"vbulletin"), ("Discourse", r"content=\"Discourse|discourse-cdn"), ("XenForo", r"xenforo"),
         ("MyBB", r"mybb"), ("Invision", r"invision community|ipsfocus")]
NOISE = {"imgur.com", "youtube.com", "youtu.be", "wikipedia.org", "wikimedia.org", "twitter.com", "x.com", "facebook.com", "instagram.com", "reddit.com",
         "redd.it", "google.com", "github.com", "imdb.com", "spotify.com", "tiktok.com", "pinterest.com", "discord.gg", "discord.com", "paypal.com",
         "patreon.com", "archive.ph", "archive.is", "gutenberg.org", "archive.org", "openlibrary.org", "standardebooks.org", "goodreads.com", "nytimes.com",
         "theguardian.com", "lemmy.world", "lemmy.ml", "kbin.social", "catbox.moe", "tenor.com", "giphy.com", "apple.com", "microsoft.com", "medium.com"}
BOOKISH = re.compile(r"(?i)book|libro|librer|biblio|liter|comic|c[oó]mic|manga|novel|lectur|epub|poe[mst]|tebeo|editorial|press\b|publish")


@dataclass
class Found:
    url: str
    name: str
    kind: str
    method: str
    origin: str
    note: str = ""
    spec: dict | None = None
    languages: list[str] = field(default_factory=list)
    state: str = "new"
    result: str = ""
    source_id: str | None = None
    id: int = 0
    found_at: float = 0
    checked_at: float | None = None


class Discovery:
    def __init__(self, db, registry, state_repo, transport=None, links: LinkChecker | None = None, robots=None):
        self.db, self.registry, self.state_repo = db, registry, state_repo
        self.http = HttpClient(timeout=20, retries=1, min_interval=0.5, transport=transport)
        self.links, self.robots, self._transport = links or LinkChecker(), robots or ROBOTS, transport

    # ------------------------------------------------------------------ almacén
    def all(self, state: str | None = None) -> list[Found]:
        rows = self.db.query("SELECT * FROM discovered " + ("WHERE state = ? " if state else "") + "ORDER BY state = 'rejected', found_at DESC, name",
                             (state,) if state else ())
        return [Found(**{**dict(r), "spec": json.loads(r["spec"]) if r["spec"] else None, "languages": json.loads(r["languages"])}) for r in rows]

    def get(self, fid: int) -> Found | None:
        return next((f for f in self.all() if f.id == fid), None)

    def add(self, items: list[Found]) -> int:
        """Guarda las que no se conocían. Las rechazadas no vuelven a aparecer."""
        known = {self._norm(s.homepage) for s in self.registry.all()} | {self._norm(getattr(s, "url", "") or "") for s in self.registry.all()}
        n = 0
        with self.db.tx() as c:
            for f in items:
                if self._norm(f.url) in known:
                    continue
                n += c.execute("INSERT OR IGNORE INTO discovered (url, name, kind, method, origin, note, spec, languages, found_at) VALUES (?,?,?,?,?,?,?,?,?)",
                               (f.url, f.name[:160], f.kind, f.method, f.origin, f.note[:600], json.dumps(f.spec, ensure_ascii=False) if f.spec else None,
                                json.dumps(f.languages), time.time())).rowcount
        return n

    @staticmethod
    def _norm(url: str) -> str:
        return re.sub(r"^https?://(?:www\.)?|/+$", "", (url or "").lower())

    def _set(self, fid: int, **kw) -> None:
        kw["checked_at"] = time.time()
        self.db.execute(f"UPDATE discovered SET {', '.join(k + ' = ?' for k in kw)} WHERE id = ?", (*kw.values(), fid))

    def reject(self, fid: int) -> None:
        self._set(fid, state="rejected")

    def restore(self, fid: int) -> None:
        self._set(fid, state="new", result="")

    # ------------------------------------------------------------------ dónde buscar
    def search(self, query: str) -> tuple[int, list[str]]:
        """Busca catálogos y comunidades nuevos. Devuelve (cuántos son nuevos, avisos)."""
        found, notes = [], []
        for name, fn in (("El registro de catálogos OPDS", self.from_registry), ("Lemmy", self.from_lemmy)):
            try:
                found += fn(query)
            except SourceError as exc:
                notes.append(f"{name}: {exc}")
        return self.add(found), notes

    def from_registry(self, query: str) -> list[Found]:
        d = self.http.get_json(REGISTRY, {"query": query}, cache_ttl=3600)
        out = []
        for c in d.get("catalogs") or []:
            md, links = c.get("metadata") or {}, c.get("links") or []
            by = {l.get("rel"): l for l in reversed(links)}
            cat = by.get("catalog") or {}
            url, title = cat.get("href"), md.get("title")
            if not url or not title or not url.startswith("http"):
                continue
            free, opds = "open" in (md.get("kind") or []), "opds" in (cat.get("type") or "") or "atom" in (cat.get("type") or "")
            langs = [l[:2] for l in md.get("supportedLanguages") or []]
            spec = {"name": title, "type": "opds", "url": url, "license": "declared" if free else "external", "languages": langs or ["en"],
                    "description": md.get("description") or f"Catálogo de {title}."} if opds else None
            note = md.get("description") or ""
            note = f"{'Acceso abierto.' if free else 'Biblioteca con préstamo o carné.'} {note}".strip()
            out.append(Found(url, title, KIND_REPOSITORY if free else KIND_LIBRARY, "opds" if opds else "web", "Registro de catálogos OPDS (Thorium)", note, spec, langs))
        return out

    def from_lemmy(self, query: str) -> list[Found]:
        src = self.registry.get("lemmy")
        if src is None:
            return []
        have = set(src.followed())
        return [Found(c["url"], c["name"], KIND_COMMUNITY, "lemmy", "Buscador de comunidades de Lemmy", f"{c['members']} miembros. {c['text']}", {"community": c["id"]})
                for c in src.communities(query) if c["id"] not in have]

    def from_results(self, works) -> int:
        """Canales y sitios de lectura que se mencionan en foros y canales. No los abre: sólo los anota."""
        out = []
        for w in works:
            for u in w.extra.get("links") or []:
                p, where = urllib.parse.urlsplit(u), f"Enlazado en {w.extra.get('community') or 'un foro'}"
                host = (p.hostname or "").removeprefix("www.")
                if host in ("t.me", "telegram.me"):
                    name = channel_name(u.split("?")[0]) or channel_name("/".join(u.split("?")[0].split("/")[:-1]))
                    if name and name.lower() not in ("joinchat", "addstickers", "share"):
                        out.append(Found(f"https://t.me/{name}", f"@{name}", KIND_TELEGRAM, "telegram", where, f"Mencionado en «{w.title[:90]}».", {"channel": name}))
                elif host and domain(u) not in NOISE and BOOKISH.search(host) and not is_store(u) and not official_key(u):
                    out.append(Found(f"{p.scheme}://{p.netloc}/", host, KIND_REPOSITORY, "web", where, f"Mencionado en «{w.title[:90]}»."))
        return self.add(out)

    # ------------------------------------------------------------------ análisis de una dirección
    def analyze(self, url: str) -> Found:
        """Averigua qué ofrece una web a los programas. Respeta su robots.txt y no prueba direcciones al azar."""
        url = url.strip()
        ch = channel_name(url)
        if ch and ("t.me" in url or "telegram.me" in url or url.startswith("@")):
            return Found(f"https://t.me/{ch}", f"@{ch}", KIND_TELEGRAM, "telegram", "Añadida por ti", "", {"channel": ch})
        if not re.match(r"(?i)https?://", url):
            url = "https://" + url
        m = re.match(r"https?://[^/]+/c/[\w\-]+(?:@[\w.\-]+)?/?$", url)
        rep = self.links.check(url)
        if rep.status in ("gone", "down", "dangerous") or rep.status == "suspicious" and "red local" in rep.detail:
            raise SourceError(rep.detail)
        name = urllib.parse.urlsplit(rep.final).hostname or url
        plain = Found(rep.final, name.removeprefix("www."), KIND_STORE if is_store(rep.final) else KIND_REPOSITORY, "web", "Añadida por ti")
        if rep.status == "blocked":
            plain.note = rep.detail
            return plain
        if not self.robots.allowed(rep.final):
            plain.note = "Su robots.txt no permite que la lean los programas: sólo se puede abrir en el navegador."
            return plain
        resp = self.http.request("GET", rep.final)
        base, text = str(resp.url), resp.text[:600_000]
        head = text.lstrip()[:400].lower()
        if m and 'content="lemmy' in text.lower() or m and "/api/v3" in text:
            from app.sources.plugins.lemmy import handle
            com = handle(url.split("@")[0]) if "@" not in url.rsplit("/", 1)[-1] else url.rstrip("/").rsplit("/", 1)[-1].lower()
            return Found(url, com, KIND_COMMUNITY, "lemmy", "Añadida por ti", "", {"community": com})
        title = html.unescape(re.sub(r"\s+", " ", (re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I) or ["", name])[1]).strip())
        title = re.sub(r"^<!\[CDATA\[|\]\]>$", "", title).strip()[:120] or name
        soft = next((n for n, rx in FORUM if re.search(rx, text, re.I)), None)
        kind = KIND_COMMUNITY if soft else plain.kind
        is_feed = head.startswith("<?xml") and ("<feed" in text[:3000] or "<rss" in text[:3000]) or head.startswith(("<feed", "<rss")) or head.startswith("{") and '"metadata"' in text[:3000]
        if is_feed:
            opds = "opds" in text[:20000].lower() or head.startswith("{")
            return self._feed(base, title, kind, "opds" if opds else "feed", "")
        links = [dict(re.findall(r"([\w:-]+)\s*=\s*[\"']([^\"']*)", t)) for t in re.findall(r"<link\b[^>]*>", text, re.I)]
        alts = [(l.get("type", ""), urllib.parse.urljoin(base, html.unescape(l["href"]))) for l in links if "alternate" in l.get("rel", "") and l.get("href")]
        for want, method in (("opds", "opds"), ("application/atom+xml", "feed"), ("application/rss+xml", "feed")):
            hit = next((h for t, h in alts if want in t.lower() and "comment" not in h.lower()), None)
            hit = re.sub(r"([?&])sid=[0-9a-f]{16,}&?", r"\1", hit).rstrip("?&") if hit else None      # sesión de phpBB
            if hit and self.robots.allowed(hit):
                return self._feed(hit, title, kind, method, f"Foro {soft}. Se leen los mensajes recientes de su canal." if soft else f"Canal anunciado en {base}")
        plain.name, plain.kind = title, kind
        plain.note = "No ofrece ningún catálogo ni canal para programas: queda como enlace externo."
        return plain

    @staticmethod
    def _feed(url: str, title: str, kind: str, method: str, note: str) -> Found:
        # Descubrir una web no autoriza a descargar: en un catálogo decide la licencia de cada obra; en un foro, nunca
        lic = "declared" if method == "opds" else "external"
        return Found(url, title, kind, method, "Añadida por ti", note, {"name": title, "type": method, "url": url, "license": lic, "languages": ["es"], "description": note or f"Descubierta en {url}"})

    # ------------------------------------------------------------------ validación
    def validate(self, fid: int) -> tuple[bool, str]:
        """La prueba de verdad y, si funciona, la activa. Devuelve (activada, explicación)."""
        f = self.get(fid)
        if f is None:
            return False, "Ya no existe."
        try:
            ok, text, sid = {"opds": self._ok_feed, "feed": self._ok_feed, "lemmy": self._ok_lemmy, "telegram": self._ok_telegram}.get(f.method, self._ok_web)(f)
        except SourceError as exc:
            ok, text, sid = False, str(exc), None
        self._set(fid, state=("external" if f.method == "web" else "active") if ok else f.state, result=text, source_id=sid)
        return ok, text

    def _ok_feed(self, f: Found):
        spec = dict(f.spec or {})
        base = sid = slug(spec["name"])[:50] or "fuente"
        n = 2
        while self.registry.get(sid) is not None:
            sid, n = f"{base}-{n}", n + 1
        spec["id"] = sid
        src = build_source(spec, transport=self._transport)
        src.set_network(20, 1)
        if f.method == "feed":
            self.robots.require(spec["url"])
        page = src.search_page("", 1)
        if not page.items:
            src.close()
            return False, "Responde, pero no contiene obras que se puedan leer.", None
        self.registry.register(src, "usuario")
        self.state_repo.save_user_source(sid, spec["type"], src.spec)
        return True, f"Funciona: {len(page.items)} resultados de muestra. Ya se usa en el buscador.", sid

    def _follow(self, source_id: str, key: str, value: str) -> None:
        src = self.registry.get(source_id)
        cur = [x.strip() for x in str(src.config.get(key) or "").split(",") if x.strip()]
        if value.lower() not in [x.lower().lstrip("@") for x in cur]:
            self.registry.save_config(source_id, {**src.config, key: ", ".join([*cur, value])})

    def _ok_lemmy(self, f: Found):
        src, com = self.registry.get("lemmy"), f.spec["community"]
        d = src.http.get_json(f"{src.api}/post/list", {"community_name": com, "limit": 5, "sort": "New"})
        posts = d.get("posts") or []
        if not posts:
            return False, "La comunidad está vacía.", None
        self._follow("lemmy", "communities", com)
        return True, f"Activa: última publicación del {posts[0]['post']['published'][:10]}. Se incluye en las búsquedas.", "lemmy"

    def _ok_telegram(self, f: Found):
        src, ch = self.registry.get("telegram"), f.spec["channel"]
        posts = src._parse(ch, src._page(ch, {}))
        if not posts:
            return False, "El canal no tiene publicaciones con texto: no se activa.", None
        self._follow("telegram", "channels", ch)
        return True, f"El canal es público y tiene publicaciones (la última, del {posts[0].extra.get('date')}). Nada de lo que publique se da por autorizado.", "telegram"

    def _ok_web(self, f: Found):
        rep = self.links.check(f.url)
        if not rep.alive:
            return False, rep.detail, None
        return True, "Queda en tus enlaces externos: se abre en el navegador.", None

    def close(self) -> None:
        self.http.close()
