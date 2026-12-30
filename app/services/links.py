"""Comprobación de enlaces: ¿responde?, ¿a dónde lleva?, ¿es un archivo peligroso?, ¿se puede distribuir?

Los enlaces de foros, canales y páginas descubiertas no son de confianza: no se siguen hacia la red local, se revisa
cada salto y sólo se piden las cabeceras. Un enlace encontrado así **nunca** se descarga: si apunta a una fuente
autorizada que la aplicación conoce, se abre la ficha de esa fuente, que es la que decide si se puede descargar.
"""
from __future__ import annotations

import html
import ipaddress
import re
import socket
import urllib.parse
from dataclasses import dataclass, field

import httpx

from app.sources.base import (ACCESS_BROKEN, ACCESS_EXTERNAL, ACCESS_PENDING, ACCESS_PUBLIC, ACCESS_STORE, SourceError, SourceWork)
from app.sources.http import USER_AGENT, is_program, sent_name
from app.sources.robots import ROBOTS, Robots

OK, GONE, BLOCKED, DOWN, SUSPICIOUS, DANGEROUS = "ok", "gone", "blocked", "down", "suspicious", "dangerous"
LINK_NAMES = {OK: "Responde", GONE: "Página eliminada", BLOCKED: "No admite programas", DOWN: "No responde", SUSPICIOUS: "Redirección sospechosa",
              DANGEROUS: "Archivo peligroso"}
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd", "cutt.ly", "adf.ly", "shorturl.at", "rebrand.ly", "acortar.link",
              "ouo.io", "shrinkme.io", "linkvertise.com"}
SECOND_LEVEL = {"co", "com", "org", "net", "gob", "gov", "edu", "ac", "gub", "nom"}
STORES = ("amazon.", "amzn.", "casadellibro.com", "fnac.", "kobo.com", "books.apple.com", "itunes.apple.com", "barnesandnoble.com",
          "play.google.com", "todostuslibros.com", "agapea.com", "bookshop.org", "smashwords.com", "comixology.com",
          "drivethrucomics.com", "lektu.com", "elcorteingles.", "humblebundle.com", "ebooks.com", "waterstones.com")


def domain(url: str) -> str:
    """Dominio registrable aproximado (ejemplo.co.uk, ejemplo.org)."""
    host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
    p = host.split(".")
    n = 3 if len(p) > 2 and len(p[-1]) == 2 and p[-2] in SECOND_LEVEL else 2
    return ".".join(p[-n:])


def is_store(url: str) -> bool:
    host = "." + (urllib.parse.urlsplit(url).hostname or "")
    return any("." + s in host + "." if s.endswith(".") else host.endswith("." + s) for s in STORES)


