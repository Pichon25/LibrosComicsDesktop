@echo off
setlocal
cd /d "%~dp0"
title Libros y Comics Desktop

where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")

if not exist ".venv\Scripts\python.exe" (
    echo [Libros y Comics Desktop] Primera ejecucion: creando entorno virtual...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo [Libros y Comics Desktop] No se encontro Python 3.10 o superior. Instalalo desde https://www.python.org/downloads/
        echo           marcando la casilla "Add python.exe to PATH".
        pause
        exit /b 1
    )
    echo [Libros y Comics Desktop] Instalando dependencias ^(solo la primera vez^)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [Libros y Comics Desktop] Error instalando dependencias. Revisa tu conexion a Internet.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -c "from PIL import Image; import cv2, httpx, yaml, PySide6.QtPdf, PySide6.QtSvg" 2>nul
if errorlevel 1 (
    echo [Libros y Comics Desktop] Las dependencias no cargan. Si la carpeta tiene una ruta muy larga, muevela a una
    echo           ruta corta como C:\LibrosComicsDesktop, borra la carpeta .venv y vuelve a ejecutar este archivo.
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" main.py
endlocal
