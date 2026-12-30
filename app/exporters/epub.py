"""Generación de EPUB 3 (con compatibilidad EPUB 2: toc.ncx) y conversión a KEPUB para Kobo.

EPUB
----
* ``mimetype`` sin comprimir y en primer lugar; ``META-INF/container.xml``; paquete OPF con metadatos
  Dublin Core (título, autor, idioma, identificador, fecha de modificación, descripción, materias, editor),
  serie (``belongs-to-collection`` y ``calibre:series`` para Kobo/Calibre), manifiesto y orden de lectura.
* Índice navegable (``nav.xhtml``) anidado por volúmenes, y ``toc.ncx`` para lectores antiguos.
* Un documento XHTML por capítulo, con su título, separación de página y sus imágenes.
* Portada opcional (imagen de portada declarada con ``cover-image`` y página de portada).

KEPUB
-----
Kobo usa en sus libros ``.kepub.epub`` una marca por frase (``<span class="koboSpan" id="kobo.P.S">``) y dos
contenedores (``book-columns``/``book-inner``) que activan su motor de lectura avanzado: estadísticas,
tiempo restante por capítulo, paginación más rápida y resaltado fiable. ``to_kepub`` añade esas marcas a
cada documento XHTML de un EPUB válido (generado por Libros & Cómics Desktop o de la biblioteca) sin tocar el texto, los
metadatos ni la estructura; no basta con cambiar la extensión, y Libros & Cómics Desktop no lo hace.
"""
from __future__ import annotations

import io
import posixpath
import re
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

from app.utils.xhtml import document

XHTML_NS = "http://www.w3.org/1999/xhtml"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
OPS_NS = "http://www.idpf.org/2007/ops"
CONTAINER = ('<?xml version="1.0" encoding="UTF-8"?>\n<container version="1.0" '
             'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n  <rootfiles>\n'
             '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
             '  </rootfiles>\n</container>\n')
MEDIA = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
         ".webp": "image/webp", ".svg": "image/svg+xml"}
EPUB_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif")     # tipos básicos de EPUB 3 compatibles con Kobo

BOOK_CSS = """@charset "utf-8";
body { margin: 0 4%; font-family: serif; line-height: LINE_HEIGHT; text-align: justify; hyphens: auto;
       -webkit-hyphens: auto; widows: 2; orphans: 2; }
h1, h2, h3 { text-align: center; line-height: 1.25; margin: 1.2em 0 1em; page-break-after: avoid;
             -webkit-hyphens: none; hyphens: none; }
h1.chapter-title { font-size: 1.5em; margin-top: 2.5em; }
p { margin: 0; text-indent: 1.3em; }
p + p { margin-top: 0; }
blockquote { margin: 1em 1.5em; font-style: italic; }
.poem, .verse, .stanza { margin: 1em 2em; text-indent: 0; text-align: left; }
.center { text-align: center; text-indent: 0; }
img { max-width: 100%; height: auto; }
figure { margin: 1em 0; text-align: center; page-break-inside: avoid; }
hr { border: none; border-top: 1px solid #888; margin: 1.5em 25%; }
table { border-collapse: collapse; margin: 1em auto; }
td, th { border: 1px solid #999; padding: 0.2em 0.4em; }
ol.references, .references { font-size: 0.85em; }
section.cover { text-align: center; margin: 0; padding: 0; }
section.cover img { max-height: 100%; }
nav ol { list-style: none; padding-left: 1em; }
"""


class EpubError(Exception):
    pass


@dataclass
class EpubChapter:
    title: str
    body: str                                   # fragmento XHTML (contenido de <section>)
    images: dict[str, bytes] = field(default_factory=dict)
    volume_label: str | None = None             # agrupación en el índice («Volumen 1», «Tomo I»…)
    section: str | None = None                  # prologue | epilogue | extra


@dataclass
class EpubMeta:
    title: str
    author: str | None = None
    language: str = "es"
    description: str | None = None
    publisher: str | None = None
    subjects: list[str] = field(default_factory=list)
    series: str | None = None
    series_index: float | None = None
    identifier: str | None = None
    source_url: str | None = None
    cover: bytes | None = None
    line_height: float = 1.5


