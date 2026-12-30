"""Lectura de libros EPUB (2 y 3) sin dependencias externas.

* ``inspect_epub``: metadatos (título, autor, idioma, descripción, editorial, fecha), portada, orden de
  lectura (spine) e índice (nav de EPUB 3 o NCX de EPUB 2).
* ``verify_book``: comprobación de integridad de un archivo descargado (EPUB, PDF, TXT, AZW3/MOBI).
* ``EpubBook``: acceso a los documentos XHTML y recursos para el lector integrado.
"""
from __future__ import annotations

import html
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "x": "http://www.w3.org/1999/xhtml",
    "epub": "http://www.idpf.org/2007/ops",
}
BOOK_EXTS = (".epub", ".pdf", ".txt", ".azw3", ".mobi")


class BookError(Exception):
    """El archivo no es un libro válido o está dañado."""


@dataclass
class TocEntry:
    title: str
    href: str            # ruta dentro del EPUB (sin fragmento)
    fragment: str = ""
    level: int = 0


@dataclass
class EpubInfo:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    language: str | None = None
    description: str | None = None
    publisher: str | None = None
    date: str | None = None
    subjects: list[str] = field(default_factory=list)
    identifier: str | None = None
    cover_member: str | None = None
    spine: list[str] = field(default_factory=list)
    toc: list[TocEntry] = field(default_factory=list)
    opf_path: str = ""
    version: str = ""

    @property
    def author(self) -> str | None:
        return ", ".join(self.authors) or None


def _strip_html(text: str | None) -> str | None:
    if not text:
        return None
    t = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n\n", t).strip()
    return t or None


def _parse_xml(data: bytes, what: str) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise BookError(f"{what} no es XML válido: {exc}") from exc


def _resolve(base: str, href: str) -> str:
    href = unquote(href.split("#", 1)[0])
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), href)) if href else base


def _opf_path(zf: zipfile.ZipFile) -> str:
    try:
        data = zf.read("META-INF/container.xml")
    except KeyError as exc:
        raise BookError("Falta META-INF/container.xml: no es un EPUB válido.") from exc
    root = _parse_xml(data, "container.xml")
    rf = root.find(".//c:rootfile", NS)
    if rf is None or not rf.get("full-path"):
        raise BookError("container.xml no indica el paquete OPF.")
    return rf.get("full-path")


def inspect_epub(path: str | Path) -> EpubInfo:
    path = Path(path)
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BookError(f"El archivo no es un EPUB (ZIP) válido: {exc}") from exc
    with zf:
        opf = _opf_path(zf)
        try:
            root = _parse_xml(zf.read(opf), "El paquete OPF")
        except KeyError as exc:
            raise BookError(f"Falta el paquete OPF ({opf}).") from exc
        info = EpubInfo(opf_path=opf, version=root.get("version", ""))
        md = root.find("opf:metadata", NS)
        if md is None:
            md = ET.Element("metadata")

        def texts(tag):
            return [(e.text or "").strip() for e in md.findall(f"dc:{tag}", NS) if (e.text or "").strip()]

        t = texts("title")
        info.title = t[0] if t else None
        info.authors = texts("creator")
        lang = texts("language")
        info.language = lang[0].split("-")[0].lower() if lang else None
        info.description = _strip_html(next(iter(texts("description")), None))
        info.publisher = next(iter(texts("publisher")), None)
        info.date = next(iter(texts("date")), None)
        info.subjects = texts("subject")
        info.identifier = next(iter(texts("identifier")), None)

        manifest = {}
        cover_id = None
        for meta in md.iter():
            if meta.tag.endswith("meta") and meta.get("name") == "cover":
                cover_id = meta.get("content")
        nav_href = None
        for it in root.findall("opf:manifest/opf:item", NS):
            iid, href = it.get("id"), it.get("href")
            if not iid or not href:
                continue
            full = _resolve(opf, href)
            manifest[iid] = (full, it.get("media-type", ""), it.get("properties", ""))
            props = it.get("properties", "")
            if "cover-image" in props:
                info.cover_member = full
            if "nav" in props.split():
                nav_href = full
        if not info.cover_member and cover_id and cover_id in manifest:
            info.cover_member = manifest[cover_id][0]
        if not info.cover_member:
            for full, mt, _p in manifest.values():
                if mt.startswith("image/") and "cover" in full.lower():
                    info.cover_member = full
                    break
        spine = root.find("opf:spine", NS)
        if spine is not None:
            for ref in spine.findall("opf:itemref", NS):
                m = manifest.get(ref.get("idref"))
                if m and ref.get("linear", "yes") != "no":
                    info.spine.append(m[0])
            toc_id = spine.get("toc")
        else:
            toc_id = None
        names = set(zf.namelist())
        info.spine = [s for s in info.spine if s in names]
        if not info.spine:
            raise BookError("El EPUB no tiene contenido legible (spine vacío).")
        try:
            if nav_href and nav_href in names:
                info.toc = _nav_toc(zf.read(nav_href), nav_href)
            elif toc_id and toc_id in manifest and manifest[toc_id][0] in names:
                info.toc = _ncx_toc(zf.read(manifest[toc_id][0]), manifest[toc_id][0])
        except BookError:
            info.toc = []
        return info


