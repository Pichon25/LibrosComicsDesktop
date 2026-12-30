"""Rutas de la aplicación. Independientes de cualquier otra aplicación.

* Recursos de sólo lectura (código, conectores incluidos, iconos): junto al código o, en el ejecutable,
  dentro de ``_internal`` (``sys._MEIPASS``).
* Datos del usuario: ``%LOCALAPPDATA%\\LibrosComicsDesktop``. Se puede cambiar con la variable de entorno
  ``LIBROSCOMICS_HOME`` o, en modo portátil, creando ``portable.txt`` junto al programa (``datos_usuario``).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "LibrosComicsDesktop"
DISPLAY_NAME = "Libros & Cómics Desktop"
APP_VERSION = "1.1.0"
DB_NAME = "biblioteca.db"


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(f"LIBROSCOMICS_{name}") or default


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parents[2]


def user_home() -> Path:
    custom = env("HOME")
    if custom:
        return Path(custom).expanduser().resolve()
    if (app_root() / "portable.txt").exists():
        return app_root() / "datos_usuario"
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME


ROOT = app_root()
RESOURCES = resource_root()
HOME = user_home()

DATA_DIR = HOME / "data"                    # base de datos y configuración
COVERS_DIR = HOME / "portadas"              # portadas a buena resolución (persistentes)
CACHE_DIR = HOME / "cache"                  # todo lo que se puede volver a generar
THUMBS_DIR = CACHE_DIR / "miniaturas"
EXTRACT_DIR = CACHE_DIR / "extraido"        # páginas extraídas de CBR/RAR/7Z
TEMP_DIR = CACHE_DIR / "tmp"                # descargas y extracciones en curso
LOGS_DIR = HOME / "logs"
USER_PLUGINS_DIR = HOME / "plugins"
EXPORTS_DIR = HOME / "exportaciones"
LIBRARY_DIR = HOME / "biblioteca"           # copias gestionadas y descargas
DB_PATH = DATA_DIR / DB_NAME
ASSETS_DIR = RESOURCES / "assets"


def ensure_dirs() -> None:
    for d in (DATA_DIR, COVERS_DIR, CACHE_DIR, THUMBS_DIR, EXTRACT_DIR, TEMP_DIR, LOGS_DIR, USER_PLUGINS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def asset(name: str) -> Path:
    return ASSETS_DIR / name