def _xml(s: str | None) -> str:
    return escape(s or "", quote=True)


def _image_for_epub(name: str, data: bytes) -> tuple[str, bytes]:
    """Convierte WEBP u otros formatos no básicos a JPEG/PNG (los lectores Kobo no muestran WEBP)."""
    ext = Path(name).suffix.lower()
    if ext in EPUB_IMAGE_EXTS:
        return name, data
    with Image.open(io.BytesIO(data)) as im:
        has_alpha = im.mode in ("RGBA", "LA", "P")
        out = io.BytesIO()
        if has_alpha:
            im.convert("RGBA").save(out, "PNG", optimize=True)
            new = Path(name).with_suffix(".png").name
        else:
            im.convert("RGB").save(out, "JPEG", quality=88)
            new = Path(name).with_suffix(".jpg").name
    return new, out.getvalue()


def build_epub(meta: EpubMeta, chapters: list[EpubChapter], dest: str | Path) -> Path:
    """Genera un EPUB 3 completo en ``dest`` (se escribe a través de un archivo temporal)."""
    if not chapters:
        raise EpubError("No hay capítulos que exportar.")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    ident = meta.identifier or f"urn:uuid:{uuid.uuid4()}"
    lang = (meta.language or "es").split("-")[0] or "es"
    modified = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    manifest: list[str] = []
    spine: list[str] = []
    files: list[tuple[str, bytes]] = []

    css = BOOK_CSS.replace("LINE_HEIGHT", f"{meta.line_height:.2f}")
    files.append(("OEBPS/styles/book.css", css.encode("utf-8")))
    manifest.append('<item id="css" href="styles/book.css" media-type="text/css"/>')

    cover_id = None
    if meta.cover:
        cname, cdata = _image_for_epub("cover.jpg", meta.cover)
        with Image.open(io.BytesIO(cdata)) as im:
            cw, ch = im.size
        files.append((f"OEBPS/images/{cname}", cdata))
        manifest.append(f'<item id="cover-image" href="images/{cname}" media-type="{MEDIA[Path(cname).suffix]}" '
                        'properties="cover-image"/>')
        cover_body = (f'<div class="center"><svg xmlns="http://www.w3.org/2000/svg" '
                      f'xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" width="100%" height="100%" '
                      f'viewBox="0 0 {cw} {ch}" preserveAspectRatio="xMidYMid meet">'
                      f'<image width="{cw}" height="{ch}" xlink:href="../images/{cname}"/></svg></div>')
        doc = document(meta.title, cover_body, lang, "../styles/book.css", epub_type="cover")
        doc = doc.replace("<section", '<section class="cover"', 1)
        files.append(("OEBPS/text/cover.xhtml", doc.encode("utf-8")))
        manifest.append('<item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml" '
                        'properties="svg"/>')
        spine.append('<itemref idref="cover" linear="yes"/>')
        cover_id = "cover-image"

    toc_entries: list[tuple[str | None, str, str]] = []   # (volumen, título, href)
    for i, ch in enumerate(chapters, 1):
        fname = f"cap{i:04d}.xhtml"
        renames: dict[str, str] = {}
        for name, data in ch.images.items():
            new, data2 = _image_for_epub(name, data)
            unique = f"c{i:04d}_{new}"
            renames[name] = unique
            files.append((f"OEBPS/images/{unique}", data2))
            manifest.append(f'<item id="img-{i:04d}-{len(renames)}" href="images/{unique}" '
                            f'media-type="{MEDIA.get(Path(unique).suffix.lower(), "image/jpeg")}"/>')
        body = ch.body
        for old, new in renames.items():
            body = re.sub(r"""src=(["'])""" + re.escape(old) + r"\1", f'src="../images/{new}"', body)
        # imágenes sin archivo dentro del libro (no se dejan referencias rotas)
        body = re.sub(r"""<img\b[^>]*?\bsrc=(["'])(?!\.\./images/)[^"']*\1[^>]*>""", "", body)
        has_title = re.match(r"\s*<h[1-3]", body) is not None
        heading = "" if has_title else f'<h1 class="chapter-title">{_xml(ch.title)}</h1>\n'
        ep_type = {"prologue": "prologue", "epilogue": "epilogue"}.get(ch.section or "", "chapter")
        doc = document(ch.title, heading + body, lang, "../styles/book.css", epub_type=ep_type)
        try:
            ET.fromstring(doc.split("\n", 2)[2])
        except ET.ParseError as exc:
            raise EpubError(f"El capítulo «{ch.title}» no es XHTML válido: {exc}") from exc
        files.append((f"OEBPS/text/{fname}", doc.encode("utf-8")))
        manifest.append(f'<item id="c{i:04d}" href="text/{fname}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{i:04d}"/>')
        toc_entries.append((ch.volume_label, ch.title, f"text/{fname}"))

    files.append(("OEBPS/nav.xhtml", _nav(meta.title, lang, toc_entries).encode("utf-8")))
    manifest.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
    files.append(("OEBPS/toc.ncx", _ncx(meta.title, ident, toc_entries).encode("utf-8")))
    manifest.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')

    md = [f'<dc:identifier id="bookid">{_xml(ident)}</dc:identifier>',
          f"<dc:title>{_xml(meta.title)}</dc:title>",
          f"<dc:language>{_xml(lang)}</dc:language>",
          f'<meta property="dcterms:modified">{modified}</meta>']
    if meta.author:
        md.append(f'<dc:creator id="creator">{_xml(meta.author)}</dc:creator>')
        md.append('<meta refines="#creator" property="role" scheme="marc:relators">aut</meta>')
    if meta.description:
        md.append(f"<dc:description>{_xml(meta.description[:4000])}</dc:description>")
    if meta.publisher:
        md.append(f"<dc:publisher>{_xml(meta.publisher)}</dc:publisher>")
    for s in meta.subjects[:12]:
        md.append(f"<dc:subject>{_xml(s)}</dc:subject>")
    if meta.source_url:
        md.append(f"<dc:source>{_xml(meta.source_url)}</dc:source>")
    if meta.series:
        md.append(f'<meta property="belongs-to-collection" id="series">{_xml(meta.series)}</meta>')
        md.append('<meta refines="#series" property="collection-type">series</meta>')
        md.append(f'<meta name="calibre:series" content="{_xml(meta.series)}"/>')
        if meta.series_index is not None:
            idx = f"{meta.series_index:g}"
            md.append(f'<meta refines="#series" property="group-position">{idx}</meta>')
            md.append(f'<meta name="calibre:series_index" content="{idx}"/>')
    if cover_id:
        md.append(f'<meta name="cover" content="{cover_id}"/>')
    opf = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<package xmlns="{OPF_NS}" version="3.0" unique-identifier="bookid" xml:lang="{_xml(lang)}">\n'
           f'  <metadata xmlns:dc="{DC_NS}">\n    ' + "\n    ".join(md) + "\n  </metadata>\n"
           "  <manifest>\n    " + "\n    ".join(manifest) + "\n  </manifest>\n"
           '  <spine toc="ncx">\n    ' + "\n    ".join(spine) + "\n  </spine>\n</package>\n")
    files.append(("OEBPS/content.opf", opf.encode("utf-8")))

    tmp = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(tmp, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", CONTAINER, compress_type=zipfile.ZIP_DEFLATED)
        seen = set()
        for name, data in files:
            if name in seen:
                continue
            seen.add(name)
            ctype = zipfile.ZIP_STORED if name.startswith("OEBPS/images/") else zipfile.ZIP_DEFLATED
            zf.writestr(name, data, compress_type=ctype)
    tmp.replace(dest)
    return dest


def _nav(title: str, lang: str, entries: list[tuple[str | None, str, str]]) -> str:
    items, current_vol, open_vol = [], object(), False
    for vol, t, href in entries:
        if vol != current_vol:
            if open_vol:
                items.append("</ol></li>")
                open_vol = False
            if vol:
                items.append(f'<li><a href="{href}">{_xml(vol)}</a><ol>')
                open_vol = True
            current_vol = vol
        items.append(f'<li><a href="{href}">{_xml(t)}</a></li>')
    if open_vol:
        items.append("</ol></li>")
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="{XHTML_NS}" xmlns:epub="{OPS_NS}" lang="{_xml(lang)}" xml:lang="{_xml(lang)}">\n'
            f'<head><meta charset="utf-8"/><title>{_xml(title)}</title>'
            '<link rel="stylesheet" type="text/css" href="styles/book.css"/></head>\n<body>\n'
            f'<nav epub:type="toc" id="toc"><h1>Índice</h1><ol>{"".join(items)}</ol></nav>\n</body>\n</html>\n')


