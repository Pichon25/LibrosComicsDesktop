"""Conversión del contenido de un libro (EPUB o texto) a capítulos, para generar PDF o EPUB."""
from __future__ import annotations

import posixpath
import re
from pathlib import Path

from app.database.models import Work
from app.exporters.epub import EpubChapter, EpubMeta, build_epub
from app.exporters.pdf import PdfChapter, PdfOptions, build_text_pdf
from app.readers.epub import EpubBook
from app.utils.xhtml import plain_text, sanitize, text_to_xhtml

_BODY = re.compile(r"<body\b[^>]*>(.*)</body>", re.S | re.I)
_SVG_IMG = re.compile(r"<svg\b[^>]*>.*?<image\b[^>]*?href=[\"']([^\"']+)[\"'].*?</svg>", re.S | re.I)
_HEAD = re.compile(r"<h[1-4]\b[^>]*>(.*?)</h[1-4]>", re.S | re.I)


def read_text(path: str | Path) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def epub_chapters(path: str | Path) -> list[PdfChapter]:
    """Capítulos del EPUB en orden de lectura. Los títulos salen del índice; las secciones que el índice no
    nombra se unen a la anterior para no inventar capítulos."""
    book = EpubBook(path)
    try:
        toc: dict[str, str] = {}
        for e in book.info.toc:
            toc.setdefault(e.href, e.title)
        out: list[PdfChapter] = []
        for member in book.spine:
            html = book.read(member).decode("utf-8", "replace")
            m = _BODY.search(html)
            body = _SVG_IMG.sub(lambda s: f'<img src="{s.group(1)}" alt=""/>', m.group(1) if m else html)
            images: dict[str, bytes] = {}

            def on_image(src: str, _alt: str) -> str | None:
                try:
                    data = book.read(book.resolve(member, src))
                except KeyError:
                    return None
                name = f"s{len(out):04d}_{len(images):03d}_{posixpath.basename(src)}"
                images[name] = data
                return name

            clean = sanitize(body, on_image=on_image)
            if not plain_text(clean).strip() and not images:
                continue
            title = toc.get(member)
            if title is None and not toc:
                h = _HEAD.search(clean)
                title = plain_text(h.group(1)).strip()[:120] if h else None
            if title is None and out:
                out[-1].body += clean
                out[-1].images.update(images)
            else:
                out.append(PdfChapter(title or book.info.title or "Inicio", clean, images))
        return out
    finally:
        book.close()


def book_to_pdf(src: str | Path, w: Work, dest: str | Path, options: PdfOptions, cover: bytes | None) -> Path:
    if str(src).lower().endswith(".txt"):
        chapters = [PdfChapter(w.title, text_to_xhtml(read_text(src)))]
    else:
        chapters = epub_chapters(src)
    return build_text_pdf(w.title, w.authors or None, chapters, dest, options, cover, w.language or "es")


def txt_to_epub(src: str | Path, w: Work, dest: str | Path, cover: bytes | None) -> Path:
    meta = EpubMeta(w.title, w.authors or None, w.language or "es", w.description, w.publisher, w.tags,
                    w.group("series"), w.volume, cover=cover)
    return build_epub(meta, [EpubChapter(w.title, text_to_xhtml(read_text(src)))], dest)
