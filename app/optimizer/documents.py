"""Procesos del optimizador Kobo para cada tipo de contenido que no es una página de cómic.

El optimizador de páginas (engine.py) trata páginas de cómic: recorte, contraste, escala de
grises, división de dobles páginas, etc. Esos procesos no son adecuados para otros contenidos, así que:

* Portadas: sólo se escalan para caber en 1072 × 1448 (Kobo Clara BW) manteniendo la proporción, en color
  (la portada se ve en la biblioteca del dispositivo) y sin recortes.
* Imágenes insertadas en libros (EPUB): se escalan para caber en la pantalla y se recomprimen; el texto,
  los estilos y la estructura no se tocan. Se genera una copia: el original nunca se modifica.
* PDF de texto: no se reprocesa. Rasterizar un PDF de texto destruiría el texto seleccionable y empeoraría la
  lectura; se indica al usuario que lo exporte con el tamaño de página de Kobo si lo necesita.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

KOBO_SIZE = (1072, 1448)      # Kobo Clara BW (ancho × alto)
DOC_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp")

KIND_EPUB = "epub"


def fit_size(w: int, h: int, box: tuple[int, int] = KOBO_SIZE) -> tuple[int, int]:
    s = min(box[0] / w, box[1] / h, 1.0)
    return max(1, round(w * s)), max(1, round(h * s))


def optimize_cover(data: bytes, box: tuple[int, int] = KOBO_SIZE, quality: int = 88) -> bytes:
    """Portada: escala para caber en la pantalla, conserva color y proporción, sin recortar."""
    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if im.width > box[0] or im.height > box[1]:
            im = im.resize(fit_size(im.width, im.height, box), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        return out.getvalue()


def optimize_book_image(data: bytes, ext: str, box: tuple[int, int] = KOBO_SIZE, quality: int = 85) -> bytes:
    """Imagen dentro de un libro: escala si supera la pantalla y conserva el formato (y la transparencia)."""
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        if im.width <= box[0] and im.height <= box[1] and ext in (".jpg", ".jpeg") and len(data) < 400_000:
            return data
        size = fit_size(im.width, im.height, box)
        im2 = im.resize(size, Image.Resampling.LANCZOS) if size != im.size else im
        out = io.BytesIO()
        if ext in (".jpg", ".jpeg"):
            im2.convert("RGB").save(out, "JPEG", quality=quality, optimize=True)
        elif ext == ".png":
            im2.save(out, "PNG", optimize=True)
        elif ext == ".gif":
            im2.save(out, "GIF")
        else:
            im2.save(out, "WEBP", quality=quality)
        result = out.getvalue()
        return result if len(result) < len(data) or size != im.size else data


@dataclass
class DocumentReport:
    kind: str
    images: int = 0
    resized: int = 0
    original_bytes: int = 0
    output_bytes: int = 0
    note: str = ""


def optimize_epub_images(src: str | Path, dest: str | Path, box: tuple[int, int] = KOBO_SIZE,
                         quality: int = 85, ctx=None) -> DocumentReport:
    """Copia del EPUB con las imágenes adaptadas a la pantalla. Texto, estilos y estructura intactos."""
    from app.exporters.epub import validate_epub
    src, dest = Path(src), Path(dest)
    if src.resolve() == dest.resolve():
        raise ValueError("El destino debe ser distinto del original (el original no se modifica).")
    rep = DocumentReport(KIND_EPUB, original_bytes=src.stat().st_size)
    tmp = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w") as zout:
        for info in zin.infolist():
            if ctx is not None:
                ctx.check()
            data = zin.read(info.filename)
            ext = Path(info.filename).suffix.lower()
            if info.filename == "mimetype":
                zout.writestr(zipfile.ZipInfo("mimetype"), data, compress_type=zipfile.ZIP_STORED)
                continue
            if ext in DOC_IMAGE_EXTS:
                rep.images += 1
                try:
                    new = optimize_book_image(data, ext, box, quality)
                except Exception:  # noqa: BLE001 - una imagen que Pillow no entiende se deja tal cual
                    new = data
                if new is not data:
                    rep.resized += 1
                data = new
            zout.writestr(info.filename, data, compress_type=info.compress_type)
    errors = validate_epub(tmp)
    if errors:
        tmp.unlink(missing_ok=True)
        raise ValueError("La copia optimizada no es válida: " + "; ".join(errors[:3]))
    tmp.replace(dest)
    rep.output_bytes = dest.stat().st_size
    rep.note = f"{rep.resized} de {rep.images} imágenes adaptadas a {box[0]}×{box[1]}"
    return rep