def _ncx(title: str, ident: str, entries: list[tuple[str | None, str, str]]) -> str:
    # Mismo destino = mismo playOrder (lo exige la especificación NCX)
    orders: dict[str, int] = {}

    def play(href: str) -> int:
        return orders.setdefault(href, len(orders) + 1)

    points, n = [], 0
    current_vol, open_vol = object(), False
    for vol, t, href in entries:
        if vol != current_vol:
            if open_vol:
                points.append("</navPoint>")
                open_vol = False
            if vol:
                n += 1
                points.append(f'<navPoint id="np{n}" playOrder="{play(href)}"><navLabel><text>{_xml(vol)}</text>'
                              f'</navLabel><content src="{href}"/>')
                open_vol = True
            current_vol = vol
        n += 1
        points.append(f'<navPoint id="np{n}" playOrder="{play(href)}"><navLabel><text>{_xml(t)}</text></navLabel>'
                      f'<content src="{href}"/></navPoint>')
    if open_vol:
        points.append("</navPoint>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
            f'<head><meta name="dtb:uid" content="{_xml(ident)}"/><meta name="dtb:depth" content="2"/>'
            '<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>\n'
            f'<docTitle><text>{_xml(title)}</text></docTitle>\n<navMap>{"".join(points)}</navMap>\n</ncx>\n')


