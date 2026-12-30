"""Muestras generadas para las pruebas: dibujos y textos propios, sin material de terceros ni del usuario."""
from __future__ import annotations

import io
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.exporters.epub import EpubChapter, EpubMeta, build_epub
from app.exporters.image_pdf import build_image_pdf


def page(n: int, size=(620, 900), color=True, text="") -> Image.Image:
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    w, h = size
    hue = [(200, 60, 50), (40, 120, 180), (230, 170, 40), (60, 150, 90), (130, 70, 160)][n % 5] if color else (90, 90, 90)
    m = 30
    for i, box in enumerate([(m, m, w - m, h // 3), (m, h // 3 + 15, w // 2 - 8, 2 * h // 3),
                             (w // 2 + 8, h // 3 + 15, w - m, 2 * h // 3), (m, 2 * h // 3 + 15, w - m, h - m)]):
        c = tuple(min(255, v + 25 * i) for v in hue)
        d.rectangle(box, fill=c, outline="black", width=5)
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        d.ellipse((cx - 50, cy - 50, cx + 50, cy + 50), fill="white", outline="black", width=4)
        d.line((box[0], box[3], cx, cy), fill="black", width=3)
    f = ImageFont.load_default(46)
    d.text((w // 2, h // 6), text or f"Página {n}", fill="black", font=f, anchor="mm")
    return im


def jpg(im: Image.Image, q=88) -> bytes:
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    return b.getvalue()


def pages_bytes(n: int, **kw) -> list[tuple[str, bytes]]:
    # Sin ceros a la izquierda a propósito: el orden correcto es el natural (2 antes que 10)
    return [(f"pag {i}.jpg", jpg(page(i, **kw))) for i in range(1, n + 1)]


def make_zip(path: Path, items, xml: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for n, b in items:
            z.writestr(n, b)
        if xml:
            z.writestr("ComicInfo.xml", xml)
    return path


def make_folder(path: Path, items) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for n, b in items:
        (path / n).write_bytes(b)
    return path


def make_7z(path: Path, items, tmp: Path) -> Path:
    """7Z real creado con el tar de Windows (libarchive)."""
    src = make_folder(tmp, items)
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([r"C:\Windows\System32\tar.exe", "--format", "7zip", "-c", "-f", str(path), "-C", str(src), "."], check=True)
    return path


def make_rar(path: Path, items) -> Path:
    """RAR 4 sin compresión (método «almacenar»), escrito según la descripción pública del formato (technote de UnRAR)."""
    def block(typ: int, flags: int, body: bytes, data: bytes = b"") -> bytes:
        head = struct.pack("<BHH", typ, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head + data

    out = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for name, data in items:
        n = name.encode("ascii")
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data), 0x5A21_6000, 20, 0x30, len(n), 0x20) + n
        out += block(0x74, 0x8000, body, data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out + block(0x7B, 0x4000, b""))
    return path


def make_pdf(path: Path, n: int) -> Path:
    return build_image_pdf([jpg(page(i)) for i in range(1, n + 1)], path, "Cómic en PDF", "Autora de Prueba")


LOREM = ("La casa del faro estaba vacía desde el invierno, y sin embargo cada noche alguien encendía la lámpara. "
         "Los pescadores lo comentaban en voz baja, sin mirarse. Marina decidió subir a comprobarlo. ")


def make_epub(path: Path, title="El faro de prueba", author="Autora de Prueba", chapters=6, **meta) -> Path:
    im = jpg(page(3, (1600, 2200)))
    chs = [EpubChapter(f"Capítulo {i}", "".join(f"<p>{LOREM * 3}</p>" for _ in range(14)) +
                       ('<p><img src="lamina.jpg" alt="Lámina"/></p>' if i == 2 else ""),
                       {"lamina.jpg": im} if i == 2 else {}) for i in range(1, chapters + 1)]
    chs[3].body += "<p>Entonces apareció el albatros blanco.</p>"
    return build_epub(EpubMeta(title, author, cover=jpg(page(1, (900, 1300), text=title[:16])),
                               description="Relato escrito para las pruebas.", publisher="Editorial de Prueba", **meta), chs, path)


COMICINFO = """<?xml version="1.0"?><ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<Title>El origen</Title><Series>Saga Ámbar</Series><Number>3</Number><Volume>1998</Volume><Summary>Sinopsis original.</Summary>
<Year>1998</Year><Month>5</Month><Writer>Ana Guion, Luis Trama</Writer><Penciller>Eva Lápiz</Penciller><Colorist>Tomás Color</Colorist>
<Publisher>Editorial Ámbar</Publisher><Genre>Aventura, Humor</Genre><LanguageISO>es</LanguageISO><StoryArc>La llegada</StoryArc>
<AgeRating>Everyone</AgeRating><Pages><Page Image="1" Type="FrontCover"/></Pages></ComicInfo>"""
