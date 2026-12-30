"""Exportación a PDF.

* Texto (libros): maquetación con el motor de texto de Qt (QTextDocument) y QPdfWriter. El
  motor pagina por líneas (ninguna línea queda cortada entre páginas), cada capítulo empieza en página
  nueva, las fuentes se incrustan y el texto es seleccionable. Opciones: tamaño de página (A4, A5, Carta,
  tamaño de pantalla de Kobo Clara BW o personalizado), orientación, márgenes, tamaño de letra,
  interlineado, tipografía, numeración de páginas, portada e índice con números de página.
* Imágenes (cómic): una página por imagen, a su proporción original, sin recomprimir (ver image_pdf.py).

Verificación: ``inspect_pdf`` abre el resultado con el lector PDF de Qt (QtPdf) y devuelve el número de
páginas y el texto de cada una, para comprobar orden y contenido.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

PAGE_SIZES_MM = {"A4": (210.0, 297.0), "A5": (148.0, 210.0), "Carta": (215.9, 279.4),
                 "Kobo Clara BW": (90.8, 122.6)}     # 1072 × 1448 px a 300 ppp


class PdfError(Exception):
    pass


@dataclass
class PdfOptions:
    page: str = "A4"                  # clave de PAGE_SIZES_MM o "custom"
    width_mm: float = 210.0
    height_mm: float = 297.0
    landscape: bool = False
    margin_mm: float = 18.0
    font_size: float = 11.0           # puntos
    line_height: float = 1.4
    font_family: str = "Georgia"
    page_numbers: bool = True
    cover: bool = True
    toc: bool = True

    def size_mm(self) -> tuple[float, float]:
        w, h = PAGE_SIZES_MM.get(self.page, (self.width_mm, self.height_mm))
        return (h, w) if self.landscape else (w, h)


@dataclass
class PdfChapter:
    title: str
    body: str                                   # fragmento XHTML saneado
    images: dict[str, bytes] = field(default_factory=dict)
    volume_label: str | None = None


@dataclass
class PdfInfo:
    pages: int
    texts: list[str]
    title: str = ""


def _require_qt():
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        raise PdfError("La exportación a PDF de texto necesita la interfaz de Libros & Cómics Desktop en marcha.")


def _norm(s: str) -> str:
    import html
    return " ".join(html.unescape(s or "").casefold().split())


def _escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_text_pdf(title: str, author: str | None, chapters: list[PdfChapter], dest: str | Path,
                   options: PdfOptions | None = None, cover: bytes | None = None, language: str = "es") -> Path:
    """Genera un PDF de texto paginado. Devuelve la ruta del archivo."""
    _require_qt()
    from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt, QUrl
    from PySide6.QtGui import (QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextBlockFormat,
                               QTextDocument)

    if not chapters:
        raise PdfError("No hay capítulos que exportar.")
    opt = options or PdfOptions()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    w_mm, h_mm = opt.size_mm()
    writer = QPdfWriter(str(tmp))
    writer.setResolution(300)
    writer.setTitle(title)
    writer.setCreator("Libros & Cómics Desktop")
    if author:
        try:
            writer.setAuthor(author)
        except AttributeError:   # versiones de Qt sin setAuthor
            pass
    layout = QPageLayout(QPageSize(QSizeF(w_mm, h_mm), QPageSize.Unit.Millimeter, "Libros & Cómics Desktop",
                                   QPageSize.SizeMatchPolicy.ExactMatch),
                         QPageLayout.Orientation.Portrait,
                         QMarginsF(opt.margin_mm, opt.margin_mm, opt.margin_mm, opt.margin_mm),
                         QPageLayout.Unit.Millimeter)
    writer.setPageLayout(layout)
    paint = writer.pageLayout().paintRectPixels(writer.resolution())
    page_w, page_h = paint.width(), paint.height()
    footer_h = int(writer.resolution() * 0.28) if opt.page_numbers else 0
    body_h = page_h - footer_h

    base_font = QFont(opt.font_family)
    base_font.setPointSizeF(opt.font_size)

    def make_doc(html: str, images: dict[str, bytes] | None = None) -> QTextDocument:
        doc = QTextDocument()
        doc.documentLayout().setPaintDevice(writer)
        doc.setDefaultFont(base_font)
        doc.setDocumentMargin(0)
        doc.setPageSize(QSizeF(page_w, body_h))
        css = (f"body {{ font-family: '{opt.font_family}'; }}"
               f"p {{ margin-top: 0; margin-bottom: {opt.font_size * 0.35:.1f}pt; text-indent: 1.2em; }}"
               "h1 { font-size: 1.6em; text-align: center; margin-bottom: 1em; }"
               "h2 { font-size: 1.3em; } h3 { font-size: 1.15em; }"
               "blockquote { margin-left: 2em; margin-right: 2em; font-style: italic; }"
               ".toc-title { font-size: 1.6em; text-align: center; }")
        doc.setDefaultStyleSheet(css)
        for name, data in (images or {}).items():
            img = QImage.fromData(data)
            if not img.isNull():
                max_w = page_w * 0.95
                max_h = body_h * 0.9
                if img.width() > max_w or img.height() > max_h:
                    img = img.scaled(int(max_w), int(max_h), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), img)
        doc.setHtml(html)
        # Interlineado proporcional en todos los párrafos
        cur = doc.rootFrame().firstCursorPosition()
        block = doc.begin()
        dpi = writer.resolution()
        while block.isValid():
            fmt = QTextBlockFormat(block.blockFormat())
            fmt.setLineHeight(opt.line_height * 100, 1)   # 1 = QTextBlockFormat.ProportionalHeight
            cur.setPosition(block.position())
            in_table = cur.currentTable() is not None
            if (fmt.headingLevel() == 0 and not block.textList() and not in_table and block.text().strip()
                    and not (fmt.alignment() & Qt.AlignmentFlag.AlignHCenter)):
                fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
                fmt.setTextIndent(opt.font_size / 72 * dpi * 1.2)
                fmt.setBottomMargin(opt.font_size / 72 * dpi * 0.35)
            cur.setPosition(block.position())
            cur.setBlockFormat(fmt)
            block = block.next()
        return doc

    # ---- cuerpo: un documento con todos los capítulos (cada uno empieza en página nueva)
    all_images: dict[str, bytes] = {}
    parts = []
    for i, ch in enumerate(chapters, 1):
        body = ch.body
        for name, data in ch.images.items():
            uniq = f"c{i:04d}_{name}"
            all_images[uniq] = data
            body = re.sub(r"""src=(["'])""" + re.escape(name) + r"\1", f'src="{uniq}"', body)
        body = re.sub(r"""<img\b[^>]*?\bsrc=(["'])(?!c\d{4}_)[^"']*\1[^>]*>""", "", body)
        brk = ' style="page-break-before: always"' if i > 1 else ""
        heading = f'<h1{brk}>{_escape(ch.title)}</h1>'
        first = re.match(r"^\s*<h[1-3][^>]*>(.*?)</h[1-3]>", body, flags=re.S)
        if first and _norm(re.sub(r"<[^>]+>", "", first.group(1))) == _norm(ch.title):
            body = body[first.end():]                  # el título ya va en el encabezado del capítulo
        parts.append(heading + body)
    main = make_doc("<html><body>" + "".join(parts) + "</body></html>", all_images)
    main_pages = main.pageCount()

    # Página de inicio de cada capítulo (bloques con salto de página forzado, en orden)
    starts = [0]
    lay = main.documentLayout()
    block = main.begin()
    while block.isValid():
        if block.blockFormat().pageBreakPolicy() and block.blockNumber() > 0:
            top = lay.blockBoundingRect(block).top()
            starts.append(int(top // body_h))
        block = block.next()
    starts = starts[:len(chapters)] + [starts[-1]] * (len(chapters) - len(starts))

    cover_pages = 1 if (opt.cover and cover) else 0

    def toc_html(numbers: list[int]) -> str:
        rows = "".join(f'<tr><td>{_escape(ch.title)}</td><td align="right">{n}</td></tr>'
                       for ch, n in zip(chapters, numbers))
        return (f'<html><body><p class="toc-title" align="center"><b>Índice</b></p>'
                f'<table width="100%" cellspacing="4">{rows}</table></body></html>')

    toc_doc = None
    toc_pages = 0
    if opt.toc and len(chapters) > 1:
        toc_doc = make_doc(toc_html([0] * len(chapters)))
        toc_pages = toc_doc.pageCount()
        numbers = [cover_pages + toc_pages + s + 1 for s in starts]
        toc_doc = make_doc(toc_html(numbers))
        toc_pages = toc_doc.pageCount()

    painter = QPainter()
    if not painter.begin(writer):
        raise PdfError("No se pudo crear el archivo PDF.")
    page_no = 0
    try:
        foot_font = QFont(opt.font_family)
        foot_font.setPointSizeF(max(7.0, opt.font_size * 0.8))

        def new_page():
            nonlocal page_no
            if page_no > 0:
                writer.newPage()
            page_no += 1

        def footer():
            if opt.page_numbers:
                painter.save()
                painter.setFont(foot_font)
                painter.drawText(QRectF(0, page_h - footer_h, page_w, footer_h),
                                 int(Qt.AlignmentFlag.AlignCenter), str(page_no))
                painter.restore()

        if cover_pages:
            new_page()
            img = QImage.fromData(cover)
            if not img.isNull():
                img = img.scaled(int(page_w), int(page_h), Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
                painter.drawImage(int((page_w - img.width()) / 2), int((page_h - img.height()) / 2), img)

        def draw_doc(doc):
            for p in range(doc.pageCount()):
                new_page()
                painter.save()
                painter.translate(0, -p * body_h)
                doc.drawContents(painter, QRectF(0, p * body_h, page_w, body_h))
                painter.restore()
                footer()

        if toc_doc is not None:
            draw_doc(toc_doc)
        draw_doc(main)
    finally:
        painter.end()
    if not tmp.exists() or tmp.stat().st_size == 0:
        raise PdfError("El PDF generado está vacío.")
    tmp.replace(dest)
    expected = cover_pages + toc_pages + main_pages
    info = inspect_pdf(dest)
    if info.pages != expected:
        raise PdfError(f"El PDF tiene {info.pages} páginas y se esperaban {expected}.")
    return dest


def inspect_pdf(path: str | Path) -> PdfInfo:
    """Abre el PDF con QtPdf: número de páginas y texto de cada una (para verificar orden y contenido)."""
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    err = doc.load(str(path))
    if err != QPdfDocument.Error.None_:
        raise PdfError(f"El PDF no se puede abrir: {err}")
    try:
        texts = [doc.getAllText(i).text() for i in range(doc.pageCount())]
        title = doc.metaData(QPdfDocument.MetaDataField.Title) or ""
        return PdfInfo(doc.pageCount(), texts, str(title))
    finally:
        doc.close()
