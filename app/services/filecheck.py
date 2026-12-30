"""Revisión de los archivos descargados antes de añadirlos a la biblioteca.

Se mira el contenido, no el nombre: nunca se ejecuta ni se extrae nada. Las bombas de descompresión y las rutas
peligrosas las rechaza además ``app/formats/archives.py`` al abrir el archivo.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from app.formats.archives import ArchiveError, UnsafeArchive, check_zip, sniff
from app.sources.http import PROGRAM_EXTS

HEADS = {b"MZ": "un programa de Windows", b"\x7fELF": "un programa de Linux", b"\xca\xfe\xba\xbe": "un programa",
         b"#!": "un guion ejecutable", b"\xd0\xcf\x11\xe0": "un documento o instalador de Office o Windows",
         b"L\x00\x00\x00\x01\x14\x02\x00": "un acceso directo de Windows"}
EXPECTED = {".epub": ("zip",), ".pdf": ("pdf",), ".cbz": ("zip", "rar", "7z"), ".cbr": ("zip", "rar", "7z"),
            ".cb7": ("zip", "rar", "7z"), ".txt": (None,)}


def check_file(path: str | Path) -> None:
    """Lanza un error comprensible si el archivo no es lo que dice ser o lleva programas dentro."""
    path = Path(path)
    with open(path, "rb") as fh:
        head = fh.read(512)
    if not head:
        raise ArchiveError("El archivo está vacío.")
    for sig, what in HEADS.items():
        if head.startswith(sig):
            raise UnsafeArchive(f"El archivo no es un libro: es {what}. Se ha descartado sin abrirlo.")
    start = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if start.startswith((b"<!doctype html", b"<html")):
        raise ArchiveError("La fuente envió una página web en lugar del archivo.")
    kind, want = sniff(path), EXPECTED.get(path.suffix.lower())
    if want is not None and kind not in want:
        raise ArchiveError(f"El contenido del archivo no corresponde a su formato ({path.suffix[1:].upper()}).")
    if kind == "zip":
        try:
            with zipfile.ZipFile(path) as z:
                check_zip(z, path.stat().st_size)
                bad = next((n for n in z.namelist() if any(n.lower().rstrip(". ").endswith(e) for e in PROGRAM_EXTS)), None)
        except zipfile.BadZipFile as exc:
            raise ArchiveError("El archivo está dañado o incompleto.") from exc
        if bad:
            raise UnsafeArchive(f"El archivo contiene un programa («{bad[-60:]}»). Se ha descartado sin abrirlo.")
