"""Utilidades de sistema de archivos."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif"}
ARCHIVE_EXTS = {".cbz", ".zip", ".cbr", ".rar", ".cb7", ".7z"}


def is_image_name(name: str) -> bool:
    base = os.path.basename(name)
    if base.startswith(".") or base.startswith("._") or "__MACOSX" in name:
        return False
    return os.path.splitext(name)[1].lower() in IMAGE_EXTS


def human_size(n: float | int | None) -> str:
    if n is None:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def dir_size(path: Path | str) -> int:
    total = 0
    p = Path(path)
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def list_images(folder: Path | str) -> list[Path]:
    from app.utils.text import natural_key

    p = Path(folder)
    if not p.is_dir():
        return []
    files = [f for f in p.iterdir() if f.is_file() and is_image_name(f.name)]
    files.sort(key=lambda f: natural_key(f.name))
    return files


def is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def safe_rmtree(path: Path, allowed_root: Path) -> bool:
    """Borra un directorio sólo si está dentro de allowed_root (protección contra rutas erróneas)."""
    path = Path(path)
    if not path.exists():
        return False
    if not is_within(path, allowed_root) or path.resolve() == Path(allowed_root).resolve():
        raise PermissionError(f"Ruta fuera del área permitida: {path}")
    shutil.rmtree(path, ignore_errors=False)
    return True
