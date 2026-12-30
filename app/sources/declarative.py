"""Fuentes declarativas: se describen con un archivo JSON o YAML (o desde la aplicación), sin programar.

Tipos: ``opds`` (OPDS 1.x o 2.0), ``feed`` (RSS o Atom), ``index`` (índice JSON/YAML o paquete ZIP de metadatos, local
o en la web) y ``folder`` (carpeta con archivos).

Seguridad: un archivo declarativo sólo contiene datos. YAML se lee con ``safe_load``; no se ejecuta nada; los archivos
que enlaza un índice deben ser direcciones http(s) o, si el índice es local, rutas relativas **dentro de su carpeta**.
"""
from __future__ import annotations

import json
import re
import shutil
import urllib.parse
import zipfile
from pathlib import Path

import yaml

from app.sources.base import (ACCESS_BORROW, ACCESS_EXTERNAL, ACCESS_NONE, ACCESS_OPEN, ACCESS_PENDING, ACCESS_PUBLIC, CAP_CATALOG,
                              CAP_DOWNLOAD, CAP_EXTERNAL, CAP_PUBLIC_DOMAIN, CONTENT_TYPES, CT_BOOK, CT_COMIC, BookFormat,
                              SearchPage, Source, SourceConfigError, SourceEmpty, SourceWork)
from app.sources.opds import RANK, FeedSource, file_type, web_url
from app.utils.files import is_within
from app.utils.text import natural_key, normalize_name

TYPES = {"opds": "Catálogo OPDS", "feed": "Canal RSS o Atom", "index": "Índice JSON, YAML o paquete de metadatos",
         "folder": "Carpeta con archivos"}
KNOWN = {"id", "name", "type", "url", "path", "homepage", "languages", "content_types", "description", "version",
         "limitations", "license", "start", "search", "author"}
LICENSES = {"public_domain": "Dominio público", "open": "Licencia libre o distribución autorizada",
            "declared": "Sólo se descargan las obras que declaran una licencia libre o dominio público",
            "external": "Sólo enlaces a la web oficial"}
FREE_LICENSE = re.compile(r"(?i)creativecommons\.org/(?:licenses|publicdomain)/|creative commons|\bcc[ -]?(?:0|by|zero)\b")
PUBLIC_DOMAIN = re.compile(r"(?i)public domain|dominio p[úu]blico|domaine public|gemeinfrei|\bcc[ -]?(?:0|zero)\b|/publicdomain/")
NOT_FREE = re.compile(r"(?i)\b(?:not|no|isn't|nicht|pas|non)\b[^.]{0,30}(?:public domain|dominio p|domaine public|gemeinfrei|creative commons)|all rights reserved|todos los derechos")


def declared_access(text: str | None) -> str:
    """Disponibilidad según el texto de licencia de una obra. Si no dice nada claro, queda pendiente de verificar."""
    if not text or NOT_FREE.search(text):
        return ACCESS_PENDING
    return ACCESS_PUBLIC if PUBLIC_DOMAIN.search(text) else ACCESS_OPEN if FREE_LICENSE.search(text) else ACCESS_PENDING
MAX_INDEX = 20 * 1024 * 1024
MAX_ITEMS = 50_000
PAGE = 48


def parse_data(raw: bytes, name: str) -> object:
    if len(raw) > MAX_INDEX:
        raise SourceConfigError("El archivo es demasiado grande (máximo 20 MB).")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SourceConfigError("El archivo debe estar guardado en UTF-8.") from exc
    try:
        return yaml.safe_load(text) if name.lower().endswith((".yaml", ".yml")) else json.loads(text)
    except json.JSONDecodeError as exc:
        raise SourceConfigError(f"JSON no válido en la línea {exc.lineno}, columna {exc.colno}: {exc.msg}.") from exc
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" en la línea {mark.line + 1}" if mark else ""
        raise SourceConfigError(f"YAML no válido{where}: {getattr(exc, 'problem', None) or exc}.") from exc
    except RecursionError as exc:
        raise SourceConfigError("El archivo tiene demasiados niveles anidados.") from exc


