@echo off
rem ======================================================================
rem  Libros y Comics Desktop - genera el ejecutable de Windows con PyInstaller
rem
rem    crear_exe.bat            -> dist\LibrosComicsDesktop\LibrosComicsDesktop.exe (carpeta, recomendado)
rem    crear_exe.bat onefile    -> ademas dist\LibrosComicsDesktop.exe (un solo archivo, arranca mas lento)
rem
rem  Los datos del usuario NO se guardan dentro del ejecutable, sino en
rem  %LOCALAPPDATA%\LibrosComicsDesktop (o en "datos_usuario" junto al .exe si
rem  creas un archivo vacio llamado portable.txt al lado del .exe).
rem ======================================================================
setlocal
cd /d "%~dp0"
title Libros y Comics Desktop - crear ejecutable

where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")

if not exist ".venv\Scripts\python.exe" (
    echo [1/6] Creando entorno virtual...
    %PY% -m venv .venv
    if errorlevel 1 goto :nopython
)

echo [2/6] Instalando dependencias y PyInstaller...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-dev.txt
if errorlevel 1 goto :error

echo [3/6] Generando el icono...
".venv\Scripts\python.exe" tools\make_icon.py
if errorlevel 1 goto :error

echo [4/6] Compilando (carpeta)... puede tardar unos minutos
if exist "dist\LibrosComicsDesktop" rmdir /s /q "dist\LibrosComicsDesktop"
set "LIBROSCOMICS_ONEFILE="
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean LibrosComicsDesktop.spec
if errorlevel 1 goto :error

rem Plantillas para crear tus propias fuentes
mkdir "dist\LibrosComicsDesktop\plantillas" 2>nul
copy /y "plugins\*" "dist\LibrosComicsDesktop\plantillas\" >nul 2>nul
copy /y "docs\FUENTES.md" "dist\LibrosComicsDesktop\plantillas\" >nul 2>nul

if /i "%~1"=="onefile" (
    echo [4b] Compilando version de un solo archivo...
    set "LIBROSCOMICS_ONEFILE=1"
    ".venv\Scripts\python.exe" -m PyInstaller --noconfirm LibrosComicsDesktop.spec
    if errorlevel 1 goto :error
    set "LIBROSCOMICS_ONEFILE="
)

echo [5/6] Comprobando el ejecutable (autodiagnostico)...
set "LIBROSCOMICS_HOME="
if exist "dist\selftest.txt" del /q "dist\selftest.txt"
"dist\LibrosComicsDesktop\LibrosComicsDesktop.exe" --selftest "dist\selftest.txt"
set "ST=%errorlevel%"
if not exist "dist\selftest.txt" goto :blocked
type "dist\selftest.txt"
if not "%ST%"=="0" (
    echo.
    echo El autodiagnostico ha fallado. Revisa dist\selftest.txt
    pause
    exit /b 1
)

echo [6/6] Creando acceso directo en el escritorio...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Libros y Comics Desktop.lnk'));" ^
  "$s.TargetPath='%~dp0dist\LibrosComicsDesktop\LibrosComicsDesktop.exe'; $s.WorkingDirectory='%~dp0dist\LibrosComicsDesktop';" ^
  "$s.IconLocation='%~dp0dist\LibrosComicsDesktop\LibrosComicsDesktop.exe,0'; $s.Description='Libros y Comics Desktop'; $s.Save()"

echo.
echo Listo: dist\LibrosComicsDesktop\LibrosComicsDesktop.exe
echo Puedes mover la carpeta dist\LibrosComicsDesktop completa donde quieras.
echo Tus datos estan en %LOCALAPPDATA%\LibrosComicsDesktop
pause
exit /b 0

:nopython
echo No se encontro Python 3.10 o superior. Instalalo desde https://www.python.org/downloads/
echo marcando la casilla "Add python.exe to PATH".
pause
exit /b 1

:blocked
echo.
echo El ejecutable se ha generado en dist\LibrosComicsDesktop pero Windows no ha permitido abrirlo.
echo Normalmente es el Control inteligente de aplicaciones (Smart App Control), que bloquea
echo los .exe nuevos sin firma digital. Opciones:
echo   - Usar iniciar.bat, que abre la misma aplicacion con Python.
echo   - Firmar el ejecutable con un certificado de firma de codigo.
echo No se ha creado el acceso directo.
pause
exit /b 2

:error
echo.
echo Error al generar el ejecutable. Revisa los mensajes anteriores.
pause
exit /b 1
