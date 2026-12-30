"""Registro de fuentes: conectores incluidos, conectores externos (plugins), estado y búsqueda global."""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import logging
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.core import secrets
from app.sources.base import (AVAILABILITY, CAP_AUTHOR_SEARCH, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN, CT_BOOK, KIND_COMMUNITY, KIND_LOCAL,
                              KIND_PLUGIN, KIND_TELEGRAM, Source, SourceBlocked, SourceEmpty, SourceError, SourceHttpError,
                              SourceUnavailable, SourceWork)
from app.sources.declarative import build_source, load_spec
from app.sources.query import SearchQuery, same_person
from app.utils.text import sort_title

log = logging.getLogger(__name__)

STATUS_AVAILABLE = "available"
STATUS_ERROR = "error"
STATUS_DISABLED = "disabled"
STATUS_NEEDS_CONFIG = "needs_config"
STATUS_LIMITED = "limited"            # funciona, con limitaciones declaradas (p. ej. sólo ficha)
STATUS_RATE_LIMITED = "rate_limited"  # 429: la fuente pide esperar
STATUS_CONNECTION = "connection"      # sin conexión / tiempo de espera
STATUS_BLOCKED = "blocked"            # 401/403/410 o protección anti-bots
STATUS_NAMES = {STATUS_AVAILABLE: "Disponible", STATUS_LIMITED: "Disponible con limitaciones",
                STATUS_RATE_LIMITED: "Limitada temporalmente", STATUS_CONNECTION: "Error de conexión",
                STATUS_BLOCKED: "Bloqueada por el servicio", STATUS_ERROR: "Con errores",
                STATUS_DISABLED: "Desactivada", STATUS_NEEDS_CONFIG: "Pendiente de configuración"}
OK_STATUSES = (STATUS_AVAILABLE, STATUS_LIMITED)

# Grupos de idioma del gestor de fuentes
LANGUAGE_GROUPS = [("es", "Español"), ("en", "Inglés"), ("fr", "Francés"), ("ja", "Japonés"), ("other", "Otros idiomas"),
                   ("multi", "Multiidioma")]


def classify_error(exc: BaseException) -> str:
    """Estado real a partir de un fallo de la fuente."""
    if isinstance(exc, SourceBlocked):
        return STATUS_BLOCKED
    if isinstance(exc, SourceHttpError):
        if exc.status == 429:
            return STATUS_RATE_LIMITED
        if exc.status in (401, 403, 410, 451):
            return STATUS_BLOCKED
        if exc.status >= 500:
            return STATUS_CONNECTION
        return STATUS_ERROR
    if isinstance(exc, SourceUnavailable):
        return STATUS_CONNECTION
    return STATUS_ERROR


def source_language_groups(src) -> list[str]:
    """Grupos de idioma en los que aparece una fuente (sólo los idiomas que declara)."""
    langs = {l.split("-")[0] for l in getattr(src, "languages", ())}
    groups = []
    for code in ("es", "en", "fr", "ja"):
        if code in langs:
            groups.append(code)
    if langs - {"es", "en", "fr", "ja"}:
        groups.append("other")
    if len(langs) > 1:
        groups.append("multi")
    return groups


def same_work(a: SourceWork, b: SourceWork) -> bool:
    """Misma obra en dos fuentes: mismo título normalizado, misma familia (libro/cómic) y autores compatibles."""
    if sort_title(a.title) != sort_title(b.title):
        return False
    ta, tb = a.extra.get("content_type"), b.extra.get("content_type")
    if ta and tb and (ta == CT_BOOK) != (tb == CT_BOOK):
        return False
    return same_person(a.author or "", b.author or "")


@dataclass
class GlobalSearchResult:
    query: str
    items: list[SourceWork] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)       # id fuente -> mensaje
    counts: dict[str, int] = field(default_factory=dict)       # id fuente -> resultados
    has_next: dict[str, bool] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)      # fuentes no consultadas (no admiten el filtro)
    elapsed: float = 0.0


