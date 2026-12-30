"""Biblioteca de demostración con obras inventadas y dibujos generados. La usan la auditoría visual y las capturas."""
from __future__ import annotations

import io
import math
import random
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

PALETTES = [("#1d3b53", "#f2c14e", "#f78154"), ("#5b1a2e", "#f3d9b1", "#c44536"), ("#14342b", "#bbdfc5", "#ff8552"),
            ("#2b2d42", "#edf2f4", "#ef233c"), ("#3a2e39", "#f4d8cd", "#f15152"), ("#0b3954", "#bfd7ea", "#ff6663"),
            ("#40531b", "#f6e7cb", "#d1495b"), ("#23395b", "#b9e3c6", "#d81e5b")]


def font(size: int, bold: bool = False):
    for name in (("georgiab.ttf", "arialbd.ttf") if bold else ("georgia.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def scene(d: ImageDraw.ImageDraw, box, rnd: random.Random, pal, night: bool = False):
    """Una viñeta: cielo, astro, montañas y casas."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    d.rectangle(box, fill=pal[0] if night else pal[1])
    r = w * rnd.uniform(0.08, 0.14)
    cx, cy = x0 + w * rnd.uniform(0.2, 0.8), y0 + h * rnd.uniform(0.18, 0.38)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=pal[2] if not night else pal[1])
    for k, col in ((0.5, "#7a8b99"), (0.68, "#4d5b66")):
        pts, ph = [(x0, y1)], rnd.uniform(0, 6)
        for i in range(41):
            x = x0 + w * i / 40
            pts.append((x, y0 + h * k + math.sin(i / 4 + ph) * h * 0.07 + rnd.uniform(-1, 1) * h * 0.012))
        d.polygon([*pts, (x1, y1)], fill=col)
    for _ in range(rnd.randint(2, 5)):
        bw, bh = w * rnd.uniform(0.09, 0.17), h * rnd.uniform(0.14, 0.32)
        bx = x0 + rnd.uniform(0, w - bw)
        d.rectangle((bx, y1 - bh, bx + bw, y1), fill=pal[0], outline="#101010", width=2)
        for j in range(2):
            d.rectangle((bx + bw * (0.2 + j * 0.4), y1 - bh * 0.7, bx + bw * (0.38 + j * 0.4), y1 - bh * 0.5), fill=pal[2])


def cover(title: str, author: str, seed: int, size=(900, 1305), sub: str = "") -> bytes:
    rnd, pal = random.Random(seed), PALETTES[seed % len(PALETTES)]
    im = Image.new("RGB", size, pal[0])
    d = ImageDraw.Draw(im)
    scene(d, (0, int(size[1] * 0.34), size[0], size[1]), rnd, pal, night=seed % 2 == 0)
    f, lines, cur = font(92, True), [], ""
    for word in title.split():
        t = f"{cur} {word}".strip()
        if d.textlength(t, f) > size[0] - 120 and cur:
            lines.append(cur)
            cur = word
        else:
            cur = t
    y = 60
    for ln in [*lines, cur][:4]:
        d.text((60, y), ln, font=f, fill=pal[1])
        y += 98
    if sub:
        d.text((60, y + 6), sub, font=font(46), fill=pal[2])
    d.text((60, size[1] - 82), author, font=font(44, True), fill="white", stroke_width=3, stroke_fill="#101010")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=88)
    return b.getvalue()


def comic_page(n: int, seed: int, size=(1000, 1450), wide: bool = False) -> bytes:
    rnd, pal = random.Random(seed * 1000 + n), PALETTES[seed % len(PALETTES)]
    if wide:
        size = (size[0] * 2, size[1])
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    m, y = 44, 44
    rows = rnd.choice([(0.36, 0.3, 0.34), (0.5, 0.5), (0.3, 0.4, 0.3)])
    total = size[1] - 2 * m - 24 * (len(rows) - 1)
    for r in rows:
        h, cols, x = int(total * r / sum(rows)), rnd.choice([1, 2, 2, 3]), m
        for _ in range(cols):
            w = (size[0] - 2 * m - 24 * (cols - 1)) // cols
            sub = Image.new("RGB", (w, h))
            scene(ImageDraw.Draw(sub), (0, 0, w, h), rnd, pal, rnd.random() < 0.4)
            im.paste(sub, (x, y))
            d.rectangle((x, y, x + w, y + h), outline="#111", width=5)
            if rnd.random() < 0.7:
                text = rnd.choice(["¿Has oído eso?", "El faro está encendido.", "Hay que volver.", "Nadie vive allí.", "¡Mira, humo!"])
                f = font(28)
                tw = min(d.textlength(text, f) + 36, w - 30)
                d.rounded_rectangle((x + 16, y + 16, x + 16 + tw, y + 72), 26, fill="white", outline="#111", width=3)
                d.text((x + 34, y + 27), text, font=f, fill="#111")
            x += w + 24
        y += h + 24
    d.text((size[0] / 2 - 10, size[1] - 40), str(n), font=font(24), fill="#333")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=86)
    return b.getvalue()


def comic(path: Path, title: str, author: str, seed: int, pages: int = 8, sub: str = "", xml: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("000.jpg", cover(title, author, seed, sub=sub))
        for n in range(1, pages):
            zf.writestr(f"{n:03d}.jpg", comic_page(n, seed, wide=n == 5))
        zf.writestr("ComicInfo.xml", f'<?xml version="1.0"?><ComicInfo><Title>{title}</Title><Writer>{author}</Writer>{xml}</ComicInfo>')
    return path


TEXT = ("La niebla subía despacio desde el puerto y borraba primero las barcas, después las farolas y al final las casas. "
        "Marta contó los escalones en voz baja, como cuando era niña, y se detuvo en el último. Arriba, la lámpara seguía apagada.",
        "—No es la primera vez —dijo el farero sin volverse—. Cada invierno pasa lo mismo, y cada invierno alguien sube a preguntar.",
        "Abrió el cuaderno por la página señalada. Las letras, inclinadas y muy juntas, contaban la historia de un barco que nunca "
        "figuró en ningún registro y que, sin embargo, todo el pueblo recordaba haber visto.")


def book(path: Path, title: str, author: str, seed: int, chapters: int = 9, series: str = "", vol: float | None = None, publisher="Editorial de muestra") -> Path:
    from app.exporters.epub import EpubChapter, EpubMeta, build_epub
    path.parent.mkdir(parents=True, exist_ok=True)
    names = ["La niebla", "El cuaderno", "Una luz en el agua", "Los que se quedaron", "Carta sin remite", "La escalera", "Marea baja",
             "El último turno", "Amanecer"]
    ch = [EpubChapter(f"{i + 1}. {names[i % 9]}", "".join(f"<p>{TEXT[(i + k) % 3]}</p>" for k in range(16))) for i in range(chapters)]
    build_epub(EpubMeta(title=title, author=author, language="es", description="Un pueblo costero, un faro apagado y un cuaderno que nadie "
                        "reconoce como suyo. Obra inventada para la demostración.", publisher=publisher, cover=cover(title, author, seed)), ch, path)
    return path


def make(folder: Path) -> Path:
    F = Path(folder)
    for i in range(1, 5):
        comic(F / "La isla de vapor" / f"La isla de vapor - Tomo {i:02d}.cbz", "La isla de vapor", "Clara Rovira", 0, 9, f"Tomo {i}",
              f"<Series>La isla de vapor</Series><Volume>{i}</Volume><Publisher>Viñeta Norte</Publisher><Year>{2016 + i}</Year>"
              "<Penciller>Iván Soto</Penciller><LanguageISO>es</LanguageISO><Genre>Aventura, Ciencia ficción</Genre>"
              "<Summary>Una cartógrafa y un maquinista buscan una isla que cambia de sitio cada noche.</Summary>")
    comic(F / "Cuadernos de Marte.cbz", "Cuadernos de Marte", "Noa Brun", 5, 7, xml="<Format>Graphic Novel</Format><Year>2021</Year><LanguageISO>es</LanguageISO>")
    comic(F / "Ciudad de tiza - Integral.cbz", "Ciudad de tiza", "Teo Almanza", 3, 12, "Edición integral", "<Format>Integral</Format><Publisher>Viñeta Norte</Publisher>")
    book(F / "El faro apagado.epub", "El faro apagado", "Elena Vidal", 1)
    book(F / "Cartas desde el puerto.epub", "Cartas desde el puerto", "Elena Vidal", 4)
    book(F / "Manual del relojero.epub", "Manual del relojero", "Bruno Salas", 6, publisher="Ediciones del Engranaje")
    book(F / "Los inviernos cortos.epub", "Los inviernos cortos", "Aitana Ferrer", 7)
    return F


def fill(ctx, folder: Path) -> dict[str, int]:
    """Importa la muestra en un contexto y deja lecturas, colecciones y favoritos de ejemplo."""
    ctx.importer.import_all(ctx.importer.scan([make(folder)]))
    ids = {w.title: w.id for w in ctx.works.all()}
    isla = [w.id for w in sorted(ctx.works.all(), key=lambda w: w.order_key) if w.group("series") == "La isla de vapor"]
    faro, tiza, marte = ids["El faro apagado"], ids["Ciudad de tiza"], ids["Cuadernos de Marte"]
    g = ctx.groups
    s = g.ensure("saga", "Mares inciertos")
    g.add(s, [*isla, faro])
    c = g.ensure("collection", "Lecturas de otoño")
    g.add(c, [faro, marte, tiza])
    g.update(c, description="Para las tardes en las que anochece pronto.")
    g.update(s, parent_id=c)
    ctx.reading.set_status(isla[:1], "finished")
    ctx.reading.save(marte, None, {"page": 3}, 0.57)
    ctx.reading.save(isla[1], None, {"page": 3}, 0.44)
    ctx.reading.save(faro, None, {"section": 2, "scroll": 0.3}, 0.31)
    ctx.reading.add_bookmark(faro, None, {"section": 1, "scroll": 0.2}, "El barco que nadie registró")
    ctx.works.update(tiza, favorite=True)
    ctx.works.update(faro, favorite=True)
    return {"isla": isla[1], "isla1": isla[0], "faro": faro, "tiza": tiza, "saga": s, "coleccion": c}
