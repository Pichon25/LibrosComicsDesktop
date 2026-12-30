"""Escritura de CBZ: páginas numeradas en orden de lectura, ComicInfo.xml y verificación posterior.

Las imágenes se copian byte a byte. Sólo se convierten si el destino lo necesita (``kobo_safe``: WebP, AVIF,
BMP o TIFF a JPEG/PNG) o si proceden de un PDF, cuyas páginas hay que dibujar.
"""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

from PIL import Image

from app.core.jobs import NULL_CONTEXT, JobContext
from app.formats import comicinfo

SAFE_EXTS = {".jpg", ".jpeg", ".png"}


def _encode_safe(data: bytes) -> tuple[bytes, str]:
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        out = io.BytesIO()
        if im.mode in ("RGBA", "LA", "P"):
            im.convert("RGBA" if im.mode != "P" or "transparency" in im.info else "RGB").save(out, "PNG", optimize=True)
            return out.getvalue(), ".png"
        im.convert("L" if im.mode in ("L", "1") else "RGB").save(out, "JPEG", quality=93)
        return out.getvalue(), ".jpg"


def write_cbz(pages: list, dest: str | Path, fields: dict[str, str] | None = None, existing: bytes | None = None,
              cover: bytes | None = None, kobo_safe: bool = False, ctx: JobContext = NULL_CONTEXT,
              on_page=None) -> Path:
    """Crea ``dest``. ``cover`` añade una portada delante de las páginas. No deja archivos a medias."""
    if not pages:
        raise ValueError("No hay páginas que guardar.")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    total = len(pages) + (1 if cover else 0)
    width = max(4, len(str(total)))
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
            xml = comicinfo.build({**(fields or {}), "PageCount": str(total)}, existing, keep_pages=False)
            zf.writestr("ComicInfo.xml", xml, compress_type=zipfile.ZIP_DEFLATED)
            n = 0
            for p in ([cover] if cover else []) + list(pages):
                ctx.check()
                n += 1
                data, ext = (p, ".jpg") if isinstance(p, bytes) else (p.read_bytes(), p.suffix.lower())
                if kobo_safe and ext not in SAFE_EXTS:
                    data, ext = _encode_safe(data)
                zf.writestr(f"{n:0{width}d}{'.jpg' if ext == '.jpeg' else ext}", data)
                if on_page:
                    on_page(n, total)
        errors = verify_cbz(tmp, total)
        if errors:
            raise ValueError("El CBZ generado no es correcto: " + "; ".join(errors[:3]))
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


def verify_cbz(path: str | Path, expected: int) -> list[str]:
    """Comprueba CRC, número y orden de páginas y que cada imagen se puede abrir."""
    errs = []
    with zipfile.ZipFile(path) as zf:
        bad = zf.testzip()
        if bad:
            errs.append(f"CRC incorrecto en {bad}")
        imgs = [n for n in zf.namelist() if n != "ComicInfo.xml"]
        if [int(os.path.splitext(n)[0]) for n in imgs] != list(range(1, expected + 1)):
            errs.append(f"se esperaban {expected} páginas correlativas y hay {len(imgs)}")
        for n in imgs:
            try:
                with Image.open(io.BytesIO(zf.read(n))) as im:
                    im.verify()
            except Exception as exc:  # noqa: BLE001
                errs.append(f"la página {n} no es una imagen válida ({exc})")
    return errs
