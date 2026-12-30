"""Interfaz común de las fuentes de libros y cómics.

Toda fuente ofrece obras y, si está autorizado, **archivos** (``BookFormat``) que se descargan completos. Cada
una declara qué puede hacer de verdad (``capabilities``) y cada obra, su disponibilidad (``extra["access"]``).

Para añadir una fuente sin programar basta un archivo JSON o YAML (ver ``app/sources/declarative.py`` y
``docs/FUENTES.md``). Un conector en Python define una subclase de ``Source`` y la expone en ``SOURCE``.

Las fuentes respetan las condiciones de cada servicio: no se elude DRM, préstamos, autenticación, muros de pago ni
protecciones contra robots.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import re


# ------------------------------------------------------------------ errores
class SourceError(Exception):
    """Error de una fuente, con un mensaje apto para mostrar al usuario."""


class SourceUnavailable(SourceError):
    """La fuente no responde (sin conexión, tiempo de espera agotado…)."""


class SourceHttpError(SourceError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class SourceEmpty(SourceError):
    """Respuesta vacía o sin el contenido esperado."""


class SourceConfigError(SourceError):
    """Falta configuración o no es válida."""


class SourceBlocked(SourceError):
    """El servicio rechaza el acceso a programas."""


class NotDownloadable(SourceError):
    """La obra sólo se puede consultar."""


# ------------------------------------------------------------------ qué ofrece una fuente
CT_BOOK, CT_COMIC, CT_GRAPHIC_NOVEL, CT_INTEGRAL, CT_COLLECTION = ("book", "comic", "graphic_novel", "integral",
                                                                  "collection")
CONTENT_TYPES = {CT_BOOK: "Libros", CT_COMIC: "Cómics", CT_GRAPHIC_NOVEL: "Novelas gráficas",
                 CT_INTEGRAL: "Integrales", CT_COLLECTION: "Colecciones"}

CAP_CATALOG, CAP_AUTHOR_SEARCH, CAP_VIEW_ONLINE = "catalog", "author_search", "view_online"
CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CAP_LOAN = "download", "public_domain", "loan"
CAP_EXTERNAL, CAP_AUTH, CAP_CONFIG = "external", "auth", "config"
CAPABILITY_NAMES = {CAP_CATALOG: "Catálogo de metadatos", CAP_AUTHOR_SEARCH: "Búsqueda por autor",
                    CAP_VIEW_ONLINE: "Visualización en línea", CAP_DOWNLOAD: "Descarga directa autorizada",
                    CAP_PUBLIC_DOMAIN: "Descarga de dominio público", CAP_LOAN: "Préstamo digital",
                    CAP_EXTERNAL: "Acceso en su web oficial", CAP_AUTH: "Requiere una cuenta",
                    CAP_CONFIG: "Requiere configuración"}

ACCESS_PUBLIC = "public"          # dominio público, descargable
ACCESS_OPEN = "open"              # descarga autorizada con licencia libre o por el titular
ACCESS_BORROW = "borrowable"      # sólo préstamo en la web oficial
ACCESS_RESTRICTED = "restricted"  # reservado a determinados usuarios en la web oficial
ACCESS_EXTERNAL = "external"      # se lee en la web de la fuente
ACCESS_NONE = "none"              # sólo ficha
ACCESS_STORE = "store"            # a la venta en una tienda
ACCESS_PENDING = "pending"        # no se ha podido confirmar que se pueda distribuir
ACCESS_BROKEN = "broken"          # enlace roto, retirado o inaccesible
ACCESS_LOCAL = "local"            # ya está en la biblioteca del usuario
ACCESS_NAMES = {ACCESS_PUBLIC: "Dominio público", ACCESS_OPEN: "Descarga directa", ACCESS_BORROW: "Préstamo",
                ACCESS_RESTRICTED: "Acceso restringido", ACCESS_EXTERNAL: "Acceso externo",
                ACCESS_NONE: "Solo catálogo", ACCESS_STORE: "Disponible en tienda", ACCESS_PENDING: "Pendiente de verificar",
                ACCESS_BROKEN: "No disponible", ACCESS_LOCAL: "En tu biblioteca"}

# Disponibilidad que ve el usuario en el buscador: clave -> (nombre, explicación, estilo de la etiqueta)
STATES = {
    "free": ("Descarga gratuita autorizada", "La fuente ofrece el archivo gratis y con autorización.", "ok"),
    "public_domain": ("Dominio público", "La obra es de dominio público según la fuente. En otros países puede ser distinto.", "ok"),
    "open_license": ("Licencia abierta", "La obra tiene una licencia que permite distribuirla.", "ok"),
    "limited": ("Acceso gratuito limitado", "Muestra, préstamo o acceso con condiciones, siempre en la web oficial.", "warn"),
    "store": ("Disponible en tienda", "Hay que conseguirla en la tienda. Aquí no se descarga.", "accent"),
    "external": ("Enlace externo", "Se consulta o se lee en la página original.", "accent"),
    "pending": ("Pendiente de verificar", "No se ha podido confirmar que se pueda distribuir: la descarga está desactivada.", "warn"),
    "unavailable": ("No disponible", "El enlace está roto, se ha retirado o no es accesible.", "err"),
    "catalog": ("Solo catálogo", "Sólo hay ficha: esta fuente no ofrece la obra.", ""),
    "local": ("En tu biblioteca", "Ya la tienes.", "ok")}
_ACCESS_STATE = {ACCESS_PUBLIC: "public_domain", ACCESS_BORROW: "limited", ACCESS_RESTRICTED: "limited", ACCESS_EXTERNAL: "external",
                 ACCESS_NONE: "catalog", ACCESS_STORE: "store", ACCESS_PENDING: "pending", ACCESS_BROKEN: "unavailable",
                 ACCESS_LOCAL: "local"}
OPEN_LICENSE = re.compile(r"(?i)creative ?commons|\bcc[ -](by|0|zero)|\bgfdl\b|gnu free|licen[cs]ia libre|^attribution\b")

# Tipo de fuente
KIND_LIBRARY, KIND_STORE, KIND_CATALOG, KIND_COMMUNITY = "library", "store", "catalog", "community"
KIND_TELEGRAM, KIND_REPOSITORY, KIND_PLUGIN, KIND_LOCAL = "telegram", "repository", "plugin", "local"
KINDS = {KIND_LIBRARY: "Biblioteca digital", KIND_STORE: "Catálogo comercial", KIND_CATALOG: "Catálogo bibliográfico",
         KIND_COMMUNITY: "Foro o comunidad", KIND_TELEGRAM: "Telegram", KIND_REPOSITORY: "Repositorio público",
         KIND_PLUGIN: "Plugin externo", KIND_LOCAL: "Biblioteca local"}

# Filtro de disponibilidad de la interfaz -> capacidades que lo cumplen
AVAILABILITY = {"download": ("Descarga directa", (CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN)),
                "public_domain": ("Dominio público", (CAP_PUBLIC_DOMAIN,)),
                "external": ("Acceso externo", (CAP_EXTERNAL,)), "loan": ("Préstamo", (CAP_LOAN,)),
                "catalog": ("Solo catálogo", ()), "config": ("Requiere configuración", (CAP_CONFIG,))}
LANGUAGE_NAMES = {"es": "Español", "en": "Inglés", "fr": "Francés", "ja": "Japonés", "de": "Alemán", "it": "Italiano",
                  "pt": "Portugués", "ca": "Catalán", "gl": "Gallego", "eu": "Euskera", "la": "Latín"}


# ------------------------------------------------------------------ datos
@dataclass
class SourceWork:
    """Una obra en una fuente. ``extra`` admite: access, content_type, year, languages, subjects, publisher,
    formats, series, volume, number, form, license, people."""
    source_id: str
    key: str
    title: str
    description: str | None = None
    author: str | None = None
    status: str | None = None
    genres: list[str] = field(default_factory=list)
    language: str | None = None        # ISO 639-1
    cover: str | None = None           # URL o ruta local
    extra: dict[str, Any] = field(default_factory=dict)
    alt_title: str | None = None
    url: str | None = None             # página pública de la obra

    @property
    def access(self) -> str:
        return self.extra.get("access") or ACCESS_NONE

    @property
    def downloadable(self) -> bool:
        return self.access in (ACCESS_PUBLIC, ACCESS_OPEN)

    @property
    def state(self) -> str:
        """Disponibilidad que se muestra (clave de STATES)."""
        if self.access == ACCESS_OPEN:
            return "open_license" if OPEN_LICENSE.search(str(self.extra.get("license") or "")) else "free"
        return _ACCESS_STATE.get(self.access, "catalog")


@dataclass
class BookFormat:
    """Un archivo ofrecido oficialmente por la fuente."""
    key: str                           # identificador estable dentro de la obra
    label: str
    url: str
    ext: str                           # .epub | .kepub.epub | .pdf | .txt | .cbz | .cbr | .cb7
    mime: str = ""
    size: int | None = None
    recommended: bool = False
    note: str = ""


@dataclass
class SearchPage:
    items: list[SourceWork]
    page: int = 1
    has_next: bool = False
    total: int | None = None


@dataclass
class ConfigField:
    key: str
    label: str
    kind: str = "text"                 # text | multi | bool | secret (se guarda cifrado)
    default: Any = None
    choices: list[tuple[str, str]] = field(default_factory=list)
    help: str = ""
    required: bool = False


# ------------------------------------------------------------------ interfaz
class Source(ABC):
    id: str = ""
    name: str = ""
    homepage: str = ""
    languages: tuple[str, ...] = ("es",)
    content_types: tuple[str, ...] = (CT_BOOK,)
    capabilities: tuple[str, ...] = (CAP_CATALOG,)
    description: str = ""
    limitations: tuple[str, ...] = ()   # en lenguaje claro
    access_method: str = ""             # API oficial, OPDS…
    terms_note: str = ""                # condiciones de uso respetadas
    version: str = "1.0"
    api_version: int = 1
    kind: str = KIND_LIBRARY            # tipo de fuente (KINDS)
    search_fields: tuple[str, ...] = () # campos que busca la propia fuente: title, author, isbn, publisher, genre, year, series, number
    free_text: bool = True              # admite buscar cualquier texto (no sólo los campos anteriores)
    has_covers: bool = True
    auth: str = ""                      # qué credencial necesita, si necesita alguna
    download_terms: str = ""            # en qué condiciones se descarga
    probe: str = ""                     # búsqueda con la que se comprueba que sigue funcionando
    config_fields: tuple[ConfigField, ...] = ()
    min_interval: float = 0.4           # segundos entre peticiones

    def __init__(self, transport=None):
        from app.sources.http import HttpClient
        self.config: dict[str, Any] = {f.key: f.default for f in self.config_fields}
        self.http = HttpClient(min_interval=self.min_interval, transport=transport)

    # --- configuración
    @property
    def requires_config(self) -> bool:
        return any(f.required for f in self.config_fields)

    def configure(self, config: dict | None) -> None:
        base = {f.key: f.default for f in self.config_fields}
        base.update({k: v for k, v in (config or {}).items() if k in base})
        self.config = base

    def is_configured(self) -> bool:
        return all(self.config.get(f.key) not in (None, "", []) for f in self.config_fields if f.required)

    def set_network(self, timeout: float, retries: int) -> None:
        self.http.configure(float(timeout), int(retries))

    def close(self) -> None:
        self.http.close()

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    # --- catálogo
    @abstractmethod
    def search_page(self, query: str = "", page: int = 1, filters: dict | None = None) -> SearchPage:
        """Búsqueda paginada. Sin texto, obras destacadas.

        ``filters``: ``languages`` (lista), ``field`` («author») y ``fields``, con los campos de ``search_fields`` que
        haya rellenado el usuario. Los que la fuente no declara los resuelve la aplicación (app/sources/query.py).
        """

    @abstractmethod
    def get_work(self, key: str) -> SourceWork:
        """Ficha completa."""

    def get_formats(self, key: str) -> list[BookFormat]:
        """Archivos descargables (vacío si sólo se puede consultar)."""
        return self.get_work(key).extra.get("formats") or []

    def download_format(self, fmt: BookFormat, dest: str | Path, progress=None, cancel_check=None) -> int:
        """Descarga el archivo en ``dest`` (reanudable). Devuelve los bytes escritos."""
        return self.http.download(fmt.url, dest, progress=progress, cancel_check=cancel_check)

    def fetch_cover(self, work: SourceWork) -> bytes | None:
        if not work.cover:
            return None
        try:
            return self.http.get_bytes(work.cover)
        except SourceHttpError as exc:
            if exc.status == 404:
                return None
            raise


BookSource = Source      # nombre equivalente para los conectores de libros