def merge_results(groups: list[list[SourceWork]]) -> list[SourceWork]:
    """Une resultados de varias fuentes sin duplicados.

    Dentro de una misma fuente se descartan claves repetidas. Entre fuentes, las obras con el mismo
    título normalizado se agrupan: la primera queda como principal y las demás se guardan en
    ``extra["alternatives"]`` para poder elegir la fuente en la ficha.
    """
    for items in groups:
        for m in items:                      # la lista se vuelve a unir cada vez que responde una fuente
            m.extra.pop("alternatives", None)
            m.extra.pop("possible_matches", None)
    out: list[SourceWork] = []
    by_title: dict[str, list[SourceWork]] = {}
    seen: set[tuple[str, str]] = set()
    for items in groups:
        for m in items:
            if (m.source_id, m.key) in seen:
                continue
            seen.add((m.source_id, m.key))
            t = sort_title(m.title)
            if m.extra.get("post"):              # una publicación de un foro no es una edición de la obra
                out.append(m)
                continue
            mains = by_title.setdefault(t, [])
            merged = False
            for main in mains:
                if main.source_id == m.source_id:
                    continue
                if same_work(main, m):
                    main.extra.setdefault("alternatives", []).append(m)
                    merged = True
                    break
                # Mismo título pero obra posiblemente distinta: no se fusiona, sólo se señala
                main.extra.setdefault("possible_matches", []).append(m)
                m.extra.setdefault("possible_matches", []).append(main)
            if not merged:
                mains.append(m)
                out.append(m)
    return out


PLUGIN_API_VERSION = 1   # versión de la interfaz de conectores que entiende esta versión de Libros & Cómics Desktop


