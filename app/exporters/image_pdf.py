"""PDF de imágenes (una por página) sin pérdida: los JPEG se incrustan tal cual y el resto, comprimido con Flate."""
from __future__ import annotations

import io
import zlib
from pathlib import Path

from PIL import Image, ImageOps

from app.core.jobs import NULL_CONTEXT, JobContext

DPI = 150


def _text(s: str) -> bytes:
    return b"<" + ("\ufeff" + s).encode("utf-16-be").hex().encode() + b">"


def _image(data: bytes) -> tuple[int, int, bytes, bytes, bytes]:
    """(ancho, alto, espacio de color, filtro, datos)."""
    with Image.open(io.BytesIO(data)) as im:
        rotated = im.getexif().get(0x0112, 1) not in (0, 1)
        if im.format == "JPEG" and im.mode in ("L", "RGB") and not rotated:
            return im.width, im.height, b"/DeviceGray" if im.mode == "L" else b"/DeviceRGB", b"/DCTDecode", data
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            rgba = im.convert("RGBA")
            im = Image.new("RGB", im.size, "white")
            im.paste(rgba, mask=rgba.getchannel("A"))
        im = im.convert("L" if im.mode in ("1", "L", "I;16") else "RGB")
        return im.width, im.height, b"/DeviceGray" if im.mode == "L" else b"/DeviceRGB", b"/FlateDecode", \
            zlib.compress(im.tobytes(), 6)


def build_image_pdf(pages: list, dest: str | Path, title: str = "", author: str = "", cover: bytes | None = None,
                    rtl: bool = False, ctx: JobContext = NULL_CONTEXT, on_page=None) -> Path:
    if not pages:
        raise ValueError("No hay páginas que exportar.")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    items = ([cover] if cover else []) + list(pages)
    n = len(items)
    offsets: dict[int, int] = {}
    try:
        with open(tmp, "wb") as fh:
            fh.write(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")

            def obj(num: int, head: bytes, stream: bytes | None = None):
                offsets[num] = fh.tell()
                fh.write(b"%d 0 obj\n" % num + head)
                if stream is not None:
                    fh.write(b"\nstream\n" + stream + b"\nendstream")
                fh.write(b"\nendobj\n")

            # 1 catálogo, 2 árbol de páginas, 3 información; después 3 objetos por página
            for i, src in enumerate(items):
                ctx.check()
                w, h, space, filt, data = _image(src if isinstance(src, bytes) else src.read_bytes())
                pw, ph = w * 72 / DPI, h * 72 / DPI
                p = 4 + i * 3
                obj(p, b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /XObject << /I %d 0 R >> >> "
                       b"/Contents %d 0 R >>" % (pw, ph, p + 2, p + 1))
                draw = b"q %.2f 0 0 %.2f 0 0 cm /I Do Q" % (pw, ph)
                obj(p + 1, b"<< /Length %d >>" % len(draw), draw)
                obj(p + 2, b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 "
                           b"/Filter %s /Length %d >>" % (w, h, space, filt, len(data)), data)
                if on_page:
                    on_page(i + 1, n)
            prefs = b" /ViewerPreferences << /Direction /R2L >>" if rtl else b""
            obj(1, b"<< /Type /Catalog /Pages 2 0 R%s >>" % prefs)
            obj(2, b"<< /Type /Pages /Count %d /Kids [%s] >>" % (n, b" ".join(b"%d 0 R" % (4 + i * 3) for i in range(n))))
            obj(3, b"<< /Title %s /Author %s /Creator %s >>" % (_text(title), _text(author),
                                                                _text("Libros & Cómics Desktop")))
            xref = fh.tell()
            size = 4 + n * 3
            fh.write(b"xref\n0 %d\n0000000000 65535 f \n" % size)
            for num in range(1, size):
                fh.write(b"%010d 00000 n \n" % offsets[num])
            fh.write(b"trailer\n<< /Size %d /Root 1 0 R /Info 3 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref))
        from app.utils.pages import pdf_page_count
        if pdf_page_count(tmp) != n:
            raise ValueError("El PDF generado no se puede leer correctamente.")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest
