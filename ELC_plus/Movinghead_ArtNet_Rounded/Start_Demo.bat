@echo off
setlocal
cd /d "%~dp0"
title ELC+ Movinghead Art-Net Demo

if not exist "movinghead_artnet_demo.py" (
    echo Fant ikke movinghead_artnet_demo.py.
    echo Legg denne BAT-filen i samme mappe som demoen.
    goto fail
)
if not exist "artnet.py" (
    echo Fant ikke artnet.py. Pakk ut hele demoen.
    goto fail
)

if exist ".venv\Scripts\python.exe" goto dependencies

echo Oppretter Python-miljo...
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -m venv .venv
    goto checkvenv
)
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv .venv
    goto checkvenv
)
python -m venv .venv

:checkvenv
if errorlevel 1 goto fail

:dependencies
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "from PySide6.QtWidgets import QApplication" >nul 2>&1
if not errorlevel 1 goto run

echo Installerer PySide6...
"%PY%" -m pip install "PySide6-Essentials>=6.8,<7"
if errorlevel 1 goto fail

:run
"%PY%" movinghead_artnet_demo.py
if errorlevel 1 goto fail
exit /b 0

:fail
echo.
echo Kunne ikke starte demoen. Se feilmeldingen ovenfor.
pause
exit /b 1
