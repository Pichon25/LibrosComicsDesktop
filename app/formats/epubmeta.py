"""Metadatos de EPUB: lectura ampliada (ISBN, serie, DRM) y edición conservando el resto del libro.

La edición escribe siempre un archivo nuevo: sólo cambia el paquete OPF y, si se pide, la imagen de portada.
Texto, estilos, índice, identificadores y demás recursos se copian tal cual.
"""
from __future__ import annotations

import io
import posixpath
import re
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

from app.exporters.epub import DC_NS, OPF_NS, EpubError, validate_epub
from app.readers.epub import BookError, inspect_epub

# Ofuscación de tipografías: no es DRM, el texto es legible
FONT_ALGOS = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")


def has_drm(path: str | Path) -> bool:
    """True si el contenido está cifrado (Adobe ADEPT, Readium LCP, Apple…)."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = {n.lower(): n for n in zf.namelist()}
            if "meta-inf/rights.xml" in names or "meta-inf/license.lcpl" in names or "meta-inf/sinf.xml" in names:
                return True
            if "meta-inf/encryption.xml" not in names:
                return False
            algos = re.findall(rb'EncryptionMethod[^>]*Algorithm="([^"]+)"', zf.read(names["meta-inf/encryption.xml"]))
            return any(a.decode("utf-8", "replace") not in FONT_ALGOS for a in algos)
    except (zipfile.BadZipFile, OSError):
        return False


def clean_isbn(s: str | None) -> str | None:
    """ISBN-10/13 con dígito de control correcto, sin guiones; None si no lo es."""
    d = re.sub(r"[^0-9Xx]", "", re.sub(r"(?i)^.*isbn(?:-1[03])?[:\s]*", "", s or "")).upper()
    if len(d) == 13 and d.isdigit() and sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d)) % 10 == 0:
        return d
    if len(d) == 10 and re.fullmatch(r"\d{9}[\dX]", d) and \
            sum((10 if c == "X" else int(c)) * (10 - i) for i, c in enumerate(d)) % 11 == 0:
        return d
    return None


def read(path: str | Path) -> dict:
    """Metadatos con los nombres de ``Work``; sólo los campos presentes."""
    info = inspect_epub(path)
    out = {"title": info.title, "description": info.description, "language": info.language,
           "publisher": info.publisher, "people": [("author", a) for a in info.authors], "tags": info.subjects[:20]}
    m = re.match(r"\d{4}(-\d{2}(-\d{2})?)?", info.date or "")
    if m:
        out["pub_date"] = m.group(0)
    with zipfile.ZipFile(path) as zf:
        root = ET.fromstring(zf.read(info.opf_path))
    md = root.find(f"{{{OPF_NS}}}metadata")
    refined = {}
    for el in md.iter() if md is not None else ():
        if el.tag == f"{{{DC_NS}}}identifier":
            isbn = clean_isbn(el.text)
            if isbn:
                out.setdefault("isbn", isbn)
        name, prop = el.get("name"), el.get("property")
        if name == "calibre:series":
            out["series"] = el.get("content")
        elif name == "calibre:series_index":
            out["_idx"] = el.get("content")
        elif prop == "belongs-to-collection" and el.text:
            out.setdefault("series", el.text.strip())
            refined["id"] = "#" + (el.get("id") or "")
        elif prop == "group-position" and el.get("refines") in (None, refined.get("id")):
            out.setdefault("_idx", el.text)
        elif el.tag == f"{{{DC_NS}}}creator":
            role = el.get(f"{{{OPF_NS}}}role")
            if role in ("trl", "ill", "edt") and (el.text or "").strip():
                name_ = el.text.strip()
                out["people"] = [(r, n) for r, n in out["people"] if n != name_]
                out["people"].append(({"trl": "translator", "ill": "artist", "edt": "editor"}[role], name_))
    try:
        idx = float(out.pop("_idx", None))
        out["volume"] = idx
    except (TypeError, ValueError):
        pass
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def write(src: str | Path, dest: str | Path, changes: dict, cover: bytes | None = None) -> Path:
    """Copia ``src`` en ``dest`` con los metadatos de ``changes`` (los valores vacíos se ignoran)."""
    src, dest = Path(src), Path(dest)
    if has_drm(src):
        raise BookError("El libro está protegido con DRM: no se puede modificar.")
    info = inspect_epub(src)
    for p, ns in (("", OPF_NS), ("dc", DC_NS), ("dcterms", "http://purl.org/dc/terms/"),
                  ("xsi", "http://www.w3.org/2001/XMLSchema-instance")):
        ET.register_namespace(p, ns)
    replace: dict[str, bytes] = {}
    with zipfile.ZipFile(src) as zf:
        root = ET.fromstring(zf.read(info.opf_path))
        md = root.find(f"{{{OPF_NS}}}metadata")
        manifest = root.find(f"{{{OPF_NS}}}manifest")
        epub3 = (root.get("version") or "2").startswith("3")
        _apply(md, changes, epub3)
        if cover:
            _set_cover(info, root, md, manifest, cover, replace, epub3)
        if epub3:
            mod = next((m for m in md if m.get("property") == "dcterms:modified"), None)
            if mod is None:
                mod = ET.SubElement(md, f"{{{OPF_NS}}}meta", {"property": "dcterms:modified"})
            mod.text = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        replace[info.opf_path] = b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="utf-8")
        tmp = dest.with_name(dest.name + ".part")
        dest.parent.mkdir(parents=True, exist_ok=True)
        before = set(validate_epub(src))
        try:
            with zipfile.ZipFile(tmp, "w") as out:
                out.writestr(zipfile.ZipInfo("mimetype"), b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
                for i in zf.infolist():
                    if i.filename == "mimetype" or i.is_dir():
                        continue
                    out.writestr(i.filename, replace.pop(i.filename, None) or zf.read(i), compress_type=i.compress_type)
                for name, data in replace.items():
                    out.writestr(name, data, compress_type=zipfile.ZIP_STORED)
            # Un libro que ya traía defectos se acepta; lo que no se admite es añadir otros nuevos
            new = [e for e in validate_epub(tmp) if e not in before]
            if new:
                raise EpubError("La copia con los metadatos nuevos no es válida: " + "; ".join(new[:3]))
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(dest)
    return dest


def _apply(md: ET.Element, ch: dict, epub3: bool) -> None:
    def dc(tag):
        return md.findall(f"{{{DC_NS}}}{tag}")

    def set_first(tag, value):
        if not value:
            return
        els = dc(tag)
        (els[0] if els else ET.SubElement(md, f"{{{DC_NS}}}{tag}")).text = str(value)

    def drop(els):
        for el in els:
            if el.get("id"):
                for m in [m for m in md if m.get("refines") == "#" + el.get("id")]:
                    md.remove(m)
            md.remove(el)

    for tag, key in (("title", "title"), ("language", "language"), ("publisher", "publisher"),
                     ("date", "pub_date"), ("description", "description")):
        set_first(tag, ch.get(key))
    authors = [n for r, n in ch.get("people") or [] if r in ("author", "writer")]
    if authors and authors != [(e.text or "").strip() for e in dc("creator")]:
        # Sólo se sustituyen los autores; ilustradores o traductores declarados se conservan
        drop([e for e in dc("creator") if e.get(f"{{{OPF_NS}}}role") in (None, "aut")])
        for a in authors:
            ET.SubElement(md, f"{{{DC_NS}}}creator").text = a
    if ch.get("tags"):
        drop(dc("subject"))
        for t in ch["tags"]:
            ET.SubElement(md, f"{{{DC_NS}}}subject").text = t
    if ch.get("isbn"):
        el = next((e for e in dc("identifier") if clean_isbn(e.text)), None)
        if el is None:
            el = ET.SubElement(md, f"{{{DC_NS}}}identifier")
        if clean_isbn(el.text) != ch["isbn"]:
            el.text = f"urn:isbn:{ch['isbn']}"
    if ch.get("series"):
        for m in [m for m in md if m.get("name") in ("calibre:series", "calibre:series_index")]:
            md.remove(m)
        drop([m for m in md if m.get("property") == "belongs-to-collection"])
        idx = f"{ch['volume']:g}" if ch.get("volume") is not None else None
        ET.SubElement(md, f"{{{OPF_NS}}}meta", {"name": "calibre:series", "content": ch["series"]})
        if idx:
            ET.SubElement(md, f"{{{OPF_NS}}}meta", {"name": "calibre:series_index", "content": idx})
        if epub3:
            ET.SubElement(md, f"{{{OPF_NS}}}meta", {"property": "belongs-to-collection", "id": "lcd-series"}
                          ).text = ch["series"]
            ET.SubElement(md, f"{{{OPF_NS}}}meta", {"refines": "#lcd-series", "property": "collection-type"}
                          ).text = "series"
            if idx:
                ET.SubElement(md, f"{{{OPF_NS}}}meta", {"refines": "#lcd-series", "property": "group-position"}
                              ).text = idx


def _set_cover(info, root, md, manifest, cover: bytes, replace: dict, epub3: bool) -> None:
    with Image.open(io.BytesIO(cover)) as im:
        im = im.convert("RGB")
        ext = Path(info.cover_member or "x.jpg").suffix.lower()
        out = io.BytesIO()
        im.save(out, "PNG" if ext == ".png" else "JPEG", **({} if ext == ".png" else {"quality": 92}))
    if info.cover_member and ext in (".jpg", ".jpeg", ".png"):
        replace[info.cover_member] = out.getvalue()      # mismo nombre: la página de portada sigue funcionando
        return
    base = posixpath.dirname(info.opf_path)
    href = "lcd-cover.jpg"
    replace[posixpath.join(base, href)] = out.getvalue()
    attrs = {"id": "lcd-cover", "href": href, "media-type": "image/jpeg"}
    if epub3:
        for it in manifest:
            props = [p for p in (it.get("properties") or "").split() if p != "cover-image"]
            if it.get("properties"):
                it.set("properties", " ".join(props)) if props else it.attrib.pop("properties")
        attrs["properties"] = "cover-image"
    ET.SubElement(manifest, f"{{{OPF_NS}}}item", attrs)
    for m in [m for m in md if m.get("name") == "cover"]:
        md.remove(m)
    ET.SubElement(md, f"{{{OPF_NS}}}meta", {"name": "cover", "content": "lcd-cover"})
