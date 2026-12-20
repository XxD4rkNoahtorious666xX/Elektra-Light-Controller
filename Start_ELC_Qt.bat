@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import PySide6.QtWidgets, usb.core, libusb_package, qrcode, PIL, websockets.sync.client; assert websockets.__version__.split('.')[0] == '16'" >nul 2>&1
if errorlevel 1 (
    echo Installerer biblioteker...
    "%PY%" -m pip install -r requirements.txt
    if errorlevel 1 goto fail
)
"%PY%" main.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo Oppstart mislyktes. Se feilmeldingen ovenfor.
pause
exit /b 1