class SourceRegistry:
    def __init__(self, state_repo=None, settings=None):
        self._sources: dict[str, Source] = {}
        self.origins: dict[str, str] = {}          # id -> "incluido" o ruta del archivo del conector
        self.load_errors: list[str] = []
        self.state_repo, self.settings = state_repo, settings
        self.untrusted: list[Path] = []            # conectores .py pendientes de autorización
        self._health: dict[str, tuple[str | None, float]] = {}   # id -> (último error, momento)
        self._kind: dict[str, str] = {}                            # id -> estado del último fallo

    # ------------------------------------------------------------------ registro
    def register(self, source: Source, origin: str = "incluido") -> None:
        if not isinstance(source, Source):
            raise TypeError("El conector debe heredar de Source")
        if int(getattr(source, "api_version", 1)) > PLUGIN_API_VERSION:
            raise ValueError(f"El conector «{source.id}» necesita una versión más reciente de Libros & Cómics Desktop "
                             f"(interfaz {source.api_version}, compatible hasta {PLUGIN_API_VERSION}).")
        if not getattr(source, "id", "") or not getattr(source, "name", ""):
            raise ValueError("El conector debe declarar «id» y «name».")
        self._sources[source.id] = source
        self.origins[source.id] = origin
        if self.state_repo is not None:
            st = self.state_repo.get(source.id)
            source.configure(self._open_config(source, st.get("config") or {}))
            if st.get("last_error"):
                self._health[source.id] = (st["last_error"], st.get("checked_at") or 0)
                if st.get("status") in STATUS_NAMES:
                    self._kind[source.id] = st["status"]
        log.info("Fuente registrada: %s (%s)", source.name, source.id)

    @staticmethod
    def _secret_keys(source: Source) -> set[str]:
        return {f.key for f in source.config_fields if f.kind == "secret"}

    def _open_config(self, source: Source, stored: dict) -> dict:
        keys = self._secret_keys(source)
        return {k: secrets.reveal(v) if k in keys else v for k, v in stored.items()}

    def kind_of(self, source_id: str) -> str:
        """Tipo de la fuente. Las que no vienen con la aplicación son plugins, salvo que declaren otro tipo."""
        s = self.get(source_id)
        if s is None:
            return KIND_PLUGIN
        return KIND_PLUGIN if self.origins.get(source_id) != "incluido" and s.kind == Source.kind else s.kind

    def get(self, source_id: str) -> Source | None:
        return self._sources.get(source_id)

    def all(self) -> list[Source]:
        return list(self._sources.values())

    def select(self, only_enabled: bool = False, content_type: str | None = None, language: str | None = None,
               availability: str | None = None, text: str = "", kind: str | None = None) -> list[Source]:
        """Fuentes que cumplen todos los filtros. ``language`` es un grupo de LANGUAGE_GROUPS."""
        out = []
        for s in self._sources.values():
            if only_enabled and not self.is_enabled(s.id):
                continue
            if kind and self.kind_of(s.id) != kind and not (kind == KIND_PLUGIN and self.origins.get(s.id) != "incluido"):
                continue
            if content_type and content_type not in s.content_types:
                continue
            if language and language not in source_language_groups(s):
                continue
            if availability:
                caps = AVAILABILITY[availability][1]
                if caps and not set(caps) & set(s.capabilities):
                    continue
                if availability == "catalog" and {CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN} & set(s.capabilities):
                    continue
            if text and text.casefold() not in f"{s.name} {s.description} {s.homepage}".casefold():
                continue
            out.append(s)
        return out

    def load_builtin(self) -> None:
        """Conectores incluidos: se importan como módulos normales (funciona también en el ejecutable)."""
        from app.sources.plugins import BUILTIN
        for name in BUILTIN:
            try:
                mod = importlib.import_module(f"app.sources.plugins.{name}")
                for src in getattr(mod, "SOURCES", None) or [getattr(mod, "SOURCE", None)]:
                    if src is not None:
                        self.register(src)
            except Exception as exc:  # noqa: BLE001
                self.load_errors.append(f"{name}: {exc}")
                log.exception("No se pudo cargar el conector incluido %s", name)

    def load_plugins(self, folder: Path) -> None:
        """Carga las fuentes de la carpeta de plugins.

        Los archivos ``.json``/``.yaml`` son declarativos: sólo describen un catálogo y se cargan siempre. Los ``.py``
        son programas con los mismos permisos que el usuario, así que no se ejecutan hasta que éste los autoriza;
        la autorización vale para ese contenido exacto (SHA-256) y caduca si el archivo cambia.
        """
        self.untrusted.clear()
        if not Path(folder).is_dir():
            return
        for f in sorted(Path(folder).iterdir()):
            if f.name.startswith(("_", ".")) or not f.is_file():
                continue
            try:
                if f.suffix.lower() in (".json", ".yaml", ".yml"):
                    src = build_source(load_spec(f), base=f.parent)
                elif f.suffix.lower() == ".py":
                    if not self.is_trusted(f):
                        self.untrusted.append(f)
                        continue
                    spec = importlib.util.spec_from_file_location(f"libroscomics_plugin_{f.stem}", f)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    src = getattr(mod, "SOURCE", None)
                    if src is None:
                        raise ValueError("no define la variable SOURCE")
                else:
                    continue
                if src.id in self._sources:
                    raise ValueError(f"ya existe una fuente con el identificador «{src.id}»")
                self.register(src, str(f))
            except Exception as exc:  # noqa: BLE001 — un conector defectuoso no impide arrancar
                self.load_errors.append(f"{f.name}: {exc}")
                log.exception("No se pudo cargar el conector %s", f)

    @staticmethod
    def _digest(f: Path) -> str:
        return hashlib.sha256(Path(f).read_bytes()).hexdigest()

    def is_trusted(self, f: Path) -> bool:
        return self.settings is not None and self._digest(f) in (self.settings.get("trusted_plugins") or [])

    def trust(self, f: Path) -> None:
        """El usuario autoriza la ejecución de este conector (sólo de su contenido actual)."""
        self.settings.set("trusted_plugins", sorted({*(self.settings.get("trusted_plugins") or []), self._digest(f)}))

    def load_user_sources(self) -> None:
        """Fuentes añadidas por el usuario desde la aplicación (OPDS, RSS/Atom, índices y carpetas)."""
        for row in self.state_repo.user_sources() if self.state_repo else []:
            try:
                self.register(build_source(row["definition"]), "usuario")
            except Exception as exc:  # noqa: BLE001
                self.load_errors.append(f"{row['id']}: {exc}")
                log.exception("Fuente del usuario no válida: %s", row["id"])

    def unregister(self, source_id: str) -> bool:
        """Descarga un conector externo (los incluidos no se pueden descargar)."""
        if self.origins.get(source_id, "incluido") == "incluido" or source_id not in self._sources:
            return False
        src = self._sources.pop(source_id)
        self.origins.pop(source_id, None)
        try:
            src.close()
        except Exception:  # noqa: BLE001
            log.exception("Error al cerrar el conector %s", source_id)
        return True

    def reload_plugins(self, folder: Path) -> None:
        for sid in [k for k, v in self.origins.items() if v != "incluido"]:
            self.unregister(sid)
        self.load_errors.clear()
        self.load_plugins(folder)
        self.load_user_sources()

    # ------------------------------------------------------------------ estado
    def is_enabled(self, source_id: str) -> bool:
        if self.state_repo is None:
            return True
        return bool(self.state_repo.get(source_id).get("enabled", True))

    def set_enabled(self, source_id: str, enabled: bool) -> None:
        s = self.get(source_id)
        if s and self.state_repo is not None:
            self.state_repo.save(s.id, s.name, enabled=enabled)

    def set_group_enabled(self, source_ids: list[str], enabled: bool) -> int:
        """Activa o desactiva un grupo de fuentes. Devuelve cuántas cambiaron."""
        n = 0
        for sid in source_ids:
            if self.get(sid) is not None and self.is_enabled(sid) != enabled:
                self.set_enabled(sid, enabled)
                n += 1
        return n

    def counts_by_language(self) -> dict[str, int]:
        out = {k: 0 for k, _n in LANGUAGE_GROUPS}
        for s in self.all():
            for g in source_language_groups(s):
                out[g] += 1
        return out

    def active_count(self) -> int:
        return sum(1 for s in self.all() if self.is_enabled(s.id))

    def save_config(self, source_id: str, config: dict) -> None:
        s = self.get(source_id)
        if not s:
            return
        s.configure(config)
        if self.state_repo is not None:
            keys = self._secret_keys(s)
            self.state_repo.save(s.id, s.name, config={k: secrets.protect(v) if k in keys and v else v for k, v in s.config.items()})

    def status(self, source_id: str) -> str:
        s = self.get(source_id)
        if s is None:
            return STATUS_ERROR
        if not self.is_enabled(source_id):
            return STATUS_DISABLED
        if s.requires_config and not s.is_configured():
            return STATUS_NEEDS_CONFIG
        err, _t = self._health.get(source_id, (None, 0))
        if err:
            return self._kind.get(source_id, STATUS_ERROR)
        if s.kind != KIND_LOCAL and not {CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN} & set(s.capabilities):
            return STATUS_LIMITED
        return STATUS_AVAILABLE

    def checked_at(self, source_id: str) -> float:
        """Momento de la última operación real con la fuente (0 si nunca se ha usado)."""
        return self._health.get(source_id, (None, 0))[1] or 0

    def last_error(self, source_id: str) -> str | None:
        return self._health.get(source_id, (None, 0))[0]

    def report(self, source_id: str, error: str | None, exc: BaseException | None = None) -> None:
        """Registra el resultado de la última operación con una fuente (y su estado real)."""
        now = time.time()
        self._health[source_id] = (error, now)
        kind = classify_error(exc) if (error and exc is not None) else (STATUS_ERROR if error else STATUS_AVAILABLE)
        if error:
            self._kind[source_id] = kind
        else:
            self._kind.pop(source_id, None)
        s = self.get(source_id)
        if s and self.state_repo is not None:
            try:
                self.state_repo.save(s.id, s.name, status=kind, last_error=error, checked_at=now)
            except Exception:  # noqa: BLE001
                log.exception("No se pudo guardar el estado de la fuente")

    def set_network(self, timeout: float, retries: int, max_mb: int = 0) -> None:
        for s in self._sources.values():
            s.set_network(timeout, retries)
            s.http.max_bytes = int(max_mb) * 1024**2

    def usable(self, source_id: str) -> bool:
        return self.status(source_id) not in (STATUS_DISABLED, STATUS_NEEDS_CONFIG)

    # ------------------------------------------------------------------ búsqueda
    def search_one(self, source_id: str, query: str, page: int = 1, filters: dict | None = None):
        s = self.get(source_id)
        if s is None:
            raise SourceError("Fuente desconocida")
        try:
            res = s.search_page(query, page, filters)
        except SourceError as exc:
            self.report(source_id, str(exc), exc)
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Fallo inesperado en la fuente %s", source_id)
            self.report(source_id, f"{type(exc).__name__}: {exc}", exc)
            raise SourceError(f"Error inesperado en {s.name}: {exc}") from exc
        self.report(source_id, None)
        return res

    def check(self, source_id: str, links=None) -> tuple[bool, str]:
        """Prueba una fuente de verdad: busca, revisa que los datos tengan sentido y sigue un enlace de muestra.

        Una respuesta correcta pero vacía, o con fichas sin título, suele indicar que el servicio cambió su estructura.
        ``links`` es un LinkChecker; sin él no se comprueban enlaces.
        """
        s = self.get(source_id)
        if s is None:
            return False, "Fuente desconocida"
        t0 = time.monotonic()
        self._clear_cache(s)
        try:
            res = self.search_one(source_id, s.probe, 1)
            if not res.items and s.kind not in (KIND_LOCAL, KIND_TELEGRAM, KIND_COMMUNITY, KIND_PLUGIN) and self.origins.get(source_id) == "incluido":
                raise SourceEmpty("Responde, pero sin resultados: puede haber cambiado su estructura.")
            if any(not w.title or not w.key for w in res.items):
                raise SourceEmpty("Devuelve fichas incompletas: puede haber cambiado su estructura.")
        except SourceError as exc:
            self.report(source_id, str(exc), exc)
            return False, f"{STATUS_NAMES.get(self.status(source_id), 'Error')}: {exc}"
        secs, note = time.monotonic() - t0, ""
        sample = next((w for w in res.items if (w.url or "").startswith("http")), None) if links is not None and s.kind != KIND_LOCAL else None
        if sample is not None:
            rep = links.check(sample.url)
            note = " · enlaces correctos" if rep.status == "ok" else " · sus enlaces se abren en el navegador" if rep.status == "blocked" else \
                f" · enlace de muestra: {rep.detail}"
            if rep.status in ("gone", "dangerous"):
                self.report(source_id, f"Enlace roto en los resultados: {rep.detail}", SourceEmpty(rep.detail))
                return False, f"Con errores: {rep.detail}"
        return True, f"{STATUS_NAMES.get(self.status(source_id))} · responde en {secs:.1f} s ({len(res.items)} resultados de muestra){note}"

    @staticmethod
    def _clear_cache(s: Source) -> None:
        if hasattr(s.http, "clear_cache"):
            s.http.clear_cache()

    def global_search(self, query: str, source_ids: list[str] | None = None, page: int = 1,
                      timeout: float = 45.0, filters: dict | None = None,
                      on_partial: Callable[[str, list[SourceWork] | None, str | None], None] | None = None,
                      cancel: threading.Event | None = None, sq: SearchQuery | None = None) -> GlobalSearchResult:
        """Busca en varias fuentes a la vez. Una fuente lenta, bloqueada o con errores no detiene al resto.

        ``on_partial(id, items, error)`` se llama en cuanto responde cada fuente (resultados progresivos).
        ``cancel`` permite abandonar la búsqueda: las fuentes pendientes se descartan.
        ``sq`` es una búsqueda por campos: a cada fuente se le pide lo que sabe buscar y el resto se comprueba aquí.
        Con ``filters['content_types']`` o ``filters['languages']`` sólo se consultan las fuentes compatibles.
        """
        t0 = time.monotonic()
        filters = dict(filters or {})
        types = filters.get("content_types") or None
        ids = source_ids or [s.id for s in self.all()]
        res = GlobalSearchResult(query)
        runnable, plans = [], {}
        for sid in ids:
            src = self.get(sid)
            if src is None:
                res.errors[sid] = "Fuente desconocida"
                continue
            if types and not set(getattr(src, "content_types", ())) & set(types):
                continue
            if filters.get("field") == "author" and query.strip() and not src.has(CAP_AUTHOR_SEARCH):
                res.skipped[sid] = "no permite buscar por autor"
                continue
            st = self.status(sid)
            if st == STATUS_DISABLED:
                res.errors[sid] = "Deshabilitada"
            elif st == STATUS_NEEDS_CONFIG:
                res.errors[sid] = "Pendiente de configuración"
            else:
                text, own, why = sq.plan(src) if sq else (query, {}, None)
                if why:
                    res.skipped[sid] = why
                    continue
                plans[sid] = (text, {**filters, **own})
                runnable.append(sid)
        groups: dict[str, list[SourceWork]] = {}
        if runnable:
            ex = ThreadPoolExecutor(max_workers=min(10, len(runnable)))
            futs = {ex.submit(self.search_one, sid, plans[sid][0], page, plans[sid][1]): sid for sid in runnable}
            pending = set(futs)
            deadline = time.monotonic() + timeout
            while pending:
                if cancel is not None and cancel.is_set():
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                done, pending = wait(pending, timeout=min(0.25, left), return_when=FIRST_COMPLETED)
                for f in done:
                    sid = futs[f]
                    try:
                        sp = f.result()
                        items = [w for w in sp.items if sq.matches(w, self.get(sid).kind)] if sq else sp.items
                        groups[sid] = items
                        res.counts[sid] = len(items)
                        res.has_next[sid] = sp.has_next
                        if on_partial:
                            on_partial(sid, items, None)
                    except Exception as exc:  # noqa: BLE001
                        res.errors[sid] = str(exc)
                        if on_partial:
                            on_partial(sid, None, str(exc))
            for f in pending:
                sid = futs[f]
                if cancel is not None and cancel.is_set():
                    res.errors[sid] = "Búsqueda cancelada"
                else:
                    res.errors[sid] = f"Sin respuesta en {timeout:.0f} s"
                    self.report(sid, res.errors[sid], SourceUnavailable(res.errors[sid]))
            ex.shutdown(wait=False, cancel_futures=True)
        res.items = merge_results([groups[s] for s in runnable if s in groups])
        res.elapsed = time.monotonic() - t0
        return res
