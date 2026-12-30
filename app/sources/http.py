"""Cliente HTTP compartido por los conectores web.

* Tiempo de espera configurable y reintentos controlados con espera exponencial.
* Respeta ``Retry-After`` en respuestas 429/503 y espacia las peticiones (límite de frecuencia).
* Traduce los fallos a excepciones de fuente con mensajes comprensibles.
* Detecta respuestas vacías.
* Caché en memoria con caducidad para respuestas de catálogo (``cache_ttl``).
* Descarga de archivos en streaming, reanudable (cabecera ``Range``) y cancelable.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
import urllib.parse
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

import httpx

from app.core.paths import APP_VERSION
from app.sources.base import SourceEmpty, SourceError, SourceHttpError, SourceUnavailable

log = logging.getLogger(__name__)

USER_AGENT = f"LibrosComicsDesktop/{APP_VERSION} (desktop book and comic reader; personal use)"
CACHE_MAX = 200
RETRY_STATUS = {429, 500, 502, 503, 504}


class HttpClient:
    def __init__(self, timeout: float = 20.0, retries: int = 3, backoff: float = 1.0, min_interval: float = 0.25,
                 headers: dict[str, str] | None = None, transport: httpx.BaseTransport | None = None):
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.min_interval = min_interval
        self.max_bytes = 0                     # tamaño máximo de una descarga (0 = sin límite)
        self._headers = {"User-Agent": USER_AGENT, **(headers or {})}
        self._transport = transport
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._last = 0.0
        self._cache: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
        self._cache_lock = threading.Lock()

    def _get_client(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(timeout=self.timeout, headers=self._headers, follow_redirects=True,
                                            transport=self._transport)
            return self._client

    def configure(self, timeout: float | None = None, retries: int | None = None) -> None:
        if timeout is not None and timeout != self.timeout:
            self.timeout = timeout
            self.close()
        if retries is not None:
            self.retries = retries

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None

    def _wait_turn(self) -> None:
        with self._rate_lock:
            delay = self._last + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()

    def request(self, method: str, url: str, *, params: Any = None, headers: dict | None = None,
                json_body: Any = None, cancel_check=None) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            if cancel_check:
                cancel_check()
            self._wait_turn()
            try:
                resp = self._get_client().request(method, url, params=params, headers=headers, json=json_body)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                last_exc = SourceUnavailable(f"Sin respuesta del servidor ({type(exc).__name__}).")
                log.warning("%s %s: intento %d fallido (%s)", method, url, attempt + 1, exc)
            else:
                if resp.status_code < 400:
                    return resp
                if resp.status_code in RETRY_STATUS:
                    last_exc = SourceHttpError(resp.status_code, _status_message(resp.status_code))
                    wait = _retry_after(resp)
                    if wait is not None and attempt < self.retries:
                        _sleep(min(wait, 30.0), cancel_check)
                        continue
                else:
                    raise SourceHttpError(resp.status_code, _status_message(resp.status_code))
            if attempt < self.retries:
                _sleep(self.backoff * (2 ** attempt), cancel_check)
        raise last_exc or SourceUnavailable("La fuente no responde.")

    # ------------------------------------------------------------------ caché
    def _cached(self, key: tuple, ttl: float):
        if ttl <= 0:
            return None
        with self._cache_lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                self._cache.move_to_end(key)
                return hit[1]
        return None

    def _store(self, key: tuple, value: Any, ttl: float) -> None:
        if ttl <= 0:
            return
        with self._cache_lock:
            self._cache[key] = (time.monotonic(), value)
            while len(self._cache) > CACHE_MAX:
                self._cache.popitem(last=False)

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    @staticmethod
    def _key(kind: str, url: str, params: Any) -> tuple:
        if isinstance(params, dict):
            params = sorted(params.items())
        return (kind, url, repr(params))

    # ------------------------------------------------------------------ peticiones
    def get_json(self, url: str, params: Any = None, cache_ttl: float = 0, **kw) -> Any:
        key = self._key("json", url, params)
        hit = self._cached(key, cache_ttl)
        if hit is not None:
            return hit
        resp = self.request("GET", url, params=params, **kw)
        if not resp.content:
            raise SourceEmpty("La fuente devolvió una respuesta vacía.")
        try:
            data = resp.json()
        except ValueError as exc:
            raise SourceEmpty("La respuesta de la fuente no es válida (no es JSON).") from exc
        if data in (None, "", [], {}):
            raise SourceEmpty("La fuente devolvió una respuesta vacía.")
        self._store(key, data, cache_ttl)
        return data

    def get_text(self, url: str, params: Any = None, cache_ttl: float = 0, **kw) -> str:
        key = self._key("text", url, params)
        hit = self._cached(key, cache_ttl)
        if hit is not None:
            return hit
        resp = self.request("GET", url, params=params, **kw)
        if not resp.content:
            raise SourceEmpty("La fuente devolvió una respuesta vacía.")
        text = resp.text
        self._store(key, text, cache_ttl)
        return text

    def get_bytes(self, url: str, params: Any = None, **kw) -> bytes:
        resp = self.request("GET", url, params=params, **kw)
        if not resp.content:
            raise SourceEmpty("La fuente devolvió un archivo vacío.")
        return resp.content

    def _check_size(self, n: int | None) -> None:
        if self.max_bytes and n and n > self.max_bytes:
            raise SourceError(f"El archivo supera el tamaño máximo de {self.max_bytes // 1024**2} MB. Puedes cambiarlo en "
                              "Configuración.")

    def download(self, url: str, dest: str | Path, progress: Callable[[int, int | None], None] | None = None,
                 cancel_check=None, chunk: int = 64 * 1024) -> int:
        """Descarga ``url`` en ``dest`` a través de ``dest.part``.

        Si existe un ``.part`` de un intento anterior se pide sólo el resto (``Range``); si el servidor no
        admite rangos se empieza de cero. Reintenta los fallos de red. ``progress(hechos, total)``.
        Devuelve el tamaño final en bytes. No deja archivos vacíos.
        """
        dest = Path(dest)
        part = dest.with_name(dest.name + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            if cancel_check:
                cancel_check()
            have = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={have}-"} if have else None
            self._wait_turn()
            try:
                with self._get_client().stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 416 and have:      # ya estaba completo
                        break
                    if resp.status_code >= 400:
                        if resp.status_code in RETRY_STATUS:
                            last_exc = SourceHttpError(resp.status_code, _status_message(resp.status_code))
                            wait = _retry_after(resp)
                            if attempt < self.retries:
                                _sleep(min(wait if wait is not None else self.backoff * (2 ** attempt), 30.0),
                                       cancel_check)
                            continue
                        raise SourceHttpError(resp.status_code, _status_message(resp.status_code))
                    ctype = resp.headers.get("content-type", "")
                    if "text/html" in ctype and not str(dest).lower().endswith((".html", ".htm")):
                        raise SourceError("La fuente devolvió una página web en lugar del archivo "
                                          "(puede exigir iniciar sesión o aceptar condiciones).")
                    if resp.status_code == 206 and have:
                        mode = "ab"
                    else:
                        mode, have = "wb", 0
                    length = resp.headers.get("content-length")
                    total = have + int(length) if length and length.isdigit() else None
                    refuse_program(resp)
                    self._check_size(total)
                    done = have
                    with open(part, mode) as fh:
                        for block in resp.iter_bytes(chunk):
                            if cancel_check:
                                cancel_check()
                            fh.write(block)
                            done += len(block)
                            self._check_size(done)
                            if progress:
                                progress(done, total)
                    if total is not None and done < total:
                        raise SourceUnavailable(f"Descarga incompleta ({done} de {total} bytes).")
                    break
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, SourceUnavailable) as exc:
                last_exc = exc if isinstance(exc, SourceUnavailable) else \
                    SourceUnavailable(f"Sin respuesta del servidor ({type(exc).__name__}).")
                log.warning("Descarga %s: intento %d fallido (%s)", url, attempt + 1, exc)
                if attempt < self.retries:
                    _sleep(self.backoff * (2 ** attempt), cancel_check)
        else:
            raise last_exc or SourceUnavailable("La fuente no responde.")
        size = part.stat().st_size if part.exists() else 0
        if size == 0:
            part.unlink(missing_ok=True)
            raise SourceEmpty("La fuente devolvió un archivo vacío.")
        os.replace(part, dest)
        return size


PROGRAM_EXTS = {".exe", ".msi", ".bat", ".cmd", ".scr", ".pif", ".ps1", ".vbs", ".vbe", ".wsf", ".hta", ".jar", ".dll", ".lnk",
                ".cpl", ".reg", ".apk", ".dmg", ".pkg", ".sh", ".iso", ".img", ".msix", ".appx", ".url", ".chm"}
PROGRAM_TYPES = ("application/x-msdownload", "application/x-msdos-program", "application/x-dosexec", "application/vnd.microsoft.portable-executable",
                 "application/x-msi", "application/java-archive", "application/vnd.android.package-archive", "application/x-sh",
                 "application/x-bat", "application/hta")


def sent_name(resp: httpx.Response) -> str:
    """Nombre del archivo según el servidor (Content-Disposition) o la dirección final."""
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", resp.headers.get("content-disposition", ""), re.I)
    return urllib.parse.unquote(m.group(1).strip() if m else urllib.parse.urlsplit(str(resp.url)).path.rsplit("/", 1)[-1])


def is_program(name: str, mime: str = "") -> bool:
    return any(name.lower().endswith(e) for e in PROGRAM_EXTS) or mime.split(";")[0].strip().lower() in PROGRAM_TYPES


def refuse_program(resp: httpx.Response) -> None:
    if is_program(sent_name(resp), resp.headers.get("content-type", "")):
        raise SourceError("El servidor envió un programa en lugar de un libro o un cómic. No se ha descargado.")


def _retry_after(resp: httpx.Response) -> float | None:
    v = resp.headers.get("Retry-After") or resp.headers.get("X-RateLimit-Retry-After")
    if not v:
        return None
    try:
        n = float(v)
    except ValueError:
        return None
    # X-RateLimit-Retry-After de algunas API es una marca de tiempo Unix
    return max(0.0, n - time.time()) if n > 10_000_000 else n


def _sleep(seconds: float, cancel_check=None) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cancel_check:
            cancel_check()
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))


def _status_message(code: int) -> str:
    return {
        400: "La fuente rechazó la petición (400).",
        401: "La fuente exige autenticación (401).",
        403: "Acceso denegado por la fuente (403).",
        404: "No encontrado en la fuente (404).",
        410: "El contenido ya no está disponible (410).",
        429: "Demasiadas peticiones: la fuente pide esperar (429).",
        500: "Error interno de la fuente (500).",
        502: "La fuente no está disponible temporalmente (502).",
        503: "La fuente no está disponible temporalmente (503).",
        504: "La fuente tardó demasiado en responder (504).",
    }.get(code, f"Error HTTP {code}.")
