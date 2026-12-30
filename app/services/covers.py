"""Portadas de la biblioteca: imagen a buena resolución (persistente) y miniatura (regenerable).

Son copias propias: cambiar una portada nunca modifica el libro o cómic. Las obras y las agrupaciones tienen
portadas independientes (``obra_12_…jpg``, ``grupo_3_…jpg``).
"""
from __future__ import annotations

import io
import logging
import time
from pathlib import Path

from PIL import Image, ImageOps

from app.core import paths

log = logging.getLogger(__name__)
FULL_MAX = (1072, 1448)
THUMB = (400, 580)


def load_rgb(source) -> Image.Image:
    """Imagen RGB a partir de bytes, una ruta o una página de cómic."""
    if isinstance(source, (bytes, bytearray)):
        im = Image.open(io.BytesIO(source))
    elif isinstance(source, (str, Path)):
        im = Image.open(source)
    else:
        im = Image.open(io.BytesIO(source.read_bytes()))
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        return bg
    return im.convert("RGB")


def save(prefix: str, source, crop: tuple | None = None, front_half: bool = False) -> str:
    """Guarda la portada ``prefix`` («obra_12») y elimina las versiones anteriores. Devuelve su ruta."""
    im = load_rgb(source)
    if crop:
        l, t, r, b = (int(round(v)) for v in crop)
        l, t, r, b = max(0, l), max(0, t), min(im.width, r), min(im.height, b)
        if r - l < 16 or b - t < 16:
            raise ValueError("El recorte es demasiado pequeño.")
        im = im.crop((l, t, r, b))
    elif front_half and im.width > im.height * 1.15:
        im = im.crop((im.width // 2, 0, im.width, im.height))      # cubierta desplegada: la portada es la mitad derecha
    im.thumbnail(FULL_MAX, Image.Resampling.LANCZOS)
    paths.COVERS_DIR.mkdir(parents=True, exist_ok=True)
    full = paths.COVERS_DIR / f"{prefix}_{int(time.time() * 1000)}.jpg"
    im.save(full, "JPEG", quality=92, optimize=True)
    remove(prefix, keep=full)
    thumb(str(full))
    return str(full)


def remove(prefix: str, keep: Path | None = None) -> None:
    for d in (paths.COVERS_DIR, paths.THUMBS_DIR):
        for old in d.glob(f"{prefix}_*.jpg"):
            if keep is None or old.name != keep.name:
                old.unlink(missing_ok=True)


def thumb(cover: str | None) -> str | None:
    """Ruta de la miniatura (se crea si falta)."""
    if not cover:
        return None
    src, dst = Path(cover), paths.THUMBS_DIR / Path(cover).name
    if dst.exists():
        return str(dst)
    if not src.exists():
        return None
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            im.thumbnail(THUMB, Image.Resampling.LANCZOS)
            dst.parent.mkdir(parents=True, exist_ok=True)
            im.save(dst, "JPEG", quality=86)
        return str(dst)
    except OSError:
        log.warning("Portada ilegible: %s", src)
        return None