def load_spec(path: str | Path) -> dict:
    p = Path(path)
    data = parse_data(p.read_bytes(), p.name)
    if not isinstance(data, dict):
        raise SourceConfigError("El archivo debe contener un objeto con los datos de la fuente (id, name, type, url).")
    if "type" not in data and "items" in data:          # un índice suelto también vale como fuente
        return {"id": p.stem.lower(), "name": _s(data.get("name")) or p.stem, "type": "index", "path": p.name}
    return data


def _s(v) -> str | None:
    """Texto simple; las estructuras se descartan (evita expandir alias de YAML)."""
    return str(v).strip() or None if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None


def _list(v, field: str) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list) or len(v) > 200 or any(_s(x) is None for x in v):
        raise SourceConfigError(f"«{field}» debe ser una lista de textos.")
    return [_s(x) for x in v]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", normalize_name(name)).strip("_")[:40]if normalize_name(name) else "fuente"


def validate(spec: dict) -> dict:
    """Devuelve la definición normalizada o lanza SourceConfigError explicando qué corregir."""
    if not isinstance(spec, dict):
        raise SourceConfigError("La definición de la fuente debe ser un objeto.")
    unknown = {str(k) for k in spec} - KNOWN
    if unknown:
        raise SourceConfigError(f"Campos desconocidos: {', '.join(sorted(unknown))}. Los admitidos son: "
                                f"{', '.join(sorted(KNOWN))}.")
    out = {k: _s(spec.get(k)) or "" for k in ("name", "type", "url", "path", "homepage", "description", "start", "search",
                                              "author")}
    if not out["name"]:
        raise SourceConfigError("Falta «name»: el nombre de la fuente.")
    out["id"] = _s(spec.get("id")) or slug(out["name"])
    if not re.fullmatch(r"[a-z0-9_\-]{1,60}", out["id"]):
        raise SourceConfigError("«id» sólo puede contener letras minúsculas, números, guiones y guiones bajos.")
    if out["type"] not in TYPES:
        raise SourceConfigError(f"«type» debe ser uno de: {', '.join(TYPES)}.")
    for k in ("url", "homepage", "start", "search"):
        if out[k] and not re.match(r"(?i)https?://[^/\s]+", out[k]):
            raise SourceConfigError(f"«{k}» debe ser una dirección que empiece por http:// o https://.")
    if out["search"] and "{searchTerms}" not in out["search"]:
        raise SourceConfigError("«search» debe contener {searchTerms} donde va el texto que se busca.")
    if out["type"] in ("opds", "feed") and not out["url"]:
        raise SourceConfigError("Falta «url»: la dirección del catálogo.")
    if out["type"] == "index" and not (out["url"] or out["path"]):
        raise SourceConfigError("Falta «url» o «path»: dónde está el índice.")
    if out["type"] == "folder" and not out["path"]:
        raise SourceConfigError("Falta «path»: la carpeta.")
    out["languages"] = [l.lower().split("-")[0] for l in _list(spec.get("languages"), "languages")] or ["es"]
    bad = [l for l in out["languages"] if not re.fullmatch(r"[a-z]{2,3}", l)]
    if bad:
        raise SourceConfigError(f"Idioma no válido: «{bad[0]}». Usa códigos como es, en, fr o ja.")
    out["content_types"] = _list(spec.get("content_types"), "content_types") or [CT_BOOK]
    bad = [c for c in out["content_types"] if c not in CONTENT_TYPES]
    if bad:
        raise SourceConfigError(f"Tipo de contenido desconocido: «{bad[0]}». Usa: {', '.join(CONTENT_TYPES)}.")
    out["license"] = _s(spec.get("license")) or "open"
    if out["license"] not in LICENSES:
        raise SourceConfigError(f"«license» debe ser uno de: {', '.join(LICENSES)}.")
    out["limitations"] = _list(spec.get("limitations"), "limitations")
    out["version"] = _s(spec.get("version")) or "1.0"
    return out


