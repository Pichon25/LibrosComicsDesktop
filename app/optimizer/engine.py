"""Motor de optimización de imágenes para E-Ink.

Flujo por página:
  1. Decodificación + orientación EXIF + aplanado de transparencias sobre blanco.
  2. Clasificación: color / gris / B/N.
  3. Conversión a escala de grises cuando conviene (las páginas a color se conservan si el perfil lo indica).
  4. Recorte conservador de márgenes blancos (opcional).
  5. Detección de página doble → dividir (en orden de lectura) o girar (opcional).
  6. Escalado inteligente: nunca amplía; respeta la orientación; concede resolución extra a páginas con
     texto diminuto.
  7. Ajustes tonales (gamma, autocontraste) y enfoque suave tras la reducción.
  8. Codificación eligiendo el formato más eficiente compatible con Kobo (JPEG o PNG de 16 grises).
"""
from __future__ import annotations

import io
import logging
import shutil
import statistics
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from app.core.jobs import Cancelled, JobContext, NULL_CONTEXT
from app.optimizer import analysis
from app.optimizer.params import OptimizeParams

log = logging.getLogger(__name__)
Image.MAX_IMAGE_PIXELS = 200_000_000


@dataclass
class EncodedImage:
    data: bytes
    ext: str
    width: int
    height: int


@dataclass
class PageInfo:
    index: int
    source: str
    original_bytes: int
    kind: str = "?"
    outputs: list[str] = field(default_factory=list)
    output_bytes: int = 0
    formats: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)   # blank, duplicate, double, split, rotated, cropped, resized, hires, kept_original
    original_size: tuple[int, int] = (0, 0)
    output_sizes: list[tuple[int, int]] = field(default_factory=list)
    hash: int | None = None


@dataclass
class PagesReport:
    out_dir: str
    pages: list[PageInfo]
    original_bytes: int
    output_bytes: int
    warnings: list[str] = field(default_factory=list)

    @property
    def reduction(self) -> float:
        return 0.0 if not self.original_bytes else 1 - self.output_bytes / self.original_bytes

    def to_dict(self) -> dict:
        return {
            "out_dir": self.out_dir, "original_bytes": self.original_bytes, "output_bytes": self.output_bytes,
            "warnings": self.warnings,
            "pages": [{"index": p.index, "source": Path(p.source).name, "kind": p.kind, "outputs": p.outputs,
                       "original_bytes": p.original_bytes, "output_bytes": p.output_bytes, "formats": p.formats,
                       "flags": p.flags} for p in self.pages],
        }


# ----------------------------------------------------------------- utilidades de imagen

def load_image(data: bytes, fix_orientation: bool = True) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    if fix_orientation:
        im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.getchannel("A"))
        return bg
    if im.mode in ("I;16", "I", "F"):
        return ImageOps.autocontrast(im.convert("L"))
    if im.mode == "CMYK":
        return im.convert("RGB")
    if im.mode not in ("RGB", "L", "1"):
        return im.convert("RGB")
    if im.mode == "1":
        return im.convert("L")
    im.load()
    return im


def _tone_lut(gamma: float, black: int, white: int, gray: bool) -> list[int] | None:
    """Curva tonal: niveles (punto negro/blanco, sólo en páginas grises) + gamma. None si es identidad."""
    if not gray:
        black, white = 0, 255
    black = max(0, min(int(black), 120))
    white = max(black + 16, min(int(white), 255))
    use_gamma = gamma and abs(gamma - 1.0) > 1e-3
    if black == 0 and white == 255 and not use_gamma:
        return None
    lut = []
    for i in range(256):
        v = (i - black) / (white - black)
        v = min(1.0, max(0.0, v))
        if use_gamma:
            v = v ** (1 / gamma)
        lut.append(round(255 * v))
    return lut