def public_host(host: str) -> bool:
    """La dirección está en internet y no en este equipo ni en su red local."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)
    except (OSError, ValueError):
        return False


@dataclass
class LinkReport:
    url: str
    status: str
    detail: str = ""
    final: str = ""
    http: int = 0
    mime: str = ""
    size: int | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def alive(self) -> bool:
        return self.status in (OK, BLOCKED)


class LinkChecker:
    def __init__(self, transport=None, timeout: float = 12.0, robots: Robots | None = None, resolve=public_host):
        self._transport, self._timeout, self.robots, self._resolve = transport, timeout, robots or ROBOTS, resolve

    def check(self, url: str) -> LinkReport:
        """Sigue el enlace con peticiones de cabecera, salto a salto."""
        rep = LinkReport(url, DOWN, final=url)
        cur, hops = url, 0
        try:
            with httpx.Client(timeout=self._timeout, headers={"User-Agent": USER_AGENT}, transport=self._transport) as c:
                while True:
                    u = urllib.parse.urlsplit(cur)
                    if u.scheme not in ("http", "https") or not u.hostname:
                        return self._end(rep, DANGEROUS if hops == 0 else SUSPICIOUS, "No es una dirección web.")
                    if not self._resolve(u.hostname):
                        try:
                            socket.getaddrinfo(u.hostname, None)
                        except OSError:
                            return self._end(rep, GONE, "El sitio ya no existe.")
                        return self._end(rep, SUSPICIOUS, "Lleva a una dirección de la red local.")
                    r = c.head(cur)
                    if r.status_code in (400, 403, 404, 405, 501):          # muchos servidores sólo contestan bien a GET
                        with c.stream("GET", cur, headers={"Range": "bytes=0-0"}) as g:
                            r = g
                    rep.http, rep.final = r.status_code, cur
                    if r.is_redirect and r.headers.get("location"):
                        hops += 1
                        if hops > 6:
                            return self._end(rep, SUSPICIOUS, "Encadena demasiadas redirecciones.")
                        cur = urllib.parse.urljoin(cur, r.headers["location"])
                        rep.final = cur
                        continue
                    return self._judge(rep, r)
        except httpx.HTTPError as exc:
            return self._end(rep, DOWN, f"No responde ({type(exc).__name__}).")
        except UnicodeError:
            return self._end(rep, GONE, "La dirección no es válida.")

    @staticmethod
    def _end(rep: LinkReport, status: str, detail: str = "") -> LinkReport:
        rep.status, rep.detail = status, detail or LINK_NAMES[status]
        return rep

    def _judge(self, rep: LinkReport, r: httpx.Response) -> LinkReport:
        code, a, b = r.status_code, urllib.parse.urlsplit(rep.url), urllib.parse.urlsplit(rep.final)
        rep.mime = r.headers.get("content-type", "").split(";")[0].strip()
        m = re.search(r"/(\d+)$", r.headers.get("content-range", ""))
        size = m.group(1) if m else r.headers.get("content-length", "")
        rep.size = int(size) if size.isdigit() and code != 206 or m else None
        if code in (404, 410):
            return self._end(rep, GONE, f"La página ya no existe ({code}).")
        if code in (401, 403, 429, 451):
            return self._end(rep, BLOCKED, f"El sitio no deja comprobarla a los programas ({code}). Ábrela en el navegador.")
        if code >= 400:
            return self._end(rep, DOWN, f"El servidor da un error ({code}).")
        if is_program(sent_name(r), rep.mime):
            return self._end(rep, DANGEROUS, "Lleva a un programa, no a un libro.")
        if domain(rep.url) in SHORTENERS:
            rep.notes.append("Es un enlace acortado")
        if domain(rep.url) != domain(rep.final):
            return self._end(rep, SUSPICIOUS, f"Redirige a otro sitio: {b.hostname}.")
        if a.scheme == "https" and b.scheme == "http":
            return self._end(rep, SUSPICIOUS, "Redirige a una página sin cifrar.")
        if a.path.strip("/") and not b.path.strip("/") and not b.query:
            return self._end(rep, GONE, "Redirige a la portada del sitio: la página ya no existe.")
        return self._end(rep, OK)


# ------------------------------------------------------------------------------------------------ autorización
@dataclass
class Verdict:
    """Qué se sabe de un enlace encontrado. ``work`` es la ficha de una fuente conocida, si la hay."""
    report: LinkReport
    access: str
    reason: str
    work: SourceWork | None = None


URL_RE = re.compile(r"https?://[^\s<>\"'\]]+", re.I)


def find_links(text: str) -> list[str]:
    out = []
    for u in URL_RE.findall(html.unescape(text or "")):
        u = u.rstrip(".,;:!?*_")
        if u.count(")") > u.count("("):
            u = u.rstrip(")")
        if u not in out:
            out.append(u)
    return out


def official_key(url: str) -> tuple[str, str] | None:
    """(fuente, clave) si el enlace lleva a la ficha de una fuente autorizada que la aplicación conoce."""
    u = urllib.parse.urlsplit(url)
    host, path = (u.hostname or "").removeprefix("www."), urllib.parse.unquote(u.path)
    if host.endswith("gutenberg.org"):
        m = re.match(r"/(?:ebooks|files|cache/epub)/(\d+)", path)
        return ("gutenberg", m.group(1)) if m else None
    if host == "archive.org":
        m = re.match(r"/(?:details|download|stream|embed)/([^/]+)", path)
        return ("ia_books", m.group(1)) if m else None
    if host == "openlibrary.org":
        m = re.match(r"(/works/OL\d+W)", path)
        return ("openlibrary", m.group(1)) if m else None
    if host == "openstax.org":
        m = re.match(r"/(?:details/)?books/([^/]+)", path)
        return ("openstax", m.group(1)) if m else None
    return None


def assess(url: str, checker: LinkChecker, registry) -> Verdict:
    """Comprueba un enlace y decide si procede de una fuente autorizada. En la duda, queda pendiente de verificar."""
    rep = checker.check(url)
    if rep.status in (GONE, DOWN):
        return Verdict(rep, ACCESS_BROKEN, rep.detail)
    if rep.status == DANGEROUS:
        return Verdict(rep, ACCESS_BROKEN, f"{rep.detail} No lo abras.")
    target = rep.final if domain(rep.url) in SHORTENERS else rep.url
    if is_store(target) or is_store(rep.final):
        return Verdict(rep, ACCESS_STORE, "Es una página de una tienda.")
    known = official_key(target) or official_key(rep.final)
    if known and registry.get(known[0]) is not None:
        name = registry.get(known[0]).name
        try:
            w = registry.get(known[0]).get_work(known[1])
            return Verdict(rep, w.access, f"Es una obra de {name}.", w)
        except SourceError as exc:
            return Verdict(rep, ACCESS_PENDING, f"Es de {name}, pero no se pudo consultar su ficha: {exc}")
    host = urllib.parse.urlsplit(rep.final).hostname or ""
    if host == "standardebooks.org" and "/ebooks/" in rep.final:
        return Verdict(rep, ACCESS_PUBLIC, "Standard Ebooks sólo publica obras de dominio público. Se descarga en su web.")
    if host.endswith((".wikisource.org", "cervantesvirtual.com")):
        return Verdict(rep, ACCESS_EXTERNAL, "Es una biblioteca digital de acceso abierto. Se lee en su web.")
    if rep.status == SUSPICIOUS:
        return Verdict(rep, ACCESS_PENDING, rep.detail)
    if rep.status == BLOCKED:
        return Verdict(rep, ACCESS_PENDING, rep.detail)
    return Verdict(rep, ACCESS_PENDING, "No hay constancia de que se pueda distribuir. Ábrelo y compruébalo tú.")
