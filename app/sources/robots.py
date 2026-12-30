"""robots.txt para lo que la aplicación lee como página web: foros, canales, páginas por descubrir y enlaces.

Las API documentadas para programas se rigen por sus propias condiciones, no por robots.txt, que se dirige a los
rastreadores. Según el RFC 9309: sin robots.txt (4xx) se puede leer; si el servidor falla (5xx o sin respuesta), no.
"""
from __future__ import annotations

import threading
import time
import urllib.parse
import urllib.robotparser

import httpx

from app.sources.base import SourceBlocked
from app.sources.http import USER_AGENT

TTL = 6 * 3600


class Robots:
    def __init__(self, transport=None, timeout: float = 10.0):
        self._transport, self._timeout = transport, timeout
        self._cache: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}
        self._lock = threading.Lock()

    def _load(self, root: str) -> urllib.robotparser.RobotFileParser | None:
        with self._lock:
            hit = self._cache.get(root)
        if hit and time.monotonic() - hit[0] < TTL:
            return hit[1]
        rp = urllib.robotparser.RobotFileParser()
        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT},
                              transport=self._transport) as c:
                r = c.get(root + "/robots.txt")
            if r.status_code >= 500:
                rp = None
            elif r.status_code >= 400 or "<html" in r.text[:500].lower():
                rp.parse([])
            else:
                rp.parse(r.text.splitlines())
        except httpx.HTTPError:
            rp = None
        with self._lock:
            self._cache[root] = (time.monotonic(), rp)
        return rp

    def allowed(self, url: str) -> bool:
        u = urllib.parse.urlsplit(url)
        rp = self._load(f"{u.scheme}://{u.netloc}")
        return rp is not None and rp.can_fetch(USER_AGENT, url)

    def require(self, url: str) -> None:
        if not self.allowed(url):
            raise SourceBlocked("La web no permite que los programas lean esa página (robots.txt).")


ROBOTS = Robots()