class _Declared(Source):
    """Rellena los datos comunes a partir de la definición."""

    def __init__(self, spec: dict, base: Path | None, transport=None):
        self.spec, self.base = spec, base
        self.id, self.name, self.homepage = spec["id"], spec["name"], spec["homepage"] or spec["url"]
        self.languages, self.content_types = tuple(spec["languages"]), tuple(spec["content_types"])
        self.description = spec["description"] or TYPES[spec["type"]]
        self.version, self.limitations = spec["version"], tuple(spec["limitations"])
        self.access_method = TYPES[spec["type"]]
        self.terms_note = LICENSES[spec["license"]] + " (según quien configuró la fuente)."
        self.capabilities = {"public_domain": (CAP_CATALOG, CAP_DOWNLOAD, CAP_PUBLIC_DOMAIN), "open": (CAP_CATALOG, CAP_DOWNLOAD),
                             "declared": (CAP_CATALOG, CAP_DOWNLOAD, CAP_EXTERNAL), "external": (CAP_CATALOG, CAP_EXTERNAL)}[spec["license"]]
        super().__init__(transport)

    def _access(self, declared: str | None, has_files: bool, url: str | None) -> str:
        if self.spec["license"] == "external":
            has_files = False
        if declared == "borrowable":
            return ACCESS_BORROW
        if has_files and self.spec["license"] == "declared":
            return {"public": ACCESS_PUBLIC, "open": ACCESS_OPEN}.get(declared or "", ACCESS_PENDING)
        if has_files:
            return ACCESS_PUBLIC if declared == "public" or self.spec["license"] == "public_domain" else ACCESS_OPEN
        return ACCESS_EXTERNAL if url else ACCESS_NONE

    def _local(self, value: str) -> Path:
        """Ruta de la definición. Las relativas no pueden salir de la carpeta donde está la definición."""
        p = Path(value)
        if self.base is not None and not p.is_absolute():
            full = (self.base / p).resolve()
            if not is_within(full, self.base):
                raise SourceConfigError("La ruta sale de la carpeta de la fuente.")
            return full
        return p


class DeclaredFeed(_Declared, FeedSource):
    def __init__(self, spec, base=None, transport=None):
        self.url, self.start, self.search_template = spec["url"], spec["start"], spec["search"]
        self.public_domain = spec["license"] == "public_domain"
        super().__init__(spec, base, transport)

    def _finish(self, w, links):
        w = super()._finish(w, links)
        if self.spec["license"] == "external" and w.extra["formats"]:
            w.extra.update(formats=[], access=ACCESS_EXTERNAL if w.url else ACCESS_NONE)
        elif self.spec["license"] == "declared" and w.extra["formats"]:
            access = declared_access(w.extra.get("license"))
            w.extra.update(access=access, formats=[] if access == ACCESS_PENDING else w.extra["formats"])
        return w


class _LocalList(_Declared):
    """Búsqueda y paginación sobre una lista en memoria."""

    def works(self) -> list[SourceWork]:
        raise NotImplementedError

    def search_page(self, query="", page=1, filters=None) -> SearchPage:
        filters = filters or {}
        terms = normalize_name(query).split()
        langs = set(filters.get("languages") or [])
        out = []
        for w in self.works():
            hay = normalize_name((w.author or "") if filters.get("field") == "author" else
                                 " ".join([w.title, w.author or "", w.extra.get("series") or "", *w.genres]))
            if all(t in hay for t in terms) and (not langs or not w.language or w.language in langs):
                out.append(w)
        a = (page - 1) * PAGE
        return SearchPage(out[a:a + PAGE], page, a + PAGE < len(out), len(out))

    def get_work(self, key: str) -> SourceWork:
        w = next((w for w in self.works() if w.key == key), None)
        if w is None:
            raise SourceEmpty("La obra ya no está en el índice.")
        return w


