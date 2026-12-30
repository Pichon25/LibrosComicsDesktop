"""Apertura segura de archivos comprimidos de cómic: ZIP/CBZ, RAR/CBR y 7Z/CB7.

El contenido se trata siempre como no confiable:

* El tipo se decide por la **firma** del archivo, no por su extensión (es habitual encontrar CBR que en
  realidad son ZIP).
* ZIP se lee en memoria, miembro a miembro, sin extraer nada al disco. RAR y 7Z se extraen a una carpeta
  nueva y vacía de la caché con una herramienta externa (ver ``tools_for``); después sólo se conservan las
  imágenes y ``ComicInfo.xml``. Nada de lo extraído se ejecuta.
* Se rechazan rutas absolutas o con ``..``, enlaces simbólicos, demasiadas entradas, archivos enormes y
  proporciones de compresión propias de una «bomba». La extracción tiene límite de tamaño (se vigila mientras
  ocurre) y de tiempo.
* El archivo original se abre sólo para lectura.

Herramientas para RAR y 7Z, por orden: ``tar.exe`` de Windows (bsdtar/libarchive, licencia BSD, incluido en
Windows 11 con soporte de RAR y 7Z), 7-Zip (LGPL) y UnRAR/WinRAR (gratuito para descomprimir). No se
distribuye ninguna: se usa la que esté instalada, y si falta se explica qué instalar.
"""
from __future__ import annotations

import functools
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core import paths
from app.utils.files import dir_size, is_image_name

log = logging.getLogger(__name__)


class ArchiveError(Exception):
    """El archivo no se puede abrir; el mensaje es apto para mostrar al usuario."""


class UnsafeArchive(ArchiveError):
    """El contenido supera los límites de seguridad."""


class MissingTool(ArchiveError):
    """Falta un programa externo para abrir este formato."""


class EncryptedArchive(ArchiveError):
    """El archivo está protegido con contraseña."""


@dataclass(frozen=True)
class Limits:
    entries: int = 20_000
    entry_bytes: int = 512 * 1024**2
    total_bytes: int = 8 * 1024**3
    ratio: int = 150                    # tamaño descomprimido / tamaño del archivo…
    ratio_from: int = 256 * 1024**2     # …sólo se mira a partir de este tamaño descomprimido
    seconds: int = 900


