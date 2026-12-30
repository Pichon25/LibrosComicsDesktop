"""Utilidades de texto: orden natural, nombres seguros y comparación."""
from __future__ import annotations

import re
import unicodedata

_NUM_SPLIT = re.compile(r"(\d+)")


def natural_key(s: str):
    """Clave de orden natural: 'p2' < 'p10'."""
    parts = _NUM_SPLIT.split(s)          # posiciones impares = números (evita fallos con «²» y similares)
    return [int(t) if i % 2 else t.casefold() for i, t in enumerate(parts)]


_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_filename(name: str, max_len: int = 120) -> str:
    """Nombre de archivo válido en Windows, conservando acentos."""
    name = unicodedata.normalize("NFC", name or "").strip()
    name = _INVALID.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = "sin_nombre"
    if name.upper() in _RESERVED:
        name = f"_{name}"
    return name[:max_len].rstrip(" .")


def sort_title(title: str) -> str:
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().casefold().strip()
    for art in ("the ", "el ", "la ", "los ", "las "):
        if t.startswith(art):
            t = t[len(art):]
            break
    return t


def normalize_name(name: str) -> str:
    """Nombre comparable: sin acentos ni mayúsculas, números sin ceros a la izquierda y separadores
    unificados. «Capítulo 01» y «capitulo_1» dan lo mismo."""
    t = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().casefold()
    t = re.sub(r"\d+", lambda m: str(int(m.group())), t)
    t = re.sub(r"[^a-z0-9.]+", " ", t)
    return " ".join(t.split())


def format_number(n: float | None) -> str:
    if n is None:
        return "?"
    return str(int(n)) if float(n).is_integer() else f"{n:g}"