def encode_jpeg(im: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    kw = {"quality": int(quality), "optimize": True}
    if im.mode == "RGB":
        kw["subsampling"] = "4:2:0" if quality < 90 else "4:4:4"
    im.save(buf, "JPEG", **kw)  # JPEG base (no progresivo): máxima compatibilidad con Kobo
    return buf.getvalue()


def encode_png_levels(im: Image.Image, levels: int) -> bytes:
    """PNG paletizado con `levels` grises exactos (16 = lo que realmente muestra la pantalla E-Ink)."""
    levels = max(2, min(256, int(levels)))
    step = 255 / (levels - 1)
    idx_lut = [round(v / step) for v in range(256)]
    idx = im.convert("L").point(idx_lut)
    pal_img = Image.frombytes("P", idx.size, idx.tobytes())
    palette = []
    for i in range(levels):
        g = round(i * step)
        palette += [g, g, g]
    pal_img.putpalette(palette)
    buf = io.BytesIO()
    kw = {"optimize": True}
    if levels <= 2:
        kw["bits"] = 1
    elif levels <= 4:
        kw["bits"] = 2
    elif levels <= 16:
        kw["bits"] = 4
    pal_img.save(buf, "PNG", **kw)
    return buf.getvalue()


def encode_png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def encode_webp(im: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=int(quality), method=5)
    return buf.getvalue()


def _encode(im: Image.Image, kind: str, p: OptimizeParams) -> tuple[bytes, str]:
    fmt = p.output_format
    gray = im.mode in ("L", "1")
    if gray and kind == "bw" and p.bw_threshold > 0:
        thr = int(p.bw_threshold)
        bw = im.convert("L").point(lambda v: 255 if v > thr else 0).convert("1")
        buf = io.BytesIO()
        bw.save(buf, "PNG", optimize=True)
        return buf.getvalue(), ".png"
    q = p.jpeg_quality if gray else p.color_jpeg_quality
    if fmt == "jpeg":
        return encode_jpeg(im, q), ".jpg"
    if fmt == "webp":
        return encode_webp(im, q), ".webp"
    if fmt == "png":
        return (encode_png_levels(im, p.gray_levels) if gray and p.gray_levels else encode_png(im)), ".png"
    # auto
    if not gray:
        return encode_jpeg(im, q), ".jpg"
    jpg = encode_jpeg(im, q)
    if p.gray_levels:
        png = encode_png_levels(im, p.gray_levels)
        if len(png) < len(jpg):
            return png, ".png"
    return jpg, ".jpg"


def _fit_scale(w: int, h: int, box_w: int, box_h: int) -> float:
    return min(1.0, box_w / w, box_h / h)


# ----------------------------------------------------------------- página

def optimize_image_bytes(data: bytes, params: OptimizeParams, rtl: bool = False,
                         median_ratio: float | None = None, source_ext: str = ".jpg") -> tuple[list[EncodedImage], PageInfo]:
    info = PageInfo(index=0, source="", original_bytes=len(data))
    if params.passthrough:
        with Image.open(io.BytesIO(data)) as im:
            info.original_size = im.size
            info.output_sizes = [im.size]
        ext = ".jpg" if source_ext.lower() == ".jpeg" else source_ext.lower()
        info.formats = [ext.lstrip(".")]
        info.output_bytes = len(data)
        return [EncodedImage(data, ext, *info.original_size)], info

    im = load_image(data, params.fix_orientation)
    info.original_size = im.size
    info.hash = analysis.dhash(im)
    if analysis.is_blank(im):
        info.flags.append("blank")
    kind = analysis.classify_color(im)
    info.kind = kind

    to_gray = params.grayscale == "always" or (
        params.grayscale == "auto" and (kind in ("gray", "bw") or params.color_pages == "grayscale"))
    if params.grayscale == "never":
        to_gray = False
    im = im.convert("L") if to_gray else im.convert("RGB")
    geometric_change = False

    if params.crop_margins and "blank" not in info.flags:
        box = analysis.content_box(im, params.crop_tolerance, params.crop_max_ratio)
        if box:
            im = im.crop(box)
            info.flags.append("cropped")
            geometric_change = True

    parts = [im]
    if params.detect_double and analysis.is_double_page(im.size, median_ratio):
        info.flags.append("double")
        if params.split_double == "split":
            w, h = im.size
            left, right = im.crop((0, 0, w // 2, h)), im.crop((w // 2, 0, w, h))
            parts = [right, left] if rtl else [left, right]
            info.flags.append("split")
            geometric_change = True
        elif params.split_double == "rotate":
            parts = [im.rotate(90, expand=True)]
            info.flags.append("rotated")
            geometric_change = True

    outputs: list[EncodedImage] = []
    for part in parts:
        w, h = part.size
        landscape = w > h
        box_w, box_h = (params.target_height, params.target_width) if landscape else (params.target_width, params.target_height)
        scale = _fit_scale(w, h, box_w, box_h)
        if scale < 1.0 and params.hires_factor > 1.0:
            if analysis.detail_density(part) >= params.detail_threshold:
                scale = _fit_scale(w, h, int(box_w * params.hires_factor), int(box_h * params.hires_factor))
                if "hires" not in info.flags:
                    info.flags.append("hires")
        if scale < 0.999:
            nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
            part = part.resize((nw, nh), Image.Resampling.LANCZOS, reducing_gap=3.0)
            if "resized" not in info.flags:
                info.flags.append("resized")
            geometric_change = True
            if params.sharpen > 0:
                part = part.filter(ImageFilter.UnsharpMask(radius=1.0, percent=int(params.sharpen * 100), threshold=2))
        lut = _tone_lut(params.gamma, params.black_point, params.white_point, part.mode == "L")
        if lut is not None:
            part = part.point(lut * (3 if part.mode == "RGB" else 1))
        if params.autocontrast and part.mode == "L":
            part = ImageOps.autocontrast(part, cutoff=0.3, preserve_tone=False)
        data_out, ext = _encode(part, kind, params)
        outputs.append(EncodedImage(data_out, ext, part.width, part.height))

    src_ext = ".jpg" if source_ext.lower() == ".jpeg" else source_ext.lower()
    total = sum(len(o.data) for o in outputs)
    if (params.never_larger and not geometric_change and len(outputs) == 1 and total >= len(data)
            and src_ext in (".jpg", ".png") and params.output_format in ("auto", src_ext.lstrip(".").replace("jpg", "jpeg"))):
        outputs = [EncodedImage(data, src_ext, *info.original_size)]
        info.flags.append("kept_original")

    info.formats = [o.ext.lstrip(".") for o in outputs]
    info.output_bytes = sum(len(o.data) for o in outputs)
    info.output_sizes = [(o.width, o.height) for o in outputs]
    return outputs, info


def preview_page(path, params: OptimizeParams, rtl: bool = False,
                 median_ratio: float | None = None) -> tuple[list[EncodedImage], PageInfo]:
    """`path` puede ser un Path o una página dentro de un CBZ o PDF (ver app.utils.pages)."""
    if isinstance(path, str):
        path = Path(path)
    outs, info = optimize_image_bytes(path.read_bytes(), params, rtl, median_ratio, path.suffix)
    info.source = str(path)
    return outs, info


def median_aspect(pages: list) -> float | None:
    from app.utils.pages import open_image
    ratios = []
    for p in pages[: min(len(pages), 60)]:
        try:
            with open_image(p) as im:
                ratios.append(im.width / im.height)
        except Exception:  # noqa: BLE001
            continue
    return statistics.median(ratios) if ratios else None


# ----------------------------------------------------------------- cómic completo

def process_pages(pages: list[Path], out_dir: Path, params: OptimizeParams, rtl: bool = False,
                    ctx: JobContext = NULL_CONTEXT, workers: int = 3,
                    progress_offset: int = 0, progress_total: int | None = None) -> PagesReport:
    """Optimiza todas las páginas de un cómic en `out_dir` (0001.ext, 0002.ext…).

    Procesa en paralelo con memoria acotada (cada hilo trabaja con una sola página y la escribe
    en disco inmediatamente). Nunca elimina páginas: las páginas en blanco o repetidas sólo se marcan.
    """
    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_dir.parent / f".procesando_{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True)
    total_steps = progress_total or len(pages)
    median = median_aspect(pages) if not params.passthrough else None
    infos: dict[int, PageInfo] = {}
    temp_names: dict[int, list[str]] = {}

    def work(i: int, path: Path):
        ctx.check()
        data = path.read_bytes()
        outs, info = optimize_image_bytes(data, params, rtl, median, path.suffix)
        info.index, info.source = i, str(path)
        names = []
        for j, o in enumerate(outs):
            name = f"{i:05d}_{j}{o.ext}"
            (tmp / name).write_bytes(o.data)
            names.append(name)
        return i, info, names

    done = 0
    try:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futures = [ex.submit(work, i, p) for i, p in enumerate(pages)]
            try:
                for fut in as_completed(futures):
                    i, info, names = fut.result()
                    infos[i], temp_names[i] = info, names
                    done += 1
                    ctx.progress(progress_offset + done, total_steps, f"Página {done}/{len(pages)}")
                    if ctx.is_cancelled():
                        raise Cancelled()
            except BaseException:
                for f in futures:
                    f.cancel()
                raise

        # Renumeración final en orden de lectura
        n = 0
        for i in range(len(pages)):
            info = infos[i]
            final_names = []
            for name in temp_names[i]:
                n += 1
                ext = Path(name).suffix
                new = f"{n:04d}{ext}"
                (tmp / name).rename(tmp / new)
                final_names.append(new)
            info.outputs = final_names

        # Avisos (sin borrar nada)
        warnings = []
        ordered = [infos[i] for i in range(len(pages))]
        for info in ordered:
            if "blank" in info.flags:
                warnings.append(f"Página {info.index + 1} parece estar en blanco (se conserva).")
        for a, b in zip(ordered, ordered[1:]):
            if a.hash is not None and b.hash is not None and "blank" not in a.flags \
                    and analysis.hamming(a.hash, b.hash) <= 2:
                b.flags.append("duplicate")
                warnings.append(f"Las páginas {a.index + 1} y {b.index + 1} parecen repetidas (se conservan).")

        if out_dir.exists():
            shutil.rmtree(out_dir)
        tmp.rename(out_dir)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    orig = sum(i.original_bytes for i in ordered)
    new = sum(i.output_bytes for i in ordered)
    return PagesReport(str(out_dir), ordered, orig, new, warnings)