LIMITS = Limits()
SIGNATURES = [(b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"), (b"Rar!\x1a\x07", "rar"),
              (b"7z\xbc\xaf\x27\x1c", "7z"), (b"%PDF", "pdf")]


def sniff(path: str | Path) -> str | None:
    """Tipo real del archivo por su firma: zip | rar | 7z | pdf | None."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except OSError as exc:
        raise ArchiveError(f"No se puede leer el archivo: {exc}") from exc
    return next((k for sig, k in SIGNATURES if head.startswith(sig)), None)


def dangerous_name(name: str) -> bool:
    """Ruta absoluta, con unidad, con ``..`` o con caracteres de control."""
    n = name.replace("\\", "/")
    return (n.startswith("/") or re.match(r"^[A-Za-z]:", n) is not None or ".." in n.split("/")
            or any(ord(ch) < 32 for ch in n))


# ------------------------------------------------------------------------------------------------ ZIP
def check_zip(zf: zipfile.ZipFile, archive_size: int, limits: Limits = LIMITS) -> None:
    infos = zf.infolist()
    if len(infos) > limits.entries:
        raise UnsafeArchive(f"El archivo contiene {len(infos)} elementos; el máximo admitido es {limits.entries}.")
    total = 0
    for i in infos:
        if dangerous_name(i.filename):
            raise UnsafeArchive(f"El archivo contiene una ruta peligrosa: «{i.filename[:80]}».")
        if i.file_size > limits.entry_bytes:
            raise UnsafeArchive(f"«{i.filename[:80]}» es demasiado grande ({i.file_size // 1024**2} MB).")
        total += i.file_size
    _check_total(total, archive_size, limits)


def _check_total(total: int, archive_size: int, limits: Limits) -> None:
    if total > limits.total_bytes:
        raise UnsafeArchive("El contenido descomprimido es demasiado grande.")
    if total > limits.ratio_from and total > max(1, archive_size) * limits.ratio:
        raise UnsafeArchive("El archivo parece una bomba de descompresión: su contenido es desproporcionadamente "
                            "mayor que el propio archivo.")


def open_zip(path: str | Path, limits: Limits = LIMITS) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, NotImplementedError, ValueError) as exc:
        raise ArchiveError(f"El archivo ZIP está dañado o incompleto: {exc}") from exc
    try:
        check_zip(zf, os.path.getsize(path), limits)
        if any(i.flag_bits & 1 for i in zf.infolist() if is_image_name(i.filename)):
            raise EncryptedArchive("El archivo está protegido con contraseña.")
    except BaseException:
        zf.close()
        raise
    return zf


# ------------------------------------------------------------------------------------------------ RAR y 7Z
@dataclass(frozen=True)
class Tool:
    name: str
    exe: str
    kind: str       # tar | 7z | unrar


NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _first_existing(*candidates) -> str | None:
    return next((str(c) for c in candidates if c and Path(c).is_file()), None)


@functools.lru_cache(maxsize=1)
def installed_tools() -> tuple[Tool, ...]:
    out = []
    pf = [os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    if sys.platform == "win32":
        tar = _first_existing(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe")
    else:
        tar = shutil.which("bsdtar")
    if tar:
        out.append(Tool("tar de Windows (libarchive)", tar, "tar"))
    z = shutil.which("7z") or _first_existing(*(Path(p) / "7-Zip" / "7z.exe" for p in pf if p))
    if z:
        out.append(Tool("7-Zip", z, "7z"))
    u = shutil.which("unrar") or _first_existing(*(Path(p) / "WinRAR" / "UnRAR.exe" for p in pf if p))
    if u:
        out.append(Tool("UnRAR", u, "unrar"))
    return tuple(out)


@functools.lru_cache(maxsize=8)
def _tar_libs(exe: str) -> str:
    try:
        return subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15,
                              creationflags=NO_WINDOW).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return ""


def tools_for(kind: str) -> list[Tool]:
    """Herramientas instaladas capaces de abrir ``rar`` o ``7z``."""
    out = []
    for t in installed_tools():
        if t.kind == "tar":
            v = _tar_libs(t.exe)
            if "libarchive" not in v or (kind == "7z" and "liblzma" not in v):
                continue          # el tar de algunas versiones de Windows 10 no incluye LZMA
        if t.kind == "unrar" and kind != "rar":
            continue
        out.append(t)
    return out


def support_status() -> dict[str, str | None]:
    """Para la pantalla de configuración: herramienta que se usará para cada formato (o None)."""
    return {k: (tools_for(k)[0].name if tools_for(k) else None) for k in ("rar", "7z")}


def _missing(kind: str) -> MissingTool:
    return MissingTool(f"Para abrir archivos {kind.upper()} hace falta un descompresor y no se ha encontrado ninguno. "
                       "Windows 11 actualizado ya lo incluye; en otros equipos instala 7-Zip (gratuito, "
                       "https://www.7-zip.org) y vuelve a intentarlo.")


def _command(tool: Tool, src: Path, dest: Path) -> list[str]:
    if tool.kind == "tar":
        # Sin -P: libarchive no escribe rutas absolutas, con «..» ni a través de enlaces simbólicos
        return [tool.exe, "-x", "-f", str(src), "-C", str(dest)]
    if tool.kind == "7z":
        return [tool.exe, "x", "-y", "-p", "-bd", "-bso0", f"-o{dest}", "--", str(src)]
    return [tool.exe, "x", "-y", "-p-", "-idq", "--", str(src), str(dest) + os.sep]


def _run_limited(cmd: list[str], dest: Path, archive_size: int, limits: Limits) -> tuple[int, str]:
    """Ejecuta la extracción vigilando tamaño y tiempo; si se superan, la detiene."""
    # La salida va a un archivo: con una tubería, muchos mensajes de error bloquearían el proceso
    err_path = dest.with_name(dest.name + ".err")
    with open(err_path, "wb") as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                creationflags=NO_WINDOW)
        t0 = time.monotonic()
        try:
            wait = 0.1
            while True:
                try:
                    proc.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    wait = min(1.0, wait * 1.5)
                if time.monotonic() - t0 > limits.seconds:
                    raise UnsafeArchive("La extracción tarda demasiado; se ha detenido.")
                _check_total(dir_size(dest), archive_size, limits)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    text = err_path.read_bytes().decode("utf-8", "replace").strip()
    err_path.unlink(missing_ok=True)
    return proc.returncode, text


def _clean(folder: Path, archive_size: int, limits: Limits) -> int:
    """Deja sólo imágenes normales y ComicInfo.xml. Devuelve el número de imágenes."""
    images, entries, total = 0, 0, 0
    for root, dirs, files in os.walk(folder, topdown=False, followlinks=False):
        for name in files + dirs:
            p = Path(root) / name
            entries += 1
            if entries > limits.entries:
                raise UnsafeArchive("El archivo contiene demasiados elementos.")
            if p.is_symlink() or p.is_junction():
                p.unlink() if p.is_symlink() else p.rmdir()
                continue
            if p.is_dir():
                if not any(p.iterdir()):
                    p.rmdir()
                continue
            size = p.stat().st_size
            total += size
            if size > limits.entry_bytes:
                raise UnsafeArchive(f"«{name[:80]}» es demasiado grande.")
            if is_image_name(str(p.relative_to(folder))):
                images += 1
            elif name.lower() != "comicinfo.xml":
                p.unlink()
    _check_total(total, archive_size, limits)
    return images


def cache_key(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:24]


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def extract(path: str | Path, kind: str, limits: Limits = LIMITS) -> Path:
    """Extrae un RAR/7Z a la caché (una sola vez por archivo) y devuelve la carpeta."""
    path = Path(path)
    key = cache_key(path)
    final = paths.EXTRACT_DIR / key
    with _locks_guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        if final.is_dir():
            os.utime(final)                       # para descartar primero lo menos usado
            return final
        tools = tools_for(kind)
        if not tools:
            raise _missing(kind)
        size = path.stat().st_size
        problems = []
        for tool in tools:
            tmp = paths.EXTRACT_DIR / f".tmp_{uuid.uuid4().hex[:10]}"
            tmp.mkdir(parents=True)
            try:
                code, err = _run_limited(_command(tool, path, tmp), tmp, size, limits)
                images = _clean(tmp, size, limits)
                if code == 0 and images:
                    tmp.replace(final)
                    log.info("Extraído %s con %s (%d imágenes)", path.name, tool.name, images)
                    return final
                low = err.lower()
                if "password" in low or "passphrase" in low or "encrypt" in low:
                    raise EncryptedArchive("El archivo está protegido con contraseña.")
                problems.append(f"{tool.name}: " + (err.splitlines()[0][:200] if err else
                                                    "no contiene imágenes" if code == 0 else f"código {code}"))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                tmp.with_name(tmp.name + ".err").unlink(missing_ok=True)
        if all(p.endswith("no contiene imágenes") for p in problems):
            raise ArchiveError("El archivo no contiene imágenes.")
        raise ArchiveError(f"No se pudo abrir el archivo {kind.upper()} (puede estar dañado o usar una variante no "
                           "compatible). " + " · ".join(problems))


def trim_cache(max_bytes: int, keep: set[str] = frozenset()) -> int:
    """Libera extracciones antiguas hasta quedar por debajo de ``max_bytes``. Devuelve los bytes liberados."""
    if not paths.EXTRACT_DIR.is_dir():
        return 0
    entries = sorted(((d.stat().st_mtime, d, dir_size(d)) for d in paths.EXTRACT_DIR.iterdir()
                      if d.is_dir() and d.name not in keep), key=lambda e: e[0])
    total, freed = sum(e[2] for e in entries), 0
    for _t, d, size in entries:
        if total - freed <= max_bytes:
            break
        shutil.rmtree(d, ignore_errors=True)
        freed += size
    return freed