# ---------------------------------------------------------------------------------------------- KEPUB
_SENTENCE = re.compile(r"[^.!?…:;]*(?:[.!?…:;]+[\"'»”’)\]]*|$)\s*", re.S)
_LEAF_BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "dt", "dd", "figcaption", "pre",
                "caption"}
_CONTAINERS = {"section", "article", "div", "blockquote", "ul", "ol", "table", "thead", "tbody", "tfoot", "tr",
               "dl", "figure", "aside", "header", "footer", "main"}
_SKIP = {"script", "style", "svg", "math", "head", "title", "nav", "br", "hr"}


def _q(tag: str) -> str:
    return f"{{{XHTML_NS}}}{tag}"


def _local(tag) -> str:
    return tag.split("}", 1)[1] if isinstance(tag, str) and "}" in tag else str(tag)


def _split_sentences(text: str) -> list[str]:
    parts = [m.group(0) for m in _SENTENCE.finditer(text) if m.group(0)]
    return parts or [text]


class _Kobo:
    """Numera párrafos y frases como hace Kobo: kobo.<párrafo>.<frase>."""

    def __init__(self):
        self.para = 0
        self.seg = 0

    def _span(self, text: str | None = None) -> ET.Element:
        self.seg += 1
        el = ET.Element(_q("span"), {"class": "koboSpan", "id": f"kobo.{self.para}.{self.seg}"})
        el.text = text
        return el

    def _spans(self, text: str) -> list[ET.Element]:
        return [self._span(s) for s in _split_sentences(text)]

    def block(self, el: ET.Element) -> None:
        self.para += 1
        self.seg = 0
        self._inline(el)

    def _inline(self, el: ET.Element) -> None:
        """Sustituye los textos de ``el`` (y de sus elementos en línea) por spans de frase."""
        new: list[ET.Element] = []
        lead_ws = None
        if el.text and el.text.strip():
            new += self._spans(el.text)
        elif el.text:
            lead_ws = el.text
        for child in list(el):
            name = _local(child.tag)
            tail, child.tail = child.tail, None
            if name == "img":
                wrap = self._span()
                wrap.append(child)
                new.append(wrap)
            elif name == "span" and "koboSpan" in (child.get("class") or ""):
                new.append(child)
            elif name in _SKIP:
                new.append(child)
            elif name in _LEAF_BLOCKS or name in _CONTAINERS:
                self.container(child) if name in _CONTAINERS else self.block(child)
                new.append(child)
            else:
                self._inline(child)
                new.append(child)
            if tail and tail.strip():
                new += self._spans(tail)
            elif tail and new:
                new[-1].tail = (new[-1].tail or "") + tail
        for c in list(el):
            el.remove(c)
        el.text = lead_ws
        for c in new:
            el.append(c)

    def container(self, el: ET.Element) -> None:
        """Recorre un contenedor: cada bloque hijo es un párrafo; el texto suelto también."""
        if el.text and el.text.strip():
            self.para += 1
            self.seg = 0
            spans = self._spans(el.text)
            el.text = None
            for i, sp in enumerate(spans):
                el.insert(i, sp)
        for child in list(el):
            name = _local(child.tag)
            if name in _SKIP or (name == "span" and "koboSpan" in (child.get("class") or "")):
                continue
            if name in _CONTAINERS:
                self.container(child)
            elif name == "img":
                self.para += 1
                self.seg = 0
                idx = list(el).index(child)
                tail, child.tail = child.tail, None
                el.remove(child)
                wrap = self._span()
                wrap.append(child)
                wrap.tail = tail
                el.insert(idx, wrap)
            else:
                self.block(child)
            if child.tail and child.tail.strip():
                self.para += 1
                self.seg = 0
                idx = list(el).index(child) + 1
                tail, child.tail = child.tail, None
                for i, sp in enumerate(self._spans(tail)):
                    el.insert(idx + i, sp)