class IndexSource(_LocalList):
    """Índice propio en JSON o YAML: ``{"name": …, "items": [{"title": …, "files": [{"url": …}]}]}``."""

    def __init__(self, spec, base=None, transport=None):
        super().__init__(spec, base, transport)
        self._works: list[SourceWork] | None = None
        self._stamp = None

    def works(self) -> list[SourceWork]:
        if self.spec["url"]:
            if self._works is None:
                raw = self.http.get_bytes(self.spec["url"])
                name = urllib.parse.urlsplit(self.spec["url"]).path
                self._works = self._parse(parse_data(raw, name), None)
            return self._works
        path = self._local(self.spec["path"])
        if not path.is_file():
            raise SourceConfigError(f"No se encuentra el índice: {path}")
        stamp = path.stat().st_mtime_ns
        if self._works is None or stamp != self._stamp:
            if path.suffix.lower() == ".zip":
                self._works = self._package(path)
            else:
                self._works = self._parse(parse_data(path.read_bytes(), path.name), path.parent)
            self._stamp = stamp
        return self._works

    def _package(self, path: Path) -> list[SourceWork]:
        """Paquete de metadatos: ZIP con un índice y sus portadas. No se extrae nada."""
        from app.formats.archives import ArchiveError, open_zip
        try:
            with open_zip(path) as zf:
                name = next((n for n in zf.namelist() if re.fullmatch(r"(?i)(indice|index|metadata)\.(json|ya?ml)", n)), None)
                if name is None:
                    raise SourceConfigError("El paquete no contiene un archivo indice.json o indice.yaml en su raíz.")
                if zf.getinfo(name).file_size > MAX_INDEX:
                    raise SourceConfigError("El índice del paquete es demasiado grande.")
                works = self._parse(parse_data(zf.read(name), name), None)
                members = set(zf.namelist())
        except (ArchiveError, zipfile.BadZipFile) as exc:
            raise SourceConfigError(str(exc)) from exc
        for w in works:
            c = w.extra.pop("_cover", None)
            if c and not w.cover and c in members:
                w.cover = f"zip:{c}"
        return works

    def _parse(self, data, folder: Path | None) -> list[SourceWork]:
        items = data.get("items") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise SourceConfigError("El índice debe tener una lista «items» con las obras.")
        if len(items) > MAX_ITEMS:
            raise SourceConfigError(f"El índice tiene demasiadas obras (máximo {MAX_ITEMS}).")
        base_url = self.spec["url"]
        out = []
        for i, it in enumerate(items, 1):
            if not isinstance(it, dict) or not _s(it.get("title")):
                raise SourceConfigError(f"Obra {i}: falta «title».")

            def resolve(value: str | None, what: str) -> str | None:
                if not value:
                    return None
                if web_url(value):
                    return value
                if base_url:
                    return web_url(urllib.parse.urljoin(base_url, value))
                if re.match(r"(?i)^([a-z][a-z0-9+.\-]*:|[\\/])", value):
                    raise SourceConfigError(f"Obra {i} («{it['title']}»): {what} debe ser una dirección http(s) o una ruta "
                                            "relativa a la carpeta del índice.")
                if folder is None:
                    return None
                p = (folder / value).resolve()
                if not is_within(p, folder):
                    raise SourceConfigError(f"Obra {i} («{it['title']}»): {what} sale de la carpeta del índice.")
                return str(p)

            formats = []
            files = it.get("files") or []
            if not isinstance(files, list):
                raise SourceConfigError(f"Obra {i}: «files» debe ser una lista.")
            for f in files[:50]:
                f = {"url": f} if isinstance(f, str) else f
                loc = resolve(_s(f.get("url")) if isinstance(f, dict) else None, "el archivo")
                if not loc:
                    raise SourceConfigError(f"Obra {i} («{it['title']}»): cada archivo necesita «url».")
                t = file_type(loc if web_url(loc) else Path(loc).as_uri(), _s(f.get("type")) or "")
                if t is None:
                    raise SourceConfigError(f"Obra {i} («{it['title']}»): formato de archivo no compatible ({loc}).")
                size = f.get("size")
                formats.append(BookFormat(f"{len(formats)}{t[0]}", _s(f.get("label")) or t[1], loc, t[0],
                                          size=size if isinstance(size, int) else None))
            formats.sort(key=lambda f: RANK.index(f.ext))
            if formats:
                formats[0].recommended = True
            url = web_url(_s(it.get("url")))
            access = self._access(_s(it.get("access")), bool(formats), url)
            authors = _list(it.get("author") or it.get("authors"), "author")
            nums = {k: float(it[k]) for k in ("volume", "number") if isinstance(it.get(k), (int, float))}
            lang = (_s(it.get("language")) or "").split("-")[0].lower() or None
            ct = _s(it.get("content_type"))
            cover = _s(it.get("cover"))
            w = SourceWork(self.id, _s(it.get("id")) or f"{i}:{_s(it['title'])}", _s(it["title"]), _s(it.get("description")),
                           ", ".join(authors) or None, genres=_list(it.get("subjects"), "subjects"), language=lang,
                           cover=resolve(cover, "la portada"), url=url,
                           extra={"access": access, "formats": formats if access in (ACCESS_PUBLIC, ACCESS_OPEN) else [],
                                  "year": _s(it.get("year")), "publisher": _s(it.get("publisher")), "isbn": _s(it.get("isbn")),
                                  "series": _s(it.get("series")), "content_type": ct if ct in CONTENT_TYPES else
                                  self.content_types[0], "languages": [lang] if lang else [], **nums})
            if cover and folder is None and not base_url:
                w.extra["_cover"] = cover
            out.append(w)
        return out

    def fetch_cover(self, w: SourceWork) -> bytes | None:
        if not w.cover:
            return None
        if w.cover.startswith("zip:"):
            with zipfile.ZipFile(self._local(self.spec["path"])) as zf:
                info = zf.getinfo(w.cover[4:])
                return zf.read(info) if info.file_size < 30_000_000 else None
        if web_url(w.cover):
            return super().fetch_cover(w)
        p = Path(w.cover)
        return p.read_bytes() if p.is_file() and p.stat().st_size < 30_000_000 else None

    def download_format(self, fmt, dest, progress=None, cancel_check=None) -> int:
        if web_url(fmt.url):
            return super().download_format(fmt, dest, progress, cancel_check)
        return _copy(fmt.url, dest)


