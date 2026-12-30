# -*- mode: python ; coding: utf-8 -*-
"""Especificación de PyInstaller para Libros & Cómics Desktop.

    pyinstaller LibrosComicsDesktop.spec                -> dist\\LibrosComicsDesktop\\LibrosComicsDesktop.exe (carpeta, recomendado)
    set LIBROSCOMICS_ONEFILE=1 & pyinstaller ... -> dist\\LibrosComicsDesktop.exe (un único archivo, arranque más lento)

Los datos del usuario NO van dentro del paquete: se guardan en %LOCALAPPDATA%\\LibrosComicsDesktop (o en
«datos_usuario» junto al .exe si existe portable.txt). Ver app/core/paths.py.
"""
import os
import re
import sys
from importlib import metadata
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH)
sys.path.insert(0, str(ROOT))
from app.core.paths import APP_VERSION  # noqa: E402

ONEFILE = os.environ.get("LIBROSCOMICS_ONEFILE") == "1"

# Módulos de la aplicación (los conectores se importan dinámicamente con importlib)
hidden = (collect_submodules("app") + collect_submodules("ui") + collect_submodules("app.sources.plugins")
          + ["PySide6.QtSvg", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "yaml"])

# Módulos pesados que la aplicación no usa
excludes = [
    "tkinter", "matplotlib", "pytest", "IPython", "jupyter", "scipy", "pandas",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtQuick",
    "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtMultimedia",
    "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtTextToSpeech", "PySide6.QtDesigner",
]

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "licencias"), "licencias"),
]

# Textos de licencia de cada componente incluido
for name in ("pillow", "opencv-python-headless", "numpy", "httpx", "httpcore", "h11", "anyio", "idna", "certifi", "PyYAML"):
    dist = metadata.distribution(name)
    for f in dist.files or []:
        if ".dist-info" in str(f) and re.match(r"(?i)(licen[cs]e|copying)", f.name):
            sub = "_".join(f.parts[f.parts.index("licenses") + 1:-1]) if "licenses" in f.parts else ""
            datas.append((str(dist.locate_file(f)), "/".join(x for x in ("licencias", name, sub) if x)))
py_license = Path(sys.base_prefix) / "LICENSE.txt"
if py_license.exists():
    datas.append((str(py_license), "licencias/Python"))

# Información de versión del .exe (Propiedades → Detalles en el Explorador de Windows)
v = tuple(int(x) for x in APP_VERSION.split(".")) + (0,)
version_file = ROOT / "build" / "version_info.txt"
version_file.parent.mkdir(exist_ok=True)
version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('0C0A04B0', [
      StringStruct('CompanyName', 'Libros & Cómics Desktop'),
      StringStruct('FileDescription', 'Libros & Cómics Desktop - biblioteca, lector y optimizador de libros y cómics'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', 'LibrosComicsDesktop'),
      StringStruct('OriginalFilename', 'LibrosComicsDesktop.exe'),
      StringStruct('ProductName', 'Libros & Cómics Desktop'),
      StringStruct('ProductVersion', '{APP_VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [3082, 1200])])]
)
""", encoding="utf-8")

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

common = dict(
    name="LibrosComicsDesktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ROOT / "assets" / "libros_comics.ico"),
    version=str(version_file),
)

if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="LibrosComicsDesktop")