def kepubify_xhtml(data: bytes) -> bytes:
    """Añade las marcas de Kobo a un documento XHTML. Lanza EpubError si el documento no es XML válido."""
    text = data.decode("utf-8")
    decl = re.match(r"\s*<\?xml[^>]*\?>", text)
    doctype = re.search(r"<!DOCTYPE[^>]*>", text[:600])
    ET.register_namespace("", XHTML_NS)
    ET.register_namespace("epub", OPS_NS)
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise EpubError(f"XHTML no válido: {exc}") from exc
    body = root.find(_q("body"))
    if body is None or body.find(".//" + _q("div") + "[@id='book-columns']") is not None:
        return data                                  # sin cuerpo o ya convertido
    _Kobo().container(body)
    cols = ET.Element(_q("div"), {"id": "book-columns"})
    inner = ET.SubElement(cols, _q("div"), {"id": "book-inner"})
    for child in list(body):
        body.remove(child)
        inner.append(child)
    body.append(cols)
    head = root.find(_q("head"))
    if head is not None and head.find(_q("style") + "[@id='kobostylehacks']") is None:
        st = ET.SubElement(head, _q("style"), {"type": "text/css", "id": "kobostylehacks"})
        st.text = "div#book-inner { margin-top: 0; margin-bottom: 0; }"
    out = ET.tostring(root, encoding="unicode", short_empty_elements=True)
    prefix = (decl.group(0).strip() + "\n") if decl else '<?xml version="1.0" encoding="utf-8"?>\n'
    if doctype:
        prefix += doctype.group(0) + "\n"
    return (prefix + out).encode("utf-8")


def to_kepub(src: str | Path, dest: str | Path) -> Path:
    """Convierte un EPUB válido en KEPUB (``.kepub.epub``) conservando metadatos, índice y recursos."""
    src, dest = Path(src), Path(dest)
    if not str(dest).lower().endswith(".kepub.epub"):
        raise EpubError("El archivo KEPUB debe terminar en .kepub.epub")
    errors = validate_epub(src)
    if errors:
        raise EpubError("El EPUB de origen no es válido: " + "; ".join(errors[:3]))
    tmp = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w") as zout:
        opf_path = _opf_path(zin)
        opf = ET.fromstring(zin.read(opf_path))
        base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
        xhtml = set()
        nav = set()
        for it in opf.iter(f"{{{OPF_NS}}}item"):
            if it.get("media-type") == "application/xhtml+xml":
                full = base + it.get("href")
                if "nav" in (it.get("properties") or "").split():
                    nav.add(full)
                else:
                    xhtml.add(full)
        zout.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for info in zin.infolist():
            if info.filename == "mimetype":
                continue
            data = zin.read(info.filename)
            if info.filename in xhtml:
                data = kepubify_xhtml(data)
            zout.writestr(info.filename, data, compress_type=info.compress_type)
    tmp.replace(dest)
    return dest