def _nav_toc(data: bytes, base: str) -> list[TocEntry]:
    root = _parse_xml(data, "El índice (nav)")
    out: list[TocEntry] = []
    for nav in root.iter(f"{{{NS['x']}}}nav"):
        if nav.get(f"{{{NS['epub']}}}type") not in ("toc", None):
            continue

        def walk(ol, level):
            for li in ol.findall("x:li", NS):
                a = li.find("x:a", NS)
                if a is not None and a.get("href"):
                    title = "".join(a.itertext()).strip()
                    href = a.get("href")
                    out.append(TocEntry(title or "—", _resolve(base, href),
                                        href.split("#", 1)[1] if "#" in href else "", level))
                sub = li.find("x:ol", NS)
                if sub is not None:
                    walk(sub, level + 1)

        ol = nav.find("x:ol", NS)
        if ol is not None:
            walk(ol, 0)
        if out:
            break
    return out


def _ncx_toc(data: bytes, base: str) -> list[TocEntry]:
    root = _parse_xml(data, "El índice (NCX)")
    out: list[TocEntry] = []

    def walk(parent, level):
        for np_ in parent.findall("ncx:navPoint", NS):
            label = np_.find("ncx:navLabel/ncx:text", NS)
            content = np_.find("ncx:content", NS)
            if content is not None and content.get("src"):
                src = content.get("src")
                out.append(TocEntry((label.text or "").strip() if label is not None else "—", _resolve(base, src),
                                    src.split("#", 1)[1] if "#" in src else "", level))
            walk(np_, level + 1)

    nm = root.find("ncx:navMap", NS)
    if nm is not None:
        walk(nm, 0)
    return out


def read_cover(path: str | Path, info: EpubInfo | None = None) -> bytes | None:
    info = info or inspect_epub(path)
    if not info.cover_member:
        return None
    with zipfile.ZipFile(path) as zf:
        try:
            return zf.read(info.cover_member)
        except KeyError:
            return None


def verify_book(path: str | Path) -> str:
    """Comprueba que el archivo descargado es un libro íntegro. Devuelve una descripción o lanza BookError."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        raise BookError("El archivo no existe o está vacío.")
    name = path.name.lower()
    with open(path, "rb") as fh:
        head = fh.read(64)
    if name.endswith(".epub"):
        try:
            with zipfile.ZipFile(path) as zf:
                bad = zf.testzip()
                if bad:
                    raise BookError(f"El EPUB está dañado (miembro {bad}).")
                if "mimetype" in zf.namelist():
                    mt = zf.read("mimetype").decode("ascii", "ignore").strip()
                    if mt != "application/epub+zip":
                        raise BookError(f"Tipo MIME de EPUB inesperado: {mt}")
        except zipfile.BadZipFile as exc:
            raise BookError(f"El EPUB no es un ZIP válido: {exc}") from exc
        info = inspect_epub(path)
        return f"EPUB {info.version or ''} válido · {len(info.spine)} secciones".replace("  ", " ")
    if name.endswith(".pdf"):
        if not head.startswith(b"%PDF"):
            raise BookError("El archivo no es un PDF válido.")
        with open(path, "rb") as fh:
            fh.seek(max(0, path.stat().st_size - 2048))
            if b"%%EOF" not in fh.read():
                raise BookError("El PDF está incompleto (falta el final del archivo).")
        return "PDF válido"
    if name.endswith((".azw3", ".mobi")):
        if path.stat().st_size < 100 or head[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
            raise BookError("El archivo no es un libro Kindle (AZW3/MOBI) válido.")
        return "Libro Kindle válido"
    if name.endswith(".txt"):
        data = path.read_bytes()
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            data.decode("latin-1")
        if b"<html" in data[:2000].lower():
            raise BookError("Se recibió una página web en lugar del texto.")
        return "Texto válido"
    raise BookError(f"Formato no admitido: {path.suffix}")


class EpubBook:
    """Acceso de sólo lectura a un EPUB para el lector integrado."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.info = inspect_epub(self.path)
        self.zf = zipfile.ZipFile(self.path)
        self.names = set(self.zf.namelist())

    def close(self):
        self.zf.close()

    @property
    def spine(self) -> list[str]:
        return self.info.spine

    def read(self, member: str) -> bytes:
        member = unquote(member.split("#", 1)[0]).lstrip("/")
        if member not in self.names:
            raise KeyError(member)
        return self.zf.read(member)

    def resolve(self, base: str, href: str) -> str:
        return _resolve(base, href)

    def toc_or_spine(self) -> list[TocEntry]:
        if self.info.toc:
            return self.info.toc
        return [TocEntry(f"Sección {i + 1}", s) for i, s in enumerate(self.spine)]
