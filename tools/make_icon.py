"""Genera assets/libros_comics.png (512 px) y assets/libros_comics.ico (16–256 px) a partir del diseño de ui/app_icon.py.

Uso:  python tools/make_icon.py
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]


def render(size: int) -> Image.Image:
    from ui.app_icon import draw_icon
    pm = draw_icon(size)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    pm.save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


def main() -> int:
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    out = ROOT / "assets"
    out.mkdir(exist_ok=True)
    big = render(512)
    big.save(out / "libros_comics.png")
    # Cada tamaño se dibuja de forma nativa (no reescalado) para que los pequeños sean nítidos
    frames = {s: render(s) for s in SIZES}
    frames[256].save(out / "libros_comics.ico", format="ICO", sizes=[(s, s) for s in SIZES],
                     append_images=[frames[s] for s in SIZES if s != 256])
    with Image.open(out / "libros_comics.ico") as ico:
        got = sorted(ico.info.get("sizes", []))
    print(f"libros_comics.ico: {len(got)} tamaños {got}")
    print(f"libros_comics.png: {big.size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