# ---------------------------------------------------------------------------------------------- validación
def _opf_path(zf: zipfile.ZipFile) -> str:
    root = ET.fromstring(zf.read("META-INF/container.xml"))
    rf = root.find(".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
    if rf is None:
        raise EpubError("container.xml no indica el paquete OPF")
    return rf.get("full-path")


def validate_epub(path: str | Path) -> list[str]:
    """Comprobación estructural (lista vacía = correcto): zip, mimetype, OPF, manifiesto, XHTML bien formado,
    índice y orden de lectura. Para una validación completa se puede usar además EPUBCheck."""
    errors: list[str] = []
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        return [f"No es un ZIP válido: {exc}"]
    with zf:
        names = zf.namelist()
        if not names or names[0] != "mimetype":
            errors.append("«mimetype» no es el primer archivo")
        elif zf.getinfo("mimetype").compress_type != zipfile.ZIP_STORED:
            errors.append("«mimetype» está comprimido")
        elif zf.read("mimetype") != b"application/epub+zip":
            errors.append("Contenido de «mimetype» incorrecto")
        bad = zf.testzip()
        if bad:
            errors.append(f"Archivo dañado dentro del EPUB: {bad}")
        try:
            opf_path = _opf_path(zf)
            opf = ET.fromstring(zf.read(opf_path))
        except (KeyError, ET.ParseError, EpubError) as exc:
            return errors + [f"Paquete OPF ausente o inválido: {exc}"]
        base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
        md = opf.find(f"{{{OPF_NS}}}metadata")
        for tag in ("title", "language", "identifier"):
            if md is None or md.find(f"{{{DC_NS}}}{tag}") is None:
                errors.append(f"Falta el metadato obligatorio dc:{tag}")
        items = {it.get("id"): it for it in opf.iter(f"{{{OPF_NS}}}item")}
        has_nav = False
        for it in items.values():
            full = base + (it.get("href") or "")
            if full not in names:
                errors.append(f"El manifiesto cita un archivo inexistente: {it.get('href')}")
                continue
            if "nav" in (it.get("properties") or "").split():
                has_nav = True
            if it.get("media-type") == "application/xhtml+xml":
                try:
                    doc = zf.read(full)
                    ET.fromstring(doc)
                except ET.ParseError as exc:
                    errors.append(f"{it.get('href')}: XHTML mal formado ({exc})")
                    continue
                folder = full.rsplit("/", 1)[0] + "/" if "/" in full else ""
                for ref in re.findall(rb"""(?:src|xlink:href|href)=["']([^"'#]+)""", doc):
                    ref = ref.decode("utf-8", "replace")
                    if re.match(r"[a-z]+:", ref):
                        continue
                    target = posixpath.normpath(folder + ref)
                    if target not in names:
                        errors.append(f"{it.get('href')}: recurso inexistente «{ref}»")
        if opf.get("version", "").startswith("3") and not has_nav:
            errors.append("Falta el documento de navegación (nav)")
        spine = [ir.get("idref") for ir in opf.iter(f"{{{OPF_NS}}}itemref")]
        if not spine:
            errors.append("El orden de lectura (spine) está vacío")
        for idref in spine:
            if idref not in items:
                errors.append(f"El orden de lectura cita un elemento inexistente: {idref}")
    return errors


def kepub_stats(path: str | Path) -> dict:
    """Recuento de marcas de Kobo en un KEPUB (para verificar la conversión)."""
    spans, docs, wrapped = 0, 0, 0
    with zipfile.ZipFile(path) as zf:
        for n in zf.namelist():
            if n.endswith(".xhtml") and not n.endswith("nav.xhtml"):
                t = zf.read(n).decode("utf-8", errors="replace")
                docs += 1
                spans += t.count('class="koboSpan"')
                wrapped += 'id="book-columns"' in t
    return {"documents": docs, "spans": spans, "wrapped": wrapped}
