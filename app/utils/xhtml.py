"""Conversión de HTML arbitrario (capítulos web) a XHTML bien formado y apto para EPUB.

* Lista blanca de etiquetas: se conservan títulos, párrafos, énfasis, citas, listas, tablas, poemas
  (``div``/``span``), saltos e imágenes. Todo lo demás se desenvuelve (se conserva su texto).
* Se descartan por completo scripts, estilos, formularios, navegación y los elementos cuyas clases
  indique el llamador (p. ej. ``mw-editsection``).
* Las etiquetas se cierran siempre en orden; las de cierre sueltas se ignoran. El resultado se valida
  con un analizador XML en las pruebas.
* Las imágenes se pasan a una función que decide el nombre local (o None para descartarlas).
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Callable
from xml.etree import ElementTree as ET

ALLOWED = {"p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "em", "i", "strong", "b", "u", "s", "sub", "sup",
           "small", "blockquote", "ul", "ol", "li", "hr", "img", "span", "div", "table", "thead", "tbody",
           "tr", "td", "th", "pre", "code", "dl", "dt", "dd", "a", "figure", "figcaption", "caption"}
RENAME = {"center": "div", "font": "span", "section": "div", "article": "div", "big": "strong", "tt": "code",
          "cite": "em", "q": "span", "poem": "div", "main": "div"}
VOID = {"br", "hr", "img"}
DROP = {"script", "style", "noscript", "iframe", "form", "button", "nav", "input", "select", "textarea", "svg",
        "math", "object", "embed", "video", "audio", "canvas", "template", "head", "title", "link", "meta"}
BLOCK = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "ul", "ol", "li", "hr", "div", "table", "pre",
         "dl", "figure", "tr", "td", "th", "thead", "tbody", "dt", "dd"}
KEEP_CLASSES = {"poem", "center", "verse", "stanza"}
KEEP_ATTRS = {"td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}, "ol": {"start"}}


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _attr(value: str) -> str:
    return html.escape(value, quote=True)


class _Sanitizer(HTMLParser):
    def __init__(self, skip_classes: set[str], skip_ids: set[str], on_image: Callable[[str, str], str | None] | None,
                 keep_links: bool):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip_depth = 0
        self.skip_tag: str | None = None
        self.skip_classes = skip_classes
        self.skip_ids = skip_ids
        self.on_image = on_image
        self.keep_links = keep_links

    # --- ayuda
    def _skipping(self) -> bool:
        return self.skip_depth > 0

    def _should_skip(self, tag: str, attrs: dict) -> bool:
        if tag in DROP:
            return True
        classes = set((attrs.get("class") or "").split())
        if classes & self.skip_classes:
            return True
        if attrs.get("id") and attrs["id"] in self.skip_ids:
            return True
        style = (attrs.get("style") or "").replace(" ", "").lower()
        return "display:none" in style

    def handle_starttag(self, tag, attrs_list):
        tag = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        if self._skipping():
            if tag == self.skip_tag and tag not in VOID:
                self.skip_depth += 1
            return
        if self._should_skip(tag, attrs):
            if tag not in VOID:
                self.skip_tag, self.skip_depth = tag, 1
            return
        tag = RENAME.get(tag, tag)
        if tag not in ALLOWED:
            return
        if tag == "img":
            src = attrs.get("src") or attrs.get("data-src") or ""
            name = self.on_image(src, attrs.get("alt") or "") if (self.on_image and src) else None
            if name:
                self.out.append(f'<img src="{_attr(name)}" alt="{_attr(attrs.get("alt") or "")}"/>')
            return
        if tag in VOID:
            self.out.append(f"<{tag}/>")
            return
        if tag == "p" and "p" in self.stack:
            self._close_until("p")
        if tag == "li" and self.stack and self.stack[-1] == "li":
            self._close_until("li")
        parts = [tag]
        cls = [c for c in (attrs.get("class") or "").split() if c in KEEP_CLASSES]
        if cls:
            parts.append(f'class="{_attr(" ".join(cls))}"')
        for a in KEEP_ATTRS.get(tag, ()):
            if attrs.get(a, "").isdigit():
                parts.append(f'{a}="{attrs[a]}"')
        if tag == "a":
            href = attrs.get("href") or ""
            if self.keep_links and re.match(r"https?://", href):
                parts.append(f'href="{_attr(href)}"')
            else:
                tag, parts = "span", ["span"]
        self.stack.append(tag)
        self.out.append("<" + " ".join(parts) + ">")

    def handle_startendtag(self, tag, attrs):
        was_skipping = self._skipping()
        self.handle_starttag(tag, attrs)
        if tag.lower() in VOID:
            return
        if was_skipping:
            # <x/> dentro de una zona omitida: no cambia la profundidad
            if tag.lower() == self.skip_tag:
                self.skip_depth -= 1
            return
        # <link/>, <span class="pagenum"/>…: un elemento omitido y autocerrado termina aquí mismo
        self.handle_endtag(tag)

    def _close_until(self, tag: str) -> None:
        while self.stack:
            t = self.stack.pop()
            self.out.append(f"</{t}>")
            if t == tag:
                break

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._skipping():
            if tag == self.skip_tag:
                self.skip_depth -= 1
                if self.skip_depth == 0:
                    self.skip_tag = None
            return
        tag = RENAME.get(tag, tag)
        if tag == "a" and "a" not in self.stack:
            tag = "span"
        if tag not in self.stack:
            return
        self._close_until(tag)

    def handle_data(self, data):
        if self._skipping() or not data:
            return
        self.out.append(_esc(data))

    def result(self) -> str:
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


def sanitize(fragment: str, skip_classes: set[str] | tuple = (), skip_ids: set[str] | tuple = (),
             on_image: Callable[[str, str], str | None] | None = None, keep_links: bool = False) -> str:
    """Devuelve un fragmento XHTML bien formado (contenido de <body>) a partir de HTML arbitrario."""
    p = _Sanitizer(set(skip_classes), set(skip_ids), on_image, keep_links)
    p.feed(fragment or "")
    p.close()
    body = p.result()
    body = re.sub(r"<(p|span|em|strong|i|b|div)>\s*</\1>", "", body)   # elementos vacíos
    body = re.sub(r"(<br/>\s*){3,}", "<br/><br/>", body)
    body = _wrap_loose_text(body)
    return body.strip()


def _wrap_loose_text(body: str) -> str:
    """Mete en <p> el texto suelto de primer nivel (XHTML estricto no admite texto directo en <body>)."""
    try:
        root = ET.fromstring(f"<root>{body}</root>")
    except ET.ParseError:
        return body
    if not (root.text or "").strip() and not any((c.tail or "").strip() for c in root):
        return body
    out: list[str] = []
    inline: list[str] = []

    def flush():
        txt = "".join(inline).strip()
        if txt:
            out.append(f"<p>{txt}</p>")
        inline.clear()

    if root.text and root.text.strip():
        inline.append(_esc(root.text))
    for child in root:
        tail = child.tail
        child.tail = None
        frag = ET.tostring(child, encoding="unicode", short_empty_elements=True)
        if child.tag in BLOCK:
            flush()
            out.append(frag)
        else:
            inline.append(frag)
        if tail and tail.strip():
            inline.append(_esc(tail))
    flush()
    return "".join(out)


def text_to_xhtml(text: str) -> str:
    """Texto plano -> párrafos XHTML (una línea en blanco separa párrafos)."""
    paras = re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n"))
    out = []
    for p in paras:
        p = p.strip()
        if p:
            out.append("<p>" + "<br/>".join(_esc(x.strip()) for x in p.split("\n")) + "</p>")
    return "\n".join(out)


def plain_text(xhtml: str) -> str:
    """Texto aproximado de un fragmento XHTML (para contar palabras y buscar)."""
    t = re.sub(r"<(br|/p|/h\d|/li|/div)[^>]*>", "\n", xhtml or "")
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(re.sub(r"\n{3,}", "\n\n", t)).strip()


def is_well_formed(xhtml_fragment: str) -> bool:
    try:
        ET.fromstring(f"<root>{xhtml_fragment}</root>")
        return True
    except ET.ParseError:
        return False


def document(title: str, body: str, lang: str = "es", css: str | None = "../styles/book.css",
             epub_type: str | None = None) -> str:
    """Documento XHTML completo (EPUB 3) para un capítulo."""
    css_link = f'\n<link rel="stylesheet" type="text/css" href="{_attr(css)}"/>' if css else ""
    sec_attr = f' epub:type="{epub_type}"' if epub_type else ""
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'lang="{_attr(lang)}" xml:lang="{_attr(lang)}">\n<head>\n<meta charset="utf-8"/>\n'
            f'<title>{_esc(title)}</title>{css_link}\n</head>\n<body>\n<section{sec_attr}>\n{body}\n</section>\n'
            '</body>\n</html>\n')