def _copy(src: str, dest) -> int:
    if not Path(src).is_file():
        raise SourceEmpty(f"No se encuentra el archivo: {src}")
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    return Path(dest).stat().st_size


class FolderSource(_LocalList):
    """Carpeta (local o de red) con libros y cómics: se consulta como catálogo y se copia lo que se elija."""

    def works(self) -> list[SourceWork]:
        from app.services.importer import COMIC_EXTS, EXTS
        from app.utils.naming import guess
        root = self._local(self.spec["path"])
        if not root.is_dir():
            raise SourceConfigError(f"No se encuentra la carpeta: {root}")
        out = []
        for i, f in enumerate(sorted((f for f in root.rglob("*") if f.suffix.lower() in EXTS and f.is_file()),
                                     key=lambda f: natural_key(str(f)))):
            if i >= MAX_ITEMS:
                break
            comic = f.suffix.lower() in COMIC_EXTS
            g = guess(f, comic)
            ext = ".kepub.epub" if f.name.lower().endswith(".kepub.epub") else f.suffix.lower()
            fmt = BookFormat("file", ext[1:].upper(), str(f), ext, size=f.stat().st_size, recommended=True)
            out.append(SourceWork(self.id, f.relative_to(root).as_posix(), g["title"],
                                  author=", ".join(n for _r, n in g.get("people") or []) or None,
                                  extra={"access": self._access(None, True, None), "formats": [fmt], "series": g.get("series"),
                                         "content_type": CT_COMIC if comic else CT_BOOK, "year": g.get("pub_date"),
                                         **{k: g[k] for k in ("volume", "number") if k in g}}))
        return out

    def fetch_cover(self, w: SourceWork) -> bytes | None:
        return None

    def download_format(self, fmt, dest, progress=None, cancel_check=None) -> int:
        return _copy(fmt.url, dest)


def build_source(spec: dict, base: Path | None = None, transport=None) -> Source:
    """Crea la fuente a partir de su definición (validándola)."""
    s = validate(spec)
    cls = {"opds": DeclaredFeed, "feed": DeclaredFeed, "index": IndexSource, "folder": FolderSource}[s["type"]]
    return cls(s, Path(base).resolve() if base else None, transport)
